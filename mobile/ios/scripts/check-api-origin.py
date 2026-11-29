#!/usr/bin/env python3
"""Read-only native API transport/readiness probes before iOS signing.

This sends no credentials and performs no login, SMS, or mutation request.
Passing confirms the enabled unauthenticated API boundary and the existing
database health probe; it does not establish authenticated app functionality.
"""

from __future__ import annotations

import datetime as dt
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

MAX_RESPONSE_BYTES = 32 * 1024
REQUEST_TIMEOUT_SECONDS = 15
PROBES = (
    ('Native session', '/api/mobile/v1/session?role=passenger', 'native'),
    ('Native overview', '/api/mobile/v1/overview?role=passenger', 'native'),
    ('Native notifications', '/api/mobile/v1/notifications?role=passenger', 'native'),
    ('Database health', '/api/health', 'health'),
)

_SPEC = importlib.util.spec_from_file_location(
    'twende_ipa_origin_validation', Path(__file__).with_name('verify-ipa.py'))
_VERIFIER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_VERIFIER)


class ProbeError(Exception):
    """Only fixed, safe messages suitable for build logs may be raised here."""


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        # Even a same-origin redirect may conceal an incorrect deployment path.
        return None


def validated_origin(value: str) -> str:
    try:
        origin = _VERIFIER.canonical_api_origin(value)
        if urllib.parse.urlsplit(origin).port not in (None, 443):
            raise ValueError()
        return origin
    except (_VERIFIER.VerificationError, ValueError, TypeError):
        raise ProbeError('TWENDE_API_ORIGIN must be a valid HTTPS origin on port 443 without credentials, a path, query, or fragment.') from None


def normalized_headers(headers) -> dict[str, str]:
    values: dict[str, list[str]] = {}
    for name, value in headers.items():
        values.setdefault(name.lower(), []).append(value.strip())
    return {name: ', '.join(items) for name, items in values.items()}


def fetch_response(url: str) -> tuple[int, dict[str, str], bytes]:
    opener = urllib.request.build_opener(
        NoRedirects(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    request = urllib.request.Request(url, method='GET', headers={
        'Accept': 'application/json',
        'Cache-Control': 'no-cache',
        'User-Agent': 'Twende-iOS-API-Readiness/1.0',
    })
    response = None
    try:
        try:
            response = opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            # A 401 is the expected response for the three native probes.
            # Treat redirects and errors as responses without following them.
            response = error
        status = int(response.code)
        headers = normalized_headers(response.headers)
        if 300 <= status < 400:
            return status, headers, b''
        length = headers.get('content-length')
        if length is not None:
            if not length.isdigit() or int(length) > MAX_RESPONSE_BYTES:
                raise ProbeError('The response size is invalid or exceeds the 32 KiB probe limit.')
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ProbeError('The response exceeds the 32 KiB probe limit.')
        return status, headers, body
    except ProbeError:
        raise
    except (urllib.error.URLError, http.client.HTTPException, ssl.SSLError,
            socket.timeout, TimeoutError, OSError, ValueError):
        # Network exception text can contain URLs or server-provided content.
        # Do not print it, and do not retry by disabling TLS verification.
        raise ProbeError('The HTTPS request failed, timed out, or could not verify TLS.') from None
    finally:
        if response is not None:
            response.close()


def check_response(kind: str, status: int, headers, body: bytes) -> None:
    if 300 <= status < 400:
        raise ProbeError('A redirect was refused; use the final API origin and direct route.')
    if status == 404:
        raise ProbeError('The required route returned 404 and is not available on this origin.')
    if status == 503:
        if kind == 'native':
            raise ProbeError('The native API returned 503; it may be disabled or unavailable.')
        raise ProbeError('The database health probe returned 503 and is not ready.')
    expected_status = 401 if kind == 'native' else 200
    if status != expected_status:
        raise ProbeError('The route returned an unexpected HTTP status.')
    if len(body) > MAX_RESPONSE_BYTES:
        raise ProbeError('The response exceeds the 32 KiB probe limit.')
    headers = normalized_headers(headers)
    if headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise ProbeError('The route did not return the required JSON content type.')
    try:
        data = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ProbeError('The route returned invalid JSON; response contents were omitted.') from None
    if not isinstance(data, dict):
        raise ProbeError('The route did not return the required JSON object.')
    if kind == 'native':
        if (set(data) != {'ok', 'message'} or data.get('ok') is not False
                or data.get('message') != 'Sign in to continue.'):
            raise ProbeError('The response did not match the native unauthenticated API contract.')
        cache_control = {part.strip().lower() for part in headers.get('cache-control', '').split(',')}
        vary = {part.strip().lower() for part in headers.get('vary', '').split(',')}
        if not {'private', 'no-store'} <= cache_control:
            raise ProbeError('The native API response is missing private, no-store cache protection.')
        if 'cookie' not in vary:
            raise ProbeError('The native API response is missing Vary: Cookie.')
        if headers.get('x-content-type-options', '').lower() != 'nosniff':
            raise ProbeError('The native API response is missing X-Content-Type-Options: nosniff.')
    elif data.get('ready') is not True:
        raise ProbeError('The database health response does not report ready: true.')


def probe(origin: str, label: str, path: str, kind: str, fetch=fetch_response) -> dict:
    result = {'check': label, 'path': path, 'passed': False, 'http_status': None}
    try:
        status, headers, body = fetch(origin + path)
        result['http_status'] = status
        check_response(kind, status, headers, body)
        result['passed'] = True
    except ProbeError as error:
        result['problem'] = str(error)
    return result


def markdown(report: dict) -> str:
    lines = ['### Native API origin probe', '',
             f'- Origin: `{report["api_origin"]}`',
             f'- Checked at: `{report["checked_at"]}`', '',
             '| Check | HTTP status | Result |', '| --- | --- | --- |']
    for item in report['checks']:
        outcome = 'Passed' if item['passed'] else item['problem']
        status = item['http_status'] if item['http_status'] is not None else 'No HTTP response'
        lines.append(f'| {item["check"]} | {status} | {outcome} |')
    lines.extend(['', 'All requests were unauthenticated GETs with TLS verification and redirects disabled.',
                  'Passing checks establish the enabled native API boundary and the existing database health probe only.',
                  'They do not verify a deployed source SHA, account sign-in, operator SMS, complete native functionality, or App Store readiness.', ''])
    return '\n'.join(lines)


def append_summary(value: str) -> None:
    destination = os.environ.get('GITHUB_STEP_SUMMARY')
    if destination:
        with Path(destination).open('a', encoding='utf-8') as stream:
            stream.write(value + '\n')


def main() -> int:
    try:
        origin = validated_origin(os.environ.get('TWENDE_API_ORIGIN', ''))
    except ProbeError as error:
        print('::error::' + str(error))
        append_summary('### Native API origin probe blocked signing\n\n' + str(error))
        return 1
    report = {
        'api_origin': origin,
        'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'checks': [probe(origin, *specification) for specification in PROBES],
    }
    report['api_transport_ready'] = all(item['passed'] for item in report['checks'])
    print(json.dumps(report, indent=2))
    append_summary(markdown(report))
    if not report['api_transport_ready']:
        print('::error::Native API readiness checks failed; signing must not proceed.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
