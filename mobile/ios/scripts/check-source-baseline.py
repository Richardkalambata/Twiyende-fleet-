#!/usr/bin/env python3
"""Read-only source freshness gate, run before installing any signing material.

This verifies repository ancestry and current release-branch tips. It does not
establish which commit a live production deployment is serving. Changed source
must be reviewed and integrated deliberately; this script never merges it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys


REPOSITORY = 'Richardkalambata/Twiyende-fleet-'
RELEASE_BRANCHES = ['twende-android-auth', 'twende-cloudflare']
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
BASELINE_PATH = Path(__file__).resolve().parents[1] / 'source-baseline.json'


class SourceGuardError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SourceGuardError(message)


def is_commit(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{40}', value) is not None


def validate_baseline(value: object) -> dict:
    require(isinstance(value, dict), 'The source baseline must be a JSON object.')
    require(value.get('repository') == REPOSITORY, 'The source baseline repository is not the expected Twende repository.')
    require(value.get('release_branches') == RELEASE_BRANCHES,
            'The source baseline must identify both expected Twende release branches in the expected order.')
    for field in ('release_commit', 'native_foundation_commit'):
        require(is_commit(value.get(field)), f'The source baseline {field} must be a full lowercase Git commit SHA.')
    older = value.get('older_snapshot_commit')
    require(isinstance(older, str) and re.fullmatch(r'[0-9a-f]{7,40}', older) is not None,
            'The older snapshot reference must be a hexadecimal Git commit prefix.')
    require(not value['release_commit'].startswith(older)
            and not value['native_foundation_commit'].startswith(older),
            'The release and native foundation must not use the older attached snapshot.')
    return value


def git(*arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(['git', *arguments], cwd=REPOSITORY_ROOT, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        # Omit raw stderr/remote strings, which could contain authentication data.
        raise SourceGuardError('Git source verification could not complete; signing is blocked.') from error


def remote_heads(output: str, branches: list[str]) -> dict[str, str]:
    expected_refs = {'refs/heads/' + branch: branch for branch in branches}
    heads: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split()
        require(len(parts) == 2 and is_commit(parts[0]) and parts[1] in expected_refs,
                'The remote returned an unexpected release-ref response; signing is blocked.')
        branch = expected_refs[parts[1]]
        require(branch not in heads, 'The remote returned duplicate release refs; signing is blocked.')
        heads[branch] = parts[0]
    require(set(heads) == set(branches), 'One or more required release branches are missing; signing is blocked.')
    return heads


def check_source(baseline: dict, github_sha: str | None = None) -> dict:
    baseline = validate_baseline(baseline)
    head_result = git('rev-parse', '--verify', 'HEAD^{commit}')
    head = head_result.stdout.strip()
    require(head_result.returncode == 0 and is_commit(head),
            'The checked-out HEAD could not be resolved to a commit; signing is blocked.')
    if github_sha is not None:
        require(is_commit(github_sha) and head == github_sha,
                'The checked-out HEAD does not equal GITHUB_SHA; signing is blocked.')

    # Permit the HTTPS and SSH forms of this exact GitHub repository only.
    # Do not print the remote URL: a user-provided remote might embed credentials.
    origin_result = git('remote', 'get-url', 'origin')
    origin = origin_result.stdout.strip()
    allowed_origins = {
        'https://github.com/' + REPOSITORY,
        'https://github.com/' + REPOSITORY + '.git',
        'git@github.com:' + REPOSITORY,
        'git@github.com:' + REPOSITORY + '.git',
        'ssh://git@github.com/' + REPOSITORY,
        'ssh://git@github.com/' + REPOSITORY + '.git',
    }
    require(origin_result.returncode == 0 and origin in allowed_origins,
            'Origin does not identify the expected Twende GitHub repository; signing is blocked.')

    for field in ('release_commit', 'native_foundation_commit'):
        result = git('merge-base', '--is-ancestor', baseline[field], head)
        require(result.returncode == 0,
                f'The recorded {field} {baseline[field]} is unavailable or is not an ancestor of HEAD {head}; signing is blocked.')

    refs = ['refs/heads/' + branch for branch in baseline['release_branches']]
    tips = git('ls-remote', '--exit-code', 'origin', *refs)
    require(tips.returncode == 0, 'Current release heads could not be fetched from origin; signing is blocked.')
    heads = remote_heads(tips.stdout, baseline['release_branches'])
    changed = {branch: sha for branch, sha in heads.items() if sha != baseline['release_commit']}
    if changed:
        changed_text = ', '.join(f'{branch}={sha}' for branch, sha in changed.items())
        raise SourceGuardError(
            f'Release source changed: {changed_text}. Recorded source is {baseline["release_commit"]}. '
            'Review and integrate the current source, then update source-baseline.json before signing. No automatic merge was performed.')
    return {
        'repository': baseline['repository'],
        'head': head,
        'release_commit': baseline['release_commit'],
        'release_heads': heads,
        'native_foundation_commit': baseline['native_foundation_commit'],
        'older_snapshot_commit': baseline['older_snapshot_commit'],
        'baseline_file': 'mobile/ios/source-baseline.json',
    }


def summary(report: dict) -> str:
    lines = [
        '### Twende source verification passed',
        '',
        f'- Repository: `{report["repository"]}`',
        f'- Checked-out build commit: `{report["head"]}`',
        f'- Recorded release source: `{report["release_commit"]}`',
        f'- Native foundation: `{report["native_foundation_commit"]}`',
        f'- Older snapshot excluded as the source baseline: `{report["older_snapshot_commit"]}`',
        f'- Baseline file: `{report["baseline_file"]}`',
    ]
    lines += [f'- Current `{branch}` head: `{sha}`' for branch, sha in report['release_heads'].items()]
    lines += ['', 'Both current release heads match the recorded source, and the release source and native foundation are ancestors of this build commit.',
              'This repository check does not establish the commit served by a live production deployment.', '']
    return '\n'.join(lines)


def emit(text: str) -> None:
    print(text)
    destination = os.environ.get('GITHUB_STEP_SUMMARY')
    if destination:
        with Path(destination).open('a', encoding='utf-8') as stream:
            stream.write(text + '\n')


def main() -> int:
    try:
        require(BASELINE_PATH.is_file() and BASELINE_PATH.stat().st_size < 64 * 1024,
                'A bounded source-baseline.json file is required before signing.')
        baseline = json.loads(BASELINE_PATH.read_text(encoding='utf-8'))
        report = check_source(baseline, os.environ.get('GITHUB_SHA'))
        emit(summary(report))
        return 0
    except SourceGuardError as error:
        emit('### Twende source verification blocked signing\n\n' + str(error) + '\n')
    except (OSError, ValueError, TypeError):
        # Fail closed without reproducing potentially malformed source file data.
        emit('### Twende source verification blocked signing\n\nThe source baseline or verification output could not be read safely.\n')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
