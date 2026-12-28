import Foundation

enum Scenario: String, Decodable, Identifiable, CaseIterable, Sendable {
    case systemd, sqlite
    var id: String { rawValue }
    var title: String { self == .systemd ? "进程恢复" : "数据恢复" }
    var system: String { self == .systemd ? "Linux · systemd" : "SQLite · 隔离恢复" }
    var stages: [Checkpoint] {
        switch self {
        case .systemd: [.heartbeat, .watchdog, .termination, .restartLimit, .protectionLoss, .oom, .witness]
        case .sqlite: [.sourceStopped, .backup, .integrity, .serviceReady, .readback, .permissions]
        }
    }
}

enum Checkpoint: String, Decodable, Identifiable, Sendable {
    case heartbeat, watchdog, termination, restartLimit = "restart_limit", protectionLoss = "protection_loss"
    case oom, witness, sourceStopped = "source_stopped", backup, integrity, serviceReady = "service_ready"
    case readback, permissions
    var id: String { rawValue }

    var title: String {
        switch self {
        case .heartbeat: "空闲心跳"
        case .watchdog: "看门狗接管"
        case .termination: "强制终止后重启"
        case .restartLimit: "限制重启风暴"
        case .protectionLoss: "识别保护失效"
        case .oom: "内存耗尽后恢复"
        case .witness: "旁路服务连续性"
        case .sourceStopped: "记录基线并停服"
        case .backup: "独立备份"
        case .integrity: "还原与完整性检查"
        case .serviceReady: "从副本启动"
        case .readback: "业务数据核对"
        case .permissions: "访问控制复核"
        }
    }

    var explanation: String {
        switch self {
        case .heartbeat: "核对 systemd 记录的心跳时间持续推进，且工作进程没有被替换。"
        case .watchdog: "暂停工作进程，等看门狗触发重启。用原来的排队连接读取新进程的响应。"
        case .termination: "强制终止主进程，确认替换进程接住尚未被接收的连接。"
        case .restartLimit: "耗尽四次启动预算后，确认管理器拒绝继续重启并释放监听套接字。"
        case .protectionLoss: "将测试组硬上限收紧至高水位，检查失去安全余量后是否停止报告健康心跳。"
        case .oom: "仅在受限测试组中施加内存压力。核对内核事件、旧辅助进程退出和排队连接恢复。"
        case .witness: "在故障期间探测另一个服务，检查其进程标识未变、重启次数为零。计划停服后确认端口释放。"
        case .sourceStopped: "通过测试服务读取审批与审计基线，再停止源实例。"
        case .backup: "用 SQLite 备份接口复制已提交数据，保留源库。"
        case .integrity: "在全新目录还原副本，执行完整性检查和外键检查。"
        case .serviceReady: "将隔离服务指向副本，分别检查存活和就绪响应。"
        case .readback: "逐条比对审计事件，核对最新版本、配置修订及审批决定与备份前一致。"
        case .permissions: "用测试凭据检查未认证请求与跨范围访问均被拒绝。"
        }
    }
}

struct DrillReport: Decodable, EvidenceRecord {
    func corresponds(to name: String) -> Bool { scenario.rawValue == name }
    var focus: Checkpoint {
        if completed { return scenario == .systemd ? .watchdog : .readback }
        let all = scenario.stages
        return all[min(steps.count, all.count - 1)]
    }

    struct Step: Decodable, Sendable {
        let step: Checkpoint
        let elapsed_ms: Int
    }

    let schema: String
    let scenario: Scenario
    let unix_ms: Int64
    let completed: Bool
    let steps: [Step]

    static func decode(_ data: Data) throws -> Self {
        guard data.count <= Snapshot.maxBytes else { throw ConsoleError.oversized }
        guard let report = try? JSONDecoder().decode(Self.self, from: data),
              report.schema == "nebula.recovery.drill.v1", (1...253_402_300_799_999).contains(report.unix_ms),
              report.steps.map(\.step) == Array(report.scenario.stages.prefix(report.steps.count)),
              !report.completed || report.steps.count == report.scenario.stages.count else { throw ConsoleError.invalid }
        var last = 0
        for step in report.steps {
            guard (last...86_400_000).contains(step.elapsed_ms) else { throw ConsoleError.invalid }
            last = step.elapsed_ms
        }
        return report
    }

    func duration(_ stage: Checkpoint) -> Int? {
        guard let i = steps.firstIndex(where: { $0.step == stage }) else { return nil }
        return steps[i].elapsed_ms - (i == 0 ? 0 : steps[i - 1].elapsed_ms)
    }
}
