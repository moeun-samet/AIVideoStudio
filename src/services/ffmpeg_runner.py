"""Run the FFmpeg executable with progress, cancel and a process-tree kill (plan 2.2).

Takes over the Popen + stderr drain + `-progress pipe:1` + kill pattern from
`VideoAudioProcessor._run_ffmpeg_with_progress`, with two changes:

- Cancel is polled every `poll_s` even while FFmpeg prints nothing (v1 only checked when a
  progress line arrived, so a stalled encoder could not be cancelled).
- Cancel kills the whole process tree: FFmpeg starts in its own process group (POSIX) or
  process group with `taskkill /T` (Windows), so helper processes do not survive it.

Progress callbacks run on the calling thread. No Tk or Qt here.
"""
from __future__ import annotations

import os
import queue
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

IS_WINDOWS = sys.platform == "win32"
CANCEL_MESSAGE = "ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)"
STDERR_TAIL_LINES = 80


class FfmpegCancelled(InterruptedError):
    pass


@dataclass
class RunResult:
    returncode: int
    stderr_tail: str


def popen_group_kwargs() -> dict:
    """Popen arguments that put the child in its own process group, without a console window."""
    if IS_WINDOWS:
        from src.utils.platform_utils import no_window_flags
        return {"creationflags": no_window_flags() | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill `proc` and every process it started."""
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            from src.utils.platform_utils import no_window_flags
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=no_window_flags(), timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def parse_progress_us(line: str) -> Optional[int]:
    """Output time in µs from a `-progress` line (`out_time_us` or the misnamed `out_time_ms`,
    which FFmpeg also writes in µs), else None."""
    key, _, value = line.strip().partition("=")
    if key in ("out_time_us", "out_time_ms"):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def run(argv: Sequence[str], duration_s: float = 0.0,
        on_progress: Optional[Callable[[float], None]] = None,
        cancelled: Optional[Callable[[], bool]] = None,
        poll_s: float = 0.1, with_progress: bool = True,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen) -> RunResult:
    """Run FFmpeg. `on_progress(fraction)` gets 0..1 when `duration_s` is known. Raises
    `FfmpegCancelled` (an InterruptedError) after killing the process tree on cancel."""
    argv = list(argv)
    full = [argv[0], "-progress", "pipe:1", "-nostats", *argv[1:]] if with_progress else argv
    proc = popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                 text=True, encoding="utf-8", errors="ignore", bufsize=1, **popen_group_kwargs())
    tail: List[str] = []
    fractions: "queue.Queue[float]" = queue.Queue()

    def drain_stderr():
        try:
            for line in proc.stderr:
                tail.append(line)
                if len(tail) > STDERR_TAIL_LINES:
                    tail.pop(0)
        except (OSError, ValueError):
            pass

    def read_progress():
        try:
            for line in proc.stdout:
                us = parse_progress_us(line)
                if us is not None and duration_s > 0.2:
                    fractions.put(max(0.0, min(1.0, us / 1_000_000.0 / duration_s)))
        except (OSError, ValueError):
            pass

    threads = [threading.Thread(target=drain_stderr, daemon=True),
               threading.Thread(target=read_progress, daemon=True)]
    for t in threads:
        t.start()
    try:
        while True:
            if cancelled and cancelled():
                kill_tree(proc)
                proc.wait()
                raise FfmpegCancelled(CANCEL_MESSAGE)
            _deliver(fractions, on_progress)
            if proc.poll() is not None and not threads[1].is_alive():
                break
            time.sleep(poll_s)
        rc = proc.wait()
        for t in threads:
            t.join(timeout=2.0)
        _deliver(fractions, on_progress)
        return RunResult(rc, "".join(tail))
    except BaseException:
        kill_tree(proc)
        raise


def _deliver(fractions, on_progress) -> None:
    while True:
        try:
            frac = fractions.get_nowait()
        except queue.Empty:
            return
        if on_progress:
            on_progress(frac)
