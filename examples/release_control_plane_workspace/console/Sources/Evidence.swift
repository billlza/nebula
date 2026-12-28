import AppKit
import SwiftUI
import UniformTypeIdentifiers

protocol EvidenceRecord: Sendable {
    static func decode(_ data: Data) throws -> Self
    func corresponds(to name: String) -> Bool
}

@MainActor
final class EvidenceLibrary<Record: EvidenceRecord>: ObservableObject {
    @Published private(set) var report: Record?
    @Published private(set) var exampleName: String?
    @Published private(set) var issue: String?
    @Published private(set) var loading = false
    var imported: Bool { exampleName == nil && report != nil }
    private var operation: Task<Void, Never>?

    func example(_ name: String) {
        load(Bundle.main.url(forResource: name, withExtension: "json"), example: name)
    }

    func chooseFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.canChooseDirectories = false
        if panel.runModal() == .OK, let url = panel.url { load(url) }
    }

    func load(_ url: URL?, example: String? = nil) {
        operation?.cancel()
        report = nil
        issue = nil
        loading = true
        exampleName = example
        operation = Task { [weak self] in
            defer { if !Task.isCancelled { self?.loading = false } }
            do {
                guard let url else { throw ConsoleError.invalidFile }
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                let value = try await Task.detached { try Record.decode(SnapshotFile.bytes(url)) }.value
                if let example, !value.corresponds(to: example) { throw ConsoleError.invalid }
                guard !Task.isCancelled else { return }
                self?.report = value
            } catch {
                guard !Task.isCancelled else { return }
                self?.issue = "无法验证此记录。请检查类型、字段、文件权限及大小上限（64 KiB）。"
            }
        }
    }
}

struct EvidenceTab: View {
    let title: String
    let icon: String
    let active: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: icon)
                .font(.system(size: 13, weight: .medium))
                .padding(.horizontal, 14).frame(height: 32)
                .foregroundStyle(active ? .white : Color.quiet)
                .background(active ? Color.lilac.opacity(0.17) : .clear, in: RoundedRectangle(cornerRadius: 8))
        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
    }
}
