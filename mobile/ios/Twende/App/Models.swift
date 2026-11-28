import Foundation
import CoreLocation

enum AccountRole: String, Codable, CaseIterable, Identifiable {
    case passenger, conductor, `operator`
    var id: String { rawValue }
    var label: String {
        switch self {
        case .passenger: return "Rider"
        case .conductor: return "Conductor"
        case .operator: return "Operator"
        }
    }
    var cookieName: String {
        switch self {
        case .passenger: return "twende_rider_session"
        case .conductor: return "twende_conductor_session"
        case .operator: return "twende_operator_session"
        }
    }
    static var available: [AccountRole] {
        #if FLEET_APP
        return [.operator, .conductor]
        #else
        return [.passenger]
        #endif
    }
}

struct AppConfiguration {
    let baseURL: URL
    let origin: String
    static var appName: String {
        #if FLEET_APP
        return "Twende Fleet"
        #else
        return "Twende"
        #endif
    }

    static func load() throws -> AppConfiguration {
        guard let value = Bundle.main.object(forInfoDictionaryKey: "TwendeAPIBaseURL") as? String,
              let components = URLComponents(string: value),
              components.scheme?.lowercased() == "https",
              let host = components.host?.lowercased(),
              host.contains("."), !host.hasSuffix(".invalid"), host != "localhost",
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil,
              components.path.isEmpty || components.path == "/",
              let origin = originFor(value), let baseURL = URL(string: origin) else {
            throw ClientError.configuration
        }
        return AppConfiguration(baseURL: baseURL, origin: origin)
    }

    static func originFor(_ value: String) -> String? {
        guard let parts = URLComponents(string: value),
              parts.scheme?.lowercased() == "https", let host = parts.host?.lowercased(),
              parts.user == nil, parts.password == nil else { return nil }
        let port = parts.port.map { $0 == 443 ? "" : ":\($0)" } ?? ""
        return "https://\(host)\(port)"
    }
}

enum ClientError: LocalizedError {
    case configuration, signInRequired, invalidResponse, redirected, secureStorage
    case server(String), forbidden(String)
    var errorDescription: String? {
        switch self {
        case .configuration: return "The secure Twende service address has not been configured for this build."
        case .signInRequired: return "Your session has ended. Sign in again."
        case .invalidResponse: return "Twende returned an unexpected response. Try again."
        case .redirected: return "The service redirected this request. Check the configured service address."
        case .secureStorage: return "Your session could not be stored securely on this iPhone. Please sign in again."
        case .server(let message), .forbidden(let message): return message
        }
    }
}

struct PublicUser: Decodable, Identifiable {
    let id: String
    let name: String
    let shortName: String
    let phone: String
    let role: AccountRole
    let initials: String
    let demo: Bool
}

struct Ride: Decodable, Identifiable {
    let id: String
    let fleetNumber: String
    let route: String
    let amountNgwee: Int
    let status: String
    let createdAt: Double
    let whenLabel: String
    let code: String
    var statusLabel: String {
        switch status { case "verified": return "Completed"; case "void": return "Cancelled"; default: return "Pending" }
    }
}

struct Notice: Decodable, Identifiable {
    let id: String
    let href: String
    let title: String
    let body: String
    let unread: Bool?
    let createdAt: Double?
}

struct FleetBus: Decodable, Identifiable {
    let id: String
    let fleetNumber: String
    let route: String?
}

struct Overview: Decodable {
    let ok: Bool
    let user: PublicUser
    let balanceNgwee: Int?
    let todayRides: Int?
    let todayNgwee: Int?
    let buses: [FleetBus]
    let rides: [Ride]
    let notices: [Notice]
    let paymentMode: String
}

struct SessionResponse: Decodable {
    let ok: Bool
    let user: PublicUser?
    let step: String?
    let message: String?
}

struct SimpleResponse: Decodable { let ok: Bool }
struct NoticesResponse: Decodable { let ok: Bool; let notices: [Notice] }
struct ServerError: Decodable { let message: String?; let error: String? }

struct LiveBus: Decodable, Identifiable {
    let id: String
    let fleet: String
    let route: String?
    let lat: Double
    let lng: Double
    let stale: Bool
    let onShift: Bool
    let simulated: Bool?
    let ownFleet: Bool?
    var coordinate: CLLocationCoordinate2D { .init(latitude: lat, longitude: lng) }
    var hasValidCoordinate: Bool { lat.isFinite && lng.isFinite && abs(lat) <= 90 && abs(lng) <= 180 }
}

struct LiveBusResponse: Decodable { let buses: [LiveBus]; let demo: Bool }
struct ShiftResponse: Decodable {
    let sharing: Bool
    let busId: String?
    let fleet: String?
    let route: String?
    let startedAt: Double?
    let verified: Int?
}

enum BusCode {
    static func validNumber(_ value: String) -> Bool {
        !value.isEmpty && value.count <= 4 && value.utf8.allSatisfy { (48...57).contains($0) }
    }
    static func parse(_ value: String, configuration: AppConfiguration) -> String? {
        guard let parts = URLComponents(string: value),
              parts.scheme?.lowercased() == "https", parts.user == nil, parts.password == nil,
              parts.fragment == nil, let origin = AppConfiguration.originFor(value),
              [configuration.origin, "https://twende-fleet-refresh.richardkalambata495.workers.dev",
               "https://twende-fleet-refresh.vercel.app", "https://twende-zm.vercel.app"].contains(origin),
              ["/pay", "/login", "/home"].contains(parts.path) else { return nil }
        let buses = (parts.queryItems ?? []).filter { $0.name == "bus" }
        guard buses.count == 1, let number = buses.first?.value, validNumber(number) else { return nil }
        return number
    }
}

func kwacha(_ ngwee: Int) -> String {
    String(format: "K%.2f", Double(ngwee) / 100)
}
