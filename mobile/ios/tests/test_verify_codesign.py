#!/usr/bin/env python3
"""Regression tests for verifier command/diagnostic handling, not signature proof.

The subprocess fixtures model documented CLI behavior. Real exported IPAs must
still pass Apple's codesign on the macOS runner before they are released.
"""

import argparse
import importlib.util
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile


spec = importlib.util.spec_from_file_location(
    'verify_ipa_codesign', Path(__file__).resolve().parents[1] / 'scripts' / 'verify-ipa.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class CodesignInvocationTests(unittest.TestCase):
    def test_optional_certificate_prefix_is_not_a_second_code_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary) / 'Twende Rider.app'
            prefix = Path(temporary) / 'signer-'
            report = {}

            def codesign(arguments, **kwargs):
                # Optional long-option values use "=". Separate operands are
                # code paths; the previous invocation supplied two code paths.
                paths = [value for value in arguments[1:] if not value.startswith('-')]
                options = [value for value in arguments if value.startswith('--extract-certificates=')]
                if len(paths) != 1 or len(options) != 1:
                    return subprocess.CompletedProcess(arguments, 1, b'', b'No such file or directory')
                output = Path(options[0].split('=', 1)[1] + '0')
                output.write_bytes(b'synthetic certificate parser fixture, not DER')
                self.assertEqual(paths, [str(app)])
                return subprocess.CompletedProcess(arguments, 0, b'', b'')

            with patch.object(verifier.subprocess, 'run', side_effect=codesign):
                leaf = verifier.extract_signing_certificate(app, prefix, report)
            self.assertEqual(leaf, Path(str(prefix) + '0'))
            self.assertTrue(leaf.is_file())
            self.assertEqual(report['verification_stage'], 'extract-signing-certificate')

    def test_entitlements_request_xml_on_stdout_for_plist_parser(self):
        expected = {'get-task-allow': False, 'aps-environment': 'production'}

        def codesign(arguments, **kwargs):
            output_path = arguments[arguments.index('--entitlements') + 1]
            output = (plistlib.dumps(expected)
                      if '--xml' in arguments and output_path == '-'
                      else b'[Dict] { [Key] get-task-allow [Value] false }')
            return subprocess.CompletedProcess(arguments, 0, output, b'Executable=/tmp/Twende.app/Twende')

        report = {}
        with patch.object(verifier.subprocess, 'run', side_effect=codesign):
            self.assertEqual(verifier.read_signed_entitlements(Path('/tmp/Twende.app'), report), expected)
        self.assertEqual(report['verification_stage'], 'read-signed-entitlements')

    def test_missing_certificate_is_not_a_successful_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.CompletedProcess([], 0, b'', b'')
            report = {}
            with patch.object(verifier.subprocess, 'run', return_value=result):
                with self.assertRaisesRegex(verifier.VerificationError, 'No signing certificate'):
                    verifier.extract_signing_certificate(
                        Path(temporary) / 'Twende.app', Path(temporary) / 'signer-', report)
            self.assertNotIn('verification_passed', report)

    def test_entitlements_must_still_be_a_dictionary(self):
        result = subprocess.CompletedProcess([], 0, plistlib.dumps(['not', 'entitlements']), b'')
        with patch.object(verifier.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(verifier.VerificationError, 'Cannot read'):
                verifier.read_signed_entitlements(Path('/tmp/Twende.app'), {})


class CodesignDiagnosticTests(unittest.TestCase):
    def test_failure_identifies_stage_without_stdout_paths_or_terminal_controls(self):
        app = Path('/private/tmp/twende-fixture/Twende.app')
        stderr = (f'\x1b[31m{app}: No such file or directory\x1b[0m\n'
                  + 'Additional tool context. ' * 300).encode()
        result = subprocess.CompletedProcess([], 1, b'SECRET_STDOUT_DO_NOT_LOG', stderr)
        report = {}
        with patch.object(verifier.subprocess, 'run', return_value=result):
            with self.assertRaises(verifier.VerificationError) as caught:
                verifier.read_signed_entitlements(app, report)
        message = str(caught.exception)
        self.assertIn('read-signed-entitlements: codesign failed with exit status 1', message)
        self.assertIn('No such file or directory', message)
        self.assertNotIn(str(app), message)
        self.assertNotIn('SECRET_STDOUT_DO_NOT_LOG', message)
        self.assertNotIn('\x1b', message)
        self.assertLessEqual(len(message), verifier.MAX_CODESIGN_DIAGNOSTIC_CHARS + 100)
        self.assertEqual(report['verification_stage'], 'read-signed-entitlements')

    def test_structured_or_encoded_signing_material_is_omitted(self):
        fixtures = [
            b'could not inspect\n<?xml version="1.0"?><plist><data>SECRET_DATA</data></plist>',
            b'could not inspect\n-----BEGIN PRIVATE KEY-----\nSECRET_DATA\n-----END PRIVATE KEY-----',
            b'could not inspect\nbplist00SECRET_DATA',
            b'could not inspect\n' + b'A' * 256,
        ]
        for stderr in fixtures:
            with self.subTest(stderr=stderr[:35]):
                message = verifier.codesign_diagnostic(stderr, ('codesign', '--display', '/tmp/app'))
                self.assertIn('could not inspect', message)
                self.assertNotIn('SECRET_DATA', message)
                self.assertNotIn('A' * 80, message)
                self.assertNotIn('BEGIN PRIVATE KEY', message)

    def test_profile_decoder_failure_never_exposes_process_output(self):
        result = subprocess.CompletedProcess([], 1, b'SECRET_STDOUT', b'SECRET_STDERR')
        with patch.object(verifier.subprocess, 'run', return_value=result):
            with self.assertRaises(verifier.VerificationError) as caught:
                verifier.run('security', 'cms', '-D', '-i', '/tmp/profile', stage='decode-provisioning-profile')
        self.assertEqual(str(caught.exception),
                         'decode-provisioning-profile: security failed with exit status 1.')

    def test_failed_actual_signature_check_stops_before_metadata_and_certificates(self):
        with tempfile.TemporaryDirectory() as temporary:
            ipa = Path(temporary) / 'synthetic-test.ipa'
            info = {
                'CFBundleIdentifier': 'com.example.twende',
                'CFBundleShortVersionString': '1.0.0',
                'CFBundleVersion': '1',
                'CFBundleSupportedPlatforms': ['iPhoneOS'],
                'TwendeAPIBaseURL': 'https://api.example.com',
            }
            with zipfile.ZipFile(ipa, 'w') as archive:
                archive.writestr('Payload/Twende.app/Info.plist', plistlib.dumps(info))
                archive.writestr('Payload/Twende.app/Twende', b'not a real executable')
            args = argparse.Namespace(ipa=str(ipa), source_commit=None,
                                      expected_bundle='com.example.twende', expected_version='1.0.0',
                                      expected_build='1', expected_api_origin=None)
            report = {'verification_passed': False}
            result = subprocess.CompletedProcess([], 1, b'', b'code object is not signed at all')
            with patch.object(verifier.sys, 'platform', 'darwin'), \
                    patch.object(verifier.shutil, 'which', return_value='/usr/bin/tool'), \
                    patch.object(verifier.subprocess, 'run', return_value=result) as execute:
                with self.assertRaisesRegex(verifier.VerificationError, 'verify-code-signature'):
                    verifier.inspect(args, report)
            self.assertEqual(execute.call_count, 1)
            self.assertEqual(execute.call_args.args[0][:4], ('codesign', '--verify', '--deep', '--strict'))
            self.assertFalse(report['verification_passed'])
            self.assertNotIn('code_signature_verified', report)
            self.assertEqual(report['verification_stage'], 'verify-code-signature')


if __name__ == '__main__':
    unittest.main()
