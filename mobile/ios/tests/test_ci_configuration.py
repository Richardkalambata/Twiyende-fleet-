import importlib.util
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check-ci-configuration.py'
SPEC = importlib.util.spec_from_file_location('ci_configuration', SCRIPT)
CONFIG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONFIG)


class ConfigurationTests(unittest.TestCase):
    def test_missing_inputs_are_names_only(self):
        errors = CONFIG.configuration_errors({})
        self.assertEqual(len(errors), 5)
        for name in CONFIG.SECRET_FLAGS.values():
            self.assertIn('Missing repository secret: ' + name, errors)
        self.assertIn('Missing repository variable: TWENDE_IOS_API_ORIGIN', errors)

    def test_presence_flags_do_not_require_or_receive_secret_contents(self):
        environment = {flag: 'true' for flag in CONFIG.SECRET_FLAGS}
        environment['TWENDE_API_ORIGIN'] = 'https://api.example.com/'
        self.assertEqual(CONFIG.configuration_errors(environment), [])

    def test_invalid_origin_never_echoes_credential_contents(self):
        environment = {flag: 'true' for flag in CONFIG.SECRET_FLAGS}
        environment['TWENDE_API_ORIGIN'] = 'https://private-user:do-not-log@example.com/'
        errors = CONFIG.configuration_errors(environment)
        self.assertEqual(len(errors), 1)
        self.assertNotIn('private-user', errors[0])
        self.assertNotIn('do-not-log', errors[0])

    def test_placeholder_or_non_origin_configuration_fails(self):
        for origin in ('http://api.example.com', 'https://api-not-configured.invalid',
                       'https://api.example.com/api', 'https://api.example.com?x=1',
                       'https://api.example.com#fragment', ' https://api.example.com',
                       'https://api.example.com:8443', 'https://api.example.com:bad',
                       'https://api.example.com\n'):
            with self.subTest(origin=origin):
                self.assertFalse(CONFIG.valid_origin(origin))


if __name__ == '__main__':
    unittest.main()
