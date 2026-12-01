"""Exercise actual subprocess exit/output behavior without a Simulator."""

import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    'capture_file_output', Path(__file__).resolve().parents[1] / 'scripts' / 'capture-simulator.py')
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)


@unittest.skipUnless(os.name == 'posix' and hasattr(os, 'pread'), 'Capture transport requires macOS/POSIX')
class CaptureFileOutputTests(unittest.TestCase):
    def run_python(self, code, *, timeout=5):
        return CAPTURE.run_with_file_output([sys.executable, '-c', code], cwd=Path.cwd(), timeout=timeout)

    def test_exited_client_returns_while_descendant_still_holds_stdout(self):
        with tempfile.TemporaryDirectory(prefix='twende-output-test-') as folder:
            pid_file = Path(folder) / 'descendant.pid'
            code = (
                'import pathlib,subprocess,sys\n'
                'p = subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"], start_new_session=True)\n'
                'pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n'
                'print("Finished", flush=True)\n'
            )
            try:
                result = CAPTURE.run_with_file_output(
                    [sys.executable, '-c', code, str(pid_file)], cwd=Path(folder), timeout=5)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, 'Finished\n')
                self.assertEqual(result.stderr, '')
                # A pipe-based communicate() would still await EOF here. The
                # direct child has exited, while its descriptor-holding child
                # is deliberately still alive and has not been killed by us.
                os.kill(int(pid_file.read_text()), 0)
            finally:
                if pid_file.exists():
                    try:
                        os.kill(int(pid_file.read_text()), signal.SIGTERM)
                    except ProcessLookupError:
                        pass

    def test_live_client_still_times_out_and_retains_partial_diagnostics(self):
        code = 'import sys,time; print("waiting for service",flush=True); print("diagnostic",file=sys.stderr,flush=True); time.sleep(30)'
        with self.assertRaises(subprocess.TimeoutExpired) as raised:
            self.run_python(code, timeout=2)
        self.assertAlmostEqual(raised.exception.timeout, 2, delta=0.1)
        self.assertIn(b'waiting for service', raised.exception.stdout)
        self.assertIn(b'diagnostic', raised.exception.stderr)

    def test_nonzero_exit_and_both_output_streams_are_preserved(self):
        result = self.run_python('import sys; print("normal output"); print("failure detail",file=sys.stderr); sys.exit(7)')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, 'normal output\n')
        self.assertEqual(result.stderr, 'failure detail\n')

    def test_json_output_remains_complete_and_decodable(self):
        result = self.run_python('import json; print(json.dumps({"devices":{},"message":"Twende"}))')
        self.assertEqual(json.loads(result.stdout), {'devices': {}, 'message': 'Twende'})

    def test_output_limit_rejects_each_oversized_stream(self):
        for stream in ['stdout', 'stderr']:
            with self.subTest(stream=stream), patch.object(CAPTURE, 'COMMAND_OUTPUT_LIMIT_BYTES', 1024):
                with self.assertRaisesRegex(CAPTURE.CaptureError, 'bounded output limit'):
                    self.run_python(f'import sys; sys.{stream}.write("x" * 1025)')

    def test_invalid_utf8_is_rejected_in_success_output(self):
        with self.assertRaises(UnicodeDecodeError):
            self.run_python('import sys; sys.stdout.buffer.write(bytes([255]))')

    def test_timeout_reads_only_bounded_output_tails(self):
        code = ('import sys,time; sys.stdout.write("x"*8000+"OUT-END"); sys.stdout.flush(); '
                'sys.stderr.write("y"*8000+"ERR-END"); sys.stderr.flush(); time.sleep(30)')
        with self.assertRaises(subprocess.TimeoutExpired) as raised:
            self.run_python(code, timeout=2)
        self.assertLessEqual(len(raised.exception.stdout), CAPTURE.TIMEOUT_OUTPUT_TAIL_BYTES)
        self.assertLessEqual(len(raised.exception.stderr), CAPTURE.TIMEOUT_OUTPUT_TAIL_BYTES)
        self.assertTrue(raised.exception.stdout.endswith(b'OUT-END'))
        self.assertTrue(raised.exception.stderr.endswith(b'ERR-END'))


if __name__ == '__main__':
    unittest.main()
