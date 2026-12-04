import SwiftUI
import MapKit

struct LiveMapView: View {
    @EnvironmentObject private var model: AppModel
    @StateObject private var location = LocationService()
    @State private var buses: [LiveBus] = []
    @State private var demo = false
    @State private var error: String?
    @State private var loading = true
    @State private var updatedAt: Date?

    var body: some View {
        VStack(spacing: 0) {
            Map(initialPosition: .region(MKCoordinateRegion(
                center: CLLocationCoordinate2D(latitude: -15.4167, longitude: 28.2833),
                span: MKCoordinateSpan(latitudeDelta: 0.12, longitudeDelta: 0.12)))) {
                ForEach(buses.filter(\.hasValidCoordinate)) { bus in
                    Annotation("Bus \(bus.fleet)", coordinate: bus.coordinate) {
                        VStack(spacing: 2) {
                            Image(systemName: "bus.fill").font(.title3)
                            Text(bus.fleet).font(.caption.bold())
                        }
                        .padding(8)
                        .foregroundStyle(.white)
                        .background(bus.stale ? Color.gray : (bus.ownFleet == true ? TwendeTheme.navy : TwendeTheme.blue), in: RoundedRectangle(cornerRadius: 10))
                        .accessibilityLabel("Bus \(bus.fleet), \(bus.stale ? "location out of date" : "location available")")
                    }
                }
                UserAnnotation()
            }
            .mapControls { MapUserLocationButton(); MapCompass(); MapScaleView() }
            .mapStyle(.standard(elevation: .flat))
            VStack(alignment: .leading, spacing: 8) {
                if loading { ProgressView("Loading buses…") }
                if demo { Label("Demonstration bus locations", systemImage: "info.circle").font(.footnote) }
                if let error { Text(error).font(.footnote).foregroundStyle(.red) }
                if let updatedAt { Text("Updated \(updatedAt, style: .time) · \(buses.count) buses").font(.caption).foregroundStyle(.secondary) }
                HStack {
                    Button("Use my location", systemImage: "location.fill") { location.requestForeground() }
                    Spacer()
                    Button("Refresh", systemImage: "arrow.clockwise") { Task { await refresh() } }
                }
                Text(location.status).font(.caption).foregroundStyle(.secondary)
            }
            .padding()
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white)
        }
        .navigationTitle("Bus map")
        .twendePage()
        .task {
            while !Task.isCancelled {
                await refresh()
                do { try await Task.sleep(for: .seconds(20)) }
                catch { break }
            }
        }
    }

    @MainActor
    private func refresh() async {
        guard let api = model.api, model.user != nil, model.role != .conductor else { return }
        do {
            let response: LiveBusResponse = try await api.request("/api/buses/live", role: model.role,
                query: [.init(name: "role", value: model.role.rawValue), .init(name: "compact", value: "1")])
            guard !Task.isCancelled else { return }
            buses = response.buses
            demo = response.demo
            updatedAt = Date()
            error = nil
        } catch is CancellationError {} catch { self.error = model.friendly(error) }
        loading = false
    }
}
