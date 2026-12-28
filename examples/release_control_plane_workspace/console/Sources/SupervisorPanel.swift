import SwiftUI

struct SupervisorPanel: View {
    @ObservedObject var library: EvidenceLibrary<ManagerSnapshot>

    private func tab(_ title: String, _ icon: String, _ name: String) -> some View {
        EvidenceTab(title: title, icon: icon, active: library.exampleName == name) { library.example(name) }
    }

    var body: some View {
        VStack(spacing: 16) {
            HStack {
                HStack(spacing: 3) {
                    tab("启动", "play.circle", "supervisor-start")
                    tab("接管后", "arrow.clockwise", "supervisor-manager")
                    tab("预算耗尽", "stop.circle", "supervisor-halt")
                }.padding(3).background(Color.panel, in: RoundedRectangle(cornerRadius: 11))
                Spacer()
                Button(action: library.chooseFile) {
                    Label("导入监督快照", systemImage: "square.and.arrow.down")
                }.buttonStyle(ActionStyle(accent: true))
            }
            if let item = library.report {
                ScrollView {
                    VStack(spacing: 16) {
                        ManagerSummary(item: item, imported: library.imported)
                        HStack(spacing: 16) {
                            ResourceCard(title: "内存占用", icon: "memorychip", bytes: true,
                                         current: item.memory, limit: item.memory_max, color: Accent.sky,
                                         hint: item.memoryHint, marker: item.memory_high.number)
                            ResourceCard(title: "任务数量", icon: "square.stack.3d.up", bytes: false,
                                         current: item.tasks, limit: item.tasks_max, color: .lilac,
                                         hint: item.taskHint, marker: nil)
                        }
                        WatchdogCard(item: item)
                        if item.state == "failed" {
                            Callout(message: "采集时服务已失败。请先核对管理器日志、内存限制与重启预算，再决定如何恢复。")
                        }
                    }
                }
            } else if let issue = library.issue {
                Callout(message: issue)
                Spacer()
            } else { ProgressView(); Spacer() }
            Text("只读快照未签名，反映采集时的管理器状态。上方三个阶段来自同一隔离测试单元，随时可切换查看。")
                .menuLabel().frame(maxWidth: .infinity, alignment: .leading)
        }.onAppear {
            if library.report == nil && !library.loading && library.issue == nil { library.example("supervisor-manager") }
        }
    }
}

private struct ManagerSummary: View {
    let item: ManagerSnapshot
    let imported: Bool

    var body: some View {
        let accent = item.state == "active" ? Accent.mint : item.state == "failed" ? Accent.rose : Accent.sun
        let time = Date(timeIntervalSince1970: Double(item.unix_ms) / 1000)
        return VStack(alignment: .leading, spacing: 16) {
            HStack {
                PanelHeading(icon: "cpu", title: "systemd · " + (item.manager == "user" ? "用户管理器" : "系统管理器"))
                Spacer()
                SignalLabel(title: imported ? "导入记录" : "内置实测", color: .lilac, icon: "archivebox")
                SignalLabel(title: item.state + " / " + item.substate, color: accent)
            }
            Text(verbatim: item.unit).font(.system(size: 14, weight: .medium, design: .monospaced))
                .lineLimit(2).textSelection(.enabled)
            HStack(spacing: 14) {
                Label(time.formatted(date: .abbreviated, time: .standard), systemImage: "clock")
                Text("最近结果  " + item.result)
                Spacer()
                Text("采集源 · systemctl show")
            }.menuLabel()
        }.padding(20)
            .background(LinearGradient(colors: [accent.opacity(0.085), .clear],
                                       startPoint: .leading, endPoint: .trailing), in: RoundedRectangle(cornerRadius: 16))
            .surface()
    }
}

private struct WatchdogCard: View {
    let item: ManagerSnapshot

    private func seconds(_ value: Int64) -> String {
        (Double(value) / 1e6).formatted(.number.precision(.fractionLength(0...3))) + " s"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                PanelHeading(icon: "timer", title: "看门狗与重启")
                Spacer()
                SignalLabel(title: item.heartbeat, color: item.withinDeadline ? Accent.mint : Accent.sun)
            }
            HStack {
                Counter(label: "心跳距采集", value: item.heartbeat_age_us.number.map { seconds($0) } ?? "无读数")
                Counter(label: "看门狗时限", value: item.watchdog_us == 0 ? "未启用" : seconds(item.watchdog_us))
                Counter(label: "重启计数", value: String(item.restarts), color: .lilac)
                Counter(label: "托管描述符", value: String(item.stored_fds), color: Accent.sky)
            }
            HStack {
                Text("托管数量来自管理器。连接是否成功交接需结合恢复演练验证。")
                Spacer()
                Text("交换空间上限 " + item.swap_max.label(bytes: true))
            }.menuLabel()
        }.padding(20).surface()
    }
}

private struct ResourceCard: View {
    let title: String
    let icon: String
    let bytes: Bool
    let current: ResourceReading
    let limit: ResourceReading
    let color: Color
    let hint: String
    let marker: Int64?

    var body: some View {
        let total = Double(limit.number ?? 0)
        let valid = total > 0 && current.number != nil
        let fraction = valid ? Double(current.number ?? 0) / total : 0
        let exceeded = valid && (fraction >= 1 || marker.map { (current.number ?? 0) >= $0 } == true)
        let tone = exceeded ? Accent.sun : color
        return HStack(spacing: 18) {
            ZStack {
                Circle().stroke(Color.rule, lineWidth: 7)
                if valid {
                    Circle().trim(from: 0, to: min(1, fraction))
                        .stroke(tone, style: StrokeStyle(lineWidth: 7, lineCap: .round)).rotationEffect(.degrees(-90))
                    Text(fraction.formatted(.percent.precision(.fractionLength(1))))
                        .font(.system(size: 16, weight: .semibold, design: .rounded)).lineLimit(1).minimumScaleFactor(0.6)
                        .padding(8)
                } else { Image(systemName: icon).font(.title2).foregroundStyle(Color.quiet) }
            }.frame(width: 80, height: 80)
            VStack(alignment: .leading, spacing: 10) {
                PanelHeading(icon: icon, title: title, color: tone)
                Text(current.label(bytes: bytes) + " / " + limit.label(bytes: bytes))
                    .font(.system(size: 16, weight: .medium, design: .rounded)).monospacedDigit()
                Text(hint).menuLabel()
            }
            Spacer(minLength: 0)
        }.padding(20).frame(maxWidth: .infinity, minHeight: 153, alignment: .leading).surface()
            .accessibilityElement(children: .combine)
    }
}
