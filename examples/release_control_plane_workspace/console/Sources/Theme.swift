import SwiftUI

extension Color {
    init(rgb: Int) {
        self.init(.sRGB, red: Double(rgb >> 16 & 255) / 255, green: Double(rgb >> 8 & 255) / 255,
                  blue: Double(rgb & 255) / 255)
    }
    static let canvas = Color(rgb: 0x0c101a)
    static let panel = Color(rgb: 0x141a28)
    static let quiet = Color(rgb: 0xa1aec6)
    static let lilac = Color(rgb: 0xaca3ff)
    static let rule = Color.white.opacity(0.085)
}

extension FeedGroup {
    var color: Color {
        switch self {
        case .all: .lilac
        case .release: Color(rgb: 0x6dabff)
        case .config: Color(rgb: 0x48d6c1)
        case .approval: Color(rgb: 0xf9bb71)
        case .apply: Color(rgb: 0xff8baf)
        case .workflow: Color(rgb: 0x9988ff)
        }
    }
    var icon: String {
        switch self {
        case .all: "square.grid.2x2.fill"
        case .release: "shippingbox"
        case .config: "slider.horizontal.3"
        case .approval: "checkmark.seal"
        case .apply: "play.circle"
        case .workflow: "point.3.connected.trianglepath.dotted"
        }
    }
}

struct Orbit: View {
    var size: CGFloat = 36

    var body: some View {
        ZStack {
            Ellipse()
                .stroke(LinearGradient(colors: [Color(rgb: 0x7deee5), .lilac, Color(rgb: 0x7450ff)],
                                       startPoint: .leading, endPoint: .trailing), lineWidth: size * 0.054)
                .frame(width: size * 1.02, height: size * 0.41)
                .rotationEffect(.degrees(-34))
            Path { path in
                path.move(to: CGPoint(x: size * 0.5, y: 0))
                path.addQuadCurve(to: CGPoint(x: size * 0.88, y: size * 0.5),
                                  control: CGPoint(x: size * 0.54, y: size * 0.46))
                path.addQuadCurve(to: CGPoint(x: size * 0.5, y: size),
                                  control: CGPoint(x: size * 0.54, y: size * 0.54))
                path.addQuadCurve(to: CGPoint(x: size * 0.12, y: size * 0.5),
                                  control: CGPoint(x: size * 0.46, y: size * 0.54))
                path.addQuadCurve(to: CGPoint(x: size * 0.5, y: 0),
                                  control: CGPoint(x: size * 0.46, y: size * 0.46))
            }
            .fill(LinearGradient(colors: [.white, Color(rgb: 0xe3f2ff), .lilac],
                                 startPoint: .top, endPoint: .bottom))
            Circle().fill(.white).frame(width: size * 0.1).offset(x: -size * 0.28, y: -size * 0.31)
        }.frame(width: size, height: size)
            .shadow(color: .lilac.opacity(0.42), radius: size * 0.16)
            .accessibilityHidden(true)
    }
}

struct ActionStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    var accent = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 13, weight: .medium))
            .padding(.horizontal, 13).frame(height: 34)
            .background(accent ? Color(rgb: 0x6a57df) : Color.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 9))
            .overlay(RoundedRectangle(cornerRadius: 9).stroke(.white.opacity(0.11)))
            .opacity(!enabled ? 0.45 : configuration.isPressed ? 0.65 : 1)
    }
}

extension View {
    func surface(radius: CGFloat = 16) -> some View {
        self.background(Color.panel, in: RoundedRectangle(cornerRadius: radius))
            .overlay(RoundedRectangle(cornerRadius: radius).stroke(Color.rule))
    }
    func menuLabel() -> some View {
        self.foregroundStyle(Color.quiet).font(.system(size: 12, weight: .medium))
    }
}
