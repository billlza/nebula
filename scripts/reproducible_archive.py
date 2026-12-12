#!/usr/bin/env python3
from __future__ import annotations

import gzip
import os
import stat
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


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


def _archive_members(stage_root: Path) -> list[tuple[Path, PurePosixPath, os.stat_result]]:
    stage_status = stage_root.lstat()
    if stat.S_ISLNK(stage_status.st_mode):
        raise ValueError(f"release staging root is a symbolic link: {stage_root}")
    root = stage_root.resolve(strict=True)
    root_status = root.lstat()
    if not stat.S_ISDIR(root_status.st_mode):
        raise ValueError(f"release staging root is not a directory: {stage_root}")

    members: list[tuple[Path, PurePosixPath, os.stat_result]] = [
        (root, PurePosixPath(root.name), root_status)
    ]
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        status = path.lstat()
        if stat.S_ISLNK(status.st_mode):
            raise ValueError(f"release staging tree contains a symbolic link: {path}")
        if not stat.S_ISDIR(status.st_mode) and not stat.S_ISREG(status.st_mode):
            raise ValueError(f"release staging tree contains an unsupported file type: {path}")
        relative = PurePosixPath(path.relative_to(root).as_posix())
        members.append((path, PurePosixPath(root.name) / relative, status))
    return members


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
    members = _archive_members(stage_root)
    temporary_path = _temporary_output_path(output_path)
    try:
        with temporary_path.open("wb") as raw_output:
            with gzip.GzipFile(
                filename="",
                mode="wb",
                compresslevel=9,
                fileobj=raw_output,
                mtime=epoch,
            ) as compressed_output:
                with tarfile.open(
                    fileobj=compressed_output,
                    mode="w",
                    format=tarfile.PAX_FORMAT,
                ) as archive:
                    for source, archive_path, source_status in members:
                        info = tarfile.TarInfo(archive_path.as_posix())
                        info.uid = 0
                        info.gid = 0
                        info.uname = ""
                        info.gname = ""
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
                        with source.open("rb") as input_file:
                            archive.addfile(info, input_file)
        _commit_archive(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _zip_timestamp(epoch: int) -> tuple[int, int, int, int, int, int]:
    timestamp = datetime.fromtimestamp(epoch, tz=timezone.utc)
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
    members = _archive_members(stage_root)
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
            for source, archive_path, source_status in members:
                is_directory = stat.S_ISDIR(source_status.st_mode)
                name = archive_path.as_posix() + ("/" if is_directory else "")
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
                with source.open("rb") as input_file, archive.open(info, "w") as output_file:
                    while True:
                        chunk = input_file.read(1024 * 1024)
                        if not chunk:
                            break
                        output_file.write(chunk)
        _commit_archive(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
