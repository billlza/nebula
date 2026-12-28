import Foundation

@MainActor
enum OperationsChecks {
    typealias Failure = ActivityChecks.Failure

    static func require(_ condition: Bool, _ message: String) throws {
        try ActivityChecks.require(condition, message)
    }

    static func testDrills(_ file: URL) throws {
        let data = try SnapshotFile.bytes(file)
        let report = try DrillReport.decode(data)
        try require(report.completed && report.scenario == .sqlite && report.steps.count == 6, "restore evidence")
        try require(report.duration(.permissions) != nil, "access control was not rechecked")
        let base = URL(fileURLWithPath: CommandLine.arguments[2]).deletingLastPathComponent()
        for kind in Scenario.allCases {
            let input = try SnapshotFile.bytes(base.appendingPathComponent(kind.rawValue + ".json"))
            let sample = try DrillReport.decode(input)
            try require(sample.scenario == kind && sample.completed, "unexpected drill sample")
        }
        guard var object = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let steps = object["steps"] as? [[String: Any]] else { throw Failure.check("missing steps") }
        for bad in [Array(steps.dropLast()), Array(steps.reversed()), steps + [steps[0]],
                    [steps[0], ["step": "backup", "elapsed_ms": -1]] + Array(steps.dropFirst(2))] {
            object["steps"] = bad
            do {
                _ = try DrillReport.decode(JSONSerialization.data(withJSONObject: object))
                throw Failure.check("invalid report accepted")
            } catch ConsoleError.invalid { continue }
        }
        object["steps"] = Array(steps.prefix(1))
        object["completed"] = false
        let partial = try DrillReport.decode(JSONSerialization.data(withJSONObject: object))
        try require(!partial.completed && partial.duration(.backup) == nil, "incomplete drill shown as successful")
    }

    static func managerSnapshots() throws {
        let base = URL(fileURLWithPath: CommandLine.arguments[2]).deletingLastPathComponent()
        var samples: [ManagerSnapshot] = []
        for name in ["supervisor-start", "supervisor-manager", "supervisor-halt"] {
            let data = try SnapshotFile.bytes(base.appendingPathComponent(name + ".json"))
            let report = try ManagerSnapshot.decode(data)
            try require(report.corresponds(to: name), "manager sample mismatch")
            samples.append(report)
            guard var object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                throw Failure.check("manager record")
            }
            object["memory"] = -1
            do {
                _ = try ManagerSnapshot.decode(JSONSerialization.data(withJSONObject: object))
                throw Failure.check("negative gauge accepted")
            } catch ConsoleError.invalid { continue }
        }
        let live = samples[1]
        let stopped = samples[2]
        try require(live.withinDeadline && live.stored_fds == 1 && live.unit == stopped.unit &&
                    live.restarts == samples[0].restarts + 1, "manager continuity")
        try require(!stopped.withinDeadline && stopped.memory == .missing &&
                    stopped.tasks == .missing && stopped.stored_fds == 0, "missing measurement shown as zero")
    }

    static func probes() throws {
        let drain = HealthProbe(service: "release-control-plane", profile: "linux-backend-ga", status: "draining", unix_ms: 10)
        try require(try drain.state(path: "/readyz", status: 503) == .draining, "drain state")
        do {
            _ = try drain.state(path: "/readyz", status: 200)
            throw Failure.check("bad readiness accepted")
        } catch ConsoleError.invalid {
            try require(ObservationWindow.capacity == 60, "sample limit")
        }
        var history = ObservationWindow()
        for n in 1...70 {
            history.append(Observation(live: .ok, ready: .unavailable, elapsedMS: Double(n), review: nil, issue: nil))
        }
        try require(history.samples.count == 60 && history.samples.first?.elapsedMS == 11 &&
                    history.median == nil, "failed checks appeared in median")
    }

    static func run() async throws {
        let args = CommandLine.arguments
        let port = args[3]
        let authority = try SnapshotFile.bytes(URL(fileURLWithPath: args[4]))
        try testDrills(URL(fileURLWithPath: args[5]))
        try probes()
        try managerSnapshots()
        guard let reader = readLine(), let admin = readLine(), let mismatch = readLine(), let offline = readLine()
        else { throw Failure.check("test credentials") }
        let wrongCA = try SnapshotFile.bytes(URL(fileURLWithPath: args[4]).deletingLastPathComponent()
                                            .appendingPathComponent("wrong-host/ca.der"))
        let tls = Transport.https(authority: authority)
        guard let untrusted = Connection(port: port, app: "nebula", channel: "stable", token: reader,
                                         transport: .https(authority: nil)),
              let wrongHost = Connection(port: mismatch, app: "nebula", channel: "stable", token: reader,
                                          transport: .https(authority: wrongCA)),
              let stopped = Connection(port: offline, app: "nebula", channel: "stable", token: reader),
              let viewer = Connection(port: port, app: "nebula", channel: "stable", token: reader,
                                       transport: tls, reviewsEnabled: true),
              let operatorSession = Connection(port: port, app: "nebula", channel: "stable", token: admin,
                                               transport: tls, reviewsEnabled: true),
              let lost = Connection(port: port, app: "candidate", channel: "stable", token: admin,
                                     transport: tls, reviewsEnabled: true)
        else { throw Failure.check("could not create test session") }
        try require(Connection(port: port, app: "nebula", channel: "stable", token: admin,
                               reviewsEnabled: true) == nil, "plain text approval allowed")
        let model = ConsoleModel()
        for invalid in [untrusted, wrongHost] {
            model.connect(invalid)
            try await ActivityChecks.settle(model)
            try require(model.page == nil && !model.connected && model.issue == ConsoleError.trust.message,
                        "server trust failure was not explicit")
        }
        model.connect(stopped)
        try await ActivityChecks.settle(model)
        for _ in 0..<3 { await model.observeOnce() }
        try require(model.pausedByErrors && model.observations.successCount == 0, "automatic pause")
        model.connect(viewer)
        try await ActivityChecks.settle(model)
        model.interval = 0
        await model.monitorLoop()
        try require(model.observations.samples.isEmpty, "manual mode started a probe")
        model.refreshMonitor()
        await model.monitorLoop()
        await model.monitorLoop()
        try require(model.observations.samples.count == 1, "manual check replayed")
        guard let read = model.observations.latest, let page = read.review else {
            throw Failure.check(model.issue ?? "missing TLS probe")
        }
        try require(model.page != nil && !model.pausedByErrors && read.healthy && page.canDecide == false &&
                    !model.canReview(read) && ReviewSubmission(page: page, reason: .verified) == nil, "read-only review")
        model.connect(operatorSession)
        try await ActivityChecks.settle(model)
        await model.observeOnce()
        guard let point = model.observations.latest, let pending = point.review,
              let input = ReviewSubmission(page: pending, reason: .verified)
        else { throw Failure.check("no authorized review") }
        try require(model.canReview(point) && !model.canReview(point, at: point.instant + .seconds(30)),
                    "review freshness")
        await model.submitReview(point, reason: .verified)
        try await ActivityChecks.settle(model)
        try require(model.feedback == .recorded(1, .approved) && !model.canReview(point), "approval receipt")
        do {
            _ = try await operatorSession.submit(input)
            throw Failure.check("duplicate submission accepted")
        } catch ConsoleError.conflict {
            await model.observeOnce()
        }
        try require(model.observations.latest?.review?.entry?.decision == .approved, "approval readback")
        model.connect(lost)
        try await ActivityChecks.settle(model)
        await model.observeOnce()
        guard let another = model.observations.latest else { throw Failure.check("no pending target") }
        try require(!model.canReview(point) && model.canReview(another), "cross-session target")
        await model.submitReview(another, reason: .risk)
        try require(model.feedback == .unknown && !model.canReview(another), "missing response was treated as success")
        await model.observeOnce()
        try require(model.observations.latest?.review?.entry?.decision == .rejected, "lost receipt readback")
        model.disconnect()
        try require(model.observations.samples.isEmpty && !model.reviewsEnabled, "session leak")
        print("nebula-operations-client-ok")
    }
}
