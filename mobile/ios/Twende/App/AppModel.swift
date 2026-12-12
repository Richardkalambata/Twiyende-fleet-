import Foundation
import Combine
import CoreLocation

@MainActor
final class AppModel: ObservableObject {
    @Published var role: AccountRole
    @Published var user: PublicUser?
    @Published var overview: Overview?
    @Published private(set) var overviewError: String?
    @Published var notices: [Notice] = []
    @Published var busy = false
    @Published var restoring = false
    @Published var error: String?
    @Published var smsStep = false
    @Published var selectedBus: String?
    @Published var shift: ShiftResponse?
    @Published var locationStatus = "Location sharing is off."
    @Published var sharingLocation = false
    @Published var pendingFare: FareIntent?
    @Published var pendingFareRecoveryBlocked = false
    let configuration: AppConfiguration?
    let setupMessage: String?
    let api: APIClient?
    let fleetLocation = LocationService(allowsBackground: true)
    let fareIntentStore = FareIntentStore()
    var sessionRevision: Int { generation }
    private var locationSubscription: AnyCancellable?
    private var lastSentLocation: Date?
    private var uploadingLocation = false
    private var generation = 0
    private var didRestore = false

    init() {
        let savedRole = UserDefaults.standard.string(forKey: "Twende.lastRole").flatMap(AccountRole.init(rawValue:))
        role = savedRole.flatMap { AccountRole.available.contains($0) ? $0 : nil } ?? AccountRole.available[0]
        do {
            let configuration = try AppConfiguration.load()
            self.configuration = configuration
            self.api = APIClient(configuration: configuration)
            setupMessage = nil
        } catch {
            configuration = nil
            api = nil
            setupMessage = error.localizedDescription
        }
        api?.onUnauthorized = { [weak self] failedRole in
            guard let self, self.role == failedRole else { return }
            self.clearVisibleSession()
        }
        locationSubscription = fleetLocation.$location.compactMap { $0 }.sink { [weak self] location in
            Task { @MainActor [weak self] in await self?.sendLocation(location) }
        }
    }

    func restore() async {
        guard !didRestore, let api else { return }
        didRestore = true
        restoring = true
        defer { restoring = false }
        do {
            guard try api.restore(role) else { return }
            let result: SessionResponse = try await api.request("/api/mobile/v1/session", role: role, query: api.roleQuery(role))
            try accept(result)
            await reload()
        } catch is CancellationError {} catch {
            self.error = friendly(error)
        }
    }

    func login(phone: String, pin: String, code: String) async {
        guard let api, !busy else { return }
        let requestedRole = role
        let input: [String: Any]
        if smsStep {
            guard role == .operator, code.count == 6, code.utf8.allSatisfy({ (48...57).contains($0) }) else {
                error = "Enter the six-digit verification code."
                return
            }
            input = ["role": role.rawValue, "code": code]
        } else {
            guard pin.count == 6, pin.utf8.allSatisfy({ (48...57).contains($0) }), !phone.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                error = "Enter your phone number and six-digit PIN."
                return
            }
            input = ["role": role.rawValue, "phone": phone.trimmingCharacters(in: .whitespacesAndNewlines), "pin": pin]
        }
        busy = true
        error = nil
        defer { busy = false }
        do {
            let result: SessionResponse = try await api.request("/api/mobile/v1/session", role: requestedRole, method: "POST", body: input)
            guard role == requestedRole else { return }
            if result.step == "sms", requestedRole == .operator {
                smsStep = true
                return
            }
            try accept(result)
            await reload()
        } catch is CancellationError {} catch {
            self.error = friendly(error)
        }
    }

    private func accept(_ response: SessionResponse) throws {
        guard response.ok, let currentUser = response.user, currentUser.role == role,
              AccountRole.available.contains(currentUser.role) else { throw ClientError.invalidResponse }
        user = currentUser
        smsStep = false
        restorePendingFare(for: currentUser)
        UserDefaults.standard.set(currentUser.role.rawValue, forKey: "Twende.lastRole")
    }

    func restartLogin() {
        guard !busy else { return }
        try? api?.clearSession(role)
        smsStep = false
        error = nil
    }

    func roleChanged() {
        smsStep = false
        error = nil
    }

    func reload() async {
        guard let api, user != nil else { return }
        let currentGeneration = generation
        overviewError = nil
        do {
            let response: Overview = try await api.request("/api/mobile/v1/overview", role: role, query: api.roleQuery(role))
            guard currentGeneration == generation else { return }
            guard response.ok, response.user.role == role else { throw ClientError.invalidResponse }
            overview = response
            user = response.user
            notices = response.notices
            if role == .conductor {
                let shiftResponse: ShiftResponse = try await api.request("/api/shifts", role: .conductor)
                guard currentGeneration == generation else { return }
                shift = shiftResponse
                if !shiftResponse.sharing { stopLocation() }
            }
        } catch is CancellationError {} catch {
            guard currentGeneration == generation else { return }
            if overview == nil {
                overviewError = friendly(error)
            } else {
                self.error = friendly(error)
            }
        }
    }

    func refreshNotices() async {
        guard let api, user != nil else { return }
        let currentGeneration = generation
        do {
            let response: NoticesResponse = try await api.request("/api/mobile/v1/notifications", role: role, query: api.roleQuery(role))
            guard currentGeneration == generation, response.ok else { return }
            notices = response.notices
        } catch is CancellationError {} catch { self.error = friendly(error) }
    }

    func markRead(_ notice: Notice) async {
        guard let api, user != nil else { return }
        do {
            let _: SimpleResponse = try await api.request("/api/mobile/v1/notifications", role: role, method: "PATCH", body: ["role": role.rawValue, "id": notice.id])
            await refreshNotices()
        } catch is CancellationError {} catch { self.error = friendly(error) }
    }

    func logout() async {
        guard let api, !busy else { return }
        busy = true
        error = nil
        stopLocation()
        defer { busy = false }
        do {
            let response: SimpleResponse = try await api.request("/api/mobile/v1/session", role: role, method: "DELETE", query: api.roleQuery(role))
            guard response.ok else { throw ClientError.invalidResponse }
            // Delete the Keychain entry only after the server confirms revocation.
            clearVisibleSession()
            do { try api.clearSession(role) }
            catch { self.error = "You are signed out. This iPhone could not remove the saved session, but the server has revoked it." }
        } catch is CancellationError {} catch {
            self.error = "Sign-out could not be confirmed. Please try again. \(friendly(error))"
        }
    }

    private func clearVisibleSession() {
        generation += 1
        stopLocation()
        user = nil
        overview = nil
        overviewError = nil
        notices = []
        shift = nil
        selectedBus = nil
        smsStep = false
        // Keep an unfinished fare in Keychain for this same account. Signing
        // out must not create a fresh payment request ID on the next sign-in.
        pendingFare = nil
        pendingFareRecoveryBlocked = false
    }

    func startShift() async {
        guard let api, role == .conductor, user != nil, !busy else { return }
        busy = true
        error = nil
        defer { busy = false }
        do {
            let result: ShiftResponse = try await api.request("/api/shifts", role: .conductor, method: "POST", body: ["action": "start"])
            guard result.sharing, result.busId != nil else { throw ClientError.invalidResponse }
            shift = result
            sharingLocation = true
            lastSentLocation = nil
            locationStatus = "Waiting for location permission and an accurate position."
            fleetLocation.startShiftTracking()
        } catch is CancellationError {} catch { self.error = friendly(error) }
    }

    func endShift() async {
        guard let api, role == .conductor, !busy else { return }
        stopLocation()
        busy = true
        error = nil
        defer { busy = false }
        do {
            let result: ShiftResponse = try await api.request("/api/shifts", role: .conductor, method: "POST", body: ["action": "end"])
            shift = result
            guard !result.sharing else { throw ClientError.invalidResponse }
        } catch is CancellationError {} catch {
            self.error = "Location sharing has stopped on this iPhone, but the service could not confirm the shift has ended. Retry End shift."
        }
    }

    func stopLocation() {
        sharingLocation = false
        fleetLocation.stopShiftTracking()
        locationStatus = "Location sharing is off on this iPhone."
    }

    private func sendLocation(_ location: CLLocation) async {
        guard let api, user?.role == .conductor, sharingLocation, shift?.sharing == true,
              let busID = shift?.busId, !uploadingLocation,
              location.horizontalAccuracy >= 0, location.horizontalAccuracy <= 100,
              abs(location.timestamp.timeIntervalSinceNow) < 30,
              lastSentLocation.map({ Date().timeIntervalSince($0) >= 15 }) ?? true else { return }
        uploadingLocation = true
        lastSentLocation = Date()
        let currentGeneration = generation
        defer { uploadingLocation = false }
        var point: [String: Any] = ["lat": location.coordinate.latitude, "lng": location.coordinate.longitude, "accuracy": location.horizontalAccuracy]
        if location.course >= 0 { point["heading"] = location.course }
        if location.speed >= 0 { point["speed"] = location.speed }
        do {
            let _: SimpleResponse = try await api.request("/api/buses/\(busID)/location", role: .conductor, method: "POST", body: point)
            guard currentGeneration == generation, sharingLocation else { return }
            locationStatus = "Your bus location is being shared during this shift."
        } catch is CancellationError {} catch {
            guard currentGeneration == generation else { return }
            if let clientError = error as? ClientError, case .forbidden = clientError {
                stopLocation()
                locationStatus = "Location sharing stopped because this shift is no longer authorised. Refresh your assignment before starting again."
                return
            }
            locationStatus = "The last position could not be sent. \(friendly(error))"
        }
    }

    func friendly(_ error: Error) -> String {
        if let error = error as? ClientError { return error.localizedDescription }
        if error is URLError { return "Cannot reach Twende. Check your connection and try again." }
        return "This action could not be completed. Try again."
    }
}
