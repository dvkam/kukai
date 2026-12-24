#!/usr/bin/env python3
"""Measure inherited and candidate Liquidity Baking chart GraphQL bodies.

The script uses only Python's standard library. It records request-body bytes and
exact response-body bytes as received with Accept-Encoding: gzip. This is an
endpoint-level API proxy metric, not complete L3/L4 network wire bytes.
"""

import argparse
import gzip
import json
import time
import urllib.request

API_URL = 'https://dex.dipdup.net/v1/graphql'
EXCHANGE_ID = 'KT1TxqZ8QtKvLu3V3JH7Gx58n7Co8pgtpQU5'
TZBTC_TOKEN_ID = 'KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn_0'
SERIES_LIMITS = {'day': 25, 'week': 168, 'month': 32, 'year': 365}


def post(query):
    payload = json.dumps({'query': query}, separators=(',', ':')).encode()
    request = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip',
            'Origin': 'http://localhost:4200',
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
        encoding = response.headers.get('content-encoding')
        raw = gzip.decompress(body) if encoding == 'gzip' else body
        return {
            'json': json.loads(raw),
            'request_body_bytes': len(payload),
            'compressed_body_bytes': len(body),
            'uncompressed_body_bytes': len(raw),
            'content_encoding': encoding,
        }


def quote_table(series):
    return 'quotes1d' if series in ('month', 'year') else 'quotes1h'


def current_quote_query(series, offset):
    table = quote_table(series)
    return (
        '{ %s(offset: %d limit: 100 where: {exchangeId:{_eq: "%s"} tokenId: {_eq: "%s"}, close: {_is_null: false}}) { close } }'
        % (table, offset, EXCHANGE_ID, TZBTC_TOKEN_ID)
    )


def candidate_quote_query(series):
    table = quote_table(series)
    return (
        '{ %s(order_by: {bucket: desc} limit: %d where: {exchangeId:{_eq: "%s"} tokenId: {_eq: "%s"}, close: {_is_null: false}}) { close } }'
        % (table, SERIES_LIMITS[series], EXCHANGE_ID, TZBTC_TOKEN_ID)
    )


def current_quotes(series, offset=0, rows=None, measurements=None):
    if rows is None:
        rows = []
    if measurements is None:
        measurements = []
    table = quote_table(series)
    measurement = post(current_quote_query(series, offset))
    measurements.append(measurement)
    page = measurement['json'].get('data', {}).get(table) or []
    rows = rows + page
    if series in ('week', 'year') and len(page) == 100:
        return current_quotes(series, offset + 100, rows, measurements)
    return rows, measurements


def candidate_quotes(series):
    table = quote_table(series)
    measurement = post(candidate_quote_query(series))
    return measurement['json'].get('data', {}).get(table) or [], [measurement]


def current_stats():
    query = (
        '{  stats1d(\n'
        '        where: {exchangeId: {_eq: "%s"}, bucket: {_is_null: false}, tvlUsd: {_is_null: false}}\n'
        '      ) {\n'
        '        bucket\n'
        '        exchangeId\n'
        '        interactions\n'
        '        sharePx\n'
        '        sharePxBtc\n'
        '        sharePxUsd\n'
        '        tvl\n'
        '        tvlBtc\n'
        '        tvlUsd\n'
        '        users\n'
        '      }}' % EXCHANGE_ID
    )
    measurement = post(query)
    return measurement['json'].get('data', {}).get('stats1d') or [], [measurement]


def candidate_stats():
    query = (
        '{stats1d(order_by: {bucket: desc} limit: 365 where: {exchangeId: {_eq: "%s"}, bucket: {_is_null: false}, tvlUsd: {_is_null: false}}) { tvlUsd }}'
        % EXCHANGE_ID
    )
    measurement = post(query)
    return measurement['json'].get('data', {}).get('stats1d') or [], [measurement]


def totals(measurements):
    return {
        'calls': len(measurements),
        'request_body_bytes': sum(item['request_body_bytes'] for item in measurements),
        'compressed_body_bytes': sum(item['compressed_body_bytes'] for item in measurements),
        'uncompressed_body_bytes': sum(item['uncompressed_body_bytes'] for item in measurements),
    }


def scaled(measurement_totals, factor):
    return {
        'calls': measurement_totals['calls'] * factor,
        'request_body_bytes': measurement_totals['request_body_bytes'] * factor,
        'compressed_body_bytes': measurement_totals['compressed_body_bytes'] * factor,
        'uncompressed_body_bytes': measurement_totals['uncompressed_body_bytes'] * factor,
    }


def add_totals(items):
    keys = ('calls', 'request_body_bytes', 'compressed_body_bytes', 'uncompressed_body_bytes')
    return {key: sum(item[key] for item in items) for key in keys}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=None)
    args = parser.parse_args()

    result = {
        'measured_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'endpoint': API_URL,
        'metric': 'request-body bytes and response-body bytes as received with Accept-Encoding: gzip; headers, HPACK, TLS/TCP framing, browser cache behavior, and WebSockets are excluded',
        'series': {},
    }

    current_modal_parts = []
    candidate_modal_parts = []
    for series in ('day', 'week', 'month', 'year'):
        current_rows, current_measurements = current_quotes(series)
        candidate_rows, candidate_measurements = candidate_quotes(series)
        consumed = SERIES_LIMITS[series]
        result['series'][series] = {
            'current_rows': len(current_rows),
            'candidate_rows': len(candidate_rows),
            'consumed_rows_equal': current_rows[:consumed] == candidate_rows[:consumed],
            'current': totals(current_measurements),
            'candidate': totals(candidate_measurements),
        }
        current_modal_parts.append(result['series'][series]['current'])
        candidate_modal_parts.append(result['series'][series]['candidate'])

    current_rows, current_measurements = current_stats()
    candidate_rows, candidate_measurements = candidate_stats()
    result['stats'] = {
        'current_rows': len(current_rows),
        'candidate_rows': len(candidate_rows),
        'consumed_tvl_usd_equal': [row.get('tvlUsd') for row in current_rows[:365]]
        == [row.get('tvlUsd') for row in candidate_rows[:365]],
        'current': totals(current_measurements),
        'candidate': totals(candidate_measurements),
    }

    # initChartsMobile/Desktop starts four series concurrently. How often the
    # inherited implementation duplicated stats depends on network timing: the
    # cache was populated only after a response, and day/month usually reached
    # stats before the longer week/year quote chains. Model the boundaries and
    # the common two-request race instead of presenting one duplicate count as
    # deterministic. The candidate always shares one stats request.
    current_quotes_total = add_totals(current_modal_parts)
    candidate_modal_total = add_totals(candidate_modal_parts + [result['stats']['candidate']])
    scenarios = {}
    for name, duplicates, description in (
        ('no_inherited_race', 1, 'lower bound: only the first series misses the inherited stats cache'),
        ('typical_day_month_race', 2, 'typical race: the concurrent one-request day and month chains both miss the inherited stats cache'),
        ('worst_case_four_way_race', 4, 'upper bound: all four series reach stats before the first inherited response populates the cache'),
    ):
        current_total = add_totals([current_quotes_total, scaled(result['stats']['current'], duplicates)])
        current_compressed = current_total['compressed_body_bytes']
        candidate_compressed = candidate_modal_total['compressed_body_bytes']
        scenarios[name] = {
            'description': description,
            'inherited_stats_requests': duplicates,
            'current': current_total,
            'candidate': candidate_modal_total,
            'compressed_body_reduction_pct': round((1 - candidate_compressed / current_compressed) * 100, 2) if current_compressed else None,
        }
    result['modal_open_four_series'] = {
        'candidate': candidate_modal_total,
        'inherited_stats_request_scenarios': scenarios,
        'note': 'derived from measured per-query bodies; the inherited duplicate stats count is timing-dependent, while the candidate deduplicates stats to one request',
    }

    output = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as file:
            file.write(output + '\n')
    print(output)


if __name__ == '__main__':
    main()
