#!/usr/bin/env python3
"""Install and validate Twende's manual signing assets on an ephemeral Mac.

Only the four named GitHub secrets are consumed. No Apple network service is
called. Child-process output is captured, never streamed; passwords and decoded
signing files must never enter the Actions log or build artifacts. Run the
companion cleanup-ci-signing.py in a workflow step with if: always().
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import shutil
import subprocess
import sys

UTC = dt.timezone.utc
SECRET_NAMES = (
    'TWENDE_IOS_DISTRIBUTION_P12_BASE64',
    'TWENDE_IOS_DISTRIBUTION_P12_PASSWORD',
    'TWENDE_IOS_RIDER_PROFILE_BASE64',
    'TWENDE_IOS_FLEET_PROFILE_BASE64',
)
DEFAULT_TEAM = '559XDG3DY9'
DEFAULT_CERTIFICATE_COMMON_NAME = 'Apple Distribution: Richard Kalambata (559XDG3DY9)'
PROFILE_DEFAULTS = (
    ('RIDER', 'com.modernmindsettechnologies.twende',
     'b42e0a4a-75d5-4ec1-b321-c9cbecea7ab1', 'Twende App Store'),
    ('FLEET', 'com.modernmindsettechnologies.twendefleet',
     'cbb2cffa-2547-4c09-bcf9-a7104cabac5c', 'Twende Fleet App Store'),
)
UUID_PATTERN = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
MAX_DECODED_BYTES = 512 * 1024


class SigningSetupError(Exception):
    """An intentionally safe message suitable for the Actions log."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SigningSetupError(message)


def utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def iso(value: dt.datetime) -> str:
    return utc(value).isoformat().replace('+00:00', 'Z')


def decode_secret(value: str, name: str) -> bytes:
    require(bool(value), f'Missing GitHub Actions secret: {name}.')
    try:
        encoded = ''.join(value.split()).encode('ascii')
        require(len(encoded) <= (MAX_DECODED_BYTES * 4 // 3 + 4),
                f'{name} exceeds the signing-file size limit.')
        decoded = base64.b64decode(encoded, validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise SigningSetupError(f'{name} must contain Base64 of the complete binary file.') from None
    require(0 < len(decoded) <= MAX_DECODED_BYTES,
            f'{name} does not decode to a supported nonempty signing file.')
    return decoded


def run(label: str, *arguments: str, data: bytes | None = None) -> bytes:
    # Do not propagate the GitHub secret environment into subprocesses. The
    # security import command receives only its required password argument.
    child_environment = {key: value for key, value in os.environ.items()
                         if key not in SECRET_NAMES}
    try:
        result = subprocess.run(arguments, input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=child_environment,
                                check=False, timeout=60)
    except subprocess.TimeoutExpired:
        raise SigningSetupError(f'{label} timed out; no signing material was logged.') from None
    if result.returncode:
        # Never print arguments, exception reprs, stdout, or stderr: security
        # commands can include key attributes or the password in their output.
        raise SigningSetupError(f'{label} failed (exit {result.returncode}); no signing material was logged.')
    return result.stdout


def selectors(environment: dict[str, str]) -> tuple[str, str, list[dict[str, str]]]:
    team = environment.get('TWENDE_TEAM_ID', DEFAULT_TEAM)
    require(re.fullmatch(r'[A-Z0-9]{10}', team) is not None, 'Invalid TWENDE_TEAM_ID selector.')
    common_name = environment.get('TWENDE_SIGNING_CERTIFICATE_COMMON_NAME', DEFAULT_CERTIFICATE_COMMON_NAME)
    require(common_name.startswith('Apple Distribution: ') and common_name.endswith(f'({team})')
            and not any(character in common_name for character in '\r\n\x00'),
            'Invalid TWENDE_SIGNING_CERTIFICATE_COMMON_NAME selector.')
    profiles = []
    for flavor, bundle, default_uuid, default_name in PROFILE_DEFAULTS:
        profile_uuid = environment.get(f'TWENDE_{flavor}_PROFILE_UUID', default_uuid)
        profile_name = environment.get(f'TWENDE_{flavor}_PROFILE_NAME', default_name)
        require(UUID_PATTERN.fullmatch(profile_uuid) is not None,
                f'Invalid TWENDE_{flavor}_PROFILE_UUID selector.')
        require(bool(profile_name) and len(profile_name) <= 255
                and not any(character in profile_name for character in '\r\n\x00'),
                f'Invalid TWENDE_{flavor}_PROFILE_NAME selector.')
        profiles.append({'flavor': flavor, 'bundle': bundle,
                         'uuid': profile_uuid.lower(), 'name': profile_name})
    require(profiles[0]['uuid'] != profiles[1]['uuid'], 'Rider and Fleet must have separate profiles.')
    return team, common_name, profiles


def validate_profile(profile: dict, expected: dict[str, str], team: str,
                     now: dt.datetime) -> set[bytes]:
    flavor = expected['flavor']
    require(isinstance(profile, dict), f'{flavor} provisioning profile is invalid.')
    require(isinstance(profile.get('UUID'), str)
            and profile['UUID'].lower() == expected['uuid'],
            f'{flavor} profile UUID does not match the configured profile.')
    require(profile.get('Name') == expected['name'], f'{flavor} profile name does not match.')
    team_ids = profile.get('TeamIdentifier')
    require(isinstance(team_ids, list) and team in team_ids, f'{flavor} profile belongs to another team.')
    require(isinstance(profile.get('Platform'), list) and 'iOS' in profile['Platform'],
            f'{flavor} profile is not for iOS.')
    expiry, created = profile.get('ExpirationDate'), profile.get('CreationDate')
    require(isinstance(expiry, dt.datetime) and isinstance(created, dt.datetime),
            f'{flavor} profile validity dates are missing.')
    require(utc(created) <= utc(now) < utc(expiry), f'{flavor} profile is not currently valid.')
    require('ProvisionedDevices' not in profile
            and profile.get('ProvisionsAllDevices', False) is False,
            f'{flavor} profile is not an App Store distribution profile.')
    entitlements = profile.get('Entitlements')
    require(isinstance(entitlements, dict), f'{flavor} profile entitlements are missing.')
    require(entitlements.get('com.apple.developer.team-identifier') == team,
            f'{flavor} profile team entitlement does not match.')
    application_id = entitlements.get('application-identifier')
    suffix = '.' + expected['bundle']
    require(isinstance(application_id, str) and application_id.endswith(suffix),
            f'{flavor} profile does not explicitly match its bundle ID.')
    prefix = application_id[:-len(suffix)]
    require(re.fullmatch(r'[A-Z0-9]{10}', prefix) is not None
            and isinstance(profile.get('ApplicationIdentifierPrefix'), list)
            and prefix in profile['ApplicationIdentifierPrefix'],
            f'{flavor} profile App ID prefix is invalid.')
    require(entitlements.get('get-task-allow', False) is False,
            f'{flavor} profile must disable development debugging.')
    require(entitlements.get('aps-environment') == 'production',
            f'{flavor} profile must include production Push Notifications; regenerate it after enabling that capability.')
    certificates = profile.get('DeveloperCertificates')
    require(isinstance(certificates, list) and bool(certificates)
            and all(isinstance(certificate, bytes) and certificate for certificate in certificates),
            f'{flavor} profile contains no valid distribution certificates.')
    return set(certificates)


def validate_certificate(der: bytes, expected_common_name: str, team: str,
                         now: dt.datetime) -> dict[str, str]:
    text = run('Read distribution certificate metadata', 'openssl', 'x509', '-inform', 'DER',
               '-noout', '-subject', '-nameopt', 'RFC2253', '-dates', '-serial', data=der).decode('utf-8')
    fields = dict(line.split('=', 1) for line in text.splitlines() if '=' in line)
    subject = fields.get('subject', '').strip()
    common_name = re.search(r'(?:^|,)CN=([^,]*)(?:,|$)', subject)
    organization_unit = re.search(r'(?:^|,)OU=([^,]*)(?:,|$)', subject)
    require(common_name is not None and common_name.group(1) == expected_common_name,
            'The imported distribution certificate common name does not match the configured identity.')
    require(organization_unit is not None and organization_unit.group(1) == team,
            'The imported distribution certificate OU does not match the Apple Team ID.')
    try:
        valid_from = dt.datetime.strptime(fields['notBefore'], '%b %d %H:%M:%S %Y %Z').replace(tzinfo=UTC)
        valid_until = dt.datetime.strptime(fields['notAfter'], '%b %d %H:%M:%S %Y %Z').replace(tzinfo=UTC)
    except (KeyError, ValueError):
        raise SigningSetupError('Cannot parse the distribution certificate validity dates.') from None
    require(valid_from <= utc(now) < valid_until, 'The distribution certificate is not currently valid.')
    return {'common_name': expected_common_name, 'sha1': hashlib.sha1(der).hexdigest().upper(),
            'sha256': hashlib.sha256(der).hexdigest().upper(),
            'valid_from': iso(valid_from), 'expires_at': iso(valid_until)}


def save_state(path: Path, state: dict) -> None:
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    temporary.chmod(0o600)
    temporary.replace(path)


def install() -> None:
    require(sys.platform == 'darwin', 'CI signing installation requires a macOS runner.')
    for command in ('security', 'openssl', 'codesign'):
        require(shutil.which(command) is not None, f'Required macOS command is missing: {command}.')
    missing = [name for name in SECRET_NAMES if not os.environ.get(name)]
    require(not missing, 'Missing GitHub Actions secrets: ' + ', '.join(missing) + '.')
    require(bool(os.environ.get('RUNNER_TEMP')) and bool(os.environ.get('GITHUB_ENV')),
            'RUNNER_TEMP and GITHUB_ENV must be supplied by GitHub Actions.')
    os.umask(0o077)
    team, expected_common_name, expected_profiles = selectors(dict(os.environ))
    root = Path(os.environ['RUNNER_TEMP']).resolve() / 'twende-ios-signing'
    require(not root.exists() and not root.is_symlink(),
            'Temporary signing directory already exists; run cleanup before retrying.')
    root.mkdir(mode=0o700)
    original_keychains = shlex.split(run('Read original keychain search list',
                                        'security', 'list-keychains', '-d', 'user').decode('utf-8'))
    keychain = root / 'twende-signing.keychain-db'
    state_path = root / 'state.json'
    state = {'version': 1, 'original_keychains': original_keychains,
             'keychain': str(keychain), 'installed_profiles': []}
    save_state(state_path, state)

    # Profiles are decoded and checked before their bytes reach Xcode's profile
    # cache. Only public signing metadata is retained in the final log summary.
    now = dt.datetime.now(UTC)
    decoded_profiles: list[tuple[dict[str, str], Path, dict, set[bytes]]] = []
    for expected in expected_profiles:
        name = f'TWENDE_IOS_{expected["flavor"]}_PROFILE_BASE64'
        path = root / f'{expected["flavor"].lower()}.mobileprovision'
        path.write_bytes(decode_secret(os.environ[name], name))
        path.chmod(0o600)
        profile = plistlib.loads(run(f'Decode {expected["flavor"]} profile',
                                    'security', 'cms', '-D', '-i', str(path)))
        certificates = validate_profile(profile, expected, team, now)
        decoded_profiles.append((expected, path, profile, certificates))
    common_certificates = decoded_profiles[0][3] & decoded_profiles[1][3]
    require(bool(common_certificates), 'The Rider and Fleet profiles do not authorize the same distribution certificate.')

    p12_path = root / 'distribution.p12'
    p12_path.write_bytes(decode_secret(os.environ[SECRET_NAMES[0]], SECRET_NAMES[0]))
    p12_path.chmod(0o600)
    keychain_password = secrets.token_urlsafe(48)
    run('Create temporary signing keychain', 'security', 'create-keychain', '-p', keychain_password, str(keychain))
    run('Configure temporary signing keychain', 'security', 'set-keychain-settings', '-lut', '21600', str(keychain))
    run('Unlock temporary signing keychain', 'security', 'unlock-keychain', '-p', keychain_password, str(keychain))
    try:
        run('Import P12 identity (check its password and embedded private key)', 'security', 'import', str(p12_path),
            '-P', os.environ[SECRET_NAMES[1]], '-k', str(keychain), '-t', 'cert', '-f', 'pkcs12',
            '-T', '/usr/bin/codesign', '-T', '/usr/bin/security')
    finally:
        p12_path.unlink(missing_ok=True)
    run('Allow Apple signing tools to use the imported private key', 'security', 'set-key-partition-list',
        '-S', 'apple-tool:,apple:,codesign:', '-s', '-k', keychain_password, str(keychain))
    # The random keychain password exists only in this process. Later build
    # steps use the unlocked keychain; neither GITHUB_ENV nor a file stores it.
    del keychain_password
    run('Enable temporary signing keychain', 'security', 'list-keychains', '-d', 'user', '-s',
        str(keychain), *original_keychains)
    identity_text = run('Find valid identities with private keys', 'security', 'find-identity',
                        '-v', '-p', 'codesigning', str(keychain)).decode('utf-8')
    identities = {match.group(1).upper(): match.group(2) for match in re.finditer(
        r'^\s*\d+\)\s+([0-9A-Fa-f]{40})\s+"([^"\r\n]+)"\s*$', identity_text, re.MULTILINE)}
    usable = [certificate for certificate in common_certificates
              if identities.get(hashlib.sha1(certificate).hexdigest().upper()) == expected_common_name]
    require(len(usable) == 1,
            'Expected exactly one usable distribution identity with its private key matching both profiles; check the P12 and selected certificate.')
    certificate = validate_certificate(usable[0], expected_common_name, team, now)

    # Xcode 16+ uses this directory. Its Apple release notes also state that the
    # old MobileDevice location is still read; duplicate installation is unneeded.
    profile_directory = Path.home() / 'Library/Developer/Xcode/UserData/Provisioning Profiles'
    profile_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not profile_directory.is_symlink(), 'Refusing to install profiles through a symbolic-link directory.')
    for expected, source, profile, _ in decoded_profiles:
        destination = profile_directory / f'{expected["uuid"]}.mobileprovision'
        require(not destination.exists() and not destination.is_symlink(),
                f'{expected["flavor"]} profile already exists on this runner; refusing to overwrite it.')
        with destination.open('xb') as stream:
            # Record ownership immediately after exclusive creation so cleanup
            # can remove a partially written profile if a later operation fails.
            state['installed_profiles'].append(str(destination))
            save_state(state_path, state)
            stream.write(source.read_bytes())
        destination.chmod(0o600)
        source.unlink()

    with Path(os.environ['GITHUB_ENV']).open('a', encoding='utf-8') as stream:
        stream.write(f'TWENDE_SIGNING_IDENTITY={certificate["sha1"]}\n')
        stream.write(f'TWENDE_SIGNING_CERTIFICATE_SHA256={certificate["sha256"]}\n')
    print(json.dumps({'signing_assets_validated': True, 'team_id': team,
                      'certificate': certificate,
                      'profiles': [{'flavor': expected['flavor'], 'bundle_id': expected['bundle'],
                                    'uuid': expected['uuid'], 'name': expected['name'],
                                    'expires_at': iso(profile['ExpirationDate'])}
                                   for expected, _, profile, _ in decoded_profiles]}, indent=2))


def main() -> int:
    try:
        install()
        return 0
    except SigningSetupError as error:
        print(f'::error::{error}', file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException):
        # Malformed inputs must not be reflected into the log, including via a
        # traceback or a parser exception containing decoded file contents.
        print('::error::Unable to install signing assets; an input or local operation was invalid. No secret contents were logged.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
