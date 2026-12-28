import SwiftUI

struct ReviewCard: View {
    @ObservedObject var model: ConsoleModel

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            HStack {
                PanelHeading(icon: "checkmark.seal", title: "当前修订")
                Spacer()
                if let decision = model.observations.latest?.review?.entry?.decision {
                    SignalLabel(title: decision.label, color: decision.color)
                }
            }
            if let point = model.observations.latest {
                if let review = point.review, let entry = review.entry {
                    HStack {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(verbatim: "\(entry.version)  ·  R\(entry.revisionID)")
                                .font(.system(size: 17, weight: .semibold, design: .monospaced))
                                .lineLimit(1).truncationMode(.middle).help(entry.version)
                            Text("配置修订 \(entry.configRevision)   ·   " + Date(timeIntervalSince1970: Double(entry.updated) / 1000)
                                .formatted(date: .abbreviated, time: .standard)).menuLabel()
                        }
                        Spacer()
                        if entry.decision == .pending {
                            TimelineView(.periodic(from: .now, by: 1)) { _ in
                                Button {
                                    if model.canReview(point) { model.pendingReview = point }
                                } label: {
                                    Label("审批此修订", systemImage: "lock.shield")
                                }.buttonStyle(ActionStyle(accent: true)).disabled(!model.canReview(point))
                            }
                        }
                    }
                    Text(hint(review, entry)).menuLabel().fixedSize(horizontal: false, vertical: true)
                } else if point.review != nil {
                    Text("此应用和通道尚无发布修订。").foregroundStyle(Color.quiet)
                } else {
                    Text(point.issue?.message ?? "服务未就绪，未读取发布状态。").foregroundStyle(Accent.sun)
                }
            } else {
                Text("等待服务状态和发布库读取结果。").menuLabel()
            }
        }.padding(20).frame(maxWidth: .infinity, alignment: .leading).surface()
    }

    private func hint(_ page: ReviewPage, _ entry: ReviewEntry) -> String {
        if model.submitting { return "正在提交决定，请等待服务端回执。" }
        if entry.decision != .pending { return "已记录决定。控制台仅处理首次审批，不能覆盖已有决定。" }
        if !model.secure { return "当前为只读 HTTP 连接。审批需使用经过验证的 HTTPS 服务。" }
        if !model.reviewsEnabled { return "本次连接未开启审批，请在切换连接时启用。" }
        if !page.canDecide { return "当前凭据没有此范围的审批权限。" }
        if model.feedback == .unknown { return "请核对活动记录并重新连接后再操作。" }
        return "仅允许处理 30 秒内核对过的待审批修订，超时请重新检查。"
    }
}

struct ReviewSheet: View {
    @ObservedObject var model: ConsoleModel
    let point: Observation
    @State private var reason: ReviewReason?
    @State private var revision = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            PanelHeading(icon: "lock.shield", title: "确认发布审批")
            if let page = point.review, let entry = page.entry {
                VStack(alignment: .leading, spacing: 9) {
                    Text(verbatim: page.app + " / " + page.channel)
                    Text(verbatim: "R\(entry.revisionID)  ·  \(entry.version)").bold()
                    Text("配置修订 \(entry.configRevision)").foregroundStyle(Color.quiet)
                }.font(.system(size: 14, design: .monospaced))
                    .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(16).surface()
                Text("请先核验发布内容和配置。决定将写入审计记录，并可能使等待中的工作流继续或终止。")
                    .fixedSize(horizontal: false, vertical: true).foregroundStyle(Color.quiet)
                Picker("审批意见", selection: $reason) {
                    Text("选择决定与原因").tag(ReviewReason?.none)
                    ForEach(ReviewReason.allCases) { item in Text(item.label).tag(Optional(item)) }
                }
                TextField("输入 R\(String(entry.revisionID)) 确认本次操作", text: $revision).textFieldStyle(.roundedBorder)
                TimelineView(.periodic(from: .now, by: 1)) { _ in
                    HStack {
                        if !model.canReview(point) {
                            Text("状态已过期，请返回刷新。").foregroundStyle(Accent.sun)
                        }
                        Spacer()
                        Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                        Button("提交决定") {
                            guard let reason, revision == "R\(entry.revisionID)", model.canReview(point) else { return }
                            Task { await model.submitReview(point, reason: reason) }
                        }
                        .disabled(reason == nil || revision != "R\(entry.revisionID)" || !model.canReview(point))
                        .buttonStyle(ActionStyle(accent: true))
                    }
                }
            }
        }.padding(28).frame(width: 498)
    }
}

private extension Decision {
    var color: Color {
        switch self {
        case .approved: Accent.mint
        case .rejected: Accent.rose
        case .pending: Accent.sun
        }
    }
}
