#!/usr/bin/env python3
"""Restore the runner keychain list and remove this job's signing assets."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def quiet_security(*arguments: str) -> bool:
    try:
        result = subprocess.run(('security', *arguments), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False, timeout=60)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main() -> int:
    if not os.environ.get('RUNNER_TEMP'):
        print('::error::Signing cleanup requires RUNNER_TEMP.', file=sys.stderr)
        return 1
    root = Path(os.environ['RUNNER_TEMP']).resolve() / 'twende-ios-signing'
    if not root.exists() and not root.is_symlink():
        print('No temporary signing assets were installed.')
        return 0
    if root.is_symlink() or not root.is_dir():
        print('::error::Refusing an unsafe temporary signing directory.', file=sys.stderr)
        return 1
    failed = False
    state = {}
    state_path = root / 'state.json'
    if state_path.is_file() and not state_path.is_symlink():
        try:
            state = json.loads(state_path.read_text(encoding='utf-8'))
            if not isinstance(state, dict) or state.get('version') != 1:
                raise ValueError()
            original_keychains = state['original_keychains']
            if not isinstance(original_keychains, list) or not all(
                    isinstance(path, str) and path.startswith('/') and '\x00' not in path
                    for path in original_keychains):
                raise ValueError()
            if not quiet_security('list-keychains', '-d', 'user', '-s', *original_keychains):
                print('::error::Unable to restore the original keychain search list.', file=sys.stderr)
                failed = True
        except (OSError, ValueError, KeyError, TypeError):
            print('::error::Unable to read the signing cleanup state safely.', file=sys.stderr)
            failed = True
    keychain = root / 'twende-signing.keychain-db'
    if keychain.exists() and not quiet_security('delete-keychain', str(keychain)):
        print('::error::Unable to delete the temporary signing keychain with security.', file=sys.stderr)
        failed = True
    profile_directory = Path.home() / 'Library/Developer/Xcode/UserData/Provisioning Profiles'
    installed = state.get('installed_profiles', []) if isinstance(state, dict) else []
    if not isinstance(installed, list):
        installed = []
        failed = True
    for raw_path in installed:
        if not isinstance(raw_path, str):
            failed = True
            continue
        path = Path(raw_path)
        if (path.parent != profile_directory or profile_directory.is_symlink()
                or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.mobileprovision', path.name)):
            print('::error::Refusing an unexpected profile path during signing cleanup.', file=sys.stderr)
            failed = True
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            print('::error::Unable to remove an installed provisioning profile.', file=sys.stderr)
            failed = True
    try:
        shutil.rmtree(root)
    except OSError:
        print('::error::Unable to remove the temporary signing directory.', file=sys.stderr)
        failed = True
    if not failed:
        print('Restored the keychain search list and removed temporary signing assets.')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
