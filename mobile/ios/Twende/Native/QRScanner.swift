import AVFoundation
import SwiftUI
import UIKit

/// Scans QR text with the native rear camera. The caller must validate the
/// decoded bus identifier; this scanner never opens URLs or executes QR content.
struct QRScanner: UIViewControllerRepresentable {
    let onScan: (String) -> Void
    let onError: (String) -> Void
    var onManualEntry: (() -> Void)?
    @Environment(\.dismiss) private var dismiss

    init(
        onScan: @escaping (String) -> Void,
        onError: @escaping (String) -> Void,
        onManualEntry: (() -> Void)? = nil
    ) {
        self.onScan = onScan
        self.onError = onError
        self.onManualEntry = onManualEntry
    }

    func makeUIViewController(context: Context) -> QRScannerViewController {
        QRScannerViewController(
            onScan: { value in
                dismiss()
                onScan(value)
            },
            onError: onError,
            onManualEntry: {
                dismiss()
                onManualEntry?()
            }
        )
    }

    func updateUIViewController(_ controller: QRScannerViewController, context: Context) {
        controller.onScan = { value in
            dismiss()
            onScan(value)
        }
        controller.onError = onError
        controller.onManualEntry = {
            dismiss()
            onManualEntry?()
        }
    }

    static func dismantleUIViewController(_ controller: QRScannerViewController, coordinator: ()) {
        controller.finishScanning()
    }
}

@MainActor
final class QRScannerViewController: UIViewController {
    var onScan: (String) -> Void
    var onError: (String) -> Void
    var onManualEntry: () -> Void

    private lazy var capture = NativeQRCapture(
        onCode: { [weak self] value in
            DispatchQueue.main.async { self?.deliver(value) }
        },
        onFailure: { [weak self] message in
            DispatchQueue.main.async { self?.showFailure(message, settingsAvailable: false) }
        }
    )
    private var preview: AVCaptureVideoPreviewLayer?
    private let instruction = UILabel()
    private let scanFrame = UIView()
    private let settingsButton = UIButton(type: .system)
    private let manualButton = UIButton(type: .system)
    private let privacyShield = UIView()
    private var isVisible = false
    private var isFinished = false
    private var isRequestingPermission = false
    private var lastReportedError: String?
    private var applicationObservers: [NSObjectProtocol] = []

    init(
        onScan: @escaping (String) -> Void,
        onError: @escaping (String) -> Void,
        onManualEntry: @escaping () -> Void
    ) {
        self.onScan = onScan
        self.onError = onError
        self.onManualEntry = onManualEntry
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("Use the closure-based initializer.") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        let preview = AVCaptureVideoPreviewLayer(session: capture.session)
        preview.videoGravity = .resizeAspectFill
        view.layer.addSublayer(preview)
        self.preview = preview

        scanFrame.layer.borderColor = UIColor.white.cgColor
        scanFrame.layer.borderWidth = 2
        scanFrame.layer.cornerRadius = 20
        scanFrame.isUserInteractionEnabled = false

        instruction.text = "Point your camera at the QR code on the bus ID card."
        instruction.textColor = .white
        instruction.backgroundColor = UIColor.black.withAlphaComponent(0.7)
        instruction.font = .preferredFont(forTextStyle: .body)
        instruction.adjustsFontForContentSizeCategory = true
        instruction.textAlignment = .center
        instruction.numberOfLines = 0
        instruction.accessibilityTraits = .staticText

        var settingsConfiguration = UIButton.Configuration.filled()
        settingsConfiguration.title = "Open iPhone Settings"
        settingsButton.configuration = settingsConfiguration
        settingsButton.addTarget(self, action: #selector(openSettings), for: .touchUpInside)
        settingsButton.isHidden = true

        var manualConfiguration = UIButton.Configuration.filled()
        manualConfiguration.title = "Enter bus number instead"
        manualConfiguration.baseBackgroundColor = .white
        manualConfiguration.baseForegroundColor = .black
        manualButton.configuration = manualConfiguration
        manualButton.addTarget(self, action: #selector(useManualEntry), for: .touchUpInside)

        let controls = UIStackView(arrangedSubviews: [instruction, settingsButton, manualButton])
        controls.axis = .vertical
        controls.spacing = 16
        controls.translatesAutoresizingMaskIntoConstraints = false
        scanFrame.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scanFrame)
        view.addSubview(controls)
        let preferredFrameWidth = scanFrame.widthAnchor.constraint(equalTo: view.widthAnchor, multiplier: 0.7)
        preferredFrameWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            scanFrame.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            scanFrame.centerYAnchor.constraint(equalTo: view.centerYAnchor, constant: -70),
            preferredFrameWidth,
            scanFrame.widthAnchor.constraint(lessThanOrEqualToConstant: 320),
            scanFrame.heightAnchor.constraint(equalTo: scanFrame.widthAnchor),
            controls.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor, constant: 24),
            controls.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor, constant: -24),
            controls.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -24)
        ])
        // A presenting SwiftUI view's privacy overlay does not cover its sheet.
        // Hide the camera itself before iOS takes an app-switcher snapshot.
        privacyShield.backgroundColor = .black
        privacyShield.isUserInteractionEnabled = false
        privacyShield.accessibilityElementsHidden = true
        privacyShield.translatesAutoresizingMaskIntoConstraints = false
        privacyShield.isHidden = UIApplication.shared.applicationState == .active
        view.addSubview(privacyShield)
        NSLayoutConstraint.activate([
            privacyShield.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            privacyShield.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            privacyShield.topAnchor.constraint(equalTo: view.topAnchor),
            privacyShield.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
        applicationObservers.append(NotificationCenter.default.addObserver(
            forName: UIApplication.didBecomeActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.privacyShield.isHidden = true
                self?.beginIfPermitted()
            }
        })
        applicationObservers.append(NotificationCenter.default.addObserver(
            forName: UIApplication.willResignActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.privacyShield.isHidden = false
                self?.capture.stop()
            }
        })
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        isVisible = true
        beginIfPermitted()
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        isVisible = false
        capture.stop()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview?.frame = view.bounds
        guard let connection = preview?.connection,
              let orientation = view.window?.windowScene?.interfaceOrientation else { return }
        let angle: CGFloat
        switch orientation {
        case .portrait: angle = 90
        case .portraitUpsideDown: angle = 270
        case .landscapeLeft: angle = 0
        case .landscapeRight: angle = 180
        default: angle = 90
        }
        if connection.isVideoRotationAngleSupported(angle) {
            connection.videoRotationAngle = angle
        }
    }

    func finishScanning() {
        isFinished = true
        isVisible = false
        capture.stop()
        applicationObservers.forEach { NotificationCenter.default.removeObserver($0) }
        applicationObservers.removeAll()
    }

    private func beginIfPermitted() {
        guard isVisible, !isFinished, !isRequestingPermission else { return }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            instruction.text = "Point your camera at the QR code on the bus ID card."
            settingsButton.isHidden = true
            scanFrame.isHidden = false
            capture.start()
        case .notDetermined:
            isRequestingPermission = true
            AVCaptureDevice.requestAccess(for: .video) { [weak self] _ in
                DispatchQueue.main.async {
                    self?.isRequestingPermission = false
                    self?.beginIfPermitted()
                }
            }
        case .denied:
            showFailure("Camera access is off. Enable it in Settings, or enter the bus number manually.", settingsAvailable: true)
        case .restricted:
            showFailure("Camera access is restricted on this device. Enter the bus number manually.", settingsAvailable: false)
        @unknown default:
            showFailure("The camera is unavailable. Enter the bus number manually.", settingsAvailable: false)
        }
    }

    private func deliver(_ value: String) {
        guard isVisible, !isFinished else { return }
        finishScanning()
        onScan(value)
    }

    private func showFailure(_ message: String, settingsAvailable: Bool) {
        guard isVisible, !isFinished else { return }
        capture.stop()
        instruction.text = message
        settingsButton.isHidden = !settingsAvailable
        scanFrame.isHidden = true
        if lastReportedError != message {
            lastReportedError = message
            onError(message)
        }
    }

    @objc private func openSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }

    @objc private func useManualEntry() {
        finishScanning()
        onManualEntry()
    }
}

/// Camera session setup/start/stop run on one serial queue, never on the UI
/// thread. No audio input is configured and no image/video is recorded.
private final class NativeQRCapture: NSObject, AVCaptureMetadataOutputObjectsDelegate {
    let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "Twende.Native.QR.Camera")
    private let onCode: (String) -> Void
    private let onFailure: (String) -> Void
    private var isConfigured = false
    private var hasDeliveredCode = false

    init(onCode: @escaping (String) -> Void, onFailure: @escaping (String) -> Void) {
        self.onCode = onCode
        self.onFailure = onFailure
        super.init()
    }

    func start() {
        queue.async { [weak self] in
            guard let self, !self.hasDeliveredCode else { return }
            if !self.isConfigured && !self.configure() { return }
            if !self.session.isRunning { self.session.startRunning() }
        }
    }

    func stop() {
        // Retain this controller until the stop completes, even if SwiftUI has
        // already removed the camera view and released its owner.
        queue.async { [self] in
            if session.isRunning { session.stopRunning() }
        }
    }

    private func configure() -> Bool {
        guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back)
                ?? AVCaptureDevice.default(for: .video) else {
            onFailure("No camera is available. Enter the bus number manually.")
            return false
        }
        do {
            let input = try AVCaptureDeviceInput(device: camera)
            let output = AVCaptureMetadataOutput()
            session.beginConfiguration()
            defer { session.commitConfiguration() }
            session.sessionPreset = .high
            guard session.canAddInput(input) else {
                onFailure("The camera could not be opened. Enter the bus number manually.")
                return false
            }
            session.addInput(input)
            guard session.canAddOutput(output) else {
                session.removeInput(input)
                onFailure("QR scanning is unavailable. Enter the bus number manually.")
                return false
            }
            session.addOutput(output)
            guard output.availableMetadataObjectTypes.contains(.qr) else {
                session.removeOutput(output)
                session.removeInput(input)
                onFailure("This camera cannot scan QR codes. Enter the bus number manually.")
                return false
            }
            output.setMetadataObjectsDelegate(self, queue: queue)
            output.metadataObjectTypes = [.qr]
            isConfigured = true
            return true
        } catch {
            onFailure("The camera could not be opened. Enter the bus number manually.")
            return false
        }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard !hasDeliveredCode,
              let value = objects.compactMap({ ($0 as? AVMetadataMachineReadableCodeObject)?.stringValue }).first,
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        guard value.utf8.count <= 4096 else {
            onFailure("This QR code is not a supported bus code. Enter the bus number manually.")
            return
        }
        hasDeliveredCode = true
        // Finish the delegate callback before stopping the capture session.
        stop()
        onCode(value)
    }
}
