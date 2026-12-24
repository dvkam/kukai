#!/usr/bin/env python3
"""Measure compressed TzKT response-body bytes for current and projected queries.

This is an endpoint-level API byte harness. It intentionally reports response
body bytes as received with the negotiated content encoding; it does not claim
to include HPACK headers, TLS records, TCP overhead, static assets or media.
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

TOKEN_BALANCE_FIELDS = 'balance,token.contract.address,token.tokenId,token.standard'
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
        }
    raw = gzip.decompress(body) if encoding == 'gzip' else body
    result['raw_bytes'] = len(raw)
    result['json'] = json.loads(raw)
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
        'rows': len(rows),
    }, result['json']


def transaction_ids(token_transfers):
    ids = []
    if not isinstance(token_transfers, list):
        return ids
    for row in token_transfers:
        value = row[4] if isinstance(row, list) and len(row) > 4 else row.get('transactionId') if isinstance(row, dict) else None
        if value is not None:
            ids.append(str(value))
    return ids


def sum_compressed_bodies(results, names):
    failed = [name for name in names if 'error' in results[name] or 'compressed_body_bytes' not in results[name]]
    if failed:
        raise RuntimeError('measurement failed for: ' + ', '.join(failed))
    return sum(results[name]['compressed_body_bytes'] for name in names)


def reduction(current, candidate):
    if not current:
        return None
    return round((1 - candidate / current) * 100, 2)


def measure_account(label, address):
    paths = {
        'account_detail_current': f'/accounts/{address}',
        'balances_current': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0',
        'balances_values_candidate': f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{select_values(TOKEN_BALANCE_FIELDS)}',
        'operations_current': f'/accounts/{address}/operations?limit=20&type=delegation,origination,transaction,staking',
        'transfers_current': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id',
        'transfers_values_candidate': f'/tokens/transfers?anyof.from.to={address}&limit=20&offset=0&sort.desc=id&{select_values(TOKEN_TRANSFER_FIELDS)}',
    }

    endpoints = {}
    payloads = {}
    for name, path in paths.items():
        endpoints[name], payloads[name] = endpoint_result(path)

    ids = transaction_ids(payloads.get('transfers_current'))
    if ids:
        joined = ','.join(ids)
        endpoints['transaction_lookup_current'], _ = endpoint_result(f'/operations/transactions?id.in={joined}')
        endpoints['transaction_lookup_values_candidate'], _ = endpoint_result(
            f'/operations/transactions?id.in={joined}&{select_values(TRANSACTION_LOOKUP_FIELDS)}'
        )
    else:
        empty = {'status': None, 'compressed_body_bytes': 0, 'raw_bytes': 0, 'encoding': None, 'elapsed_ms': 0, 'rows': 0}
        endpoints['transaction_lookup_current'] = empty
        endpoints['transaction_lookup_values_candidate'] = dict(empty)

    steady_current_names = ['account_detail_current', 'balances_current']
    steady_candidate_names = ['account_detail_current', 'balances_values_candidate']
    changed_current_names = steady_current_names + ['operations_current', 'transfers_current', 'transaction_lookup_current']
    changed_candidate_names = steady_candidate_names + ['operations_current', 'transfers_values_candidate', 'transaction_lookup_values_candidate']

    groups = {}
    for name, current_names, candidate_names in [
        ('steady_refresh', steady_current_names, steady_candidate_names),
        ('changed_refresh', changed_current_names, changed_candidate_names),
    ]:
        current = sum_compressed_bodies(endpoints, current_names)
        candidate = sum_compressed_bodies(endpoints, candidate_names)
        groups[name] = {
            'current_compressed_body_bytes': current,
            'candidate_compressed_body_bytes': candidate,
            'reduction_percent': reduction(current, candidate),
        }

    return {
        'label': label,
        'address': address,
        'endpoints': endpoints,
        'groups': groups,
    }


def print_report(results):
    for account in results:
        print(f"\n{account['label']} {account['address']}")
        for name, result in account['endpoints'].items():
            if 'error' in result:
                print(f'{name:38} ERROR {result["error"]}')
            else:
                print(
                    f'{name:38} compressed {result["compressed_body_bytes"]:9d} raw {result["raw_bytes"]:9d} '
                    f'rows {result["rows"]:4d} encoding {result["encoding"]}'
                )
        for name, group in account['groups'].items():
            print(
                f'{name:38} current {group["current_compressed_body_bytes"]:9d} '
                f'candidate {group["candidate_compressed_body_bytes"]:9d} reduction {group["reduction_percent"]}%'
            )


def git_commit():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/tzkt-latest.json')
    args = parser.parse_args()

    results = [measure_account(label, address) for label, address in ACCOUNTS]
    print_report(results)
    report = {
        'measured_at': datetime.now(UTC).isoformat(),
        'base_url': BASE,
        'git_commit': git_commit(),
        'metric': 'compressed response body bytes; excludes headers, TLS/TCP overhead, static assets and media',
        'accounts': results,
    }
    with open(args.output, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(f'\nwrote {args.output}')


if __name__ == '__main__':
    main()
