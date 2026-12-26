import AppKit
import SwiftUI
import UniformTypeIdentifiers

@MainActor
final class ConsoleModel: ObservableObject {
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

    private var target: Connection?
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
                if problem == .denied || problem == .wrongScope {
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
        guard let page else { return }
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

struct ConnectSheet: View {
    @ObservedObject var model: ConsoleModel
    @State private var port = ""
    @State private var app = ""
    @State private var channel = ""
    @State private var token = ""
    @Environment(\.dismiss) private var dismiss

    private var destination: Connection? {
        Connection(port: port, app: app, channel: channel, token: token)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Label("连接本机服务", systemImage: "lock.shield").font(.title2.bold())
            Text("仅访问 127.0.0.1 上的发布审计接口。请确认端口属于你信任的服务，并使用限定范围的只读凭据。")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 11) {
                GridRow { Text("端口"); TextField("40480", text: $port) }
                GridRow { Text("应用"); TextField("应用标识", text: $app) }
                GridRow { Text("通道"); TextField("通道标识", text: $channel) }
                GridRow { Text("凭据"); SecureField("只读令牌，仅本次连接使用", text: $token) }
            }.textFieldStyle(.roundedBorder)
            Text("应用和通道限 1–96 个小写字母、数字、点、短横线或下划线。")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Spacer()
                Button("读取动态") {
                    if let destination {
                        token = ""
                        model.connect(destination)
                        dismiss()
                    }
                }.disabled(destination == nil).keyboardShortcut(.defaultAction)
            }
        }
        .padding(28).frame(width: 440)
        .onAppear {
            port = model.port
            app = model.page?.app ?? "nebula"
            channel = model.page?.channel ?? "stable"
        }
    }
}
