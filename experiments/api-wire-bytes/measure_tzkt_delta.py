#!/usr/bin/env python3
"""Measure TzKT polling bytes for full-balance sync versus delta sync.

The primary metric is compressed response-body bytes. Because kukai.api.tzkt.io
is served as HTTP/1.1, the report also includes a reproducible estimate of
request/response header bytes. The request header estimate reconstructs the
exact headers sent by this Python harness; browser-generated headers differ, so
those values are an envelope measurement rather than exact browser wire bytes.

The candidate URLs mirror the implementation. Unchanged settled polls only send
the projected account request. Every full token-balance scan is followed by its
small unfinalized-tail scan and, once that tail is finalized, one verification
scan. The amortized steady-state model therefore uses full + 2 x tail every
20 polls. Changed-poll measurements use a conservative ten-block cursor window:
Kukai advances quiet cursors to the finalized head without a token request, so
the first mutation after a 30-second polling gap only re-reads the finality
overlap plus roughly one polling interval.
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
HOST = 'kukai.api.tzkt.io'
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
RESYNC_POLLS = 20
FINALITY_DEPTH = 5
CHANGED_WINDOW_BLOCKS = 10

ACCOUNT_FIELDS = 'address,balance,counter,stakedBalance,unstakedBalance,delegate,activeTokensCount,tokenBalancesCount,tokenTransfersCount'
TOKEN_BALANCE_FIELDS_PR95 = 'balance,token.contract.address,token.tokenId,token.standard'
TOKEN_BALANCE_FIELDS_DELTA = 'balance,token.contract.address,token.tokenId,token.standard,entrypoint'
TOKEN_BALANCE_DELTA_FIELDS = 'id,' + TOKEN_BALANCE_FIELDS_DELTA + ',lastLevel'
TOKEN_TRANSFER_FIELDS = 'token.contract.address,token.tokenId,from.address,to.address,transactionId,amount,timestamp'
TRANSACTION_LOOKUP_FIELDS = 'id,hash,block'

ACCOUNTS = [
    ('empty', 'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb'),
    ('small', 'tz2UGCaWcno2p8KnneQEuaVYQwynPGu4kDSu'),
    ('medium', 'tz1N9VWmcoARa9uzDdKqGx62r7gwujhNsgB3'),
    ('large', 'tz1ZQNJ2jb7WcoYjFaSsboAC6YUs1T577A95'),
]


def select_values(fields):
    return 'select.values=' + urllib.parse.quote(fields, safe='.')


def request_header_bytes(path):
    lines = [
        f'GET {path} HTTP/1.1',
        'Accept-Encoding: gzip',
        f'Host: {HOST}',
        f'User-Agent: {USER_AGENT}',
        'Accept: application/json',
        'Connection: close',
        '',
    ]
    return len(('\r\n'.join(lines) + '\r\n').encode('utf-8'))


def response_header_bytes(response):
    status_line = f'HTTP/1.1 {response.status} {response.reason}'
    total = len(status_line.encode('utf-8')) + 2
    for name, value in response.headers.items():
        total += len(str(name).encode('utf-8')) + len(str(value).encode('utf-8')) + 4
    return total + 2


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
        result = {
            'status': response.status,
            'compressed_body_bytes': len(body),
            'encoding': encoding,
            'elapsed_ms': elapsed_ms,
            'tzkt_level': int(response.headers['Tzkt-Level']) if response.headers.get('Tzkt-Level') else None,
            'estimated_request_header_bytes': request_header_bytes(path),
            'estimated_response_header_bytes': response_header_bytes(response),
        }
    raw = gzip.decompress(body) if encoding == 'gzip' else body
    result['raw_bytes'] = len(raw)
    result['json'] = json.loads(raw)
    result['estimated_http1_header_bytes'] = result['estimated_request_header_bytes'] + result['estimated_response_header_bytes']
    result['estimated_http1_body_and_header_bytes'] = result['compressed_body_bytes'] + result['estimated_http1_header_bytes']
    return result


def endpoint_result(path):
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
        'estimated_request_header_bytes': result['estimated_request_header_bytes'],
        'estimated_response_header_bytes': result['estimated_response_header_bytes'],
        'estimated_http1_header_bytes': result['estimated_http1_header_bytes'],
        'estimated_http1_body_and_header_bytes': result['estimated_http1_body_and_header_bytes'],
    }, result['json']


def sum_metric(endpoints, names, metric):
    missing = [name for name in names if metric not in endpoints[name]]
    if missing:
        raise RuntimeError(f'measurement missing {metric} for: ' + ', '.join(missing))
    return sum(endpoints[name][metric] for name in names)


def reduction(current, candidate):
    if not current:
        return None
    return round((1 - candidate / current) * 100, 2)


def transaction_ids(token_transfers):
    ids = []
    if not isinstance(token_transfers, list):
        return ids
    for row in token_transfers:
        value = row[4] if isinstance(row, list) and len(row) > 4 else row.get('transactionId') if isinstance(row, dict) else None
        if value is not None:
            ids.append(str(value))
    return ids


def projected_account_counts(payload):
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        return {'active_tokens': None, 'token_balances': None, 'token_transfers': None}
    row = payload[0]
    return {
        'active_tokens': row[6] if len(row) > 6 else None,
        'token_balances': row[7] if len(row) > 7 else None,
        'token_transfers': row[8] if len(row) > 8 else None,
    }


def delta_path(address, lower_exclusive, upper_inclusive=None):
    upper_bound = '' if upper_inclusive is None else f'&lastLevel.le={upper_inclusive}'
    return (
        f'/tokens/balances?account={address}&lastLevel.gt={lower_exclusive}{upper_bound}'
        f'&sort.asc=id&limit=10000&{select_values(TOKEN_BALANCE_DELTA_FIELDS)}'
    )


def discover_nonzero_delta_samples(head_level):
    """Measure live delta responses for accounts with observed recent mutations."""
    lower = max(0, head_level - CHANGED_WINDOW_BLOCKS)
    transfer_fields = select_values('level,from.address,to.address')
    discovery_endpoint, transfers = endpoint_result(f'/tokens/transfers?sort.desc=id&limit=100&{transfer_fields}')
    samples = []
    seen = set()
    if not isinstance(transfers, list):
        return {'discovery_endpoint': discovery_endpoint, 'samples': samples}

    for row in transfers:
        if not isinstance(row, list) or len(row) < 3 or not isinstance(row[0], int) or row[0] <= lower:
            continue
        for address in row[1:3]:
            if not isinstance(address, str) or not address.startswith('tz') or address in seen:
                continue
            seen.add(address)
            endpoint, _payload = endpoint_result(delta_path(address, lower))
            rows = endpoint.get('rows', 0)
            if rows:
                _account_endpoint, account_payload = endpoint_result(
                    f'/accounts?address={address}&limit=1&{select_values(ACCOUNT_FIELDS)}'
                )
                samples.append(
                    {
                        'address': address,
                        'rows': rows,
                        'compressed_body_bytes': endpoint.get('compressed_body_bytes'),
                        'raw_bytes': endpoint.get('raw_bytes'),
                        'estimated_http1_body_and_header_bytes': endpoint.get('estimated_http1_body_and_header_bytes'),
                        'delta_endpoint': endpoint,
                        'account_counts': projected_account_counts(account_payload),
                    }
                )
            if len(seen) >= 20 or len(samples) >= 8:
                break
        if len(seen) >= 20 or len(samples) >= 8:
            break

    samples.sort(key=lambda sample: (sample['rows'], sample['compressed_body_bytes'] or 0))
    chosen = []
    for predicate in (
        lambda sample: sample['rows'] == 1,
        lambda sample: 2 <= sample['rows'] <= 5,
        lambda sample: sample['rows'] > 5,
    ):
        match = next((sample for sample in samples if predicate(sample) and sample not in chosen), None)
        if match:
            chosen.append(match)
    for sample in samples:
        if len(chosen) >= 3:
            break
        if sample not in chosen:
            chosen.append(sample)
    return {'discovery_endpoint': discovery_endpoint, 'samples': chosen[:3], 'candidate_accounts_checked': len(seen)}


def measure_account(label, address, head_level, mutation_reference):
    full_path = f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{select_values(TOKEN_BALANCE_FIELDS_DELTA)}'
    initialization_tail_path = delta_path(address, max(0, head_level - FINALITY_DEPTH), head_level)
    changed_window_path = delta_path(address, max(0, head_level - CHANGED_WINDOW_BLOCKS))

    paths = {
        'account_detail_inherited': f'/accounts/{address}',
        'account_projected_candidate': f'/accounts?address={address}&limit=1&{select_values(ACCOUNT_FIELDS)}',
        'balances_unprojected_inherited': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0',
        'balances_values_pr95': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{select_values(TOKEN_BALANCE_FIELDS_PR95)}',
        'balances_values_delta_full': full_path,
        'delta_initialization_tail': initialization_tail_path,
        'delta_changed_window': changed_window_path,
        'operations_unchanged': f'/accounts/{address}/operations?limit=20&type=delegation,origination,transaction,staking',
        'transfers_unprojected_inherited': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id',
        'transfers_values_unchanged': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id&{select_values(TOKEN_TRANSFER_FIELDS)}',
    }

    endpoints = {}
    payloads = {}
    for name, path in paths.items():
        endpoints[name], payloads[name] = endpoint_result(path)

    ids = transaction_ids(payloads.get('transfers_unprojected_inherited'))
    if ids:
        joined = ','.join(ids)
        endpoints['transaction_lookup_unprojected_inherited'], _ = endpoint_result(f'/operations/transactions?id.in={joined}')
        endpoints['transaction_lookup_values_unchanged'], _ = endpoint_result(
            f'/operations/transactions?id.in={joined}&{select_values(TRANSACTION_LOOKUP_FIELDS)}'
        )
    else:
        empty = {'status': None, 'compressed_body_bytes': 0, 'raw_bytes': 0, 'rows': 0, 'estimated_http1_body_and_header_bytes': 0}
        endpoints['transaction_lookup_unprojected_inherited'] = empty
        endpoints['transaction_lookup_values_unchanged'] = dict(empty)

    counts = projected_account_counts(payloads.get('account_projected_candidate'))
    has_token_rows = isinstance(counts['token_balances'], int) and counts['token_balances'] > 0
    full_rows = payloads.get('balances_values_delta_full')
    nonzero_balance_rows = len(full_rows) if isinstance(full_rows, list) else None

    steady_groups = {}
    for metric in ('compressed_body_bytes', 'estimated_http1_body_and_header_bytes'):
        inherited = sum_metric(endpoints, ['account_detail_inherited', 'balances_unprojected_inherited'], metric)
        pr95 = sum_metric(endpoints, ['account_detail_inherited', 'balances_values_pr95'], metric)
        if has_token_rows:
            full_sync_once = endpoints['balances_values_delta_full'].get(metric, 0) + 2 * endpoints['delta_initialization_tail'].get(metric, 0)
            amortized_balance = full_sync_once / RESYNC_POLLS
            candidate = endpoints['account_projected_candidate'].get(metric, 0) + amortized_balance
        else:
            amortized_balance = 0
            candidate = endpoints['account_projected_candidate'].get(metric, 0)
        steady_groups[metric] = {
            'inherited_bytes_per_poll': round(inherited, 2),
            'pr95_bytes_per_poll': round(pr95, 2),
            'candidate_amortized_bytes_per_poll': round(candidate, 2),
            'candidate_amortized_balance_component': round(amortized_balance, 2),
            'candidate_vs_inherited_reduction_percent': reduction(inherited, candidate),
            'candidate_vs_pr95_reduction_percent': reduction(pr95, candidate),
        }

    cold_names = ['account_projected_candidate'] + (['balances_values_delta_full', 'delta_initialization_tail'] if has_token_rows else [])
    cold_candidate = sum_metric(endpoints, cold_names, 'compressed_body_bytes')
    cold_pr95 = sum_metric(endpoints, ['account_detail_inherited', 'balances_values_pr95'], 'compressed_body_bytes')

    activity_changed_groups = {}
    token_mutation_groups = {}
    for metric in ('compressed_body_bytes', 'estimated_http1_body_and_header_bytes'):
        inherited = sum_metric(
            endpoints,
            [
                'account_detail_inherited',
                'balances_unprojected_inherited',
                'operations_unchanged',
                'transfers_unprojected_inherited',
                'transaction_lookup_unprojected_inherited',
            ],
            metric,
        )
        pr95 = sum_metric(
            endpoints,
            [
                'account_detail_inherited',
                'balances_values_pr95',
                'operations_unchanged',
                'transfers_values_unchanged',
                'transaction_lookup_values_unchanged',
            ],
            metric,
        )
        candidate_names = [
            'account_projected_candidate',
            'operations_unchanged',
            'transfers_values_unchanged',
            'transaction_lookup_values_unchanged',
        ]
        activity_candidate = sum_metric(endpoints, candidate_names, metric)
        activity_changed_groups[metric] = {
            'inherited_bytes': round(inherited, 2),
            'pr95_bytes': round(pr95, 2),
            'candidate_bytes': round(activity_candidate, 2),
            'candidate_vs_inherited_reduction_percent': reduction(inherited, activity_candidate),
            'candidate_vs_pr95_reduction_percent': reduction(pr95, activity_candidate),
        }

        if has_token_rows and mutation_reference:
            # Model one existing-row mutation as its measured live delta response
            # plus one finality verification re-read of the same small response.
            mutation_candidate = activity_candidate + 2 * mutation_reference.get(metric, 0)
            token_mutation_groups[metric] = {
                'inherited_bytes': round(inherited, 2),
                'pr95_bytes': round(pr95, 2),
                'candidate_bytes': round(mutation_candidate, 2),
                'candidate_vs_inherited_reduction_percent': reduction(inherited, mutation_candidate),
                'candidate_vs_pr95_reduction_percent': reduction(pr95, mutation_candidate),
            }

    mutation_reference_summary = None
    if mutation_reference:
        mutation_reference_summary = {
            'address': mutation_reference.get('address'),
            'rows': mutation_reference.get('rows'),
            'compressed_body_bytes': mutation_reference.get('compressed_body_bytes'),
            'estimated_http1_body_and_header_bytes': mutation_reference.get('estimated_http1_body_and_header_bytes'),
        }

    return {
        'label': label,
        'address': address,
        'endpoints': endpoints,
        'validation': {
            'projected_account_rows': endpoints['account_projected_candidate'].get('rows'),
            'active_tokens_count': counts['active_tokens'],
            'token_balances_count': counts['token_balances'],
            'token_transfers_count': counts['token_transfers'],
            'nonzero_balance_rows': nonzero_balance_rows,
            'active_count_matches_full_rows': counts['active_tokens'] == nonzero_balance_rows,
            'implementation_requests_modelled': has_token_rows,
        },
        'steady_refresh_amortized_over_20_polls': steady_groups,
        'cold_first_sync_compressed_body': {
            'pr95_bytes': cold_pr95,
            'candidate_bytes': cold_candidate,
            'candidate_vs_pr95_reduction_percent': reduction(cold_pr95, cold_candidate),
        },
        'activity_changed_without_token_mutation': activity_changed_groups,
        'existing_row_token_mutation_model': {
            'reference_sample': mutation_reference_summary,
            'metrics': token_mutation_groups if mutation_reference_summary else None,
        },
    }


def print_report(results):
    for account in results:
        print(f"\n{account['label']} {account['address']}")
        group = account['steady_refresh_amortized_over_20_polls']['compressed_body_bytes']
        print(
            'steady compressed body: inherited {inherited_bytes_per_poll} B, PR95 {pr95_bytes_per_poll} B, '
            'candidate {candidate_amortized_bytes_per_poll} B ({candidate_vs_pr95_reduction_percent}% vs PR95, '
            '{candidate_vs_inherited_reduction_percent}% vs inherited)'.format(**group)
        )
        http_group = account['steady_refresh_amortized_over_20_polls']['estimated_http1_body_and_header_bytes']
        print(
            'steady estimated HTTP/1.1 body+headers: inherited {inherited_bytes_per_poll} B, PR95 {pr95_bytes_per_poll} B, '
            'candidate {candidate_amortized_bytes_per_poll} B ({candidate_vs_pr95_reduction_percent}% vs PR95, '
            '{candidate_vs_inherited_reduction_percent}% vs inherited)'.format(**http_group)
        )
        tail = account['endpoints']['delta_initialization_tail']
        changed = account['endpoints']['delta_changed_window']
        print(f"tail rows {tail.get('rows')} compressed {tail.get('compressed_body_bytes')} B; changed-window rows {changed.get('rows')} compressed {changed.get('compressed_body_bytes')} B")


def git_commit():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/tzkt-delta-latest.json')
    args = parser.parse_args()

    _, head_rows = endpoint_result('/blocks?sort.desc=level&limit=1&select.values=level')
    head_level = head_rows[0] if isinstance(head_rows, list) and head_rows else None
    if not isinstance(head_level, int):
        raise TypeError('Could not measure current TzKT head level')

    nonzero_delta_samples = discover_nonzero_delta_samples(head_level)
    mutation_reference = nonzero_delta_samples['samples'][0] if nonzero_delta_samples['samples'] else None
    if mutation_reference:
        print(
            'nonzero delta reference: '
            f"{mutation_reference['rows']} row(s), {mutation_reference['compressed_body_bytes']} compressed B, "
            f"account {mutation_reference['address']}"
        )
    else:
        print('no nonzero delta reference found in the recent transfer sample')
    results = [measure_account(label, address, head_level, mutation_reference) for label, address in ACCOUNTS]
    print_report(results)
    report = {
        'measured_at': datetime.now(UTC).isoformat(),
        'base_url': BASE,
        'git_commit': git_commit(),
        'head_level': head_level,
        'finality_depth_blocks': FINALITY_DEPTH,
        'changed_window_blocks': CHANGED_WINDOW_BLOCKS,
        'resync_polls': RESYNC_POLLS,
        'metrics': {
            'compressed_body_bytes': 'response body bytes as received with gzip negotiation; excludes headers and transport framing',
            'estimated_http1_body_and_header_bytes': 'compressed response body plus reconstructed Python-harness HTTP/1.1 request/response headers; browser header bytes differ',
        },
        'model_notes': [
            'unchanged settled polls send only the projected account request; quiet cursors advance without a token-balance request',
            'every periodic full scan is amortized with its initialization tail and one finality verification tail as full + 2 x tail over 20 polls',
            'existing-row mutation events use a measured live nonzero delta response from the current ten-block transfer sample and include the later verification scan once',
            'mutations that create or delete token-balance rows change tokenBalancesCount and force a full scan; the cold-first-sync figures measure that full-scan shape',
        ],
        'nonzero_delta_samples': nonzero_delta_samples,
        'accounts': results,
    }
    with open(args.output, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(f'\nwrote {args.output}')


if __name__ == '__main__':
    main()
