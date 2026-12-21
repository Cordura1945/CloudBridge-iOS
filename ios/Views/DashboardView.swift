import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    ConnectionHeader()

                    if let job = model.activeJob ?? model.jobs.first(where: { $0.job.state == "needs_reauth" || $0.job.state == "interrupted" }) {
                        SectionTitle(text: "Aktive Übertragung")
                        NavigationLink(value: job.id) { ActiveJobCard(snap: job) }
                            .buttonStyle(.plain)
                    }

                    SectionTitle(text: "Cloud-Speicher")
                    if model.accounts.isEmpty {
                        Card {
                            Text("Noch keine Konten verbunden.").foregroundStyle(Theme.textSecondary)
                            Button("Konto hinzufügen") { model.selectedTab = 1 }
                                .buttonStyle(SecondaryButtonStyle())
                        }
                    } else {
                        VStack(spacing: 10) {
                            ForEach(model.accounts) { acc in AccountRow(account: acc, usage: model.usage[acc.id]) }
                        }
                    }

                    if model.activeJob == nil {
                        Button {
                            model.selectedTab = 2
                        } label: {
                            Label("Neue Übertragung", systemImage: "arrow.left.arrow.right")
                        }
                        .buttonStyle(PrimaryButtonStyle())
                    }

                    let recent = model.finishedJobs.prefix(3)
                    if !recent.isEmpty {
                        SectionTitle(text: "Zuletzt")
                        VStack(spacing: 10) {
                            ForEach(Array(recent)) { j in
                                NavigationLink(value: j.id) { HistoryRow(snap: j) }.buttonStyle(.plain)
                            }
                        }
                    }
                }
                .padding(20)
            }
            .screenBackground()
            .navigationTitle("Übersicht")
            .navigationDestination(for: String.self) { id in LiveTransferView(jobId: id) }
            .refreshable {
                await model.refresh()
                await model.refreshUsage()
            }
            .task { await model.refreshUsage() }
        }
    }
}

struct ConnectionHeader: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Card(padding: 16) {
            HStack(spacing: 12) {
                switch model.connection {
                case .online:
                    StatusDot(state: "connected")
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Server verbunden").font(.subheadline.weight(.semibold))
                        if let s = model.status {
                            Text("\(Fmt.bytes(s.disk.free)) frei · v\(s.version)")
                                .font(.caption).foregroundStyle(Theme.textSecondary)
                        }
                    }
                case .connecting:
                    ProgressView()
                    Text("Verbinde …").font(.subheadline)
                case .offline(let msg):
                    StatusDot(state: "error")
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Server nicht erreichbar").font(.subheadline.weight(.semibold))
                        Text(msg).font(.caption).foregroundStyle(Theme.textSecondary).lineLimit(2)
                    }
                case .notConfigured:
                    Text("Kein Server").font(.subheadline)
                }
                Spacer()
                if let s = model.status, !(s.tools.icloudpd && (s.tools.protonCli || s.tools.rclone)) {
                    Image(systemName: "wrench.and.screwdriver").foregroundStyle(Theme.warning)
                }
            }
        }
    }
}

struct AccountRow: View {
    let account: Account
    let usage: StorageUsage?

    var body: some View {
        Card(padding: 14) {
            HStack(spacing: 12) {
                ProviderGlyph(provider: account.provider)
                VStack(alignment: .leading, spacing: 3) {
                    Text(account.label).font(.subheadline.weight(.semibold))
                    Text(account.username).font(.caption).foregroundStyle(Theme.textSecondary).lineLimit(1)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 4) {
                    StatePill(text: Fmt.accountState(account.state), state: account.state)
                    if let u = usage, let used = u.used {
                        Text(u.total.map { "\(Fmt.bytes(used)) von \(Fmt.bytes($0))" } ?? Fmt.bytes(used))
                            .font(.caption2).foregroundStyle(Theme.textSecondary)
                    }
                }
            }
        }
    }
}

struct ActiveJobCard: View {
    @Environment(AppModel.self) private var model
    let snap: JobSnapshot

    var body: some View {
        Card {
            HStack {
                StatePill(text: Fmt.jobState(snap.job.state), state: snap.job.state)
                Spacer()
                Text(String(format: "%.1f %%", snap.percent))
                    .font(.system(.title2, design: .rounded).weight(.bold)).monospacedDigit()
                    .contentTransition(.numericText())
            }
            ProgressBar(value: snap.percent / 100)
            HStack {
                Metric(label: "Dateien", value: "\(Fmt.number(snap.finishedFiles)) / \(Fmt.number(snap.totalFiles))")
                Metric(label: "Tempo", value: Fmt.speed(snap.speedBps))
                Metric(label: "Restzeit", value: Fmt.duration(snap.etaSeconds))
            }
            if let reauth = snap.live?.needsReauth ?? (snap.job.state == "needs_reauth" ? snap.job.error : nil) {
                ErrorBanner(text: reauth)
            }
            HStack {
                Text("\(model.account(snap.job.sourceAccount)?.label ?? "Quelle") → \(model.account(snap.job.destAccount)?.label ?? "Ziel")")
                    .font(.caption).foregroundStyle(Theme.textSecondary)
                Spacer()
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(Theme.textSecondary)
            }
        }
    }
}
