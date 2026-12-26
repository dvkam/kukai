#!/usr/bin/env python3
"""Measure compressed TzKT response-body bytes for activity synchronization.

The harness compares the current production full activity refresh with the cached
incremental implementation. The pre-PR #95 inherited cost is retained only as
historical context. It measures live endpoint response bodies exactly
as received with gzip negotiation. Headers, TLS/TCP framing and unrelated
traffic are intentionally outside this endpoint-level metric.
"""

import argparse
import gzip
import json
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime

BASE = 'https://kukai.api.tzkt.io/v1'
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
OPERATION_TYPES = 'delegation,origination,transaction,staking'
PRODUCTION_TRANSFER_FIELDS = 'token.contract.address,token.tokenId,from.address,to.address,transactionId,amount,timestamp'
TRANSFER_FIELDS = 'id,level,token.contract.address,token.tokenId,from.address,to.address,transactionId,amount,timestamp'
LOOKUP_FIELDS = 'id,hash,block'
WINDOW = 20
FINALITY_DEPTH = 5
FULL_RESYNC_POLLS = 20

ACCOUNTS = [
    ('empty', 'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb'),
    ('small', 'tz2UGCaWcno2p8KnneQEuaVYQwynPGu4kDSu'),
    ('medium', 'tz1N9VWmcoARa9uzDdKqGx62r7gwujhNsgB3'),
    ('large', 'tz1ZQNJ2jb7WcoYjFaSsboAC6YUs1T577A95'),
]


def select_values(fields):
    return 'select.values=' + urllib.parse.quote(fields, safe='.')


def fetch(path):
    request = urllib.request.Request(
        BASE + path,
        headers={
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip',
            'User-Agent': USER_AGENT,
        },
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=90) as response:
        body = response.read()
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        encoding = response.headers.get('content-encoding')
        level = response.headers.get('Tzkt-Level')
    raw = gzip.decompress(body) if encoding == 'gzip' else body
    return {
        'status': response.status,
        'compressed_body_bytes': len(body),
        'raw_bytes': len(raw),
        'encoding': encoding,
        'elapsed_ms': elapsed_ms,
        'tzkt_level': int(level) if level and level.isdigit() else None,
        'json': json.loads(raw),
    }


def endpoint(path):
    result = fetch(path)
    rows = result['json'] if isinstance(result['json'], list) else [result['json']]
    return {
        'status': result['status'],
        'compressed_body_bytes': result['compressed_body_bytes'],
        'raw_bytes': result['raw_bytes'],
        'encoding': result['encoding'],
        'elapsed_ms': result['elapsed_ms'],
        'tzkt_level': result['tzkt_level'],
        'rows': len(rows),
    }, result['json']


def empty_endpoint():
    return {
        'status': None,
        'compressed_body_bytes': 0,
        'raw_bytes': 0,
        'encoding': None,
        'elapsed_ms': 0,
        'tzkt_level': None,
        'rows': 0,
    }


def legacy_transfer_transaction_ids(rows):
    ids = []
    for row in rows if isinstance(rows, list) else []:
        value = row.get('transactionId') if isinstance(row, dict) else None
        if value is not None:
            ids.append(int(value))
    return ids


def candidate_transfer_transaction_ids(rows):
    ids = []
    for row in rows if isinstance(rows, list) else []:
        value = row[6] if isinstance(row, list) and len(row) > 6 else row.get('transactionId') if isinstance(row, dict) else None
        if value is not None:
            ids.append(int(value))
    return ids


def production_transfer_transaction_ids(rows):
    ids = []
    for row in rows if isinstance(rows, list) else []:
        value = row[4] if isinstance(row, list) and len(row) > 4 else None
        if value is not None:
            ids.append(int(value))
    return ids


def lookup_path(ids, projected):
    if not ids:
        return None
    path = '/operations/transactions?id.in=' + ','.join(str(i) for i in ids)
    if projected:
        path += '&' + select_values(LOOKUP_FIELDS)
    return path


def measure_lookup(ids, projected):
    path = lookup_path(ids, projected)
    if path is None:
        return empty_endpoint(), []
    return endpoint(path)


def sum_bodies(endpoints, names):
    return sum(endpoints[name]['compressed_body_bytes'] for name in names)


def reduction(current, candidate):
    if not current:
        return None
    return round((1 - candidate / current) * 100, 2)


def measure_account(label, address):
    operations_full_path = f'/accounts/{address}/operations?limit={WINDOW}&type={OPERATION_TYPES}&sort=1'
    transfers_legacy_path = f'/tokens/transfers?anyof.from.to={address}&limit={WINDOW}&offset=0&sort.desc=id'
    transfers_production_path = transfers_legacy_path + '&' + select_values(PRODUCTION_TRANSFER_FIELDS)
    transfers_candidate_path = transfers_legacy_path + '&' + select_values(TRANSFER_FIELDS)

    endpoints = {}
    payloads = {}
    for name, path in [
        ('operations_full', operations_full_path),
        ('transfers_legacy_full', transfers_legacy_path),
        ('transfers_production_full', transfers_production_path),
        ('transfers_candidate_full', transfers_candidate_path),
    ]:
        endpoints[name], payloads[name] = endpoint(path)

    native_ids = {int(row['id']) for row in payloads['operations_full'] if isinstance(row, dict) and row.get('type') == 'transaction' and row.get('id') is not None}
    legacy_ids = legacy_transfer_transaction_ids(payloads['transfers_legacy_full'])
    production_ids = production_transfer_transaction_ids(payloads['transfers_production_full'])
    candidate_all_ids = candidate_transfer_transaction_ids(payloads['transfers_candidate_full'])
    candidate_missing_ids = sorted({i for i in candidate_all_ids if i not in native_ids})

    endpoints['lookup_legacy_full'], _ = measure_lookup(legacy_ids, projected=False)
    endpoints['lookup_production_full'], _ = measure_lookup(production_ids, projected=True)
    endpoints['lookup_candidate_full'], _ = measure_lookup(candidate_missing_ids, projected=True)

    op_level = endpoints['operations_full']['tzkt_level']
    transfer_level = endpoints['transfers_candidate_full']['tzkt_level']
    if op_level is None or transfer_level is None:
        raise RuntimeError(f'{label}: missing Tzkt-Level header')

    op_cursor = max(0, op_level - FINALITY_DEPTH)
    transfer_cursor = max(0, transfer_level - FINALITY_DEPTH)
    operations_incremental_path = operations_full_path + f'&level.gt={op_cursor}'
    transfers_incremental_path = transfers_candidate_path + f'&level.gt={transfer_cursor}'
    endpoints['operations_incremental_tail'], _ = endpoint(operations_incremental_path)
    endpoints['transfers_incremental_tail'], _ = endpoint(transfers_incremental_path)

    # A settled quiet cursor is at the observed head. This empirically bounds the
    # empty-response cost once the finality watermark has advanced past cached rows.
    endpoints['operations_incremental_settled'], _ = endpoint(operations_full_path + f'&level.gt={op_level}')
    endpoints['transfers_incremental_settled'], _ = endpoint(transfers_candidate_path + f'&level.gt={transfer_level}')

    # Measure the exact response shape for catching up to the latest visible row.
    # Querying one level below that row normally returns the row plus any same-level
    # siblings, which is a close live proxy for the next changed-account sync.
    latest_op = payloads['operations_full'][0] if isinstance(payloads['operations_full'], list) and payloads['operations_full'] else None
    latest_transfer = payloads['transfers_candidate_full'][0] if isinstance(payloads['transfers_candidate_full'], list) and payloads['transfers_candidate_full'] else None
    latest_op_level = int(latest_op['level']) if isinstance(latest_op, dict) and latest_op.get('level') is not None else None
    latest_transfer_level = int(latest_transfer[1]) if isinstance(latest_transfer, list) and len(latest_transfer) > 1 else None
    if latest_op_level is not None:
        endpoints['operations_incremental_latest_event'], _ = endpoint(operations_full_path + f'&level.gt={latest_op_level - 1}')
    else:
        endpoints['operations_incremental_latest_event'] = empty_endpoint()
    if latest_transfer_level is not None:
        endpoints['transfers_incremental_latest_event'], _ = endpoint(transfers_candidate_path + f'&level.gt={latest_transfer_level - 1}')
    else:
        endpoints['transfers_incremental_latest_event'] = empty_endpoint()

    first_transfer_tx = candidate_all_ids[0] if candidate_all_ids else None
    endpoints['lookup_candidate_single_transfer'], _ = measure_lookup([first_transfer_tx] if first_transfer_tx is not None else [], projected=True)

    inherited_names = ['operations_full', 'transfers_legacy_full', 'lookup_legacy_full']
    production_names = ['operations_full', 'transfers_production_full', 'lookup_production_full']
    cold_names = ['operations_full', 'transfers_candidate_full', 'lookup_candidate_full']
    tail_names = ['operations_incremental_tail', 'transfers_incremental_tail']
    settled_names = ['operations_incremental_settled', 'transfers_incremental_settled']

    inherited = sum_bodies(endpoints, inherited_names)
    production = sum_bodies(endpoints, production_names)
    cold = sum_bodies(endpoints, cold_names)
    tail = sum_bodies(endpoints, tail_names)
    settled = sum_bodies(endpoints, settled_names)
    amortized_tail = (cold + FULL_RESYNC_POLLS * tail) / (FULL_RESYNC_POLLS + 1)
    amortized_settled = (cold + FULL_RESYNC_POLLS * settled) / (FULL_RESYNC_POLLS + 1)
    empty_ops = endpoints['operations_incremental_settled']['compressed_body_bytes']
    empty_transfers = endpoints['transfers_incremental_settled']['compressed_body_bytes']
    latest_ops_event = endpoints['operations_incremental_latest_event']['compressed_body_bytes']
    latest_transfers_event = endpoints['transfers_incremental_latest_event']['compressed_body_bytes']
    single_lookup = endpoints['lookup_candidate_single_transfer']['compressed_body_bytes']
    has_native_event = latest_op_level is not None
    has_token_event = latest_transfer_level is not None
    native_event = latest_ops_event + empty_transfers if has_native_event else None
    token_event_worst_case = empty_ops + latest_transfers_event + single_lookup if has_token_event else None
    combined_event_worst_case = latest_ops_event + latest_transfers_event + single_lookup if has_native_event and has_token_event else None
    amortized_combined_event = (
        (cold + FULL_RESYNC_POLLS * combined_event_worst_case) / (FULL_RESYNC_POLLS + 1) if combined_event_worst_case is not None else None
    )

    def group(candidate):
        if candidate is None:
            return {
                'baseline_compressed_body_bytes': production,
                'candidate_compressed_body_bytes': None,
                'reduction_percent': None,
            }
        return {
            'baseline_compressed_body_bytes': production,
            'candidate_compressed_body_bytes': round(candidate, 1) if isinstance(candidate, float) else candidate,
            'reduction_percent': reduction(production, candidate),
        }

    return {
        'label': label,
        'address': address,
        'cursors': {
            'operation_head': op_level,
            'operation_incremental_gt': op_cursor,
            'transfer_head': transfer_level,
            'transfer_incremental_gt': transfer_cursor,
        },
        'transaction_lookup_ids': {
            'legacy_count_including_duplicates': len(legacy_ids),
            'candidate_unique_missing_count': len(candidate_missing_ids),
            'candidate_directly_reused_count': len(set(candidate_all_ids) - set(candidate_missing_ids)),
        },
        'endpoints': endpoints,
        'groups': {
            'cold_full_sync': group(cold),
            'incremental_tail_scan': group(tail),
            'settled_incremental_scan': group(settled),
            'amortized_tail_scan_over_21_syncs': group(amortized_tail),
            'amortized_settled_scan_over_21_syncs': group(amortized_settled),
            'latest_native_event_scan': group(native_event),
            'latest_token_event_scan_worst_case': group(token_event_worst_case),
            'latest_combined_event_scan_worst_case': group(combined_event_worst_case),
            'amortized_combined_event_over_21_syncs_worst_case': group(amortized_combined_event),
        },
        'pre_pr95_inherited_compressed_body_bytes': inherited,
    }


def print_report(results):
    for account in results:
        print(f"\n{account['label']} {account['address']}")
        for name, result in account['endpoints'].items():
            print(
                f'{name:38} compressed {result["compressed_body_bytes"]:9d} raw {result["raw_bytes"]:9d} '
                f'rows {result["rows"]:4d} encoding {result["encoding"]}'
            )
        for name, group in account['groups'].items():
            candidate = group['candidate_compressed_body_bytes']
            reduction_percent = group['reduction_percent']
            print(
                f'{name:38} baseline {group["baseline_compressed_body_bytes"]:9} '
                f'candidate {candidate if candidate is not None else "n/a":>9} reduction {reduction_percent if reduction_percent is not None else "n/a"}%'
            )


def git_commit():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/activity-latest.json')
    args = parser.parse_args()

    results = [measure_account(label, address) for label, address in ACCOUNTS]
    print_report(results)
    report = {
        'measured_at': datetime.now(UTC).isoformat(),
        'base_url': BASE,
        'git_commit': git_commit(),
        'metric': 'compressed response body bytes; excludes headers, TLS/TCP overhead, static assets and media',
        'methodology': {
            'window': WINDOW,
            'finality_depth': FINALITY_DEPTH,
            'full_resync_polls': FULL_RESYNC_POLLS,
            'tail_scan': 'incremental level.gt scan from the finality watermark immediately after a full sync',
            'settled_scan': 'empty scan from the observed head, modeling quiet finalized cursor advancement',
            'baseline': 'origin/production after PR #95: projected token transfers plus projected duplicate transaction lookups',
            'amortization': 'one cold full sync plus 20 incremental scans across the 21-sync periodic full-resync cycle',
        },
        'accounts': results,
    }
    with open(args.output, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(f'\nwrote {args.output}')


if __name__ == '__main__':
    main()
