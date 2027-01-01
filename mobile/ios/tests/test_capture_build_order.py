"""Build both current companions before creating any capture device.

The command/inspection fakes stop before device creation. No image, account or
Simulator is created by these orchestration tests.
"""

from contextlib import ExitStack, redirect_stdout
import importlib.util
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    'capture_build_order', Path(__file__).resolve().parents[1] / 'scripts' / 'capture-simulator.py')
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)
SOURCE = 'a' * 40
RUNTIME = 'com.apple.CoreSimulator.SimRuntime.iOS-26-2'


class StopBeforeDeviceCreation(Exception):
    pass


class CaptureBuildOrderTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='twende-build-order-test-')))
        stack.enter_context(redirect_stdout(io.StringIO()))
        self.developer = self.folder / 'Xcode/Contents/Developer'
        (self.developer / 'Applications/Simulator.app').mkdir(parents=True)
        self.events = []
        self.build_calls = []
        self.fail_build = None
        self.fail_inspection = None
        run_url = f'https://github.com/{CAPTURE.REPOSITORY}/actions/runs/123'
        stack.enter_context(patch.dict(CAPTURE.os.environ, {
            'GITHUB_REPOSITORY': CAPTURE.REPOSITORY,
            'GITHUB_REF': 'refs/heads/ios/2026-11-28-native-app',
            'GITHUB_SHA': SOURCE, 'GITHUB_RUN_ID': '123',
            'TWENDE_SIGNED_JOB_RESULT': 'success', 'TWENDE_API_ORIGIN': CAPTURE.OFFICIAL_ORIGIN,
            'TWENDE_RIDER_ARTIFACT_URL': run_url + '/artifacts/1',
            'TWENDE_FLEET_ARTIFACT_URL': run_url + '/artifacts/2',
            'RUNNER_TEMP': str(self.folder),
        }, clear=True))
        stack.enter_context(patch.object(CAPTURE.platform, 'system', return_value='Darwin'))
        stack.enter_context(patch.object(CAPTURE, 'OUTPUT', self.folder / 'output'))
        stack.enter_context(patch.object(CAPTURE, 'discover_simulator_catalog', return_value={}))
        stack.enter_context(patch.object(CAPTURE, 'select_simulator', return_value=(
            {'name': 'iPhone 17 Pro', 'deviceTypeIdentifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro'},
            {'identifier': RUNTIME, 'version': '26.2'})))
        stack.enter_context(patch.object(CAPTURE, 'command', side_effect=self.command))
        stack.enter_context(patch.object(CAPTURE, 'inspect_bundle', side_effect=self.inspect))

    def command(self, arguments, **kwargs):
        output = ''
        if arguments[:3] == ['git', 'rev-parse', 'HEAD']:
            output = SOURCE
        elif arguments[:2] == ['xcode-select', '-p']:
            output = str(self.developer)
        elif arguments[:3] == ['xcrun', '--sdk', 'iphonesimulator']:
            output = '26.5'
        elif arguments[:2] == ['xcodebuild', '-quiet']:
            scheme = arguments[arguments.index('-scheme') + 1]
            self.events.append(('build', scheme))
            self.build_calls.append((arguments, kwargs))
            if self.fail_build == scheme:
                raise CAPTURE.CaptureTimeout('Synthetic build exceeded its 900s deadline.')
        elif arguments[:3] == ['xcrun', 'simctl', 'create']:
            self.events.append(('create', 'capture device'))
            raise StopBeforeDeviceCreation()
        elif arguments[:2] == ['xcrun', 'simctl']:
            raise AssertionError('A Simulator operation ran before both builds and inspections completed.')
        return subprocess.CompletedProcess(arguments, 0, output, '')

    def inspect(self, app, bundle_id, source):
        self.events.append(('inspect', app.stem))
        self.assertEqual(source, SOURCE)
        self.assertIn('Release-iphonesimulator', str(app))
        if self.fail_inspection == app.stem:
            raise CAPTURE.CaptureError('Synthetic built-bundle source/signature mismatch.')
        return {'bundle_id': bundle_id, 'embedded_source_commit': source}

    def test_both_builds_and_inspections_precede_device_creation(self):
        with self.assertRaises(StopBeforeDeviceCreation):
            CAPTURE.main()
        self.assertEqual(self.events, [('build', 'TwendeRider'), ('inspect', 'TwendeRider'),
                                      ('build', 'TwendeFleet'), ('inspect', 'TwendeFleet'),
                                      ('create', 'capture device')])
        derived_paths = []
        for arguments, kwargs in self.build_calls:
            self.assertEqual(kwargs['timeout'], 900)
            self.assertEqual(arguments[arguments.index('-configuration') + 1], 'Release')
            self.assertEqual(arguments[arguments.index('-destination') + 1], 'generic/platform=iOS Simulator')
            self.assertEqual(arguments[arguments.index('-sdk') + 1], 'iphonesimulator')
            for setting in ['CODE_SIGN_IDENTITY=-', 'AD_HOC_CODE_SIGNING_ALLOWED=YES',
                            'MARKETING_VERSION=1.0.0', f'CURRENT_PROJECT_VERSION={CAPTURE.project_build_number()}',
                            'TWENDE_SOURCE_COMMIT=' + SOURCE, 'TWENDE_API_BASE_URL=' + CAPTURE.OFFICIAL_ORIGIN]:
                self.assertIn(setting, arguments)
            self.assertFalse(any(arg.startswith(('ARCHS=', 'ONLY_ACTIVE_ARCH=')) for arg in arguments))
            derived_paths.append(arguments[arguments.index('-derivedDataPath') + 1])
        self.assertEqual(len(set(derived_paths)), 2)
        self.assertFalse(CAPTURE.OUTPUT.exists())

    def test_headless_runner_still_builds_and_inspects_both_apps(self):
        (self.developer / 'Applications/Simulator.app').rmdir()
        with self.assertRaises(StopBeforeDeviceCreation):
            CAPTURE.main()
        self.assertEqual([item for step, item in self.events if step == 'inspect'],
                         ['TwendeRider', 'TwendeFleet'])
        self.assertFalse(CAPTURE.OUTPUT.exists())

    def test_capture_uses_project_build_and_rejects_ambiguous_versions(self):
        config = self.folder / 'Config'
        config.mkdir()
        with patch.object(CAPTURE, 'IOS_ROOT', self.folder):
            setting = config / 'Shared.xcconfig'
            setting.write_text('CURRENT_PROJECT_VERSION = 42\n')
            self.assertEqual(CAPTURE.project_build_number(), '42')
            setting.write_text('CURRENT_PROJECT_VERSION = 42\nCURRENT_PROJECT_VERSION = 43\n')
            with self.assertRaises(CAPTURE.CaptureError):
                CAPTURE.project_build_number()

    def test_second_build_timeout_stops_before_device_creation_or_publication(self):
        self.fail_build = 'TwendeFleet'
        with self.assertRaises(CAPTURE.CaptureTimeout):
            CAPTURE.main()
        self.assertEqual(self.events, [('build', 'TwendeRider'), ('inspect', 'TwendeRider'), ('build', 'TwendeFleet')])
        self.assertFalse(CAPTURE.OUTPUT.exists())

    def test_failed_built_bundle_inspection_stops_before_next_app_or_device(self):
        self.fail_inspection = 'TwendeRider'
        with self.assertRaisesRegex(CAPTURE.CaptureError, 'source/signature mismatch'):
            CAPTURE.main()
        self.assertEqual(self.events, [('build', 'TwendeRider'), ('inspect', 'TwendeRider')])
        self.assertFalse(CAPTURE.OUTPUT.exists())


if __name__ == '__main__':
    unittest.main()
