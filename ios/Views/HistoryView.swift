import SwiftUI

struct HistoryView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 10) {
                    if model.jobs.isEmpty {
                        Text("Noch keine Übertragungen").foregroundStyle(Theme.textSecondary).padding(.top, 60)
                    }
                    ForEach(model.jobs) { j in
                        NavigationLink(value: j.id) { HistoryRow(snap: j) }.buttonStyle(.plain)
                    }
                }
                .padding(20)
            }
            .screenBackground()
            .navigationTitle("Verlauf")
            .navigationDestination(for: String.self) { id in LiveTransferView(jobId: id) }
            .refreshable { await model.refresh() }
        }
    }
}

struct HistoryRow: View {
    @Environment(AppModel.self) private var model
    let snap: JobSnapshot

    var body: some View {
        Card(padding: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.subheadline.weight(.semibold))
                    Text(Fmt.date(snap.job.created)).font(.caption).foregroundStyle(Theme.textSecondary)
                }
                Spacer()
                StatePill(text: Fmt.jobState(snap.job.state), state: snap.job.state)
            }
            HStack {
                Metric(label: "Dateien", value: Fmt.number(snap.uploaded + snap.skippedExisting))
                Metric(label: "Datenmenge", value: Fmt.bytes(snap.bytesDone))
                Metric(label: "Fehler", value: Fmt.number(snap.failed + snap.conflicts),
                       tint: snap.failed + snap.conflicts > 0 ? Theme.danger : .primary)
            }
        }
    }

    private var title: String {
        switch snap.job.selection.mode {
        case "test": return "Testtransfer"
        case "library": return "Gesamte Mediathek"
        case "albums": return "Alben: " + (snap.job.selection.albums ?? []).joined(separator: ", ")
        case "recent": return "Neueste \(snap.job.selection.count ?? 0)"
        default: return snap.job.selection.mode
        }
    }
}

struct JobReportView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let jobId: String
    @State private var report: JobReport?
    @State private var error: String?

    var body: some View {
        List {
            if let r = report {
                Section("Ergebnis") {
                    LabeledContent("Status", value: Fmt.jobState(r.state))
                    LabeledContent("Gefundene Quelldateien", value: Fmt.number(r.sourceFilesFound))
                    LabeledContent("Übertragen", value: Fmt.number(r.transferred))
                    LabeledContent("Bereits vorhanden", value: Fmt.number(r.alreadyPresent))
                    LabeledContent("Duplikate übersprungen", value: Fmt.number(r.duplicatesSkipped))
                    LabeledContent("Konflikte (nicht überschrieben)", value: Fmt.number(r.conflictsNotOverwritten))
                    LabeledContent("Fehlgeschlagen", value: Fmt.number(r.failed))
                    LabeledContent("Nicht geliefert", value: Fmt.number(r.notDelivered))
                }
                Section("Inhalt") {
                    LabeledContent("Fotos", value: Fmt.number(r.photos))
                    LabeledContent("Videos", value: Fmt.number(r.videos))
                    LabeledContent("Live-Photo-Videos", value: Fmt.number(r.livePhotoVideos))
                    LabeledContent("Datenmenge", value: Fmt.bytes(r.bytesTransferred))
                    LabeledContent("Dauer", value: Fmt.duration(r.wallSeconds))
                    LabeledContent("Aktive Zeit", value: Fmt.duration(r.activeSeconds))
                }
                Section {
                    ForEach(r.verification.sorted(by: { $0.key < $1.key }), id: \.key) { k, v in
                        LabeledContent(verificationLabel(k), value: Fmt.number(v))
                    }
                } header: { Text("Integritätsprüfung") } footer: {
                    Text("Jede Datei wird nach dem Upload per Größe am Ziel geprüft; Stichproben werden zurückgeladen und per SHA-256 verglichen.")
                }
                if !r.problems.isEmpty {
                    Section("Offene Probleme (\(r.problems.count))") {
                        ForEach(r.problems) { p in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(p.relPath).font(.caption.monospaced())
                                Text("\(Fmt.fileState(p.state)) · \(p.error ?? "")").font(.caption2).foregroundStyle(Theme.textSecondary)
                            }
                        }
                    }
                }
                Section {
                    ShareLink(item: text(r)) { Label("Bericht teilen", systemImage: "square.and.arrow.up") }
                }
            } else if let error {
                ErrorBanner(text: error)
            } else {
                ProgressView()
            }
        }
        .navigationTitle("Abschlussbericht")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Fertig") { dismiss() } }
        .task {
            do { report = try await model.api.report(jobId) } catch {
                self.error = (error as? APIError)?.message ?? error.localizedDescription
            }
        }
    }

    private func verificationLabel(_ k: String) -> String {
        switch k {
        case "sha256": return "SHA-256 zurückgelesen"
        case "size": return "Größe am Ziel bestätigt"
        case "sha256-match": return "Inhaltsgleiches Duplikat"
        default: return k
        }
    }

    private func text(_ r: JobReport) -> String {
        var s = """
        CloudBridge – Abschlussbericht
        Status: \(Fmt.jobState(r.state))
        Gefundene Quelldateien: \(r.sourceFilesFound)
        Übertragen: \(r.transferred)
        Bereits vorhanden: \(r.alreadyPresent)
        Duplikate übersprungen: \(r.duplicatesSkipped)
        Konflikte: \(r.conflictsNotOverwritten)
        Fehlgeschlagen: \(r.failed)
        Nicht geliefert: \(r.notDelivered)
        Fotos/Videos/Live-Videos: \(r.photos)/\(r.videos)/\(r.livePhotoVideos)
        Datenmenge: \(Fmt.bytes(r.bytesTransferred))
        Dauer: \(Fmt.duration(r.wallSeconds))
        Verifikation: \(r.verification.map { "\($0.key)=\($0.value)" }.sorted().joined(separator: ", "))
        """
        if !r.problems.isEmpty {
            s += "\n\nProbleme:\n" + r.problems.map { "\($0.relPath): \($0.state) \($0.error ?? "")" }.joined(separator: "\n")
        }
        return s
    }
}
