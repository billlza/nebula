import SwiftUI

struct EventRow: View {
    let event: Activity
    let selected: Bool
    let select: () -> Void
    @State private var hovered = false

    var body: some View {
        let category = event.kind.section
        Button(action: select) {
            HStack(spacing: 8) {
                HStack(spacing: 11) {
                    Image(systemName: category.icon).font(.system(size: 14, weight: .medium))
                        .frame(width: 30, height: 30).foregroundStyle(category.color).accessibilityHidden(true)
                        .background(category.color.opacity(0.13), in: RoundedRectangle(cornerRadius: 9))
                    Text(event.kind.label).font(.system(size: 13, weight: .medium)).lineLimit(1)
                    Text("#\(event.id)").font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(Color.quiet).lineLimit(1).layoutPriority(-1)
                }.frame(maxWidth: .infinity, alignment: .leading)
                Text(event.revision == 0 ? "—" : event.revisionName).lineLimit(1).truncationMode(.middle)
                    .frame(width: 64, alignment: .leading).help(event.revisionName)
                Text(event.run == 0 ? "—" : event.runName).lineLimit(1).truncationMode(.middle)
                    .frame(width: 55, alignment: .leading).help(event.runName)
                Text(event.date, format: .dateTime.hour(.twoDigits(amPM: .omitted)).minute().second())
                    .foregroundStyle(Color.quiet).frame(width: 85, alignment: .trailing)
            }.font(.system(size: 12, design: .monospaced)).padding(.horizontal, 14)
                .frame(height: 49).contentShape(Rectangle())
                .background(selected ? Color.lilac.opacity(0.14) : Color.white.opacity(hovered ? 0.055 : 0),
                            in: RoundedRectangle(cornerRadius: 9))
                .overlay(alignment: .leading) {
                    if selected { Capsule().fill(Color.lilac).frame(width: 3, height: 23) }
                }
        }.buttonStyle(.plain).onHover { hovered = $0 }
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct DetailPane: View {
    @ObservedObject var model: ConsoleModel
    let page: Snapshot
    let event: Activity?
    @State private var copied: Bool?
    @State private var copying = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("事件详情").font(.system(size: 16, weight: .semibold))
                Spacer()
                if let event { Text("#\(event.id)").font(.system(size: 12, design: .monospaced)).foregroundStyle(Color.quiet).lineLimit(1).minimumScaleFactor(0.75) }
            }.frame(height: 61)
            if let event {
                ScrollView {
                    VStack(alignment: .leading, spacing: 15) {
                        let section = event.kind.section
                        HStack(spacing: 8) {
                            Image(systemName: section.icon)
                            Text(section.rawValue)
                        }.foregroundStyle(section.color).font(.system(size: 12, weight: .medium))
                            .padding(.horizontal, 10).padding(.vertical, 6)
                            .background(section.color.opacity(0.12), in: Capsule())
                        Text(event.kind.label).font(.system(size: 20, weight: .semibold))
                        Text(event.kind.rawValue).font(.system(size: 11, design: .monospaced))
                            .foregroundStyle(Color.quiet).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                        Divider()
                        row("关联修订", event.revisionName)
                        row("执行编号", event.runName)
                        row("记录日期", event.date.formatted(.dateTime.year().month(.twoDigits).day(.twoDigits)))
                        row("本地时间", event.date.formatted(.dateTime.hour(.twoDigits(amPM: .omitted)).minute().second().secondFraction(.fractional(3))))
                        if event.revision > 0 {
                            Button {
                                model.showRevision(of: event)
                            } label: {
                                HStack {
                                    Text("查看同一修订")
                                    Image(systemName: "arrow.up.right")
                                }
                            }.buttonStyle(.plain).foregroundStyle(Color.lilac)
                        }
                    }.padding(.top, 3).frame(maxWidth: .infinity, alignment: .leading)
                }
                Button {
                    let board = NSPasteboard.general
                    board.clearContents()
                    copied = board.setString(page.summary(event), forType: .string)
                    copying = true
                } label: {
                    Label(copied.map { $0 ? "已复制" : "复制失败" } ?? "复制事件摘要",
                          systemImage: copied == true ? "checkmark" : "doc.on.doc")
                        .frame(maxWidth: .infinity)
                }.buttonStyle(ActionStyle()).padding(.top, 12).padding(.bottom, 17)
                    .onChange(of: event.id) { _, _ in copied = nil }
                    .task(id: copying) {
                        if copying {
                            do { try await Task.sleep(for: .seconds(2)) } catch { return }
                            copying = false
                            copied = nil
                        }
                    }
            } else {
                Text("选择一条记录查看详情").foregroundStyle(Color.quiet)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }.padding(.horizontal, 18)
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).foregroundStyle(Color.quiet)
            Spacer()
            Text(value).monospacedDigit().textSelection(.enabled)
        }.font(.system(size: 13))
    }
}
