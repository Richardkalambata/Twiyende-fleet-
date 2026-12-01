import Foundation

private final class RedirectGuard: NSObject, URLSessionTaskDelegate {
    // API requests must hit their exact configured origin. No redirect is needed
    // by the API contract, so reject even same-origin redirects.
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

private struct SavedCookie: Codable {
    let name: String
    let value: String
    let expires: Date
}

private struct SavedSession: Codable {
    let origin: String
    let role: AccountRole
    let cookie: SavedCookie
}

@MainActor
final class APIClient {
    let configuration: AppConfiguration
    var onUnauthorized: ((AccountRole) -> Void)?
    private let secureStore = KeychainStore()
    private let redirectGuard = RedirectGuard()
    private let session: URLSession
    private var cookies: [AccountRole: [String: SavedCookie]] = [:]
    private var generations: [AccountRole: Int] = [:]
    private let challengeCookie = "twende_operator_verification"

    init(configuration: AppConfiguration) {
        self.configuration = configuration
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieAcceptPolicy = .never
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.urlCredentialStorage = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 45
        self.session = URLSession(configuration: config, delegate: redirectGuard, delegateQueue: nil)
    }

    private func storageKey(_ role: AccountRole) -> String {
        "mobile.v1.\(configuration.origin).\(role.rawValue)"
    }

    func restore(_ role: AccountRole) throws -> Bool {
        guard AccountRole.available.contains(role), let data = try secureStore.get(storageKey(role)) else { return false }
        guard let saved = try? JSONDecoder().decode(SavedSession.self, from: data),
              saved.origin == configuration.origin, saved.role == role,
              saved.cookie.name == role.cookieName,
              saved.cookie.expires > Date(), saved.cookie.expires <= Date().addingTimeInterval(31 * 86400),
              isToken(saved.cookie.value) else {
            try clearSession(role)
            return false
        }
        cookies[role] = [role.cookieName: saved.cookie]
        return true
    }

    func clearSession(_ role: AccountRole) throws {
        generations[role, default: 0] += 1
        cookies[role] = [:]
        try secureStore.delete(storageKey(role))
    }

    private func isToken(_ value: String) -> Bool {
        value.count == 64 && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    private func ingestCookies(_ response: HTTPURLResponse, role: AccountRole) throws {
        guard let url = response.url, AppConfiguration.originFor(url.absoluteString) == configuration.origin else {
            throw ClientError.invalidResponse
        }
        var headers: [String: String] = [:]
        for (key, value) in response.allHeaderFields {
            if let key = key as? String { headers[key] = String(describing: value) }
        }
        for cookie in HTTPCookie.cookies(withResponseHeaderFields: headers, for: url) {
            let allowed = cookie.name == role.cookieName || (role == .operator && cookie.name == challengeCookie)
            guard allowed, cookie.domain.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".")) == configuration.baseURL.host?.lowercased(),
                  cookie.path == "/" else { continue }
            if cookie.value.isEmpty || (cookie.expiresDate.map { $0 <= Date() } ?? false) {
                cookies[role, default: [:]].removeValue(forKey: cookie.name)
                if cookie.name == role.cookieName { try secureStore.delete(storageKey(role)) }
                continue
            }
            guard cookie.isSecure, cookie.isHTTPOnly, isToken(cookie.value) else { continue }
            let maxAgeValue = cookie.properties?[.maximumAge].map { String(describing: $0) }
            let maxAge = maxAgeValue.flatMap(TimeInterval.init)
            let expiration = cookie.expiresDate ?? maxAge.map { Date().addingTimeInterval($0) }
            // A session without explicit expiry is used only in memory.
            let limit: TimeInterval = cookie.name == challengeCookie ? 300 : 30 * 86400
            let boundedExpiry = min(expiration ?? Date().addingTimeInterval(limit), Date().addingTimeInterval(limit))
            guard boundedExpiry > Date() else { continue }
            let savedCookie = SavedCookie(name: cookie.name, value: cookie.value, expires: boundedExpiry)
            cookies[role, default: [:]][cookie.name] = savedCookie
            if cookie.name == role.cookieName, expiration != nil {
                let record = SavedSession(origin: configuration.origin, role: role, cookie: savedCookie)
                try secureStore.set(JSONEncoder().encode(record), key: storageKey(role))
            }
        }
    }

    func request<T: Decodable>(_ path: String, role: AccountRole, method: String = "GET",
                               query: [URLQueryItem] = [], body: [String: Any]? = nil) async throws -> T {
        guard AccountRole.available.contains(role), path.hasPrefix("/api/"), !path.contains(".."),
              var parts = URLComponents(url: configuration.baseURL, resolvingAgainstBaseURL: false) else {
            throw ClientError.configuration
        }
        parts.path = path
        parts.queryItems = query.isEmpty ? nil : query
        guard let url = parts.url, AppConfiguration.originFor(url.absoluteString) == configuration.origin else { throw ClientError.configuration }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        request.setValue(configuration.origin, forHTTPHeaderField: "Origin")
        if let body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let permitted = cookies[role, default: [:]].values.filter {
            $0.expires > Date() && ($0.name == role.cookieName || (role == .operator && $0.name == challengeCookie))
        }
        if !permitted.isEmpty { request.setValue(permitted.map { "\($0.name)=\($0.value)" }.joined(separator: "; "), forHTTPHeaderField: "Cookie") }
        let generation = generations[role, default: 0]
        let transportResult: (Data, URLResponse)
        do { transportResult = try await session.data(for: request) }
        catch {
            // An old request can fail after sign-out or a new role session.
            // Suppress that stale failure just as we suppress stale successes.
            guard !Task.isCancelled, generation == generations[role, default: 0] else { throw CancellationError() }
            throw error
        }
        guard !Task.isCancelled, generation == generations[role, default: 0] else { throw CancellationError() }
        let (data, response) = transportResult
        guard let http = response as? HTTPURLResponse,
              http.url.map({ AppConfiguration.originFor($0.absoluteString) == configuration.origin }) == true else { throw ClientError.invalidResponse }
        guard !(300...399).contains(http.statusCode) else { throw ClientError.redirected }
        if http.statusCode == 401 {
            do { try clearSession(role) }
            catch {
                onUnauthorized?(role)
                throw ClientError.secureStorage
            }
            onUnauthorized?(role)
            if path == "/api/mobile/v1/session", method == "POST" {
                let server = try? JSONDecoder().decode(ServerError.self, from: data)
                throw ClientError.server(server?.message ?? "Sign-in could not be verified. Please restart sign-in.")
            }
            throw ClientError.signInRequired
        }
        guard (200...299).contains(http.statusCode) else {
            let server = try? JSONDecoder().decode(ServerError.self, from: data)
            let message = server?.message ?? server?.error ?? "The request could not be completed. Try again."
            if http.statusCode == 403 { throw ClientError.forbidden(message) }
            if let code = server?.code { throw ClientError.codedServer(code, message) }
            throw ClientError.server(message)
        }
        guard data.count <= 2_000_000 else { throw ClientError.invalidResponse }
        do { try ingestCookies(http, role: role) }
        catch {
            try? clearSession(role)
            onUnauthorized?(role)
            throw ClientError.secureStorage
        }
        do { return try JSONDecoder().decode(T.self, from: data) }
        catch { throw ClientError.invalidResponse }
    }

    func roleQuery(_ role: AccountRole) -> [URLQueryItem] { [.init(name: "role", value: role.rawValue)] }
}
