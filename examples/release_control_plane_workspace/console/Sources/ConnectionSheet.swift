import AppKit
import Security
import SwiftUI

struct ConnectSheet: View {
    @ObservedObject var model: ConsoleModel
    @State private var port = ""
    @State private var app = ""
    @State private var channel = ""
    @State private var token = ""
    @State private var tls = false
    @State private var approval = false
    @State private var authority: Data?
    @State private var certificateName: String?
    @State private var invalidCertificate = false
    @Environment(\.dismiss) private var dismiss

    private var destination: Connection? {
        guard !invalidCertificate else { return nil }
        return Connection(port: port, app: app, channel: channel, token: token,
                          transport: tls ? .https(authority: authority) : .local,
                          reviewsEnabled: tls && approval)
    }

    private func chooseCertificate() {
        let picker = NSOpenPanel()
        picker.canChooseDirectories = false
        picker.message = "请从可信来源选择 DER 格式的 CA 公共证书。仅在本次连接中使用。"
        guard picker.runModal() == .OK, let url = picker.url else { return }
        do {
            let data = try SnapshotFile.bytes(url)
            guard SecCertificateCreateWithData(nil, data as CFData) != nil else { throw ConsoleError.invalid }
            authority = data
            certificateName = url.lastPathComponent
            invalidCertificate = false
        } catch {
            authority = nil
            certificateName = nil
            invalidCertificate = true
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Label("连接本机服务", systemImage: "lock.shield").font(.title2.bold())
            Text("仅访问 127.0.0.1。请确认端口属于你信任的服务。凭据仅在本次连接中使用。")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Picker("传输方式", selection: $tls) {
                Text("HTTP · 只读").tag(false)
                Text("HTTPS · 验证证书").tag(true)
            }.pickerStyle(.segmented).labelsHidden()
                .onChange(of: tls) { _, _ in
                    token = ""
                    approval = false
                    invalidCertificate = false
                    certificateName = nil
                    authority = nil
                }
            if tls {
                HStack {
                    Button("选择私有 CA", action: chooseCertificate)
                    if invalidCertificate {
                        Text("请选择有效的 DER 证书").foregroundStyle(.orange)
                    } else {
                        Text(certificateName ?? "使用系统信任的证书").lineLimit(1).truncationMode(.middle)
                    }
                    if invalidCertificate || authority != nil {
                        Button("恢复系统信任") {
                            authority = nil
                            invalidCertificate = false
                            certificateName = nil
                        }
                    }
                }.font(.caption)
                Toggle("允许本次会话进行发布审批", isOn: $approval)
            }
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 11) {
                GridRow { Text("端口"); TextField("40480", text: $port) }
                GridRow { Text("应用"); TextField("应用标识", text: $app) }
                GridRow { Text("通道"); TextField("通道标识", text: $channel) }
                GridRow { Text("凭据"); SecureField(approval ? "范围受限的审批凭据" : "只读令牌", text: $token) }
            }.textFieldStyle(.roundedBorder)
            Text(tls ? "证书须匹配 127.0.0.1。是否允许审批由服务端按应用和通道判定。" :
                    "HTTP 无法验证服务身份。请仅使用范围受限的只读凭据。")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Spacer()
                Button("连接并读取") {
                    if let destination {
                        token = ""
                        model.connect(destination)
                        dismiss()
                    }
                }.disabled(destination == nil).keyboardShortcut(.defaultAction)
            }
        }
        .padding(28).frame(width: 460)
        .onAppear {
            tls = model.secure
            port = model.port
            app = model.page?.app ?? "nebula"
            channel = model.page?.channel ?? "stable"
        }
    }
}
