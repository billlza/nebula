import Foundation

@main
struct ActivityChecks {
    enum Failure: Error { case check(String) }
    static func require(_ value: Bool, _ message: String) throws {
        guard value else { throw Failure.check(message) }
    }
    static func rejects(_ data: Data, _ error: ConsoleError) throws {
        do {
            _ = try Snapshot.decode(data)
            throw Failure.check("invalid snapshot accepted")
        } catch let rejection as ConsoleError {
            try require(error == rejection, "wrong snapshot error")
        }
    }
    @MainActor
    static func settle(_ model: ConsoleModel) async throws {
        let limit = ContinuousClock.now + .seconds(12)
        while model.busy {
            try require(.now < limit, "request did not finish")
            try await Task.sleep(for: .milliseconds(5))
        }
    }
    @MainActor
    static func run() async throws {
        let arguments = CommandLine.arguments
        guard arguments.count == 6, let token = readLine(),
              let target = Connection(port: arguments[1], app: "nebula", channel: "stable", token: token),
              let refused = Connection(port: arguments[1], app: "nebula", channel: "other", token: token)
        else { throw Failure.check("test arguments") }
        let file = URL(fileURLWithPath: arguments[2])
        let saved = try SnapshotFile.read(file)
        try require(saved.events.count == 95 && !saved.hasMore, "unexpected sample")
        let data = try JSONEncoder().encode(saved)
        try require(try Snapshot.decode(data) == saved, "snapshot round trip")
        try rejects(Data(repeating: 0, count: Snapshot.maxBytes + 1), .oversized)
        guard var object = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rows = object["events"] as? [[String: Any]] else { throw Failure.check("sample object") }
        for (key, value) in [("schema", "future" as Any), ("channel", ".." as Any),
                             ("has_more", true as Any), ("events", [rows[0], rows[0]] as Any),
                             ("events", Array(rows.reversed()) as Any), ("events", rows + rows as Any)] {
            var bad = object
            bad[key] = value
            try rejects(JSONSerialization.data(withJSONObject: bad), .invalid)
        }
        object["payload"] = "private text"
        let sanitized = try Snapshot.decode(JSONSerialization.data(withJSONObject: object))
        try require(try JSONEncoder().encode(sanitized).range(of: Data("private text".utf8)) == nil,
                    "foreign fields were re-exported")
        for name in ["", ".", "a/b", "?", "%00", "Bad", String(repeating: "a", count: 97)] {
            try require(!Snapshot.segment(name), "invalid scope accepted")
        }
        try require(Connection(port: "80", app: "app", channel: "dev", token: "a\rb") == nil,
                    "invalid token accepted")
        let model = ConsoleModel()
        model.connect(target)
        try await settle(model)
        guard let current = model.page else { throw Failure.check(model.issue ?? "no live page") }
        try require(model.pageNumber == 1 && model.canGoForward && current.events.first?.id == 401,
                    "latest page")
        model.older()
        try await settle(model)
        try require(model.pageNumber == 2 && model.page?.events.first?.id == 201, "next page")
        model.older()
        try await settle(model)
        try require(model.page?.events.count == 1 && !model.canGoForward, "final page")
        model.newer()
        try await settle(model)
        try require(model.page?.events.first?.id == 201, "previous page")
        model.latest()
        try await settle(model)
        try require(model.page?.events == current.events && model.pageNumber == 1, "refresh")
        model.connect(refused)
        try await settle(model)
        try require(model.page == nil && !model.connected && model.issue == ConsoleError.denied.message,
                    "denied scope displayed prior contents")
        model.connect(target)
        model.load(file: file)
        try await settle(model)
        try require(!model.connected && model.page == saved, "late response replaced file")
        model.revision = 8
        model.group = .workflow
        try require(model.visible.count == 7, "combined filters")
        model.selected = model.visible.first?.id
        model.query = String(repeating: "a", count: 129)
        try require(model.query.count == 128 && model.selected == nil, "bounded search resets selection")
        model.query = "workflow_run_completed"
        try require(model.visible.count == 1, "raw event search")
        guard let hit = model.visible.first else { throw Failure.check("search result") }
        model.showRevision(of: hit)
        try require(model.visible.count == 12 && model.selected == hit.id && model.query.isEmpty,
                    "showing a revision lost the selected event")
        model.clearFilters()
        model.newestFirst = false
        try require(model.visible.first?.id == 1, "ascending order")
        model.disconnect()
        try require(model.page == nil && model.visible.isEmpty, "disconnected content")
    }
    static func main() async {
        do {
            try await run()
            try await OperationsChecks.run()
            print("nebula-activity-native-client-ok")
        } catch {
            print("Activity check failed", error)
            exit(1)
        }
    }
}
