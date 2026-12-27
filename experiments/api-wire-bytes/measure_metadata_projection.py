#!/usr/bin/env python3
"""Measure wholesale versus projected TzKT token-metadata reads.

The primary endpoint metric is the exact response body as received with
Accept-Encoding: gzip. The comparison also accounts for the larger candidate
GET request target produced by nested select.values paths. Headers, TLS/TCP
framing, browser cache behavior, and unrelated application traffic excluded.
"""

import argparse
import gzip
import json
import statistics
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime

API_URL = 'https://kukai.api.tzkt.io/v1'
ACCOUNTS = {
    'empty': 'tz1aUxrUek1tSCP4pTPLrSNhYGSMdwyzuYTb',
    'small': 'tz2UGCaWcno2p8KnneQEuaVYQwynPGu4kDSu',
    'medium': 'tz1N9VWmcoARa9uzDdKqGx62r7gwujhNsgB3',
    'large': 'tz1ZQNJ2jb7WcoYjFaSsboAC6YUs1T577A95',
}
BASE_FIELDS = 'token.contract.address,token.tokenId,token.standard'
TOKEN_METADATA_JSON_FIELDS = [
    'name',
    'symbol',
    'Symbol',
    'decimals',
    'description',
    'artifactUri',
    'displayUri',
    'thumbnailUri',
    'isTransferable',
    'shouldPreferSymbol',
    'isBooleanAmount',
    'series',
    'Series',
    'ttl',
    'mintingTool',
    'formats',
    'icon',
    'tokenCategory',
    'artifact_uri',
    'display_uri',
    'thumbnail_uri',
    'is_transferable',
    'should_prefer_symbol',
    'is_boolean_amount',
    'minting_tool',
    'token_category',
]
INHERITED_FIELDS = BASE_FIELDS + ',token.metadata'
CANDIDATE_FIELDS = BASE_FIELDS + ',' + ','.join(f'token.metadata.{field}' for field in TOKEN_METADATA_JSON_FIELDS)
SINGLE_BASE_FIELDS = 'contract.address,tokenId,standard'
SINGLE_INHERITED_FIELDS = SINGLE_BASE_FIELDS + ',metadata'
SINGLE_CANDIDATE_FIELDS = SINGLE_BASE_FIELDS + ',' + ','.join(f'metadata.{field}' for field in TOKEN_METADATA_JSON_FIELDS)


def metadata_url(address, fields):
    query = urllib.parse.urlencode(
        {
            'account': address,
            'offset': 0,
            'limit': 10000,
            'balance.ne': 0,
            'select.values': fields,
        },
        safe=',',
    )
    return f'{API_URL}/tokens/balances?{query}'


def token_url(contract, token_id, fields):
    query = urllib.parse.urlencode(
        {
            'contract': contract,
            'tokenId': token_id,
            'limit': 1,
            'select.values': fields,
        },
        safe=',',
    )
    return f'{API_URL}/tokens?{query}'


def request_target_bytes(url, endpoint_path):
    return len(urllib.parse.urlsplit(url).query) + len(endpoint_path)


def fetch(url):
    request = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'kukai-wire-byte-measurement',
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip',
        },
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=120) as response:
        body = response.read()
        elapsed = time.perf_counter() - started
        encoding = response.headers.get('content-encoding')
        raw = gzip.decompress(body) if encoding == 'gzip' else body
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise TypeError('TzKT metadata response is not a list')
        return {
            'rows': rows,
            'row_count': len(rows),
            'compressed_body_bytes': len(body),
            'uncompressed_body_bytes': len(raw),
            'content_encoding': encoding,
            'elapsed_seconds': round(elapsed, 3),
        }


def validate_projection(inherited_rows, candidate_rows):
    inherited_by_key = {f'{row[0]}:{row[1]}': row for row in inherited_rows}
    candidate_by_key = {f'{row[0]}:{row[1]}': row for row in candidate_rows}
    mismatches = []
    if set(inherited_by_key) != set(candidate_by_key):
        mismatches.append({'kind': 'row-keys', 'inherited_only': len(set(inherited_by_key) - set(candidate_by_key))})
    for key in sorted(set(inherited_by_key) & set(candidate_by_key)):
        metadata = inherited_by_key[key][3] or {}
        candidate = candidate_by_key[key]
        for index, field in enumerate(TOKEN_METADATA_JSON_FIELDS, 3):
            expected = metadata.get(field)
            received = candidate[index] if index < len(candidate) else None
            if expected != received:
                mismatches.append({'token': key, 'field': field, 'expected': expected, 'received': received})
                if len(mismatches) >= 5:
                    return mismatches
    return mismatches


def reduction(before, after):
    if before == 0:
        return 0.0
    return round((before - after) * 100.0 / before, 2)


def measure_account(address, rounds):
    inherited_url = metadata_url(address, INHERITED_FIELDS)
    candidate_url = metadata_url(address, CANDIDATE_FIELDS)
    inherited_samples = []
    candidate_samples = []
    for round_index in range(rounds + 1):
        inherited_samples.append(fetch(inherited_url))
        candidate_samples.append(fetch(candidate_url))
    inherited = inherited_samples[-1]
    candidate = candidate_samples[-1]
    inherited_times = [sample['elapsed_seconds'] for sample in inherited_samples[1:]]
    candidate_times = [sample['elapsed_seconds'] for sample in candidate_samples[1:]]
    mismatches = validate_projection(inherited['rows'], candidate['rows'])
    if mismatches:
        raise RuntimeError(f'projected metadata diverges: {mismatches}')
    inherited_request_target_bytes = request_target_bytes(inherited_url, '/v1/tokens/balances?')
    candidate_request_target_bytes = request_target_bytes(candidate_url, '/v1/tokens/balances?')
    inherited_total = inherited['compressed_body_bytes'] + inherited_request_target_bytes
    candidate_total = candidate['compressed_body_bytes'] + candidate_request_target_bytes
    return {
        'row_count': candidate['row_count'],
        'semantic_validation': {
            'projected_values_match_inherited_rows': True,
            'compared_rows': len(inherited_by_key_safe(inherited['rows'])),
            'compared_fields_per_row': len(TOKEN_METADATA_JSON_FIELDS),
        },
        'inherited': public_measurement(inherited),
        'candidate': public_measurement(candidate),
        'request_target_bytes': {
            'inherited': inherited_request_target_bytes,
            'candidate': candidate_request_target_bytes,
            'increase': candidate_request_target_bytes - inherited_request_target_bytes,
        },
        'elapsed_seconds': {
            'inherited_samples': inherited_times,
            'candidate_samples': candidate_times,
            'inherited_median': round(statistics.median(inherited_times), 3),
            'candidate_median': round(statistics.median(candidate_times), 3),
        },
        'compressed_body_reduction_pct': reduction(inherited['compressed_body_bytes'], candidate['compressed_body_bytes']),
        'body_plus_request_target_reduction_pct': reduction(inherited_total, candidate_total),
    }


def measure_single_token(contract, token_id):
    inherited_url = token_url(contract, token_id, SINGLE_INHERITED_FIELDS)
    candidate_url = token_url(contract, token_id, SINGLE_CANDIDATE_FIELDS)
    inherited = fetch(inherited_url)
    candidate = fetch(candidate_url)
    if len(inherited['rows']) != 1 or len(candidate['rows']) != 1:
        raise RuntimeError(f'single-token metadata row count diverged for {contract}:{token_id}')
    metadata = inherited['rows'][0][3] or {}
    candidate_row = candidate['rows'][0]
    for index, field in enumerate(TOKEN_METADATA_JSON_FIELDS, 3):
        expected = metadata.get(field)
        received = candidate_row[index] if index < len(candidate_row) else None
        if expected != received:
            raise RuntimeError(f'single-token projected metadata diverged for {contract}:{token_id} field {field}')
    inherited_target = request_target_bytes(inherited_url, '/v1/tokens?')
    candidate_target = request_target_bytes(candidate_url, '/v1/tokens?')
    compressed_saved = inherited['compressed_body_bytes'] - candidate['compressed_body_bytes']
    target_increase = candidate_target - inherited_target
    return {
        'contract': contract,
        'token_id': str(token_id),
        'inherited_compressed_body_bytes': inherited['compressed_body_bytes'],
        'candidate_compressed_body_bytes': candidate['compressed_body_bytes'],
        'compressed_body_bytes_saved': compressed_saved,
        'request_target_bytes_increase': target_increase,
        'net_body_and_request_target_bytes_saved': compressed_saved - target_increase,
    }


def measure_single_token_samples(address, count):
    sample_rows = fetch(metadata_url(address, BASE_FIELDS))['rows'][:count]
    samples = []
    for row in sample_rows:
        samples.append(measure_single_token(row[0], row[1]))
    return {
        'sample_count': len(samples),
        'samples': samples,
        'compressed_body_bytes_saved': sum(sample['compressed_body_bytes_saved'] for sample in samples),
        'request_target_bytes_increase': sum(sample['request_target_bytes_increase'] for sample in samples),
        'net_body_and_request_target_bytes_saved': sum(sample['net_body_and_request_target_bytes_saved'] for sample in samples),
        'samples_with_net_savings': sum(1 for sample in samples if sample['net_body_and_request_target_bytes_saved'] > 0),
    }


def inherited_by_key_safe(rows):
    return {f'{row[0]}:{row[1]}': row for row in rows}


def public_measurement(measurement):
    return {
        key: measurement[key]
        for key in ('row_count', 'compressed_body_bytes', 'uncompressed_body_bytes', 'content_encoding', 'elapsed_seconds')
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/metadata-projection-wire-bytes.json')
    parser.add_argument('--rounds', type=int, default=2, help='measured rounds per side after one warm-up round')
    parser.add_argument('--single-sample-count', type=int, default=12, help='large-account tokens used for the single-lookup control; 0 skips it')
    args = parser.parse_args()
    if args.rounds < 1:
        raise RuntimeError('--rounds must be at least 1')
    if args.single_sample_count < 0:
        raise RuntimeError('--single-sample-count must be non-negative')

    accounts = {}
    for name, address in ACCOUNTS.items():
        accounts[name] = {'address': address, **measure_account(address, args.rounds)}

    result = {
        'measured_at': datetime.now(UTC).isoformat(),
        'endpoint': f'{API_URL}/tokens/balances',
        'metric': 'exact compressed response-body bytes with Accept-Encoding: gzip, plus GET request-target length accounting; headers and transport framing excluded',
        'projected_metadata_fields': TOKEN_METADATA_JSON_FIELDS,
        'accounts': accounts,
    }
    if args.single_sample_count:
        result['single_token_projection_control'] = {
            'endpoint': f'{API_URL}/tokens',
            'sample_source': f"first {args.single_sample_count} large-account portfolio rows",
            **measure_single_token_samples(ACCOUNTS['large'], args.single_sample_count),
        }
    with open(args.output, 'w', encoding='utf-8') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps({'output': args.output, 'measured_at': result['measured_at']}, indent=2))


if __name__ == '__main__':
    main()
