import Foundation

struct APIError: LocalizedError {
    let status: Int
    let message: String
    let code: String?
    var errorDescription: String? { message }
    var needsReauth: Bool { code == "needs_reauth" }
}

/// HTTPS client for the CloudBridge backend. The token comes from the Keychain.
final class APIClient {
    static let tokenKey = "api_token"
    static let urlKey = "server_url"

    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    init() {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 60
        cfg.httpCookieStorage = nil
        cfg.urlCache = nil
        session = URLSession(configuration: cfg)
        decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
    }

    var baseURL: URL? {
        guard let s = UserDefaults.standard.string(forKey: Self.urlKey), let u = URL(string: s),
              u.scheme == "https" else { return nil }
        return u
    }

    var isConfigured: Bool { baseURL != nil && Keychain.get(Self.tokenKey) != nil }

    static func normalize(_ raw: String) -> String? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { return nil }
        if !s.contains("://") { s = "https://" + s }
        while s.hasSuffix("/") { s.removeLast() }
        guard let u = URL(string: s), u.scheme == "https", u.host != nil else { return nil }
        return s
    }

    // MARK: - Core

    private func request(_ method: String, _ path: String, body: Data? = nil,
                         token: String? = nil, base: URL? = nil) async throws -> Data {
        guard let base = base ?? baseURL else {
            throw APIError(status: 0, message: "Keine Server-Adresse eingerichtet", code: nil)
        }
        guard let url = URL(string: base.absoluteString + path) else {
            throw APIError(status: 0, message: "Ungültige Adresse", code: nil)
        }
        var req = URLRequest(url: url)
        req.httpMethod = method
        if let tok = token ?? Keychain.get(Self.tokenKey) {
            req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, resp): (Data, URLResponse)
        do {
            (data, resp) = try await session.data(for: req)
        } catch {
            throw APIError(status: 0, message: "Server nicht erreichbar (\(error.localizedDescription))", code: nil)
        }
        let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            struct Err: Decodable { let error: String; let code: String? }
            let e = try? JSONDecoder().decode(Err.self, from: data)
            let fallback = status == 401 ? "Token ungültig" : "Serverfehler \(status)"
            throw APIError(status: status, message: e?.error ?? fallback, code: e?.code)
        }
        return data
    }

    private func get<T: Decodable>(_ path: String) async throws -> T {
        try decoder.decode(T.self, from: try await request("GET", path))
    }

    private func send<T: Decodable, B: Encodable>(_ method: String, _ path: String, _ body: B) async throws -> T {
        let data = try await request(method, path, body: try encoder.encode(body))
        return try decoder.decode(T.self, from: data)
    }

    private struct Empty: Codable {}

    // MARK: - Endpoints

    func health(base: URL) async throws -> Bool {
        struct H: Decodable { let ok: Bool }
        let data = try await request("GET", "/api/v1/health", base: base)
        return (try? decoder.decode(H.self, from: data))?.ok ?? false
    }

    func verify(base: URL, token: String) async throws -> ServerStatus {
        let data = try await request("GET", "/api/v1/status", token: token, base: base)
        return try decoder.decode(ServerStatus.self, from: data)
    }

    func status() async throws -> ServerStatus { try await get("/api/v1/status") }
    func providers() async throws -> [ProviderInfo] { try await get("/api/v1/providers") }
    func accounts() async throws -> [Account] { try await get("/api/v1/accounts") }

    func addAccount(provider: String, label: String, username: String) async throws -> Account {
        struct B: Encodable { let provider: String; let label: String; let username: String }
        return try await send("POST", "/api/v1/accounts", B(provider: provider, label: label, username: username))
    }

    func login(_ id: String, fields: [String: String]) async throws -> LoginResult {
        try await send("POST", "/api/v1/accounts/\(id)/login", fields)
    }

    func submitCode(_ id: String, code: String) async throws -> LoginResult {
        try await send("POST", "/api/v1/accounts/\(id)/code", ["code": code])
    }

    func check(_ id: String) async throws -> LoginResult {
        try await send("POST", "/api/v1/accounts/\(id)/check", Empty())
    }

    func removeAccount(_ id: String) async throws {
        _ = try await request("DELETE", "/api/v1/accounts/\(id)")
    }

    func albums(_ id: String) async throws -> [String] { try await get("/api/v1/accounts/\(id)/albums") }

    func usage(_ id: String) async throws -> StorageUsage { try await get("/api/v1/accounts/\(id)/usage") }

    func browse(_ id: String, path: String) async throws -> [BrowseEntry] {
        let p = path.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "/"
        return try await get("/api/v1/accounts/\(id)/browse?path=\(p)")
    }

    func jobs() async throws -> [JobSnapshot] { try await get("/api/v1/jobs") }
    func job(_ id: String) async throws -> JobSnapshot { try await get("/api/v1/jobs/\(id)") }

    func createJob(_ r: NewJobRequest) async throws -> JobSnapshot { try await send("POST", "/api/v1/jobs", r) }

    func jobAction(_ id: String, _ action: String) async throws -> JobSnapshot {
        try await send("POST", "/api/v1/jobs/\(id)/\(action)", Empty())
    }

    func files(_ id: String, state: String?) async throws -> [FileRow] {
        try await get("/api/v1/jobs/\(id)/files?limit=500" + (state.map { "&state=\($0)" } ?? ""))
    }

    func events(_ id: String) async throws -> [EventRow] { try await get("/api/v1/jobs/\(id)/events") }
    func report(_ id: String) async throws -> JobReport { try await get("/api/v1/jobs/\(id)/report") }
    func settings() async throws -> ServerSettings { try await get("/api/v1/settings") }

    func saveSettings(_ s: ServerSettings) async throws -> ServerSettings {
        try await send("PUT", "/api/v1/settings", s)
    }

    func purgeSessions() async throws {
        _ = try await request("POST", "/api/v1/sessions/purge", body: Data("{}".utf8))
    }
}
