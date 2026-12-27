#!/usr/bin/env python3
"""Audit whether TzKT image/application metadata predicts the media proxy renderer class.

The implementation only trusts image/* and application/* metadata. Both classes use the
same image renderer in AssetComponent, so this audit compares renderer classes rather
than exact codecs. unknown and image/gif metadata are excluded because the implementation
still probes them; audio, video and model metadata are excluded for the same reason.
"""

import gzip
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

BASE = 'https://kukai.api.tzkt.io/v1'
ACCOUNTS = [
    ('small', 'tz2UGCaWcno2p8KnneQEuaVYQwynPGu4kDSu'),
    ('medium', 'tz1N9VWmcoARa9uzDdKqGx62r7gwujhNsgB3'),
    ('large', 'tz1ZQNJ2jb7WcoYjFaSsboAC6YUs1T577A95'),
]
FIELDS = 'token.contract.address,token.tokenId,token.standard,token.metadata'
SAMPLE_SIZE = 120
USER_AGENT = 'kukai-wire-metadata-audit'


def fetch_json(url):
    request = urllib.request.Request(url, headers={'Accept-Encoding': 'gzip', 'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read()
        if response.headers.get('content-encoding') == 'gzip':
            data = gzip.decompress(data)
    return json.loads(data)


def camel_metadata(metadata):
    converted = {}
    for key, value in metadata.items():
        parts = key.split('_')
        converted[parts[0] + ''.join(part.capitalize() for part in parts[1:])] = value
    return converted


def renderer_class(mime_type):
    if not mime_type:
        return 'missing'
    if mime_type.startswith(('image/', 'application/')):
        return 'image-renderer'
    for prefix in ('video/', 'audio/', 'model/'):
        if mime_type.startswith(prefix):
            return prefix[:-1]
    return 'other'


def proxy_url(uri):
    if uri.startswith('ipfs://'):
        return 'https://data.mantodev.com/media/medium/ipfs/' + uri[7:]
    if uri.startswith('https://imagedelivery.net/X6w5bi3ztwg4T4f6LG8s0Q'):
        return uri
    if uri.startswith('https://'):
        return 'https://data.mantodev.com/media/medium/web/' + uri[8:]
    return None


def collect_candidates():
    candidates = []
    seen = set()
    selected = 'select.values=' + urllib.parse.quote(FIELDS, safe='.')
    for account_label, address in ACCOUNTS:
        rows = fetch_json(f'{BASE}/tokens/balances?account={address}&offset=0&limit=10000&balance.ne=0&{selected}')
        for row in rows:
            contract, token_id, _standard, metadata = row
            if not isinstance(metadata, dict):
                continue
            metadata = camel_metadata(metadata)
            formats = metadata.get('formats') or []
            if isinstance(formats, str):
                try:
                    formats = json.loads(formats)
                except (json.JSONDecodeError, TypeError):
                    formats = []
            for key in ('displayUri', 'thumbnailUri', 'artifactUri'):
                uri = metadata.get(key)
                if isinstance(uri, dict):
                    uri = uri.get('uri')
                if not isinstance(uri, str) or not uri.startswith(('ipfs://', 'https://')):
                    continue
                metadata_mime = 'unknown'
                for fmt in formats if isinstance(formats, list) else []:
                    if isinstance(fmt, dict) and fmt.get('uri') == uri and fmt.get('mimeType'):
                        metadata_mime = fmt['mimeType'].lower()
                        break
                if renderer_class(metadata_mime) != 'image-renderer' or metadata_mime in ('unknown', 'image/gif'):
                    continue
                url = proxy_url(uri)
                dedupe_key = (url, metadata_mime)
                if url and dedupe_key not in seen:
                    seen.add(dedupe_key)
                    candidates.append(
                        {
                            'account': account_label,
                            'token': f'{contract}:{token_id}',
                            'assetKey': key,
                            'uri': uri,
                            'proxyUrl': url,
                            'metadataMimeType': metadata_mime,
                        }
                    )
    return candidates


def check_candidate(candidate):
    request = urllib.request.Request(candidate['proxyUrl'], headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            actual = (response.headers.get('content-type') or '').split(';')[0].strip().lower()
            status = response.status
            # Close without consuming the body; only response headers are needed.
        return {**candidate, 'status': status, 'actualMimeType': actual}
    except OSError as error:
        return {**candidate, 'status': None, 'actualMimeType': None, 'error': type(error).__name__}


def main():
    candidates = collect_candidates()
    if len(candidates) > SAMPLE_SIZE:
        step = len(candidates) / SAMPLE_SIZE
        sample = [candidates[int(i * step)] for i in range(SAMPLE_SIZE)]
    else:
        sample = candidates

    results = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(check_candidate, candidate) for candidate in sample]
        for future in as_completed(futures):
            results.append(future.result())

    matches = []
    mismatches = []
    errors = []
    for result in results:
        expected = renderer_class(result['metadataMimeType'])
        actual = renderer_class(result.get('actualMimeType'))
        if result['status'] != 200 or not result.get('actualMimeType'):
            errors.append(result)
        elif actual == expected:
            matches.append(result)
        else:
            mismatches.append({**result, 'expectedRendererClass': expected, 'actualRendererClass': actual})

    comparable = len(matches) + len(mismatches)
    report = {
        'measuredAt': datetime.now(UTC).isoformat(),
        'methodology': (
            'Evenly sampled unique format-backed image/application asset URIs from the small, medium and large benchmark wallets. '
            'For each URI, the live medium media-proxy response Content-Type is compared by renderer class. unknown and image/gif '
            'metadata remain probed by the implementation and are excluded. Only headers are consumed.'
        ),
        'accounts': [{'label': label, 'address': address} for label, address in ACCOUNTS],
        'candidateCount': len(candidates),
        'sampleCount': len(sample),
        'summary': {
            'matches': len(matches),
            'mismatches': len(mismatches),
            'errors': len(errors),
            'comparable': comparable,
            'matchPct': (100 * len(matches) / comparable) if comparable else None,
        },
        'mismatches': [
            {
                'token': row['token'],
                'assetKey': row['assetKey'],
                'metadataMimeType': row['metadataMimeType'],
                'actualMimeType': row['actualMimeType'],
                'uri': row['uri'],
            }
            for row in sorted(mismatches, key=lambda row: row['token'])
        ],
        'errors': [
            {
                'token': row['token'],
                'assetKey': row['assetKey'],
                'metadataMimeType': row['metadataMimeType'],
                'status': row['status'],
                'error': row.get('error'),
                'uri': row['uri'],
            }
            for row in sorted(errors, key=lambda row: row['token'])
        ],
    }
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
