#!/usr/bin/env python3
"""Portable safety tests; these do not manufacture a verified signed IPA.

macOS codesign/security checks must still run against the real exported build.
"""

import importlib.util
from pathlib import Path
import stat
import tempfile
import unittest
import zipfile


spec = importlib.util.spec_from_file_location('verify_ipa', Path(__file__).resolve().parents[1] / 'scripts' / 'verify-ipa.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class FingerprintAndMetadataTests(unittest.TestCase):
    def test_fingerprint_formats_compare_identically(self):
        digest = '0123456789abcdef' * 4
        colon = ':'.join(digest[i:i + 2].upper() for i in range(0, len(digest), 2))
        self.assertEqual(verifier.normalize_sha256(digest), verifier.normalize_sha256(colon))

    def test_invalid_fingerprints_fail(self):
        for value in ('', 'A' * 40, 'G' * 64, '0' * 65, 'SHA256=' + '0' * 64):
            with self.subTest(value=value), self.assertRaises(verifier.VerificationError):
                verifier.normalize_sha256(value)

    def test_certificate_subject_has_exactly_one_common_name(self):
        subject = 'subject=\n    OU=559XDG3DY9\n    CN=Apple Distribution: Richard Kalambata (559XDG3DY9)\n'
        self.assertEqual(verifier.subject_attribute(subject, 'OU'), '559XDG3DY9')
        self.assertEqual(verifier.subject_attribute(subject, 'CN'),
                         'Apple Distribution: Richard Kalambata (559XDG3DY9)')
        with self.assertRaises(verifier.VerificationError):
            verifier.subject_attribute(subject + '    CN=Another identity\n', 'CN')
        with self.assertRaises(verifier.VerificationError):
            verifier.subject_attribute(subject, 'missing')

    def test_api_origin_normalizes_only_equivalent_origins(self):
        self.assertEqual(verifier.canonical_api_origin('https://API.example.com:443/'),
                         'https://api.example.com')
        self.assertEqual(verifier.canonical_api_origin('https://api.example.com:8443'),
                         'https://api.example.com:8443')
        self.assertEqual(verifier.canonical_api_origin('https://[2001:0db8::1]:443/'),
                         'https://[2001:db8::1]')

    def test_api_origin_rejects_credentials_paths_and_placeholder(self):
        for value in (None, '', 'http://api.example.com', 'https://api-not-configured.invalid',
                      'https://user:password@api.example.com', 'https://api.example.com/api',
                      'https://api.example.com?token=secret', 'https://api.example.com#fragment',
                      'https://api.example.com\n', 'https://api.example.com:99999',
                      'https://api.example.com\u00a0', 'https://api.example.com\u200b',
                      'https://api.example.com\\evil', 'https://%61pi.example.com',
                      'https://api.example.com:', 'https://api.example.com:0',
                      'https://bad_host.example.com', 'https://-bad.example.com',
                      'https://api-not-configured.invalid.'):
            with self.subTest(value=value), self.assertRaises((verifier.VerificationError, ValueError)):
                verifier.canonical_api_origin(value)

    def test_provenance_is_explicitly_workflow_supplied(self):
        provenance = verifier.build_provenance('a' * 40, 'https://github.com/owner/repo/actions/runs/123')
        self.assertEqual(provenance['source_commit'], 'a' * 40)
        self.assertIn('not proof of a reproducible build', provenance['evidence'])
        attempt_url = 'https://github.com/owner/repo/actions/runs/123/attempts/2'
        self.assertEqual(verifier.build_provenance('a' * 40, attempt_url)['workflow_run_url'], attempt_url)
        self.assertEqual(verifier.build_provenance(None, None), {})
        with self.assertRaises(verifier.VerificationError):
            verifier.build_provenance('short-sha', None)
        with self.assertRaises(verifier.VerificationError):
            verifier.build_provenance(None, 'https://github.com/owner/repo/actions/runs/123?token=secret')
        for suffix in ('/attempts/0', '/attempts/01', '/attempts/1/extra', '/attempts/1?secret=x',
                       '/attempts/-1', '/attempts/', '/unrelated'):
            with self.subTest(suffix=suffix), self.assertRaises(verifier.VerificationError):
                verifier.build_provenance(None, 'https://github.com/owner/repo/actions/runs/123' + suffix)

    def test_embedded_source_commit_matches_ci_expectation(self):
        sha = 'ab' * 20
        self.assertEqual(verifier.embedded_source_commit(sha, sha), sha)
        self.assertEqual(verifier.embedded_source_commit(sha.upper(), sha), sha)
        self.assertEqual(verifier.embedded_source_commit(sha, None), sha)
        self.assertIsNone(verifier.embedded_source_commit(None, None))
        for actual, expected in ((None, sha), ('cd' * 20, sha), ('short', sha), ('', None),
                                 ('$(TWENDE_SOURCE_COMMIT)', sha), (sha, 'short')):
            with self.subTest(actual=actual, expected=expected), self.assertRaises(verifier.VerificationError):
                verifier.embedded_source_commit(actual, expected)


class ZipExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='twende-ipa-verifier-test-')
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def archive(self, additional_entries=()):
        path = self.root / 'synthetic-archive.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            executable = zipfile.ZipInfo('Payload/Twende.app/Twende')
            executable.create_system = 3
            executable.external_attr = (stat.S_IFREG | 0o755) << 16
            archive.writestr(executable, b'synthetic parser fixture; not an executable')
            archive.writestr('Payload/Twende.app/Info.plist', b'synthetic parser fixture; not a plist')
            for name, contents in additional_entries:
                archive.writestr(name, contents)
        return path

    def test_safe_archive_extracts_and_preserves_executable_mode(self):
        app = verifier.extract_ipa(self.archive(), self.root / 'unpacked')
        self.assertEqual(app, self.root / 'unpacked/Payload/Twende.app')
        self.assertEqual(stat.S_IMODE((app / 'Twende').stat().st_mode), 0o755)

    def test_traversal_fails_before_any_member_is_written(self):
        destination = self.root / 'unpacked'
        with self.assertRaises(verifier.VerificationError):
            verifier.extract_ipa(self.archive([('../escape', b'bad')]), destination)
        self.assertFalse(destination.exists())
        self.assertFalse((self.root / 'escape').exists())

    def test_absolute_path_fails(self):
        with self.assertRaises(verifier.VerificationError):
            verifier.extract_ipa(self.archive([('/absolute', b'bad')]), self.root / 'unpacked')

    def test_case_collisions_fail_before_extracting_on_macos(self):
        destination = self.root / 'unpacked'
        with self.assertRaises(verifier.VerificationError):
            verifier.extract_ipa(self.archive([('Payload/Twende.app/info.plist', b'conflicting')]), destination)
        self.assertFalse(destination.exists())

    def test_symbolic_link_fails(self):
        link = zipfile.ZipInfo('Payload/Twende.app/link')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(verifier.VerificationError):
            verifier.extract_ipa(self.archive([(link, b'../../escape')]), self.root / 'unpacked')

    def test_multiple_top_level_apps_fail(self):
        with self.assertRaises(verifier.VerificationError):
            verifier.extract_ipa(self.archive([('Payload/Other.app/Info.plist', b'other')]), self.root / 'unpacked')


if __name__ == '__main__':
    unittest.main()
