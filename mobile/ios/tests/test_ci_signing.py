"""Negative-input tests for the signing gate; no Apple credentials are used."""

import copy
import datetime as dt
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/install-ci-signing.py'
SPEC = importlib.util.spec_from_file_location('twende_ci_signing', SCRIPT)
signing = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(signing)
CLEANUP_SPEC = importlib.util.spec_from_file_location('twende_ci_cleanup', SCRIPT.with_name('cleanup-ci-signing.py'))
cleanup = importlib.util.module_from_spec(CLEANUP_SPEC)
CLEANUP_SPEC.loader.exec_module(cleanup)


class SigningValidationTests(unittest.TestCase):
    def setUp(self):
        self.team, _, self.selectors = signing.selectors({})
        self.expected = self.selectors[0]
        self.now = dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc)
        self.profile = {
            'UUID': self.expected['uuid'], 'Name': self.expected['name'],
            'TeamIdentifier': [self.team], 'Platform': ['iOS'],
            'CreationDate': self.now - dt.timedelta(days=1),
            'ExpirationDate': self.now + dt.timedelta(days=365),
            'ApplicationIdentifierPrefix': [self.team],
            'DeveloperCertificates': [b'test-certificate-bytes'],
            'Entitlements': {
                'com.apple.developer.team-identifier': self.team,
                'application-identifier': self.team + '.' + self.expected['bundle'],
                'get-task-allow': False, 'aps-environment': 'production',
            },
        }

    def validate(self, profile=None):
        return signing.validate_profile(self.profile if profile is None else profile,
                                        self.expected, self.team, self.now)

    def test_valid_profile_and_legacy_app_id_prefix(self):
        self.assertEqual(self.validate(), {b'test-certificate-bytes'})
        self.profile['ApplicationIdentifierPrefix'] = ['LEGACY0001']
        self.profile['Entitlements']['application-identifier'] = 'LEGACY0001.' + self.expected['bundle']
        self.assertEqual(self.validate(), {b'test-certificate-bytes'})

    def test_wrong_uuid_or_name_rejected(self):
        for key, value in [('UUID', self.selectors[1]['uuid']), ('Name', 'Another profile')]:
            with self.subTest(key=key):
                profile = copy.deepcopy(self.profile)
                profile[key] = value
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)

    def test_wrong_team_platform_or_bundle_rejected(self):
        cases = [('TeamIdentifier', ['OTHER00001']), ('Platform', ['macOS'])]
        for key, value in cases:
            with self.subTest(key=key):
                profile = copy.deepcopy(self.profile)
                profile[key] = value
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)
        for bundle in ['*', self.selectors[1]['bundle'], 'prefix.' + self.expected['bundle']]:
            with self.subTest(bundle=bundle):
                profile = copy.deepcopy(self.profile)
                profile['Entitlements']['application-identifier'] = self.team + '.' + bundle
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)

    def test_development_adhoc_enterprise_or_missing_push_rejected(self):
        for key, value in [('ProvisionedDevices', []), ('ProvisionsAllDevices', True)]:
            with self.subTest(key=key):
                profile = copy.deepcopy(self.profile)
                profile[key] = value
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)
        for key, value in [('get-task-allow', True), ('aps-environment', 'development'),
                           ('aps-environment', None), ('com.apple.developer.team-identifier', 'OTHER00001')]:
            with self.subTest(key=key, value=value):
                profile = copy.deepcopy(self.profile)
                profile['Entitlements'][key] = value
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)

    def test_invalid_validity_dates_and_certificates_rejected(self):
        for key, value in [('ExpirationDate', self.now), ('CreationDate', self.now + dt.timedelta(seconds=1)),
                           ('DeveloperCertificates', []), ('DeveloperCertificates', ['not binary'])]:
            with self.subTest(key=key):
                profile = copy.deepcopy(self.profile)
                profile[key] = value
                with self.assertRaises(signing.SigningSetupError):
                    self.validate(profile)

    def test_base64_accepts_wrapping_but_rejects_invalid_or_empty(self):
        self.assertEqual(signing.decode_secret('dG Vz\ndA==\n', 'TEST_INPUT'), b'test')
        for value in ['', '%%%', 'dGVzdA', '😃']:
            with self.subTest(value=value), self.assertRaises(signing.SigningSetupError):
                signing.decode_secret(value, 'TEST_INPUT')

    def test_selector_injection_or_duplicate_profiles_rejected(self):
        for env in [{'TWENDE_TEAM_ID': '559XDG3DY9\nEVIL=1'},
                    {'TWENDE_RIDER_PROFILE_UUID': '../bad'},
                    {'TWENDE_FLEET_PROFILE_UUID': self.expected['uuid']},
                    {'TWENDE_RIDER_PROFILE_NAME': 'Name\nEVIL=1'},
                    {'TWENDE_SIGNING_CERTIFICATE_COMMON_NAME': 'Apple Development: Richard Kalambata (559XDG3DY9)'}]:
            with self.subTest(env=env), self.assertRaises(signing.SigningSetupError):
                signing.selectors(env)

    def test_certificate_metadata_must_match_team_name_and_validity(self):
        metadata = (b'subject=CN=Apple Distribution: Richard Kalambata (559XDG3DY9),OU=559XDG3DY9,O=Richard Kalambata\n'
                    b'notBefore=Nov 27 00:00:00 2026 GMT\nnotAfter=Nov 28 00:00:00 2027 GMT\nserial=01\n')
        with patch.object(signing, 'run', return_value=metadata):
            result = signing.validate_certificate(b'test-der', signing.DEFAULT_CERTIFICATE_COMMON_NAME, self.team, self.now)
            self.assertEqual(len(result['sha1']), 40)
            self.assertEqual(len(result['sha256']), 64)
        for invalid in [metadata.replace(b'OU=559XDG3DY9', b'OU=OTHER00001'),
                        metadata.replace(b'Apple Distribution:', b'Apple Development:'),
                        metadata.replace(b'notAfter=Nov 28 00:00:00 2027', b'notAfter=Nov 28 00:00:00 2026')]:
            with self.subTest(metadata=invalid), patch.object(signing, 'run', return_value=invalid):
                with self.assertRaises(signing.SigningSetupError):
                    signing.validate_certificate(b'test-der', signing.DEFAULT_CERTIFICATE_COMMON_NAME, self.team, self.now)


class SigningCleanupTests(unittest.TestCase):
    def test_missing_signing_directory_is_successful_noop(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(cleanup.os.environ, {'RUNNER_TEMP': temporary}), patch('sys.stdout', new=io.StringIO()):
            self.assertEqual(cleanup.main(), 0)

    def test_restores_keychain_list_and_removes_only_temporary_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            # macOS exposes its temp directory through /var -> /private/var.
            # Match the cleanup helper's canonical RUNNER_TEMP path.
            root = Path(temporary).resolve() / 'twende-ios-signing'
            root.mkdir()
            (root / 'state.json').write_text(json.dumps({'version': 1, 'original_keychains': ['/original.keychain'],
                                                        'installed_profiles': []}))
            keychain = root / 'twende-signing.keychain-db'
            keychain.write_bytes(b'test-keychain')
            unrelated = Path(temporary) / 'unrelated'
            unrelated.write_text('keep')
            with patch.dict(cleanup.os.environ, {'RUNNER_TEMP': temporary}), patch.object(cleanup, 'quiet_security', return_value=True) as security, patch('sys.stdout', new=io.StringIO()):
                self.assertEqual(cleanup.main(), 0)
            self.assertEqual(security.call_args_list[0].args, ('list-keychains', '-d', 'user', '-s', '/original.keychain'))
            self.assertEqual(security.call_args_list[1].args, ('delete-keychain', str(keychain)))
            self.assertFalse(root.exists())
            self.assertEqual(unrelated.read_text(), 'keep')

    def test_cleanup_rejects_profile_paths_outside_xcode_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / 'twende-ios-signing'
            root.mkdir()
            outside = Path(temporary) / 'do-not-delete.mobileprovision'
            outside.write_bytes(b'keep')
            (root / 'state.json').write_text(json.dumps({'version': 1, 'original_keychains': [],
                                                        'installed_profiles': [str(outside)]}))
            with patch.dict(cleanup.os.environ, {'RUNNER_TEMP': temporary}), patch.object(cleanup, 'quiet_security', return_value=True), patch('sys.stderr', new=io.StringIO()):
                self.assertEqual(cleanup.main(), 1)
            self.assertEqual(outside.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
