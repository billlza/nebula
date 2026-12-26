import Darwin
import Foundation

struct Connection: Sendable {
    let port: UInt16
    let app: String
    let channel: String
    private let token: String

    init?(port: String, app: String, channel: String, token: String) {
        guard let number = UInt16(port), number != 0, String(number) == port,
              Snapshot.segment(app), Snapshot.segment(channel),
              (1...8192).contains(token.utf8.count), token.utf8.allSatisfy({ (33...126).contains($0) })
        else { return nil }
        self.port = number
        self.app = app
        self.channel = channel
        self.token = token
    }

    func page(before: Int64?) async throws -> Snapshot {
        let cursor = before.map(String.init) ?? "latest"
        guard before.map({ $0 > 0 }) ?? true,
              let url = URL(string: "http://127.0.0.1:\(port)/v1/releases/\(app)/\(channel)/activity/\(cursor)")
        else { throw ConsoleError.invalid }
        var request = URLRequest(url: url)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForRequest = 4
        config.timeoutIntervalForResource = 8
        let session = URLSession(configuration: config, delegate: LocalOnly(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (body, response) = try await session.bytes(for: request)
        guard let http = response as? HTTPURLResponse, http.url == url else { throw ConsoleError.invalid }
        switch http.statusCode {
        case 401, 403: throw ConsoleError.denied
        case 404: throw ConsoleError.missing
        case 200: break
        default: throw ConsoleError.unavailable
        }
        guard http.mimeType == "application/json" else { throw ConsoleError.invalid }
        guard http.expectedContentLength <= Snapshot.maxBytes else { throw ConsoleError.oversized }
        var data = Data()
        for try await byte in body {
            guard data.count < Snapshot.maxBytes else { throw ConsoleError.oversized }
            data.append(byte)
        }
        try Task.checkCancellation()
        let value = try Snapshot.decode(data)
        guard value.app == app, value.channel == channel,
              before.map({ cursor in value.events.allSatisfy { $0.id < cursor } }) ?? true
        else { throw ConsoleError.wrongScope }
        return value
    }
}

private final class LocalOnly: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

enum SnapshotFile {
    static func read(_ url: URL) throws -> Snapshot {
        guard url.isFileURL, url.host(percentEncoded: false)?.isEmpty != false else { throw ConsoleError.invalidFile }
        let fd = url.withUnsafeFileSystemRepresentation { path in
            guard let path else { return Int32(-1) }
            return Darwin.open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC)
        }
        guard fd >= 0 else { throw ConsoleError.invalidFile }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        var info = stat()
        guard fstat(fd, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG else { throw ConsoleError.invalidFile }
        guard info.st_size <= Snapshot.maxBytes else { throw ConsoleError.oversized }
        let data = try file.read(upToCount: Snapshot.maxBytes + 1) ?? Data()
        try file.close()
        guard data.count == info.st_size else { throw ConsoleError.invalidFile }
        return try Snapshot.decode(data)
    }
}
