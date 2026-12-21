import SwiftUI
import UIKit

struct OnboardingView: View {
    @State private var showSetup = false
    @State private var showConnect = false
    @State private var appear = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Spacer()
                VStack(spacing: 22) {
                    BridgeMark()
                        .frame(width: 96, height: 96)
                        .scaleEffect(appear ? 1 : 0.9)
                        .opacity(appear ? 1 : 0)
                    VStack(spacing: 10) {
                        Text("CloudBridge")
                            .font(.system(size: 34, weight: .bold, design: .rounded))
                        Text("Kopiert deine Fotos direkt von Cloud zu Cloud. Ein eigener Server erledigt die Arbeit, das iPhone steuert nur.")
                            .font(.body)
                            .multilineTextAlignment(.center)
                            .foregroundStyle(Theme.textSecondary)
                            .padding(.horizontal, 28)
                    }
                    .opacity(appear ? 1 : 0)
                    .offset(y: appear ? 0 : 8)
                }
                Spacer()
                VStack(spacing: 12) {
                    Button("Neuen Server einrichten") { showSetup = true }
                        .buttonStyle(PrimaryButtonStyle())
                    Button("Mit vorhandenem Server verbinden") { showConnect = true }
                        .buttonStyle(SecondaryButtonStyle())
                    Label("Kopiert nur – löscht nie etwas in der Quelle.", systemImage: "lock.shield")
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                        .padding(.top, 6)
                }
                .padding(.horizontal, 24)
                .padding(.bottom, 24)
            }
            .background(Theme.canvas.ignoresSafeArea())
            .sheet(isPresented: $showSetup) { ServerSetupView() }
            .sheet(isPresented: $showConnect) { ConnectServerView() }
            .onAppear { withAnimation(.smooth(duration: 0.8)) { appear = true } }
        }
    }
}

/// The CloudBridge mark: two nodes joined by an arc.
struct BridgeMark: View {
    var body: some View {
        GeometryReader { geo in
            let s = geo.size.width
            ZStack {
                RoundedRectangle(cornerRadius: s * 0.24, style: .continuous)
                    .fill(LinearGradient(colors: [Color(light: 0x14204A, dark: 0x1A2550), Color(light: 0x2445D6, dark: 0x3552E0)],
                                         startPoint: .topLeading, endPoint: .bottomTrailing))
                Path { p in
                    p.move(to: CGPoint(x: s * 0.24, y: s * 0.64))
                    p.addQuadCurve(to: CGPoint(x: s * 0.76, y: s * 0.64), control: CGPoint(x: s * 0.5, y: s * 0.18))
                }
                .stroke(.white, style: StrokeStyle(lineWidth: s * 0.075, lineCap: .round))
                Circle().fill(.white).frame(width: s * 0.17).position(x: s * 0.24, y: s * 0.64)
                Circle().fill(Color(light: 0x9DB0FF, dark: 0x9DB0FF)).frame(width: s * 0.17).position(x: s * 0.76, y: s * 0.64)
            }
        }
    }
}

struct ConnectServerView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var url = ""
    @State private var token = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("https://1-2-3-4.sslip.io", text: $url)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("API-Token", text: $token)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                } header: {
                    Text("Server")
                } footer: {
                    Text("Nur https-Verbindungen. Das Token wird ausschließlich in der Keychain dieses iPhones gespeichert.")
                }
                if let error { Section { ErrorBanner(text: error) } }
                Section {
                    Button {
                        Task { await connect() }
                    } label: {
                        HStack { Text("Verbinden"); Spacer(); if busy { ProgressView() } }
                    }
                    .disabled(busy || url.isEmpty || token.isEmpty)
                }
            }
            .navigationTitle("Server verbinden")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Abbrechen") { dismiss() } } }
            .onAppear {
                if token.isEmpty, let pending = Keychain.get(ServerSetup.pendingTokenKey) { token = pending }
            }
        }
    }

    private func connect() async {
        busy = true
        defer { busy = false }
        do {
            try await model.pair(url: url, token: token.trimmingCharacters(in: .whitespacesAndNewlines))
            dismiss()
        } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }
}

struct ServerSetupView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var githubToken = ""
    @State private var repo = "Cordura1945/CloudBridge-iOS"
    @State private var token = Keychain.get(ServerSetup.pendingTokenKey) ?? ServerSetup.newToken()
    @State private var copied = false
    @State private var ip = ""
    @State private var showConnect = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    step(1, "Server anlegen", "Bei einem Cloud-Anbieter (z. B. Hetzner, Oracle Free Tier) einen Server mit Ubuntu 24.04 erstellen. Mindestens 2 GB RAM und 40 GB Festplatte.")
                    step(2, "Lesezugriff auf GitHub", "Nur nötig, wenn das Repository privat ist: auf github.com ein Fine-grained Token anlegen, nur Repository CloudBridge-iOS, Berechtigung Contents: Read-only, Ablauf 7 Tage. Bei einem öffentlichen Repository das Feld leer lassen.")
                }
                Section("GitHub") {
                    TextField("Repository (Benutzer/Name)", text: $repo)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Read-only Token (nur bei privatem Repo)", text: $githubToken)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                }
                Section {
                    step(3, "Konfiguration kopieren", "Beim Erstellen des Servers unter „Cloud config“ bzw. „User data“ einfügen.")
                    Button {
                        Keychain.set(token, for: ServerSetup.pendingTokenKey)
                        UIPasteboard.general.setItems(
                            [["public.utf8-plain-text": ServerSetup.cloudInit(tokenHash: ServerSetup.sha256Hex(token),
                                                                               githubToken: githubToken.trimmingCharacters(in: .whitespacesAndNewlines),
                                                                               repo: repo.trimmingCharacters(in: .whitespacesAndNewlines))]],
                            options: [.expirationDate: Date().addingTimeInterval(600), .localOnly: true])
                        withAnimation { copied = true }
                    } label: {
                        Label(copied ? "Kopiert (10 Min. gültig)" : "Cloud-Config kopieren",
                              systemImage: copied ? "checkmark" : "doc.on.doc")
                    }
                    .disabled(repo.isEmpty)
                } footer: {
                    Text("Enthält nur den Hash deines App-Tokens. Das Token selbst bleibt auf diesem iPhone.")
                }
                Section {
                    step(4, "Verbinden", "Nach ca. 10 Minuten die IPv4-Adresse des Servers eingeben.")
                    TextField("IPv4-Adresse, z. B. 203.0.113.7", text: $ip)
                        .keyboardType(.numbersAndPunctuation)
                    Button("Weiter zur Verbindung") {
                        Keychain.set(token, for: ServerSetup.pendingTokenKey)
                        showConnect = true
                    }
                    .disabled(ServerSetup.sslipHost(for: ip) == nil)
                }
            }
            .navigationTitle("Server einrichten")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Schließen") { dismiss() } } }
            .sheet(isPresented: $showConnect) {
                PrefilledConnect(url: ServerSetup.sslipHost(for: ip) ?? "", token: token)
            }
        }
    }

    private func step(_ n: Int, _ title: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Text("\(n)")
                .font(.system(.footnote, design: .rounded).weight(.bold))
                .frame(width: 24, height: 24)
                .background(Theme.accentSoft, in: Circle())
                .foregroundStyle(Theme.accent)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.subheadline.weight(.semibold))
                Text(text).font(.footnote).foregroundStyle(Theme.textSecondary)
            }
        }
        .padding(.vertical, 4)
    }
}

private struct PrefilledConnect: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let url: String
    let token: String
    @State private var error: String?
    @State private var busy = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                Text(url).font(.callout.monospaced()).foregroundStyle(Theme.textSecondary)
                if let error { ErrorBanner(text: error) }
                Button {
                    Task {
                        busy = true
                        defer { busy = false }
                        do { try await model.pair(url: url, token: token); dismiss() } catch {
                            self.error = (error as? APIError)?.message ?? error.localizedDescription
                        }
                    }
                } label: { busy ? AnyView(ProgressView().tint(.white)) : AnyView(Text("Verbindung prüfen")) }
                .buttonStyle(PrimaryButtonStyle())
                Text("Falls der Server noch startet: einige Minuten warten und erneut versuchen.")
                    .font(.footnote).foregroundStyle(Theme.textSecondary).multilineTextAlignment(.center)
                Spacer()
            }
            .padding(24)
            .navigationTitle("Verbinden")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Zurück") { dismiss() } } }
        }
        .presentationDetents([.medium])
    }
}
