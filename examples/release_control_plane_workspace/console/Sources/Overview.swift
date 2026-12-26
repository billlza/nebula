import SwiftUI

struct Breakdown {
    struct Slice: Identifiable {
        let group: FeedGroup
        let count: Int
        let start: CGFloat
        let end: CGFloat
        var id: FeedGroup { group }
    }

    struct Column: Identifiable {
        let id: Int64
        let buckets: [FeedGroup: Int]
        let count: Int
        var name: String { id == 0 ? "未关联" : "R\(id)" }
    }

    let slices: [Slice]
    let columns: [Column]
    let maximum: Int
    let revisions: Int
    let runs: Int

    init(_ events: [Activity]) {
        let byGroup = Dictionary(grouping: events, by: { $0.kind.section })
        let byVersion = Dictionary(grouping: events, by: \.revision)
        var offset = 0
        slices = FeedGroup.allCases.dropFirst().compactMap { group in
            guard let count = byGroup[group]?.count else { return nil }
            defer { offset += count }
            return Slice(group: group, count: count, start: CGFloat(offset) / CGFloat(events.count),
                         end: CGFloat(offset + count) / CGFloat(events.count))
        }
        revisions = byVersion.keys.filter { $0 > 0 }.count
        runs = Set(events.map(\.run).filter { $0 > 0 }).count
        columns = byVersion.keys.sorted().suffix(10).compactMap { id in
            guard let rows = byVersion[id] else { return nil }
            return Column(id: id, buckets: Dictionary(grouping: rows, by: { $0.kind.section }).mapValues(\.count),
                          count: rows.count)
        }
        maximum = columns.map(\.count).max() ?? 1
    }
}

struct Overview: View {
    @ObservedObject var model: ConsoleModel
    let stats: Breakdown
    let count: Int

    var body: some View {
        HStack(spacing: 22) {
            ZStack {
                Circle().stroke(.white.opacity(0.065), lineWidth: 13)
                ForEach(stats.slices) { slice in
                    let gap: CGFloat = stats.slices.count > 1 ? 0.003 : 0
                    Circle().trim(from: slice.start + gap, to: slice.end - gap)
                        .stroke(slice.group.color, lineWidth: 13)
                        .rotationEffect(.degrees(-90))
                        .opacity(model.group == .all || model.group == slice.group ? 1 : 0.25)
                        .help("\(slice.group.rawValue) · \(slice.count)")
                }
                VStack(spacing: 1) {
                    Text("\(count)").font(.system(size: 34, weight: .semibold, design: .rounded))
                    Text("本页事件").menuLabel()
                }
            }.frame(width: 116, height: 116).padding(.horizontal, 8)
                .accessibilityElement(children: .combine)
            VStack(alignment: .leading, spacing: 14) {
                metric("关联修订", stats.revisions, "square.stack.3d.up")
                metric("执行记录", stats.runs, "play.circle")
            }
            Divider().padding(.vertical, 4)
            VStack(alignment: .leading, spacing: 9) {
                HStack {
                    Text("修订活动").font(.system(size: 14, weight: .semibold))
                    Spacer()
                    Text(stats.revisions > 10 ? "本页最新 10 个修订" : "按事件数分布").menuLabel()
                }
                if stats.columns.isEmpty {
                    Text("当前范围还没有发布记录").foregroundStyle(Color.quiet)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    HStack(alignment: .bottom, spacing: 5) {
                        ForEach(stats.columns) { column in
                            let active = model.revision == column.id
                            Button {
                                model.revision = active ? nil : column.id
                                model.selected = nil
                            } label: {
                                VStack(spacing: 5) {
                                    Text("\(column.count)").font(.system(size: 11, weight: .medium, design: .rounded))
                                    VStack(spacing: 0) {
                                        ForEach(stats.slices) { slice in
                                            if let size = column.buckets[slice.group] {
                                                Rectangle().fill(slice.group.color)
                                                    .frame(height: 68 * CGFloat(size) / CGFloat(stats.maximum))
                                            }
                                        }
                                    }.frame(maxWidth: 31).clipShape(RoundedRectangle(cornerRadius: 4))
                                    Text(column.name).font(.system(size: 11, weight: .medium))
                                        .foregroundStyle(active ? .white : Color.quiet)
                                        .lineLimit(1).minimumScaleFactor(0.8)
                                }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                                    .opacity(model.revision == nil || active ? 1 : 0.52)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .help("\(column.name) · \(column.count) 条事件，点击筛选")
                            .accessibilityLabel("\(column.name)，\(column.count) 条事件")
                            .accessibilityAddTraits(active ? .isSelected : [])
                        }
                    }.frame(maxWidth: CGFloat(stats.columns.count) * 78)
                }
            }
        }
        .padding(.horizontal, 24).padding(.vertical, 18)
        .frame(height: 176)
        .background(LinearGradient(colors: [Color(rgb: 0x242442), Color(rgb: 0x151c30), Color.panel],
                                   startPoint: .topLeading, endPoint: .bottomTrailing))
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .surface()
    }

    private func metric(_ label: String, _ value: Int, _ icon: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Label(label, systemImage: icon).menuLabel()
            Text("\(value)").font(.system(size: 23, weight: .semibold, design: .rounded))
        }.frame(width: 90, alignment: .leading)
    }
}
