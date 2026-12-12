#!/usr/bin/env python3
"""Generate the two-target Xcode project deterministically (no third-party tools).

Source enumeration is deliberately explicit. Re-run after adding Swift files.
This generates project/configuration files; it does not compile or sign an app.
"""
import hashlib
import json
import plistlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def ident(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24].upper()

def quoted(value):
    return json.dumps(str(value))

def main():
    sources = sorted(ROOT.glob('Twende/**/*.swift'))
    if not sources:
        raise SystemExit('No Swift sources found; generate after adding the native sources.')
    objects = {}
    def obj(name, body):
        key = ident(name)
        objects[key] = body
        return key
    refs = []
    for source in sources:
        rel = source.relative_to(ROOT).as_posix()
        refs.append(obj('source:' + rel, f'isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = {quoted(rel)}; sourceTree = SOURCE_ROOT;'))
    source_group = obj('sources', f'isa = PBXGroup; children = ({", ".join(refs)},); name = Sources; sourceTree = "<group>";')
    config_ref = obj('shared-config', 'isa = PBXFileReference; lastKnownFileType = text.xcconfig; path = Config/Shared.xcconfig; sourceTree = SOURCE_ROOT;')
    privacy_ref = obj('privacy-manifest', 'isa = PBXFileReference; lastKnownFileType = text.xml; path = Twende/PrivacyInfo.xcprivacy; sourceTree = SOURCE_ROOT;')
    product_refs = []
    asset_refs = []
    target_ids = []
    for flavor, display, bundle in [
        ('Rider', 'Twende', 'com.modernmindsettechnologies.twende'),
        ('Fleet', 'Twende Fleet', 'com.modernmindsettechnologies.twendefleet'),
    ]:
        name = 'Twende' + flavor
        info = {
            'CFBundleDevelopmentRegion': 'en', 'CFBundleDisplayName': display,
            'CFBundleExecutable': '$(EXECUTABLE_NAME)', 'CFBundleIdentifier': '$(PRODUCT_BUNDLE_IDENTIFIER)',
            'CFBundleInfoDictionaryVersion': '6.0', 'CFBundleName': '$(PRODUCT_NAME)',
            'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': '$(MARKETING_VERSION)',
            'CFBundleVersion': '$(CURRENT_PROJECT_VERSION)', 'LSRequiresIPhoneOS': True,
            'TwendeAPIBaseURL': '$(TWENDE_API_BASE_URL)',
            'WKAppBoundDomains': ['$(TWENDE_WEB_HOST)'],
            'TwendeSourceCommit': '$(TWENDE_SOURCE_COMMIT)',
            'NSCameraUsageDescription': 'Scan the QR code displayed on a Twende bus to select its bus number.',
            'NSLocationWhenInUseUsageDescription': 'Show your location and nearby Twende buses on the map.',
            'UILaunchScreen': {}, 'UISupportedInterfaceOrientations': ['UIInterfaceOrientationPortrait'],
            'UIApplicationSceneManifest': {'UIApplicationSupportsMultipleScenes': False},
            'UIApplicationSupportsIndirectInputEvents': True,
        }
        if flavor == 'Fleet':
            info['NSLocationAlwaysAndWhenInUseUsageDescription'] = 'Share your assigned bus location during a shift, including when Twende Fleet is in the background. Sharing stops when your shift ends.'
            info['UIBackgroundModes'] = ['location']
        (ROOT / 'Config' / f'{flavor}-Info.plist').write_bytes(plistlib.dumps(info, sort_keys=False))
        product = obj(name + ':product', f'isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = {name}.app; sourceTree = BUILT_PRODUCTS_DIR;')
        product_refs.append(product)
        build_files = [obj(name + ':build:' + ref, f'isa = PBXBuildFile; fileRef = {ref};') for ref in refs]
        sources_phase = obj(name + ':sources', f'isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = ({", ".join(build_files)},); runOnlyForDeploymentPostprocessing = 0;')
        frameworks = obj(name + ':frameworks', 'isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;')
        privacy_build = obj(name + ':privacy-build', f'isa = PBXBuildFile; fileRef = {privacy_ref};')
        # Each target compiles only its own AppIcon catalog. Both catalogs use
        # the same set name, so including both in one target would be ambiguous.
        asset_path = f'Twende/{flavor}/Assets.xcassets'
        asset_ref = obj(name + ':assets', f'isa = PBXFileReference; lastKnownFileType = folder.assetcatalog; path = {quoted(asset_path)}; sourceTree = SOURCE_ROOT;')
        asset_refs.append(asset_ref)
        asset_build = obj(name + ':assets-build', f'isa = PBXBuildFile; fileRef = {asset_ref};')
        resources = obj(name + ':resources', f'isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = ({privacy_build}, {asset_build},); runOnlyForDeploymentPostprocessing = 0;')
        configurations = []
        for config in ['Debug', 'Release']:
            flags = ('DEBUG ' if config == 'Debug' else '') + ('FLEET_APP' if flavor == 'Fleet' else '')
            settings = {
                'PRODUCT_BUNDLE_IDENTIFIER': bundle, 'PRODUCT_NAME': name,
                'INFOPLIST_FILE': f'Config/{flavor}-Info.plist', 'GENERATE_INFOPLIST_FILE': 'NO',
                'ASSETCATALOG_COMPILER_APPICON_NAME': 'AppIcon',
                'CODE_SIGN_ENTITLEMENTS': 'Config/Twende.entitlements',
                'APNS_ENVIRONMENT': 'development' if config == 'Debug' else 'production',
                'SWIFT_ACTIVE_COMPILATION_CONDITIONS': '$(inherited) ' + flags,
                'SWIFT_OPTIMIZATION_LEVEL': '-Onone' if config == 'Debug' else '-O',
                'DEBUG_INFORMATION_FORMAT': 'dwarf' if config == 'Debug' else 'dwarf-with-dsym',
                'SUPPORTED_PLATFORMS': 'iphoneos iphonesimulator',
                'SUPPORTS_MACCATALYST': 'NO', 'SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD': 'NO',
                'LD_RUNPATH_SEARCH_PATHS': '$(inherited) @executable_path/Frameworks',
                'ENABLE_PREVIEWS': 'YES',
            }
            settings_body = ' '.join(f'{k} = {quoted(v)};' for k, v in settings.items())
            configurations.append(obj(name + ':' + config, f'isa = XCBuildConfiguration; baseConfigurationReference = {config_ref}; buildSettings = {{ {settings_body} }}; name = {config};'))
        configuration_list = obj(name + ':configs', f'isa = XCConfigurationList; buildConfigurations = ({", ".join(configurations)},); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;')
        target = obj(name + ':target', f'isa = PBXNativeTarget; buildConfigurationList = {configuration_list}; buildPhases = ({sources_phase}, {frameworks}, {resources},); buildRules = (); dependencies = (); name = {name}; productName = {name}; productReference = {product}; productType = "com.apple.product-type.application";')
        target_ids.append(target)
        scheme = f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="2600" version="1.3">
 <BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES">
  <BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">
   <BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{target}" BuildableName="{name}.app" BlueprintName="{name}" ReferencedContainer="container:Twende.xcodeproj"/>
  </BuildActionEntry></BuildActionEntries>
 </BuildAction>
 <TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv="YES"><Testables/></TestAction>
 <LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.LLDB" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" debugServiceExtension="internal" allowLocationSimulation="YES">
  <BuildableProductRunnable runnableDebuggingMode="0"><BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{target}" BuildableName="{name}.app" BlueprintName="{name}" ReferencedContainer="container:Twende.xcodeproj"/></BuildableProductRunnable>
 </LaunchAction>
 <ProfileAction buildConfiguration="Release" shouldUseLaunchSchemeArgsEnv="YES" savedToolIdentifier="" useCustomWorkingDirectory="NO" debugDocumentVersioning="YES"><BuildableProductRunnable runnableDebuggingMode="0"><BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{target}" BuildableName="{name}.app" BlueprintName="{name}" ReferencedContainer="container:Twende.xcodeproj"/></BuildableProductRunnable></ProfileAction>
 <AnalyzeAction buildConfiguration="Debug"/>
 <ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="YES"/>
</Scheme>
'''
        (ROOT / 'Twende.xcodeproj/xcshareddata/xcschemes' / f'{name}.xcscheme').write_text(scheme)
    products_group = obj('products', f'isa = PBXGroup; children = ({", ".join(product_refs)},); name = Products; sourceTree = "<group>";')
    assets_group = obj('assets', f'isa = PBXGroup; children = ({", ".join(asset_refs)},); name = Assets; sourceTree = "<group>";')
    main_group = obj('main-group', f'isa = PBXGroup; children = ({source_group}, {assets_group}, {config_ref}, {privacy_ref}, {products_group},); sourceTree = "<group>";')
    project_configs = []
    for config in ['Debug', 'Release']:
        project_configs.append(obj('project:' + config, f'isa = XCBuildConfiguration; buildSettings = {{ CLANG_ENABLE_MODULES = YES; SDKROOT = iphoneos; ENABLE_USER_SCRIPT_SANDBOXING = YES; }}; name = {config};'))
    project_config_list = obj('project:configs', f'isa = XCConfigurationList; buildConfigurations = ({", ".join(project_configs)},); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;')
    project = obj('project', f'isa = PBXProject; attributes = {{ BuildIndependentTargetsInParallel = YES; LastUpgradeCheck = 2600; }}; buildConfigurationList = {project_config_list}; compatibilityVersion = "Xcode 14.0"; developmentRegion = en; hasScannedForEncodings = 0; knownRegions = (en, Base,); mainGroup = {main_group}; productRefGroup = {products_group}; projectDirPath = ""; projectRoot = ""; targets = ({", ".join(target_ids)},);')
    out = '// !$*UTF8*$!\n{\n archiveVersion = 1;\n classes = {};\n objectVersion = 56;\n objects = {\n'
    out += '\n'.join(f'  {key} = {{ {body} }};' for key, body in objects.items())
    out += f'\n }};\n rootObject = {project};\n}}\n'
    (ROOT / 'Twende.xcodeproj/project.pbxproj').write_text(out)
    print(f'Generated 2 targets with {len(sources)} shared Swift source files. No compilation or signing performed.')

if __name__ == '__main__':
    main()
