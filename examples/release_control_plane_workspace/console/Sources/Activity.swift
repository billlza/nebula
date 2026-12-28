import Foundation

enum FeedGroup: String, CaseIterable, Identifiable {
    case all = "全部动态", release = "版本发布", config = "配置变更", approval = "发布审批", apply = "执行任务", workflow = "工作流"
    var id: Self { self }
}

enum EventKind: String, Codable, CaseIterable {
    case published = "release_upserted", reviewed = "approval_decided"
    case requested = "release_apply_requested", started = "release_apply_started"
    case completed = "release_apply_completed", configured = "config_upserted", removed = "config_deleted"
    case received = "workflow_event_received", created = "workflow_run_created"
    case ready = "workflow_stage_ready", leased = "workflow_stage_leased"
    case heartbeat = "workflow_stage_heartbeat", requeued = "workflow_stage_requeued"
    case finished = "workflow_stage_completed", failed = "workflow_run_failed", succeeded = "workflow_run_completed"

    var section: FeedGroup {
        switch self {
        case .published: .release
        case .reviewed: .approval
        case .requested, .started, .completed: .apply
        case .configured, .removed: .config
        default: .workflow
        }
    }

    var label: String {
        switch self {
        case .published: "更新发布版本"
        case .reviewed: "记录审批决定"
        case .requested: "请求执行发布"
        case .started: "开始执行发布"
        case .completed: "发布执行结束"
        case .configured: "更新配置"
        case .removed: "删除配置"
        case .received: "收到工作流事件"
        case .created: "创建工作流"
        case .ready: "阶段就绪"
        case .leased: "工作节点领取任务"
        case .heartbeat: "工作节点心跳"
        case .requeued: "阶段重新入队"
        case .finished: "阶段执行结束"
        case .failed: "工作流失败"
        case .succeeded: "工作流已完成"
        }
    }
}

enum ConsoleError: Error, Equatable {
    case invalid, oversized, wrongScope, denied, missing, unavailable, invalidFile, conflict, insecure, trust

    var message: String {
        switch self {
        case .conflict: "修订或审批状态已变化，请刷新并核实当前记录。"
        case .trust: "无法验证本机服务的 TLS 身份，请检查证书、有效期和地址。"
        case .insecure: "审批仅限启用写入的 HTTPS 连接。"
        case .invalid: "活动数据格式或顺序不正确，无法载入。"
        case .oversized: "返回数据或文件超出大小上限。"
        case .wrongScope: "返回的应用、通道或分页范围与请求不一致。"
        case .denied: "访问被拒绝。请检查凭据和审计读取范围。"
        case .missing: "没有找到请求的接口，请核对控制面版本。"
        case .unavailable: "未能从本机服务读取数据，请检查端口及服务状态。"
        case .invalidFile: "无法读取这个文件，请选择本地 JSON 快照。"
        }
    }
}

struct Activity: Codable, Identifiable, Equatable, Sendable {
    let id: Int64
    let kind: EventKind
    let revision: Int64
    let run: Int64
    let time: Int64

    enum CodingKeys: String, CodingKey {
        case id = "event_id", kind = "event_kind", revision = "release_revision_id"
        case run = "apply_run_id", time = "unix_ms"
    }

    var date: Date { Date(timeIntervalSince1970: Double(time) / 1000) }
    var revisionName: String { revision == 0 ? "未关联" : "R\(revision)" }
    var runName: String { run == 0 ? "未关联" : "#\(run)" }

    func matches(_ key: String) -> Bool {
        if key.isEmpty { return true }
        return kind.label.contains(key) || kind.rawValue.contains(key) ||
            "#\(id)".contains(key) || (run > 0 && runName.contains(key)) ||
            (revision > 0 && revisionName.lowercased().contains(key))
    }
}

struct Snapshot: Codable, Equatable, Sendable {
    static let maxBytes = 65_536
    let schema: String
    let app: String
    let channel: String
    let events: [Activity]
    let hasMore: Bool
    let time: Int64

    enum CodingKeys: String, CodingKey {
        case schema, app, channel, events, hasMore = "has_more", time = "unix_ms"
    }

    static func segment(_ value: String) -> Bool {
        (1...96).contains(value.utf8.count) && value != "." && value != ".." &&
            value.utf8.allSatisfy { (97...122).contains($0) || (48...57).contains($0) || [45, 46, 95].contains($0) }
    }

    static func decode(_ data: Data) throws -> Snapshot {
        guard data.count <= maxBytes else { throw ConsoleError.oversized }
        guard let value = try? JSONDecoder().decode(Self.self, from: data),
              value.schema == "nebula.release.activity.v1", segment(value.app), segment(value.channel),
              value.events.count <= 100, !value.hasMore || value.events.count == 100,
              validTime(value.time) else { throw ConsoleError.invalid }
        var previous: Int64?
        for event in value.events {
            guard event.id > 0, previous.map({ event.id < $0 }) ?? true,
                  event.revision >= 0, event.run >= 0, validTime(event.time) else { throw ConsoleError.invalid }
            previous = event.id
        }
        return value
    }

    private static func validTime(_ value: Int64) -> Bool { (0...253_402_300_799_999).contains(value) }

    func rows(in section: FeedGroup, revision: Int64?, query: String) -> [Activity] {
        let key = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return events.filter { (section == .all || $0.kind.section == section)
            && (revision == nil || $0.revision == revision) && $0.matches(key) }
    }

    func summary(_ event: Activity) -> String {
        "\(app)/\(channel) · #\(event.id) · \(event.kind.rawValue) · 修订 \(event.revisionName) · 执行 \(event.runName) · \(event.date.ISO8601Format())"
    }
}
