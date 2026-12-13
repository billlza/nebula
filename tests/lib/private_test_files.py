"""Permission checks for contract fixtures and exclusive, private test inputs."""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
from pathlib import Path

if os.name == "nt":
    import ctypes as ct
    import msvcrt
    from ctypes import wintypes as win

    class _SecurityAttributes(ct.Structure):
        _fields_ = [
            ("length", win.DWORD),
            ("descriptor", win.LPVOID),
            ("inherit", win.BOOL),
        ]

    _kernel = ct.WinDLL("kernel32", use_last_error=True)
    _security = ct.WinDLL("advapi32", use_last_error=True)
    _free = _kernel.LocalFree
    _free.argtypes = [win.LPVOID]
    _free.restype = win.LPVOID
    _close = _kernel.CloseHandle
    _close.argtypes = [win.HANDLE]
    _close.restype = win.BOOL
    _create = _kernel.CreateFileW
    _create.argtypes = [
        win.LPCWSTR,
        win.DWORD,
        win.DWORD,
        ct.POINTER(_SecurityAttributes),
        win.DWORD,
        win.DWORD,
        win.HANDLE,
    ]
    _create.restype = win.HANDLE
    _set_info = _kernel.SetFileInformationByHandle
    _set_info.argtypes = [win.HANDLE, ct.c_int, win.LPVOID, win.DWORD]
    _set_info.restype = win.BOOL
    _parse = _security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    _parse.argtypes = [win.LPCWSTR, win.DWORD, ct.POINTER(win.LPVOID), win.LPVOID]
    _parse.restype = win.BOOL
    _read = _security.GetSecurityInfo
    _read.argtypes = [
        win.HANDLE,
        win.DWORD,
        win.DWORD,
        win.LPVOID,
        win.LPVOID,
        win.LPVOID,
        win.LPVOID,
        ct.POINTER(win.LPVOID),
    ]
    _read.restype = win.DWORD
    _render = _security.ConvertSecurityDescriptorToStringSecurityDescriptorW
    _render.argtypes = [
        win.LPVOID,
        win.DWORD,
        win.DWORD,
        ct.POINTER(win.LPWSTR),
        win.LPVOID,
    ]
    _render.restype = win.BOOL

    def _release(pointer: win.LPVOID | win.LPWSTR) -> None:
        if pointer and _free(pointer):
            raise ct.WinError(ct.get_last_error())

    def _close_handle(handle: int) -> None:
        if not _close(handle):
            raise ct.WinError(ct.get_last_error())

    def _unlink_readonly_fixture(
        operation: object, name: str, error: BaseException
    ) -> None:
        # A local Git clone can hard-link read-only objects to the original
        # repository. Changing attributes here would change the original too.
        if (
            operation is not os.unlink
            or not isinstance(error, PermissionError)
            or error.winerror != 5
        ):
            raise error
        state = os.lstat(name)
        if (
            not stat.S_ISREG(state.st_mode)
            or state.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not state.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        ):
            raise error
        # DELETE access, share all, OPEN_EXISTING, OPEN_REPARSE_POINT.
        handle = _create(name, 0x10000, 7, None, 3, 0x00200000, None)
        if handle == win.HANDLE(-1).value:
            raise ct.WinError(ct.get_last_error()) from error
        try:
            # FileDispositionInfoEx, DELETE | IGNORE_READONLY_ATTRIBUTE.
            flags = win.DWORD(0x01 | 0x10)
            if not _set_info(handle, 21, ct.byref(flags), ct.sizeof(flags)):
                raise ct.WinError(ct.get_last_error()) from error
        finally:
            _close_handle(handle)

    def _security_descriptor(handle: int) -> str:
        owner_and_dacl = 0x1 | 0x4
        descriptor = win.LPVOID()
        error = _read(
            handle, 1, owner_and_dacl, None, None, None, None, ct.byref(descriptor)
        )
        if error:
            raise ct.WinError(error)
        try:
            text = win.LPWSTR()
            if not _render(descriptor, 1, owner_and_dacl, ct.byref(text), None):
                raise ct.WinError(ct.get_last_error())
            try:
                if not text.value:
                    raise PermissionError("missing security descriptor")
                return text.value
            finally:
                _release(text)
        finally:
            _release(descriptor)

    def require_controlled_path(path: Path, *, private: bool) -> None:
        """Inspect the effective file ACL. Windows stat() synthesizes POSIX bits."""
        # READ_CONTROL, share all, OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
        handle = _create(str(path), 0x20000, 7, None, 3, 0x02200000, None)
        if handle == win.HANDLE(-1).value:
            raise ct.WinError(ct.get_last_error())
        try:
            check_file_acl(_security_descriptor(handle), private=private)
        finally:
            _close_handle(handle)

    def _new_private_file(path: Path) -> int:
        # Inherit no grants. Use the same System, Administrators and Owner
        # Rights principals that CPython uses for private directories.
        descriptor = win.LPVOID()
        acl = "D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)"
        if not _parse(acl, 1, ct.byref(descriptor), None):
            raise ct.WinError(ct.get_last_error())
        handle = win.HANDLE(-1).value
        try:
            try:
                attributes = _SecurityAttributes(
                    ct.sizeof(_SecurityAttributes), descriptor, False
                )
                # GENERIC_WRITE, no sharing, CREATE_NEW. The handle owns the
                # exact file checked below and later passed to the CRT.
                handle = _create(
                    str(path), 0x40000000, 0, ct.byref(attributes), 1, 0x80, None
                )
                if handle == win.HANDLE(-1).value:
                    raise ct.WinError(ct.get_last_error())
            finally:
                _release(descriptor)
            check_file_acl(_security_descriptor(handle), private=True)
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        except BaseException:
            if handle != win.HANDLE(-1).value:
                _close_handle(handle)
            raise


def remove_fixture_tree(root: Path) -> None:
    """Remove an owned test tree without making linked files writable."""
    if os.name != "nt":
        shutil.rmtree(root)
    elif sys.version_info >= (3, 12):
        shutil.rmtree(root, onexc=_unlink_readonly_fixture)
    else:
        shutil.rmtree(
            root,
            onerror=lambda op, name, info: _unlink_readonly_fixture(op, name, info[1]),
        )


def check_file_acl(descriptor: str, *, private: bool) -> None:
    """Accept full access for the creator and system principals only."""
    match = re.fullmatch(r"O:([^:()]+)D:[A-Z]*((?:\([^)]+\))+)", descriptor)
    if not match:
        raise PermissionError("missing or unsupported Windows file ACL")
    owner, rules = match.groups()
    if owner not in ("BA", "SY", "LA") and not re.fullmatch(
        r"S-1-(?:5-21|12-1)(?:-[0-9]+){4}", owner
    ):
        raise PermissionError("unexpected Windows test file owner")
    owner_granted = False
    for rule in re.findall(r"\(([^)]+)\)", rules):
        ace = re.fullmatch(r"A;((?:OI|CI|ID|NP)*);([A-Za-z0-9]+);;;([^;]+)", rule)
        if not ace:
            raise PermissionError("unsupported Windows file access entry")
        _, rights, principal = ace.groups()
        if principal in (owner, "OW", "BA", "SY") and rights == "FA":
            if principal in (owner, "OW"):
                owner_granted = True
            continue
        # Copied fixture files may grant FILE_GENERIC_READ and EXECUTE, but
        # private DSN files cannot be shared even read-only.
        if not private and rights in {"FR", "FRFX", "FXFR", "0x1200a9"}:
            continue
        raise PermissionError("unexpected access to a Windows test file")
    if not owner_granted:
        raise PermissionError("file owner lacks the expected private grant")


def write_private_text(path: Path, value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("private file content must be a string")
    private_mode = stat.S_IRUSR | stat.S_IWUSR
    if os.name == "nt":
        descriptor = _new_private_file(path)
    else:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, private_mode)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, private_mode)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            descriptor = -1
            handle.write(value)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
