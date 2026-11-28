import Combine
import Foundation
import UIKit
import UserNotifications

/// APNs client registration only. The authenticated backend must separately
/// associate `token` with this installation and send notifications via APNs.
/// APNs provider keys must never be placed in this app's source or resources.
@MainActor
final class NotificationService: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
    static let shared = NotificationService()

    @Published private(set) var status = "Notification permission has not been requested."
    @Published private(set) var authorization: UNAuthorizationStatus = .notDetermined
    @Published private(set) var token: String?

    private let center: UNUserNotificationCenter

    override init() {
        center = .current()
        super.init()
        center.delegate = self
        // Refresh registration at launch if permission already exists. This does
        // not show a permission prompt or claim that server delivery is configured.
        Task { [weak self] in
            await self?.refreshAuthorization(registerIfAuthorized: true)
        }
    }

    func requestAuthorization() async {
        do {
            _ = try await center.requestAuthorization(options: [.alert, .badge, .sound])
            await refreshAuthorization(registerIfAuthorized: true)
        } catch {
            status = "Notifications could not be enabled: \(error.localizedDescription)"
        }
    }

    func refreshAuthorization(registerIfAuthorized: Bool = false) async {
        let settings = await center.notificationSettings()
        authorization = settings.authorizationStatus
        switch authorization {
        case .authorized, .provisional, .ephemeral:
            status = token == nil ? "Notification permission is enabled." : "This device is registered for push notifications."
            if registerIfAuthorized {
                UIApplication.shared.registerForRemoteNotifications()
            }
        case .denied:
            status = "Notifications are off. You can enable them in iPhone Settings."
        case .notDetermined:
            status = "Notification permission has not been requested."
        @unknown default:
            status = "The notification permission status is unavailable."
        }
    }

    /// Forward UIApplicationDelegate.didRegisterForRemoteNotifications here.
    func receivedToken(_ data: Data) {
        token = data.map { String(format: "%02x", $0) }.joined()
        status = "This device is registered for push notifications."
    }

    /// Forward UIApplicationDelegate.didFailToRegisterForRemoteNotifications here.
    func failedRegistration(_ error: Error) {
        status = "Push registration failed: \(error.localizedDescription)"
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        // Notification payloads are not trusted instructions. Deep links must be
        // allowlisted and authenticated by the app's navigation layer before use.
        completionHandler()
    }
}
