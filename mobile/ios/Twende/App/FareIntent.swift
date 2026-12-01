import Foundation

enum FareInput {
    static func amountNgwee(_ value: String) -> Int? {
        let text = value.trimmingCharacters(in: .whitespacesAndNewlines)
        let pieces = text.split(separator: ".", omittingEmptySubsequences: false)
        guard (1...2).contains(pieces.count), !pieces[0].isEmpty,
              pieces[0].count <= 3,
              pieces[0].utf8.allSatisfy({ (48...57).contains($0) }),
              let whole = Int(pieces[0]) else { return nil }
        var fraction = 0
        if pieces.count == 2 {
            guard (1...2).contains(pieces[1].count),
                  pieces[1].utf8.allSatisfy({ (48...57).contains($0) }),
                  let parsed = Int(pieces[1]) else { return nil }
            fraction = pieces[1].count == 1 ? parsed * 10 : parsed
        }
        let amount = whole * 100 + fraction
        return (100...10_000).contains(amount) ? amount : nil
    }

    static func decimalString(_ ngwee: Int) -> String {
        String(format: "%d.%02d", ngwee / 100, ngwee % 100)
    }

    static func ticketCode(_ value: String) -> String? {
        let code = value.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        let alphabet = Set("ABCDEFGHJKMNPQRSTUVWXYZ23456789".utf8)
        guard code.utf8.count == 4, code.utf8.allSatisfy({ alphabet.contains($0) }) else { return nil }
        return code
    }
}

struct FareIntent: Codable, Equatable {
    let userID: String
    let requestID: String
    let fleetNumber: String
    let amountNgwee: Int
    let createdAt: Double

    init(userID: String, fleetNumber: String, amountNgwee: Int) {
        self.userID = userID
        self.requestID = UUID().uuidString.lowercased()
        self.fleetNumber = fleetNumber
        self.amountNgwee = amountNgwee
        self.createdAt = Date().timeIntervalSince1970 * 1000
    }

    func isValid(for userID: String) -> Bool {
        self.userID == userID && !userID.isEmpty && UUID(uuidString: requestID) != nil
            && !fleetNumber.isEmpty && fleetNumber.count <= 4
            && fleetNumber.utf8.allSatisfy({ (48...57).contains($0) })
            && (100...10_000).contains(amountNgwee) && createdAt.isFinite && createdAt > 0
    }

    var body: [String: Any] {
        ["fleetNumber": fleetNumber, "fare": FareInput.decimalString(amountNgwee), "requestId": requestID]
    }
}

final class FareIntentStore {
    private let store = KeychainStore()

    private func key(origin: String, userID: String) -> String {
        "pending-fare.v1.\(origin).\(userID)"
    }

    func load(origin: String, userID: String) throws -> FareIntent? {
        guard let data = try store.get(key(origin: origin, userID: userID)) else { return nil }
        guard let intent = try? JSONDecoder().decode(FareIntent.self, from: data), intent.isValid(for: userID) else {
            // Never silently discard a damaged unfinished-payment record and
            // issue a new request ID: the original charge outcome may be unknown.
            throw ClientError.pendingFareStorage
        }
        return intent
    }

    func save(_ intent: FareIntent, origin: String) throws {
        guard intent.isValid(for: intent.userID) else { throw ClientError.invalidResponse }
        try store.set(JSONEncoder().encode(intent), key: key(origin: origin, userID: intent.userID))
    }

    func clear(origin: String, userID: String) throws {
        try store.delete(key(origin: origin, userID: userID))
    }
}
