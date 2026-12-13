"""Build normalized release archives from a consistent staging tree."""

from __future__ import annotations

import gzip
import os
import stat
import tarfile
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

_DEFAULT_EPOCH = 0
_MAX_EPOCH = (1 << 32) - 1
_FILE_MODE = 0o644
_EXECUTABLE_MODE = 0o755
_DIRECTORY_MODE = 0o755


def archive_epoch(environment: dict[str, str] | None = None) -> int:
    values = os.environ if environment is None else environment
    raw = values.get("SOURCE_DATE_EPOCH")
    if raw is None:
        return _DEFAULT_EPOCH
    if not raw or not raw.isascii() or not raw.isdecimal():
        raise ValueError("SOURCE_DATE_EPOCH must be an unsigned decimal integer")
    epoch = int(raw, 10)
    if epoch > _MAX_EPOCH:
        raise ValueError(f"SOURCE_DATE_EPOCH must be no greater than {_MAX_EPOCH}")
    return epoch


def _normalized_mode(source_mode: int) -> int:
    return _EXECUTABLE_MODE if source_mode & 0o111 else _FILE_MODE


_Member = tuple[Path, str, os.stat_result]


def _archive_members(stage_root: Path, *, zip_names: bool) -> list[_Member]:
    if stat.S_ISLNK(stage_root.lstat().st_mode):
        raise ValueError(f"release staging root is a symbolic link: {stage_root}")
    root = stage_root.resolve(strict=True)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError(f"release staging root is not a directory: {stage_root}")

    members: list[_Member] = []
    pending = [root]
    while pending:
        path = pending.pop()
        status = path.lstat()
        name = path.relative_to(root.parent).as_posix()
        if stat.S_ISLNK(status.st_mode):
            raise ValueError(f"release staging tree contains a symbolic link: {path}")
        if stat.S_ISDIR(status.st_mode):
            if zip_names:
                name += "/"
            # Enumeration failures must stop publication instead of dropping a subtree.
            with os.scandir(path) as children:
                pending.extend(Path(child.path) for child in children)
        elif not stat.S_ISREG(status.st_mode):
            raise ValueError(f"release staging tree contains an unsupported file type: {path}")
        members.append((path, name, status))
    members.sort(key=lambda member: member[1])
    return members


def _file_stamp(status: os.stat_result) -> tuple[int, ...]:
    # Only compare fields shared by the path and descriptor APIs. On Windows
    # an executable suffix can affect mode, and ctime can differ by API.
    return (
        status.st_dev,
        status.st_ino,
        stat.S_IFMT(status.st_mode),
        status.st_size,
        status.st_mtime_ns,
    )


def _unchanged(before: os.stat_result, after: os.stat_result) -> bool:
    # Compare mode and change time within each API. Reads may advance atime.
    return (
        _file_stamp(before) == _file_stamp(after)
        and before.st_mode == after.st_mode
        and before.st_ctime_ns == after.st_ctime_ns
    )


@contextmanager
def _member_stream(path: Path, expected: os.stat_result) -> Iterator[BinaryIO]:
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if _file_stamp(opened) != _file_stamp(expected):
            raise ValueError(f"release staging file changed before reading: {path}")
        yield stream
        if (
            stream.tell() != expected.st_size
            or stream.read(1)
            or not _unchanged(opened, os.fstat(stream.fileno()))
        ):
            raise ValueError(f"release staging file changed during reading: {path}")


def _verify_members(stage_root: Path, members: list[_Member], *, zip_names: bool) -> None:
    current = _archive_members(stage_root, zip_names=zip_names)
    if len(members) != len(current):
        raise ValueError("release staging tree changed during packaging")
    for (path, name, before), (_, actual, after) in zip(members, current, strict=True):
        if name != actual or not _unchanged(before, after):
            raise ValueError(f"release staging entry changed during packaging: {path}")


def _temporary_output_path(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw_path = tempfile.mkstemp(
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".tmp",
    )
    os.close(descriptor)
    return Path(raw_path)


def _commit_archive(temporary_path: Path, output_path: Path) -> None:
    temporary_path.chmod(_FILE_MODE)
    os.replace(temporary_path, output_path)


def write_reproducible_tar_gz(stage_root: Path, output_path: Path, epoch: int) -> None:
    if epoch < 0 or epoch > _MAX_EPOCH:
        raise ValueError(f"archive epoch must be between 0 and {_MAX_EPOCH}")
    members = _archive_members(stage_root, zip_names=False)
    temporary_path = _temporary_output_path(output_path)
    try:
        with (
            temporary_path.open("wb") as raw_output,
            gzip.GzipFile(
                filename="", mode="wb", compresslevel=9, fileobj=raw_output, mtime=epoch
            ) as compressed_output,
            tarfile.open(
                fileobj=compressed_output, mode="w", format=tarfile.PAX_FORMAT
            ) as archive,
        ):
            for source, name, source_status in members:
                info = tarfile.TarInfo(name)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = epoch
                info.pax_headers = {}
                if stat.S_ISDIR(source_status.st_mode):
                    info.type = tarfile.DIRTYPE
                    info.mode = _DIRECTORY_MODE
                    info.size = 0
                    archive.addfile(info)
                    continue
                info.type = tarfile.REGTYPE
                info.mode = _normalized_mode(source_status.st_mode)
                info.size = source_status.st_size
                with _member_stream(source, source_status) as input_file:
                    archive.addfile(info, input_file)
        _verify_members(stage_root, members, zip_names=False)
        _commit_archive(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _zip_timestamp(epoch: int) -> tuple[int, int, int, int, int, int]:
    timestamp = datetime.fromtimestamp(epoch, tz=UTC)
    if timestamp.year < 1980:
        return (1980, 1, 1, 0, 0, 0)
    return (
        timestamp.year,
        timestamp.month,
        timestamp.day,
        timestamp.hour,
        timestamp.minute,
        timestamp.second - (timestamp.second % 2),
    )


def write_reproducible_zip(stage_root: Path, output_path: Path, epoch: int) -> None:
    if epoch < 0 or epoch > _MAX_EPOCH:
        raise ValueError(f"archive epoch must be between 0 and {_MAX_EPOCH}")
    members = _archive_members(stage_root, zip_names=True)
    timestamp = _zip_timestamp(epoch)
    temporary_path = _temporary_output_path(output_path)
    try:
        with zipfile.ZipFile(
            temporary_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
            allowZip64=True,
        ) as archive:
            archive.comment = b""
            for source, name, source_status in members:
                is_directory = stat.S_ISDIR(source_status.st_mode)
                info = zipfile.ZipInfo(filename=name, date_time=timestamp)
                info.create_system = 3
                info.extra = b""
                info.comment = b""
                if is_directory:
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = ((stat.S_IFDIR | _DIRECTORY_MODE) << 16) | 0x10
                    archive.writestr(info, b"")
                    continue
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | _normalized_mode(source_status.st_mode)) << 16
                info.file_size = source_status.st_size
                with (
                    _member_stream(source, source_status) as input_file,
                    archive.open(info, "w") as output_file,
                ):
                    remaining = source_status.st_size
                    while remaining:
                        chunk = input_file.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError(f"release staging file changed during reading: {source}")
                        if output_file.write(chunk) != len(chunk):
                            raise OSError(f"incomplete ZIP member write: {name}")
                        remaining -= len(chunk)
        _verify_members(stage_root, members, zip_names=True)
        _commit_archive(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
