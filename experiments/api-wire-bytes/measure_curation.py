#!/usr/bin/env python3
"""Measure Kukai Explore/Discover curation polling response bytes.

The script uses only Python's standard library. It records exact response-body
bytes as received with Accept-Encoding: gzip. GET request headers, HTTP/2
HPACK, TLS/TCP framing, browser cache behavior, static assets, media, and
WebSockets are excluded. Because these endpoints are GET requests with no
request body, eliminating a poll also saves request bytes not counted here;
steady-state reductions are therefore conservative.
"""

import argparse
import gzip
import json
import time
import urllib.request

POLLS_PER_HOUR = 12
ENDPOINTS = {
    'explore': 'https://services.kukai.app/v2/explore',
    'discover': 'https://services.kukai.app/v4/discover?all=true',
}


def get(url):
    request = urllib.request.Request(
        url,
        headers={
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
            'status': response.status,
            'compressed_body_bytes': len(body),
            'uncompressed_body_bytes': len(raw),
            'content_encoding': encoding,
        }


def validate_explore(payload):
    try:
        environment = payload.get('data', {}).get('environment', {})
        mainnet = environment.get('mainnet', {})
        ghostnet = environment.get('ghostnet', {})
        return all(
            isinstance(section.get(key), list)
            for section in (mainnet, ghostnet)
            for key in ('blockList', 'contractAliases', 'model3DAllowList')
        ) and isinstance(payload.get('signature'), str)
    except (AttributeError, TypeError):
        return False


def validate_discover(payload):
    if not isinstance(payload, dict):
        return False
    categories = payload.get('data')
    return (
        isinstance(categories, list)
        and any(
            isinstance(category, dict) and isinstance(category.get('items'), list) and category.get('items')
            for category in categories
            if isinstance(category, dict) and category.get('title') == 'All'
        )
        and isinstance(payload.get('signature'), str)
    )


def pct_reduction(before, after):
    return round((1 - after / before) * 100, 2) if before else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=None)
    args = parser.parse_args()

    measurements = {}
    for name, url in ENDPOINTS.items():
        measurement = get(url)
        measurement['url'] = url
        measurements[name] = measurement

    explore = measurements['explore']
    discover = measurements['discover']
    explore.update(
        {
            'schema_valid': validate_explore(explore['json']),
            'signature': explore['json'].get('signature'),
        }
    )
    discover_categories = discover['json'].get('data') if isinstance(discover['json'], dict) else None
    if isinstance(discover_categories, list):
        all_items = next(
            (
                category.get('items')
                for category in discover_categories
                if isinstance(category, dict) and category.get('title') == 'All'
            ),
            None,
        )
    else:
        all_items = None
    discover.update(
        {
            'schema_valid': validate_discover(discover['json']),
            'signature': discover['json'].get('signature') if isinstance(discover['json'], dict) else None,
            'all_item_count': len(all_items) if isinstance(all_items, list) else None,
        }
    )
    for measurement in measurements.values():
        measurement.pop('json')

    explore_bytes = measurements['explore']['compressed_body_bytes']
    discover_bytes = measurements['discover']['compressed_body_bytes']
    legacy_poll = explore_bytes + discover_bytes
    legacy_hour = legacy_poll * POLLS_PER_HOUR
    candidate_hour = explore_bytes * POLLS_PER_HOUR
    cold_legacy = legacy_poll
    cold_candidate = explore_bytes

    result = {
        'measured_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'metric': 'response-body bytes as received with Accept-Encoding: gzip; GET request headers/bodies, HPACK, TLS/TCP framing, browser cache behavior, static assets, media, and WebSockets are excluded',
        'polls_per_hour_inherited': POLLS_PER_HOUR,
        'candidate_refresh_seconds': {
            'explore': 60,
            'discover': 3600,
        },
        'endpoints': measurements,
        'legacy_background_poll': {
            'requests': 2,
            'compressed_body_bytes': legacy_poll,
        },
        'steady_state_hour': {
            'legacy': {
                'requests': POLLS_PER_HOUR * 2,
                'compressed_body_bytes': legacy_hour,
            },
            'candidate': {
                'requests': POLLS_PER_HOUR,
                'compressed_body_bytes': candidate_hour,
                'note': 'Explore still refreshes on every five-minute background poll to keep the scam blocklist current; the one-minute gate only deduplicates quick reloads/extra calls. Discover has no background request.',
            },
            'compressed_body_reduction_pct': pct_reduction(legacy_hour, candidate_hour),
        },
        'cold_session_first_poll': {
            'legacy': {
                'requests': 2,
                'compressed_body_bytes': cold_legacy,
            },
            'candidate': {
                'requests': 1,
                'compressed_body_bytes': cold_candidate,
            },
            'compressed_body_reduction_pct': pct_reduction(cold_legacy, cold_candidate),
        },
        'warm_session_within_ttl': {
            'legacy_first_poll_compressed_body_bytes': legacy_poll,
            'candidate_first_poll_compressed_body_bytes': 0,
            'compressed_body_reduction_pct': 100.0,
        },
        'on_demand_discover_open': {
            'compressed_body_bytes': discover_bytes,
            'note': 'unchanged response cost when a user opens/auto-opens Discover; it is no longer paid repeatedly in the background',
        },
    }

    output = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as file:
            file.write(output + '\n')
    print(output)


if __name__ == '__main__':
    main()
