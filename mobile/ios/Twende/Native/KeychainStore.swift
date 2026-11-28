import Foundation
import Security

/// Stores opaque session material in this app's own Keychain namespace.
/// Never store a user's PIN here. Store a revocable server-issued credential.
struct KeychainStore {
    enum StoreError: LocalizedError {
        case emptyKey
        case unexpectedResult
        case securityStatus(OSStatus)

        var errorDescription: String? {
            switch self {
            case .emptyKey:
                return "A session storage key is required."
            case .unexpectedResult:
                return "The saved session could not be read."
            case .securityStatus(let status):
                return (SecCopyErrorMessageString(status, nil) as String?)
                    ?? "Secure session storage failed (\(status))."
            }
        }
    }

    private let service: String

    init(service: String = Bundle.main.bundleIdentifier ?? "Twende.Native.Keychain") {
        self.service = service
    }

    func set(_ data: Data, key: String) throws {
        let query = try baseQuery(key)
        // Fleet may need its session during an explicitly active background shift.
        // This value is device-bound, does not sync to iCloud, and is unavailable
        // after a restart until the device has been unlocked at least once.
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        ]
        let updateStatus = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if updateStatus == errSecSuccess { return }
        guard updateStatus == errSecItemNotFound else {
            throw StoreError.securityStatus(updateStatus)
        }

        var newItem = query
        attributes.forEach { newItem[$0.key] = $0.value }
        let addStatus = SecItemAdd(newItem as CFDictionary, nil)
        if addStatus == errSecDuplicateItem {
            // Another session update may have inserted the item in the meantime.
            let retryStatus = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
            guard retryStatus == errSecSuccess else {
                throw StoreError.securityStatus(retryStatus)
            }
        } else if addStatus != errSecSuccess {
            throw StoreError.securityStatus(addStatus)
        }
    }

    func get(_ key: String) throws -> Data? {
        var query = try baseQuery(key)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw StoreError.securityStatus(status) }
        guard let data = result as? Data else { throw StoreError.unexpectedResult }
        return data
    }

    func delete(_ key: String) throws {
        let status = SecItemDelete(try baseQuery(key) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw StoreError.securityStatus(status)
        }
    }

    private func baseQuery(_ key: String) throws -> [String: Any] {
        guard !key.isEmpty else { throw StoreError.emptyKey }
        return [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
            kSecAttrSynchronizable as String: false
        ]
    }
}
