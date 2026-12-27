#!/usr/bin/env python3
"""Audit whether format-backed non-audio metadata correctly excludes raw audio artifacts.

The optimized audio-only detector probes `artifactAsset` at size raw. This audit therefore
checks artifact URIs through the same raw media URLs. unknown, image/gif and ambiguous application container metadata are
excluded because the implementation still probes them. Audio metadata is excluded because
the implementation still probes it for the exact type. Model metadata is excluded because
models were already trusted without a probe before this change.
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
IMAGE_SAMPLE_SIZE = 80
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


def raw_url(uri):
    if uri.startswith('ipfs://'):
        return 'https://data.mantodev.com/ipfs/' + uri[7:]
    if uri.startswith('https://imagedelivery.net/X6w5bi3ztwg4T4f6LG8s0Q'):
        return uri
    if uri.startswith('https://'):
        return 'https://data.mantodev.com/media/raw/web/' + uri[8:]
    return None


def metadata_mime(uri, formats):
    for fmt in formats if isinstance(formats, list) else []:
        if isinstance(fmt, dict) and fmt.get('uri') == uri and fmt.get('mimeType'):
            return fmt['mimeType'].split(';')[0].strip().lower()
    return 'unknown'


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
            uri = metadata.get('artifactUri')
            if isinstance(uri, dict):
                uri = uri.get('uri')
            if not isinstance(uri, str) or not uri.startswith(('ipfs://', 'https://')):
                continue
            mime_type = metadata_mime(uri, formats)
            if mime_type in ('unknown', 'image/gif', 'application/octet-stream', 'application/ogg', 'application/x-ogg') or mime_type.startswith(('audio/', 'model/')):
                continue
            url = raw_url(uri)
            dedupe_key = (url, mime_type)
            if url and dedupe_key not in seen:
                seen.add(dedupe_key)
                candidates.append(
                    {
                        'account': account_label,
                        'token': f'{contract}:{token_id}',
                        'uri': uri,
                        'rawUrl': url,
                        'metadataMimeType': mime_type,
                    }
                )
    return candidates


def choose_sample(candidates):
    non_images = [candidate for candidate in candidates if not candidate['metadataMimeType'].startswith('image/')]
    images = [candidate for candidate in candidates if candidate['metadataMimeType'].startswith('image/')]
    if len(images) > IMAGE_SAMPLE_SIZE:
        step = len(images) / IMAGE_SAMPLE_SIZE
        images = [images[int(index * step)] for index in range(IMAGE_SAMPLE_SIZE)]
    return non_images + images, len(non_images)


def check_candidate(candidate):
    request = urllib.request.Request(candidate['rawUrl'], headers={'User-Agent': USER_AGENT})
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
    sample, non_image_count = choose_sample(candidates)
    results = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(check_candidate, candidate) for candidate in sample]
        for future in as_completed(futures):
            results.append(future.result())

    correct = []
    audio_mismatches = []
    errors = []
    for result in results:
        if result['status'] != 200 or not result.get('actualMimeType'):
            errors.append(result)
        elif result['actualMimeType'].startswith('audio/'):
            audio_mismatches.append(result)
        else:
            correct.append(result)

    comparable = len(correct) + len(audio_mismatches)
    report = {
        'measuredAt': datetime.now(UTC).isoformat(),
        'methodology': (
            'Audited unique format-backed non-audio artifact URIs from the small, medium and large benchmark wallets through the same '
            'raw media URLs used by the hidden audio-only detector. Every non-image candidate plus an even sample of image candidates '
            'was checked. The negative prediction is correct whenever the raw response is not audio/*. unknown, image/gif, ambiguous application container, audio and '
            'model metadata are excluded because the implementation still probes or already trusts those paths. Only headers are consumed.'
        ),
        'accounts': [{'label': label, 'address': address} for label, address in ACCOUNTS],
        'candidateCount': len(candidates),
        'sampleCount': len(sample),
        'nonImageSampleCount': non_image_count,
        'imageSampleCount': len(sample) - non_image_count,
        'summary': {
            'correctNonAudio': len(correct),
            'actualAudioMismatches': len(audio_mismatches),
            'errors': len(errors),
            'comparable': comparable,
            'correctPct': (100 * len(correct) / comparable) if comparable else None,
        },
        'actualAudioMismatches': [
            {
                'token': row['token'],
                'metadataMimeType': row['metadataMimeType'],
                'actualMimeType': row['actualMimeType'],
                'uri': row['uri'],
            }
            for row in sorted(audio_mismatches, key=lambda row: row['token'])
        ],
        'errors': [
            {
                'token': row['token'],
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
