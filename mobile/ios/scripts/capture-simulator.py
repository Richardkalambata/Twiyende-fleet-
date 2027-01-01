#!/usr/bin/env python3
"""Capture two genuine signed-out Simulator screens, never authenticated fixtures.

Only the Simulator's own framebuffer is saved. Apple's on-device Vision OCR
checks readiness; it neither creates nor changes any image pixels. No account,
SMS, session injection, location simulation, or business mutation is performed.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse


IOS_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = IOS_ROOT.parents[1]
REPOSITORY = 'Richardkalambata/Twiyende-fleet-'
OFFICIAL_ORIGIN = 'https://twende-fleet-refresh.richardkalambata495.workers.dev'
OUTPUT = IOS_ROOT / 'build/simulator-captures'
APPS = (
    ('Rider', 'com.modernmindsettechnologies.twende', 'rider-05-welcome.png', 'Rider'),
    ('Fleet', 'com.modernmindsettechnologies.twendefleet', 'fleet-07-welcome.png', 'Operator'),
)
# Use an actually available medium Dynamic Island device, not an invented
# display size. The produced pixels are checked independently before saving.
DEVICE_PREFERENCE = ('iPhone 17 Pro', 'iPhone 17', 'iPhone 16 Pro', 'iPhone 16',
                     'iPhone 15 Pro', 'iPhone 15', 'iPhone 14 Pro')
ACCEPTED_DIMENSIONS = {(1206, 2622), (1179, 2556)}
PREFERRED_RUNTIME = (26, 2)
CATALOG_TIMEOUT_SECONDS = 360
BOOTSTATUS_TIMEOUT_SECONDS = 360
BOOT_STATE_QUERY_TIMEOUT_SECONDS = 60
SIMULATOR_BUILD_TIMEOUT_SECONDS = 900
COMMAND_OUTPUT_LIMIT_BYTES = 8 * 1024 * 1024
TIMEOUT_OUTPUT_TAIL_BYTES = 2400

VISION_SOURCE = r'''
import Foundation
import CoreGraphics
import ImageIO
import Vision

guard CommandLine.arguments.count == 2 else { exit(2) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(3) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["en-US"]
request.usesLanguageCorrection = true
do {
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    let alpha = [CGImageAlphaInfo.first, .last, .premultipliedFirst, .premultipliedLast, .alphaOnly]
        .contains(image.alphaInfo)
    let value: [String: Any] = ["width": image.width, "height": image.height,
                                "has_alpha_channel": alpha, "recognized_lines": lines]
    let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    FileHandle.standardOutput.write(data)
} catch {
    fputs("Native screenshot readiness recognition failed.\n", stderr)
    exit(4)
}
'''


class CaptureError(Exception):
    pass


class CaptureTimeout(CaptureError):
    """A client deadline, distinguishable from tool/JSON/validation failures."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise CaptureError(message)


def bounded_output(value: str | bytes | None, limit: int = 2400) -> str:
    if isinstance(value, bytes):
        value = value.decode('utf-8', errors='replace')
    return (value or '')[-limit:]


def run_with_file_output(arguments: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """Wait for the direct client, without requiring inherited pipes to close.

    Output goes to private temporary files, never a pipe whose EOF may depend
    on a daemon descended from the command. Reads are bounded in memory; the
    ordinary subprocess timeout still applies to the direct client. Trusted
    tools can write to disk during that bounded command, so this is a read cap,
    not a claim that all descendant writes have a hard filesystem quota.
    """
    def read_output(stream, *, tail: bool = False) -> bytes:
        size = os.fstat(stream.fileno()).st_size
        if tail:
            start = max(0, size - TIMEOUT_OUTPUT_TAIL_BYTES)
            return os.pread(stream.fileno(), min(size, TIMEOUT_OUTPUT_TAIL_BYTES), start)
        require(size <= COMMAND_OUTPUT_LIMIT_BYTES, 'A capture command exceeded the bounded output limit.')
        # pread leaves the inherited file offset untouched if a descendant is
        # still using the same file description after the direct client exits.
        return os.pread(stream.fileno(), size, 0)

    with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
        try:
            result = subprocess.run(arguments, cwd=cwd, stdout=stdout_file, stderr=stderr_file,
                                    timeout=timeout, check=False)
        except subprocess.TimeoutExpired as error:
            # Preserve the existing command() timeout type and diagnostics,
            # without reading unbounded output or waiting for a descendant.
            raise subprocess.TimeoutExpired(error.cmd, error.timeout,
                output=read_output(stdout_file, tail=True), stderr=read_output(stderr_file, tail=True)) from error
        return subprocess.CompletedProcess(arguments, result.returncode,
            read_output(stdout_file).decode('utf-8'), read_output(stderr_file).decode('utf-8'))


def command(arguments: list[str], *, timeout: int = 120, check: bool = True) -> subprocess.CompletedProcess:
    # This job receives no account/signing secrets. Keep the concrete tool and
    # subcommand visible so a timed-out boot, install or OCR call is identifiable.
    label = shlex.join(arguments[:7])[:450]
    print(f'[capture] Starting {label} (deadline {timeout}s)', flush=True)
    try:
        result = run_with_file_output(arguments, cwd=REPOSITORY_ROOT, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        detail = '\n'.join(part for part in (
            'Partial stdout: ' + bounded_output(error.stdout) if error.stdout else '',
            'Partial stderr: ' + bounded_output(error.stderr) if error.stderr else '',
        ) if part)
        raise CaptureTimeout(f'{label} exceeded its {timeout}s capture deadline.\n{detail}') from error
    except OSError as error:
        raise CaptureError(f'{label} could not start (OS error {error.errno}).') from error
    if check and result.returncode != 0:
        # The job receives no secrets or accounts; still avoid dumping a full
        # process environment or unbounded build logs into the artifact.
        detail = bounded_output(result.stderr or result.stdout, 5000)
        raise CaptureError(f'{label} failed with status {result.returncode}.\n{detail}')
    return result


def cleanup_simulator(udid: str) -> None:
    # Always try both operations. Cleanup must not replace the original capture
    # failure with an unrelated shutdown timeout and hide its useful evidence.
    for action in ('shutdown', 'delete'):
        try:
            result = command(['xcrun', 'simctl', action, udid], timeout=30, check=False)
            if result.returncode != 0:
                print(f'[capture] Cleanup {action} returned {result.returncode}: '
                      f'{bounded_output(result.stderr or result.stdout, 1000)}', file=sys.stderr, flush=True)
        except CaptureError as error:
            print(f'[capture] Cleanup warning: {error}', file=sys.stderr, flush=True)


def json_command(arguments: list[str], *, timeout: int = 120) -> dict:
    try:
        value = json.loads(command(arguments, timeout=timeout).stdout)
    except (ValueError, RecursionError) as error:
        raise CaptureError('A capture tool returned invalid JSON.') from error
    require(isinstance(value, dict), 'A capture tool returned an unexpected JSON shape.')
    return value


def validate_simulator_catalog(inventory: dict) -> None:
    """Reject malformed catalog structure before choosing a real device."""
    runtimes = inventory.get('runtimes')
    devices = inventory.get('devices')
    device_types = inventory.get('devicetypes')
    require(isinstance(runtimes, list) and isinstance(devices, dict) and isinstance(device_types, list),
            'The Simulator catalog has an unexpected JSON shape.')
    for runtime in runtimes:
        require(isinstance(runtime, dict)
                and isinstance(runtime.get('identifier'), str)
                and isinstance(runtime.get('version'), str)
                and isinstance(runtime.get('isAvailable'), bool),
                'The Simulator runtime catalog has an unexpected JSON shape.')
    for runtime_id, items in devices.items():
        require(isinstance(runtime_id, str) and isinstance(items, list),
                'The Simulator device catalog has an unexpected JSON shape.')
        for device in items:
            require(isinstance(device, dict)
                    and isinstance(device.get('name'), str)
                    and isinstance(device.get('isAvailable'), bool)
                    and ('deviceTypeIdentifier' not in device or isinstance(device['deviceTypeIdentifier'], str)),
                    'The Simulator device catalog has an unexpected JSON shape.')
    for device_type in device_types:
        require(isinstance(device_type, dict)
                and isinstance(device_type.get('identifier'), str)
                and isinstance(device_type.get('name'), str),
                'The Simulator device-type catalog has an unexpected JSON shape.')


def discover_simulator_catalog() -> dict:
    # The observed cold Intel runner exceeded 120s before even listing devices.
    # Give catalog/service startup its own bounded budget. CoreSimulatorService
    # may finish starting after a timed-out simctl client has been killed, so
    # retry that one read once. Do not start a default/extra Simulator, restart
    # the service, or retry invalid JSON, nonzero exits or unavailable tools.
    arguments = ['xcrun', 'simctl', 'list', '--json']
    try:
        inventory = json_command(arguments, timeout=CATALOG_TIMEOUT_SECONDS)
    except CaptureTimeout as error:
        print(f'[capture] Initial Simulator catalog startup timed out: {error}\n'
              '[capture] Retrying the catalog read once while the service finishes starting.',
              file=sys.stderr, flush=True)
        inventory = json_command(arguments, timeout=CATALOG_TIMEOUT_SECONDS)
    validate_simulator_catalog(inventory)
    return inventory


def require_exact_booted_device(udid: str, runtime_id: str) -> dict:
    """Observe only our fresh device; Booted is not a framebuffer-ready claim."""
    inventory = json_command(['xcrun', 'simctl', 'list', 'devices', '--json'],
                             timeout=BOOT_STATE_QUERY_TIMEOUT_SECONDS)
    devices = inventory.get('devices')
    require(isinstance(devices, dict), 'The Simulator state query has an unexpected JSON shape.')
    matches = []
    for observed_runtime, entries in devices.items():
        require(isinstance(observed_runtime, str) and isinstance(entries, list),
                'The Simulator state query has an unexpected JSON shape.')
        for device in entries:
            require(isinstance(device, dict) and isinstance(device.get('udid'), str),
                    'The Simulator state query has an unexpected JSON shape.')
            if device['udid'] == udid:
                matches.append((observed_runtime, device))
    require(len(matches) == 1, 'The fresh capture Simulator was missing or ambiguous after the bootstatus timeout.')
    observed_runtime, device = matches[0]
    require(observed_runtime == runtime_id,
            'The capture Simulator runtime changed after the bootstatus timeout.')
    require(device.get('isAvailable') is True and device.get('state') == 'Booted',
            'The exact capture Simulator is not available and Booted after the bootstatus timeout.')
    return {
        'udid': device['udid'],
        'runtime_identifier': observed_runtime,
        'state': device['state'],
        'is_available': device['isAvailable'],
        'observed_at_utc': now(),
        'query_deadline_seconds': BOOT_STATE_QUERY_TIMEOUT_SECONDS,
    }


def wait_for_simulator_boot(udid: str, runtime_id: str) -> dict:
    observation = {
        'bootstatus_result': 'success',
        'bootstatus_deadline_seconds': BOOTSTATUS_TIMEOUT_SECONDS,
        'timeout_fallback_used': False,
        'device_state_after_timeout': None,
    }
    try:
        command(['xcrun', 'simctl', 'bootstatus', udid, '-b'], timeout=BOOTSTATUS_TIMEOUT_SECONDS)
    except CaptureTimeout as error:
        # A timed-out bootstatus client is not proof that this device failed to
        # boot. Do one bounded observation, without rebooting it or choosing a
        # different device. All install, identity, launch and actual-framebuffer
        # checks below remain mandatory; neither Booted nor this return value
        # is enough to publish a screenshot.
        print(f'[capture] bootstatus timed out: {error}\n'
              '[capture] Checking the exact capture device once; actual app readiness remains mandatory.',
              file=sys.stderr, flush=True)
        observation['device_state_after_timeout'] = require_exact_booted_device(udid, runtime_id)
        observation['bootstatus_result'] = 'timeout'
        observation['timeout_fallback_used'] = True
    return observation


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def version(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r'\d+', value))


def select_simulator(inventory: dict) -> tuple[dict, dict]:
    runtimes = {item['identifier']: item for item in inventory.get('runtimes', [])
                if item.get('isAvailable') is True
                and item.get('identifier', '').startswith('com.apple.CoreSimulator.SimRuntime.iOS-')
                and version(item.get('version', '0')) >= (17,)}
    choices = []
    for runtime_id, devices in inventory.get('devices', {}).items():
        if runtime_id not in runtimes:
            continue
        for device in devices:
            name = device.get('name')
            if device.get('isAvailable') is True and name in DEVICE_PREFERENCE:
                runtime_version = version(runtimes[runtime_id]['version'])
                # Prefer the already installed 26.2 runtime when available.
                # Otherwise retain discovery of the newest available runtime;
                # never download one or mislabel the runtime in the manifest.
                runtime_rank = (runtime_version[:2] == PREFERRED_RUNTIME, runtime_version)
                choices.append((runtime_rank,
                                -DEVICE_PREFERENCE.index(name), device, runtimes[runtime_id]))
    require(bool(choices), 'No installed, available iPhone Simulator with an accepted medium Dynamic Island display was found.')
    _, _, template, runtime = max(choices, key=lambda choice: choice[:2])
    device_type = template.get('deviceTypeIdentifier')
    if not device_type:
        device_type = next((item['identifier'] for item in inventory.get('devicetypes', [])
                            if item.get('name') == template['name']), None)
    require(isinstance(device_type, str), 'The available iPhone Simulator has no resolvable device type.')
    return {**template, 'deviceTypeIdentifier': device_type}, runtime


def project_build_number():
    settings = (IOS_ROOT / 'Config/Shared.xcconfig').read_text(encoding='utf-8')
    builds = re.findall(r'^CURRENT_PROJECT_VERSION[ \t]*=[ \t]*([1-9][0-9]*)[ \t]*$', settings, re.M)
    require(len(builds) == 1, 'Expected one build number in Shared.xcconfig.')
    return builds[0]


def inspect_bundle(app: Path, bundle_id: str, source_sha: str) -> dict:
    require(app.is_dir(), 'The native Simulator app was not built or installed.')
    with (app / 'Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    expected = {
        'CFBundleIdentifier': bundle_id,
        'CFBundleShortVersionString': '1.0.0',
        'CFBundleVersion': project_build_number(),
        'TwendeSourceCommit': source_sha,
        'TwendeAPIBaseURL': OFFICIAL_ORIGIN,
        'DTPlatformName': 'iphonesimulator',
    }
    for key, value in expected.items():
        require(info.get(key) == value, f'The actual Simulator app has an unexpected {key}; capture stopped.')
    require('iPhoneSimulator' in info.get('CFBundleSupportedPlatforms', []),
            'The installed build is not an iPhone Simulator application.')
    executable_name = info.get('CFBundleExecutable')
    require(isinstance(executable_name, str) and Path(executable_name).name == executable_name,
            'The Simulator app executable name is invalid.')
    executable = app / executable_name
    require(executable.is_file(), 'The Simulator app executable is missing.')
    command(['codesign', '--verify', '--strict', str(app)])
    signature = command(['codesign', '--display', '--verbose=4', str(app)])
    require('Signature=adhoc' in signature.stderr, 'The Simulator companion must use local ad-hoc signing, not a distribution identity.')
    return {
        'bundle_id': info['CFBundleIdentifier'],
        'display_name': info.get('CFBundleDisplayName'),
        'version': info['CFBundleShortVersionString'],
        'build_number': info['CFBundleVersion'],
        'embedded_source_commit': info['TwendeSourceCommit'],
        'embedded_api_origin': info['TwendeAPIBaseURL'],
        'platform': info['DTPlatformName'],
        'supported_platforms': info['CFBundleSupportedPlatforms'],
        'executable_sha256': sha256(executable),
        'info_plist_sha256': sha256(app / 'Info.plist'),
        'local_signing': 'ad-hoc (Sign to Run Locally), not Apple Distribution',
    }


def build_simulator_companions(temporary: Path, source_sha: str) -> dict[str, tuple[Path, dict]]:
    # Build sequentially before creating/booting the capture device, so a live
    # Simulator does not compete with these Release builds for host resources.
    # Keep the existing generic Simulator architecture and local ad-hoc signing.
    built_apps = {}
    for flavor, bundle_id, _, _ in APPS:
        scheme = 'Twende' + flavor
        derived = temporary / f'derived-{flavor}'
        command(['xcodebuild', '-quiet', '-project', str(IOS_ROOT / 'Twende.xcodeproj'),
                 '-scheme', scheme, '-configuration', 'Release', '-sdk', 'iphonesimulator',
                 '-destination', 'generic/platform=iOS Simulator', '-derivedDataPath', str(derived),
                 'CODE_SIGN_IDENTITY=-', 'AD_HOC_CODE_SIGNING_ALLOWED=YES',
                 'CODE_SIGNING_ALLOWED=YES', 'CODE_SIGN_STYLE=Automatic', 'DEVELOPMENT_TEAM=',
                 'PROVISIONING_PROFILE_SPECIFIER=', 'MARKETING_VERSION=1.0.0', f'CURRENT_PROJECT_VERSION={project_build_number()}',
                 f'TWENDE_SOURCE_COMMIT={source_sha}', f'TWENDE_API_BASE_URL={OFFICIAL_ORIGIN}', 'build'],
                timeout=SIMULATOR_BUILD_TIMEOUT_SECONDS)
        app = derived / f'Build/Products/Release-iphonesimulator/{scheme}.app'
        built_apps[flavor] = (app, inspect_bundle(app, bundle_id, source_sha))
    return built_apps


def ready_welcome(image: dict, flavor: str) -> bool:
    # Read the actual framebuffer. Requiring empty field placeholders prevents
    # a keyboard, in-progress sign-in or account screen being called Welcome.
    lines = [' '.join(re.sub(r'[^a-z0-9]+', ' ', line.lower()).split())
             for line in image.get('recognized_lines', [])]
    text = ' '.join(lines)
    expected = ['welcome', 'sign in to your twende account', 'phone number',
                'six digit pin', 'sign in', 'built by modernmindset technologies']
    if flavor == 'Fleet':
        expected += ['twende fleet', 'operator', 'conductor']
    else:
        expected += ['twende']
    blocked = ['setup required', 'could not', 'cannot reach', 'opening twende',
               'secure session storage', 'unexpected response']
    return (all(value in text for value in expected)
            and not any(value in text for value in blocked)
            and 'ok' not in lines)


def capture_welcome(udid: str, flavor: str, probe: Path, temporary: Path) -> tuple[Path, dict, str]:
    screenshot = temporary / f'{flavor}-framebuffer.png'
    deadline = time.monotonic() + 100
    last_lines: list[str] = []
    while time.monotonic() < deadline:
        if screenshot.exists():
            screenshot.unlink()
        command(['xcrun', 'simctl', 'io', udid, 'screenshot', '--type=png', str(screenshot)], timeout=30)
        image = json_command([str(probe), str(screenshot)])
        last_lines = [str(line)[:180] for line in image.get('recognized_lines', [])[:24]]
        dimensions = (image.get('width'), image.get('height'))
        require(dimensions in ACCEPTED_DIMENSIONS,
                f'The actual Simulator framebuffer has unsupported dimensions {dimensions}.')
        if ready_welcome(image, flavor):
            return screenshot, image, now()
        time.sleep(2)
    # This fresh signed-out job receives no account secrets. Retain bounded
    # text evidence of a setup/Keychain alert or recognition mismatch, but do
    # not publish a failed framebuffer as a successful Welcome screenshot.
    diagnostic = json.dumps(last_lines, ensure_ascii=True)[:2400]
    raise CaptureError(f'{flavor} did not display the genuine empty Welcome screen within the deadline. '
                       f'No image was published. Last framebuffer OCR: {diagnostic}')


def artifact_url(variable: str) -> str:
    value = os.environ.get(variable, '')
    parsed = urllib.parse.urlsplit(value)
    expected = f'/{REPOSITORY}/actions/runs/{os.environ.get("GITHUB_RUN_ID", "")}/artifacts/'
    require(parsed.scheme == 'https' and parsed.netloc == 'github.com'
            and parsed.path.startswith(expected) and parsed.path[len(expected):].isdigit()
            and not parsed.query and not parsed.fragment,
            f'{variable} must identify the already-verified signed artifact from this workflow run.')
    return value


def main() -> int:
    require(platform.system() == 'Darwin', 'Native Simulator capture requires macOS and Xcode.')
    require(os.environ.get('GITHUB_REPOSITORY') == REPOSITORY
            and os.environ.get('GITHUB_REF') == 'refs/heads/ios/2026-11-28-native-app'
            and os.environ.get('TWENDE_SIGNED_JOB_RESULT') == 'success',
            'Capture must follow the successful Rider-and-Fleet signing job on the approved branch.')
    source_sha = os.environ.get('GITHUB_SHA', '')
    require(re.fullmatch(r'[0-9a-f]{40}', source_sha) is not None,
            'GITHUB_SHA must be the exact reviewed source commit.')
    require(command(['git', 'rev-parse', 'HEAD']).stdout.strip() == source_sha,
            'The capture checkout differs from the signed workflow source commit.')
    require(not command(['git', 'status', '--porcelain', '--untracked-files=no']).stdout.strip(),
            'Tracked source changes must be committed before a source-identified capture.')
    require(os.environ.get('TWENDE_API_ORIGIN', '').rstrip('/') == OFFICIAL_ORIGIN,
            'Capture is restricted to the verified official Cloudflare API origin.')
    os.environ['TWENDE_API_ORIGIN'] = OFFICIAL_ORIGIN
    require(not OUTPUT.exists(), 'Previous capture output exists; refusing to mix old and new screenshots.')
    signed_artifacts = {flavor: artifact_url(f'TWENDE_{flavor.upper()}_ARTIFACT_URL')
                        for flavor, _, _, _ in APPS}
    command([sys.executable, str(IOS_ROOT / 'scripts/check-source-baseline.py')], timeout=150)
    command([sys.executable, str(IOS_ROOT / 'scripts/check-api-origin.py')], timeout=120)
    xcode_version = command(['xcodebuild', '-version']).stdout.strip()
    sdk = command(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version']).stdout.strip()
    require(version(sdk) >= (26,), 'Select Xcode with an iOS Simulator 26 or newer SDK.')
    developer_directory = Path(command(['xcode-select', '-p']).stdout.strip())
    simulator_application = developer_directory / 'Applications/Simulator.app'
    # Some hosted Xcode images only provide the command-line Simulator tools.
    command(['xcrun', '--find', 'simctl'])
    command([sys.executable, str(IOS_ROOT / 'scripts/generate-project.py')])
    require(not command(['git', 'diff', '--name-only']).stdout.strip(),
            'Project generation changed tracked source; commit the generated project before capture.')
    inventory = discover_simulator_catalog()
    template, runtime = select_simulator(inventory)
    print(f'Capturing exact source {source_sha} on {template["name"]}, iOS {runtime["version"]}.', flush=True)
    images = []
    with tempfile.TemporaryDirectory(prefix='twende-native-capture-', dir=os.environ.get('RUNNER_TEMP')) as temporary_name:
        temporary = Path(temporary_name)
        swift_file = temporary / 'InspectFrame.swift'
        swift_file.write_text(VISION_SOURCE, encoding='utf-8')
        probe = temporary / 'inspect-frame'
        command(['xcrun', '--sdk', 'macosx', 'swiftc', str(swift_file), '-o', str(probe)], timeout=180)
        staging = temporary / 'final-captures'
        staging.mkdir()
        built_apps = build_simulator_companions(temporary, source_sha)
        udid = command(['xcrun', 'simctl', 'create', f'Twende-Capture-{os.environ.get("GITHUB_RUN_ID", "capture")}',
                        template['deviceTypeIdentifier'], runtime['identifier']]).stdout.strip()
        require(re.fullmatch(r'[0-9A-Fa-f-]{36}', udid) is not None,
                'The capture Simulator could not be created.')
        simulator_gui_open_confirmed = False
        try:
            command(['xcrun', 'simctl', 'boot', udid])
            try:
                if not simulator_application.is_dir():
                    raise CaptureError('Headless runner. Using simctl without the Simulator GUI.')
                command(['open', '-a', str(simulator_application), '--args', '-CurrentDeviceUDID', udid], timeout=30)
                simulator_gui_open_confirmed = True
            except CaptureError as error:
                # LaunchServices acknowledgment is auxiliary. Real boot,
                # installation, launch and framebuffer checks remain mandatory.
                print(f'[capture] Simulator GUI launch was not confirmed: {str(error)[:2400]}\n'
                      'Continuing to the mandatory Simulator readiness checks.', file=sys.stderr, flush=True)
            boot_observation = wait_for_simulator_boot(udid, runtime['identifier'])
            # Both apps were just built and inspected from this exact checkout.
            # Distinct bundle IDs keep their fresh on-device state isolated.
            for flavor, bundle_id, filename, default_role in APPS:
                scheme = 'Twende' + flavor
                app, built = built_apps[flavor]
                # The observed Intel runner install exceeded 120 seconds after
                # a successful cold boot; retain a bounded, operation-specific wait.
                command(['xcrun', 'simctl', 'install', udid, str(app)], timeout=360)
                installed_path = Path(command(['xcrun', 'simctl', 'get_app_container', udid, bundle_id, 'app']).stdout.strip())
                installed = inspect_bundle(installed_path, bundle_id, source_sha)
                require(installed == built, 'The installed Simulator application differs from the just-built application.')
                command(['xcrun', 'simctl', 'launch', '--terminate-running-process', udid, bundle_id])
                screenshot, inspection, captured_at = capture_welcome(udid, flavor, probe, temporary)
                destination = staging / filename
                shutil.copyfile(screenshot, destination)
                icon = IOS_ROOT / f'Twende/{flavor}/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png'
                images.append({
                    'filename': filename, 'image_sha256': sha256(destination), 'captured_at_utc': captured_at,
                    'app': scheme, 'screen': 'Welcome with empty phone and PIN fields',
                    'authentication_state': 'signed out', 'default_role': default_role,
                    'capture_method': 'xcrun simctl io screenshot --type=png; unedited native framebuffer',
                    'readiness_check': 'Apple Vision OCR of the actual empty Welcome screen',
                    'pixel_width': inspection['width'], 'pixel_height': inspection['height'],
                    'has_alpha_channel': inspection['has_alpha_channel'],
                    'simulator_udid': udid, 'installed_app': installed,
                    'source_app_icon_path': str(icon.relative_to(REPOSITORY_ROOT)),
                    'source_app_icon_sha256': sha256(icon),
                    'corresponding_signed_ipa_artifact': signed_artifacts[flavor],
                    'is_capture_of_distribution_ipa': False,
                    'test_account_data': 'None; no credentials entered and no account signed in.',
                    'approved_by_richard': False,
                })
                print(f'Captured {filename}: {inspection["width"]}x{inspection["height"]}; actual Welcome readiness passed.', flush=True)
        finally:
            cleanup_simulator(udid)
        require(len(images) == 2, 'Both real Welcome captures are required before publishing the partial set.')
        manifest = {
            'schema_version': 1, 'capture_status': 'partial: signed-out Welcome screens only',
            'full_authenticated_screenshot_set': 'pending approved accounts, operator SMS and real UI navigation',
            'approved_by_richard': False, 'apple_upload_authorized': False,
            'repository': REPOSITORY, 'source_commit': source_sha, 'source_branch': os.environ['GITHUB_REF'],
            'paired_signed_job_result': os.environ['TWENDE_SIGNED_JOB_RESULT'],
            'workflow_run_url': os.environ.get('TWENDE_BUILD_RUN_URL'),
            'same_source_as_verified_ipas': True,
            'provenance_basis': 'Same workflow commit; capture job requires successful signing and verification of both IPAs.',
            'build_configuration': 'Release', 'version': '1.0.0', 'build_number': project_build_number(),
            'capture_platform': 'iPhone Simulator companion; not the signed device IPA',
            'backend_origin': OFFICIAL_ORIGIN,
            'business_mutations_performed': False, 'location_simulation_used': False,
            'images_generated_or_ui_modified': False,
            'device_model': template['name'], 'device_type_identifier': template['deviceTypeIdentifier'],
            'simulator_strategy': 'One fresh Simulator reused for the two distinct app bundle IDs',
            'simulator_build_order': 'Both Release companions built and inspected sequentially before capture-device creation and boot.',
            'simulator_build_deadline_seconds_per_app': SIMULATOR_BUILD_TIMEOUT_SECONDS,
            'runtime_identifier': runtime['identifier'], 'runtime_version': runtime['version'],
            'runtime_build_version': runtime.get('buildversion'),
            'simulator_application': str(simulator_application) if simulator_application.is_dir() else None,
            'simulator_gui_open_confirmed': simulator_gui_open_confirmed,
            'simulator_boot_observation': boot_observation,
            'capture_readiness_basis': 'Successful app installation, installed-bundle identity verification, '
                                       'launch, and Apple Vision checks of the actual Welcome framebuffer for both apps.',
            'xcode_version': xcode_version, 'simulator_sdk_version': sdk, 'screenshots': images,
            'limitations': [
                'These two images are a partial review set; authenticated screens have not been captured.',
                'Simulator capture does not demonstrate physical camera, GPS or push delivery.',
                'All visible current development notices remain unchanged.',
                'No App Store Connect or TestFlight upload or screenshot approval occurred.',
            ],
        }
        (staging / 'capture-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging, OUTPUT)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with Path(summary).open('a', encoding='utf-8') as stream:
            stream.write('### Real native Simulator captures — partial set\n\n'
                         f'Both Welcome screens were captured from source `{source_sha}`, version **1.0.0 ({project_build_number()})**.\n\n'
                         'These are unedited Simulator companion captures of the same source as the verified signed IPAs, '
                         'not screenshots taken from the device IPAs. Authenticated screenshot sets remain pending. '
                         'Richard has not approved these images; no Apple upload is authorized.\n\n')
            for image in images:
                stream.write(f'- `{image["filename"]}` — {image["pixel_width"]}×{image["pixel_height"]}; '
                             f'SHA-256 `{image["image_sha256"]}`.\n')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (CaptureError, OSError, ValueError, KeyError) as error:
        print(f'Native capture stopped: {error}', file=sys.stderr)
        raise SystemExit(1)
