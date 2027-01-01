#!/usr/bin/env python3
"""Inspect and verify the existing Twende Worker; never perform an API write.

prepare writes a restricted Wrangler config. check repeats the pre-deploy
identity/preservation check. verify checks the new deployed version and tag.
Run OpenNext separately with this config, --keep-vars and the emitted tag.
Never publish state.json, wrangler.json, or raw OpenNext/Wrangler logs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import time
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

REPOSITORY = 'Richardkalambata/Twiyende-fleet-'
REF = 'refs/heads/ios/2026-11-28-native-app'
WORKER = 'twende-fleet-refresh'
SUBDOMAIN = 'richardkalambata495'
ORIGIN = f'https://{WORKER}.{SUBDOMAIN}.workers.dev'
FLAG = 'TWENDE_NATIVE_API_ENABLED'
ROOT = Path(__file__).resolve().parents[1]
MAX_RESPONSE = 1024 * 1024
TIMEOUT = 20
NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,127}\Z')
SHA = re.compile(r'[a-f0-9]{40}\Z')


class DeploymentError(Exception):
    """Messages must be safe for public CI logs; no raw server data."""


class DeploymentTransition(DeploymentError):
    """The two read-only active version samples disagree."""


def require(condition, message):
    if not condition:
        raise DeploymentError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value, key):
    return hmac.new(key, canonical(value), hashlib.sha256).hexdigest()


def validate_context(env, head):
    missing = [name for name in ('CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID') if not env.get(name)]
    require(not missing, 'Missing required inputs: ' + ', '.join(missing))
    account = env['CLOUDFLARE_ACCOUNT_ID']
    token = env['CLOUDFLARE_API_TOKEN']
    require(re.fullmatch(r'[a-f0-9]{32}', account) is not None, 'CLOUDFLARE_ACCOUNT_ID must be a 32-character lowercase hexadecimal account ID.')
    require(isinstance(token, str) and 1 <= len(token) <= 4096 and not any(c.isspace() for c in token), 'CLOUDFLARE_API_TOKEN has an invalid format.')
    require(env.get('GITHUB_REPOSITORY') == REPOSITORY and env.get('GITHUB_REF') == REF,
            'Deployment is restricted to the approved Twende repository and iOS branch.')
    commit = env.get('GITHUB_SHA', '')
    require(SHA.fullmatch(commit) is not None and head == commit, 'The checked-out source does not match GITHUB_SHA.')
    return account, token, commit


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class Cloudflare:
    def __init__(self, account, token):
        self.account = account
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirects(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def get(self, suffix):
        # suffixes are generated internally, never supplied through CLI inputs.
        url = f'https://api.cloudflare.com/client/v4/accounts/{self.account}/workers/{suffix}'
        request = urllib.request.Request(url, method='GET', headers={
            'Authorization': 'Bearer ' + self.token,
            'Accept': 'application/json',
            'Cache-Control': 'no-cache',
            'User-Agent': 'Twende-Native-Deployment-Verification/1.0',
        })
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                require(response.status == 200, 'Cloudflare returned an unexpected HTTP status.')
                require(response.headers.get_content_type() == 'application/json', 'Cloudflare did not return JSON.')
                raw = response.read(MAX_RESPONSE + 1)
            require(len(raw) <= MAX_RESPONSE, 'Cloudflare response exceeded the size limit.')
            data = json.loads(raw)
            require(isinstance(data, dict) and data.get('success') is True and not data.get('errors'),
                    'Cloudflare rejected the read request; response contents were omitted.')
            require(isinstance(data.get('result'), dict), 'Cloudflare returned an unsupported result shape.')
            return data['result']
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 404:
                raise DeploymentError('The existing Cloudflare Worker or requested resource is not accessible; no replacement will be created.') from None
            if error.code in (401, 403):
                raise DeploymentError('Cloudflare denied access. Check CLOUDFLARE_API_TOKEN and its account permissions.') from None
            raise DeploymentError('Cloudflare HTTP read failed; response contents were omitted.') from None
        except DeploymentError:
            raise
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, RecursionError):
            raise DeploymentError('Cloudflare HTTPS read failed or returned invalid data; details were omitted.') from None


def identifier(value):
    try:
        require(isinstance(value, str) and str(uuid.UUID(value)) == value, 'Cloudflare returned an invalid deployment/version identifier.')
    except (ValueError, AttributeError):
        raise DeploymentError('Cloudflare returned an invalid deployment/version identifier.') from None
    return value


def active_deployment(result):
    deployments = result.get('deployments')
    require(isinstance(deployments, list) and deployments, 'No existing active Worker deployment was found.')
    current = deployments[0]  # Cloudflare documents newest active deployment first.
    require(isinstance(current, dict) and current.get('strategy') == 'percentage', 'Unsupported Worker deployment strategy.')
    versions = current.get('versions')
    require(isinstance(versions, list) and len(versions) == 1 and isinstance(versions[0], dict)
            and type(versions[0].get('percentage')) in (int, float) and versions[0]['percentage'] == 100,
            'Deployment stopped: the current Worker must have exactly one active version at 100 percent.')
    return {'deployment_id': identifier(current.get('id')), 'version_id': identifier(versions[0].get('version_id'))}


def checked_object(value, allowed, label):
    require(isinstance(value, dict) and set(value) <= set(allowed), 'Unsupported ' + label + '; deployment stopped to preserve the existing configuration.')
    return value


def checked_observability(value):
    value = checked_object(value, ('enabled', 'head_sampling_rate', 'redact_query_string', 'logs', 'traces', 'issues'), 'observability settings')
    for key, item in value.items():
        if key in ('logs', 'traces', 'issues'):
            allowed = {'enabled'} if key == 'issues' else {'enabled', 'head_sampling_rate', 'persist', 'destinations'}
            if key == 'logs':
                allowed.add('invocation_logs')
            checked_object(item, allowed, 'observability settings')
            for field, entry in item.items():
                if field == 'destinations':
                    require(isinstance(entry, list) and all(isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', x) for x in entry), 'Unsupported observability destination.')
                elif field == 'head_sampling_rate':
                    require(type(entry) in (int, float) and 0 <= entry <= 1, 'Invalid observability sampling rate.')
                else:
                    require(type(entry) is bool, 'Invalid observability setting.')
        elif key == 'head_sampling_rate':
            require(type(item) in (int, float) and 0 <= item <= 1, 'Invalid observability sampling rate.')
        else:
            require(type(item) is bool, 'Invalid observability setting.')
    return value


def checked_annotations(value):
    # These describe the individual upload, rather than persistent runtime state.
    value = {} if value is None else value
    checked_object(value, ('workers/message', 'workers/tag', 'workers/triggered_by'), 'version annotations')
    require(all(isinstance(item, str) for item in value.values()), 'Invalid version annotations.')
    return value


def asset_routing(version):
    # The current Workers API exposes this; /scripts/.../settings does not.
    # An explicit empty config uses documented defaults. Missing metadata must
    # stop deployment rather than silently reset an existing routing policy.
    assets = checked_object(version.get('assets'), ('config', 'jwt'), 'live asset metadata')
    value = checked_object(assets.get('config'), ('base_path', 'html_handling', 'not_found_handling', 'run_worker_first'), 'live asset routing')
    config = {'base_path': '/', 'html_handling': 'auto-trailing-slash',
              'not_found_handling': 'none', 'run_worker_first': False} | value
    require(config['html_handling'] in ('auto-trailing-slash', 'force-trailing-slash', 'drop-trailing-slash', 'none')
            and config['not_found_handling'] in ('none', '404-page', 'single-page-application'), 'Unsupported live asset routing mode.')
    path = config['base_path']
    require(isinstance(path, str) and path.startswith('/') and len(path) <= 4096
            and all(32 < ord(c) < 127 and c not in '\\?#' for c in path), 'Unsupported asset base path.')
    first = config['run_worker_first']
    if type(first) is not bool:
        require(isinstance(first, list) and first and all(isinstance(rule, str) and 1 <= len(rule) <= 4096
                and rule.startswith(('/', '!/')) and all(32 < ord(c) < 127 and c not in '\\?#' for c in rule) for rule in first)
                and any(rule.startswith('/') for rule in first), 'Unsupported asset Worker routing rules.')
    # Never carry an upload JWT into the generated config or preservation state.
    return config


def normalize_settings(settings):
    allowed = {'annotations', 'bindings', 'compatibility_date', 'compatibility_flags', 'limits', 'logpush',
               'observability', 'placement', 'tags', 'tail_consumers', 'usage_model', 'cache_options',
               'migration_tag', 'migrations', 'exports', 'exports_reconciliation'}
    checked_object(settings, allowed, 'Worker settings')
    checked_annotations(settings.get('annotations'))
    for key in ('migration_tag', 'migrations', 'exports', 'exports_reconciliation'):
        require(settings.get(key) in (None, '', {}, []), 'Durable Object or export configuration requires separate deployment review.')
    require(settings.get('usage_model', 'standard') in (None, 'standard'), 'Unsupported legacy Worker usage model.')
    date = settings.get('compatibility_date', '')
    require(isinstance(date, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:T00:00:00Z)?', date) is not None, 'Invalid live compatibility date.')
    date = date[:10]
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        raise DeploymentError('Invalid live compatibility date.') from None
    flags = settings.get('compatibility_flags', [])
    require(isinstance(flags, list) and all(isinstance(x, str) and re.fullmatch(r'[a-z0-9_]{1,128}', x) for x in flags)
            and len(flags) == len(set(flags)) and 'nodejs_compat' in flags, 'The existing Worker must retain valid nodejs_compat settings.')
    bindings = settings.get('bindings')
    require(isinstance(bindings, list), 'The existing Worker bindings could not be inspected.')
    seen, variables, normalized = set(), {}, []
    for item in bindings:
        require(isinstance(item, dict) and isinstance(item.get('name'), str) and NAME.fullmatch(item['name']), 'Unsupported Worker binding name.')
        name, kind = item['name'], item.get('type')
        require(name not in seen, 'Duplicate Worker binding names are not supported.')
        seen.add(name)
        if kind == 'plain_text':
            checked_object(item, ('name', 'type', 'text'), 'plaintext binding')
            require(isinstance(item.get('text'), str), 'Invalid plaintext binding.')
            variables[name] = item['text']
        elif kind == 'json':
            checked_object(item, ('name', 'type', 'json'), 'JSON binding')
            require('json' in item, 'Invalid JSON binding.')
        elif kind == 'secret_text':
            checked_object(item, ('name', 'type'), 'secret binding metadata')
        elif (name, kind) in (('ASSETS', 'assets'), ('IMAGES', 'images')):
            checked_object(item, ('name', 'type'), 'structural binding')
        else:
            raise DeploymentError('Unsupported Worker binding; deployment stopped to avoid dropping or changing it.')
        if name == FLAG:
            require(kind == 'plain_text', 'The native API flag must be a plaintext runtime variable, not a secret or another binding.')
        else:
            normalized.append(item)
    require(any(x['name'] == 'ASSETS' and x['type'] == 'assets' for x in normalized)
            and any(x['name'] == 'IMAGES' and x['type'] == 'images' for x in normalized), 'The existing ASSETS and IMAGES bindings must match the project.')
    require(variables.get('TWENDE_WORKERS') == '1', 'The existing TWENDE_WORKERS runtime variable must equal 1.')
    require('TWENDE_PUBLIC_ORIGIN' not in seen or variables.get('TWENDE_PUBLIC_ORIGIN') == ORIGIN,
            'The existing TWENDE_PUBLIC_ORIGIN does not match the approved Cloudflare origin.')
    require(any(x['name'] == 'DATABASE_URL' and x['type'] in ('plain_text', 'secret_text') for x in normalized), 'The existing Worker must retain its DATABASE_URL binding.')
    config = {'compatibility_date': date, 'compatibility_flags': sorted(flags)}
    for key in ('limits', 'cache_options'):
        value = settings.get(key)
        if value:
            fields = ('cpu_ms', 'subrequests') if key == 'limits' else ('enabled', 'cross_version_cache')
            checked_object(value, fields, key)
            require(all((type(x) in (int, float) and x > 0) if key == 'limits' else type(x) is bool for x in value.values()), 'Unsupported runtime limits/cache settings.')
            config['cache' if key == 'cache_options' else key] = value
    logpush = settings.get('logpush', False)
    require(type(logpush) is bool, 'Invalid Logpush setting.')
    config['logpush'] = logpush
    obs = settings.get('observability')
    config['observability'] = checked_observability(obs) if obs is not None else {'enabled': False}
    placement = settings.get('placement')
    if placement:
        checked_object(placement, ('mode',), 'placement settings')
        require(placement.get('mode') in ('off', 'smart'), 'Unsupported placement mode.')
        config['placement'] = placement
    require(settings.get('tail_consumers') in (None, []), 'Tail consumers require separate deployment review.')
    config['tail_consumers'] = []
    tags = settings.get('tags', [])
    require(isinstance(tags, list) and all(isinstance(x, str) for x in tags), 'Invalid Worker tags.')
    # Wrangler inherits existing tags in preUploadApiChecks; never log their values.
    preserved = {'config': config, 'bindings': sorted(normalized, key=lambda x: x['name']), 'tags': sorted(tags)}
    return config, preserved, variables.get(FLAG)


def inspect(api):
    require(api.get('subdomain').get('subdomain') == SUBDOMAIN, 'Cloudflare account does not own the approved workers.dev subdomain.')
    prefix = f'scripts/{WORKER}'
    current = active_deployment(api.get(prefix + '/deployments'))
    settings = api.get(prefix + '/settings')
    subdomain = api.get(prefix + '/subdomain')
    checked_object(subdomain, ('enabled', 'previews_enabled'), 'Worker subdomain settings')
    require(subdomain.get('enabled') is True and type(subdomain.get('previews_enabled')) is bool,
            'The approved Worker must already be enabled on workers.dev.')
    config, preserved, flag = normalize_settings(settings)
    version = api.get(f'workers/{WORKER}/versions/{current["version_id"]}')
    require(version.get('id') == current['version_id'], 'The asset metadata does not match the active Worker version.')
    checked_annotations(version.get('annotations'))
    config['assets'] = asset_routing(version)
    config['workers_dev'] = True
    config['preview_urls'] = subdomain['previews_enabled']
    preserved['subdomain'] = subdomain
    # Detect a deployment racing the settings reads.
    if active_deployment(api.get(prefix + '/deployments')) != current:
        raise DeploymentTransition('The active deployment changed during inspection; review the new deployment.')
    return current, config, preserved, flag


def project_config(root):
    try:
        base = json.loads((root / 'wrangler.jsonc').read_text())
    except (OSError, ValueError):
        raise DeploymentError('The reviewed project Wrangler configuration could not be read.') from None
    checked_object(base, ('$schema', 'name', 'main', 'compatibility_date', 'compatibility_flags', 'workers_dev', 'preview_urls', 'vars', 'assets', 'images'), 'project Wrangler configuration')
    require(base.get('name') == WORKER and base.get('main') == '.open-next/worker.js'
            and base.get('assets') == {'directory': '.open-next/assets', 'binding': 'ASSETS'}
            and base.get('images') == {'binding': 'IMAGES'}, 'The project Worker name or structural bindings changed; review is required.')
    return {'name': WORKER, 'main': str(root / '.open-next/worker.js'),
            'assets': {'directory': str(root / '.open-next/assets'), 'binding': 'ASSETS'},
            'images': {'binding': 'IMAGES'}, 'keep_vars': True, 'vars': {FLAG: '1'}}


def read_state(folder, account, commit):
    try:
        path = folder / 'state.json'
        require(not path.is_symlink() and path.stat().st_size <= MAX_RESPONSE, 'Invalid private deployment state.')
        state = json.loads(path.read_text())
        require(state.get('source_commit') == commit and state.get('account_hash') == hashlib.sha256(account.encode()).hexdigest()
                and re.fullmatch(r'[a-f0-9]{64}', state.get('key', '')) is not None, 'Deployment state does not match this source or Cloudflare account.')
        return state
    except (OSError, ValueError, TypeError, AttributeError):
        raise DeploymentError('Private deployment state is unavailable or invalid.') from None


def private_json(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def run(command, api, folder, account, commit, root=ROOT):
    # Retry only read-only checks after an upload. Never repeat a deployment,
    # accept a split rollout or weaken the saved configuration and tag checks.
    if command == 'verify':
        previous = read_state(folder, account, commit)['previous']
        for delay in (0, 3, 6, 12):
            if delay:
                time.sleep(delay)
            try:
                current, live_config, preserved, flag = inspect(api)
            except DeploymentTransition:
                if delay == 12:
                    raise
                continue
            if current != previous:
                break
    else:
        current, live_config, preserved, flag = inspect(api)
    public = {'worker': WORKER, 'subdomain': SUBDOMAIN, 'api_origin': ORIGIN, 'source_commit': commit,
              'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
              'phase': command}
    if command == 'prepare':
        base = project_config(root)
        config = base | live_config
        config['assets'] = base['assets'] | live_config['assets']
        key = secrets.token_bytes(32)
        state = {'source_commit': commit, 'account_hash': hashlib.sha256(account.encode()).hexdigest(),
                 'key': key.hex(), 'preserved_hmac': digest(preserved, key),
                 'current_hmac': digest({'preserved': preserved, 'flag': flag}, key),
                 'config_hmac': digest(config, key), 'previous': current}
        private_json(folder / 'wrangler.json', config)
        private_json(folder / 'state.json', state)
        public.update({'previous_deployment_id': current['deployment_id'], 'previous_version_id': current['version_id'],
                       'version_tag': 'native-' + commit, 'ready_to_deploy': True})
        private_json(folder / 'prepare-report.json', public)
        return public
    state = read_state(folder, account, commit)
    key = bytes.fromhex(state['key'])
    try:
        config = json.loads((folder / 'wrangler.json').read_text())
    except (OSError, ValueError):
        raise DeploymentError('Prepared Wrangler configuration is unavailable.') from None
    require(hmac.compare_digest(digest(config, key), state['config_hmac']), 'Prepared deployment configuration changed after inspection.')
    if command == 'check':
        require(current == state['previous'] and hmac.compare_digest(digest({'preserved': preserved, 'flag': flag}, key), state['current_hmac']),
                'The live Worker changed after preparation; deployment stopped for review.')
        public.update({'previous_version_id': current['version_id'], 'ready_to_deploy': True})
        return public
    require(current['version_id'] != state['previous']['version_id'], 'No new active Worker version was observed.')
    require(flag == '1', 'The deployed native API runtime flag is not enabled.')
    require(hmac.compare_digest(digest(preserved, key), state['preserved_hmac']), 'The deployed Worker settings or bindings differ from the preserved baseline; review is required.')
    version = api.get(f'workers/{WORKER}/versions/{current["version_id"]}')
    require(version.get('id') == current['version_id'] and checked_annotations(version.get('annotations')).get('workers/tag') == 'native-' + commit,
            'The active Worker version does not carry the expected source tag.')
    public.update(current)
    public.update({'previous_version_id': state['previous']['version_id'], 'version_tag': 'native-' + commit,
                   'settings_preservation_verified': True, 'native_api_enabled': True,
                   'source_evidence': 'GitHub checkout SHA and Cloudflare version tag; not an independent source-to-binary proof.'})
    private_json(folder / 'deployment-report.json', public)
    return public


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'check', 'verify'))
    parser.add_argument('--output-dir', required=True)
    args = parser.parse_args()
    try:
        # Check missing names first; never invoke a login or create a Worker.
        missing = [name for name in ('CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID') if not os.environ.get(name)]
        require(not missing, 'Missing required inputs: ' + ', '.join(missing))
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
        account, token, commit = validate_context(os.environ, head)
        require(subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--'], cwd=ROOT, stderr=subprocess.DEVNULL).returncode == 0,
                'Tracked source differs from the checked-out deployment revision.')
        temporary = Path(os.environ.get('RUNNER_TEMP', ''))
        folder = Path(args.output_dir)
        require(temporary.is_absolute() and folder.is_absolute() and not folder.is_symlink(), 'Use a private output directory beneath RUNNER_TEMP.')
        temporary, folder = temporary.resolve(), folder.resolve()
        require(folder != temporary and folder.is_relative_to(temporary), 'Use a private output directory beneath RUNNER_TEMP.')
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.chmod(0o700)
        report = run(args.command, Cloudflare(account, token), folder, account, commit)
        print(json.dumps(report, indent=2))
        summary = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary, 'a') as stream:
                stream.write('\n### Cloudflare native API ' + args.command + '\n\n```json\n' + json.dumps(report, indent=2) + '\n```\n')
        return 0
    except DeploymentError as error:
        print('::error::' + str(error))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        print('::error::Deployment preparation/verification failed; private details were omitted.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
