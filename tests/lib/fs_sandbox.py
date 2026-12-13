from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path

from .private_test_files import remove_fixture_tree


class SandboxCreationError(RuntimeError):
    def __init__(self, message: str, *, partial_path: Path | None = None):
        super().__init__(message)
        self.partial_path = partial_path


def _remove_shared_write_permissions(root: Path) -> None:
    """Keep copied fixtures executable while making their paths owner-controlled."""
    for directory, directory_names, file_names in os.walk(root, followlinks=False):
        paths = [Path(directory)]
        paths.extend(Path(directory) / name for name in directory_names)
        paths.extend(Path(directory) / name for name in file_names)
        for path in paths:
            state = path.stat(follow_symlinks=False)
            if stat.S_ISLNK(state.st_mode):
                continue
            current_mode = stat.S_IMODE(state.st_mode)
            hardened_mode = current_mode & ~(stat.S_IWGRP | stat.S_IWOTH)
            if hardened_mode != current_mode:
                path.chmod(hardened_mode)


def make_case_sandbox(case_id: str, tests_root: Path) -> Path:
    safe_id = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in case_id)
    # Leave space for nested installed SDK paths on Windows. mkdtemp still
    # supplies its random suffix and the report retains the complete case ID.
    prefix = f"nb-{safe_id[:7]}-" if os.name == "nt" else f"nebula-{safe_id}-"
    try:
        base = Path(tempfile.mkdtemp(prefix=prefix))
    except OSError as exc:
        raise SandboxCreationError(f"failed to allocate case sandbox: {exc}") from exc

    try:
        fixtures_src = tests_root / "fixtures"
        fixtures_dst = base / "fixtures"
        shutil.copytree(fixtures_src, fixtures_dst, dirs_exist_ok=True)
        _remove_shared_write_permissions(fixtures_dst)

        (base / "generated_cpp").mkdir(mode=0o700)
        (base / "artifacts").mkdir(mode=0o700)
        (base / "work").mkdir(mode=0o700)
    except BaseException as exc:
        try:
            remove_fixture_tree(base)
        except OSError as cleanup_exc:
            if not isinstance(exc, Exception):
                exc.add_note(
                    "partial sandbox cleanup failed after cancellation: "
                    f"{cleanup_exc}; path={base}"
                )
                raise
            raise SandboxCreationError(
                "failed to initialize case sandbox and failed to remove the partial "
                f"sandbox: initialization={exc}; cleanup={cleanup_exc}",
                partial_path=base,
            ) from exc
        if not isinstance(exc, Exception):
            raise
        raise SandboxCreationError(f"failed to initialize case sandbox: {exc}") from exc

    return base


def cleanup_case_sandbox(path: Path) -> None:
    remove_fixture_tree(path)
