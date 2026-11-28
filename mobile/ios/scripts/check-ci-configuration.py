#!/usr/bin/env python3
"""Fail early with configuration names; this process never receives secrets."""

import os
from pathlib import Path
from urllib.parse import urlsplit

SECRET_FLAGS = {
    'HAS_DISTRIBUTION_P12': 'TWENDE_IOS_DISTRIBUTION_P12_BASE64',
    'HAS_DISTRIBUTION_P12_PASSWORD': 'TWENDE_IOS_DISTRIBUTION_P12_PASSWORD',
    'HAS_RIDER_PROFILE': 'TWENDE_IOS_RIDER_PROFILE_BASE64',
    'HAS_FLEET_PROFILE': 'TWENDE_IOS_FLEET_PROFILE_BASE64',
}


def valid_origin(value):
    try:
        parsed = urlsplit(value)
        return (value == value.strip() and not any(c.isspace() for c in value)
                and parsed.scheme == 'https' and bool(parsed.hostname)
                and not parsed.hostname.endswith('.invalid')
                and not parsed.username and not parsed.password
                and parsed.path in ('', '/') and not parsed.query
                and not parsed.fragment and parsed.port in (None, 443))
    except ValueError:
        return False


def configuration_errors(environment):
    errors = [f'Missing repository secret: {name}'
              for flag, name in SECRET_FLAGS.items()
              if environment.get(flag, '').lower() != 'true']
    origin = environment.get('TWENDE_API_ORIGIN', '')
    if not origin:
        errors.append('Missing repository variable: TWENDE_IOS_API_ORIGIN')
    elif not valid_origin(origin):
        errors.append('Invalid repository variable: TWENDE_IOS_API_ORIGIN (use an HTTPS origin, port 443, without a path, credentials, query, or fragment)')
    return errors


def main():
    errors = configuration_errors(os.environ)
    if errors:
        lines = ['## Signed IPA build is blocked', '', *[f'- {error}' for error in errors], '',
                 'Add these in repository Settings → Secrets and variables → Actions, then re-run all jobs.',
                 'No signing identity was installed, no IPA was exported, and nothing was sent to App Store Connect.']
        summary = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with Path(summary).open('a', encoding='utf-8') as stream:
                stream.write('\n'.join(lines) + '\n')
        for error in errors:
            print('::error::' + error)
        return 1
    print('All four signing-secret names and TWENDE_IOS_API_ORIGIN are configured. Actual signing assets will be validated next.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
