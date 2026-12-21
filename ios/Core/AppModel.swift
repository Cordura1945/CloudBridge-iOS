import Foundation
import Observation
import SwiftUI
import UserNotifications

enum ConnectionState: Equatable {
    case notConfigured, connecting, online, offline(String)
}

@Observable
@MainActor
final class AppModel {
    let api = APIClient()

    var connection: ConnectionState = .notConfigured
    var status: ServerStatus?
    var providers: [ProviderInfo] = []
    var accounts: [Account] = []
    var jobs: [JobSnapshot] = []
    var settings: ServerSettings?
    var usage: [String: StorageUsage] = [:]
    var lastError: String?
    var selectedTab: Int = 0

    private var pollTask: Task<Void, Never>?
    private var knownStates: [String: String] = [:]

    var activeJob: JobSnapshot? { jobs.first { $0.isActive } }
    var finishedJobs: [JobSnapshot] { jobs.filter { !$0.isActive } }
    var sources: [Account] { accounts.filter(\.isSource) }
    var destinations: [Account] { accounts.filter(\.isDestination) }

    func account(_ id: String) -> Account? { accounts.first { $0.id == id } }

    // MARK: lifecycle

    func start() {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.refresh()
                let fast = self.activeJob != nil
                try? await Task.sleep(for: .seconds(fast ? 2 : 15))
            }
        }
    }

    func stop() {
        pollTask?.cancel()
        pollTask = nil
    }

    func refresh() async {
        guard api.isConfigured else {
            connection = .notConfigured
            return
        }
        if case .notConfigured = connection { connection = .connecting }
        do {
            async let s = api.status()
            async let a = api.accounts()
            async let j = api.jobs()
            let (st, acc, jb) = try await (s, a, j)
            status = st
            accounts = acc
            notifyTransitions(jb)
            withAnimation(.smooth) { jobs = jb }
            connection = .online
            if providers.isEmpty { providers = (try? await api.providers()) ?? [] }
            if settings == nil { settings = try? await api.settings() }
        } catch let e as APIError {
            connection = .offline(e.message)
        } catch {
            connection = .offline(error.localizedDescription)
        }
    }

    func refreshUsage() async {
        for acc in accounts where acc.isConnected {
            if let u = try? await api.usage(acc.id), u.total != nil || u.used != nil {
                usage[acc.id] = u
            }
        }
    }

    // MARK: server pairing

    func pair(url: String, token: String) async throws {
        guard let norm = APIClient.normalize(url), let base = URL(string: norm) else {
            throw APIError(status: 0, message: "Bitte eine gültige https-Adresse eingeben", code: nil)
        }
        _ = try await api.verify(base: base, token: token)
        UserDefaults.standard.set(norm, forKey: APIClient.urlKey)
        Keychain.set(token, for: APIClient.tokenKey)
        Keychain.delete(ServerSetup.pendingTokenKey)
        connection = .connecting
        await refresh()
        start()
    }

    func unpair() {
        stop()
        Keychain.delete(APIClient.tokenKey)
        UserDefaults.standard.removeObject(forKey: APIClient.urlKey)
        status = nil; accounts = []; jobs = []; settings = nil; providers = []
        connection = .notConfigured
    }

    // MARK: actions

    func perform(_ work: @escaping () async throws -> Void) async {
        do {
            try await work()
            lastError = nil
        } catch {
            lastError = (error as? APIError)?.message ?? error.localizedDescription
        }
        await refresh()
    }

    func jobAction(_ id: String, _ action: String) async {
        await perform { _ = try await self.api.jobAction(id, action) }
    }

    // MARK: notifications

    static func requestNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    private func notifyTransitions(_ new: [JobSnapshot]) {
        let enabled = UserDefaults.standard.object(forKey: "notifications_enabled") as? Bool ?? true
        for j in new {
            let old = knownStates[j.id]
            knownStates[j.id] = j.job.state
            guard enabled, let old, old != j.job.state else { continue }
            let text: String?
            switch j.job.state {
            case "completed": text = "Übertragung abgeschlossen: \(j.uploaded) Dateien übertragen."
            case "completed_with_errors": text = "Übertragung beendet, \(j.failed + j.conflicts) Dateien brauchen Aufmerksamkeit."
            case "needs_reauth": text = "Erneute Anmeldung erforderlich. Die Übertragung wartet."
            case "failed": text = "Übertragung fehlgeschlagen: \(j.job.error ?? "")"
            default: text = nil
            }
            if let text { Self.notify(title: "CloudBridge", body: text) }
        }
    }

    static func notify(title: String, body: String) {
        let c = UNMutableNotificationContent()
        c.title = title
        c.body = body
        c.sound = .default
        UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }

    /// Called from the background refresh task: one status check, notify on change.
    func backgroundCheck() async {
        let stored = UserDefaults.standard.dictionary(forKey: "job_states") as? [String: String] ?? [:]
        knownStates.merge(stored) { a, _ in a }
        await refresh()
        UserDefaults.standard.set(knownStates, forKey: "job_states")
    }
}
