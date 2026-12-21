import Foundation

struct ServerStatus: Codable {
    struct Disk: Codable { let total: Int64; let used: Int64; let free: Int64 }
    struct Memory: Codable { let total: Int64?; let available: Int64? }
    struct Tools: Codable { let icloudpd: Bool; let protonCli: Bool; let rclone: Bool }
    let version: String
    let uptimeSeconds: Double
    let disk: Disk
    let memory: Memory
    let load: [Double]?
    let cpus: Int?
    let activeJob: String?
    let tools: Tools
}

struct LoginField: Codable, Hashable {
    let key: String
    let label: String
    let secure: Bool
}

struct ProviderInfo: Codable, Identifiable, Hashable {
    let kind: String
    let name: String
    let roles: [String]
    let loginFields: [LoginField]
    var id: String { kind }
}

struct Account: Codable, Identifiable, Hashable {
    let id: String
    let provider: String
    let label: String
    let username: String
    let state: String
    let detail: String?
    let created: Double
    let providerName: String
    let roles: [String]

    var isSource: Bool { roles.contains("source") }
    var isDestination: Bool { roles.contains("destination") }
    var isConnected: Bool { state == "connected" }
}

struct LoginResult: Codable {
    let state: String
    let message: String
    let url: String?
}

struct StorageUsage: Codable {
    let total: Int64?
    let used: Int64?
    let free: Int64?
}

struct BrowseEntry: Codable, Identifiable, Hashable {
    let name: String
    let isDir: Bool
    let size: Int64?
    var id: String { name }
}

struct Selection: Codable, Hashable {
    var mode: String
    var albums: [String]?
    var count: Int?
}

struct Job: Codable, Hashable {
    let id: String
    let sourceAccount: String
    let destAccount: String
    let destFolder: String
    let selection: Selection
    let organization: String
    let duplicatePolicy: String
    let state: String
    let created: Double
    let started: Double?
    let finished: Double?
    let activeSeconds: Double
    let inventoryDone: Int
    let error: String?
}

struct LiveInfo: Codable, Hashable {
    struct Current: Codable, Hashable { let path: String; let since: Double }
    let phase: String
    let fetchState: String
    let stagingBytes: Int64
    let speedBps: Double
    let avgSpeedBps: Double
    let currentFiles: [Current]
    let needsReauth: String?
}

struct JobSnapshot: Codable, Identifiable, Hashable {
    let job: Job
    let totalFiles: Int
    let finishedFiles: Int
    let percent: Double
    let bytesDone: Int64
    let bytesTotalEstimate: Double
    let photosDone: Int
    let videosDone: Int
    let liveVideosDone: Int
    let otherDone: Int
    let uploaded: Int
    let skippedExisting: Int
    let duplicates: Int
    let conflicts: Int
    let failed: Int
    let pending: Int
    let speedBps: Double
    let avgSpeedBps: Double
    let etaSeconds: Double?
    let live: LiveInfo?

    var id: String { job.id }
    var isActive: Bool { ["running", "analyzing", "paused"].contains(job.state) }
    var isFinished: Bool { ["completed", "completed_with_errors", "cancelled", "failed"].contains(job.state) }
}

struct FileRow: Codable, Identifiable, Hashable {
    let relPath: String
    let kind: String
    let size: Int64?
    let state: String
    let error: String?
    let verified: String?
    let remotePath: String?
    var id: String { relPath }
}

struct EventRow: Codable, Identifiable, Hashable {
    let id: Int
    let ts: Double
    let level: String
    let message: String
}

struct JobReport: Codable {
    struct Problem: Codable, Hashable, Identifiable {
        let relPath: String
        let state: String
        let error: String?
        var id: String { relPath }
    }
    let jobId: String
    let state: String
    let sourceFilesFound: Int
    let transferred: Int
    let alreadyPresent: Int
    let duplicatesSkipped: Int
    let conflictsNotOverwritten: Int
    let failed: Int
    let notDelivered: Int
    let bytesTransferred: Int64
    let photos: Int
    let videos: Int
    let livePhotoVideos: Int
    let wallSeconds: Double
    let activeSeconds: Double
    let verification: [String: Int]
    let problems: [Problem]
}

struct ServerSettings: Codable, Equatable {
    var parallelUploads: Int
    var stagingLimitGb: Double
    var duplicatePolicy: String
    var skipIdenticalContent: Bool
    var verifySampleEvery: Int
}

struct NewJobRequest: Encodable {
    let source: String
    let destination: String
    let destFolder: String
    let selection: Selection
    let organization: String
    let duplicatePolicy: String
    let start: Bool
}
