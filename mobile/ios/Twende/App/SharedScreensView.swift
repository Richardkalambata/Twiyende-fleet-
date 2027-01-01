import SwiftUI
import WebKit

/// Hosts the same responsive routes as the website, with separate Rider and Fleet builds.
struct SharedScreensView: View {
    @StateObject private var browser: TwendeScreenBrowser
    @Environment(\.scenePhase) private var scenePhase
    @State private var showingScanner = false
    @State private var scannerError: String?

    init(configuration: AppConfiguration) {
        _browser = StateObject(wrappedValue: TwendeScreenBrowser(configuration: configuration))
    }

    var body: some View {
        ZStack {
            TwendeWebSurface(webView: browser.webView)
                .ignoresSafeArea(edges: .bottom)
            if let message = browser.error {
                ContentUnavailableView {
                    Label("Couldn’t open Twende", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(message)
                } actions: {
                    Button("Try again", action: browser.retry).buttonStyle(.borderedProminent)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(.background)
            } else if browser.loading {
                ProgressView().padding(12).background(.regularMaterial, in: Capsule())
            }
            if scenePhase != .active {
                Color(.systemBackground).ignoresSafeArea()
            }
        }
        .onAppear { browser.onScan = { showingScanner = true } }
        .sheet(isPresented: $showingScanner) {
            QRScanner(onScan: { value in
                if !browser.openScannedBus(value) {
                    scannerError = "This QR code isn’t a Twende bus card. Enter the bus number to continue."
                }
            }, onError: { _ in })
        }
        .alert("Bus card", isPresented: Binding(
            get: { scannerError != nil },
            set: { if !$0 { scannerError = nil } }
        )) {
            Button("OK", role: .cancel) { scannerError = nil }
        } message: {
            Text(scannerError ?? "")
        }
        .sheet(item: $browser.exportedFile, onDismiss: browser.cleanUpExport) { file in
            ShareLink(item: file.url) {
                Label("Share \(file.url.lastPathComponent)", systemImage: "square.and.arrow.up")
                    .padding()
            }
            .presentationDetents([.medium])
        }
    }
}

private struct TwendeWebSurface: UIViewRepresentable {
    let webView: WKWebView
    func makeUIView(context: Context) -> WKWebView { webView }
    func updateUIView(_ view: WKWebView, context: Context) {}
}

@MainActor
private final class TwendeScreenBrowser: NSObject, ObservableObject, WKNavigationDelegate,
    WKUIDelegate, WKDownloadDelegate {
    struct ExportedFile: Identifiable {
        let url: URL
        var id: URL { url }
    }

    @Published var error: String?
    @Published var loading = true
    @Published var exportedFile: ExportedFile?
    var onScan: (() -> Void)?
    let webView: WKWebView
    private let configuration: AppConfiguration
    private let startURL: URL
    private var failedURL: URL?
    private var lastRequestedURL: URL?
    private var exportDirectory: URL?
    private weak var activeDownload: WKDownload?

    init(configuration: AppConfiguration) {
        self.configuration = configuration
        #if FLEET_APP
        startURL = configuration.baseURL.appendingPathComponent("business")
        #else
        startURL = configuration.baseURL
        #endif
        let config = WKWebViewConfiguration()
        config.applicationNameForUserAgent = "TwendeIOS/1"
        config.websiteDataStore = .default()
        config.limitsNavigationsToAppBoundDomains = true
        webView = WKWebView(frame: .zero, configuration: config)
        super.init()
        let scripts = webView.configuration.userContentController
        scripts.add(ScreenMessageHandler(browser: self), name: "twendeNative")
        #if FLEET_APP
        let bridge = "twendeFleetSign"
        #else
        let bridge = "twendeRiderScanner"
        #endif
        scripts.addUserScript(WKUserScript(
            source: "window.\(bridge) = { postMessage: message => window.webkit.messageHandlers.twendeNative.postMessage(message) };",
            injectionTime: .atDocumentStart, forMainFrameOnly: true
        ))
        // Keep editable fields large enough to prevent WebKit focus zoom.
        scripts.addUserScript(WKUserScript(
            source: """
            const style = document.createElement('style');
            style.textContent = `
              :is(input:not([type="button"], [type="submit"], [type="reset"], [type="checkbox"],
                            [type="radio"], [type="range"], [type="file"], [type="hidden"]),
                  textarea, select, [contenteditable="true"]) {
                font-size: max(16px, 1rem) !important;
              }
            `;
            document.head.appendChild(style);
            """,
            injectionTime: .atDocumentEnd, forMainFrameOnly: true
        ))
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        retry()
    }

    func retry() {
        let url = failedURL ?? startURL
        error = nil
        loading = true
        webView.load(URLRequest(url: url))
    }

    func openScannedBus(_ code: String) -> Bool {
        guard let number = BusCode.parse(code, configuration: configuration),
              var parts = URLComponents(url: configuration.baseURL.appendingPathComponent("pay"),
                                        resolvingAgainstBaseURL: false) else { return false }
        parts.queryItems = [URLQueryItem(name: "bus", value: number)]
        guard let url = parts.url else { return false }
        webView.load(URLRequest(url: url))
        return true
    }

    private func allowed(_ url: URL) -> Bool {
        guard AppConfiguration.originFor(url.absoluteString) == configuration.origin else { return false }
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              !parts.percentEncodedPath.lowercased().contains("%2f"),
              !parts.percentEncodedPath.lowercased().contains("%5c"),
              !url.path.contains("\\"),
              !url.path.split(separator: "/").contains("..") else { return false }
        let path = url.path
        let section = path.split(separator: "/").first.map(String.init) ?? ""
        #if FLEET_APP
        return ["business", "bus-sign", "terms", "privacy"].contains(section) || path == "/api/export"
        #else
        return ["", "welcome", "login", "signup", "home", "pay", "topup", "wallet", "map",
                "rides", "receipt", "profile", "lost", "notifications", "help", "terms", "privacy"].contains(section)
        #endif
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .cancel }
        if allowed(url) {
            if action.targetFrame == nil {
                webView.load(action.request)
                return .cancel
            }
            if action.targetFrame?.isMainFrame == true { lastRequestedURL = url }
            return action.shouldPerformDownload ? .download : .allow
        }
        if action.navigationType == .linkActivated, action.targetFrame?.isMainFrame != false,
           ["https", "mailto", "tel"].contains(url.scheme?.lowercased() ?? "") {
            await UIApplication.shared.open(url)
        }
        return .cancel
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard response.isForMainFrame else { return .allow }
        guard let url = response.response.url, allowed(url) else { return .cancel }
        if let http = response.response as? HTTPURLResponse {
            if http.statusCode >= 400 {
                showFailure(at: url)
                return .cancel
            }
            if url.path == "/api/export" || http.value(forHTTPHeaderField: "Content-Disposition")?
                .lowercased().hasPrefix("attachment") == true { return .download }
        }
        return response.canShowMIMEType ? .allow : .download
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        loading = true
        error = nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loading = false
        failedURL = nil
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        showFailure(at: webView.url)
    }

    private func failed(_ error: Error) {
        let failure = error as NSError
        if failure.domain == NSURLErrorDomain && failure.code == NSURLErrorCancelled { return }
        showFailure(at: lastRequestedURL ?? webView.url)
    }

    private func showFailure(at url: URL?) {
        failedURL = url.flatMap { allowed($0) ? $0 : nil } ?? startURL
        loading = false
        error = "Check your connection and try again."
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        loading = false
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        loading = false
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String) async -> URL? {
        guard let url = response.url, allowed(url), exportDirectory == nil else { return nil }
        activeDownload = download
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
            exportDirectory = directory
            let name = URL(fileURLWithPath: suggestedFilename).lastPathComponent
            return directory.appendingPathComponent(["", ".", "..", "/"].contains(name) ? "Twende export" : name)
        } catch {
            return nil
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard activeDownload === download else { return }
        activeDownload = nil
        guard let directory = exportDirectory,
              let files = try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil),
              let file = files.first else {
            cleanUpExport()
            return
        }
        exportedFile = ExportedFile(url: file)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard activeDownload === download else { return }
        activeDownload = nil
        cleanUpExport()
    }

    func cleanUpExport() {
        if let directory = exportDirectory { try? FileManager.default.removeItem(at: directory) }
        exportDirectory = nil
    }

    private func exportBusSign(_ message: String) {
        if message == "print" {
            let printer = UIPrintInteractionController.shared
            let info = UIPrintInfo(dictionary: nil)
            info.jobName = "Twende bus sign"
            printer.printInfo = info
            printer.printFormatter = webView.viewPrintFormatter()
            printer.present(animated: true, completionHandler: nil)
            return
        }
        let prefix = "data:image/png;base64,"
        guard exportDirectory == nil, message.utf8.count <= 4_200_000,
              let payload = try? JSONDecoder().decode(BusSign.self, from: Data(message.utf8)),
              payload.filename.range(of: #"^twende-bus-[0-9]{1,4}\.png$"#, options: .regularExpression) != nil,
              payload.image.hasPrefix(prefix),
              let png = Data(base64Encoded: String(payload.image.dropFirst(prefix.count))),
              png.starts(with: [137, 80, 78, 71, 13, 10, 26, 10]) else { return }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
            let file = directory.appendingPathComponent(payload.filename)
            try png.write(to: file, options: .atomic)
            exportDirectory = directory
            exportedFile = ExportedFile(url: file)
        } catch {
            try? FileManager.default.removeItem(at: directory)
        }
    }

    private struct BusSign: Decodable {
        let filename: String
        let image: String
    }

    @MainActor
    private final class ScreenMessageHandler: NSObject, WKScriptMessageHandler {
        weak var browser: TwendeScreenBrowser?
        init(browser: TwendeScreenBrowser) { self.browser = browser }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let browser, message.frameInfo.isMainFrame, let body = message.body as? String,
                  let url = message.frameInfo.request.url, browser.allowed(url),
                  browser.webView.url?.path == url.path else { return }
            #if FLEET_APP
            if url.path.hasPrefix("/bus-sign/") { browser.exportBusSign(body) }
            #else
            if url.path == "/pay", body == "scan" { browser.onScan?() }
            #endif
        }
    }
}
