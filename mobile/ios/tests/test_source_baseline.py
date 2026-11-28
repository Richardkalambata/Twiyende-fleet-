"""Source freshness gates; no network, repository mutation or signing involved."""

import copy
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    'source_baseline', Path(__file__).resolve().parents[1] / 'scripts' / 'check-source-baseline.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

BASELINE = {
    'repository': 'Richardkalambata/Twiyende-fleet-',
    'release_commit': '80bb407810ec88e068f4142cebc58763a2af77de',
    'release_branches': ['twende-android-auth', 'twende-cloudflare'],
    'native_foundation_commit': '8cb22d229518bf7023a1003db0c7a8cd0747e10f',
    'older_snapshot_commit': 'd9c7786',
}
HEAD = 'a' * 40


class SourceBaselineTests(unittest.TestCase):
    def fake_git(self, *, head=HEAD, changed=False, missing=False, ancestry_ok=True, remote_ok=True):
        def invoke(*args):
            if args[:1] == ('rev-parse',):
                return subprocess.CompletedProcess(args, 0, head + '\n', '')
            if args[:2] == ('remote', 'get-url'):
                return subprocess.CompletedProcess(args, 0, 'https://github.com/' + BASELINE['repository'] + '.git\n', '')
            if args[:1] == ('merge-base',):
                return subprocess.CompletedProcess(args, 0 if ancestry_ok else 1, '', '')
            if args[:1] == ('ls-remote',):
                branches = BASELINE['release_branches'][:1] if missing else BASELINE['release_branches']
                lines = []
                for branch in branches:
                    sha = 'b' * 40 if changed and branch == branches[0] else BASELINE['release_commit']
                    lines.append(sha + '\trefs/heads/' + branch)
                return subprocess.CompletedProcess(args, 0 if remote_ok else 128, '\n'.join(lines) + '\n', '')
            raise AssertionError('Unexpected git command: ' + repr(args))
        return invoke

    def test_matching_release_heads_and_ancestry_pass(self):
        with patch.object(guard, 'git', side_effect=self.fake_git()) as mocked:
            report = guard.check_source(BASELINE, HEAD)
            checked_ancestors = [call.args[2] for call in mocked.call_args_list if call.args[0] == 'merge-base']
            self.assertEqual(checked_ancestors,
                             [BASELINE['release_commit'], BASELINE['native_foundation_commit']])
        self.assertEqual(report['head'], HEAD)
        self.assertEqual(set(report['release_heads'].values()), {BASELINE['release_commit']})
        self.assertIn('does not establish', guard.summary(report))

    def test_updated_release_head_blocks_and_identifies_new_source(self):
        with patch.object(guard, 'git', side_effect=self.fake_git(changed=True)):
            with self.assertRaisesRegex(guard.SourceGuardError, 'Release source changed') as raised:
                guard.check_source(BASELINE, HEAD)
        self.assertIn('twende-android-auth=' + 'b' * 40, str(raised.exception))
        self.assertIn('No automatic merge', str(raised.exception))

    def test_missing_release_branch_blocks(self):
        with patch.object(guard, 'git', side_effect=self.fake_git(missing=True)):
            with self.assertRaisesRegex(guard.SourceGuardError, 'required release branches are missing'):
                guard.check_source(BASELINE, HEAD)

    def test_unknown_or_wrong_checked_out_commit_blocks(self):
        for head in ('unknown', 'c' * 40):
            with self.subTest(head=head), patch.object(guard, 'git', side_effect=self.fake_git(head=head)):
                with self.assertRaises(guard.SourceGuardError):
                    guard.check_source(BASELINE, HEAD)

    def test_missing_source_ancestry_blocks_before_remote_lookup(self):
        with patch.object(guard, 'git', side_effect=self.fake_git(ancestry_ok=False)) as mocked:
            with self.assertRaisesRegex(guard.SourceGuardError, 'not an ancestor'):
                guard.check_source(BASELINE, HEAD)
            self.assertFalse(any(call.args[0] == 'ls-remote' for call in mocked.call_args_list))

    def test_unreachable_remote_blocks(self):
        with patch.object(guard, 'git', side_effect=self.fake_git(remote_ok=False)):
            with self.assertRaisesRegex(guard.SourceGuardError, 'could not be fetched'):
                guard.check_source(BASELINE, HEAD)

    def test_untrusted_baseline_repository_or_ref_cannot_reach_git(self):
        for field, value in (('repository', 'other/repo'),
                             ('release_branches', ['--upload-pack=unexpected']),
                             ('release_commit', '--unexpected'),
                             ('native_foundation_commit', 'd9c7786' + '0' * 33)):
            baseline = copy.deepcopy(BASELINE)
            baseline[field] = value
            with self.subTest(field=field), patch.object(guard, 'git') as mocked:
                with self.assertRaises(guard.SourceGuardError):
                    guard.check_source(baseline, HEAD)
                mocked.assert_not_called()

    def test_unexpected_or_duplicate_remote_ref_blocks(self):
        sha = BASELINE['release_commit']
        for output in (sha + '\trefs/heads/other\n',
                       sha + '\trefs/heads/twende-android-auth\n' + sha + '\trefs/heads/twende-android-auth\n',
                       'invalid\trefs/heads/twende-android-auth\n'):
            with self.subTest(output=output), self.assertRaises(guard.SourceGuardError):
                guard.remote_heads(output, BASELINE['release_branches'])


if __name__ == '__main__':
    unittest.main()
