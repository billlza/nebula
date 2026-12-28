import SwiftUI

struct RecoveryPanel: View {
    @ObservedObject var library: EvidenceLibrary<DrillReport>
    @State private var selected: Checkpoint?

    private func segment(_ kind: Scenario) -> some View {
        EvidenceTab(title: kind.title, icon: kind == .systemd ? "cpu" : "externaldrive",
                    active: library.exampleName == kind.rawValue) {
            library.example(kind.rawValue)
        }
    }

    var body: some View {
        VStack(spacing: 16) {
            HStack {
                HStack(spacing: 3) { ForEach(Scenario.allCases) { segment($0) } }
                    .padding(3).background(Color.panel, in: RoundedRectangle(cornerRadius: 11))
                Spacer()
                if library.imported {
                    Button("查看内置记录") { library.example(library.report?.scenario.rawValue ?? Scenario.systemd.rawValue) }.buttonStyle(ActionStyle())
                }
                Button(action: library.chooseFile) {
                    Label("导入演练记录", systemImage: "square.and.arrow.down")
                }.buttonStyle(ActionStyle(accent: true))
            }
            if let report = library.report {
                DrillSummary(report: report, imported: library.imported)
                HStack(alignment: .top, spacing: 16) {
                    checkpoints(report)
                    DrillDetail(report: report, selected: selected ?? report.focus)
                        .frame(width: 300).frame(maxHeight: .infinity).surface()
                }
                Text("离线记录未签名，仅反映隔离演练结果。请核对来源，当前服务状态以运行监控为准。")
                    .menuLabel().frame(maxWidth: .infinity, alignment: .leading)
            } else {
                if let issue = library.issue { Callout(message: issue) }
                if library.loading { ProgressView() }
                Spacer()
            }
        }.onChange(of: library.loading) { _, _ in selected = nil }
        .onAppear {
            if library.report == nil && !library.loading && library.issue == nil { library.example(Scenario.systemd.rawValue) }
        }
    }

    private func checkpoints(_ report: DrillReport) -> some View {
        VStack(spacing: 10) {
            HStack {
                PanelHeading(icon: "list.bullet.indent", title: "检查路径")
                Spacer()
                Text("阶段耗时").menuLabel()
            }.padding(.horizontal, 12).padding(.top, 9)
            ScrollView {
                VStack(spacing: 3) {
                    ForEach(report.scenario.stages) { stage in
                        DrillRow(report: report, stage: stage, selected: stage == (selected ?? report.focus)) {
                            selected = stage
                        }
                    }
                }
            }
        }.padding(12).frame(maxWidth: .infinity, maxHeight: .infinity).surface()
    }
}

private struct DrillRow: View {
    let report: DrillReport
    let stage: Checkpoint
    let selected: Bool
    let action: () -> Void

    var body: some View {
        let ms = report.duration(stage)
        return Button(action: action) {
            HStack(spacing: 12) {
                Image(systemName: ms == nil ? "circle.dotted" : "checkmark.circle.fill")
                    .foregroundStyle(ms == nil ? Color.quiet : Accent.mint).accessibilityHidden(true)
                Text(stage.title).font(.system(size: 13, weight: .medium))
                Spacer()
                Text(ms.map { "\($0) ms" } ?? "未确认")
                    .font(.system(size: 12, design: .monospaced)).foregroundStyle(Color.quiet)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(selected ? Color.lilac : Color.quiet)
            }.padding(.horizontal, 12).frame(height: 39).contentShape(Rectangle())
                .background(selected ? Color.lilac.opacity(0.13) : .clear, in: RoundedRectangle(cornerRadius: 9))
        }.buttonStyle(.plain)
            .accessibilityLabel(stage.title)
            .accessibilityValue(ms.map { "已确认，耗时 \($0) 毫秒" } ?? "未确认")
            .accessibilityAddTraits(selected ? .isSelected : [])
            .accessibilityRemoveTraits(selected ? [] : .isSelected)
    }
}

private struct DrillSummary: View {
    let report: DrillReport
    let imported: Bool

    var body: some View {
        let accent = report.completed ? Accent.mint : Accent.sun
        let total = report.scenario.stages.count
        let time = Date(timeIntervalSince1970: Double(report.unix_ms) / 1000)
        HStack(spacing: 22) {
            ZStack {
                ForEach(0..<total, id: \.self) { index in
                    Circle().trim(from: Double(index) / Double(total) + 0.012,
                                  to: Double(index + 1) / Double(total) - 0.012)
                        .stroke(index < report.steps.count ? accent : Color.rule,
                                style: StrokeStyle(lineWidth: 6, lineCap: .round))
                }.rotationEffect(.degrees(-90))
                Image(systemName: report.completed ? "checkmark.shield.fill" : "exclamationmark.shield")
                    .font(.system(size: 28, weight: .medium)).foregroundStyle(accent)
            }.frame(width: 72, height: 72).shadow(color: accent.opacity(0.16), radius: 9).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 9) {
                Text(report.scenario.system).font(.system(size: 18, weight: .semibold))
                HStack {
                    SignalLabel(title: imported ? "导入记录" : "内置演练", color: .lilac, icon: "archivebox")
                    SignalLabel(title: report.completed ? "演练通过" : "未完成", color: accent)
                }
                Text(time, format: .dateTime.year().month().day().hour().minute().second()).menuLabel()
            }.frame(minWidth: 215, alignment: .leading)
            Divider().frame(height: 78)
            VStack(spacing: 14) {
                HStack {
                    Counter(label: "已确认", value: "\(report.steps.count) / \(total)", color: accent)
                    Counter(label: "累计耗时", value: report.steps.last.map { "\($0.elapsed_ms)" } ?? "—", unit: "ms")
                }
                GeometryReader { proxy in
                    let elapsed = max(report.steps.last?.elapsed_ms ?? 0, 1)
                    HStack(spacing: 0) {
                        ForEach(report.scenario.stages) { stage in
                            let part = CGFloat(report.duration(stage) ?? 0) / CGFloat(elapsed)
                            Rectangle().fill(stage.color)
                                .frame(width: proxy.size.width * part)
                                .help(stage.title)
                        }
                    }.clipShape(Capsule())
                }.frame(height: 8).accessibilityHidden(true)
            }
        }.padding(.horizontal, 26).frame(height: 136)
            .background(LinearGradient(colors: [accent.opacity(0.055), .clear],
                                       startPoint: .leading, endPoint: .trailing), in: RoundedRectangle(cornerRadius: 16))
            .surface()
    }
}

private extension Checkpoint {
    var color: Color {
        switch self {
        case .watchdog, .readback, .witness: .lilac
        case .termination, .integrity, .protectionLoss: Accent.sun
        case .restartLimit, .sourceStopped, .serviceReady: Accent.sky
        default: Accent.mint
        }
    }
}

private struct DrillDetail: View {
    let report: DrillReport
    let selected: Checkpoint

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                PanelHeading(icon: "scope", title: "检查详情")
                Divider()
                Text(selected.title).font(.system(size: 18, weight: .semibold))
                if let duration = report.duration(selected) {
                    HStack {
                        Counter(label: "阶段耗时", value: String(duration), unit: "ms", color: selected.color)
                        Counter(label: "耗时占比", value: share(duration))
                    }
                } else { SignalLabel(title: "缺少完成记录", color: Accent.sun) }
                Text(selected.explanation).font(.system(size: 14)).lineSpacing(5).fixedSize(horizontal: false, vertical: true)
                Text(report.scenario == .systemd ? "恢复对象为监听套接字上的排队连接。已接收请求可能中断。" :
                        "仅验证隔离库从备份启动与数据回读。未执行生产切换。")
                    .menuLabel().lineSpacing(3).fixedSize(horizontal: false, vertical: true)
            }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func share(_ ms: Int) -> String {
        guard let total = report.steps.last?.elapsed_ms, total > 0 else { return "—" }
        return (Double(ms) / Double(total)).formatted(.percent.precision(.fractionLength(1)))
    }
}
