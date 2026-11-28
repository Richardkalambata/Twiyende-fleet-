#!/usr/bin/env python3
"""Inspect an exported IPA on macOS; never upload it or print signing secrets.

This verifies the local artifact and embedded signing/profile relationship.
Apple-side certificate revocation, account status, and App Store acceptance are
not checked. Run against the final exported IPA, not an unsigned archive.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

UTC = dt.timezone.utc
MAX_EXTRACTED_BYTES = 8 * 1024**3
MAX_ENTRIES = 200_000


class VerificationError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def run(*args: str) -> bytes:
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        # All commands use public bundle/profile/certificate inputs, but omit
        # their raw output anyway so errors cannot dump a complete profile.
        raise VerificationError(f'{Path(args[0]).name} failed with exit status {result.returncode}.')
    return result.stdout


def digest_file(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def iso(value: dt.datetime) -> str:
    return utc(value).isoformat().replace('+00:00', 'Z')


def parse_certificate_date(value: str) -> dt.datetime:
    return dt.datetime.strptime(value, '%b %d %H:%M:%S %Y %Z').replace(tzinfo=UTC)


def extract_ipa(ipa: Path, destination: Path) -> Path:
    """Validate all entries before writing; reject links and special files."""
    with zipfile.ZipFile(ipa) as archive:
        entries = archive.infolist()
        require(len(entries) <= MAX_ENTRIES, 'IPA has too many ZIP entries.')
        require(sum(entry.file_size for entry in entries) <= MAX_EXTRACTED_BYTES,
                'IPA exceeds the verifier extraction-size limit (8 GiB).')
        applications: set[str] = set()
        seen: set[str] = set()
        for entry in entries:
            raw = entry.filename
            path = PurePosixPath(raw)
            require(bool(raw) and not path.is_absolute() and '\\' not in raw
                    and '\x00' not in raw and '..' not in path.parts,
                    'IPA contains an unsafe ZIP path.')
            require(str(path) not in seen, 'IPA contains duplicate ZIP paths.')
            seen.add(str(path))
            require(not entry.flag_bits & 1, 'Encrypted ZIP entries are unsupported.')
            mode = entry.external_attr >> 16
            kind = stat.S_IFMT(mode)
            require(kind in (0, stat.S_IFREG, stat.S_IFDIR),
                    'IPA contains a symbolic link or special file; export a standard iOS IPA.')
            if len(path.parts) >= 2 and path.parts[0] == 'Payload' and path.parts[1].endswith('.app'):
                applications.add(path.parts[1])
        require(len(applications) == 1, 'Expected exactly one top-level Payload/*.app.')
        for entry in entries:
            output = destination.joinpath(*PurePosixPath(entry.filename).parts)
            if entry.is_dir():
                output.mkdir(parents=True, exist_ok=True)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, output.open('xb') as target:
                shutil.copyfileobj(source, target)
            permissions = (entry.external_attr >> 16) & 0o777
            output.chmod(permissions or 0o600)
    app = destination / 'Payload' / applications.pop()
    require(app.is_dir(), 'Payload application directory is missing.')
    return app


def inspect(args: argparse.Namespace, report: dict) -> None:
    require(sys.platform == 'darwin', 'IPA signing verification requires macOS with codesign, security and openssl.')
    for command in ('codesign', 'security', 'openssl'):
        require(shutil.which(command) is not None, f'Required macOS tool is missing: {command}.')
    ipa = Path(args.ipa).expanduser().resolve()
    require(ipa.is_file(), 'The supplied IPA does not exist or is not a file.')
    report['ipa_file'] = ipa.name
    report['ipa_sha256'] = digest_file(ipa)
    now = dt.datetime.now(UTC)
    report['checked_at'] = iso(now)

    with tempfile.TemporaryDirectory(prefix='twende-ipa-verify-') as temporary:
        root = Path(temporary)
        app = extract_ipa(ipa, root / 'unpacked')
        info_path = app / 'Info.plist'
        require(info_path.is_file(), 'The application Info.plist is missing.')
        with info_path.open('rb') as stream:
            info = plistlib.load(stream)
        require(isinstance(info, dict), 'The application Info.plist is invalid.')
        bundle = info.get('CFBundleIdentifier')
        version = info.get('CFBundleShortVersionString')
        build = info.get('CFBundleVersion')
        report['application'] = {
            'bundle_id': bundle,
            'version': version,
            'build_number': build,
            'display_name': info.get('CFBundleDisplayName', info.get('CFBundleName')),
            'minimum_os_version': info.get('MinimumOSVersion'),
            'sdk': info.get('DTSDKName'),
            'xcode': info.get('DTXcode'),
            'xcode_build': info.get('DTXcodeBuild'),
            'supported_platforms': info.get('CFBundleSupportedPlatforms'),
        }
        require(bundle == args.expected_bundle, 'Actual bundle ID does not match --expected-bundle.')
        require(version == args.expected_version, 'Actual version does not match --expected-version.')
        require(build == args.expected_build, 'Actual build number does not match --expected-build.')
        require('iPhoneOS' in (info.get('CFBundleSupportedPlatforms') or []),
                'The application is not marked for the iPhoneOS device platform.')

        run('codesign', '--verify', '--deep', '--strict', str(app))
        report['code_signature_verified'] = True
        display = subprocess.run(('codesign', '--display', '--verbose=4', str(app)),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        require(display.returncode == 0, 'Cannot read the application code-signing metadata.')
        metadata = (display.stdout + display.stderr).decode('utf-8', errors='replace')
        team_match = re.search(r'^TeamIdentifier=(\S+)\s*$', metadata, re.MULTILINE)
        signing_team = team_match.group(1) if team_match else None
        require(signing_team == args.expected_team, 'Code-signature TeamIdentifier does not match the expected team.')
        entitlements_data = run('codesign', '--display', '--entitlements', ':-', str(app))
        entitlements = plistlib.loads(entitlements_data)
        require(isinstance(entitlements, dict), 'Cannot read the signed application entitlements.')

        profile_path = app / 'embedded.mobileprovision'
        require(profile_path.is_file(), 'No embedded provisioning profile was found.')
        profile = plistlib.loads(run('security', 'cms', '-D', '-i', str(profile_path)))
        require(isinstance(profile, dict), 'The embedded provisioning profile is invalid.')
        profile_entitlements = profile.get('Entitlements', {})
        require(isinstance(profile_entitlements, dict), 'Provisioning profile entitlements are missing.')
        profile_expiry = profile.get('ExpirationDate')
        require(isinstance(profile_expiry, dt.datetime), 'The provisioning profile has no valid expiration date.')
        require(utc(profile_expiry) > now, 'The provisioning profile has expired.')
        profile_teams = profile.get('TeamIdentifier', [])
        require(isinstance(profile_teams, list) and args.expected_team in profile_teams,
                'Provisioning profile TeamIdentifier does not include the expected team.')
        require(entitlements.get('com.apple.developer.team-identifier') == args.expected_team,
                'Signed team entitlement does not match the expected team.')
        require(profile_entitlements.get('com.apple.developer.team-identifier') == args.expected_team,
                'Profile team entitlement does not match the expected team.')

        application_id = entitlements.get('application-identifier')
        require(isinstance(application_id, str) and application_id.endswith('.' + bundle),
                'Signed application-identifier does not match the actual bundle ID.')
        prefix = application_id[:-(len(bundle) + 1)]
        prefixes = profile.get('ApplicationIdentifierPrefix', [])
        require(isinstance(prefixes, list) and prefix in prefixes,
                'Signed application-identifier prefix is not permitted by the profile.')
        # Legacy App ID prefixes may differ from the 10-character Team ID.
        require(profile_entitlements.get('application-identifier') == application_id,
                'The provisioning profile must explicitly match the signed application identifier.')
        require(entitlements.get('get-task-allow', False) is False
                and profile_entitlements.get('get-task-allow', False) is False,
                'Development debugging entitlement get-task-allow must be false.')
        require('ProvisionedDevices' not in profile,
                'This profile contains device registrations and is not an App Store profile.')
        require(profile.get('ProvisionsAllDevices', False) is False,
                'This is an enterprise/all-devices profile, not an App Store profile.')
        require(entitlements.get('aps-environment') == 'production'
                and profile_entitlements.get('aps-environment') == 'production',
                'Both signed entitlements and the profile must grant production APNs.')

        certificate_prefix = root / 'signer-'
        run('codesign', '--display', '--extract-certificates', str(certificate_prefix), str(app))
        leaf = Path(str(certificate_prefix) + '0')
        require(leaf.is_file(), 'No signing certificate was extracted (unsigned or ad-hoc signature).')
        leaf_der = leaf.read_bytes()
        certificates = profile.get('DeveloperCertificates', [])
        require(isinstance(certificates, list)
                and any(isinstance(cert, bytes) and cert == leaf_der for cert in certificates),
                'The actual signing leaf certificate is not included in the provisioning profile.')

        details = run('openssl', 'x509', '-inform', 'DER', '-in', str(leaf), '-noout',
                      '-subject', '-issuer', '-serial', '-dates', '-fingerprint', '-sha256').decode('utf-8')
        fields = dict(line.split('=', 1) for line in details.splitlines() if '=' in line)
        fingerprint = next((value for key, value in fields.items() if 'fingerprint' in key.lower()), None)
        require(isinstance(fingerprint, str), 'OpenSSL did not return a SHA-256 signing fingerprint.')
        require(fingerprint.replace(':', '').lower() == hashlib.sha256(leaf_der).hexdigest(),
                'OpenSSL signing fingerprint differs from the extracted certificate digest.')
        valid_from = parse_certificate_date(fields['notBefore'])
        valid_until = parse_certificate_date(fields['notAfter'])
        require(valid_from <= now < valid_until, 'The signing certificate is not currently within its validity period.')
        subject = fields.get('subject', '').strip()
        require(re.search(r'CN\s*=\s*(Apple Distribution|iPhone Distribution)(?:\b|:)', subject) is not None,
                'The signing certificate subject is not an Apple/iPhone Distribution identity.')

        report['signing'] = {
            'team_id': signing_team,
            'certificate_subject': subject,
            'certificate_issuer': fields.get('issuer', '').strip(),
            'certificate_serial': fields.get('serial'),
            'certificate_sha256_fingerprint': fingerprint.upper(),
            'certificate_valid_from': iso(valid_from),
            'certificate_expires_at': iso(valid_until),
            'leaf_certificate_matches_profile': True,
        }
        report['provisioning_profile'] = {
            'uuid': profile.get('UUID'),
            'name': profile.get('Name'),
            'team_ids': profile_teams,
            'app_id_prefix': prefix,
            'application_identifier': application_id,
            'expires_at': iso(profile_expiry),
            'get_task_allow': False,
            'has_registered_devices': False,
            'provisions_all_devices': False,
            'aps_environment': 'production',
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ipa', required=True)
    parser.add_argument('--expected-bundle', required=True)
    parser.add_argument('--expected-version', default='1.0.0')
    parser.add_argument('--expected-build', default='1')
    parser.add_argument('--expected-team', required=True)
    parser.add_argument('--output', help='Optional JSON report path (contains public signing metadata only).')
    args = parser.parse_args()
    report: dict = {
        'verification_passed': False,
        'expected': {
            'bundle_id': args.expected_bundle,
            'version': args.expected_version,
            'build_number': args.expected_build,
            'team_id': args.expected_team,
        },
        'limitations': [
            'Apple-side certificate revocation, membership and App Store Connect access are not checked.',
            'Passing local checks is not a guarantee of Apple processing, review or acceptance.',
            'Signing private keys and provisioning certificate contents are never included in this report.',
        ],
    }
    try:
        inspect(args, report)
        report['verification_passed'] = True
    except (VerificationError, OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile,
            plistlib.InvalidFileException) as error:
        report['error'] = str(error)
    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        output = Path(args.output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded + '\n', encoding='utf-8')
    print(encoded)
    return 0 if report['verification_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
