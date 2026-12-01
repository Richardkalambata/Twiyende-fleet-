"""A bootstatus timeout never substitutes for an observed exact-device state."""

import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    'capture_boot_readiness', Path(__file__).resolve().parents[1] / 'scripts' / 'capture-simulator.py')
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)

UDID = 'ABCD1234-1234-1234-1234-123456789ABC'
OTHER_UDID = 'CCCC1234-1234-1234-1234-123456789ABC'
RUNTIME = 'com.apple.CoreSimulator.SimRuntime.iOS-26-2'
OTHER_RUNTIME = 'com.apple.CoreSimulator.SimRuntime.iOS-26-1'
BOOT_COMMAND = ['xcrun', 'simctl', 'bootstatus', UDID, '-b']
QUERY_COMMAND = ['xcrun', 'simctl', 'list', 'devices', '--json']
BOOTED = {'devices': {RUNTIME: [{'udid': UDID, 'state': 'Booted', 'isAvailable': True}]}}


def query_result(value=BOOTED, *, raw=None, returncode=0):
    return subprocess.CompletedProcess(QUERY_COMMAND, returncode,
                                       json.dumps(value) if raw is None else raw, '')


class CaptureBootReadinessTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.stdout = stack.enter_context(redirect_stdout(io.StringIO()))
        self.stderr = stack.enter_context(redirect_stderr(io.StringIO()))

    def timeout(self):
        return subprocess.TimeoutExpired(BOOT_COMMAND, 360)

    def assert_one_fallback_query(self, mocked):
        self.assertEqual(mocked.call_count, 2)
        boot, query = mocked.call_args_list
        self.assertEqual(boot.args[0], BOOT_COMMAND)
        self.assertEqual(boot.kwargs['timeout'], 360)
        self.assertEqual(query.args[0], QUERY_COMMAND)
        self.assertEqual(query.kwargs['timeout'], 60)

    def test_bootstatus_success_does_not_query_state_or_invent_an_observation(self):
        success = subprocess.CompletedProcess(BOOT_COMMAND, 0, '', '')
        with patch.object(CAPTURE, 'run_with_file_output', return_value=success) as mocked:
            observed = CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(mocked.call_args.args[0], BOOT_COMMAND)
        self.assertEqual(observed['bootstatus_result'], 'success')
        self.assertEqual(observed['bootstatus_deadline_seconds'], 360)
        self.assertFalse(observed['timeout_fallback_used'])
        self.assertIsNone(observed['device_state_after_timeout'])

    def test_timeout_and_exact_booted_device_record_timeout_without_claiming_success(self):
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_result()]) as mocked:
            observed = CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
        self.assert_one_fallback_query(mocked)
        self.assertEqual(observed['bootstatus_result'], 'timeout')
        self.assertTrue(observed['timeout_fallback_used'])
        state = observed['device_state_after_timeout']
        self.assertEqual((state['udid'], state['runtime_identifier'], state['state']), (UDID, RUNTIME, 'Booted'))
        self.assertIs(state['is_available'], True)
        self.assertEqual(state['query_deadline_seconds'], 60)
        self.assertTrue(state['observed_at_utc'])
        self.assertIn('actual app readiness remains mandatory', self.stderr.getvalue())

    def test_booting_shutdown_unavailable_or_wrong_state_cannot_continue(self):
        for state, available in [('Booting', True), ('Shutdown', True), ('Booted', False),
                                 ('booted', True), ('Booted', 1), (None, True)]:
            catalog = {'devices': {RUNTIME: [{'udid': UDID, 'state': state, 'isAvailable': available}]}}
            with self.subTest(state=state, available=available), patch.object(
                    CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_result(catalog)]) as mocked:
                with self.assertRaisesRegex(CAPTURE.CaptureError, 'not available and Booted'):
                    CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
                self.assert_one_fallback_query(mocked)

    def test_another_booted_device_is_not_a_substitute(self):
        catalog = {'devices': {RUNTIME: [{'udid': OTHER_UDID, 'state': 'Booted', 'isAvailable': True}]}}
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_result(catalog)]) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureError, 'missing or ambiguous'):
                CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
        self.assert_one_fallback_query(mocked)

    def test_duplicate_udid_or_changed_runtime_is_rejected(self):
        duplicate = copy.deepcopy(BOOTED)
        duplicate['devices'][OTHER_RUNTIME] = copy.deepcopy(BOOTED['devices'][RUNTIME])
        moved = {'devices': {OTHER_RUNTIME: copy.deepcopy(BOOTED['devices'][RUNTIME])}}
        for catalog, expected in [(duplicate, 'missing or ambiguous'), (moved, 'runtime changed')]:
            with self.subTest(catalog=catalog), patch.object(
                    CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_result(catalog)]) as mocked:
                with self.assertRaisesRegex(CAPTURE.CaptureError, expected):
                    CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
                self.assert_one_fallback_query(mocked)

    def test_invalid_json_or_shape_does_not_become_booted_or_retry(self):
        invalid = [query_result(raw='{'), query_result([]), query_result({}), query_result({'devices': []}),
                   query_result({'devices': {RUNTIME: {}}}), query_result({'devices': {RUNTIME: [None]}}),
                   query_result({'devices': {RUNTIME: [{'udid': 1}]}})]
        for response in invalid:
            with self.subTest(stdout=response.stdout), patch.object(
                    CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), response]) as mocked:
                with self.assertRaises(CAPTURE.CaptureError):
                    CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
                self.assert_one_fallback_query(mocked)

    def test_state_query_timeout_is_not_retried(self):
        query_timeout = subprocess.TimeoutExpired(QUERY_COMMAND, 60)
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_timeout]) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureTimeout, '60s capture deadline'):
                CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
        self.assert_one_fallback_query(mocked)

    def test_nonzero_state_query_is_not_retried_or_accepted(self):
        with patch.object(CAPTURE, 'run_with_file_output', side_effect=[self.timeout(), query_result(returncode=1)]) as mocked:
            with self.assertRaisesRegex(CAPTURE.CaptureError, 'failed with status 1'):
                CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
        self.assert_one_fallback_query(mocked)

    def test_non_timeout_bootstatus_failure_has_no_fallback(self):
        failures = [subprocess.CompletedProcess(BOOT_COMMAND, 1, '', 'boot failed'), FileNotFoundError(2, 'missing')]
        for failure in failures:
            with self.subTest(failure=failure), patch.object(CAPTURE, 'run_with_file_output', side_effect=[failure]) as mocked:
                with self.assertRaises(CAPTURE.CaptureError) as raised:
                    CAPTURE.wait_for_simulator_boot(UDID, RUNTIME)
                self.assertNotIsInstance(raised.exception, CAPTURE.CaptureTimeout)
                self.assertEqual(mocked.call_count, 1)


if __name__ == '__main__':
    unittest.main()
