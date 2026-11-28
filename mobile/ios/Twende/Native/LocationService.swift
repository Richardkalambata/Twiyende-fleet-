import Combine
import CoreLocation
import Foundation

/// Local device location only. It does not upload coordinates or start a shift
/// on the server. The caller must stop tracking when a shift ends or signs out.
@MainActor
final class LocationService: NSObject, ObservableObject, CLLocationManagerDelegate {
    @Published private(set) var location: CLLocation?
    @Published private(set) var status = "Location has not been requested."
    @Published private(set) var authorizationStatus: CLAuthorizationStatus = .notDetermined
    @Published private(set) var isTracking = false

    private let manager = CLLocationManager()
    private let allowsBackground: Bool
    private var wantsShiftTracking = false
    private var wantsForegroundLocation = false

    /// Pass true only for Fleet's explicit Start Shift flow. Rider defaults to
    /// foreground location, and no permission is requested by initialization.
    init(allowsBackground: Bool = false) {
        self.allowsBackground = allowsBackground
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
        manager.distanceFilter = 15
        manager.activityType = .automotiveNavigation
        manager.pausesLocationUpdatesAutomatically = true
        authorizationStatus = manager.authorizationStatus
    }

    func requestForeground() {
        wantsForegroundLocation = true
        handleAuthorization(userInitiated: true)
    }

    /// Begins location tracking only after the person explicitly starts a shift.
    /// The app must call this after its server accepts that shift, not at login.
    func startShiftTracking() {
        wantsShiftTracking = true
        wantsForegroundLocation = false
        handleAuthorization(userInitiated: true)
    }

    func stopShiftTracking() {
        wantsShiftTracking = false
        wantsForegroundLocation = false
        manager.stopUpdatingLocation()
        manager.allowsBackgroundLocationUpdates = false
        manager.showsBackgroundLocationIndicator = false
        isTracking = false
        location = nil
        status = "Shift location tracking is stopped."
    }

    private func handleAuthorization(userInitiated: Bool) {
        authorizationStatus = manager.authorizationStatus
        switch authorizationStatus {
        case .notDetermined:
            if userInitiated {
                status = "Waiting for location permission."
                manager.requestWhenInUseAuthorization()
            }
        case .authorizedWhenInUse, .authorizedAlways:
            if wantsShiftTracking {
                beginAuthorizedShiftTracking()
            } else if wantsForegroundLocation {
                status = "Finding your location…"
                manager.requestLocation()
            }
        case .denied:
            haltForUnavailablePermission()
            status = "Location is off. You can enable it in iPhone Settings."
        case .restricted:
            haltForUnavailablePermission()
            status = "Location access is restricted on this device."
        @unknown default:
            haltForUnavailablePermission()
            status = "Location permission is unavailable."
        }
    }

    private func beginAuthorizedShiftTracking() {
        let modes = Bundle.main.object(forInfoDictionaryKey: "UIBackgroundModes") as? [String] ?? []
        let backgroundIsConfigured = allowsBackground && modes.contains("location")
        // Setting allowsBackgroundLocationUpdates without the plist capability
        // can terminate an app. Gate it on both the target and runtime intent.
        manager.allowsBackgroundLocationUpdates = backgroundIsConfigured
        manager.showsBackgroundLocationIndicator = backgroundIsConfigured
        manager.startUpdatingLocation()
        isTracking = true
        status = backgroundIsConfigured
            ? "Shift location tracking is active, including in the background."
            : "Location tracking is active while this app is open."
    }

    private func haltForUnavailablePermission() {
        wantsShiftTracking = false
        wantsForegroundLocation = false
        manager.stopUpdatingLocation()
        manager.allowsBackgroundLocationUpdates = false
        manager.showsBackgroundLocationIndicator = false
        isTracking = false
        location = nil
    }

    private func accept(_ locations: [CLLocation]) {
        guard wantsShiftTracking || wantsForegroundLocation else { return }
        guard let latest = locations.last(where: {
            $0.horizontalAccuracy >= 0 && abs($0.timestamp.timeIntervalSinceNow) < 60
        }) else { return }
        location = latest
        if !wantsShiftTracking {
            wantsForegroundLocation = false
            status = "Your location is available."
        }
    }

    private func handleFailure(_ error: Error) {
        guard wantsShiftTracking || wantsForegroundLocation else { return }
        if let locationError = error as? CLError {
            if locationError.code == .denied {
                haltForUnavailablePermission()
                status = "Location is unavailable. Check your iPhone's location settings."
                return
            }
            if locationError.code == .locationUnknown {
                status = "Your location is temporarily unavailable. Try again in an open area."
                return
            }
        }
        status = "Your location could not be updated: \(error.localizedDescription)"
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor [weak self] in
            self?.handleAuthorization(userInitiated: false)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        Task { @MainActor [weak self] in self?.accept(locations) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor [weak self] in self?.handleFailure(error) }
    }
}
