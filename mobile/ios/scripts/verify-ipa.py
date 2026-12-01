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
import ipaddress
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
import uuid
import zipfile

UTC = dt.timezone.utc
MAX_EXTRACTED_BYTES = 8 * 1024**3
MAX_ENTRIES = 200_000
MAX_CODESIGN_DIAGNOSTIC_CHARS = 1600


class VerificationError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def codesign_diagnostic(stderr: bytes, args: tuple[str, ...]) -> str:
    """Keep a bounded tool error, never a profile, entitlement dump or key blob.

    Only codesign inspection errors use this function. In particular, callers
    must not use it for security import/keychain operations or their arguments.
    """
    text = stderr[:8192].decode('utf-8', errors='replace')
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    text = ''.join(character for character in text
                   if character in '\n\t' or not unicodedata.category(character).startswith('C'))
    # Even if a tool unexpectedly writes structured material to stderr, keep
    # only any preceding diagnostic. Never include raw stdout in an error.
    structured = re.search(r'<\?xml|<!DOCTYPE|<plist\b|<dict\b|<data\b|bplist00|-----BEGIN',
                           text, re.IGNORECASE)
    if structured:
        text = text[:structured.start()] + '[Structured signing data omitted.]'
    for argument in args[1:]:
        path = argument.split('=', 1)[1] if argument.startswith('--extract-certificates=') else argument
        if path.startswith('/'):
            text = text.replace(path, '<artifact-path>')
    # Drop long encoded tokens rather than printing partial certificate data.
    text = re.sub(r'(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{80,}={0,2}(?![A-Za-z0-9+/])',
                  '[Encoded data omitted.]', text)
    lines = [line.strip() for line in text.splitlines() if line.strip()][:8]
    text = '\n'.join(lines)
    if len(text) > MAX_CODESIGN_DIAGNOSTIC_CHARS:
        text = text[:MAX_CODESIGN_DIAGNOSTIC_CHARS - 14] + ' [truncated]'
    return text


def run(*args: str, stage: str | None = None, include_stderr: bool = False) -> bytes:
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        label = f'{stage}: ' if stage else ''
        message = f'{label}{Path(args[0]).name} failed with exit status {result.returncode}.'
        # This verifier invokes codesign only for inspection. Keep useful
        # diagnostics for those operations; other tools may decode full profiles.
        if (Path(args[0]).name == 'codesign'
                and ('--verify' in args or '--display' in args)
                and '--sign' not in args and '-s' not in args):
            diagnostic = codesign_diagnostic(result.stderr, args)
            if diagnostic:
                message += ' ' + diagnostic
        raise VerificationError(message)
    return result.stdout + result.stderr if include_stderr else result.stdout


def read_signed_entitlements(app: Path, report: dict) -> dict:
    report['verification_stage'] = 'read-signed-entitlements'
    # Current codesign defaults to a human-readable DER representation. Request
    # XML explicitly for plistlib, and use the documented stdout path "-".
    data = run('codesign', '--display', '--entitlements', '-', '--xml', str(app),
               stage=report['verification_stage'])
    entitlements = plistlib.loads(data)
    require(isinstance(entitlements, dict), 'Cannot read the signed application entitlements.')
    return entitlements


def extract_signing_certificate(app: Path, prefix: Path, report: dict) -> Path:
    report['verification_stage'] = 'extract-signing-certificate'
    # The prefix is an OPTIONAL long-option argument. A separate argument is
    # interpreted as another code path, so it must be joined with "=".
    run('codesign', '--display', f'--extract-certificates={prefix}', str(app),
        stage=report['verification_stage'])
    leaf = Path(str(prefix) + '0')
    require(leaf.is_file(), 'No signing certificate was extracted (unsigned or ad-hoc signature).')
    return leaf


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


def normalize_sha256(value: str) -> str:
    """Accept the two conventional public SHA-256 fingerprint representations."""
    compact = value.strip().replace(':', '')
    require(re.fullmatch(r'[0-9a-fA-F]{64}', compact) is not None,
            'The expected or reported certificate SHA-256 fingerprint is invalid.')
    return compact.lower()


def subject_attribute(multiline_subject: str, attribute: str) -> str:
    # Explicit OpenSSL -nameopt sep_multiline,sname avoids the different default
    # subject formats in OpenSSL and LibreSSL. Reject ambiguous repeated fields.
    values = re.findall(r'^[ \t]*' + re.escape(attribute) + r'[ \t]*=[ \t]*(.*?)[ \t]*$',
                        multiline_subject, re.MULTILINE)
    require(len(values) == 1 and bool(values[0]),
            f'The signing certificate must contain exactly one {attribute} subject attribute.')
    return values[0]


def canonical_api_origin(value: str) -> str:
    require(isinstance(value, str) and bool(value)
            and not any(c.isspace() or ord(c) < 33 or ord(c) == 127 for c in value),
            'The signed application must contain a valid HTTPS Twende API origin.')
    origin = urllib.parse.urlsplit(value)
    require(origin.scheme == 'https' and bool(origin.hostname)
            and not origin.hostname.rstrip('.').endswith('.invalid')
            and origin.username is None and origin.password is None
            and not any(c in origin.netloc for c in ('%', '\\'))
            and not origin.netloc.endswith(':')
            and origin.path in ('', '/') and not origin.query and not origin.fragment,
            'The signed application must contain an HTTPS origin without credentials, a path, query or fragment.')
    # Accessing .port also rejects malformed/out-of-range ports.
    port = origin.port
    require(port is None or port > 0, 'The API origin has an invalid port.')
    hostname = origin.hostname.lower()
    if ':' in hostname:
        hostname = '[' + ipaddress.IPv6Address(hostname).compressed + ']'
    else:
        # Accept ordinary DNS names and IPv4 literals. Escaped host syntax and
        # Unicode lookalikes should not change the origin between Python, Xcode
        # and Foundation; international names must use their ASCII IDNA form.
        labels = hostname.rstrip('.').split('.')
        require(len(hostname) <= 253 and all(
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) is not None
            for label in labels), 'The API origin contains an invalid ASCII hostname.')
    return 'https://' + hostname + (f':{port}' if port is not None and port != 443 else '')


def build_provenance(source_commit: str | None, build_run_url: str | None) -> dict:
    provenance = {}
    if source_commit is not None:
        require(re.fullmatch(r'[0-9a-fA-F]{40}', source_commit) is not None,
                '--source-commit must be a full 40-character Git commit SHA.')
        provenance['source_commit'] = source_commit.lower()
    if build_run_url is not None:
        require(re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/[0-9]+(?:/attempts/[1-9][0-9]*)?',
                             build_run_url) is not None,
                '--build-run-url must be a canonical GitHub Actions run or run-attempt URL.')
        provenance['workflow_run_url'] = build_run_url
    if provenance:
        provenance['evidence'] = (
            'Expected values supplied by the build workflow. The source identifier in the signed Info.plist '
            'is compared with the source expectation when provided; this is not proof of a reproducible build.')
    return provenance


def embedded_source_commit(value: object, expected: str | None) -> str | None:
    # A legacy manually exported IPA may omit this field only when the caller
    # has not requested source verification. CI always supplies the expectation.
    if value is None and expected is None:
        return None
    require(isinstance(value, str) and re.fullmatch(r'[0-9a-fA-F]{40}', value) is not None,
            'The signed Info.plist must contain a full 40-character TwendeSourceCommit.')
    if expected is not None:
        require(re.fullmatch(r'[0-9a-fA-F]{40}', expected) is not None
                and value.lower() == expected.lower(),
                'The source identifier in the signed IPA does not match --source-commit.')
    return value.lower()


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
            require(bool(path.parts) and not path.is_absolute() and '\\' not in raw
                    and '\x00' not in raw and '..' not in path.parts,
                    'IPA contains an unsafe ZIP path.')
            # The verifier runs on macOS, commonly with a case-insensitive,
            # Unicode-normalizing filesystem. Reject colliding names before
            # any archive member is written to that filesystem.
            collision_key = unicodedata.normalize('NFC', str(path)).casefold()
            require(collision_key not in seen, 'IPA contains duplicate or colliding ZIP paths.')
            seen.add(collision_key)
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
    report['verification_stage'] = 'preflight'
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
        report['verification_stage'] = 'extract-ipa'
        app = extract_ipa(ipa, root / 'unpacked')
        report['verification_stage'] = 'read-application-metadata'
        info_path = app / 'Info.plist'
        require(info_path.is_file(), 'The application Info.plist is missing.')
        with info_path.open('rb') as stream:
            info = plistlib.load(stream)
        require(isinstance(info, dict), 'The application Info.plist is invalid.')
        bundle = info.get('CFBundleIdentifier')
        version = info.get('CFBundleShortVersionString')
        build = info.get('CFBundleVersion')
        api_origin = canonical_api_origin(info.get('TwendeAPIBaseURL'))
        source_commit = embedded_source_commit(info.get('TwendeSourceCommit'), args.source_commit)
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
            'api_origin': api_origin,
            'source_commit': source_commit,
        }
        if args.source_commit is not None:
            report.setdefault('build_provenance', {})['embedded_source_commit_matches_expected'] = True
        require(bundle == args.expected_bundle, 'Actual bundle ID does not match --expected-bundle.')
        require(version == args.expected_version, 'Actual version does not match --expected-version.')
        require(build == args.expected_build, 'Actual build number does not match --expected-build.')
        require(isinstance(info.get('CFBundleSupportedPlatforms'), list)
                and 'iPhoneOS' in info['CFBundleSupportedPlatforms'],
                'The application is not marked for the iPhoneOS device platform.')
        if args.expected_api_origin is not None:
            require(api_origin == canonical_api_origin(args.expected_api_origin),
                    'The API origin in the signed application does not match --expected-api-origin.')

        report['verification_stage'] = 'verify-code-signature'
        run('codesign', '--verify', '--deep', '--strict', str(app),
            stage=report['verification_stage'])
        report['code_signature_verified'] = True
        report['verification_stage'] = 'read-code-signature-metadata'
        metadata = run('codesign', '--display', '--verbose=4', str(app),
                       stage=report['verification_stage'], include_stderr=True).decode('utf-8', errors='replace')
        team_match = re.search(r'^TeamIdentifier=(\S+)\s*$', metadata, re.MULTILINE)
        signing_team = team_match.group(1) if team_match else None
        require(signing_team == args.expected_team, 'Code-signature TeamIdentifier does not match the expected team.')
        entitlements = read_signed_entitlements(app, report)

        report['verification_stage'] = 'decode-provisioning-profile'
        profile_path = app / 'embedded.mobileprovision'
        require(profile_path.is_file(), 'No embedded provisioning profile was found.')
        profile = plistlib.loads(run('security', 'cms', '-D', '-i', str(profile_path),
                                     stage=report['verification_stage']))
        report['verification_stage'] = 'validate-provisioning-profile'
        require(isinstance(profile, dict), 'The embedded provisioning profile is invalid.')
        require(isinstance(profile.get('UUID'), str), 'The provisioning profile UUID is missing.')
        profile_uuid = str(uuid.UUID(profile['UUID']))
        profile_name = profile.get('Name')
        require(isinstance(profile_name, str) and bool(profile_name), 'The provisioning profile has no name.')
        if args.expected_profile_uuid is not None:
            require(profile_uuid == str(uuid.UUID(args.expected_profile_uuid)),
                    'The embedded provisioning profile UUID does not match --expected-profile-uuid.')
        if args.expected_profile_name is not None:
            require(profile_name == args.expected_profile_name,
                    'The embedded provisioning profile name does not match --expected-profile-name.')
        require(isinstance(profile.get('Platform'), list) and 'iOS' in profile['Platform'],
                'The provisioning profile does not support iOS.')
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
        leaf = extract_signing_certificate(app, certificate_prefix, report)
        report['verification_stage'] = 'match-signing-certificate-to-profile'
        leaf_der = leaf.read_bytes()
        certificates = profile.get('DeveloperCertificates', [])
        require(isinstance(certificates, list)
                and any(isinstance(cert, bytes) and cert == leaf_der for cert in certificates),
                'The actual signing leaf certificate is not included in the provisioning profile.')

        report['verification_stage'] = 'validate-signing-certificate'
        details = run('openssl', 'x509', '-inform', 'DER', '-in', str(leaf), '-noout',
                      '-subject', '-issuer', '-serial', '-dates', '-fingerprint', '-sha256',
                      stage=report['verification_stage']).decode('utf-8')
        fields = dict(line.split('=', 1) for line in details.splitlines() if '=' in line)
        fingerprint = next((value for key, value in fields.items() if 'fingerprint' in key.lower()), None)
        require(isinstance(fingerprint, str), 'OpenSSL did not return a SHA-256 signing fingerprint.')
        actual_sha256 = hashlib.sha256(leaf_der).hexdigest()
        require(normalize_sha256(fingerprint) == actual_sha256,
                'OpenSSL signing fingerprint differs from the extracted certificate digest.')
        if args.expected_certificate_sha256 is not None:
            require(normalize_sha256(args.expected_certificate_sha256) == actual_sha256,
                    'The actual IPA signing certificate does not match --expected-certificate-sha256.')
        valid_from = parse_certificate_date(fields['notBefore'])
        valid_until = parse_certificate_date(fields['notAfter'])
        require(valid_from <= now < valid_until, 'The signing certificate is not currently within its validity period.')
        subject = fields.get('subject', '').strip()
        report['verification_stage'] = 'validate-certificate-identity'
        subject_lines = run('openssl', 'x509', '-inform', 'DER', '-in', str(leaf), '-noout',
                            '-subject', '-nameopt', 'sep_multiline,sname,utf8,esc_ctrl',
                            stage=report['verification_stage']).decode('utf-8')
        common_name = subject_attribute(subject_lines, 'CN')
        certificate_team = subject_attribute(subject_lines, 'OU')
        require(common_name.startswith(('Apple Distribution: ', 'iPhone Distribution: ')),
                'The signing certificate common name is not an Apple/iPhone Distribution identity.')
        require(certificate_team == args.expected_team,
                'The signing certificate organizational unit does not match the expected team.')
        if args.expected_certificate_common_name is not None:
            require(common_name == args.expected_certificate_common_name,
                    'The actual signing certificate common name does not match the expected identity.')

        report['signing'] = {
            'team_id': signing_team,
            'certificate_subject': subject,
            'certificate_common_name': common_name,
            'certificate_team_id': certificate_team,
            'certificate_issuer': fields.get('issuer', '').strip(),
            'certificate_serial': fields.get('serial'),
            'certificate_sha256_fingerprint': ':'.join(actual_sha256[i:i + 2].upper()
                                                       for i in range(0, 64, 2)),
            'certificate_sha256': actual_sha256,
            'certificate_valid_from': iso(valid_from),
            'certificate_expires_at': iso(valid_until),
            'leaf_certificate_matches_profile': True,
        }
        report['provisioning_profile'] = {
            'uuid': profile_uuid,
            'name': profile_name,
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
    parser.add_argument('--expected-profile-uuid')
    parser.add_argument('--expected-profile-name')
    parser.add_argument('--expected-certificate-sha256', help='Public SHA-256 of the imported signing certificate, hex or colon-separated.')
    parser.add_argument('--expected-certificate-common-name')
    parser.add_argument('--expected-api-origin')
    parser.add_argument('--source-commit', help='Expected full commit SHA; compare with TwendeSourceCommit inside the exported IPA.')
    parser.add_argument('--build-run-url', help='Canonical GitHub Actions run URL supplied by the build workflow.')
    parser.add_argument('--output', help='Optional JSON report path (contains public signing metadata only).')
    args = parser.parse_args()
    report: dict = {
        'verification_passed': False,
        'expected': {
            'bundle_id': args.expected_bundle,
            'version': args.expected_version,
            'build_number': args.expected_build,
            'team_id': args.expected_team,
            'profile_uuid': args.expected_profile_uuid,
            'profile_name': args.expected_profile_name,
            'certificate_sha256': args.expected_certificate_sha256,
            'certificate_common_name': args.expected_certificate_common_name,
            'api_origin': args.expected_api_origin,
        },
        'limitations': [
            'Apple-side certificate revocation, membership and App Store Connect access are not checked.',
            'Passing local checks is not a guarantee of Apple processing, review or acceptance.',
            'Signing private keys and provisioning certificate contents are never included in this report.',
        ],
    }
    try:
        provenance = build_provenance(args.source_commit, args.build_run_url)
        if provenance:
            report['build_provenance'] = provenance
        inspect(args, report)
        report['verification_stage'] = 'complete'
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
