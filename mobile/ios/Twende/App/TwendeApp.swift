import SwiftUI
import UIKit

@MainActor
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        NotificationService.shared.receivedToken(deviceToken)
    }
    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        NotificationService.shared.failedRegistration(error)
    }
}

@main
struct TwendeApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            Group {
                if let configuration = model.configuration {
                    SharedScreensView(configuration: configuration)
                } else {
                    RootView().environmentObject(model)
                }
            }
            .tint(TwendeTheme.blue)
        }
    }
}

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase
    @State private var privacyCover = false

    var body: some View {
        ZStack {
            Group {
                if let message = model.setupMessage {
                    ContentUnavailableView {
                        Label("Setup required", systemImage: "network.badge.shield.half.filled")
                    } description: {
                        Text(message + " The build must use the HTTPS backend that includes Twende's native mobile API.")
                    }
                } else if model.restoring {
                    ProgressView("Opening \(AppConfiguration.appName)…")
                } else if model.user != nil {
                    MainTabs()
                } else {
                    LoginView()
                }
            }
            if privacyCover {
                Color(.systemBackground).ignoresSafeArea()
                VStack(spacing: 12) {
                    Image(systemName: "bus.fill").font(.system(size: 48)).foregroundStyle(.blue)
                    Text(AppConfiguration.appName).font(.title.bold())
                }
                .accessibilityHidden(true)
            }
        }
        .task { await model.restore() }
        .onChange(of: scenePhase, initial: true) { _, phase in privacyCover = phase != .active }
        .alert("Twende", isPresented: Binding(get: { model.error != nil }, set: { if !$0 { model.error = nil } })) {
            Button("OK", role: .cancel) { model.error = nil }
        } message: { Text(model.error ?? "") }
    }
}

enum TwendeTheme {
    static let navy = Color(red: 11.0 / 255, green: 27.0 / 255, blue: 59.0 / 255)
    static let blue = Color(red: 31.0 / 255, green: 91.0 / 255, blue: 1)
    static let canvas = Color(red: 244.0 / 255, green: 246.0 / 255, blue: 251.0 / 255)
}

enum TwendeBadgeTone {
    case blue, green, amber, neutral

    private var palette: (foreground: UInt32, background: UInt32) {
        switch self {
        case .blue: return (0x1F5BFF, 0xE7EEFF)
        case .green: return (0x0E7A45, 0xE8F8EF)
        case .amber: return (0x9A5B00, 0xFFF6E8)
        case .neutral: return (0x3E4A63, 0xF4F6FB)
        }
    }

    var foreground: Color { color(palette.foreground) }
    var background: Color { color(palette.background) }

    init(rideStatus: String) {
        switch rideStatus {
        case "verified": self = .green
        case "void": self = .neutral
        default: self = .amber
        }
    }

    private func color(_ rgb: UInt32) -> Color {
        Color(red: Double((rgb >> 16) & 255) / 255,
              green: Double((rgb >> 8) & 255) / 255,
              blue: Double(rgb & 255) / 255)
    }
}

struct TwendeBadge: View {
    let title: String
    let tone: TwendeBadgeTone

    init(_ title: String, tone: TwendeBadgeTone) {
        self.title = title
        self.tone = tone
    }

    var body: some View {
        Text(title)
            .font(.caption2.bold())
            .foregroundStyle(tone.foreground)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(tone.background, in: Capsule())
    }
}

extension View {
    func twendePage() -> some View {
        self
            .scrollContentBackground(.hidden)
            .background(TwendeTheme.canvas.ignoresSafeArea())
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(.white, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
    }
}

struct LoginView: View {
    @EnvironmentObject private var model: AppModel
    @State private var phone = ""
    @State private var pin = ""
    @State private var code = ""
    @State private var showPIN = false

    private let navy = TwendeTheme.navy
    private let blue = TwendeTheme.blue
    private let background = TwendeTheme.canvas
    private let border = Color(red: 213.0 / 255, green: 221.0 / 255, blue: 234.0 / 255)
    private var isFleet: Bool { AccountRole.available.count > 1 }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                hero
                VStack(alignment: .leading, spacing: 16) {
                    if isFleet {
                        Picker("Sign in as", selection: $model.role) {
                            ForEach(AccountRole.available) { role in Text(role.label).tag(role) }
                        }
                        .pickerStyle(.segmented)
                        .disabled(model.busy || model.smsStep)
                        .onChange(of: model.role) { _, _ in
                            model.roleChanged()
                            pin = ""
                            code = ""
                            showPIN = false
                        }
                    }

                    if model.smsStep {
                        Text("Enter the six-digit code sent to your registered phone number.")
                        field("Verification code") {
                            TextField("Six-digit code", text: $code)
                                .keyboardType(.numberPad)
                                .textContentType(.oneTimeCode)
                                .onChange(of: code) { _, value in
                                    code = String(value.filter(\.isASCIIWholeNumber).prefix(6))
                                }
                        }
                    } else {
                        field("Phone number") {
                            TextField("e.g. 097 123 4567", text: $phone)
                                .keyboardType(.phonePad)
                                .textContentType(.telephoneNumber)
                                .accessibilityLabel("Phone number")
                        }
                        field("Six-digit PIN") {
                            HStack {
                                Group {
                                    if showPIN {
                                        TextField("Enter your PIN", text: $pin)
                                    } else {
                                        SecureField("Enter your PIN", text: $pin)
                                    }
                                }
                                .keyboardType(.numberPad)
                                .textContentType(.password)
                                .accessibilityLabel("Six-digit PIN")
                                .onChange(of: pin) { _, value in
                                    pin = String(value.filter(\.isASCIIWholeNumber).prefix(6))
                                }
                                Button {
                                    showPIN.toggle()
                                } label: {
                                    Image(systemName: showPIN ? "eye.slash" : "eye")
                                        .frame(minWidth: 44, minHeight: 44)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel(showPIN ? "Hide PIN" : "Show PIN")
                            }
                        }
                        if !isFleet {
                            Link("Forgot PIN?", destination: websiteURL(path: "login?forgot=1"))
                                .frame(maxWidth: .infinity, alignment: .trailing)
                        }
                    }

                    Button {
                        Task {
                            await model.login(phone: phone, pin: pin, code: code)
                            pin = ""
                            code = ""
                            showPIN = false
                        }
                    } label: {
                        Group {
                            if model.busy {
                                ProgressView().tint(.white)
                                    .accessibilityLabel("Signing in")
                            } else {
                                Text(model.smsStep ? "Verify and sign in" : "Log in").bold()
                            }
                        }
                        .frame(maxWidth: .infinity, minHeight: 52)
                        .foregroundStyle(.white)
                        .background(blue, in: RoundedRectangle(cornerRadius: 14))
                    }
                    .buttonStyle(.plain)
                    .disabled(model.busy)

                    if model.smsStep {
                        Button("Restart sign-in") { model.restartLogin(); code = "" }
                            .disabled(model.busy)
                    } else if !isFleet {
                        Link("Create a rider account", destination: websiteURL(path: "signup"))
                            .fontWeight(.semibold)
                            .frame(maxWidth: .infinity)
                    }
                }
                .padding(.horizontal, 24)
                .padding(.bottom, 24)
            }
            .frame(maxWidth: 540)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .foregroundStyle(navy)
        .tint(blue)
        .background(background.ignoresSafeArea())
        .preferredColorScheme(.light)
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                Image("SignInWordmark")
                    .resizable()
                    .scaledToFit()
                    .frame(width: 116)
                    .accessibilityLabel("Twende")
                if isFleet { Text("Fleet").font(.headline) }
            }
            Spacer(minLength: 28)
            Text(model.smsStep ? "Verify your account" : (isFleet ? "\(model.role.label) sign in" : "Welcome back."))
                .font(.largeTitle.bold())
                .accessibilityAddTraits(.isHeader)
            Text(isFleet ? "Manage your fleet with Twende." : "Your next ride starts here.")
                .foregroundStyle(.white.opacity(0.88))
        }
        .foregroundStyle(.white)
        .padding(24)
        .frame(maxWidth: .infinity, minHeight: 226, alignment: .leading)
        .background {
            GeometryReader { geometry in
                Image("SignInHero")
                    .resizable()
                    .scaledToFill()
                    .frame(width: geometry.size.width, height: geometry.size.height)
                    .overlay {
                        LinearGradient(colors: [navy.opacity(0.88), navy.opacity(0.56)],
                                       startPoint: .bottomLeading, endPoint: .topTrailing)
                    }
                    .clipped()
                    .accessibilityHidden(true)
            }
            .background(navy)
        }
    }

    private func websiteURL(path: String) -> URL {
        URL(string: "https://twende-fleet-refresh.vercel.app/\(path)")!
    }

    private func field<Content: View>(_ label: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(label).font(.subheadline.weight(.semibold)).accessibilityHidden(true)
            content()
                .padding(.horizontal, 14)
                .frame(minHeight: 52)
                .background(.white, in: RoundedRectangle(cornerRadius: 12))
                .overlay {
                    RoundedRectangle(cornerRadius: 12).strokeBorder(border)
                        .allowsHitTesting(false)
                }
        }
    }
}

private extension Character {
    var isASCIIWholeNumber: Bool { unicodeScalars.count == 1 && unicodeScalars.first.map { (48...57).contains($0.value) } == true }
}

struct MainTabs: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        TabView {
            NavigationStack { HomeView() }
                .tabItem {
                    if model.role == .conductor {
                        Label("Verify", systemImage: "checkmark.shield")
                    } else {
                        Label("Home", systemImage: "house")
                    }
                }
            if model.role != .conductor {
                NavigationStack { LiveMapView() }
                    .tabItem { Label("Map", systemImage: "map") }
            }
            if model.role == .passenger {
                NavigationStack { RiderHistoryView() }
                    .tabItem { Label("Rides", systemImage: "ticket") }
            } else if model.role == .operator {
                NavigationStack { AssignmentsView() }
                    .tabItem { Label("Assignments", systemImage: "bus") }
            } else {
                NavigationStack { BusScanView() }
                    .tabItem { Label("Bus card", systemImage: "qrcode.viewfinder") }
            }
            NavigationStack { SettingsView() }
                .tabItem { Label("Profile", systemImage: "person.crop.circle") }
            NavigationStack { NoticesView() }
                .tabItem { Label("Alerts", systemImage: "bell") }
        }
        .tint(TwendeTheme.blue)
        .preferredColorScheme(.light)
    }
}

struct RiderHistoryView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        List {
            if let overview = model.overview {
                RideRows(rides: overview.rides)
            } else {
                ProgressView("Loading rides…")
            }
        }
        .navigationTitle("Rides")
        .twendePage()
        .refreshable { await model.reload() }
    }
}

struct RideRows: View {
    let rides: [Ride]

    var body: some View {
        if rides.isEmpty {
            Text("No rides yet.").foregroundStyle(.secondary)
        }
        ForEach(rides) { ride in
            NavigationLink {
                FareReceiptView(rideID: ride.id)
            } label: {
                HStack(alignment: .top, spacing: 12) {
                    Text(ride.fleetNumber)
                        .font(.caption.bold())
                        .foregroundStyle(TwendeBadgeTone.blue.foreground)
                        .padding(9)
                        .background(TwendeBadgeTone.blue.background, in: RoundedRectangle(cornerRadius: 10))
                        .accessibilityLabel("Bus \(ride.fleetNumber)")
                    VStack(alignment: .leading, spacing: 5) {
                        Text(ride.route).font(.headline)
                        Text(ride.whenLabel).font(.caption).foregroundStyle(.secondary)
                        TwendeBadge(ride.statusLabel, tone: .init(rideStatus: ride.status))
                    }
                    Spacer(minLength: 0)
                    Text(kwacha(ride.amountNgwee)).font(.subheadline.bold()).monospacedDigit()
                }
                .padding(.vertical, 5)
            }
        }
    }
}

struct HomeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase
    @State private var openedWebsite = false
    @State private var showAddFunds = false
    var body: some View {
        List {
            if let user = model.user {
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(user.role == .passenger ? "Hello," : user.shortName)
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Text(user.role == .passenger ? user.shortName :
                                (user.role == .operator ? "Your fleet, at a glance." : "Verify a fare"))
                            .font(.largeTitle.bold())
                            .accessibilityAddTraits(.isHeader)
                    }
                    .padding(.vertical, 5)
                }
            }
            if let overview = model.overview {
                if overview.paymentMode == "simulated" {
                    Section {
                        Label("Test environment. Balances and transactions may be simulated.", systemImage: "info.circle")
                            .font(.footnote)
                            .foregroundStyle(TwendeBadgeTone.amber.foreground)
                            .listRowBackground(TwendeBadgeTone.amber.background)
                    }
                }
                if model.role == .passenger {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(model.paymentCapability.canPayLiveFare ? "Available balance" : "Recorded balance")
                                .font(.subheadline.weight(.semibold))
                            Text(kwacha(overview.balanceNgwee ?? 0))
                                .font(.largeTitle.bold()).monospacedDigit()
                            Text("Twende wallet · ZMW").font(.caption)
                            Button {
                                showAddFunds = true
                            } label: {
                                Label("Add funds", systemImage: "plus")
                                    .font(.subheadline.bold())
                                    .padding(.horizontal, 14)
                                    .frame(minHeight: 44)
                                    .foregroundStyle(TwendeTheme.navy)
                                    .background(.white, in: RoundedRectangle(cornerRadius: 12))
                            }
                            .buttonStyle(.plain)
                        }
                        .foregroundStyle(.white)
                        .padding(18)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            LinearGradient(colors: [TwendeTheme.navy, TwendeTheme.blue],
                                           startPoint: .bottomLeading, endPoint: .topTrailing),
                            in: RoundedRectangle(cornerRadius: 18)
                        )
                        if !model.paymentCapability.canPayLiveFare {
                            Text(model.paymentCapability.message).font(.footnote).foregroundStyle(.secondary)
                            Text("This recorded balance does not confirm live funding.")
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                        NavigationLink {
                            BusScanView()
                        } label: {
                            Label("Pay a fare", systemImage: "arrow.right")
                                .font(.headline)
                                .foregroundStyle(.white)
                                .frame(maxWidth: .infinity, minHeight: 50)
                                .background(TwendeTheme.blue, in: RoundedRectangle(cornerRadius: 14))
                        }
                        NavigationLink {
                            LiveMapView()
                        } label: {
                            Label("Live buses", systemImage: "map")
                                .font(.headline)
                                .foregroundStyle(TwendeTheme.navy)
                        }
                        if let pending = model.pendingFare {
                            NavigationLink("Check unfinished fare for bus \(pending.fleetNumber)") {
                                FarePaymentView(fleetNumber: pending.fleetNumber)
                            }
                        }
                        if model.pendingFareRecoveryBlocked {
                            Text(ClientError.pendingFareStorage.localizedDescription).font(.footnote)
                        }
                    }
                    Section("Wallet and support") {
                        websiteLink("Transaction history", icon: "list.bullet.rectangle", path: "wallet")
                        websiteLink("Lost and found", icon: "mappin.circle", path: "lost")
                        websiteLink("Help", icon: "questionmark.circle", path: "help")
                    }
                    Section("Recent rides") {
                        RideRows(rides: Array(overview.rides.prefix(3)))
                        if !overview.rides.isEmpty {
                            NavigationLink("See all rides") { RiderHistoryView() }
                        }
                    }
                } else {
                    if model.role == .operator {
                        Section("Fleet overview") {
                            LabeledContent {
                                Text(overview.buses.count, format: .number)
                                    .font(.title2.bold().monospacedDigit())
                            } label: {
                                Label("Buses in your fleet", systemImage: "bus")
                            }
                            NavigationLink {
                                LiveMapView()
                            } label: {
                                Label("Live fleet map", systemImage: "map")
                            }
                        }
                    }
                    if model.role == .conductor {
                        Section("Today") {
                            LabeledContent("Recorded verifications", value: "\(overview.todayRides ?? 0)")
                            LabeledContent("Recorded fare total", value: kwacha(overview.todayNgwee ?? 0))
                            if !model.paymentCapability.canVerifyLiveTicket {
                                Text("Historical totals do not confirm live funding or settled earnings.")
                                    .font(.footnote).foregroundStyle(.secondary)
                            }
                            NavigationLink("Verify a ticket") { VerifyTicketView() }
                        }
                        ShiftSection()
                    }
                    Section(model.role == .operator ? "Your buses" : "Assigned bus") {
                        if overview.buses.isEmpty { Text("No buses assigned.").foregroundStyle(.secondary) }
                        ForEach(overview.buses) { bus in
                            VStack(alignment: .leading, spacing: 4) {
                                Label("Bus \(bus.fleetNumber)", systemImage: "bus.fill").font(.headline)
                                if let route = bus.route { Text(route).font(.subheadline).foregroundStyle(.secondary) }
                            }
                        }
                    }
                    if model.role == .operator {
                        Section { NavigationLink("Manage bus assignments") { AssignmentsView() } }
                    }
                    Section {
                        if !model.paymentCapability.canVerifyLiveTicket {
                            Text("Ticket verification: \(model.paymentCapability.message)")
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                    Section("Fleet tools") {
                        if model.role == .operator {
                            websiteLink("Manage buses", icon: "bus", path: "business/desk/buses")
                            websiteLink("Fare reports", icon: "chart.bar", path: "business/desk/fares")
                            websiteLink("Payouts", icon: "banknote", path: "business/desk/payouts")
                            websiteLink("Lost and found", icon: "mappin.circle", path: "business/desk/lost")
                        } else {
                            websiteLink("Trips", icon: "ticket", path: "business/drive/trips")
                            websiteLink("Earnings", icon: "banknote", path: "business/drive/earnings")
                            websiteLink("Lost and found", icon: "mappin.circle", path: "business/drive/lost")
                        }
                    }
                }
            } else if let message = model.overviewError {
                Section {
                    Label("Couldn’t load your account", systemImage: "exclamationmark.circle")
                        .font(.headline)
                    Text(message)
                        .foregroundStyle(.secondary)
                    Button("Try again") { Task { await model.reload() } }
                }
            } else {
                Section { ProgressView("Loading your account…") }
            }
        }
        .navigationTitle(AppConfiguration.appName)
        .twendePage()
        .refreshable { await model.reload() }
        .toolbar { Button { Task { await model.reload() } } label: { Image(systemName: "arrow.clockwise") }.accessibilityLabel("Refresh account") }
        .sheet(isPresented: $showAddFunds) {
            NavigationStack {
                List {
                    Section {
                        Label("Demo top-up", systemImage: "info.circle").font(.headline)
                        Text("Twende’s website lets you try a simulated deposit. Real mobile money deposits are currently unavailable.")
                        websiteLink("Open demo top-up", icon: "plus.circle", path: "topup")
                    } footer: {
                        Text("Sign in on the website if prompted. Your recorded balance refreshes when you return.")
                    }
                }
                .navigationTitle("Add funds")
                .twendePage()
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Done") { showAddFunds = false }
                    }
                }
            }
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active, openedWebsite else { return }
            openedWebsite = false
            showAddFunds = false
            Task { await model.reload() }
        }
    }

    private func websiteLink(_ title: String, icon: String, path: String) -> some View {
        Button {
            guard let baseURL = model.configuration?.baseURL else { return }
            openedWebsite = true
            let url = path.split(separator: "/").reduce(baseURL) { url, component in
                url.appendingPathComponent(String(component))
            }
            UIApplication.shared.open(url)
        } label: {
            HStack {
                Label(title, systemImage: icon)
                Spacer()
                Image(systemName: "arrow.up.right")
                    .font(.caption.weight(.semibold))
                    .accessibilityHidden(true)
            }
        }
        .accessibilityHint("Opens the Twende website")
    }
}

struct ShiftSection: View {
    @EnvironmentObject private var model: AppModel
    var body: some View {
        Section("Shift and location") {
            if model.shift?.sharing == true {
                TwendeBadge("Shift active · Bus \(model.shift?.fleet ?? "")", tone: .green)
                Text(model.locationStatus).font(.footnote).foregroundStyle(.secondary)
                NativeLocationStatus(service: model.fleetLocation)
                if !model.sharingLocation {
                    Button("Share bus location on this iPhone") { Task { await model.startShift() } }.disabled(model.busy)
                }
                Button("End shift", role: .destructive) { Task { await model.endShift() } }.disabled(model.busy)
            } else {
                Text("Starting your shift shares this iPhone's location with Twende so riders and your operator can find the bus. Sharing can continue in the background until you end the shift or sign out.")
                    .font(.footnote).foregroundStyle(.secondary)
                Button("Start shift and share location") { Task { await model.startShift() } }
                    .disabled(model.busy || model.overview?.buses.isEmpty != false)
            }
        }
    }
}

struct NativeLocationStatus: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var service: LocationService
    var body: some View {
        Text(service.status).font(.caption).foregroundStyle(.secondary)
        if !service.isTracking && model.sharingLocation {
            Button("Retry location sharing") { Task { await model.startShift() } }
                .disabled(model.busy)
        }
    }
}

struct BusScanView: View {
    @EnvironmentObject private var model: AppModel
    @State private var number = ""
    @State private var showingScanner = false

    var body: some View {
        Form {
            Section {
                Label("Scan the Twende QR code displayed inside the bus.", systemImage: "qrcode").font(.headline)
                Button("Scan bus card", systemImage: "camera.fill") { showingScanner = true }
                    .buttonStyle(.borderedProminent)
                    .padding(.vertical, 8)
            }
            Section("Or enter the bus number") {
                TextField("Bus number", text: $number).keyboardType(.numberPad)
                    .onChange(of: number) { _, value in number = String(value.filter(\.isASCIIWholeNumber).prefix(4)) }
                Button("Review bus number") { model.selectedBus = number }
                    .disabled(!BusCode.validNumber(number))
            }
            if let selected = model.selectedBus {
                Section("Selected bus") {
                    Label("Bus \(selected)", systemImage: "bus.fill").font(.title2.bold())
                    Text("Check this number against the bus card. Scanning selects a bus for review and never makes a payment.")
                    if model.role == .passenger {
                        NavigationLink("Look up bus and fare") { FarePaymentView(fleetNumber: selected) }
                    }
                    Button("Clear selection") { model.selectedBus = nil; number = "" }
                }
            }
        }
        .navigationTitle("Bus card")
        .twendePage()
        .sheet(isPresented: $showingScanner) {
            QRScanner(onScan: { value in
                guard let configuration = model.configuration, let scanned = BusCode.parse(value, configuration: configuration) else {
                    model.error = "This is not a recognised Twende bus card. Enter the bus number instead."
                    return
                }
                number = scanned
                model.selectedBus = scanned
            }, onError: { message in model.error = message }, onManualEntry: { showingScanner = false })
                .ignoresSafeArea()
        }
    }
}

struct NoticesView: View {
    @EnvironmentObject private var model: AppModel
    var body: some View {
        List {
            if model.notices.isEmpty {
                ContentUnavailableView("No updates yet", systemImage: "bell", description: Text("Your account updates appear here."))
            }
            ForEach(model.notices) { notice in
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text(notice.title).font(.headline)
                        if notice.unread == true { TwendeBadge("Unread", tone: .blue) }
                    }
                    Text(notice.body).font(.subheadline)
                    if notice.unread == true {
                        Button("Mark as read") { Task { await model.markRead(notice) } }.font(.caption)
                    }
                }
                .padding(.vertical, 5)
            }
        }
        .navigationTitle("Alerts")
        .twendePage()
        .task { await model.refreshNotices() }
        .refreshable { await model.refreshNotices() }
    }
}

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var notifications = NotificationService.shared
    var body: some View {
        Form {
            if let user = model.user {
                Section("Account") {
                    LabeledContent("Name", value: user.name)
                    LabeledContent("Phone", value: user.phone)
                    LabeledContent("Account type", value: user.role.label)
                }
            }
            Section("Notifications") {
                Text(notifications.status).font(.subheadline)
                Button("Enable notifications") { Task { await notifications.requestAuthorization() } }
                Text("Your updates are available in the Updates tab. Push delivery is not yet connected in this development build.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Section("Device permissions") {
                Button("Open iPhone Settings", systemImage: "gear") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                }
            }
            Section {
                Button("Sign out", role: .destructive) { Task { await model.logout() } }.disabled(model.busy)
                Text("Signing out ends this session on the server and removes the saved session from this iPhone.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Section {
                Text("Built by ModernMindset Technologies").font(.footnote)
                LabeledContent("Version", value: "\(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "—") (\(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "—"))")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Profile")
        .twendePage()
        .task { await notifications.refreshAuthorization() }
    }
}
