from __future__ import annotations

import gzip
import hashlib
import os
import stat
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from registry_resources import (
    IO_CHUNK_BYTES,
    MAX_ARCHIVE_BYTES,
    MAX_ARCHIVE_COMPONENT_BYTES,
    MAX_ARCHIVE_ENTRIES,
    MAX_ARCHIVE_EXPANDED_BYTES,
    MAX_ARCHIVE_FILE_BYTES,
    MAX_ARCHIVE_PATH_BYTES,
    RegistryArchiveError,
    RegistryLimitError,
    RegistryResourceError,
    copy_bounded,
    read_bounded,
)


_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


@dataclass(frozen=True)
class ArchiveLimits:
    max_entries: int = MAX_ARCHIVE_ENTRIES
    max_file_bytes: int = MAX_ARCHIVE_FILE_BYTES
    max_total_bytes: int = MAX_ARCHIVE_EXPANDED_BYTES
    max_path_bytes: int = MAX_ARCHIVE_PATH_BYTES
    max_component_bytes: int = MAX_ARCHIVE_COMPONENT_BYTES
    max_archive_bytes: int = MAX_ARCHIVE_BYTES


@dataclass(frozen=True)
class TreeEntrySnapshot:
    path: str
    kind: str
    size: int = 0
    sha256: str = ""


@dataclass(frozen=True)
class TreeSnapshot:
    entries: tuple[TreeEntrySnapshot, ...]


def _is_reparse(status: os.stat_result) -> bool:
    attributes = getattr(status, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _require_plain_directory(path: Path) -> os.stat_result:
    try:
        status = path.lstat()
    except OSError as exc:
        raise RegistryResourceError(f"cannot inspect directory: {path}") from exc
    if stat.S_ISLNK(status.st_mode) or _is_reparse(status) or not stat.S_ISDIR(status.st_mode):
        raise RegistryArchiveError(f"archive tree contains a non-plain directory: {path}")
    return status


def _require_plain_file(path: Path) -> os.stat_result:
    try:
        status = path.lstat()
    except OSError as exc:
        raise RegistryResourceError(f"cannot inspect file: {path}") from exc
    if stat.S_ISLNK(status.st_mode) or _is_reparse(status) or not stat.S_ISREG(status.st_mode):
        raise RegistryArchiveError(f"archive tree contains a non-regular file: {path}")
    return status


def _portable_archive_path(raw_name: str, limits: ArchiveLimits) -> str:
    if "\x00" in raw_name or "\\" in raw_name or ":" in raw_name:
        raise RegistryArchiveError("archive member path contains an unsafe character")
    name = raw_name
    while name.startswith("./"):
        name = name[2:]
    if name in {"", "."}:
        return ""
    if name.startswith("/") or name.endswith("/"):
        raise RegistryArchiveError("archive member path is not a normalized relative path")
    try:
        encoded = name.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise RegistryArchiveError("archive member path is not valid UTF-8") from exc
    if len(encoded) > limits.max_path_bytes:
        raise RegistryLimitError("archive member path exceeds the configured limit")

    components = name.split("/")
    for component in components:
        if component in {"", ".", ".."}:
            raise RegistryArchiveError("archive member path contains an unsafe component")
        component_bytes = component.encode("utf-8")
        if len(component_bytes) > limits.max_component_bytes:
            raise RegistryLimitError("archive path component exceeds the configured limit")
        if component.endswith((".", " ")):
            raise RegistryArchiveError("archive path component is not portable")
        base = component.rstrip(" .").split(".", 1)[0].upper()
        if base in _WINDOWS_RESERVED:
            raise RegistryArchiveError("archive path component is not portable")
    return "/".join(components)


def _open_regular_file(path: Path) -> BinaryIO:
    before = _require_plain_file(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise RegistryResourceError(f"cannot open regular package file: {path}") from exc
    try:
        after = os.fstat(descriptor)
        if not stat.S_ISREG(after.st_mode) or _is_reparse(after):
            raise RegistryArchiveError(f"package file changed to a non-regular object: {path}")
        before_identity = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        after_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if before_identity != after_identity:
            raise RegistryResourceError(f"package file changed while it was opened: {path}")
        return os.fdopen(descriptor, "rb", closefd=True)
    except Exception:
        os.close(descriptor)
        raise


def read_plain_file_bounded(path: Path, *, maximum: int) -> bytes:
    with _open_regular_file(path) as source:
        return read_bounded(source, maximum=maximum)


def _walk_plain_tree(root: Path, limits: ArchiveLimits) -> list[tuple[str, Path, os.stat_result]]:
    _require_plain_directory(root)
    entries: list[tuple[str, Path, os.stat_result]] = []
    stack: list[tuple[str, Path]] = [("", root)]
    total_bytes = 0
    while stack:
        relative_parent, directory = stack.pop()
        try:
            children = sorted(os.scandir(directory), key=lambda child: child.name)
        except OSError as exc:
            raise RegistryResourceError(f"cannot enumerate package tree: {directory}") from exc
        next_directories: list[tuple[str, Path]] = []
        for child in children:
            relative = f"{relative_parent}/{child.name}" if relative_parent else child.name
            normalized = _portable_archive_path(relative, limits)
            path = Path(child.path)
            status = path.lstat()
            if stat.S_ISLNK(status.st_mode) or _is_reparse(status):
                raise RegistryArchiveError(f"package tree contains a symbolic link: {relative}")
            if stat.S_ISDIR(status.st_mode):
                next_directories.append((normalized, path))
            elif stat.S_ISREG(status.st_mode):
                if status.st_size > limits.max_file_bytes:
                    raise RegistryLimitError("package file exceeds the configured archive limit")
                if total_bytes > limits.max_total_bytes - status.st_size:
                    raise RegistryLimitError("package tree exceeds the configured expanded-size limit")
                total_bytes += status.st_size
            else:
                raise RegistryArchiveError(f"package tree contains a special file: {relative}")
            entries.append((normalized, path, status))
            if len(entries) > limits.max_entries:
                raise RegistryLimitError("package tree exceeds the configured entry limit")
        for item in reversed(next_directories):
            stack.append(item)
    entries.sort(key=lambda item: item[0])
    return entries


def snapshot_tree(root: Path, limits: ArchiveLimits = ArchiveLimits()) -> TreeSnapshot:
    snapshots: list[TreeEntrySnapshot] = []
    for relative, path, status in _walk_plain_tree(root, limits):
        if stat.S_ISDIR(status.st_mode):
            snapshots.append(TreeEntrySnapshot(relative, "directory"))
            continue
        digest = hashlib.sha256()
        total = 0
        with _open_regular_file(path) as source:
            while True:
                chunk = source.read(IO_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > limits.max_file_bytes:
                    raise RegistryLimitError("package file exceeds the configured archive limit")
                digest.update(chunk)
            after = os.fstat(source.fileno())
            observed_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            expected_identity = (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns)
            if observed_identity != expected_identity:
                raise RegistryResourceError(f"package file changed while hashing: {relative}")
        if total != status.st_size:
            raise RegistryResourceError(f"package file changed while hashing: {relative}")
        snapshots.append(TreeEntrySnapshot(relative, "file", total, digest.hexdigest()))
    return TreeSnapshot(tuple(snapshots))


class _BoundedWriter:
    def __init__(self, destination: BinaryIO, maximum: int):
        self.destination = destination
        self.maximum = maximum
        self.count = 0

    def write(self, data: bytes) -> int:
        if self.count > self.maximum - len(data):
            raise RegistryLimitError(f"archive exceeds the {self.maximum}-byte limit")
        written = self.destination.write(data)
        if written != len(data):
            raise RegistryResourceError("archive destination accepted a short write")
        self.count += written
        return written

    def tell(self) -> int:
        return self.destination.tell()

    def flush(self) -> None:
        self.destination.flush()


def write_package_archive(
    package_root: Path,
    destination: BinaryIO,
    limits: ArchiveLimits = ArchiveLimits(),
) -> int:
    first = snapshot_tree(package_root, limits)
    bounded = _BoundedWriter(destination, limits.max_archive_bytes)
    try:
        with gzip.GzipFile(filename="", mode="wb", fileobj=bounded, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for entry in first.entries:
                    info = tarfile.TarInfo(entry.path)
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mtime = 0
                    if entry.kind == "directory":
                        info.type = tarfile.DIRTYPE
                        info.mode = 0o700
                        info.size = 0
                        archive.addfile(info)
                        continue
                    info.type = tarfile.REGTYPE
                    info.mode = 0o600
                    info.size = entry.size
                    with _open_regular_file(package_root / Path(entry.path)) as source:
                        archive.addfile(info, source)
    except (tarfile.TarError, OSError) as exc:
        raise RegistryArchiveError("failed to create bounded package archive") from exc
    second = snapshot_tree(package_root, limits)
    if first != second:
        raise RegistryResourceError("package tree changed while its archive was created")
    destination.flush()
    return bounded.count


def _ensure_extract_directory(root: Path, relative: str) -> Path:
    current = root
    if relative:
        for component in relative.split("/"):
            current = current / component
            if current.exists():
                _require_plain_directory(current)
            else:
                current.mkdir(mode=0o700)
            os.chmod(current, 0o700)
    return current


def extract_package_archive(
    source: BinaryIO,
    extract_root: Path,
    limits: ArchiveLimits = ArchiveLimits(),
) -> TreeSnapshot:
    _require_plain_directory(extract_root)
    try:
        original_offset = source.tell()
        source.seek(0, os.SEEK_END)
        archive_size = source.tell()
        source.seek(original_offset, os.SEEK_SET)
    except (AttributeError, OSError, ValueError) as exc:
        raise RegistryResourceError("archive source must be a bounded seekable stream") from exc
    if archive_size > limits.max_archive_bytes:
        raise RegistryLimitError("compressed archive exceeds the configured limit")
    with os.scandir(extract_root) as existing:
        if next(existing, None) is not None:
            raise RegistryArchiveError("archive extraction root must be empty")

    explicit_paths: set[str] = set()
    known_directories: set[str] = set()
    file_paths: set[str] = set()
    total_bytes = 0
    entry_count = 0
    root_member_seen = False
    try:
        with tarfile.open(fileobj=source, mode="r:gz") as archive:
            for member in archive:
                relative = _portable_archive_path(member.name, limits)
                if relative == "":
                    if not member.isdir():
                        raise RegistryArchiveError("archive root entry must be a directory")
                    if root_member_seen:
                        raise RegistryArchiveError("archive contains a duplicate root entry")
                    root_member_seen = True
                    continue
                entry_count += 1
                if entry_count > limits.max_entries:
                    raise RegistryLimitError("archive exceeds the configured entry limit")
                if relative in explicit_paths:
                    raise RegistryArchiveError("archive contains a duplicate member path")
                explicit_paths.add(relative)

                components = relative.split("/")
                ancestors = ["/".join(components[:index]) for index in range(1, len(components))]
                if any(ancestor in file_paths for ancestor in ancestors):
                    raise RegistryArchiveError("archive member descends through a file")
                known_directories.update(ancestors)

                if member.isdir():
                    if relative in file_paths:
                        raise RegistryArchiveError("archive path changes type")
                    known_directories.add(relative)
                    _ensure_extract_directory(extract_root, relative)
                    continue
                if not member.isfile() or member.islnk() or member.issym():
                    raise RegistryArchiveError("archive contains a link or special entry")
                if relative in known_directories:
                    raise RegistryArchiveError("archive path changes type")
                if member.size < 0 or member.size > limits.max_file_bytes:
                    raise RegistryLimitError("archive file exceeds the configured size limit")
                if total_bytes > limits.max_total_bytes - member.size:
                    raise RegistryLimitError("archive exceeds the configured expanded-size limit")
                total_bytes += member.size
                file_paths.add(relative)

                parent = _ensure_extract_directory(extract_root, "/".join(components[:-1]))
                destination = parent / components[-1]
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                descriptor = os.open(destination, flags, 0o600)
                try:
                    with os.fdopen(descriptor, "wb", closefd=True) as output:
                        member_source = archive.extractfile(member)
                        if member_source is None:
                            raise RegistryArchiveError("archive file member has no payload")
                        with member_source:
                            copy_bounded(
                                member_source,
                                output,
                                maximum=member.size,
                                expected_length=member.size,
                            )
                    os.chmod(destination, 0o600)
                except Exception:
                    try:
                        destination.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        raise RegistryResourceError(
                            "archive extraction failed and partial-file cleanup was incomplete"
                        ) from cleanup_error
                    raise
    except RegistryResourceError:
        raise
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise RegistryArchiveError("archive is malformed or could not be extracted") from exc
    return snapshot_tree(extract_root, limits)
