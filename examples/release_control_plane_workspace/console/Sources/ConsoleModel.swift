import AppKit
import SwiftUI
import UniformTypeIdentifiers

@MainActor
final class ConsoleModel: ObservableObject {
    enum Section: String { case activity = "发布动态", monitor = "运行监控", supervisor = "独立监督", recovery = "恢复演练" }
    enum Source: String { case sample = "示例快照", file = "本地快照", service = "服务快照" }

    @Published private(set) var page: Snapshot? {
        didSet { breakdown = Breakdown(page?.events ?? []) }
    }
    private(set) var breakdown = Breakdown([])
    @Published private(set) var source: Source = .sample
    @Published private(set) var issue: String?
    @Published private(set) var busy = false
    @Published var group = FeedGroup.all
    @Published var revision: Int64?
    @Published private var searchText = ""
    @Published var selected: Int64?
    @Published var newestFirst = true
    @Published var connecting = false
    @Published var section: Section = .activity
    @Published var interval = 15
    @Published private(set) var observations = ObservationWindow()
    @Published private(set) var observing = false
    @Published private(set) var monitorID = UUID()
    @Published private(set) var submitting = false
    @Published private(set) var feedback: ReviewFeedback?
    @Published var pendingReview: Observation?
    private var monitorTicket: UUID?
    private var sessionID = UUID()
    private var reviewedSample: UUID?
    private var consecutiveErrors = 0
    private var requestedCheck = false
    @Published private(set) var pausedByErrors = false
    var secure: Bool { target?.transport.secure == true }
    var reviewsEnabled: Bool { target?.reviewsEnabled == true }
    var scope: String? { target.map { $0.app + " / " + $0.channel } }


    @Published private var target: Connection?
    private var cursors: [Int64] = []
    private var operation: Task<Void, Never>?
    private var generation: UInt64 = 0
    var pageNumber: Int { cursors.count + 1 }
    var canGoBack: Bool { !cursors.isEmpty }
    var canGoForward: Bool { connected && page?.hasMore == true }
    var connected: Bool { target != nil }
    var port: String { target.map { String($0.port) } ?? "40480" }

    var visible: [Activity] {
        let rows = page?.rows(in: group, revision: revision, query: query) ?? []
        return newestFirst ? rows : Array(rows.reversed())
    }

    var query: String {
        get { searchText }
        set {
            searchText = String(newValue.prefix(128))
            selected = nil
        }
    }

    func showRevision(of event: Activity) {
        clearFilters()
        revision = event.revision
        selected = event.id
    }

    func clearFilters() {
        query = ""
        group = .all
        revision = nil
    }

    func stop() {
        generation += 1
        operation?.cancel()
        operation = nil
        busy = false
    }

    func disconnect() {
        stop()
        target = nil
        sessionID = UUID()
        resetMonitoring()
        page = nil
        issue = nil
        cursors = []
        clearFilters()
    }

    func loadSample() {
        disconnect()
        source = .sample
        guard let file = Bundle.main.url(forResource: "Sample", withExtension: "json") else {
            issue = "未找到示例快照，请导入文件或连接本机服务。"
            return
        }
        load(file: file, origin: .sample)
    }

    func load(file: URL, origin: Source = .file) {
        disconnect()
        source = origin
        section = .activity
        start(path: []) {
            let scoped = file.startAccessingSecurityScopedResource()
            defer { if scoped { file.stopAccessingSecurityScopedResource() } }
            do {
                return try await Task.detached { try SnapshotFile.read(file) }.value
            } catch let error as ConsoleError { throw error }
            catch { throw ConsoleError.invalidFile }
        }
    }

    func connect(_ destination: Connection) {
        disconnect()
        target = destination
        source = .service
        if section != .activity { section = .monitor }
        latest()
    }

    func latest() { fetch([]) }

    func older() {
        guard let id = page?.events.last?.id, canGoForward else { return }
        fetch(cursors + [id])
    }

    func newer() {
        guard canGoBack else { return }
        fetch(Array(cursors.dropLast()))
    }

    private func fetch(_ path: [Int64]) {
        guard let target else { return }
        start(path: path) { try await target.page(before: path.last) }
    }

    private func start(path: [Int64], read: @escaping @Sendable () async throws -> Snapshot) {
        stop()
        let ticket = generation
        busy = true
        issue = nil
        operation = Task { [weak self] in
            defer {
                if let self, self.generation == ticket {
                    self.busy = false
                    self.operation = nil
                }
            }
            do {
                let data = try await read()
                guard let self, self.generation == ticket else { return }
                self.page = data
                self.cursors = path
                self.clearFilters()
            } catch {
                guard let self, self.generation == ticket else { return }
                let problem = error as? ConsoleError ?? .unavailable
                if problem == .denied || problem == .wrongScope || problem == .trust {
                    self.disconnect()
                }
                self.issue = problem.message
            }
        }
    }

    func chooseFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.canChooseDirectories = false
        if panel.runModal() == .OK, let url = panel.url { load(file: url) }
    }

    func exportPage() {
        guard let page, section == .activity else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "nebula-activity-\(page.time).json"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let bytes = try JSONEncoder().encode(page)
            try bytes.write(to: url, options: .atomic)
        } catch {
            let alert = NSAlert()
            alert.messageText = "无法保存快照，请检查目录及写入权限。"
            alert.runModal()
        }
    }
}

enum ReviewFeedback: Equatable {
    case recorded(Int64, Decision), conflict, unknown, expired

    var message: String {
        switch self {
        case .recorded(let revision, let decision): "R\(revision) 审批已记录 · \(decision.label)。请在发布动态中核对审计事件。"
        case .conflict: "修订或决定已变化，本次提交未生效。请重新核对后操作。"
        case .unknown: "未收到可靠回执，结果未知。请先核对审批和审计记录，勿重复提交。"
        case .expired: "监测结果已过期，请重新检查后审批。"
        }
    }
    var recorded: Bool {
        if case .recorded = self { return true }
        return false
    }
}

extension ConsoleModel {
    private func resetMonitoring() {
        monitorTicket = nil
        observing = false
        pausedByErrors = false
        consecutiveErrors = 0
        pendingReview = nil
        reviewedSample = nil
        requestedCheck = false
        feedback = submitting ? .unknown : nil
        submitting = false
        observations = ObservationWindow()
        monitorID = UUID()
    }

    func refreshMonitor() {
        guard !submitting, !observing, pendingReview == nil else { return }
        consecutiveErrors = 0
        pausedByErrors = false
        requestedCheck = true
        monitorID = UUID()
    }

    func monitorLoop() async {
        let frequency = interval
        let key = monitorID
        while connected && !Task.isCancelled && key == monitorID && !pausedByErrors {
            guard frequency > 0 || requestedCheck else { return }
            requestedCheck = false
            await observeOnce()
            guard frequency > 0, connected, !pausedByErrors else { return }
            do { try await Task.sleep(for: .seconds(max(5, frequency))) }
            catch { return }
        }
    }

    func observeOnce() async {
        guard let target, !observing, !submitting, pendingReview == nil else { return }
        let ticket = UUID()
        monitorTicket = ticket
        observing = true
        defer {
            if monitorTicket == ticket {
                monitorTicket = nil
                observing = false
            }
        }
        do {
            let point = try await target.observe()
            guard !Task.isCancelled, monitorTicket == ticket else { return }
            observations.append(point)
            let available = point.healthy || (point.live == .ok && point.ready == .draining)
            consecutiveErrors = available ? 0 : consecutiveErrors + 1
            pausedByErrors = consecutiveErrors >= 3
        } catch {
            guard !Task.isCancelled, monitorTicket == ticket else { return }
            // Authorization failures and identity changes invalidate every prior page.
            disconnect()
            issue = (error as? ConsoleError ?? .unavailable).message
        }
    }

    func canReview(_ point: Observation, at now: ContinuousClock.Instant = .now) -> Bool {
        guard connected, secure, reviewsEnabled, !submitting, !busy, !observing,
              observations.latest?.id == point.id, point.id != reviewedSample,
              point.instant.duration(to: now) < .seconds(30), point.healthy,
              let review = point.review, review.canDecide, review.entry?.decision == .pending
        else { return false }
        if case .unknown = feedback { return false }
        return true
    }

    func submitReview(_ point: Observation, reason: ReviewReason) async {
        guard !submitting, feedback != .unknown else { return }
        guard let target, canReview(point), let page = point.review,
              let input = ReviewSubmission(page: page, reason: reason)
        else {
            feedback = .expired
            pendingReview = nil
            return
        }
        let ticket = sessionID
        reviewedSample = point.id
        submitting = true
        pendingReview = nil
        feedback = nil
        defer {
            if ticket == sessionID {
                submitting = false
                refreshMonitor()
            }
        }
        do {
            _ = try await target.submit(input)
            guard ticket == sessionID else { return }
            feedback = .recorded(input.revisionID, input.decision)
            latest()
        } catch {
            guard ticket == sessionID else { return }
            switch error as? ConsoleError {
            case .conflict:
                feedback = .conflict
            case .denied:
                disconnect()
                feedback = nil
                issue = ConsoleError.denied.message
            case .wrongScope, .trust:
                disconnect()
                issue = (error as? ConsoleError)?.message
            default:
                feedback = .unknown
            }
        }
    }
}
