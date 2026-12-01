# Twende App Store screenshot capture and approval

## Required order

**Richard must see the actual complete latest-build screenshots for both apps
and explicitly approve them before any App Store Connect or TestFlight upload.**
No screenshot approval or upload authorization has been given. The current CI
workflow only exports verified builds into GitHub Actions artifacts; it has no
Apple upload operation.

The order is: finish and verify the latest native builds, capture their real
screens, deliver all images for Richard's review, obtain his explicit approval,
then consider a separately authorized Apple upload. Do not upload to TestFlight
first as a way to obtain the screenshots.

## Current evidence status

**No latest-build Rider or Fleet screenshots have been captured. None of the
filenames below exists yet, and no image is approved for an App Store listing.**
This is a pending capture inventory, not a substitute for the actual images
Richard requested.

Each capture must come from a running native app built from the final reviewed
source commit at the requested version `1.0.0`, build `1`. Source freshness is
recorded in `source-baseline.json` and checked before signing. Version numbers
alone are insufficient; record the exact source commit and binary identity.

Do not reuse old screenshots, map/plan references, concept images, generated
interface imagery, web captures, Android captures, or anything from the older
uploaded source snapshot. Use the actual current native branding and features.
Do not edit out development warnings to imply unfinished features work.

## Pending Rider images

Bundle ID: `com.modernmindsettechnologies.twende`.

| Planned filename | Actual native screen / state | Latest-build capture confirmed? |
| --- | --- | --- |
| `rider-01-home.png` | **Home**: Wallet and Recent journeys | No — not captured |
| `rider-02-bus-card.png` | **Bus card → Selected bus**, after a documented scan or manual selection | No — not captured |
| `rider-03-bus-map.png` | **Map → Bus map**, native MapKit map with approved test bus locations | No — not captured |
| `rider-04-updates.png` | **Updates**, with real notices for the approved test Rider account | No — not captured |
| `rider-05-welcome.png` | **Welcome**, current Rider phone/six-digit-PIN sign-in view with no entered secrets | No — not captured |

## Pending Fleet images

Bundle ID: `com.modernmindsettechnologies.twendefleet`.

| Planned filename | Actual native screen / state | Latest-build capture confirmed? |
| --- | --- | --- |
| `fleet-01-operator-buses.png` | Operator **Home → Your buses**, assigned buses and routes | No — not captured |
| `fleet-02-operator-map.png` | Operator **Map → Bus map**, authorized fleet locations | No — not captured |
| `fleet-03-conductor-home.png` | Conductor **Home**, Today totals and Assigned bus | No — not captured |
| `fleet-04-conductor-shift.png` | Conductor **Home → Shift and location**, server-confirmed active test shift and truthful device-sharing state | No — not captured |
| `fleet-05-bus-card.png` | Conductor **Bus card → Selected bus**, bus selection only | No — not captured |
| `fleet-06-updates.png` | Conductor **Updates**, actual role-appropriate account notices | No — not captured |

These candidates correspond to the current SwiftUI source. They are not final
listing assets until captured and reviewed. The conductor role has no Map tab.
Bus selection neither pays nor verifies a fare. In-app Updates do not establish
working APNs delivery.

## Capture environment and prerequisites

Use GitHub's macOS runner and iPhone Simulator for real native captures before
any Apple upload. Build the simulator companion from the exact reviewed commit,
using the same target bundle ID and version/build. Describe it accurately as a
**simulator build of the same source**, not the signed device IPA: an App Store
distribution IPA cannot be installed in Simulator. A separate development or
Ad Hoc build on a registered iPhone is another pre-upload option if the owner
later supplies the appropriate signing profiles and device registration.

Required before the full set can be captured:

1. A completed runnable native build with the current approved branding. The
   approved Rider and Fleet icons are now in separate AppIcon catalogs; their
   actual compilation and appearance still need checking in the macOS builds.
   Native transaction, fleet-management and other workflows described in the
   README remain incomplete.
2. A working approved HTTPS backend origin with the matching native API enabled.
   A valid-looking URL alone is not enough for authenticated screens.
3. Approved Rider, Operator and Conductor test accounts and controlled,
   non-sensitive journeys, buses, assignments, notices and shift data. Operator
   SMS verification must work where required. Keep credentials outside chat
   and source control.
4. Genuine device behavior for any claimed camera/GPS/push functionality. Manual
   bus entry may be captured truthfully in Simulator. A blank simulator camera
   view or simulated coordinates are not proof of physical camera/GPS behavior.
5. Capture at Apple's current accepted screenshot dimensions for the supported
   iPhone classes, then deliver the actual PNG files for visual review. The
   current targets are iPhone-only.

## Evidence to deliver with every image

The capture manifest must include filename and SHA-256; app and role; exact
screen/state; capture time; bundle ID/version/build read from the running app;
embedded `TwendeSourceCommit`; device/simulator model and OS; pixel dimensions;
capture method; binary/build checksum; and backend/data context without secrets.
Keep simulator-companion identity separate from the distribution IPA checksum.

If relevant code, branding or screens change, capture them again. Never relabel
an older image as a latest-build capture. Until the actual file and its evidence
exist, its status remains **Not captured**. Until Richard sees the full images
and explicitly says go, Apple uploads remain unauthorized.

Reference: [Apple screenshot specifications](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications/).
