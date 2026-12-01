#!/usr/bin/env python3
"""Read-only transport checks for both native apps on the official Worker.

No login, SMS, fare payment, ticket verification or assignment mutation occurs.
HTTP 401 establishes the protected route boundary, not authenticated success.
The existing checker provides bounded reads, verified TLS and no redirects.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path


OFFICIAL_ORIGIN = 'https://twende-fleet-refresh.richardkalambata495.workers.dev'
ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'twende_business_transport', ROOT / 'mobile/ios/scripts/check-api-origin.py')
API = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(API)

PROBES = tuple(
    (f'{role.title()} {route}', f'/api/mobile/v1/{route}?role={role}', 'native')
    for role in ('passenger', 'operator', 'conductor')
    for route in ('session', 'overview', 'notifications')
) + (
    ('Rider fare lookup', '/api/mobile/v1/fares', 'native'),
    ('Operator assignments', '/api/mobile/v1/assignments', 'native'),
    ('Conductor ticket capability', '/api/mobile/v1/tickets/verify', 'native'),
    ('Database health', '/api/health', 'health'),
)


def run_checks(origin: str, fetch=None) -> dict:
    canonical = API.validated_origin(origin)
    if canonical != OFFICIAL_ORIGIN:
        raise API.ProbeError('Native business probes are restricted to the approved Cloudflare origin.')
    fetcher = fetch if fetch is not None else API.fetch_response
    checks = [API.probe(canonical, *item, fetch=fetcher) for item in PROBES]
    return {
        'api_origin': canonical,
        'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'source_commit': os.environ.get('GITHUB_SHA'),
        'checks': checks,
        'api_transport_ready': all(item['passed'] for item in checks),
        'authenticated_operations_tested': False,
        'live_payments_verified': False,
        'scope': 'Unauthenticated GET boundaries and database health only; no business mutation or payment.',
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    try:
        report = run_checks(os.environ.get('TWENDE_API_ORIGIN', ''))
    except API.ProbeError as error:
        print('::error::' + str(error))
        return 1
    encoded = json.dumps(report, indent=2) + '\n'
    print(encoded, end='')
    API.append_summary(API.markdown(report).replace('### Native API origin probe',
                                                   '### Rider and Fleet API boundary checks'))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(encoded, encoding='utf-8')
    if not report['api_transport_ready']:
        print('::error::Required native business routes or database health failed their checks.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
