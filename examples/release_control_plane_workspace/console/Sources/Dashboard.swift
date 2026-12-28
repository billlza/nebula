import SwiftUI

struct Dashboard: View {
    @ObservedObject var model: ConsoleModel
    @FocusState private var searching: Bool
    @StateObject private var drills = EvidenceLibrary<DrillReport>()
    @StateObject private var snapshots = EvidenceLibrary<ManagerSnapshot>()
    private var isEvidence: Bool { model.section == .supervisor || model.section == .recovery }

    var body: some View {
        let stats = model.breakdown
        let rows = model.visible
        let selected = rows.first { $0.id == model.selected } ?? rows.first
        HStack(spacing: 0) {
            sidebar(stats).disabled(model.submitting)
            Rectangle().fill(Color.rule).frame(width: 1)
            VStack(spacing: 18) {
                header
                if let issue = model.issue, !isEvidence {
                    Callout(message: issue + (model.page == nil ? "" : "  发布动态仍显示上次读取的快照。"))
                }
                switch model.section {
                case .supervisor:
                    SupervisorPanel(library: snapshots)
                case .recovery:
                    RecoveryPanel(library: drills)
                case .monitor:
                    MonitorPanel(model: model)
                case .activity:
                    if let page = model.page {
                        Overview(model: model, stats: stats, count: page.events.count)
                        HStack(spacing: 16) {
                            eventList(rows, selected: selected, page: page)
                            DetailPane(model: model, page: page, event: selected)
                                .frame(width: 264).frame(maxHeight: .infinity).surface()
                        }
                    } else {
                        VStack(spacing: 16) {
                            if model.busy { ProgressView() }
                            else {
                                Orbit()
                                Text("连接发布服务，或打开一份活动快照").font(.headline)
                                Button("导入快照", action: model.chooseFile).buttonStyle(ActionStyle())
                            }
                        }.frame(maxWidth: .infinity, maxHeight: .infinity).surface()
                    }
                }
            }
            .padding(.horizontal, 26).padding(.top, 38).padding(.bottom, 24)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .background(Color.canvas).foregroundStyle(Color(rgb: 0xf0f3ff))
        .tint(.lilac).preferredColorScheme(.dark).environment(\.colorScheme, .dark)
        .frame(minWidth: 1100, minHeight: 730)
        .sheet(isPresented: $model.connecting) { ConnectSheet(model: model).preferredColorScheme(.dark) }
        .onReceive(NotificationCenter.default.publisher(for: .focusSearch)) { _ in
            if model.page != nil && !model.submitting && model.pendingReview == nil && !model.connecting {
                model.section = .activity
                searching = true
            }
        }
    }

    private func destination(_ section: ConsoleModel.Section, icon: String, color: Color) -> some View {
        let active = model.section == section
        return Button { model.section = section } label: {
            HStack(spacing: 10) {
                Image(systemName: icon).foregroundStyle(color).font(.system(size: 15, weight: .semibold))
                    .frame(width: 21)
                Text(section.rawValue).font(.system(size: 14, weight: active ? .semibold : .regular))
                Spacer()
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(active ? Color.lilac : Color.quiet)
            }.padding(.horizontal, 12).frame(height: 38).contentShape(Rectangle())
                .background(active ? Color.lilac.opacity(0.15) : .clear, in: RoundedRectangle(cornerRadius: 9))
        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
    }

    private func sidebar(_ stats: Breakdown) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 9) {
                Orbit()
                Text("Nebula").font(.system(size: 23, weight: .bold, design: .rounded))
            }.padding(.horizontal, 10).padding(.top, 42).padding(.bottom, 22)
            destination(.monitor, icon: "waveform.path.ecg", color: Accent.mint)
            destination(.supervisor, icon: "cpu", color: .lilac)
            destination(.recovery, icon: "shield.lefthalf.filled", color: Accent.sky)
            Divider().padding(.vertical, 14)
            Text("发布动态").menuLabel().padding(.horizontal, 12).padding(.bottom, 7)
            ForEach(FeedGroup.allCases) { group in
                let active = model.section == .activity && model.group == group
                let count = group == .all ? model.page?.events.count ?? 0 :
                    stats.slices.first { $0.group == group }?.count ?? 0
                Button {
                    model.section = .activity
                    model.clearFilters()
                    model.group = group
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: group.icon).foregroundStyle(group.color).accessibilityHidden(true)
                            .font(.system(size: 15, weight: .medium)).frame(width: 21)
                        Text(group.rawValue).font(.system(size: 14, weight: active ? .semibold : .regular))
                        Spacer()
                        Text("\(count)").font(.system(size: 12, weight: .medium, design: .rounded))
                            .foregroundStyle(active ? .white : Color.quiet)
                    }
                    .padding(.horizontal, 12).frame(height: 38).contentShape(Rectangle())
                    .background(active ? Color.lilac.opacity(0.15) : .clear, in: RoundedRectangle(cornerRadius: 9))
                }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                    .padding(.bottom, 2)
            }
            Spacer()
            VStack(alignment: .leading, spacing: 17) {
                Button(action: model.chooseFile) { Label("导入发布快照", systemImage: "square.and.arrow.down") }
                    .keyboardShortcut("o")
                Button(action: model.exportPage) { Label("导出动态页", systemImage: "square.and.arrow.up") }
                    .disabled(model.page == nil || model.busy || model.section != .activity).keyboardShortcut("s")
                Button(action: model.loadSample) { Label("打开示例", systemImage: "sparkles.rectangle.stack") }
            }
            .buttonStyle(.plain).foregroundStyle(Color.quiet).padding(.horizontal, 14).padding(.bottom, 23)
            Divider()
            HStack(spacing: 9) {
                Image(systemName: "lock.shield.fill").font(.system(size: 17)).foregroundStyle(Color.quiet)
                Text(model.reviewsEnabled ? "审批会话" : "只读模式").menuLabel()
                Spacer()
                if model.connected {
                    Button("断开", action: model.disconnect).buttonStyle(.plain).foregroundStyle(Color.lilac)
                }
            }.padding(.horizontal, 13).padding(.vertical, 22)
        }
        .padding(.horizontal, 14).frame(width: 200).frame(maxHeight: .infinity)
        .background(Color(rgb: 0x101520))
    }

    private var header: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                Text(model.section.rawValue).font(.system(size: 26, weight: .semibold))
                if isEvidence {
                    Text(model.section == .supervisor ? "服务进程外的 systemd 记录" : "历史检查点与恢复路径").menuLabel()
                } else if model.section == .monitor {
                    Text(model.scope ?? "未连接服务").font(.system(size: 13, design: .monospaced))
                        .foregroundStyle(Color.quiet).lineLimit(1).truncationMode(.middle).help(model.scope ?? "")
                } else if let page = model.page {
                    HStack(spacing: 8) {
                        Label(page.app, systemImage: "square.stack.3d.up")
                        Text("/").foregroundStyle(.tertiary)
                        Label(page.channel, systemImage: "arrow.triangle.branch")
                    }.font(.system(size: 13, design: .monospaced)).foregroundStyle(Color.quiet)
                        .lineLimit(1).truncationMode(.middle).help("\(page.app) / \(page.channel)")
                }
            }
            Spacer()
            if isEvidence {
                SignalLabel(title: "离线证据", color: .lilac, icon: "archivebox")
            } else {
                serviceActions
            }
        }
    }

    @ViewBuilder private var serviceActions: some View {
        if model.section == .activity, let page = model.page {
            VStack(alignment: .trailing, spacing: 5) {
                HStack(spacing: 6) {
                    Image(systemName: model.connected ? "server.rack" : "archivebox")
                    Text(model.source.rawValue)
                }.foregroundStyle(model.connected ? FeedGroup.config.color : FeedGroup.approval.color)
                Text(Date(timeIntervalSince1970: Double(page.time)/1000), format: .dateTime.month().day().hour().minute().second())
                    .font(.caption.monospacedDigit()).foregroundStyle(Color.quiet)
            }.fixedSize().padding(.trailing, 5)
        }
        if model.section == .monitor && model.connected {
            if model.submitting || model.observing { ProgressView().controlSize(.small) }
            Button(action: model.refreshMonitor) {
                Label(model.pausedByErrors ? "恢复监测" : "立即检查", systemImage: "arrow.clockwise")
            }.buttonStyle(ActionStyle()).keyboardShortcut("r").disabled(model.submitting || model.observing)
        } else if model.busy {
            Button("取消", action: model.stop).buttonStyle(ActionStyle())
        } else if model.connected {
            Button(action: model.latest) { Label("刷新至最新", systemImage: "arrow.clockwise") }
                .keyboardShortcut("r").buttonStyle(ActionStyle())
        }
        Button { model.connecting = true } label: {
            Label(model.connected ? "切换连接" : "连接服务", systemImage: "link")
        }.buttonStyle(ActionStyle(accent: true)).keyboardShortcut("k").disabled(model.busy || model.submitting)
    }

    private func eventList(_ rows: [Activity], selected: Activity?, page: Snapshot) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 7) {
                Text("事件记录").font(.system(size: 16, weight: .semibold))
                Text("\(rows.count)").font(.caption.monospacedDigit()).foregroundStyle(Color.quiet)
                Spacer()
                HStack(spacing: 7) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Color.quiet)
                    TextField("搜索事件、修订或编号", text: $model.query)
                        .textFieldStyle(.plain).focused($searching)
                    if !model.query.isEmpty {
                        Button { model.query = "" } label: { Image(systemName: "xmark.circle.fill") }
                            .buttonStyle(.plain).accessibilityLabel("清除搜索")
                    }
                }.padding(.horizontal, 10).frame(width: 215, height: 32)
                    .background(Color.canvas.opacity(0.68), in: RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(searching ? Color.lilac : Color.rule))
            }.padding(.horizontal, 18).frame(height: 61)
            if let revision = model.revision {
                HStack {
                    Button {
                        model.revision = nil
                    } label: {
                        Label(revision == 0 ? "未关联修订" : "修订 R\(revision)", systemImage: "xmark.circle.fill")
                    }.buttonStyle(.plain).foregroundStyle(Color.lilac)
                    Spacer()
                }.padding(.horizontal, 20).padding(.bottom, 9)
            }
            HStack(spacing: 8) {
                Text("事件").frame(maxWidth: .infinity, alignment: .leading)
                Text("修订").frame(width: 64, alignment: .leading)
                Text("执行").frame(width: 55, alignment: .leading)
                Button { model.newestFirst.toggle() } label: {
                    HStack(spacing: 4) {
                        Text("记录顺序")
                        Image(systemName: model.newestFirst ? "arrow.down" : "arrow.up")
                    }
                }.buttonStyle(.plain).frame(width: 85, alignment: .trailing)
            }.menuLabel().padding(.horizontal, 22).frame(height: 30).background(.white.opacity(0.025))
            Divider()
            if rows.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "tray").font(.title2)
                    Text(page.events.isEmpty ? "当前范围没有事件" : "本页没有匹配的事件")
                    if !page.events.isEmpty {
                        Button("清除筛选", action: model.clearFilters).buttonStyle(ActionStyle())
                    }
                }.foregroundStyle(Color.quiet).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(spacing: 1) {
                            ForEach(rows) { event in
                                EventRow(event: event, selected: event.id == selected?.id) {
                                    model.selected = event.id
                                    searching = false
                                }.id(event.id)
                            }
                        }.padding(8)
                    }
                    .focusable()
                    .onMoveCommand { direction in
                        guard let selected, let index = rows.firstIndex(of: selected) else { return }
                        switch direction {
                        case .up where index > 0: model.selected = rows[index - 1].id
                        case .down where index + 1 < rows.count: model.selected = rows[index + 1].id
                        default: return
                        }
                    }
                    .onChange(of: selected?.id) { _, id in
                        if let id { proxy.scrollTo(id) }
                    }.onChange(of: model.newestFirst) { _, _ in
                        model.selected = nil
                        if let first = rows.first { proxy.scrollTo(first.id, anchor: .top) }
                    }
                }
            }
            Divider()
            HStack {
                Text(model.connected ? "第 \(model.pageNumber) 页" : (page.hasMore ? "本页快照 · 还有更早记录" : "本页快照"))
                Spacer()
                if model.connected {
                    Button("上一页", action: model.newer).disabled(!model.canGoBack || model.busy)
                    Button("更早记录", action: model.older).disabled(!model.canGoForward || model.busy)
                } else {
                    Text("时间为本地时区")
                }
            }.menuLabel().padding(.horizontal, 18).frame(height: 40)
        }.frame(maxWidth: .infinity, maxHeight: .infinity).surface()
    }
}

extension Notification.Name {
    static let focusSearch = Notification.Name("nebula.focusSearch")
}
