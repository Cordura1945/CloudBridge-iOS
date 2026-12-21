import SwiftUI

struct TransferView: View {
    @Environment(AppModel.self) private var model
    @State private var sourceId: String?
    @State private var destId: String?
    @State private var folder = "iCloud Fotos"
    @State private var mode = "test"
    @State private var recentCount = 8
    @State private var albums: [String] = []
    @State private var chosenAlbums: Set<String> = []
    @State private var organization = "year_month"
    @State private var policy = "skip"
    @State private var loadingAlbums = false
    @State private var busy = false
    @State private var error: String?
    @State private var confirmFull = false
    @State private var startedJob: String?

    var body: some View {
        NavigationStack {
            Group {
                if let active = model.activeJob {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 16) {
                            SectionTitle(text: "Läuft gerade")
                            NavigationLink(value: active.id) { ActiveJobCard(snap: active) }.buttonStyle(.plain)
                            Text("Es läuft immer nur eine Übertragung gleichzeitig, damit API-Limits und Serverspeicher planbar bleiben.")
                                .font(.footnote).foregroundStyle(Theme.textSecondary)
                        }
                        .padding(20)
                    }
                    .screenBackground()
                } else {
                    form
                }
            }
            .navigationTitle("Neue Übertragung")
            .navigationDestination(for: String.self) { id in LiveTransferView(jobId: id) }
            .navigationDestination(item: $startedJob) { id in LiveTransferView(jobId: id) }
        }
    }

    private var form: some View {
        Form {
            Section("Quelle") {
                Picker("Von", selection: $sourceId) {
                    Text("Bitte wählen").tag(String?.none)
                    ForEach(model.sources) { a in Text(a.label).tag(String?.some(a.id)) }
                }
                if let s = sourceId.flatMap(model.account), !s.isConnected {
                    Text("Konto ist nicht angemeldet.").font(.footnote).foregroundStyle(Theme.warning)
                }
            }
            Section {
                Picker("Umfang", selection: $mode) {
                    Text("Testtransfer (wenige Fotos + Video)").tag("test")
                    Text("Gesamte Fotomediathek").tag("library")
                    Text("Ausgewählte Alben").tag("albums")
                    Text("Neueste Dateien").tag("recent")
                }
                .pickerStyle(.inline)
                .labelsHidden()
                if mode == "recent" || mode == "test" {
                    Stepper("\(mode == "test" ? "Fotos" : "Anzahl"): \(recentCount)", value: $recentCount, in: 1...500)
                }
                if mode == "albums" {
                    if albums.isEmpty {
                        Button { Task { await loadAlbums() } } label: {
                            HStack { Text("Alben laden"); Spacer(); if loadingAlbums { ProgressView() } }
                        }
                        .disabled(sourceId == nil)
                    }
                    ForEach(albums, id: \.self) { a in
                        Button {
                            if chosenAlbums.contains(a) { chosenAlbums.remove(a) } else { chosenAlbums.insert(a) }
                        } label: {
                            HStack {
                                Text(a).foregroundStyle(.primary)
                                Spacer()
                                if chosenAlbums.contains(a) { Image(systemName: "checkmark").foregroundStyle(Theme.accent) }
                            }
                        }
                    }
                }
            } header: { Text("Auswahl") } footer: {
                if mode == "test" {
                    Text("Empfohlen vor der vollständigen Übertragung: prüft Anmeldung, Originalqualität und Integrität mit wenigen Dateien.")
                }
            }
            Section("Ziel") {
                Picker("Nach", selection: $destId) {
                    Text("Bitte wählen").tag(String?.none)
                    ForEach(model.destinations) { a in Text(a.label).tag(String?.some(a.id)) }
                }
                TextField("Zielordner", text: $folder)
            }
            Section {
                Picker("Ordnerstruktur", selection: $organization) {
                    ForEach(["year_month", "year", "original", "flat"] + (mode == "albums" ? ["albums"] : []), id: \.self) {
                        Text(Fmt.organization($0)).tag($0)
                    }
                }
                Picker("Gleichnamige Datei am Ziel", selection: $policy) {
                    Text("Überspringen").tag("skip")
                    Text("Beide behalten (umbenennen)").tag("rename")
                }
            } header: { Text("Organisation") } footer: {
                Text("Vorhandene Dateien am Ziel werden nie überschrieben. In der Quelle wird nichts gelöscht oder verändert.")
            }
            if let error { Section { ErrorBanner(text: error) } }
            Section {
                Button {
                    if mode == "library" { confirmFull = true } else { Task { await start() } }
                } label: {
                    HStack { Spacer(); if busy { ProgressView() } else { Text("Übertragung starten").bold() }; Spacer() }
                }
                .disabled(!canStart || busy)
            }
        }
        .screenBackground()
        .onAppear {
            if sourceId == nil { sourceId = model.sources.first?.id }
            if destId == nil { destId = model.destinations.first?.id }
        }
        .onChange(of: mode) { _, m in if m != "albums" && organization == "albums" { organization = "year_month" } }
        .confirmationDialog("Gesamte Mediathek übertragen?", isPresented: $confirmFull, titleVisibility: .visible) {
            Button("Vollständige Übertragung starten") { Task { await start() } }
        } message: {
            Text("Bitte nur nach erfolgreichem Testtransfer. Die Übertragung läuft auf dem Server weiter, auch wenn das iPhone gesperrt oder aus ist.")
        }
    }

    private var canStart: Bool {
        guard let s = sourceId.flatMap(model.account), let d = destId.flatMap(model.account),
              s.isConnected, d.isConnected, !folder.trimmingCharacters(in: .whitespaces).isEmpty else { return false }
        if mode == "albums" && chosenAlbums.isEmpty { return false }
        return true
    }

    private func loadAlbums() async {
        guard let sourceId else { return }
        loadingAlbums = true
        defer { loadingAlbums = false }
        do { albums = try await model.api.albums(sourceId) } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }

    private func start() async {
        guard let sourceId, let destId else { return }
        busy = true; error = nil
        defer { busy = false }
        let sel = Selection(mode: mode, albums: mode == "albums" ? Array(chosenAlbums).sorted() : nil,
                            count: (mode == "recent" || mode == "test") ? recentCount : nil)
        do {
            let snap = try await model.api.createJob(NewJobRequest(
                source: sourceId, destination: destId, destFolder: folder.trimmingCharacters(in: .whitespaces),
                selection: sel, organization: organization, duplicatePolicy: policy, start: true))
            await model.refresh()
            startedJob = snap.id
        } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }
}
