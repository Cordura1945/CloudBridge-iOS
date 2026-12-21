import BackgroundTasks
import SwiftUI

@main
struct CloudBridgeApp: App {
    @State private var model = AppModel()
    @AppStorage("appearance") private var appearance = "system"
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .tint(Theme.accent)
                .preferredColorScheme(appearance == "light" ? .light : appearance == "dark" ? .dark : nil)
                .onAppear {
                    model.start()
                    AppModel.requestNotificationPermission()
                }
        }
        .onChange(of: scenePhase) { _, phase in
            switch phase {
            case .active: model.start()
            case .background:
                model.stop()
                scheduleRefresh()
            default: break
            }
        }
        .backgroundTask(.appRefresh("app.cloudbridge.refresh")) {
            await model.backgroundCheck()
            scheduleRefresh()
        }
    }
}

/// Best effort: iOS decides when this runs. The transfer itself never depends on it.
func scheduleRefresh() {
    let req = BGAppRefreshTaskRequest(identifier: "app.cloudbridge.refresh")
    req.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
    try? BGTaskScheduler.shared.submit(req)
}

struct RootView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        Group {
            if case .notConfigured = model.connection {
                OnboardingView()
            } else {
                TabView(selection: $model.selectedTab) {
                    DashboardView()
                        .tabItem { Label("Übersicht", systemImage: "square.grid.2x2") }.tag(0)
                    StorageView()
                        .tabItem { Label("Speicher", systemImage: "externaldrive.connected.to.line.below") }.tag(1)
                    TransferView()
                        .tabItem { Label("Transfer", systemImage: "arrow.left.arrow.right") }.tag(2)
                    HistoryView()
                        .tabItem { Label("Verlauf", systemImage: "clock.arrow.circlepath") }.tag(3)
                    SettingsView()
                        .tabItem { Label("Einstellungen", systemImage: "gearshape") }.tag(4)
                }
            }
        }
        .animation(.smooth, value: model.connection == .notConfigured)
    }
}
