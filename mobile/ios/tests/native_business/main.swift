import Foundation

func require(_ condition: @autoclosure () -> Bool, _ message: String) {
    if !condition() { fatalError(message) }
}

func decode<T: Decodable>(_ type: T.Type, _ object: [String: Any]) throws -> T {
    try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: object))
}

for (input, expected) in [("1", 100), ("1.2", 120), ("12.34", 1234), ("100.00", 10_000), (" 5.50 ", 550)] {
    require(FareInput.amountNgwee(input) == expected, "Exact decimal fare parsing failed: \(input)")
    require(FareInput.amountNgwee(FareInput.decimalString(expected)) == expected, "Fare did not round-trip exactly")
}
for invalid in ["", "0", "0.99", "100.01", "-1", "+5", "1e1", "1.", ".50", "1.001", "5,00", "١٠", "１２", "1 0", "9999999999999999999"] {
    require(FareInput.amountNgwee(invalid) == nil, "An invalid fare was accepted: \(invalid)")
}
require(FareInput.ticketCode(" ab23 ") == "AB23", "Ticket normalization failed")
for invalid in ["ABC", "ABCDE", "AB0O", "A1IL", "ＡB23", "AB 2"] {
    require(FareInput.ticketCode(invalid) == nil, "An invalid ticket code was accepted")
}

func capability(mode: String, available: Bool, verify: Bool, ready: Bool) throws -> PaymentCapability {
    try decode(PaymentCapability.self, ["mode": mode, "available": available, "canVerifyTickets": verify,
        "liveProviderReady": ready, "reasonCode": NSNull(), "message": "Capability under test"])
}
let live = try capability(mode: "live", available: true, verify: true, ready: true)
require(live.canPayLiveFare && live.canVerifyLiveTicket, "Complete live capabilities were not decoded")
for mode in ["unavailable", "simulated", "", "unknown"] {
    let value = try capability(mode: mode, available: true, verify: true, ready: true)
    require(!value.canPayLiveFare && !value.canVerifyLiveTicket, "A non-live mode enabled real-money actions")
}
let unready = try capability(mode: "live", available: true, verify: true, ready: false)
require(!unready.canPayLiveFare && !unready.canVerifyLiveTicket, "An unready provider enabled money actions")
let disabled = try capability(mode: "live", available: false, verify: false, ready: true)
require(!disabled.canPayLiveFare && !disabled.canVerifyLiveTicket, "Server-disabled actions became enabled")
require(!PaymentCapability.unavailable.canPayLiveFare && !PaymentCapability.unavailable.canVerifyLiveTicket,
        "Missing capability fallback is not fail-closed")

func receipt(status: String, funding: Bool?) throws -> FareReceipt {
    var object: [String: Any] = ["id": "ride-owned", "code": "AB23", "fleetNumber": "42", "route": NSNull(),
        "amountNgwee": 550, "status": status, "createdAt": 1_798_560_000_000.0,
        "verifiedAt": NSNull(), "balanceNgwee": 1000]
    if let funding { object["fundingVerified"] = funding }
    return try decode(FareReceipt.self, object)
}
for status in ["pending", "verified", "void"] {
    for funding in [false, nil] as [Bool?] {
        let record = try receipt(status: status, funding: funding)
        require(!record.hasVerifiedFunding && !record.canPresentBoardingCode(payment: live),
                "An unfunded historical record became a boarding ticket")
    }
}
let historicalVerified = try receipt(status: "verified", funding: true)
require(historicalVerified.statusLabel == "Marked verified", "History labels imply settled funds")
let funded = try receipt(status: "pending", funding: true)
require(funded.canPresentBoardingCode(payment: live), "Live, funded pending ticket was not eligible")
require(!funded.canPresentBoardingCode(payment: .unavailable), "Ticket appeared when live verification is unavailable")
let cancelled = try receipt(status: "void", funding: true)
require(!cancelled.canPresentBoardingCode(payment: live), "Cancelled record became usable")

let original = FareIntent(userID: "rider-one", fleetNumber: "42", amountNgwee: 550)
let restored = try JSONDecoder().decode(FareIntent.self, from: JSONEncoder().encode(original))
require(original == restored && original.requestID == restored.requestID, "Restart/retry changed the payment identity")
require(restored.isValid(for: "rider-one") && !restored.isValid(for: "rider-two"), "Pending fare crossed account boundaries")
require(restored.body["requestId"] as? String == original.requestID && restored.body["fare"] as? String == "5.50",
        "A retry changed the payment request body")
for (key, value) in [("requestID", "not-a-uuid"), ("fleetNumber", "12abc"), ("userID", "")] {
    var malformed = try JSONSerialization.jsonObject(with: JSONEncoder().encode(original)) as! [String: Any]
    malformed[key] = value
    let invalid = try decode(FareIntent.self, malformed)
    require(!invalid.isValid(for: "rider-one"), "Corrupt pending fare was accepted")
}

let assignments = try decode(AssignmentsResponse.self, ["ok": true,
    "buses": [["id": "bus-owned", "fleetNumber": "42", "route": NSNull(), "status": "active",
               "conductorId": NSNull(), "conductorName": NSNull()]],
    "conductors": [["id": "conductor-owned", "shortName": "Review conductor", "busFleet": NSNull()]]])
require(assignments.buses.first?.conductorId == nil && assignments.conductors.first?.busFleet == nil,
        "Unassigned bus/conductor response did not decode")
let coded = try decode(ServerError.self, ["ok": false, "code": "LIVE_PAYMENTS_NOT_CONFIGURED", "message": "Unavailable"])
require(coded.code == "LIVE_PAYMENTS_NOT_CONFIGURED", "Definitive unavailable response code was lost")
print("Native business safety checks passed.")
