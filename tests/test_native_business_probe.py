import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check-native-business-api.py'
SPEC = importlib.util.spec_from_file_location('native_business_probe', SCRIPT)
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)

HEADERS = {
    'Content-Type': 'application/json',
    'Cache-Control': 'private, no-store',
    'Vary': 'Cookie',
    'X-Content-Type-Options': 'nosniff',
}


def response(url):
    if url.endswith('/api/health'):
        return 200, HEADERS, b'{"ready":true}'
    return 401, HEADERS, b'{"ok":false,"message":"Sign in to continue."}'


class NativeBusinessProbeTests(unittest.TestCase):
    def test_deployment_delay_retries_but_requires_a_complete_successful_attempt(self):
        failed = PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=lambda _: (404, HEADERS, b''))
        passed = PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=response)
        waits = []
        with patch.object(PROBE, 'run_checks', side_effect=[failed, passed]) as checks:
            result = PROBE.wait_for_checks(PROBE.OFFICIAL_ORIGIN, 5, 30, sleep=waits.append)
        self.assertTrue(result['api_transport_ready'])
        self.assertEqual(checks.call_count, 2)
        self.assertEqual(waits, [30])
        self.assertEqual([x['api_transport_ready'] for x in result['attempts']], [False, True])

    def test_persistent_failure_exhausts_the_bound_without_passing_or_sleeping_after_last(self):
        waits = []
        result = PROBE.wait_for_checks(PROBE.OFFICIAL_ORIGIN, 3, 20,
            fetch=lambda _: (404, HEADERS, b''), sleep=waits.append)
        self.assertFalse(result['api_transport_ready'])
        self.assertEqual(len(result['attempts']), 3)
        self.assertEqual(waits, [20, 20])
        for attempts, delay in ((0, 0), (6, 0), (1, -1), (1, 31)):
            with self.subTest(attempts=attempts, delay=delay), self.assertRaises(PROBE.API.ProbeError):
                PROBE.wait_for_checks(PROBE.OFFICIAL_ORIGIN, attempts, delay, fetch=response)

    def test_checks_all_three_roles_and_business_routes_without_claiming_real_payments(self):
        requested = []

        def fetch(url):
            requested.append(url)
            return response(url)

        result = PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=fetch)
        self.assertTrue(result['api_transport_ready'])
        self.assertFalse(result['authenticated_operations_tested'])
        self.assertFalse(result['live_payments_verified'])
        self.assertEqual(len(requested), 13)
        for role in ('passenger', 'operator', 'conductor'):
            for route in ('session', 'overview', 'notifications'):
                self.assertIn(PROBE.OFFICIAL_ORIGIN + f'/api/mobile/v1/{route}?role={role}', requested)
        for route in ('fares', 'assignments', 'tickets/verify'):
            self.assertIn(PROBE.OFFICIAL_ORIGIN + '/api/mobile/v1/' + route, requested)

    def test_other_hosts_and_bad_origins_are_rejected_before_any_network_request(self):
        def fetch(_):
            self.fail('An unapproved origin must never be contacted.')

        for origin in ('https://twende-zm.vercel.app', 'http://localhost',
                       PROBE.OFFICIAL_ORIGIN + '/api', '', 'https://api.example.com'):
            with self.subTest(origin=origin), self.assertRaises(PROBE.API.ProbeError):
                PROBE.run_checks(origin, fetch=fetch)

    def test_missing_disabled_or_unprotected_business_routes_fail(self):
        for status in (404, 503, 200, 302):
            def fetch(url):
                if url.endswith('/assignments'):
                    return status, HEADERS, b'{"private-data":"must-not-be-logged"}'
                return response(url)

            with self.subTest(status=status):
                result = PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=fetch)
                self.assertFalse(result['api_transport_ready'])
                self.assertNotIn('must-not-be-logged', json.dumps(result))

    def test_unhealthy_database_and_missing_private_headers_fail(self):
        def broken_health(url):
            if url.endswith('/api/health'):
                return 200, HEADERS, b'{"ready":false}'
            return response(url)

        self.assertFalse(PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=broken_health)['api_transport_ready'])

        def missing_private_header(url):
            status, headers, body = response(url)
            if url.endswith('/tickets/verify'):
                headers = {k: v for k, v in headers.items() if k != 'Cache-Control'}
            return status, headers, body

        self.assertFalse(PROBE.run_checks(PROBE.OFFICIAL_ORIGIN, fetch=missing_private_header)['api_transport_ready'])


if __name__ == '__main__':
    unittest.main()
