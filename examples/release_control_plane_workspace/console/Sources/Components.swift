import SwiftUI

enum Accent {
    static let mint = Color(rgb: 0x59e2c0)
    static let sun = Color(rgb: 0xffbd75)
    static let rose = Color(rgb: 0xff889b)
    static let sky = Color(rgb: 0x74bdff)
}

struct SignalLabel: View {
    let title: String
    let color: Color
    var icon: String = "circle.fill"

    var body: some View {
        HStack(spacing: 7) {
            Image(systemName: icon).font(.system(size: icon == "circle.fill" ? 7 : 12, weight: .semibold))
            Text(title).font(.system(size: 12, weight: .semibold)).lineLimit(1)
        }
        .padding(.horizontal, 10).padding(.vertical, 6).foregroundStyle(color)
        .background(color.opacity(0.1), in: Capsule())
        .accessibilityElement(children: .combine)
    }
}

struct PanelHeading: View {
    let icon: String
    let title: String
    var color = Color.lilac

    var body: some View {
        HStack(spacing: 9) {
            Image(systemName: icon).font(.system(size: 15, weight: .semibold)).foregroundStyle(color)
            Text(title).font(.system(size: 16, weight: .semibold))
        }.accessibilityAddTraits(.isHeader)
    }
}

struct Counter: View {
    let label: String
    let value: String
    var unit = ""
    var color = Color.white

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).menuLabel()
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.system(size: 24, weight: .semibold, design: .rounded))
                    .monospacedDigit().lineLimit(1).minimumScaleFactor(0.65).foregroundStyle(color)
                if !unit.isEmpty { Text(unit).menuLabel() }
            }
        }.frame(maxWidth: .infinity, alignment: .leading).accessibilityElement(children: .combine)
    }
}

struct Callout: View {
    let message: String
    var success = false

    var body: some View {
        let color = success ? Accent.mint : Accent.sun
        Label(message, systemImage: success ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
            .font(.system(size: 13, weight: .medium)).foregroundStyle(color)
            .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
            .padding(12).background(color.opacity(0.085), in: RoundedRectangle(cornerRadius: 10))
    }
}

struct NetworkBadge: View {
    let secure: Bool
    var body: some View {
        SignalLabel(title: secure ? "HTTPS" : "本机 HTTP", color: secure ? Accent.mint : Accent.sky,
                    icon: secure ? "lock.fill" : "desktopcomputer")
    }
}
