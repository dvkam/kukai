#!/usr/bin/env python3
"""Measure filtered versus unfiltered DipDup token mid-price polling."""

import argparse
import gzip
import json
import subprocess
import urllib.parse
import urllib.request
from datetime import UTC, datetime

DIPDUP = 'https://dex.dipdup.net/v1/graphql'
TZKT = 'https://kukai.api.tzkt.io/v1'
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
POLLS_PER_HOUR = 12
OXTZ = 'KT1TjnZYs5CGLbmV6yuW169P8Pnr9BiVwwjz'
ACCOUNTS = {
    'small': 'tz2UGCaWcno2p8KnneQEuaVYQwynPGu4kDSu',
    'medium': 'tz1N9VWmcoARa9uzDdKqGx62r7gwujhNsgB3',
    'large': 'tz1ZQNJ2jb7WcoYjFaSsboAC6YUs1T577A95',
}

LEGACY_QUERY = '''{
            token(where: {} offset: 0) {
              exchanges(where: {_not: {name: {_eq: "lb"}}}) {
                midPrice,
                sharesTotal,
                token {
                  address,
                  tokenId
                }
              }
      }}'''


def optimized_query(contracts=None, offset=0):
    where = '{}' if contracts is None else '{address: {_in: ' + json.dumps(contracts, separators=(',', ':')) + '}}'
    return '''{
            token(where: ''' + where + f''' order_by: {{id: asc}} offset: {offset} limit: 1000) {{
              address,
              tokenId,
              exchanges(where: {{_not: {{name: {{_eq: "lb"}}}}}} order_by: {{sharesTotal: desc_nulls_last}} limit: 1) {{
                midPrice
              }}
      }}}}'''


def exact_id_query(token_ids):
    where = '{id: {_in: ' + json.dumps(token_ids, separators=(',', ':')) + '}}'
    return '''{
            token(where: ''' + where + ''' order_by: {id: asc} offset: 0 limit: 1000) {
              address,
              tokenId,
              exchanges(where: {_not: {name: {_eq: "lb"}}} order_by: {sharesTotal: desc_nulls_last} limit: 1) {
                midPrice
              }
      }}'''


def read_response(response):
    body = response.read()
    raw = gzip.decompress(body) if response.headers.get('content-encoding') == 'gzip' else body
    return body, raw


def post_graphql(query):
    request_body = json.dumps({'query': query}).encode()
    request = urllib.request.Request(
        DIPDUP,
        data=request_body,
        headers={
            'Content-Type': 'application/json',
            'Accept-Encoding': 'gzip',
            'User-Agent': USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        compressed, raw = read_response(response)
    payload = json.loads(raw)
    rows = payload.get('data', {}).get('token') if isinstance(payload, dict) else None
    return {
        'request_body_bytes': len(request_body),
        'compressed_response_body_bytes': len(compressed),
        'raw_response_body_bytes': len(raw),
        'total_request_and_compressed_response_body_bytes': len(request_body) + len(compressed),
        'rows': len(rows) if isinstance(rows, list) else None,
        'errors': payload.get('errors') if isinstance(payload, dict) else None,
    }, rows


def get_held_token_pairs(address):
    fields = urllib.parse.quote('token.contract.address,token.tokenId', safe='.')
    path = f'/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&select.values={fields}'
    request = urllib.request.Request(TZKT + path, headers={'Accept-Encoding': 'gzip', 'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        _compressed, raw = read_response(response)
    payload = json.loads(raw)
    pairs = []
    if isinstance(payload, list):
        for row in payload:
            if isinstance(row, list) and len(row) >= 2 and isinstance(row[0], str) and row[0].startswith('KT1'):
                pairs.append((row[0], str(row[1])))
    return pairs


def truthy_number(value):
    try:
        return bool(float(value))
    except (TypeError, ValueError):
        return False


def legacy_exchange_rows(rows):
    result = {}
    for token in rows or []:
        best = None
        for exchange in token.get('exchanges') or []:
            choose = (
                truthy_number(exchange.get('sharesTotal'))
                and truthy_number((best or {}).get('sharesTotal'))
                and float(exchange.get('sharesTotal')) > float((best or {}).get('sharesTotal'))
            ) or (truthy_number(exchange.get('sharesTotal')) and not truthy_number((best or {}).get('sharesTotal')))
            if best is None or choose:
                best = exchange
        if best is None:
            continue
        token_info = best.get('token') or {}
        key = f"{token_info.get('address')}:{token_info.get('tokenId')}"
        mid_price = best.get('midPrice')
        if token_info.get('address') == OXTZ and token_info.get('tokenId') == 0:
            mid_price = '1'
        result[key] = mid_price if truthy_number(mid_price) else '0'
    return result


def optimized_exchange_rows(rows):
    result = {}
    for token in rows or []:
        exchanges = token.get('exchanges') or []
        if not exchanges:
            continue
        key = f"{token.get('address')}:{token.get('tokenId')}"
        mid_price = exchanges[0].get('midPrice')
        if token.get('address') == OXTZ and token.get('tokenId') == 0:
            mid_price = '1'
        result[key] = mid_price if truthy_number(mid_price) else '0'
    return result


def reduction(before, after):
    return round((1 - after / before) * 100, 2) if before else None


def git_commit():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def endpoint_bytes(endpoint):
    return endpoint['total_request_and_compressed_response_body_bytes']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/dipdup-prices-latest.json')
    parser.add_argument('--skip-exact-alternative', action='store_true', help='skip the potentially large exact-token-id comparison queries')
    args = parser.parse_args()

    legacy_endpoint, legacy_rows = post_graphql(LEGACY_QUERY)
    optimized_unfiltered_endpoint, optimized_unfiltered_rows = post_graphql(optimized_query())
    legacy_by_key = legacy_exchange_rows(legacy_rows)
    optimized_by_key = optimized_exchange_rows(optimized_unfiltered_rows)
    optimized_vs_legacy_mismatches = sorted(
        key for key in set(legacy_by_key) & set(optimized_by_key) if legacy_by_key[key] != optimized_by_key[key]
    )

    account_results = {}
    for label, address in ACCOUNTS.items():
        pairs = get_held_token_pairs(address)
        contracts = sorted({contract for contract, _token_id in pairs})
        held_keys = {f'{contract}:{token_id}' for contract, token_id in pairs}
        filtered_endpoint, filtered_rows = post_graphql(optimized_query(contracts))
        filtered_by_key = optimized_exchange_rows(filtered_rows)
        expected_contract_keys = {key for key in optimized_by_key if key.split(':', 1)[0] in contracts}
        mismatches = [
            key
            for key, row in filtered_by_key.items()
            if key in optimized_by_key and row != optimized_by_key[key]
        ]
        result = {
            'address': address,
            'balance_rows': len(pairs),
            'unique_contracts': len(contracts),
            'filtered_endpoint': filtered_endpoint,
            'validation': {
                'filtered_rows': len(filtered_by_key),
                'filtered_keys_missing_from_unfiltered_scan': sorted(key for key in filtered_by_key if key not in optimized_by_key),
                'unfiltered_contract_keys_missing_from_filtered_scan': sorted(expected_contract_keys - set(filtered_by_key)),
                'changed_price_rows_between_live_queries': len(mismatches),
                'held_pairs_present_in_unfiltered_scan': len(held_keys & set(optimized_by_key)),
            },
        }
        before = endpoint_bytes(legacy_endpoint)
        after = endpoint_bytes(filtered_endpoint)
        result['per_poll_reduction_percent_vs_legacy_unfiltered'] = reduction(before, after)
        result['hourly_savings_bytes_at_12_polls_vs_legacy_unfiltered'] = (before - after) * POLLS_PER_HOUR
        result['per_poll_reduction_percent_vs_optimized_unfiltered'] = reduction(endpoint_bytes(optimized_unfiltered_endpoint), after)

        if not args.skip_exact_alternative:
            exact_ids = sorted(f'{contract}_{token_id}' for contract, token_id in pairs)
            exact_endpoint, exact_rows = post_graphql(exact_id_query(exact_ids))
            exact_by_key = optimized_exchange_rows(exact_rows)
            expected_exact_keys = held_keys & set(optimized_by_key)
            result['exact_token_id_alternative'] = {
                'endpoint': exact_endpoint,
                'missing_held_keys': sorted(expected_exact_keys - set(exact_by_key)),
                'per_poll_reduction_percent_vs_legacy_unfiltered': reduction(before, endpoint_bytes(exact_endpoint)),
                'request_bytes_minus_filtered_request_bytes': exact_endpoint['request_body_bytes'] - filtered_endpoint['request_body_bytes'],
            }
        account_results[label] = result

    zero_before = endpoint_bytes(legacy_endpoint)
    report = {
        'measured_at': datetime.now(UTC).isoformat(),
        'git_commit': git_commit(),
        'metric': 'raw GraphQL POST body bytes plus compressed response-body bytes as received with gzip negotiation; headers and transport framing excluded',
        'polls_per_hour': POLLS_PER_HOUR,
        'legacy_unfiltered_endpoint': legacy_endpoint,
        'optimized_unfiltered_endpoint': optimized_unfiltered_endpoint,
        'selection_semantics_validation': {
            'legacy_rows': len(legacy_by_key),
            'optimized_rows': len(optimized_by_key),
            'key_sets_equal': set(legacy_by_key) == set(optimized_by_key),
            'changed_or_mismatched_price_rows_between_live_queries': optimized_vs_legacy_mismatches,
        },
        'zero_token_wallet': {
            'candidate_bytes_per_poll': 0,
            'per_poll_reduction_percent': reduction(zero_before, 0),
            'hourly_savings_bytes_at_12_polls': zero_before * POLLS_PER_HOUR,
        },
        'account_shaped_filtered_wallets': account_results,
    }
    with open(args.output, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')

    print(f"legacy unfiltered: {zero_before} B/poll")
    print(f"optimized unfiltered: {endpoint_bytes(optimized_unfiltered_endpoint)} B/poll")
    print(f"zero-token candidate: 0 B/poll ({report['zero_token_wallet']['per_poll_reduction_percent']}% reduction)")
    for label, result in account_results.items():
        endpoint = result['filtered_endpoint']
        exact = result.get('exact_token_id_alternative')
        exact_text = f", exact-id alternative {endpoint_bytes(exact['endpoint'])} B" if exact else ''
        print(
            f"{label}: {endpoint_bytes(endpoint)} B/poll "
            f"({result['per_poll_reduction_percent_vs_legacy_unfiltered']}% reduction, "
            f"{result['unique_contracts']} contracts, {endpoint['rows']} rows{exact_text})"
        )
    print(f"wrote {args.output}")


if __name__ == '__main__':
    main()
