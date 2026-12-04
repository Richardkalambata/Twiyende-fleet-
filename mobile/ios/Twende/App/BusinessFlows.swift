import SwiftUI

struct FarePaymentView: View {
    @EnvironmentObject private var model: AppModel
    let fleetNumber: String
    @State private var quote: FareQuoteResponse?
    @State private var amount = ""
    @State private var loading = false
    @State private var message: String?
    @State private var receipt: FareReceiptResponse?
    @State private var candidate: FareIntent?
    @State private var confirming = false

    private var existingIntent: FareIntent? {
        model.pendingFare.flatMap { $0.fleetNumber == fleetNumber ? $0 : nil }
    }
    private var amountNgwee: Int? { existingIntent?.amountNgwee ?? FareInput.amountNgwee(amount) }
    private var canSubmit: Bool {
        guard let quote, quote.payment.canPayLiveFare, let amountNgwee,
              !model.busy, !loading, !model.pendingFareRecoveryBlocked,
              model.pendingFare == nil || existingIntent != nil else { return false }
        // Retrying an existing intent must use its original amount, even if a
        // route price changed while its outcome was unknown. The API decides.
        if existingIntent != nil { return true }
        return amountNgwee <= quote.balanceNgwee
            && (quote.bus.fareNgwee.isEmpty || quote.bus.fareNgwee.contains(amountNgwee))
    }

    var body: some View {
        Form {
            if loading && quote == nil { Section { ProgressView("Looking up this bus…") } }
            if let quote {
                Section("Bus and route") {
                    LabeledContent("Bus", value: quote.bus.fleetNumber)
                    LabeledContent("Route", value: quote.bus.route ?? "Not specified")
                    Text("Check the bus number and fare before confirming.").font(.footnote).foregroundStyle(.secondary)
                }
                Section("Fare") {
                    if let intent = existingIntent {
                        LabeledContent("Original fare", value: kwacha(intent.amountNgwee))
                    } else if !quote.bus.fareNgwee.isEmpty {
                        Picker("Fare", selection: $amount) {
                            ForEach(quote.bus.fareNgwee, id: \.self) { fare in
                                Text(kwacha(fare)).tag(FareInput.decimalString(fare))
                            }
                        }
                        .disabled(model.pendingFare != nil || model.busy)
                    } else {
                        TextField("Fare in kwacha", text: $amount).keyboardType(.decimalPad)
                            .disabled(model.pendingFare != nil || model.busy)
                        Text("Enter a fare from K1.00 to K100.00.").font(.footnote).foregroundStyle(.secondary)
                    }
                    LabeledContent(quote.payment.canPayLiveFare ? "Wallet balance" : "Recorded balance", value: kwacha(quote.balanceNgwee))
                    if !quote.payment.canPayLiveFare {
                        Label("Payments unavailable", systemImage: "info.circle")
                        Text(quote.payment.message).font(.footnote).foregroundStyle(.secondary)
                        Text("Recorded balances and journey history do not confirm live funding.")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    Button(existingIntent == nil ? "Review payment" : "Review retry of the same payment") {
                        guard let user = model.user, let amountNgwee else { return }
                        candidate = existingIntent ?? FareIntent(userID: user.id, fleetNumber: fleetNumber, amountNgwee: amountNgwee)
                        confirming = true
                    }
                    .disabled(!canSubmit)
                    if quote.payment.canPayLiveFare, existingIntent == nil, let amountNgwee, amountNgwee > quote.balanceNgwee {
                        Text("Your wallet balance is too low for this fare. Top-ups are not yet available in this iOS build.")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
            if model.pendingFareRecoveryBlocked {
                Section { Text(ClientError.pendingFareStorage.localizedDescription).font(.footnote) }
            }
            if let pending = model.pendingFare {
                Section("Unfinished fare") {
                    Text("Bus \(pending.fleetNumber) · \(kwacha(pending.amountNgwee))").font(.headline)
                    Text("Check this request before starting another payment. A missing receipt or connection error does not confirm that a payment failed. Retries keep the same request reference.")
                        .font(.footnote).foregroundStyle(.secondary)
                    if existingIntent != nil {
                        Button("Check payment status") { Task { await checkStatus() } }.disabled(model.busy)
                    } else {
                        NavigationLink("Review unfinished fare") { FarePaymentView(fleetNumber: pending.fleetNumber) }
                    }
                }
            }
            if let message { Section { Text(message).font(.footnote) } }
            if let receipt { FareReceiptDetails(response: receipt) }
            Section {
                Button("Refresh bus and fare") { Task { await load() } }.disabled(loading || model.busy)
            }
        }
        .navigationTitle("Review fare")
        .twendePage()
        .navigationBarTitleDisplayMode(.inline)
        .task(id: fleetNumber) { await load() }
        .confirmationDialog("Confirm this fare", isPresented: $confirming, titleVisibility: .visible) {
            if let candidate {
                Button("Pay \(kwacha(candidate.amountNgwee)) for bus \(candidate.fleetNumber)") {
                    Task { await pay(candidate) }
                }
            }
            Button("Cancel", role: .cancel) { candidate = nil }
        } message: {
            Text(existingIntent == nil
                ? "Confirming sends a payment request for this bus and amount."
                : "This retries the original request, using the same bus, fare and request reference.")
        }
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let response = try await model.loadFareQuote(fleetNumber: fleetNumber)
            quote = response
            if amount.isEmpty {
                let initial = response.bus.fareNgwee.contains(response.bus.defaultFareNgwee)
                    ? response.bus.defaultFareNgwee : response.bus.fareNgwee.first ?? response.bus.defaultFareNgwee
                amount = FareInput.decimalString(initial)
            }
        } catch is CancellationError {} catch { message = model.friendly(error) }
    }

    private func checkStatus() async {
        message = nil
        do {
            receipt = try await model.recoverPendingFare()
        } catch is CancellationError {} catch {
            if (error as? ClientError)?.serverCode == "RECEIPT_NOT_FOUND" {
                message = "No receipt is available yet. The request is still saved. This does not confirm that the earlier payment failed."
            } else { message = model.friendly(error) }
        }
    }

    private func pay(_ intent: FareIntent) async {
        guard let quote else { return }
        message = nil
        do {
            receipt = try await model.submitFare(intent, payment: quote.payment)
            await load()
        } catch is CancellationError {} catch {
            message = model.friendly(error)
            if model.pendingFare != nil {
                message = (message ?? "") + " Your request is saved. Check its status before starting another fare."
            }
        }
        candidate = nil
    }
}

struct FareReceiptView: View {
    @EnvironmentObject private var model: AppModel
    let rideID: String
    @State private var response: FareReceiptResponse?
    @State private var message: String?
    @State private var loading = false

    var body: some View {
        Form {
            if loading && response == nil { Section { ProgressView("Loading journey record…") } }
            if let response { FareReceiptDetails(response: response) }
            if let message { Section { Text(message).font(.footnote) } }
            Section { Button("Refresh record") { Task { await load() } }.disabled(loading) }
        }
        .navigationTitle("Journey record")
        .twendePage()
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        message = nil
        defer { loading = false }
        do { response = try await model.loadFareReceipt(rideID: rideID) }
        catch is CancellationError {} catch { message = model.friendly(error) }
    }
}

struct FareReceiptDetails: View {
    let response: FareReceiptResponse
    var body: some View {
        Section("Journey record") {
            LabeledContent("Bus", value: response.receipt.fleetNumber)
            LabeledContent("Route", value: response.receipt.route ?? "Not specified")
            LabeledContent("Amount", value: kwacha(response.receipt.amountNgwee))
            LabeledContent("Recorded status") {
                TwendeBadge(response.receipt.statusLabel, tone: .init(rideStatus: response.receipt.status))
            }
            LabeledContent("Created", value: Date(timeIntervalSince1970: response.receipt.createdAt / 1000).formatted(date: .abbreviated, time: .shortened))
            if response.receipt.canPresentBoardingCode(payment: response.payment) {
                Text(response.receipt.code).font(.largeTitle.monospaced().bold())
                    .accessibilityLabel("Boarding code \(response.receipt.code)")
                Text("Show this code to the conductor for verification.").font(.footnote)
            } else if !response.receipt.hasVerifiedFunding {
                Label("Live payment unconfirmed", systemImage: "info.circle")
                Text("This historical record does not have verified live funding and is not a boarding ticket.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else if !response.payment.canVerifyLiveTicket {
                Text("Ticket verification is currently unavailable.").font(.footnote).foregroundStyle(.secondary)
            }
        }
    }
}

struct AssignmentsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var response: AssignmentsResponse?
    @State private var loading = false
    @State private var message: String?

    var body: some View {
        List {
            if let response {
                Section("Your buses") {
                    if response.buses.isEmpty { Text("No buses are registered to this operator account.").foregroundStyle(.secondary) }
                    ForEach(response.buses) { bus in
                        NavigationLink {
                            AssignmentEditor(bus: bus, conductors: response.conductors) {
                                Task { await load() }
                            }
                        } label: {
                            VStack(alignment: .leading, spacing: 5) {
                                Text("Bus \(bus.fleetNumber)").font(.headline)
                                if let route = bus.route { Text(route).font(.subheadline) }
                                TwendeBadge(bus.conductorName ?? "Unassigned", tone: bus.conductorName == nil ? .neutral : .green)
                            }
                        }
                        .disabled(model.busy)
                    }
                }
                Section {
                    Text("Choose a bus to assign or remove one of your conductors. Changing an assignment ends any affected active shifts.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            if loading && response == nil { ProgressView("Loading bus assignments…") }
            if let message { Section { Text(message).font(.footnote) } }
        }
        .navigationTitle("Bus assignments")
        .twendePage()
        .task { await load() }
        .refreshable { await load() }
        .toolbar { Button("Refresh") { Task { await load() } }.disabled(loading || model.busy) }
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        message = nil
        defer { loading = false }
        do { response = try await model.loadAssignments() }
        catch is CancellationError {} catch { message = model.friendly(error) }
    }
}

struct AssignmentEditor: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let bus: AssignmentBus
    let conductors: [AssignmentConductor]
    let onSaved: () -> Void
    @State private var selected: String
    @State private var confirming = false
    @State private var message: String?

    init(bus: AssignmentBus, conductors: [AssignmentConductor], onSaved: @escaping () -> Void) {
        self.bus = bus
        self.conductors = conductors
        self.onSaved = onSaved
        _selected = State(initialValue: bus.conductorId ?? "")
    }

    private var selectedConductor: AssignmentConductor? { conductors.first { $0.id == selected } }
    var body: some View {
        Form {
            Section("Bus \(bus.fleetNumber)") {
                LabeledContent("Route", value: bus.route ?? "Not specified")
                LabeledContent("Current conductor", value: bus.conductorName ?? "Unassigned")
                Picker("Assign conductor", selection: $selected) {
                    Text("Unassigned").tag("")
                    ForEach(conductors) { conductor in
                        Text(conductor.shortName + (conductor.busFleet.map { " · Bus \($0)" } ?? ""))
                            .tag(conductor.id)
                    }
                    if let id = bus.conductorId, !conductors.contains(where: { $0.id == id }) {
                        Text(bus.conductorName ?? "Current conductor unavailable").tag(id)
                    }
                }
                .disabled(model.busy)
            }
            Section {
                if let oldBus = selectedConductor?.busFleet, oldBus != bus.fleetNumber {
                    Text("This conductor is currently assigned to bus \(oldBus). Saving moves the conductor to bus \(bus.fleetNumber).")
                        .font(.footnote)
                }
                Text("Affected active shifts will end. The conductor must start a new shift on the assigned bus.")
                    .font(.footnote).foregroundStyle(.secondary)
                Button("Review assignment") { confirming = true }
                    .disabled(model.busy || selected == (bus.conductorId ?? ""))
            }
            if let message { Section { Text(message).font(.footnote) } }
        }
        .navigationTitle("Assign conductor")
        .twendePage()
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("Save this assignment?", isPresented: $confirming, titleVisibility: .visible) {
            Button(selected.isEmpty ? "Remove assignment" : "Assign \(selectedConductor?.shortName ?? "conductor")") {
                Task { await save() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Bus \(bus.fleetNumber) will be \(selected.isEmpty ? "unassigned" : "assigned to \(selectedConductor?.shortName ?? "this conductor")"). Affected active shifts will end.")
        }
    }

    private func save() async {
        message = nil
        do {
            try await model.saveAssignment(busID: bus.id, conductorID: selected.isEmpty ? nil : selected)
            onSaved()
            dismiss()
        } catch is CancellationError {} catch { message = model.friendly(error) }
    }
}

struct VerifyTicketView: View {
    @EnvironmentObject private var model: AppModel
    @State private var code = ""
    @State private var confirming = false
    @State private var confirmedCode: String?
    @State private var message: String?
    @State private var result: TicketVerificationResponse?

    var body: some View {
        Form {
            Section("Assigned shift") {
                if model.shift?.sharing == true {
                    LabeledContent("Bus", value: model.shift?.fleet ?? "Not specified")
                    TwendeBadge("Shift active", tone: .green)
                } else {
                    Text("Start a shift from Home before verifying a rider's ticket.")
                }
            }
            Section("Ticket code") {
                TextField("Four-character code", text: $code)
                    .textInputAutocapitalization(.characters).autocorrectionDisabled()
                    .onChange(of: code) { _, _ in result = nil }
                    .disabled(model.busy)
                if !model.paymentCapability.canVerifyLiveTicket {
                    TwendeBadge("Ticket verification unavailable", tone: .amber)
                    Text(model.paymentCapability.message).font(.footnote).foregroundStyle(.secondary)
                    Text("A saved code does not confirm a live payment. Only tickets with verified funding can be accepted.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Button("Review ticket") {
                    confirmedCode = FareInput.ticketCode(code)
                    confirming = confirmedCode != nil
                }
                .disabled(model.busy || model.shift?.sharing != true || FareInput.ticketCode(code) == nil
                    || !model.paymentCapability.canVerifyLiveTicket)
            }
            if let result {
                Section("Verified ticket") {
                    TwendeBadge("Payment funding verified", tone: .green)
                    LabeledContent("Rider", value: result.passenger)
                    LabeledContent("Bus", value: result.fleetNumber)
                    LabeledContent("Fare", value: kwacha(result.amountNgwee))
                }
            }
            if let message { Section { Text(message).font(.footnote) } }
            Section { Button("Refresh account and shift") { Task { await model.reload() } }.disabled(model.busy) }
        }
        .navigationTitle("Verify ticket")
        .twendePage()
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("Verify this ticket?", isPresented: $confirming, titleVisibility: .visible) {
            Button("Verify \(confirmedCode ?? "")") { Task { await verify() } }
            Button("Cancel", role: .cancel) { confirmedCode = nil }
        } message: {
            Text("Accept ticket \(confirmedCode ?? "") for bus \(model.shift?.fleet ?? "").")
        }
    }

    private func verify() async {
        guard let confirmedCode else { return }
        message = nil
        result = nil
        do { result = try await model.verifyTicket(code: confirmedCode, payment: model.paymentCapability) }
        catch is CancellationError {} catch { message = model.friendly(error) }
        self.confirmedCode = nil
    }
}
