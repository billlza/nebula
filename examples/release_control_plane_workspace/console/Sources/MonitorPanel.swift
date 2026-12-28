import SwiftUI

private struct PollKey: Equatable {
    let id: UUID
    let interval: Int
    let active: Bool
}

struct MonitorPanel: View {
    @ObservedObject var model: ConsoleModel
    @Environment(\.scenePhase) private var phase

    var body: some View {
        let active = phase == .active && !model.submitting && model.pendingReview == nil && !model.connecting
        VStack(spacing: 15) {
            if let result = model.feedback { Callout(message: result.message, success: result.recorded) }
            if model.pausedByErrors {
                Callout(message: "连续三次检查异常，已暂停自动采样。请核对服务后手动重试。")
            }
            if model.connected {
                ScrollView {
                    VStack(spacing: 16) {
                        TimelineView(.periodic(from: .now, by: 1)) { _ in
                            ProbeStrip(point: model.observations.latest, active: active && !model.pausedByErrors)
                        }
                        ProbeHistory(window: model.observations)
                        ReviewCard(model: model)
                    }
                }
                HStack {
                    NetworkBadge(secure: model.secure)
                    Text(model.interval == 0 ? "已关闭自动采样，点击「立即检查」获取新结果。" :
                            "仅在此页面处于前台时采样，最多保留 60 次结果。").menuLabel()
                    Spacer()
                    Picker("采样频率", selection: $model.interval) {
                        Text("手动").tag(0)
                        Text("每 5 秒").tag(5)
                        Text("每 15 秒").tag(15)
                        Text("每 30 秒").tag(30)
                    }.labelsHidden().frame(width: 110).disabled(model.submitting || model.observing)
                }
            } else {
                MonitorIntro()
            }
        }
        .task(id: PollKey(id: model.monitorID, interval: model.interval, active: active)) {
            if active { await model.monitorLoop() }
        }
        .sheet(item: $model.pendingReview) { point in
            ReviewSheet(model: model, point: point).preferredColorScheme(.dark)
        }
    }
}

private struct MonitorIntro: View {
    var body: some View {
        VStack(spacing: 22) {
            ZStack {
                ForEach(1...3, id: \.self) { i in
                    Circle().stroke(Color.lilac.opacity(0.5 / Double(i)), lineWidth: 1)
                        .frame(width: CGFloat(68 + i * 32))
                }
                Orbit(size: 64)
            }
            Text("连接服务后开始监测").font(.title2.bold())
            Text("当前没有在线数据。使用右上角的「连接服务」检查本机控制面。").foregroundStyle(Color.quiet)
            HStack(spacing: 50) {
                Label("进程存活", systemImage: "waveform.path.ecg")
                Label("请求就绪", systemImage: "bolt.horizontal")
                Label("发布库读取", systemImage: "externaldrive")
            }.foregroundStyle(Accent.mint).font(.system(size: 14, weight: .medium))
            Text("离线快照仅用于查看历史记录。审批需 HTTPS、授权和二次确认。").menuLabel()
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(RadialGradient(colors: [Color.lilac.opacity(0.09), .clear], center: .center,
                                       startRadius: 40, endRadius: 310), in: RoundedRectangle(cornerRadius: 16))
            .surface()
    }
}

private struct ProbeStrip: View {
    let point: Observation?
    let active: Bool

    var body: some View {
        let stale = !active || point.map { $0.instant.duration(to: .now) >= .seconds(40) } == true
        let ready = point?.ready
        let store: ProbeState? = ready == .ok ? (point?.review == nil ? .unavailable : .ok) : nil
        return HStack(spacing: 14) {
            tile("进程存活", icon: "waveform.path.ecg", value: point?.live, good: "响应正常", stale: stale)
            tile("接收请求", icon: "point.3.connected.trianglepath.dotted", value: ready, good: "已就绪", stale: stale)
            tile("发布库读取", icon: "externaldrive", value: store, good: "读取成功", stale: stale)
        }
    }

    private func tile(_ title: String, icon: String, value: ProbeState?, good: String, stale: Bool) -> some View {
        let color: Color
        let label: String
        switch value {
        case .none: color = .quiet; label = point == nil ? "等待检查" : "未检查"
        case .ok: color = stale ? .quiet : Accent.mint; label = good
        case .draining: color = Accent.sun; label = "正在排空"
        case .unavailable: color = Accent.rose; label = "检查失败"
        }
        return HStack(spacing: 14) {
            Image(systemName: icon).font(.system(size: 20, weight: .medium)).foregroundStyle(color)
                .frame(width: 42, height: 42).background(color.opacity(0.095), in: RoundedRectangle(cornerRadius: 13))
            VStack(alignment: .leading, spacing: 7) {
                Text(title).menuLabel()
                Text(stale && value != nil ? "上次 · " + label : label).font(.system(size: 17, weight: .semibold))
                    .lineLimit(1).minimumScaleFactor(0.78)
            }
        }
        .padding(.horizontal, 18).frame(maxWidth: .infinity, minHeight: 91, alignment: .leading)
        .surface().accessibilityElement(children: .combine)
    }
}

private struct ProbeHistory: View {
    let window: ObservationWindow
    @State private var hover: Int?

    private func milliseconds(_ value: Double?) -> String {
        value.map { $0.formatted(.number.precision(.fractionLength(1))) } ?? "—"
    }

    var body: some View {
        let points = window.samples
        let focused = hover.flatMap { points.indices.contains($0) ? points[$0] : nil } ?? points.last
        return VStack(spacing: 15) {
            HStack {
                PanelHeading(icon: "chart.xyaxis.line", title: "探测耗时")
                Spacer()
                if let sample = focused {
                    Text(sample.time, format: .dateTime.hour().minute().second()).monospacedDigit().menuLabel()
                    SignalLabel(title: sample.label, color: sample.color)
                }
            }
            HStack {
                Counter(label: hover == nil ? "最近一次" : "所选采样", value: milliseconds(focused?.elapsedMS), unit: "ms")
                Counter(label: "正常样本中位数", value: milliseconds(window.median), unit: "ms", color: .lilac)
                Counter(label: "检查正常 / 采样", value: "\(window.successCount) / \(points.count)", color: Accent.mint)
            }
            if points.isEmpty {
                Text("首个采样完成后显示趋势").menuLabel().frame(maxWidth: .infinity, minHeight: 98)
            } else {
                plot(points)
            }
        }.padding(20).surface()
    }

    private func plot(_ points: [Observation]) -> some View {
        VStack(spacing: 8) {
            GeometryReader { bounds in
                let step = max(1, bounds.size.width - 10) / CGFloat(max(1, points.count - 1))
                let high = max(1, points.map(\.elapsedMS).max() ?? 0)
                Canvas { context, size in
                    for line in 0...3 {
                        let y = 5 + CGFloat(line) * (size.height - 10) / 3
                        var guide = Path()
                        guide.move(to: CGPoint(x: 0, y: y))
                        guide.addLine(to: CGPoint(x: size.width, y: y))
                        context.stroke(guide, with: .color(Color.rule), style: StrokeStyle(lineWidth: 1, dash: [3, 5]))
                    }
                    var prior: CGPoint?
                    for (i, point) in points.enumerated() {
                        let x = points.count == 1 ? size.width / 2 : 5 + CGFloat(i) * step
                        let y = size.height - 5 - CGFloat(point.elapsedMS / high) * (size.height - 10)
                        let position = CGPoint(x: x, y: y)
                        if let previous = prior, point.healthy && points[i - 1].healthy {
                            var path = Path()
                            path.move(to: previous)
                            path.addLine(to: position)
                            context.stroke(path, with: .color(Accent.mint.opacity(0.85)), lineWidth: 2)
                            path.addLine(to: CGPoint(x: x, y: size.height))
                            path.addLine(to: CGPoint(x: previous.x, y: size.height))
                            path.closeSubpath()
                            context.fill(path, with: .linearGradient(Gradient(colors: [Accent.mint.opacity(0.18), .clear]),
                                startPoint: .zero, endPoint: CGPoint(x: 0, y: size.height)))
                        }
                        let radius: CGFloat = hover == i || i == points.count - 1 || !point.healthy ? 4.5 : 2.6
                        context.fill(Path(ellipseIn: CGRect(x: x - radius, y: y - radius, width: 2 * radius,
                                                            height: 2 * radius)), with: .color(point.color))
                        prior = position
                    }
                }
                .onContinuousHover { phase in
                    switch phase {
                    case .active(let at): hover = min(points.count - 1, max(0, Int(((at.x - 5) / step).rounded())))
                    case .ended: hover = nil
                    }
                }
            }.frame(height: 99)
            HStack {
                if let first = points.first {
                    Text(first.time, format: .dateTime.hour().minute().second()).monospacedDigit()
                }
                Spacer()
                Text("按采样顺序 · 耗时包含连接与状态读取")
                Spacer()
                if let peak = points.map(\.elapsedMS).max() {
                    Text("峰值 " + milliseconds(peak) + " ms").monospacedDigit()
                }
            }.menuLabel()
        }.accessibilityElement(children: .ignore)
            .accessibilityLabel("共 \(points.count) 次检查，\(window.successCount) 次正常。耗时单位为毫秒。")
    }
}

private extension Observation {
    var label: String {
        if healthy { return "检查正常" }
        if ready == .draining && live == .ok { return "排空中" }
        return "检查异常"
    }
    var color: Color { healthy ? Accent.mint : ready == .draining ? Accent.sun : Accent.rose }
}
