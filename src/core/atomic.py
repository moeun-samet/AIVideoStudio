"""
Crash-safe file writes and a small cross-process lock, shared by the project store and the
library index (the CTk app and the Qt editor run as separate processes on the same files).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

REPLACE_RETRIES = 3


def fsync_dir(path: Path) -> None:
    """Flush a directory entry (POSIX) so a rename survives a power cut. No-op on Windows."""
    if sys.platform == "win32":
        return
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write(path: Path, write: Callable[[Any], None], text: bool,
                  replace: Optional[Callable[[str, str], None]] = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    replace = replace or os.replace  # looked up now, so tests can simulate a crash
    try:
        if text:
            f = open(tmp, "w", encoding="utf-8", newline="\n")
        else:
            f = open(tmp, "wb")
        with f:
            write(f)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(REPLACE_RETRIES):
            try:
                replace(str(tmp), str(path))
                break
            except PermissionError:
                # Windows: an antivirus or indexer may hold the target for a moment
                if attempt == REPLACE_RETRIES - 1:
                    raise
                time.sleep(0.05)
        fsync_dir(path.parent)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, data: bytes, replace: Optional[Callable[[str, str], None]] = None) -> None:
    """Write `data` to `path` so that readers see either the old file or the new one, never a
    half-written one: temp file next to it, fsync, os.replace (retried on Windows sharing
    errors), then fsync of the folder. On failure the temp file is removed and the error
    propagates; the old file is untouched."""
    _atomic_write(path, lambda f: f.write(data), text=False, replace=replace)


def atomic_write_json(path: Path, value: Any, indent: int = 1,
                      replace: Optional[Callable[[str, str], None]] = None) -> None:
    """atomic_write_bytes for a JSON value (UTF-8, non-ASCII kept), streamed with json.dump."""
    def write(f):
        json.dump(value, f, ensure_ascii=False, indent=indent)
        f.write("\n")
    _atomic_write(path, write, text=True, replace=replace)


def pid_alive(pid: int) -> bool:
    """True if a process with this id runs on this machine."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # access denied means it exists (another user's process)
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def this_host() -> str:
    return socket.gethostname()


def lock_info(pid: Optional[int] = None) -> Dict[str, Any]:
    return {"pid": os.getpid() if pid is None else pid, "host": this_host(),
            "created_at": time.time()}


def read_lock(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # unreadable: treated as stale


def lock_is_stale(info: Dict[str, Any], stale_after_s: Optional[float], now: float) -> bool:
    """A lock left by a process that is gone (same machine), unreadable, or older than
    `stale_after_s` when that is given."""
    if not info or not isinstance(info.get("pid"), int):
        return True
    if info.get("host") == this_host() and not pid_alive(info["pid"]):
        return True
    if stale_after_s is not None and now - float(info.get("created_at", 0)) > stale_after_s:
        return True
    return False


def try_create_lock(path: Path, info: Dict[str, Any]) -> bool:
    """Create the lock file exclusively. False if it already exists."""
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(info, f)
    return True


class FileLock:
    """Short-lived exclusive lock between processes (index read-modify-write).

    Waits up to `timeout_s`; a lock older than `stale_after_s` or left by a dead process on
    this machine is broken."""

    def __init__(self, path: Path, timeout_s: float = 5.0, stale_after_s: float = 30.0):
        self.path = Path(path)
        self.timeout_s = timeout_s
        self.stale_after_s = stale_after_s
        self._held = False

    def acquire(self) -> None:
        deadline = time.monotonic() + self.timeout_s
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            if try_create_lock(self.path, lock_info()):
                self._held = True
                return
            info = read_lock(self.path)
            if info is not None and lock_is_stale(info, self.stale_after_s, time.time()):
                try:
                    self.path.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{self.path} is held by {info}")
            time.sleep(0.02)

    def release(self) -> None:
        if self._held:
            self._held = False
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass

    def __enter__(self) -> "FileLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
