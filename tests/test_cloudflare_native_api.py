"""No-network fixtures for the restricted existing-Worker deployment helper."""

import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('cloudflare_native_api', Path(__file__).parents[1] / 'scripts/cloudflare-native-api.py')
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)

ACCOUNT = 'a' * 32
COMMIT = 'd' * 40
VERSION = '11111111-1111-4111-8111-111111111111'
NEXT_VERSION = '22222222-2222-4222-8222-222222222222'
DEPLOYMENT = '33333333-3333-4333-8333-333333333333'


def environment():
    return {'CLOUDFLARE_API_TOKEN': 'fixture-private-token', 'CLOUDFLARE_ACCOUNT_ID': ACCOUNT,
            'GITHUB_REPOSITORY': helper.REPOSITORY, 'GITHUB_REF': helper.REF, 'GITHUB_SHA': COMMIT}


def settings():
    return {'compatibility_date': '2026-11-22', 'compatibility_flags': ['nodejs_compat'],
            'bindings': [{'name': 'ASSETS', 'type': 'assets'}, {'name': 'IMAGES', 'type': 'images'},
                         {'name': 'DATABASE_URL', 'type': 'secret_text'},
                         {'name': 'TWENDE_WORKERS', 'type': 'plain_text', 'text': '1'},
                         {'name': 'TWENDE_PUBLIC_ORIGIN', 'type': 'plain_text', 'text': helper.ORIGIN},
                         {'name': 'TWENDE_ENV', 'type': 'plain_text', 'text': 'production'},
                         {'name': 'PRIVATE_SETTING', 'type': 'plain_text', 'text': 'private-fixture-value'},
                         {'name': 'JSON_SETTING', 'type': 'json', 'json': {'private': 'private-json-value'}}],
            'observability': {'enabled': True, 'head_sampling_rate': 0.5}, 'logpush': False,
            'limits': {'cpu_ms': 30000}, 'placement': {'mode': 'smart'}, 'tags': ['existing-tag'],
            'tail_consumers': []}


class FakeAPI:
    def __init__(self):
        self.settings = settings()
        self.subdomain = helper.SUBDOMAIN
        self.worker_subdomain = {'enabled': True, 'previews_enabled': False}
        self.deployment = {'id': DEPLOYMENT, 'strategy': 'percentage',
                           'versions': [{'version_id': VERSION, 'percentage': 100}]}
        self.tag = 'native-' + COMMIT
        self.annotations = {}
        self.assets = {'config': {'base_path': '/', 'html_handling': 'none',
                                  'not_found_handling': 'none', 'run_worker_first': ['/api/*', '!/api/static/*']},
                       'jwt': 'private-assets-upload-token'}
        self.calls = []

    def get(self, suffix):
        self.calls.append(suffix)
        if suffix == 'subdomain':
            result = {'subdomain': self.subdomain}
        elif suffix.endswith('/deployments'):
            result = {'deployments': [self.deployment]}
        elif suffix.endswith('/settings'):
            result = self.settings
        elif suffix.endswith('/subdomain'):
            result = self.worker_subdomain
        elif suffix == f'workers/{helper.WORKER}/versions/{self.deployment["versions"][0]["version_id"]}':
            result = {'id': self.deployment['versions'][0]['version_id'],
                      'annotations': {'workers/tag': self.tag} | self.annotations, 'assets': self.assets}
        else:
            raise AssertionError('Unexpected API read')
        return copy.deepcopy(result)

    def deployed(self):
        self.deployment['versions'][0]['version_id'] = NEXT_VERSION
        self.settings['bindings'].append({'name': helper.FLAG, 'type': 'plain_text', 'text': '1'})


class CloudflareDeploymentTests(unittest.TestCase):
    def test_credentials_and_repository_guards_do_not_reflect_values(self):
        cases = [({}, 'Missing required inputs'),
                 ({'CLOUDFLARE_ACCOUNT_ID': '../../private-fixture-value'}, 'CLOUDFLARE_ACCOUNT_ID'),
                 ({'CLOUDFLARE_API_TOKEN': 'private-fixture-value\nheader'}, 'CLOUDFLARE_API_TOKEN'),
                 ({'GITHUB_REPOSITORY': 'elsewhere/repo'}, 'approved Twende'),
                 ({'GITHUB_REF': 'refs/heads/main'}, 'approved Twende'),
                 ({'GITHUB_SHA': 'e' * 40}, 'checked-out source')]
        for update, message in cases:
            env = environment() | update if update else {}
            with self.subTest(message=message), self.assertRaises(helper.DeploymentError) as error:
                helper.validate_context(env, COMMIT)
            self.assertIn(message, str(error.exception))
            self.assertNotIn('private-fixture-value', str(error.exception))

    def test_wrong_account_stops_before_worker_reads(self):
        api = FakeAPI()
        api.subdomain = 'wrong-account'
        with self.assertRaises(helper.DeploymentError):
            helper.inspect(api)
        self.assertEqual(api.calls, ['subdomain'])

    def test_split_rollout_or_absent_deployment_is_refused(self):
        for result in ({'deployments': []}, {'deployments': [{'id': DEPLOYMENT, 'strategy': 'percentage', 'versions': [
                {'version_id': VERSION, 'percentage': 50}, {'version_id': NEXT_VERSION, 'percentage': 50}]}]}):
            with self.subTest(result=result), self.assertRaises(helper.DeploymentError):
                helper.active_deployment(result)

    def test_disabled_worker_subdomain_is_refused(self):
        api = FakeAPI()
        api.worker_subdomain['enabled'] = False
        with self.assertRaises(helper.DeploymentError):
            helper.inspect(api)

    def test_unknown_bindings_settings_and_secret_flag_are_refused(self):
        changes = [lambda x: x.update({'unknown_setting': 'private-fixture-value'}),
                   lambda x: x['bindings'].append({'name': 'DB', 'type': 'd1', 'id': 'private-fixture-value'}),
                   lambda x: x['bindings'].append({'name': helper.FLAG, 'type': 'secret_text'}),
                   lambda x: x.update({'observability': {'enabled': True, 'new_option': True}}),
                   lambda x: x.update({'annotations': {'unsupported_annotation': 'private-fixture-value'}}),
                   lambda x: x.update({'tail_consumers': [{'service': 'other'}]}),
                   lambda x: x.update({'migration_tag': 'v1'})]
        for change in changes:
            value = settings()
            change(value)
            with self.subTest(change=change), self.assertRaises(helper.DeploymentError) as error:
                helper.normalize_settings(value)
            self.assertNotIn('private-fixture-value', str(error.exception))

    def test_required_worker_origin_database_and_structural_bindings(self):
        mutations = [('TWENDE_WORKERS', 'text', '0'), ('TWENDE_PUBLIC_ORIGIN', 'text', 'https://wrong.example'),
                     ('DATABASE_URL', 'type', 'unsupported'), ('ASSETS', 'name', 'OTHER_ASSETS')]
        for name, field, replacement in mutations:
            value = settings()
            next(x for x in value['bindings'] if x['name'] == name)[field] = replacement
            with self.subTest(name=name), self.assertRaises(helper.DeploymentError):
                helper.normalize_settings(value)

    def test_prepare_contains_only_new_flag_and_no_private_variable_values(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            report = helper.run('prepare', api, folder, ACCOUNT, COMMIT)
            config = json.loads((folder / 'wrangler.json').read_text())
            self.assertEqual(config['vars'], {helper.FLAG: '1'})
            self.assertTrue(config['keep_vars'])
            self.assertEqual(config['compatibility_date'], '2026-11-22')
            self.assertEqual(config['limits'], {'cpu_ms': 30000})
            self.assertEqual(config['observability'], api.settings['observability'])
            self.assertEqual({key: config['assets'][key] for key in api.assets['config']}, api.assets['config'])
            self.assertEqual(config['assets']['binding'], 'ASSETS')
            self.assertTrue(Path(config['assets']['directory']).is_absolute())
            self.assertTrue(Path(config['main']).is_absolute())
            self.assertEqual(report['previous_version_id'], VERSION)
            self.assertEqual(report['source_commit'], COMMIT)
            for path in folder.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                content = path.read_text()
                self.assertNotIn('private-fixture-value', content)
                self.assertNotIn('private-json-value', content)
                self.assertNotIn('fixture-private-token', content)
                self.assertNotIn('private-assets-upload-token', content)

    def test_asset_configuration_requires_live_metadata_and_supported_fields(self):
        cases = [None, {}, {'config': None}, {'config': {'unknown': True}},
                 {'config': {'html_handling': 'unsupported'}}, {'config': {'base_path': 'relative/'}},
                 {'config': {'run_worker_first': ['!/only-negative/*']}},
                 {'config': {'run_worker_first': 'true'}}, {'config': {}, 'unknown': True}]
        for assets in cases:
            api = FakeAPI()
            api.assets = assets
            with self.subTest(assets=assets), self.assertRaises(helper.DeploymentError):
                helper.inspect(api)
        self.assertEqual(helper.asset_routing({'assets': {'config': {}}}), {
            'base_path': '/', 'html_handling': 'auto-trailing-slash', 'not_found_handling': 'none', 'run_worker_first': False})

    def test_unknown_version_annotations_stop_before_prepare(self):
        api = FakeAPI()
        api.annotations['unknown'] = 'private-fixture-value'
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(helper.DeploymentError) as caught:
            helper.run('prepare', api, Path(temp), ACCOUNT, COMMIT)
        self.assertNotIn('private-fixture-value', str(caught.exception))

    def test_check_detects_runtime_configuration_drift(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            helper.run('prepare', api, folder, ACCOUNT, COMMIT)
            self.assertTrue(helper.run('check', api, folder, ACCOUNT, COMMIT)['ready_to_deploy'])
            next(x for x in api.settings['bindings'] if x['name'] == 'TWENDE_ENV')['text'] = 'demo'
            with self.assertRaisesRegex(helper.DeploymentError, 'changed after preparation'):
                helper.run('check', api, folder, ACCOUNT, COMMIT)

    def test_verify_waits_for_one_consistent_new_snapshot(self):
        folder, api = self.make_prepared()
        previous = helper.inspect(api)
        api.deployed()
        active = helper.inspect(api)
        with patch.object(helper, 'inspect', side_effect=[
                previous, helper.DeploymentTransition('changing'), active]), patch.object(helper.time, 'sleep') as sleep:
            report = helper.run('verify', api, folder, ACCOUNT, COMMIT)
        self.assertEqual(report['version_id'], NEXT_VERSION)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [3, 6])

    def make_prepared(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder, api = Path(temp.name), FakeAPI()
        helper.run('prepare', api, folder, ACCOUNT, COMMIT)
        return folder, api

    def test_unstable_snapshot_fails_and_preflight_never_retries(self):
        folder, api = self.make_prepared()
        for command, count in [('prepare', 1), ('check', 1), ('verify', 4)]:
            with patch.object(helper, 'inspect', side_effect=helper.DeploymentTransition('changing')) as inspect, patch.object(helper.time, 'sleep'):
                with self.assertRaises(helper.DeploymentTransition):
                    helper.run(command, api, folder, ACCOUNT, COMMIT)
                self.assertEqual(inspect.call_count, count)
            self.assertFalse((folder / 'deployment-report.json').exists())

    @patch.object(helper.time, 'sleep')
    def test_verify_requires_new_version_enabled_flag_preservation_and_source_tag(self, _sleep):
        for mutation in ('success', 'same_version', 'wrong_tag', 'changed_var', 'changed_asset_routing', 'missing_flag'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temp:
                folder, api = Path(temp), FakeAPI()
                helper.run('prepare', api, folder, ACCOUNT, COMMIT)
                api.deployed()
                if mutation == 'same_version':
                    api.deployment['versions'][0]['version_id'] = VERSION
                elif mutation == 'wrong_tag':
                    api.tag = 'native-' + 'e' * 40
                elif mutation == 'changed_var':
                    next(x for x in api.settings['bindings'] if x['name'] == 'PRIVATE_SETTING')['text'] = 'changed'
                elif mutation == 'changed_asset_routing':
                    api.assets['config']['run_worker_first'] = False
                elif mutation == 'missing_flag':
                    api.settings['bindings'].pop()
                if mutation == 'success':
                    result = helper.run('verify', api, folder, ACCOUNT, COMMIT)
                    self.assertEqual(result['version_id'], NEXT_VERSION)
                    self.assertTrue(result['settings_preservation_verified'])
                    self.assertTrue((folder / 'deployment-report.json').exists())
                else:
                    with self.assertRaises(helper.DeploymentError):
                        helper.run('verify', api, folder, ACCOUNT, COMMIT)
                    self.assertFalse((folder / 'deployment-report.json').exists())

    def test_prepared_configuration_cannot_be_changed_between_steps(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            helper.run('prepare', api, folder, ACCOUNT, COMMIT)
            config = json.loads((folder / 'wrangler.json').read_text())
            config['vars']['TWENDE_ENV'] = 'demo'
            (folder / 'wrangler.json').write_text(json.dumps(config))
            with self.assertRaisesRegex(helper.DeploymentError, 'configuration changed'):
                helper.run('check', api, folder, ACCOUNT, COMMIT)

    def test_https_errors_and_redirects_never_reflect_raw_server_details(self):
        api = helper.Cloudflare(ACCOUNT, 'fixture-private-token')
        for error in [urllib.error.URLError('private-fixture-value'),
                      urllib.error.HTTPError('https://example.invalid', 302, 'private-fixture-value', {}, io.BytesIO()),
                      urllib.error.HTTPError('https://example.invalid', 403, 'private-fixture-value', {}, io.BytesIO()),
                      urllib.error.HTTPError('https://example.invalid', 404, 'private-fixture-value', {}, io.BytesIO())]:
            with self.subTest(error=type(error).__name__), patch.object(api.opener, 'open', side_effect=error), self.assertRaises(helper.DeploymentError) as caught:
                api.get('subdomain')
            self.assertNotIn('private-fixture-value', str(caught.exception))
        self.assertIsNone(helper.NoRedirects().redirect_request(None, None, 302, '', {}, 'https://wrong.example'))


if __name__ == '__main__':
    unittest.main()
