import Darwin
import Foundation

enum SnapshotFile {
    static func read(_ url: URL) throws -> Snapshot { try Snapshot.decode(bytes(url)) }

    static func bytes(_ url: URL) throws -> Data {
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
        return data
    }
}
