#!/usr/bin/env python3
"""Measure TzKT polling bytes for full-balance sync versus finality-clamped delta sync.

The primary metric remains compressed response-body bytes. Because kukai.api.tzkt.io
is served as HTTP/1.1, the report also includes a reproducible estimate of HTTP/1.1
request/response header bytes. The request header estimate reconstructs the exact
headers sent by this Python harness; browser-generated headers differ, so those
values are an envelope measurement rather than exact browser wire bytes.
"""

import argparse
import gzip
import json
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = 'https://kukai.api.tzkt.io/v1'
HOST = 'kukai.api.tzkt.io'
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
RESYNC_POLLS = 20
FINALITY_DEPTH = 5

ACCOUNT_FIELDS = 'address,balance,counter,stakedBalance,unstakedBalance,delegate.address,activeTokensCount,tokenBalancesCount,tokenTransfersCount'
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
    try:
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
    except Exception as error:
        return {'error': repr(error)}, None


def sum_metric(endpoints, names, metric):
    return sum(endpoints[name].get(metric, 0) for name in names)


def reduction(current, candidate):
    if not current:
        return None
    return round((1 - candidate / current) * 100, 2)


def scaled(endpoint, numerator, denominator=1):
    return {metric: endpoint.get(metric, 0) * numerator / denominator for metric in ('compressed_body_bytes', 'estimated_http1_body_and_header_bytes')}


def transaction_ids(token_transfers):
    ids = []
    if not isinstance(token_transfers, list):
        return ids
    for row in token_transfers:
        value = row[4] if isinstance(row, list) and len(row) > 4 else row.get('transactionId') if isinstance(row, dict) else None
        if value is not None:
            ids.append(str(value))
    return ids


def measure_account(label, address, head_level):
    top_path = f'/tokens/balances?account={address}&limit=1&sort.desc=lastLevel&{select_values("lastLevel")}'
    delta_fields = select_values(TOKEN_BALANCE_DELTA_FIELDS)
    empty_delta_path = (
        f'/tokens/balances?account={address}&lastLevel.gt={head_level}&lastLevel.le={head_level - FINALITY_DEPTH}'
        f'&sort.asc=id&limit=10000&{delta_fields}'
    )

    paths = {
        'account_detail_inherited': f'/accounts/{address}',
        'account_projected_candidate': f'/accounts?address={address}&limit=1&{select_values(ACCOUNT_FIELDS)}',
        'balances_unprojected_inherited': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0',
        'balances_values_pr95': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{select_values(TOKEN_BALANCE_FIELDS_PR95)}',
        'balances_values_delta_full': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{select_values(TOKEN_BALANCE_FIELDS_DELTA)}',
        'top_level_initialization': top_path,
        'delta_empty': empty_delta_path,
        'operations_unchanged': f'/accounts/{address}/operations?limit=20&type=delegation,origination,transaction,staking',
        'transfers_unprojected_inherited': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id',
        'transfers_values_unchanged': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id&{select_values(TOKEN_TRANSFER_FIELDS)}',
    }

    endpoints = {}
    payloads = {}
    for name, path in paths.items():
        endpoints[name], payloads[name] = endpoint_result(path)

    top_rows = payloads.get('top_level_initialization')
    top_last_level = None
    if isinstance(top_rows, list) and top_rows:
        top_last_level = top_rows[0][0] if isinstance(top_rows[0], list) else top_rows[0]
    if isinstance(top_last_level, int):
        recent_cursor = max(0, top_last_level - 5000)
        recent_path = (
            f'/tokens/balances?account={address}&lastLevel.gt={recent_cursor}&lastLevel.le={head_level - FINALITY_DEPTH}'
            f'&sort.asc=id&limit=10000&{delta_fields}'
        )
        endpoints['delta_recent_5000_block_window'], _ = endpoint_result(recent_path)
        endpoints['delta_recent_5000_block_window']['cursor_used_for_measurement'] = recent_cursor
    else:
        endpoints['delta_recent_5000_block_window'] = dict(endpoints['delta_empty'])
        endpoints['delta_recent_5000_block_window']['cursor_used_for_measurement'] = None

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

    has_token_rows = bool(endpoints['account_projected_candidate'].get('rows'))
    steady_groups = {}
    for metric in ('compressed_body_bytes', 'estimated_http1_body_and_header_bytes'):
        inherited = sum_metric(endpoints, ['account_detail_inherited', 'balances_unprojected_inherited'], metric)
        pr95 = sum_metric(endpoints, ['account_detail_inherited', 'balances_values_pr95'], metric)
        if has_token_rows:
            # In an unchanged steady-state poll the token-transfer counter is also unchanged,
            # so no delta request is sent. Only the periodic full resync remains amortized.
            amortized_balance = endpoints['balances_values_delta_full'].get(metric, 0) / RESYNC_POLLS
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

    cold_names = ['account_projected_candidate'] + (['top_level_initialization', 'balances_values_delta_full'] if has_token_rows else [])
    cold_candidate = sum_metric(endpoints, cold_names, 'compressed_body_bytes')
    cold_pr95 = sum_metric(endpoints, ['account_detail_inherited', 'balances_values_pr95'], 'compressed_body_bytes')

    changed_groups = {}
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
        if has_token_rows:
            candidate_names.insert(1, 'delta_recent_5000_block_window')
        candidate = sum_metric(endpoints, candidate_names, metric)
        changed_groups[metric] = {
            'inherited_bytes': round(inherited, 2),
            'pr95_bytes': round(pr95, 2),
            'candidate_bytes': round(candidate, 2),
            'candidate_vs_inherited_reduction_percent': reduction(inherited, candidate),
            'candidate_vs_pr95_reduction_percent': reduction(pr95, candidate),
        }

    return {
        'label': label,
        'address': address,
        'endpoints': endpoints,
        'steady_refresh_amortized_over_20_polls': steady_groups,
        'cold_first_sync_compressed_body': {
            'pr95_bytes': cold_pr95,
            'candidate_bytes': cold_candidate,
            'candidate_vs_pr95_reduction_percent': reduction(cold_pr95, cold_candidate),
        },
        'changed_refresh_with_recent_delta_window': changed_groups,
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
        recent = account['endpoints']['delta_recent_5000_block_window']
        print(f"recent-window delta rows {recent.get('rows')} compressed {recent.get('compressed_body_bytes')} B")


def git_commit():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/tzkt-delta-latest.json')
    args = parser.parse_args()

    _, head_rows = endpoint_result('/blocks?sort.desc=level&limit=1&select.values=level')
    head_level = head_rows[0] if isinstance(head_rows, list) and head_rows else None
    if not isinstance(head_level, int):
        raise RuntimeError('Could not measure current TzKT head level')

    results = [measure_account(label, address, head_level) for label, address in ACCOUNTS]
    print_report(results)
    report = {
        'measured_at': datetime.now(timezone.utc).isoformat(),
        'base_url': BASE,
        'git_commit': git_commit(),
        'head_level': head_level,
        'finality_depth_blocks': FINALITY_DEPTH,
        'resync_polls': RESYNC_POLLS,
        'metrics': {
            'compressed_body_bytes': 'response body bytes as received with gzip negotiation; excludes headers and transport framing',
            'estimated_http1_body_and_header_bytes': 'compressed response body plus reconstructed Python-harness HTTP/1.1 request/response headers; browser header bytes differ',
        },
        'accounts': results,
    }
    with open(args.output, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(f'\nwrote {args.output}')


if __name__ == '__main__':
    main()
