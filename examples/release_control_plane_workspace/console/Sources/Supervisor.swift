import Foundation

enum ResourceReading: Decodable, Equatable, Sendable {
    case missing, unlimited, value(Int64)

    init(from decoder: Decoder) throws {
        let item = try decoder.singleValueContainer()
        if item.decodeNil() { self = .missing }
        else if let number = try? item.decode(Int64.self), number >= 0 { self = .value(number) }
        else if (try? item.decode(String.self)) == "infinity" { self = .unlimited }
        else { throw ConsoleError.invalid }
    }

    var number: Int64? {
        if case .value(let n) = self { return n }
        return nil
    }

    func label(bytes: Bool) -> String {
        switch self {
        case .missing: return "无读数"
        case .unlimited: return "无限制"
        case .value(let n):
            guard bytes, n > 0 else { return String(n) }
            let units = ["B", "KiB", "MiB", "GiB", "TiB"]
            var amount = Double(n)
            var index = 0
            while amount >= 1024 && index + 1 < units.count {
                index += 1
                amount /= 1024
            }
            return amount.formatted(.number.precision(.fractionLength(0...1))) + " " + units[index]
        }
    }
}

struct ManagerSnapshot: Decodable, EvidenceRecord {
    let schema: String
    let unit: String
    let manager: String
    let unix_ms: Int64
    let state: String
    let substate: String
    let result: String
    let restarts: Int
    let watchdog_us: Int64
    let heartbeat_age_us: ResourceReading
    let stored_fds: Int
    let memory: ResourceReading
    let memory_high: ResourceReading
    let memory_max: ResourceReading
    let swap_max: ResourceReading
    let tasks: ResourceReading
    let tasks_max: ResourceReading

    static func decode(_ data: Data) throws -> Self {
        guard data.count <= Snapshot.maxBytes else { throw ConsoleError.oversized }
        guard let item = try? JSONDecoder().decode(Self.self, from: data),
              item.schema == "nebula.supervisor.snapshot.v1",
              item.unit.wholeMatch(of: /[a-zA-Z0-9][a-zA-Z0-9_@.\-]{0,111}\.service/) != nil,
              item.manager == "user" || item.manager == "system",
              (1...253_402_300_799_999).contains(item.unix_ms),
              [item.state, item.substate, item.result].allSatisfy({ $0.wholeMatch(of: /[a-z0-9\-]{1,48}/) != nil }),
              item.restarts >= 0, item.watchdog_us >= 0, item.stored_fds >= 0,
              ![item.memory, item.tasks, item.heartbeat_age_us].contains(.unlimited)
        else { throw ConsoleError.invalid }
        return item
    }

    func corresponds(to name: String) -> Bool {
        switch name {
        case "supervisor-start": state == "active" && restarts == 0
        case "supervisor-manager": state == "active" && restarts == 1
        case "supervisor-halt": state == "failed" && stored_fds == 0
        default: false
        }
    }

    var withinDeadline: Bool {
        guard let age = heartbeat_age_us.number else { return false }
        return state == "active" && age < watchdog_us
    }

    var heartbeat: String {
        guard state == "active" else { return "非运行状态" }
        guard watchdog_us > 0 else { return "未启用" }
        guard heartbeat_age_us.number != nil else { return "无读数" }
        return withinDeadline ? "在时限内" : "已超时"
    }

    var taskHint: String {
        guard let used = tasks.number, let cap = tasks_max.number else { return "未确认任务余量" }
        if used >= cap { return "任务数已达上限" }
        return "剩余任务名额 " + String(cap - used)
    }

    var memoryHint: String {
        guard let high = memory_high.number, let hard = memory_max.number else { return "未确认双重上限" }
        guard high > 0 && high < hard else { return "缺少保护余量" }
        if let current = memory.number, current >= high { return "达到高水位" }
        return "高水位 " + memory_high.label(bytes: true)
    }
}
