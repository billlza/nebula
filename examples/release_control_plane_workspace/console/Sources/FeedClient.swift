import Foundation
import Security

enum Transport: Sendable {
    case local
    case https(authority: Data?)

    var secure: Bool {
        if case .https = self { return true }
        return false
    }
}

struct Connection: Sendable {
    let port: UInt16
    let app: String
    let channel: String
    let transport: Transport
    let reviewsEnabled: Bool
    private let token: String

    init?(port: String, app: String, channel: String, token: String,
          transport: Transport = .local, reviewsEnabled: Bool = false) {
        guard let number = UInt16(port), number != 0, String(number) == port,
              Snapshot.segment(app), Snapshot.segment(channel),
              (1...8192).contains(token.utf8.count), token.utf8.allSatisfy({ (33...126).contains($0) }),
              !reviewsEnabled || transport.secure
        else { return nil }
        if case let .https(authority?) = transport {
            guard authority.count <= Snapshot.maxBytes,
                  SecCertificateCreateWithData(nil, authority as CFData) != nil else { return nil }
        }
        self.port = number
        self.app = app
        self.channel = channel
        self.token = token
        self.transport = transport
        self.reviewsEnabled = reviewsEnabled
    }

    private var scope: String { "/v1/releases/\(app)/\(channel)" }

    private func session() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForRequest = 4
        config.timeoutIntervalForResource = 8
        return URLSession(configuration: config, delegate: LocalOnly(transport), delegateQueue: nil)
    }

    private func send(_ request: URLRequest, in client: URLSession) async throws -> (URLSession.AsyncBytes, URLResponse) {
        do {
            return try await client.bytes(for: request)
        } catch let error as URLError {
            try Task.checkCancellation()
            switch error.code {
            // URLSession reports delegate-rejected private anchors as a
            // cancelled load even though the initiating task is still live.
            case .cancelled where transport.secure:
                throw ConsoleError.trust
            case .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot, .serverCertificateUntrusted,
                 .serverCertificateNotYetValid, .secureConnectionFailed, .userCancelledAuthentication:
                throw ConsoleError.trust
            default: throw error
            }
        }
    }

    private func fetch(_ path: String, in session: URLSession, submission: ReviewSubmission? = nil,
                       limit: Int = 4096) async throws -> (Int, Data) {
        try Task.checkCancellation()
        let scheme = transport.secure ? "https" : "http"
        guard let url = URL(string: "\(scheme)://127.0.0.1:\(port)\(path)") else { throw ConsoleError.invalid }
        var request = URLRequest(url: url)
        if path.hasPrefix(scope + "/") {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if let submission {
            guard reviewsEnabled, transport.secure, path == scope + "/review" else { throw ConsoleError.insecure }
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.setValue("\"\(submission.revisionID)\"", forHTTPHeaderField: "If-Match")
            request.httpBody = try JSONEncoder().encode(submission)
        }
        let (body, response) = try await send(request, in: session)
        guard let http = response as? HTTPURLResponse, http.url == url else { throw ConsoleError.invalid }
        switch http.statusCode {
        case 401, 403: throw ConsoleError.denied
        case 404: throw ConsoleError.missing
        case 409, 428: throw ConsoleError.conflict
        case 200: break
        case 503 where path == "/readyz": break
        default: throw ConsoleError.unavailable
        }
        guard http.mimeType == "application/json" else { throw ConsoleError.invalid }
        guard http.expectedContentLength <= limit else { throw ConsoleError.oversized }
        var data = Data()
        for try await byte in body {
            guard data.count < limit else { throw ConsoleError.oversized }
            data.append(byte)
        }
        try Task.checkCancellation()
        return (http.statusCode, data)
    }

    func page(before: Int64?) async throws -> Snapshot {
        guard before.map({ $0 > 0 }) ?? true else { throw ConsoleError.invalid }
        let client = session()
        defer { client.invalidateAndCancel() }
        let cursor = before.map(String.init) ?? "latest"
        let (_, data) = try await fetch(scope + "/activity/" + cursor, in: client, limit: Snapshot.maxBytes)
        let value = try Snapshot.decode(data)
        guard value.app == app, value.channel == channel,
              before.map({ cursor in value.events.allSatisfy { $0.id < cursor } }) ?? true
        else { throw ConsoleError.wrongScope }
        return value
    }

    private func probe(_ path: String, in client: URLSession) async throws -> ProbeState {
        do {
            let (status, data) = try await fetch(path, in: client)
            let probe = try JSONDecoder().decode(HealthProbe.self, from: data)
            return try probe.state(path: path, status: status)
        } catch ConsoleError.denied { throw ConsoleError.denied }
        catch ConsoleError.wrongScope { throw ConsoleError.wrongScope }
        catch ConsoleError.trust { throw ConsoleError.trust }
        catch {
            try Task.checkCancellation()
            return .unavailable
        }
    }

    func observe() async throws -> Observation {
        let client = session()
        defer { client.invalidateAndCancel() }
        let start = ContinuousClock.now
        async let live = probe("/healthz", in: client)
        async let ready = probe("/readyz", in: client)
        let (liveness, readiness) = try await (live, ready)
        var review: ReviewPage?
        var issue: ConsoleError?
        if readiness == .ok {
            do {
                let (_, data) = try await fetch(scope + "/review", in: client)
                review = try ReviewPage.decode(data, app: app, channel: channel)
            } catch ConsoleError.denied { throw ConsoleError.denied }
            catch ConsoleError.wrongScope { throw ConsoleError.wrongScope }
            catch ConsoleError.trust { throw ConsoleError.trust }
            catch { issue = error as? ConsoleError ?? .unavailable }
        }
        try Task.checkCancellation()
        let elapsed = (ContinuousClock.now - start).components
        let ms = Double(elapsed.seconds) * 1000 + Double(elapsed.attoseconds) / 1e15
        return Observation(live: liveness, ready: readiness, elapsedMS: ms, review: review, issue: issue)
    }

    func submit(_ submission: ReviewSubmission) async throws -> ReviewPage {
        guard reviewsEnabled && transport.secure else { throw ConsoleError.insecure }
        guard submission.app == app && submission.channel == channel else { throw ConsoleError.wrongScope }
        let client = session()
        defer { client.invalidateAndCancel() }
        let (_, data) = try await fetch(scope + "/review", in: client, submission: submission)
        let receipt = try ReviewPage.decode(data, app: app, channel: channel)
        guard receipt.canDecide, let entry = receipt.entry, submission.matches(entry) else { throw ConsoleError.invalid }
        return receipt
    }
}

private final class LocalOnly: NSObject, URLSessionTaskDelegate {
    let transport: Transport
    init(_ transport: Transport) { self.transport = transport }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, space.host == "127.0.0.1",
              transport.secure else { return completionHandler(.cancelAuthenticationChallenge, nil) }
        guard case let .https(authority?) = transport else {
            return completionHandler(.performDefaultHandling, nil)
        }
        // The operator's private CA replaces system anchors for this connection only.
        guard let trust = space.serverTrust, let ca = SecCertificateCreateWithData(nil, authority as CFData),
              SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, space.host as CFString)) == errSecSuccess,
              SecTrustSetAnchorCertificates(trust, [ca] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil)
        else { return completionHandler(.cancelAuthenticationChallenge, nil) }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}
