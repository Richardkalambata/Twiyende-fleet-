"""Catalog cold-start recovery without starting a Simulator or changing pixels."""

import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    'capture_simulator', Path(__file__).resolve().parents[1] / 'scripts' / 'capture-simulator.py')
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)

COMMAND = ['xcrun', 'simctl', 'list', '--json']
RUNTIME = 'com.apple.CoreSimulator.SimRuntime.iOS-26-2'
DEVICE_TYPE = 'com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro'
CATALOG = {
    'runtimes': [{'identifier': RUNTIME, 'version': '26.2', 'isAvailable': True}],
    'devices': {RUNTIME: [{'name': 'iPhone 17 Pro', 'isAvailable': True,
                          'deviceTypeIdentifier': DEVICE_TYPE}]},
    'devicetypes': [{'identifier': DEVICE_TYPE, 'name': 'iPhone 17 Pro'}],
}


def result(value=CATALOG, *, raw=None, returncode=0, stderr=''):
    return subprocess.CompletedProcess(COMMAND, returncode,
                                       json.dumps(value) if raw is None else raw, stderr)


class CaptureStartupTests(unittest.TestCase):
    def setUp(self):
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.enterContext(redirect_stdout(self.stdout))
        self.enterContext(redirect_stderr(self.stderr))

    def assert_catalog_reads(self, mocked, count):
        self.assertEqual(mocked.call_count, count)
        for call in mocked.call_args_list:
            self.assertEqual(call.args[0], COMMAND)
            self.assertEqual(call.kwargs['timeout'], 360)
            self.assertEqual(call.kwargs['cwd'], CAPTURE.REPOSITORY_ROOT)

    def test_ready_catalog_is_read_once_and_selects_real_inventory_device(self):
        with patch.object(CAPTURE, 'run_with_file_output', return_value=result()) as mocked:
            catalog = CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 1)
        self.assertEqual(catalog, CATALOG)
        device, runtime = CAPTURE.select_simulator(catalog)
        self.assertEqual(device['deviceTypeIdentifier'], DEVICE_TYPE)
        self.assertEqual(runtime['identifier'], RUNTIME)
        self.assertNotIn('Retrying', self.stderr.getvalue())

    def test_timeout_retries_one_catalog_read_without_boot_or_gui_side_effects(self):
        timeout = subprocess.TimeoutExpired(COMMAND, 360, output=b'partial startup', stderr=b'service starting')
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=[timeout, result()]) as mocked:
            catalog = CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 2)
        self.assertEqual(catalog, CATALOG)
        self.assertIn('Retrying the catalog read once', self.stderr.getvalue())
        self.assertIn('partial startup', self.stderr.getvalue())

    def test_second_timeout_fails_with_no_third_attempt(self):
        timeouts = [subprocess.TimeoutExpired(COMMAND, 360), subprocess.TimeoutExpired(COMMAND, 360)]
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=timeouts) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureTimeout, '360s capture deadline'):
                CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 2)

    def test_nonzero_exit_does_not_retry(self):
        with patch.object(CAPTURE, 'run_with_file_output', return_value=result(returncode=1, stderr='runtime service failed')) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureError, 'failed with status 1') as raised:
                CAPTURE.discover_simulator_catalog()
        self.assertNotIsInstance(raised.exception, CAPTURE.CaptureTimeout)
        self.assert_catalog_reads(mocked, 1)

    def test_missing_executable_does_not_retry(self):
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=FileNotFoundError(2, 'missing')) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureError, 'could not start') as raised:
                CAPTURE.discover_simulator_catalog()
        self.assertNotIsInstance(raised.exception, CAPTURE.CaptureTimeout)
        self.assert_catalog_reads(mocked, 1)

    def test_invalid_json_does_not_retry_or_accept_partial_inventory(self):
        for raw in ['{"runtimes":', '<html>service unavailable</html>', '[' * 2000]:
            with self.subTest(raw=raw[:30]), patch.object(CAPTURE, 'run_with_file_output', return_value=result(raw=raw)) as mocked:
                with self.assertRaisesRegex(CAPTURE.CaptureError, 'invalid JSON') as raised:
                    CAPTURE.discover_simulator_catalog()
                self.assertNotIsInstance(raised.exception, CAPTURE.CaptureTimeout)
                self.assert_catalog_reads(mocked, 1)

    def test_wrong_catalog_shapes_fail_without_retry(self):
        malformed = [[], None, {}, {**CATALOG, 'runtimes': {}}, {**CATALOG, 'devices': []},
                     {**CATALOG, 'devicetypes': None}, {**CATALOG, 'runtimes': [None]},
                     {**CATALOG, 'runtimes': [{'identifier': RUNTIME, 'version': 26.2, 'isAvailable': True}]},
                     {**CATALOG, 'devices': {RUNTIME: {}}},
                     {**CATALOG, 'devices': {RUNTIME: [None]}},
                     {**CATALOG, 'devices': {RUNTIME: [{'name': 'iPhone 17 Pro', 'isAvailable': True,
                                                       'deviceTypeIdentifier': 123}]}},
                     {**CATALOG, 'devicetypes': [{'identifier': None, 'name': 'iPhone 17 Pro'}]}]
        for value in malformed:
            with self.subTest(value=value), patch.object(CAPTURE, 'run_with_file_output', return_value=result(value)) as mocked:
                with self.assertRaisesRegex(CAPTURE.CaptureError, 'JSON shape'):
                    CAPTURE.discover_simulator_catalog()
                self.assert_catalog_reads(mocked, 1)

    def test_timeout_then_bad_json_stops_without_another_retry(self):
        responses = [subprocess.TimeoutExpired(COMMAND, 360), result(raw='{')]
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=responses) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureError, 'invalid JSON'):
                CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 2)

    def test_valid_empty_catalog_is_not_fabricated_or_retried(self):
        empty = {'runtimes': [], 'devices': {}, 'devicetypes': []}
        with patch.object(CAPTURE, 'run_with_file_output', return_value=result(empty)) as mocked:
            catalog = CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 1)
        with self.assertRaisesRegex(CAPTURE.CaptureError, 'No installed, available iPhone Simulator'):
            CAPTURE.select_simulator(catalog)

    def test_missing_device_type_uses_existing_catalog_resolution(self):
        catalog = copy.deepcopy(CATALOG)
        del catalog['devices'][RUNTIME][0]['deviceTypeIdentifier']
        with patch.object(CAPTURE, 'run_with_file_output', return_value=result(catalog)) as mocked:
            actual = CAPTURE.discover_simulator_catalog()
        self.assert_catalog_reads(mocked, 1)
        device, _ = CAPTURE.select_simulator(actual)
        self.assertEqual(device['deviceTypeIdentifier'], DEVICE_TYPE)

    def test_json_command_forwards_operation_specific_timeout(self):
        with patch.object(CAPTURE, 'run_with_file_output', return_value=result({'ready': True})) as mocked:
            self.assertEqual(CAPTURE.json_command(['probe'], timeout=37), {'ready': True})
        self.assertEqual(mocked.call_args.kwargs['timeout'], 37)

    def test_timeout_retains_bounded_diagnostics_and_capture_error_compatibility(self):
        timeout = subprocess.TimeoutExpired(COMMAND, 360, output=b'x' * 20_000, stderr=b'y' * 20_000)
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=timeout):
            with self.assertRaises(CAPTURE.CaptureTimeout) as raised:
                CAPTURE.command(COMMAND, timeout=360)
        self.assertIsInstance(raised.exception, CAPTURE.CaptureError)
        message = str(raised.exception)
        self.assertLess(len(message), 5000)
        self.assertIn('Partial stdout:', message)
        self.assertIn('Partial stderr:', message)


if __name__ == '__main__':
    unittest.main()
