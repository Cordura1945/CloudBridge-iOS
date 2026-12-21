import SwiftUI

/// Live view of one job. All numbers come from the backend; nothing is simulated.
struct LiveTransferView: View {
    @Environment(AppModel.self) private var model
    let jobId: String
    @State private var events: [EventRow] = []
    @State private var confirmCancel = false
    @State private var showReport = false

    private var snap: JobSnapshot? { model.jobs.first { $0.id == jobId } }

    var body: some View {
        ScrollView {
            if let s = snap {
                VStack(alignment: .leading, spacing: 20) {
                    hero(s)
                    if let reauth = s.live?.needsReauth ?? (s.job.state == "needs_reauth" ? s.job.error : nil) {
                        VStack(alignment: .leading, spacing: 10) {
                            ErrorBanner(text: reauth)
                            Button("Konto erneut anmelden") { model.selectedTab = 1 }
                                .buttonStyle(SecondaryButtonStyle())
                        }
                    }
                    if let err = s.job.error, s.job.state == "failed" { ErrorBanner(text: err) }
                    controls(s)
                    counts(s)
                    speed(s)
                    if let live = s.live, !live.currentFiles.isEmpty { current(live) }
                    server(s)
                    log
                }
                .padding(20)
            } else {
                ProgressView().padding(40)
            }
        }
        .screenBackground()
        .navigationTitle("Übertragung")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if snap?.isFinished == true {
                Button("Bericht") { showReport = true }
            }
        }
        .sheet(isPresented: $showReport) { NavigationStack { JobReportView(jobId: jobId) } }
        .task(id: jobId) {
            while !Task.isCancelled {
                events = (try? await model.api.events(jobId)) ?? events
                try? await Task.sleep(for: .seconds(4))
            }
        }
        .confirmationDialog("Übertragung abbrechen?", isPresented: $confirmCancel, titleVisibility: .visible) {
            Button("Abbrechen", role: .destructive) { Task { await model.jobAction(jobId, "cancel") } }
        } message: {
            Text("Bereits übertragene Dateien bleiben am Ziel erhalten. Die Quelle wird nicht verändert.")
        }
    }

    private func hero(_ s: JobSnapshot) -> some View {
        Card {
            HStack {
                StatePill(text: Fmt.jobState(s.job.state), state: s.job.state)
                Spacer()
                if let live = s.live { Text(live.phase).font(.caption).foregroundStyle(Theme.textSecondary).lineLimit(1) }
            }
            Text(String(format: "%.1f %%", s.percent))
                .font(.system(size: 52, weight: .bold, design: .rounded))
                .monospacedDigit()
                .contentTransition(.numericText())
            ProgressBar(value: s.percent / 100)
            HStack {
                Metric(label: "Übertragen", value: Fmt.bytes(s.bytesDone))
                Metric(label: s.pending > 0 ? "Gesamt (geschätzt)" : "Gesamt", value: Fmt.bytes(s.bytesTotalEstimate))
                Metric(label: "Restzeit", value: Fmt.duration(s.etaSeconds))
            }
        }
    }

    @ViewBuilder
    private func controls(_ s: JobSnapshot) -> some View {
        HStack(spacing: 12) {
            switch s.job.state {
            case "running", "analyzing":
                Button { Task { await model.jobAction(jobId, "pause") } } label: { Label("Pausieren", systemImage: "pause.fill") }
                    .buttonStyle(SecondaryButtonStyle())
                Button(role: .destructive) { confirmCancel = true } label: { Label("Abbrechen", systemImage: "xmark") }
                    .buttonStyle(SecondaryButtonStyle())
            case "paused", "interrupted", "needs_reauth", "created", "failed":
                Button { Task { await model.jobAction(jobId, "resume") } } label: { Label("Fortsetzen", systemImage: "play.fill") }
                    .buttonStyle(PrimaryButtonStyle())
                Button(role: .destructive) { confirmCancel = true } label: { Label("Abbrechen", systemImage: "xmark") }
                    .buttonStyle(SecondaryButtonStyle())
            case "completed_with_errors":
                Button { Task { await model.jobAction(jobId, "retry") } } label: {
                    Label("Fehlgeschlagene wiederholen", systemImage: "arrow.clockwise")
                }
                .buttonStyle(PrimaryButtonStyle())
            default:
                EmptyView()
            }
        }
        if let err = model.lastError { ErrorBanner(text: err) }
    }

    private func counts(_ s: JobSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionTitle(text: "Dateien")
            Card {
                Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 16) {
                    GridRow {
                        Metric(label: "Fotos", value: Fmt.number(s.photosDone))
                        Metric(label: "Videos", value: Fmt.number(s.videosDone))
                        Metric(label: "Live-Photo-Videos", value: Fmt.number(s.liveVideosDone))
                    }
                    GridRow {
                        Metric(label: "Bereits vorhanden", value: Fmt.number(s.skippedExisting))
                        Metric(label: "Duplikate", value: Fmt.number(s.duplicates))
                        Metric(label: "Fehlgeschlagen", value: Fmt.number(s.failed), tint: s.failed > 0 ? Theme.danger : .primary)
                    }
                    GridRow {
                        Metric(label: "Konflikte", value: Fmt.number(s.conflicts), tint: s.conflicts > 0 ? Theme.warning : .primary)
                        Metric(label: "Ausstehend", value: Fmt.number(s.pending))
                        Metric(label: "Gefunden", value: Fmt.number(s.totalFiles))
                    }
                }
                if s.failed + s.conflicts > 0 {
                    NavigationLink {
                        FileListView(jobId: jobId, state: s.failed > 0 ? "failed" : "skipped_conflict")
                    } label: {
                        Label("Fehlerbericht ansehen", systemImage: "list.bullet.rectangle")
                            .font(.subheadline.weight(.medium))
                    }
                }
            }
        }
    }

    private func speed(_ s: JobSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionTitle(text: "Geschwindigkeit")
            Card {
                HStack {
                    Metric(label: "Aktuell", value: Fmt.speed(s.speedBps))
                    Metric(label: "Durchschnitt", value: Fmt.speed(s.avgSpeedBps))
                    Metric(label: "Aktive Zeit", value: Fmt.duration(s.job.activeSeconds))
                }
            }
        }
    }

    private func current(_ live: LiveInfo) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionTitle(text: "In Bearbeitung")
            Card(padding: 14) {
                ForEach(live.currentFiles, id: \.path) { f in
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        Text(f.path).font(.caption.monospaced()).lineLimit(1).truncationMode(.middle)
                    }
                }
            }
        }
    }

    private func server(_ s: JobSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionTitle(text: "Server")
            Card {
                HStack {
                    Metric(label: "Verbindung", value: model.connection == .online ? "Online" : "Offline",
                           tint: model.connection == .online ? Theme.success : Theme.danger)
                    Metric(label: "Download", value: Fmt.fetchState(s.live?.fetchState ?? "idle"))
                    Metric(label: "Zwischenspeicher", value: Fmt.bytes(s.live?.stagingBytes))
                }
                if let st = model.status {
                    HStack {
                        Metric(label: "Freier Speicher", value: Fmt.bytes(st.disk.free))
                        Metric(label: "RAM frei", value: Fmt.bytes(st.memory.available))
                        Metric(label: "Last", value: st.load?.first.map { String(format: "%.2f", $0) } ?? "–")
                    }
                }
            }
        }
    }

    private var log: some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionTitle(text: "Protokoll")
            Card(padding: 14) {
                if events.isEmpty {
                    Text("Noch keine Einträge").font(.caption).foregroundStyle(Theme.textSecondary)
                }
                ForEach(events.prefix(30)) { e in
                    HStack(alignment: .top, spacing: 8) {
                        Circle().fill(e.level == "error" ? Theme.danger : e.level == "warning" ? Theme.warning : Theme.textSecondary)
                            .frame(width: 6, height: 6).padding(.top, 6)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(e.message).font(.caption)
                            Text(Fmt.date(e.ts)).font(.caption2).foregroundStyle(Theme.textSecondary)
                        }
                    }
                }
            }
        }
    }
}

struct FileListView: View {
    @Environment(AppModel.self) private var model
    let jobId: String
    @State var state: String
    @State private var rows: [FileRow] = []

    var body: some View {
        List {
            Picker("Status", selection: $state) {
                Text("Fehlgeschlagen").tag("failed")
                Text("Konflikte").tag("skipped_conflict")
                Text("Duplikate").tag("duplicate")
                Text("Übertragen").tag("done")
            }
            .pickerStyle(.segmented)
            .listRowBackground(Color.clear)
            ForEach(rows) { r in
                VStack(alignment: .leading, spacing: 4) {
                    Text(r.relPath).font(.callout.monospaced()).lineLimit(2)
                    HStack {
                        Text(Fmt.fileState(r.state)).foregroundStyle(Theme.stateColor(r.state))
                        if let s = r.size { Text("· \(Fmt.bytes(s))") }
                        if let v = r.verified { Text("· geprüft: \(v)") }
                    }
                    .font(.caption)
                    if let e = r.error { Text(e).font(.caption).foregroundStyle(Theme.textSecondary) }
                }
            }
            if rows.isEmpty { Text("Keine Einträge").foregroundStyle(Theme.textSecondary) }
        }
        .navigationTitle("Dateien")
        .task(id: state) { rows = (try? await model.api.files(jobId, state: state)) ?? [] }
    }
}
