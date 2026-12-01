import Foundation

@MainActor
extension AppModel {
    var paymentCapability: PaymentCapability { overview?.payment ?? .unavailable }

    func restorePendingFare(for currentUser: PublicUser) {
        pendingFare = nil
        pendingFareRecoveryBlocked = false
        guard currentUser.role == .passenger, let configuration else { return }
        do {
            pendingFare = try fareIntentStore.load(origin: configuration.origin, userID: currentUser.id)
        } catch {
            pendingFareRecoveryBlocked = true
        }
    }

    private func businessContext(_ expectedRole: AccountRole) throws -> (APIClient, String, Int) {
        guard role == expectedRole, let user, user.role == expectedRole, let api else {
            throw ClientError.signInRequired
        }
        return (api, user.id, sessionRevision)
    }

    private func checkContext(_ userID: String, _ revision: Int, role expectedRole: AccountRole) throws {
        guard sessionRevision == revision, user?.id == userID, role == expectedRole else {
            throw CancellationError()
        }
    }

    func loadFareQuote(fleetNumber: String) async throws -> FareQuoteResponse {
        guard BusCode.validNumber(fleetNumber) else { throw ClientError.server("Enter a valid bus number.") }
        let (api, userID, revision) = try businessContext(.passenger)
        let response: FareQuoteResponse = try await api.request("/api/mobile/v1/fares", role: .passenger,
            query: [.init(name: "fleetNumber", value: fleetNumber)])
        try checkContext(userID, revision, role: .passenger)
        guard response.ok, response.bus.fleetNumber == fleetNumber, response.bus.status == "active",
              response.balanceNgwee >= 0 else { throw ClientError.invalidResponse }
        return response
    }

    func loadFareReceipt(rideID: String) async throws -> FareReceiptResponse {
        let (api, userID, revision) = try businessContext(.passenger)
        let response: FareReceiptResponse = try await api.request("/api/mobile/v1/fares", role: .passenger,
            query: [.init(name: "rideId", value: rideID)])
        try checkContext(userID, revision, role: .passenger)
        guard response.ok, response.receipt.id == rideID else { throw ClientError.invalidResponse }
        return response
    }

    func recoverPendingFare() async throws -> FareReceiptResponse {
        let (api, userID, revision) = try businessContext(.passenger)
        guard !busy, let intent = pendingFare, intent.isValid(for: userID) else {
            throw ClientError.server("There is no unfinished fare to check.")
        }
        busy = true
        defer { busy = false }
        let response: FareReceiptResponse = try await api.request("/api/mobile/v1/fares", role: .passenger,
            query: [.init(name: "requestId", value: intent.requestID)])
        try checkContext(userID, revision, role: .passenger)
        try checkReceipt(response, intent: intent)
        if response.receipt.hasVerifiedFunding { try clearPendingFare(intent) }
        // An absent receipt, timeout or untrusted historical record does not
        // prove an earlier request cannot still commit. Keep the same ID.
        return response
    }

    func submitFare(_ intent: FareIntent, payment: PaymentCapability) async throws -> FareReceiptResponse {
        let (api, userID, revision) = try businessContext(.passenger)
        guard !busy else { throw ClientError.server("Wait for the current action to finish.") }
        guard payment.canPayLiveFare else { throw ClientError.server(payment.message) }
        guard !pendingFareRecoveryBlocked, let configuration else { throw ClientError.pendingFareStorage }
        guard intent.isValid(for: userID) else { throw ClientError.invalidResponse }
        if let pendingFare, pendingFare != intent {
            throw ClientError.server("Check the unfinished fare before starting another payment.")
        }
        do {
            // Persist before the first POST, then reuse this exact request ID
            // on every retry, including after navigation or an app restart.
            try fareIntentStore.save(intent, origin: configuration.origin)
            pendingFare = intent
        } catch {
            pendingFareRecoveryBlocked = true
            throw ClientError.pendingFareStorage
        }
        busy = true
        defer { busy = false }
        let result: FarePaymentResponse
        do {
            result = try await api.request("/api/mobile/v1/fares", role: .passenger,
                method: "POST", body: intent.body)
        } catch {
            try checkContext(userID, revision, role: .passenger)
            // Even a pre-mutation failure on this retry says nothing about an
            // earlier ambiguous attempt. Preserve the ID until a receipt with
            // trusted funding confirms the request's outcome.
            throw error
        }
        try checkContext(userID, revision, role: .passenger)
        guard result.ok, !result.rideId.isEmpty else { throw ClientError.invalidResponse }
        let receipt = try await loadFareReceipt(rideID: result.rideId)
        try checkContext(userID, revision, role: .passenger)
        try checkReceipt(receipt, intent: intent)
        guard receipt.receipt.hasVerifiedFunding else {
            throw ClientError.server("Twende has not confirmed live funding for this fare. Keep this request and check its status before trying another payment.")
        }
        try clearPendingFare(intent)
        await reload()
        try checkContext(userID, revision, role: .passenger)
        return receipt
    }

    private func checkReceipt(_ response: FareReceiptResponse, intent: FareIntent) throws {
        guard response.ok, response.receipt.fleetNumber == intent.fleetNumber,
              response.receipt.amountNgwee == intent.amountNgwee else { throw ClientError.invalidResponse }
    }

    private func clearPendingFare(_ intent: FareIntent) throws {
        guard pendingFare == intent, let configuration else { throw ClientError.invalidResponse }
        do {
            try fareIntentStore.clear(origin: configuration.origin, userID: intent.userID)
            pendingFare = nil
            pendingFareRecoveryBlocked = false
        } catch {
            pendingFareRecoveryBlocked = true
            throw ClientError.pendingFareStorage
        }
    }

    func loadAssignments() async throws -> AssignmentsResponse {
        let (api, userID, revision) = try businessContext(.operator)
        let response: AssignmentsResponse = try await api.request("/api/mobile/v1/assignments", role: .operator)
        try checkContext(userID, revision, role: .operator)
        guard response.ok else { throw ClientError.invalidResponse }
        return response
    }

    func saveAssignment(busID: String, conductorID: String?) async throws {
        let (api, userID, revision) = try businessContext(.operator)
        guard !busy else { throw ClientError.server("Wait for the current action to finish.") }
        busy = true
        defer { busy = false }
        let response: SimpleResponse = try await api.request("/api/mobile/v1/assignments", role: .operator,
            method: "PATCH", body: ["busId": busID, "conductorId": conductorID.map { $0 as Any } ?? NSNull()])
        try checkContext(userID, revision, role: .operator)
        guard response.ok else { throw ClientError.invalidResponse }
        await reload()
        try checkContext(userID, revision, role: .operator)
    }

    func verifyTicket(code: String, payment: PaymentCapability) async throws -> TicketVerificationResponse {
        let (api, userID, revision) = try businessContext(.conductor)
        guard !busy else { throw ClientError.server("Wait for the current action to finish.") }
        guard payment.canVerifyLiveTicket else { throw ClientError.server(payment.message) }
        guard let code = FareInput.ticketCode(code), shift?.sharing == true, let fleet = shift?.fleet else {
            throw ClientError.server("Start a shift on your assigned bus and enter the four-character ticket code.")
        }
        busy = true
        defer { busy = false }
        let response: TicketVerificationResponse = try await api.request("/api/mobile/v1/tickets/verify", role: .conductor,
            method: "POST", body: ["code": code])
        try checkContext(userID, revision, role: .conductor)
        guard response.ok, response.fundingVerified == true, response.code == code,
              response.fleetNumber == fleet else { throw ClientError.invalidResponse }
        await reload()
        try checkContext(userID, revision, role: .conductor)
        return response
    }
}
