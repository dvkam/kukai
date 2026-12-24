#!/usr/bin/env python3
"""Measure Baking Bad delegate-list and single-baker response bytes.

The script uses only Python's standard library. It records exact response-body
bytes as received with Accept-Encoding: gzip. GET request headers, HTTP/2
HPACK, TLS/TCP framing, browser cache behavior, static assets, media, and
WebSockets are excluded. Because these endpoints are GET requests with no
request body, eliminating a request also saves request bytes not counted here;
startup reductions are therefore conservative.
"""

import argparse
import gzip
import json
import time
import urllib.request

BASE_URL = 'https://api.baking-bad.org/v3'


def get(path):
    url = BASE_URL + path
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
            'url': url,
            'status': response.status,
            'compressed_body_bytes': len(body),
            'uncompressed_body_bytes': len(raw),
            'content_encoding': encoding,
        }


def pct_reduction(before, after):
    return round((1 - after / before) * 100, 2) if before else None


def valid_baker_list(payload):
    return (
        isinstance(payload, list)
        and bool(payload)
        and all(isinstance(baker, dict) and isinstance(baker.get('address'), str) for baker in payload[:20])
    )


def valid_single_baker(payload, address):
    return isinstance(payload, dict) and payload.get('address') == address and isinstance(payload.get('name'), str)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=None)
    args = parser.parse_args()

    full = get('/bakers')
    bakers = full['json']
    if not valid_baker_list(bakers):
        raise TypeError('Malformed Baking Bad baker-list response')
    active = next((baker for baker in bakers if baker.get('status') == 'active'), bakers[0])
    address = active['address']
    single = get(f'/bakers/{address}')

    measurements = {
        'all_bakers': {
            key: value for key, value in full.items() if key != 'json'
        },
        'single_baker': {
            key: value for key, value in single.items() if key != 'json'
        },
    }
    measurements['all_bakers'].update(
        {
            'schema_valid': True,
            'baker_count': len(bakers),
        }
    )
    measurements['single_baker'].update(
        {
            'schema_valid': valid_single_baker(single['json'], address),
            'address': address,
            'name': single['json'].get('name') if isinstance(single['json'], dict) else None,
        }
    )

    all_bytes = measurements['all_bakers']['compressed_body_bytes']
    single_bytes = measurements['single_baker']['compressed_body_bytes']
    result = {
        'measured_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'metric': 'response-body bytes as received with Accept-Encoding: gzip; GET request headers/bodies, HPACK, TLS/TCP framing, browser cache behavior, static assets, media, and WebSockets are excluded',
        'endpoints': measurements,
        'startup_scenarios': {
            'legacy_authenticated_nonembedded_session': {
                'requests': 1,
                'compressed_body_bytes': all_bytes,
                'note': 'inherited DelegateService fetched /v3/bakers when first constructed outside embedded routes',
            },
            'candidate_undelegated_account': {
                'requests': 0,
                'compressed_body_bytes': 0,
                'compressed_body_reduction_pct': 100.0,
            },
            'candidate_delegated_account': {
                'requests': 1,
                'compressed_body_bytes': single_bytes,
                'compressed_body_reduction_pct': pct_reduction(all_bytes, single_bytes),
                'note': 'the header resolves only the account baker through /v3/bakers/{address}',
            },
            'logged_out_startup': {
                'legacy_compressed_body_bytes': 0,
                'candidate_compressed_body_bytes': 0,
                'compressed_body_reduction_pct': 0.0,
                'note': 'no account-dependent delegate metadata is needed before login in either implementation',
            },
        },
        'first_stakers_or_delegate_page_open': {
            'requests': 1,
            'compressed_body_bytes': all_bytes,
            'compressed_body_reduction_pct': 0.0,
            'note': 'the full list is unchanged when the user opens a view that needs it; the cost is deferred rather than removed',
        },
    }

    output = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as file:
            file.write(output + '\n')
    print(output)


if __name__ == '__main__':
    main()
