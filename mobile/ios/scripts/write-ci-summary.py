#!/usr/bin/env python3
"""Publish only metadata extracted from successful final-IPA verification."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1] / 'build' / 'distribution'


def cell(value):
    return str(value).replace('|', '\\|').replace('\r', ' ').replace('\n', ' ')


def main():
    lines = ['## Verified signed iOS exports', '',
             'These results were read from the exported IPAs. The artifacts were saved in GitHub Actions; nothing was uploaded to App Store Connect.', '',
             '| App | Bundle ID | Version | Build | Team |',
             '| --- | --- | --- | --- | --- |']
    reports = []
    for flavor in ('Rider', 'Fleet'):
        report = json.loads((ROOT / f'Twende{flavor}' / 'verified-build.json').read_text())
        if report.get('verification_passed') is not True:
            raise SystemExit('Refusing to publish an unverified IPA as successful.')
        app, signing = report['application'], report['signing']
        lines.append('| ' + ' | '.join(map(cell, [f'Twende {flavor}', app['bundle_id'], app['version'], app['build_number'], signing['team_id']])) + ' |')
        reports.append((flavor, report))
    for flavor, report in reports:
        url = os.environ[f'TWENDE_{flavor.upper()}_ARTIFACT_URL']
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != 'github.com' or any(c.isspace() for c in url):
            raise SystemExit('The artifact action did not return a valid GitHub download URL.')
        signing, profile = report['signing'], report['provisioning_profile']
        lines.extend(['', f'### Twende {flavor}', '',
                      f'[Download the signed IPA and verification report]({url})', '',
                      f"- IPA: `{cell(report['ipa_file'])}`",
                      f"- IPA SHA-256: `{cell(report['ipa_sha256'])}`",
                      f"- Source commit embedded in the signed IPA: `{cell(report['application']['source_commit'])}`",
                      f"- Signing certificate: `{cell(signing['certificate_subject'])}`",
                      f"- Actual signing certificate SHA-256 fingerprint: `{cell(signing['certificate_sha256_fingerprint'])}`",
                      f"- Profile: `{cell(profile['name'])}` (`{cell(profile['uuid'])}`)",
                      f"- Certificate expires: `{cell(signing['certificate_expires_at'])}`",
                      f"- Profile expires: `{cell(profile['expires_at'])}`"])
    lines.extend(['', 'Artifact download requires GitHub access and is retained for 30 days.', '',
                  'Signing verification does not establish complete app functionality, live backend readiness, Apple certificate revocation status, or App Store acceptance. See the native iOS README for remaining release work.'])
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
