import importlib.util
import http.client
import io
import json
from pathlib import Path
import ssl
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check-api-origin.py'
SPEC = importlib.util.spec_from_file_location('check_api_origin', SCRIPT)
API = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(API)

ORIGIN = 'https://api.example.com'
NATIVE_BODY = b'{"ok":false,"message":"Sign in to continue."}'
NATIVE_HEADERS = {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'private, no-store',
    'Vary': 'Cookie',
    'X-Content-Type-Options': 'nosniff',
}


class SyntheticResponse:
    def __init__(self, body=b'', status=401, headers=None):
        self.body = io.BytesIO(body)
        self.code = status
        self.headers = headers or NATIVE_HEADERS
        self.closed = False
        self.read_sizes = []

    def read(self, size):
        self.read_sizes.append(size)
        return self.body.read(size)

    def close(self):
        self.closed = True


class ApiOriginContractTests(unittest.TestCase):
    def test_enabled_native_and_health_contracts_pass(self):
        API.check_response('native', 401, NATIVE_HEADERS, NATIVE_BODY)
        API.check_response('health', 200, {'Content-Type': 'application/json'}, b'{"ready":true}')
        self.assertEqual(API.validated_origin(ORIGIN + '/'), ORIGIN)

    def test_404_html_and_disabled_503_fail_without_echoing_body(self):
        sensitive = b'<html>synthetic-do-not-log-content</html>'
        for status in (404, 503):
            result = API.probe(ORIGIN, 'Native session', '/api/mobile/v1/session?role=passenger',
                               'native', fetch=lambda url: (status, {'Content-Type': 'text/html'}, sensitive))
            self.assertFalse(result['passed'])
            self.assertEqual(result['http_status'], status)
            self.assertNotIn('synthetic-do-not-log-content', json.dumps(result))

    def test_redirect_is_refused_even_for_the_same_origin(self):
        request = urllib.request.Request(ORIGIN + '/old')
        self.assertIsNone(API.NoRedirects().redirect_request(request, None, 302, 'Found', {}, ORIGIN + '/new'))
        with self.assertRaises(API.ProbeError):
            API.check_response('native', 302, {'Location': ORIGIN + '/new'}, b'')

    def test_health_unavailable_or_false_does_not_pass(self):
        for status, body in ((503, b'{"ready":false}'), (200, b'{"ready":false}'),
                             (200, b'{"ready":1}')):
            with self.subTest(status=status, body=body), self.assertRaises(API.ProbeError):
                API.check_response('health', status, {'Content-Type': 'application/json'}, body)

    def test_html_malformed_json_and_wrong_auth_boundary_fail_safely(self):
        cases = (
            (401, {'Content-Type': 'text/html'}, b'synthetic-private-body'),
            (401, NATIVE_HEADERS, b'{"synthetic-private-body":'),
            (401, NATIVE_HEADERS, b'{"ok":0,"message":"Sign in to continue."}'),
            (401, NATIVE_HEADERS, b'{"ok":false,"message":"synthetic-private-body"}'),
            (200, NATIVE_HEADERS, NATIVE_BODY),
        )
        for status, headers, body in cases:
            with self.subTest(status=status, body=body), self.assertRaises(API.ProbeError) as captured:
                API.check_response('native', status, headers, body)
            self.assertNotIn('synthetic-private-body', str(captured.exception))

    def test_missing_private_response_headers_fail(self):
        for missing in ('Cache-Control', 'Vary', 'X-Content-Type-Options'):
            headers = dict(NATIVE_HEADERS)
            del headers[missing]
            with self.subTest(missing=missing), self.assertRaises(API.ProbeError):
                API.check_response('native', 401, headers, NATIVE_BODY)

    def test_bad_origin_does_not_reflect_credentials(self):
        for origin in ('https://synthetic-user:synthetic-password@api.example.com',
                       'http://api.example.com', 'https://placeholder.invalid',
                       ORIGIN + '/api', ORIGIN + ':8443'):
            with self.subTest(origin=origin), self.assertRaises(API.ProbeError) as captured:
                API.validated_origin(origin)
            self.assertNotIn('synthetic-password', str(captured.exception))

    def test_http_401_is_inspected_instead_of_treated_as_network_failure(self):
        error = urllib.error.HTTPError(ORIGIN, 401, 'Unauthorized', NATIVE_HEADERS, io.BytesIO(NATIVE_BODY))
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.side_effect = error
            status, headers, body = API.fetch_response(ORIGIN)
        API.check_response('native', status, headers, body)

    def test_requests_use_get_no_credentials_normal_tls_and_timeout(self):
        response = SyntheticResponse(NATIVE_BODY)
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.return_value = response
            API.fetch_response(ORIGIN + '/api/mobile/v1/session?role=passenger')
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(request.method, 'GET')
            self.assertIsNone(request.data)
            self.assertIsNone(request.get_header('Authorization'))
            self.assertIsNone(request.get_header('Cookie'))
            self.assertEqual(factory.return_value.open.call_args.kwargs['timeout'], 15)
            https_handler = factory.call_args.args[1]
            self.assertTrue(https_handler._context.check_hostname)
            self.assertEqual(https_handler._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(response.read_sizes, [API.MAX_RESPONSE_BYTES + 1])
        self.assertTrue(response.closed)

    def test_tls_failure_is_generic_and_does_not_leak_exception_contents(self):
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.side_effect = urllib.error.URLError('synthetic-secret-in-network-exception')
            with self.assertRaises(API.ProbeError) as captured:
                API.fetch_response(ORIGIN)
        self.assertNotIn('synthetic-secret', str(captured.exception))

    def test_malformed_http_and_deep_json_fail_without_raw_contents(self):
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.side_effect = http.client.BadStatusLine('synthetic-private-status')
            with self.assertRaises(API.ProbeError) as captured:
                API.fetch_response(ORIGIN)
        self.assertNotIn('synthetic-private-status', str(captured.exception))
        with self.assertRaises(API.ProbeError):
            API.check_response('native', 401, NATIVE_HEADERS, b'[' * 2000 + b']' * 2000)

    def test_response_read_is_bounded_and_closed_on_oversize(self):
        response = SyntheticResponse(b'x' * (API.MAX_RESPONSE_BYTES + 1))
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.return_value = response
            with self.assertRaises(API.ProbeError):
                API.fetch_response(ORIGIN)
        self.assertEqual(response.read_sizes, [API.MAX_RESPONSE_BYTES + 1])
        self.assertTrue(response.closed)

    def test_declared_oversize_body_is_not_read(self):
        response = SyntheticResponse(b'not-read', headers={'Content-Length': str(API.MAX_RESPONSE_BYTES + 1)})
        with patch.object(API.urllib.request, 'build_opener') as factory:
            factory.return_value.open.return_value = response
            with self.assertRaises(API.ProbeError):
                API.fetch_response(ORIGIN)
        self.assertEqual(response.read_sizes, [])
        self.assertTrue(response.closed)


if __name__ == '__main__':
    unittest.main()
