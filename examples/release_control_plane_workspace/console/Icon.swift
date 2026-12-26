import AppKit
import SwiftUI

private struct AppTile: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 180, style: .continuous)
                .fill(LinearGradient(colors: [Color(rgb: 0x4c43a1), Color(rgb: 0x17182e), Color(rgb: 0x102044)],
                                     startPoint: .topLeading, endPoint: .bottomTrailing))
                .overlay(RoundedRectangle(cornerRadius: 180, style: .continuous).stroke(.white.opacity(0.18), lineWidth: 6))
                .frame(width: 824, height: 824)
                .shadow(color: .black.opacity(0.28), radius: 20, y: 18)
            Orbit(size: 612)
        }.frame(width: 1024, height: 1024)
    }
}

@main
struct Icon {
    @MainActor static func main() throws {
        let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let renderer = ImageRenderer(content: AppTile())
        for size in [16, 32, 128, 256, 512] {
            for scale in [1, 2] {
                renderer.scale = CGFloat(size * scale) / 1024
                guard let image = renderer.cgImage,
                      let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
                else { throw CocoaError(.fileWriteUnknown) }
                let suffix = scale == 1 ? "" : "@2x"
                try png.write(to: destination.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
            }
        }
    }
}
