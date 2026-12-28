import Foundation

enum ProbeState: String, Codable, Sendable { case ok, draining, unavailable }

struct HealthProbe: Decodable, Sendable {
    let service: String
    let profile: String
    let status: String
    let unix_ms: Int64

    func state(path: String, status code: Int) throws -> ProbeState {
        guard service == "release-control-plane", profile == "linux-backend-ga" else { throw ConsoleError.wrongScope }
        guard (1...253_402_300_799_999).contains(unix_ms) else { throw ConsoleError.invalid }
        switch (path, code, status) {
        case ("/healthz", 200, "ok"), ("/readyz", 200, "ready"): return .ok
        case ("/readyz", 503, "draining"): return .draining
        default: throw ConsoleError.invalid
        }
    }
}

enum Decision: String, Codable, Sendable {
    case pending, approved, rejected
    var label: String {
        switch self {
        case .pending: "待审批"
        case .approved: "已通过"
        case .rejected: "已拒绝"
        }
    }
}

struct ReviewEntry: Codable, Sendable, Equatable {
    let revisionID: Int64
    let version: String
    let configRevision: Int64
    let updated: Int64
    let decision: Decision

    enum CodingKeys: String, CodingKey {
        case revisionID = "revision_id", version, configRevision = "config_revision"
        case updated = "updated_unix_ms", decision
    }

    var valid: Bool {
        revisionID > 0 && configRevision >= 0 && (0...253_402_300_799_999).contains(updated)
            && (1...128).contains(version.utf8.count) && version.unicodeScalars.allSatisfy {
                (33...126).contains($0.value) || CharacterSet.alphanumerics.contains($0)
            }
    }
}

struct ReviewPage: Decodable, Equatable, Sendable {
    let app: String
    let channel: String
    let entry: ReviewEntry?
    let canDecide: Bool
    let time: Int64

    enum CodingKeys: String, CodingKey {
        case schema, app, channel, entry, canDecide = "can_decide", time = "unix_ms"
    }

    init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        guard try fields.decode(String.self, forKey: .schema) == "nebula.release.review.v1" else {
            throw ConsoleError.invalid
        }
        app = try fields.decode(String.self, forKey: .app)
        channel = try fields.decode(String.self, forKey: .channel)
        canDecide = try fields.decode(Bool.self, forKey: .canDecide)
        time = try fields.decode(Int64.self, forKey: .time)
        entry = try fields.decode(ReviewEntry?.self, forKey: .entry)
        guard Snapshot.segment(app), Snapshot.segment(channel), (1...253_402_300_799_999).contains(time),
              entry?.valid != false else { throw ConsoleError.invalid }
    }

    static func decode(_ data: Data, app: String, channel: String) throws -> Self {
        guard let page = try? JSONDecoder().decode(Self.self, from: data) else { throw ConsoleError.invalid }
        guard page.app == app, page.channel == channel else { throw ConsoleError.wrongScope }
        return page
    }
}

enum ReviewReason: String, CaseIterable, Identifiable, Sendable {
    case verified = "checks_verified", evidence = "missing_evidence", risk = "change_risk"
    var id: String { rawValue }
    var decision: Decision { self == .verified ? .approved : .rejected }
    var label: String {
        switch self {
        case .verified: "通过 · 已核验变更与配置"
        case .evidence: "拒绝 · 缺少验证材料"
        case .risk: "拒绝 · 存在变更风险"
        }
    }
}

struct ReviewSubmission: Encodable, Sendable {
    let app: String
    let channel: String
    let revisionID: Int64
    let version: String
    let configRevision: Int64
    let updated: Int64
    let decision: Decision
    let reason: String

    enum CodingKeys: String, CodingKey {
        case app, channel, revisionID = "revision_id", version, configRevision = "config_revision"
        case updated = "updated_unix_ms", decision, reason
    }

    init?(page: ReviewPage, reason: ReviewReason) {
        guard page.canDecide, let entry = page.entry, entry.decision == .pending else { return nil }
        app = page.app
        channel = page.channel
        revisionID = entry.revisionID
        version = entry.version
        configRevision = entry.configRevision
        updated = entry.updated
        decision = reason.decision
        self.reason = reason.rawValue
    }

    func matches(_ entry: ReviewEntry) -> Bool {
        entry.revisionID == revisionID && entry.version == version && entry.configRevision == configRevision
            && entry.updated == updated && entry.decision == decision
    }
}

struct Observation: Identifiable, Sendable {
    let id = UUID()
    let time = Date()
    let instant = ContinuousClock.now
    let live: ProbeState
    let ready: ProbeState
    let elapsedMS: Double
    let review: ReviewPage?
    let issue: ConsoleError?

    var healthy: Bool { live == .ok && ready == .ok && review != nil }
}

struct ObservationWindow {
    static let capacity = 60
    private(set) var samples: [Observation] = []
    var latest: Observation? { samples.last }
    var successCount: Int { samples.filter(\.healthy).count }
    var median: Double? {
        let sorted = samples.filter(\.healthy).map(\.elapsedMS).sorted()
        guard !sorted.isEmpty else { return nil }
        return (sorted[(sorted.count - 1) / 2] + sorted[sorted.count / 2]) / 2
    }
    mutating func append(_ sample: Observation) {
        if samples.count == Self.capacity { samples.removeFirst() }
        samples.append(sample)
    }
}
