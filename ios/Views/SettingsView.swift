import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @AppStorage("appearance") private var appearance = "system"
    @AppStorage("notifications_enabled") private var notifications = true
    @State private var draft: ServerSettings?
    @State private var saved = false
    @State private var confirmPurge = false
    @State private var confirmUnpair = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Backend") {
                    LabeledContent("Adresse", value: model.api.baseURL?.host ?? "–")
                    LabeledContent("Status", value: model.connection == .online ? "Verbunden" : "Nicht verbunden")
                    if let s = model.status {
                        LabeledContent("Version", value: s.version)
                        LabeledContent("Speicher frei", value: Fmt.bytes(s.disk.free))
                        LabeledContent("icloudpd", value: s.tools.icloudpd ? "installiert" : "fehlt")
                        LabeledContent("Proton CLI", value: s.tools.protonCli ? "installiert" : "fehlt")
                        LabeledContent("rclone", value: s.tools.rclone ? "installiert" : "fehlt")
                    }
                    Button("Server-Verbindung entfernen", role: .destructive) { confirmUnpair = true }
                }

                if let binding = Binding($draft) {
                    Section {
                        Stepper("Parallele Uploads: \(binding.wrappedValue.parallelUploads)",
                                value: binding.parallelUploads, in: 1...8)
                        Stepper("Zwischenspeicher: \(Int(binding.wrappedValue.stagingLimitGb)) GB",
                                value: binding.stagingLimitGb, in: 2...200, step: 2)
                        Stepper("SHA-256-Stichprobe: jede \(binding.wrappedValue.verifySampleEvery). Datei",
                                value: binding.verifySampleEvery, in: 1...500)
                    } header: { Text("Übertragung & Limits") } footer: {
                        Text("Mehr parallele Uploads sind schneller, erhöhen aber das Risiko einer Drosselung durch den Anbieter. Der Zwischenspeicher begrenzt, wie viel auf dem Server gleichzeitig liegt.")
                    }
                    Section("Duplikate") {
                        Toggle("Inhaltsgleiche Dateien nur einmal übertragen", isOn: binding.skipIdenticalContent)
                        Picker("Gleichnamige Datei am Ziel", selection: binding.duplicatePolicy) {
                            Text("Überspringen").tag("skip")
                            Text("Umbenennen").tag("rename")
                        }
                    }
                    if binding.wrappedValue != model.settings {
                        Button("Einstellungen speichern") {
                            Task {
                                await model.perform {
                                    model.settings = try await model.api.saveSettings(binding.wrappedValue)
                                }
                                withAnimation { saved = true }
                            }
                        }
                    } else if saved {
                        Label("Gespeichert", systemImage: "checkmark").foregroundStyle(Theme.success)
                    }
                }

                Section("Benachrichtigungen") {
                    Toggle("Bei Abschluss und Problemen", isOn: $notifications)
                }

                Section("Design") {
                    Picker("Erscheinungsbild", selection: $appearance) {
                        Text("System").tag("system")
                        Text("Hell").tag("light")
                        Text("Dunkel").tag("dark")
                    }
                    .pickerStyle(.segmented)
                }

                Section {
                    NavigationLink("Datenschutz & Sicherheit") { PrivacyView() }
                    Button("Alle Konten trennen und Sitzungen löschen", role: .destructive) { confirmPurge = true }
                } header: { Text("Datenschutz") } footer: {
                    Text("Entfernt auf dem Server alle Cloud-Sitzungen, Tokens und zwischengespeicherten Zugangsdaten.")
                }
                if let err = model.lastError { Section { ErrorBanner(text: err) } }
            }
            .navigationTitle("Einstellungen")
            .onAppear { if draft == nil { draft = model.settings } }
            .onChange(of: model.settings) { _, s in if draft == nil { draft = s } }
            .confirmationDialog("Alle Sitzungen löschen?", isPresented: $confirmPurge, titleVisibility: .visible) {
                Button("Alles trennen", role: .destructive) {
                    Task { await model.perform { try await model.api.purgeSessions() } }
                }
            } message: { Text("Dateien in iCloud und Proton Drive bleiben unverändert.") }
            .confirmationDialog("Server-Verbindung entfernen?", isPresented: $confirmUnpair, titleVisibility: .visible) {
                Button("Entfernen", role: .destructive) { model.unpair() }
            } message: { Text("Löscht Adresse und Token von diesem iPhone. Laufende Übertragungen auf dem Server laufen weiter.") }
        }
    }
}

struct PrivacyView: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                block("Was passiert mit meinen Daten?",
                      "Die Übertragung läuft auf deinem eigenen Server. Dieses iPhone steuert nur. Es gibt keine Werbung, kein Tracking und keine Drittanbieter-Analyse.")
                block("Wo liegen Dateien unverschlüsselt?",
                      "Fotos kommen per HTTPS von Apple auf deinen Server und liegen dort kurz unverschlüsselt im Zwischenspeicher. Der Proton-Client verschlüsselt sie auf dem Server Ende-zu-Ende, bevor sie zu Proton gehen. Nach erfolgreicher Prüfung wird der Inhalt der lokalen Kopie sofort gelöscht.")
                block("Zugangsdaten",
                      "Das App-Token liegt nur in der Keychain dieses iPhones; der Server kennt nur seinen Hash. Apple- und Proton-Passwörter werden auf dem Server nur im Arbeitsspeicher gehalten und nie protokolliert. Sitzungs-Cookies bzw. Tokens liegen in einem geschützten Ordner auf dem Server, bis du die Konten trennst.")
                block("Was CloudBridge niemals tut",
                      "Dateien in der Quelle löschen oder verschieben. Dateien am Ziel löschen oder überschreiben. Daten öffentlich freigeben.")
            }
            .padding(20)
        }
        .screenBackground()
        .navigationTitle("Datenschutz")
    }

    private func block(_ title: String, _ text: String) -> some View {
        Card {
            Text(title).font(.headline)
            Text(text).font(.subheadline).foregroundStyle(Theme.textSecondary)
        }
    }
}
