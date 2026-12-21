import SwiftUI

struct StorageView: View {
    @Environment(AppModel.self) private var model
    @State private var showAdd = false
    @State private var loginAccount: Account?
    @State private var removeAccount: Account?

    var body: some View {
        NavigationStack {
            List {
                if model.accounts.isEmpty {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Verbinde zuerst iCloud Fotos als Quelle und Proton Drive als Ziel.")
                                .font(.subheadline)
                            Text("Anmeldedaten gehen direkt an deinen eigenen Server. Passwörter werden dort nur im Arbeitsspeicher gehalten.")
                                .font(.footnote).foregroundStyle(Theme.textSecondary)
                        }
                        .padding(.vertical, 6)
                    }
                }
                ForEach(groups, id: \.0) { title, accounts in
                    Section(title) {
                        ForEach(accounts) { acc in
                            NavigationLink {
                                AccountDetailView(accountId: acc.id)
                            } label: {
                                HStack(spacing: 12) {
                                    ProviderGlyph(provider: acc.provider, size: 32)
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(acc.label).font(.body.weight(.medium))
                                        Text(acc.username).font(.caption).foregroundStyle(Theme.textSecondary)
                                    }
                                    Spacer()
                                    StatePill(text: Fmt.accountState(acc.state), state: acc.state)
                                }
                            }
                            .swipeActions {
                                Button("Trennen", role: .destructive) { removeAccount = acc }
                            }
                        }
                    }
                }
            }
            .screenBackground()
            .navigationTitle("Cloud-Speicher")
            .toolbar {
                Button { showAdd = true } label: { Image(systemName: "plus") }
                    .accessibilityLabel("Konto hinzufügen")
            }
            .sheet(isPresented: $showAdd) {
                AddAccountView { acc in loginAccount = acc }
            }
            .sheet(item: $loginAccount) { acc in LoginView(account: acc) }
            .confirmationDialog("Konto trennen?", isPresented: Binding(get: { removeAccount != nil }, set: { if !$0 { removeAccount = nil } }),
                                titleVisibility: .visible, presenting: removeAccount) { acc in
                Button("\(acc.label) trennen", role: .destructive) {
                    Task { await model.perform { try await model.api.removeAccount(acc.id) } }
                }
            } message: { _ in
                Text("Sitzung und gespeicherte Anmeldedaten werden vom Server entfernt. Dateien in der Cloud bleiben unverändert.")
            }
            .refreshable { await model.refresh() }
        }
    }

    private var groups: [(String, [Account])] {
        let src = model.accounts.filter { $0.isSource && !$0.isDestination }
        let dst = model.accounts.filter { $0.isDestination && !$0.isSource }
        let both = model.accounts.filter { $0.isSource && $0.isDestination }
        return [("Quellen", src), ("Ziele", dst), ("Server-Ordner", both)].filter { !$0.1.isEmpty }
    }
}

struct AddAccountView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    var onCreated: (Account) -> Void
    @State private var provider = "icloud_photos"
    @State private var username = ""
    @State private var label = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("Anbieter") {
                    Picker("Anbieter", selection: $provider) {
                        ForEach(model.providers.filter { $0.kind != "local" }) { p in Text(p.name).tag(p.kind) }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                Section {
                    TextField(provider == "icloud_photos" ? "Apple-ID (E-Mail)" : "Proton-E-Mail", text: $username)
                        .keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                    TextField("Bezeichnung (optional)", text: $label)
                } footer: {
                    Text(footer)
                }
                if let error { Section { ErrorBanner(text: error) } }
            }
            .navigationTitle("Konto hinzufügen")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Abbrechen") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Weiter") { Task { await create() } }.disabled(username.isEmpty || busy)
                }
            }
        }
    }

    private var footer: String {
        switch provider {
        case "icloud_photos":
            return "Mit „Erweitertem Datenschutz“ muss auf dem iPhone „Auf iCloud-Daten im Web zugreifen“ aktiv sein."
        case "proton_cli":
            return "Offizielle Proton-CLI. Anmeldung über einen Link im Browser."
        case "proton_rclone":
            return "Inoffizielle rclone-Anbindung, Anmeldung mit Passwort und 2FA-Code. Alternative, falls die offizielle CLI nicht funktioniert."
        default:
            return ""
        }
    }

    private func create() async {
        busy = true
        defer { busy = false }
        do {
            let name = model.providers.first { $0.kind == provider }?.name ?? provider
            let acc = try await model.api.addAccount(provider: provider, label: label.isEmpty ? name : label, username: username)
            await model.refresh()
            dismiss()
            try? await Task.sleep(for: .milliseconds(400))
            onCreated(acc)
        } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }
}

struct LoginView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    let account: Account
    @State private var fields: [String: String] = [:]
    @State private var code = ""
    @State private var result: LoginResult?
    @State private var busy = false
    @State private var error: String?

    private var provider: ProviderInfo? { model.providers.first { $0.kind == account.provider } }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack(spacing: 12) {
                        ProviderGlyph(provider: account.provider)
                        VStack(alignment: .leading) {
                            Text(account.label).font(.headline)
                            Text(account.username).font(.caption).foregroundStyle(Theme.textSecondary)
                        }
                    }
                }
                switch result?.state {
                case "needs_mfa", "needs_input":
                    Section {
                        if let m = result?.message { Text(m).font(.footnote) }
                        TextField("Code", text: $code)
                            .keyboardType(result?.state == "needs_mfa" ? .numberPad : .default)
                            .textContentType(.oneTimeCode)
                            .font(.system(.title2, design: .monospaced))
                        Button("Bestätigen") { Task { await submit() } }.disabled(code.isEmpty || busy)
                    } header: { Text("Zwei-Faktor-Bestätigung") }
                case "needs_browser":
                    Section {
                        Text(result?.message ?? "").font(.footnote)
                        if let s = result?.url, let u = URL(string: s) {
                            Button("Anmeldeseite öffnen") { openURL(u) }
                        }
                        Button("Anmeldung prüfen") { Task { await submit() } }.disabled(busy)
                    } header: { Text("Anmeldung im Browser") }
                case "connected":
                    Section {
                        Label(result?.message ?? "Verbunden", systemImage: "checkmark.circle.fill")
                            .foregroundStyle(Theme.success)
                    }
                default:
                    if let p = provider, !p.loginFields.isEmpty {
                        Section {
                            ForEach(p.loginFields, id: \.key) { f in
                                if f.secure {
                                    SecureField(f.label, text: binding(f.key))
                                } else {
                                    TextField(f.label, text: binding(f.key)).keyboardType(.numberPad)
                                }
                            }
                        } footer: {
                            Text("Wird verschlüsselt (HTTPS) an deinen Server übertragen und dort nur im Arbeitsspeicher gehalten. Nicht auf dem iPhone gespeichert.")
                        }
                    }
                    Section {
                        Button { Task { await login() } } label: {
                            HStack { Text("Anmelden"); Spacer(); if busy { ProgressView() } }
                        }
                        .disabled(busy)
                    }
                }
                if let error { Section { ErrorBanner(text: error) } }
                if let r = result, r.state == "error" { Section { ErrorBanner(text: r.message) } }
            }
            .navigationTitle("Anmelden")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(result?.state == "connected" ? "Fertig" : "Schließen") {
                        fields = [:]
                        dismiss()
                        Task { await model.refresh() }
                    }
                }
            }
            .interactiveDismissDisabled(busy)
        }
    }

    private func binding(_ key: String) -> Binding<String> {
        Binding(get: { fields[key, default: ""] }, set: { fields[key] = $0 })
    }

    private func login() async {
        busy = true; error = nil
        defer { busy = false }
        do {
            result = try await model.api.login(account.id, fields: fields.filter { !$0.value.isEmpty })
            fields = [:] // never keep secrets in memory longer than needed
        } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }

    private func submit() async {
        busy = true; error = nil
        defer { busy = false }
        do {
            result = try await model.api.submitCode(account.id, code: code)
            code = ""
        } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }
}

struct AccountDetailView: View {
    @Environment(AppModel.self) private var model
    let accountId: String
    @State private var albums: [String]?
    @State private var usage: StorageUsage?
    @State private var showLogin = false
    @State private var loading = false
    @State private var error: String?

    var body: some View {
        let acc = model.account(accountId)
        List {
            if let acc {
                Section {
                    LabeledContent("Anbieter", value: acc.providerName)
                    LabeledContent("Konto", value: acc.username)
                    LabeledContent("Status") { StatePill(text: Fmt.accountState(acc.state), state: acc.state) }
                    if let d = acc.detail, !d.isEmpty { Text(d).font(.footnote).foregroundStyle(Theme.textSecondary) }
                    if let u = usage {
                        if let used = u.used { LabeledContent("Belegt", value: Fmt.bytes(used)) }
                        if let free = u.free { LabeledContent("Frei", value: Fmt.bytes(free)) }
                    }
                }
                Section {
                    Button(acc.isConnected ? "Erneut anmelden" : "Anmelden") { showLogin = true }
                    Button("Verbindung prüfen") {
                        Task { await model.perform { _ = try await model.api.check(acc.id) } }
                    }
                }
                if acc.isSource && acc.isConnected {
                    Section("Alben") {
                        if let albums {
                            ForEach(albums, id: \.self) { Text($0) }
                            if albums.isEmpty { Text("Keine Alben gefunden").foregroundStyle(Theme.textSecondary) }
                        } else {
                            Button { Task { await loadAlbums() } } label: {
                                HStack { Text("Alben laden"); Spacer(); if loading { ProgressView() } }
                            }
                        }
                    }
                }
                if acc.isDestination && acc.isConnected {
                    Section {
                        NavigationLink("Dateien durchsuchen") { BrowseView(accountId: acc.id, path: "/") }
                    }
                }
                if let error { Section { ErrorBanner(text: error) } }
            }
        }
        .navigationTitle(acc?.label ?? "Konto")
        .sheet(isPresented: $showLogin) { if let acc { LoginView(account: acc) } }
        .task { usage = try? await model.api.usage(accountId) }
    }

    private func loadAlbums() async {
        loading = true
        defer { loading = false }
        do { albums = try await model.api.albums(accountId) } catch {
            self.error = (error as? APIError)?.message ?? error.localizedDescription
        }
    }
}

struct BrowseView: View {
    @Environment(AppModel.self) private var model
    let accountId: String
    let path: String
    @State private var entries: [BrowseEntry]?
    @State private var error: String?

    var body: some View {
        List {
            if let entries {
                ForEach(entries) { e in
                    if e.isDir {
                        NavigationLink {
                            BrowseView(accountId: accountId, path: (path == "/" ? "" : path) + "/" + e.name)
                        } label: { Label(e.name, systemImage: "folder") }
                    } else {
                        HStack {
                            Label(e.name, systemImage: "doc")
                            Spacer()
                            Text(Fmt.bytes(e.size)).font(.caption).foregroundStyle(Theme.textSecondary)
                        }
                    }
                }
                if entries.isEmpty { Text("Leer").foregroundStyle(Theme.textSecondary) }
            } else if let error {
                ErrorBanner(text: error)
            } else {
                ProgressView()
            }
        }
        .navigationTitle(path == "/" ? "Ordner" : String(path.split(separator: "/").last ?? ""))
        .task {
            do { entries = try await model.api.browse(accountId, path: path) } catch {
                self.error = (error as? APIError)?.message ?? error.localizedDescription
            }
        }
    }
}
