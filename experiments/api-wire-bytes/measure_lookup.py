#!/usr/bin/env python3
"""Measure inherited and candidate Tezos Domains lookup traffic.

The endpoint metric is exact JSON request-body bytes plus exact response-body
bytes as received with Accept-Encoding: gzip. It excludes headers, TLS/TCP
framing, browser cache behavior, and other application traffic.
"""

import argparse
import gzip
import json
import time
import urllib.request
from datetime import UTC, datetime

API_URL = 'https://api.tezos.domains/graphql'
DOMAIN_SAMPLE_QUERY = '{domains(first: 30) {items {address}}}'


def compact_json(value):
    return json.dumps(value, separators=(',', ':'))


def reverse_query(addresses, include_id):
    selection = 'id, name' if include_id else 'name'
    pagination = '' if include_id else ', first: 50'
    return (
        '{reverseRecords(where: {address: {in: '
        + compact_json(addresses)
        + '}}'
        + pagination
        + ') {items {address domain: domain {'
        + selection
        + '}}}}'
    )


def post(query):
    payload = compact_json({'query': query}).encode()
    request = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip',
            'Origin': 'https://kukai.app',
            'Referer': 'https://kukai.app/',
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
        encoding = response.headers.get('content-encoding')
        raw = gzip.decompress(body) if encoding == 'gzip' else body
        decoded = json.loads(raw)
        if decoded.get('errors'):
            raise RuntimeError(f'Tezos Domains GraphQL errors: {decoded["errors"]}')
        return {
            'json': decoded,
            'request_body_bytes': len(payload),
            'compressed_body_bytes': len(body),
            'uncompressed_body_bytes': len(raw),
            'content_encoding': encoding,
        }


def names_by_address(measurement):
    rows = measurement['json'].get('data', {}).get('reverseRecords', {}).get('items', [])
    return {row['address']: row.get('domain', {}).get('name') for row in rows if row.get('address') and row.get('domain')}


def measure_pair(addresses):
    inherited = post(reverse_query(addresses, include_id=True))
    candidate = post(reverse_query(addresses, include_id=False))
    if names_by_address(inherited) != names_by_address(candidate):
        raise RuntimeError('inherited and candidate reverse-record names diverge')
    return inherited, candidate


def body_totals(measurement):
    return measurement['request_body_bytes'] + measurement['compressed_body_bytes']


def repeated(measurement, count):
    return {
        'requests': count,
        'request_body_bytes': measurement['request_body_bytes'] * count,
        'compressed_body_bytes': measurement['compressed_body_bytes'] * count,
        'body_total_bytes': body_totals(measurement) * count,
    }


def reduction(before, after):
    if before == 0:
        return 0.0
    return round((before - after) * 100.0 / before, 2)


def compare_repeated(inherited, candidate, inherited_count, candidate_count):
    before = repeated(inherited, inherited_count)
    after = repeated(candidate, candidate_count)
    return {
        'inherited': before,
        'candidate': after,
        'body_total_reduction_pct': reduction(before['body_total_bytes'], after['body_total_bytes']),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='experiments/api-wire-bytes/lookup-wire-bytes.json')
    args = parser.parse_args()

    sample = post(DOMAIN_SAMPLE_QUERY)
    sample_rows = sample['json'].get('data', {}).get('domains', {}).get('items', [])
    addresses = []
    for row in sample_rows:
        address = row.get('address')
        if address and address not in addresses:
            addresses.append(address)
    if len(addresses) < 10:
        raise RuntimeError('domain sample returned fewer than 10 unique addresses')
    probe_addresses = addresses[:15]
    addresses = addresses[:10]
    one_address = addresses[:1]

    single_inherited, single_candidate = measure_pair(one_address)
    wallet_inherited, wallet_candidate = measure_pair(addresses)
    pagination_probe = post(reverse_query(probe_addresses, include_id=False))
    pagination_probe_rows = len(names_by_address(pagination_probe))
    if pagination_probe_rows <= 10:
        raise RuntimeError('candidate reverse-record query did not exceed the legacy ten-row page')
    duplicated = [addresses[0]] * 10
    duplicate_inherited = post(reverse_query(duplicated, include_id=True))
    duplicate_candidate = post(reverse_query(one_address, include_id=False))
    if names_by_address(duplicate_inherited) != names_by_address(duplicate_candidate):
        raise RuntimeError('duplicate inherited and candidate reverse-record names diverge')

    result = {
        'measured_at': datetime.now(UTC).isoformat(),
        'endpoint': API_URL,
        'metric': 'exact JSON request-body bytes plus compressed response-body bytes; headers and transport framing excluded',
        'sampled_addresses': addresses,
        'semantic_validation': {
            'reverse_record_names_equal': True,
            'single_rows': len(names_by_address(single_candidate)),
            'ten_wallet_rows': len(names_by_address(wallet_candidate)),
            'pagination_probe_rows': pagination_probe_rows,
        },
        'single_lookup': {
            'inherited': single_inherited,
            'candidate': single_candidate,
            'body_total_reduction_pct': reduction(body_totals(single_inherited), body_totals(single_candidate)),
        },
        'one_hour_wallet_recheck': {
            'one_address': compare_repeated(single_inherited, single_candidate, 12, 1),
            'ten_addresses': compare_repeated(wallet_inherited, wallet_candidate, 12, 1),
            'model': 'legacy force-rechecks every five minutes (12/hour); candidate refreshes successful wallet lookups at most once/hour in a live session',
        },
        'duplicate_counterparty_batch': {
            'inherited': duplicate_inherited,
            'candidate': duplicate_candidate,
            'body_total_reduction_pct': reduction(body_totals(duplicate_inherited), body_totals(duplicate_candidate)),
            'model': 'ten activity rows for the same counterparty are collected in one 100ms batch; legacy repeats the address ten times in the GraphQL request, candidate deduplicates it',
        },
        'overlapping_duplicate_lookups': {
            'inherited': repeated(single_inherited, 2),
            'candidate': repeated(single_candidate, 1),
            'body_total_reduction_pct': reduction(body_totals(single_inherited) * 2, body_totals(single_candidate)),
            'model': 'legacy pendingLookups becomes NaN and permits a second overlapping HTTP request; candidate initializes the counter so the second logical lookup is skipped',
        },
    }

    with open(args.output, 'w', encoding='utf-8') as output:
        json.dump(result, output, indent=2)
        output.write('\n')

    print(json.dumps({'output': args.output, 'measured_at': result['measured_at'], 'scenarios': list(result.keys())}, indent=2))
    time.sleep(0)


if __name__ == '__main__':
    main()
