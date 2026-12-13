import atexit
import os
import sys
import json
import time
import shutil
import socket
import ssl
import asyncio
import hashlib
import base64
import subprocess
import threading
import requests
from xml.sax.saxutils import escape
from pathlib import Path
from typing import Optional, Callable, Dict, Any

from src.utils.platform_utils import no_window_flags
from src.services.voxcpm_engine_installer import ENGINE_DIR, resolve_engine, venv_python
from src.core.logger import app_logger
from src.core.config import config_manager
from src.core.exceptions import VoCPMTTSError
from src.core import takes
from src.core.constants import APP_CACHE_DIR, DEFAULT_VOCPM_API_URL, VOCPM_VOICES
from src.utils.ffmpeg_utils import get_ffmpeg_binary


DAEMON_EXIT_TIMEOUT_S = 5.0  # time the daemon gets to exit cleanly before it is killed


class _PersistentVoxCPMDaemon:
    """Keeps VoxCPM2 loaded in memory/VRAM across all segments for 5x-10x faster cloning."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None

    def shutdown(self) -> None:
        """Stop the daemon: on app exit, or before the engine folder is removed.

        Does not wait for a clone render that holds the lock: the app is closing, so the render is
        abandoned (it sees the pipe close and fails). The daemon gets DAEMON_EXIT_TIMEOUT_S to exit
        on the "exit" command and is then killed.
        """
        locked = self._lock.acquire(timeout=0.5)
        try:
            proc, self._proc = self._proc, None
        finally:
            if locked:
                self._lock.release()
        if proc is None or proc.poll() is not None:
            return
        try:
            if proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "exit"}) + "\n")
                proc.stdin.flush()
            proc.wait(timeout=DAEMON_EXIT_TIMEOUT_S)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass

    def _ensure_started(self, python_exe: Path, worker_py: Path, cwd: Path, notify: Callable[[str], None]):
        if self._proc is not None and self._proc.poll() is None:
            return

        # Check if model is cached locally; warn user if 2.5GB download is needed
        snapshots_dir = Path.home() / ".cache" / "huggingface" / "hub" / "models--openbmb--VoxCPM2" / "snapshots"
        has_local_weights = snapshots_dir.exists() and any(
            (sub / "model.safetensors").exists() for sub in snapshots_dir.iterdir() if sub.is_dir()
        )
        if has_local_weights:
            notify("កំពុងផ្ទុក VoxCPM Model ចូល GPU/Memory តែម្ដងគត់ (Persistent Daemon)...")
        else:
            notify("កំពុងទាញយក VoxCPM2 Model (~2.5GB) លើកដំបូងពី HuggingFace... សូមរង់ចាំ (ឬប្រើសំឡេង ពិសិដ្ឋ/ស្រីមុំ)...")
        flags = no_window_flags()
        self._stderr_tail = []
        self._proc = subprocess.Popen(
            [str(python_exe), str(worker_py), "--daemon"],
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )

        # Drain stderr continuously in background thread to prevent pipe buffer deadlock
        proc_ref = self._proc
        tail_ref = self._stderr_tail
        def _drain_stderr():
            try:
                assert proc_ref.stderr is not None
                for err_line in proc_ref.stderr:
                    tail_ref.append(err_line.rstrip())
                    if len(tail_ref) > 20:
                        tail_ref.pop(0)
            except Exception:
                pass
        threading.Thread(target=_drain_stderr, daemon=True).start()

        # Wait for {"status": "READY"}
        while True:
            line = self._proc.stdout.readline()
            if not line:
                err_out = "\n".join(self._stderr_tail[-10:])
                self._proc = None
                raise VoCPMTTSError(f"VoxCPM Daemon មិនអាចចាប់ផ្ដើមបាន: {err_out[-300:]}")
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if msg.get("status") == "READY":
                    break
            except Exception:
                continue

    def synthesize(
        self,
        python_exe: Path,
        worker_py: Path,
        cwd: Path,
        payload: Dict[str, Any],
        notify: Callable[[str], None],
    ) -> str:
        with self._lock:
            for attempt in range(2):
                try:
                    self._ensure_started(python_exe, worker_py, cwd, notify)
                    assert self._proc is not None and self._proc.stdin and self._proc.stdout
                    self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    self._proc.stdin.flush()

                    while True:
                        resp_line = self._proc.stdout.readline()
                        if not resp_line:
                            raise RuntimeError("VoxCPM Daemon closed unexpectedly")
                        resp_line = resp_line.strip()
                        if not resp_line:
                            continue
                        try:
                            resp = json.loads(resp_line)
                        except Exception:
                            continue
                        if resp.get("status") == "ok":
                            return str(resp.get("output", payload["output"]))
                        raise VoCPMTTSError(resp.get("error", "Unknown VoxCPM daemon error"))
                except VoCPMTTSError:
                    raise
                except Exception as exc:
                    app_logger.warning(f"VoxCPM daemon attempt {attempt + 1} note: {exc}")
                    try:
                        if self._proc and self._proc.poll() is None:
                            self._proc.kill()
                    except Exception:
                        pass
                    self._proc = None
                    if attempt == 1:
                        raise VoCPMTTSError(f"VoxCPM Daemon បរាជ័យ: {exc}")
        raise VoCPMTTSError("VoxCPM Daemon បរាជ័យ")


class _PersistentEdgeWSPool:
    """Shared asyncio loop + paced 2-slot WebSocket pool for Microsoft Edge Neural TTS.
    - Caps concurrency at 2 paced connections (0.35s spacing) so Edge WAF does not burst-drop 1006.
    - Keys idle sockets by (neural_voice, fmt) so Piseth & Sreymom sockets are NEVER cross-reused.
    - Rotates ClientSession after consecutive drops and falls back to official edge_tts.Communicate
      so 100% of segments keep the exact authentic Piseth/Sreymom Neural voice."""

    MAX_TURNS_PER_WS = 4
    IDLE_TTL_S = 14.0

    def __init__(self) -> None:
        self._init_lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._session = None
        self._ssl_ctx: Optional[ssl.SSLContext] = None
        self._sem: Optional[asyncio.Semaphore] = None
        self._open_lock: Optional[asyncio.Lock] = None
        self._last_open_ts: float = 0.0
        self._consec_drops: int = 0
        self._active_reqs: int = 0
        self._idle: list = []  # [(ws, voice, fmt, turns_used, last_ts)]

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._loop.is_running():
            return self._loop
        with self._init_lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            ready = threading.Event()
            loop_box: list = []

            def _runner() -> None:
                lp = asyncio.new_event_loop()
                asyncio.set_event_loop(lp)
                loop_box.append(lp)
                ready.set()
                try:
                    lp.run_forever()
                finally:
                    lp.close()

            t = threading.Thread(target=_runner, name="edge-tts-ws-pool", daemon=True)
            t.start()
            ready.wait(timeout=5.0)
            self._thread = t
            self._loop = loop_box[0]
            return self._loop

    async def _reset_session(self, force: bool = False) -> None:
        for ws, _, _, _, _ in list(self._idle):
            try:
                if not ws.closed:
                    await ws.close()
            except Exception:
                pass
        self._idle.clear()
        old = self._session
        self._session = None
        if old is not None and not old.closed:
            if force or self._active_reqs <= 1:
                try:
                    await old.close()
                except Exception:
                    pass
            else:
                # Sibling slot is mid-request on `old`; close gracefully after a short drain
                async def _deferred_close(s):
                    await asyncio.sleep(15.0)
                    try:
                        if not s.closed:
                            await s.close()
                    except Exception:
                        pass
                asyncio.ensure_future(_deferred_close(old))

    async def _ensure_session(self):
        import aiohttp
        import certifi
        if self._ssl_ctx is None:
            self._ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        if self._sem is None:
            self._sem = asyncio.Semaphore(2)
        if self._open_lock is None:
            self._open_lock = asyncio.Lock()
        if self._session is None or self._session.closed:
            conn = aiohttp.TCPConnector(family=socket.AF_INET, force_close=True, limit=4, use_dns_cache=False)
            timeout = aiohttp.ClientTimeout(total=22.0, sock_connect=5.0, sock_read=10.0)
            self._session = aiohttp.ClientSession(connector=conn, timeout=timeout, trust_env=True)
        return self._session

    async def _open_ws(self, sess, fmt: str, is_long: bool):
        import aiohttp
        from edge_tts.constants import WSS_URL, WSS_HEADERS, SEC_MS_GEC_VERSION
        from edge_tts.drm import DRM
        from edge_tts.communicate import connect_id, date_to_string

        assert self._open_lock is not None
        async with self._open_lock:
            now = time.monotonic()
            wait_s = 0.35 - (now - self._last_open_ts)
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            self._last_open_ts = time.monotonic()

        url = (
            f"{WSS_URL}&ConnectionId={connect_id()}"
            f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}"
        )
        ws_kwargs: Dict[str, Any] = {
            "compress": 15,
            "headers": DRM.headers_with_muid(WSS_HEADERS),
            "ssl": self._ssl_ctx,
        }
        if hasattr(aiohttp, "ClientWSTimeout"):
            ws_kwargs["timeout"] = aiohttp.ClientWSTimeout(
                ws_receive=12.0 if is_long else 7.5,
                ws_close=2.0,
            )
        try:
            ws = await sess.ws_connect(url, **ws_kwargs)
        except aiohttp.ClientResponseError as cre:
            if cre.status == 403 and hasattr(DRM, "handle_client_response_error"):
                try:
                    DRM.handle_client_response_error(cre)
                except Exception:
                    pass
            raise
        cfg = (
            f"X-Timestamp:{date_to_string()}\r\n"
            "Content-Type:application/json; charset=utf-8\r\n"
            "Path:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"true","wordBoundaryEnabled":"false"},"outputFormat":"'
            + fmt
            + '"}}}}\r\n'
        )
        await ws.send_str(cfg)
        return ws

    async def _pop_idle(self, voice: str, fmt: str):
        now = time.monotonic()
        kept = []
        picked = None
        for item in self._idle:
            ws, item_voice, item_fmt, turns, ts = item
            if ws.closed or (now - ts) > self.IDLE_TTL_S or turns >= self.MAX_TURNS_PER_WS:
                try:
                    if not ws.closed:
                        await ws.close()
                except Exception:
                    pass
                continue
            if picked is None and item_voice == voice and item_fmt == fmt:
                picked = (ws, turns)
            else:
                kept.append(item)
        self._idle = kept
        return picked

    async def _run_turn(self, ws, ssml: str) -> bytes:
        import aiohttp
        from edge_tts.communicate import connect_id, date_to_string, ssml_headers_plus_data

        await ws.send_str(ssml_headers_plus_data(connect_id(), date_to_string(), ssml))
        audio = bytearray()
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.BINARY and len(msg.data) >= 2:
                hlen = int.from_bytes(msg.data[:2], "big")
                if b"Path:audio" in msg.data[2:hlen + 2]:
                    audio.extend(msg.data[hlen + 2:])
            elif msg.type == aiohttp.WSMsgType.TEXT and "Path:turn.end" in msg.data:
                break
        return bytes(audio)

    async def _fetch_once(self, voice: str, ssml: str, fmt: str, is_long: bool) -> bytes:
        await self._ensure_session()
        assert self._sem is not None
        async with self._sem:
            self._active_reqs += 1
            try:
                if self._consec_drops >= 3:
                    self._consec_drops = 0
                    await self._reset_session(force=False)
                sess = await self._ensure_session()

                picked = await self._pop_idle(voice, fmt)
                reused = picked is not None
                if picked is not None:
                    ws, turns = picked
                else:
                    ws = await self._open_ws(sess, fmt, is_long)
                    turns = 0
                try:
                    audio = await self._run_turn(ws, ssml)
                    if len(audio) >= 200:
                        self._consec_drops = 0
                        turns += 1
                        if not ws.closed and turns < self.MAX_TURNS_PER_WS and len(self._idle) < 2:
                            self._idle.append((ws, voice, fmt, turns, time.monotonic()))
                        else:
                            try:
                                if not ws.closed:
                                    await ws.close()
                            except Exception:
                                pass
                        return audio
                    try:
                        if not ws.closed:
                            await ws.close()
                    except Exception:
                        pass
                    if not reused:
                        self._consec_drops += 1
                        raise RuntimeError(f"Empty Edge Neural stream (len={len(audio)})")
                except Exception:
                    try:
                        if not ws.closed:
                            await ws.close()
                    except Exception:
                        pass
                    if not reused:
                        self._consec_drops += 1
                        raise

                # Idle socket went stale -> immediately retry once on a fresh socket
                sess = await self._ensure_session()
                ws2 = await self._open_ws(sess, fmt, is_long)
                try:
                    audio2 = await self._run_turn(ws2, ssml)
                    if len(audio2) < 200:
                        self._consec_drops += 1
                        raise RuntimeError(f"Empty Edge Neural stream (len={len(audio2)})")
                    self._consec_drops = 0
                    if not ws2.closed and 1 < self.MAX_TURNS_PER_WS and len(self._idle) < 2:
                        self._idle.append((ws2, voice, fmt, 1, time.monotonic()))
                    else:
                        try:
                            if not ws2.closed:
                                await ws2.close()
                        except Exception:
                            pass
                    return audio2
                except Exception:
                    self._consec_drops += 1
                    try:
                        if not ws2.closed:
                            await ws2.close()
                    except Exception:
                        pass
                    raise
            finally:
                self._active_reqs = max(0, self._active_reqs - 1)

    async def _fetch_official_edge_tts(self, text: str, voice: str, rate_str: str) -> bytes:
        import edge_tts
        assert self._sem is not None
        async with self._sem:
            comm = edge_tts.Communicate(
                text, voice, rate=rate_str, pitch="+0Hz",
                connect_timeout=8, receive_timeout=15, max_retries=6, retry_delay=0.6,
            )
            audio = bytearray()
            async for chunk in comm.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    audio.extend(chunk["data"])
            if len(audio) < 200:
                raise RuntimeError("Official edge_tts returned empty audio")
            return bytes(audio)

    def fetch(self, voice: str, ssml: str, fmt: str, is_long: bool) -> bytes:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._fetch_once(voice, ssml, fmt, is_long), loop)
        # Generous outer timeout (> inner ws_receive) prevents zombie coroutines holding sem slots
        return fut.result(timeout=35.0 if is_long else 26.0)

    def fetch_official(self, text: str, voice: str, rate_str: str) -> bytes:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._fetch_official_edge_tts(text, voice, rate_str), loop)
        return fut.result(timeout=65.0)

    def shutdown(self) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._reset_session(force=True), loop).result(timeout=2.0)
        except Exception:
            pass
        try:
            loop.call_soon_threadsafe(loop.stop)
        except Exception:
            pass


_VOXCPM_DAEMON = _PersistentVoxCPMDaemon()
_EDGE_WS_POOL = _PersistentEdgeWSPool()
_EDGE_WS_SEM = threading.Semaphore(3)
_EDGE_PACE_LOCK = threading.Lock()
_EDGE_LAST_CONNECT_TS = 0.0
_EDGE_SSL_CTX: Optional[ssl.SSLContext] = None
_HTTP_LOCAL = threading.local()
_PREWARM_LOCK = threading.Lock()
_PREWARM_RUNNING = False


def shutdown_clone_daemon() -> None:
    """Stop the persistent VoxCPM daemon & Edge WS pool if running. Safe to call more than once."""
    _VOXCPM_DAEMON.shutdown()
    _EDGE_WS_POOL.shutdown()


# Also on interpreter exit, in case the window was not closed normally (MainWindow._on_close
# calls it too).
atexit.register(shutdown_clone_daemon)


TTS_CACHE_MAX_FILES = 180   # prune when the cache holds more than this
TTS_CACHE_KEEP_FILES = 150  # ...down to this many, keeping the most recently used


def _tts_cache_dir() -> Path:
    d = APP_CACHE_DIR / "tts_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _prepare_clean_clone_reference(ref_audio: str) -> str:
    """
    Convert clone sample once into a cached crisp 16kHz mono PCM WAV capped at 12s.
    Prevents RTX 4050 6GB VRAM overflow on long 30s+ OGG/MP3 clips and speeds up Voice Clone.
    """
    src = Path(ref_audio)
    if not src.exists():
        return ref_audio
    try:
        st = src.stat()
        key = hashlib.sha256(f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:16]
        cache_dir = APP_CACHE_DIR / "ref_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_wav = cache_dir / f"ref16k_{key}.wav"
        if cached_wav.exists() and cached_wav.stat().st_size > 8000:
            return str(cached_wav)

        ff = get_ffmpeg_binary()
        flags = no_window_flags()
        tmp_wav = cache_dir / f"tmp_{key}_{os.getpid()}.wav"
        # First pass: trim leading silence, clean rumble <80Hz, cap at 12s, level loudness gently
        subprocess.run(
            [
                ff, "-y", "-i", str(src),
                "-af", "highpass=f=80,silenceremove=start_periods=1:start_threshold=-42dB:detection=peak,atrim=0:12,dynaudnorm=f=150:g=9",
                "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", str(tmp_wav)
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, check=True, timeout=15
        )
        # Ensure we didn't trim everything if clip was quiet (>1.5s = 48KB @ 16kHz s16 mono)
        if tmp_wav.exists() and tmp_wav.stat().st_size >= 48000:
            os.replace(tmp_wav, cached_wav)
            return str(cached_wav)
        # Fallback: direct clean 0..12s 16kHz mono conversion
        subprocess.run(
            [
                ff, "-y", "-t", "12", "-i", str(src),
                "-af", "highpass=f=80,dynaudnorm=f=150:g=9",
                "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", str(tmp_wav)
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, check=True, timeout=15
        )
        if tmp_wav.exists() and tmp_wav.stat().st_size > 4000:
            os.replace(tmp_wav, cached_wav)
            return str(cached_wav)
    except Exception as exc:
        app_logger.debug(f"Clone reference pre-optimizer fallback to raw file: {exc}")
    return ref_audio


def _get_http_session() -> requests.Session:
    """Return a thread-local persistent requests.Session for fast keep-alive Standard TTS."""
    sess = getattr(_HTTP_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        })
        _HTTP_LOCAL.session = sess
    return sess


def _clean_tts_text(raw_text: str) -> str:
    """Sanitize text to prevent SSML parsing failures on Edge-TTS."""
    if not raw_text:
        return ""
    import re
    t = str(raw_text).strip()
    # Replace single quotes, backticks and curly quotes that break SSML attributes
    t = t.replace("'", " ").replace("`", " ").replace("’", " ").replace("‘", " ")
    # Replace XML special characters
    t = t.replace("&", " និង ")
    t = t.replace("<", " ").replace(">", " ")
    t = t.replace('"', ' ')
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def _split_tts_chunks(text: str, max_chars: int = 160) -> list[str]:
    """Split text cleanly into <=max_chars chunks without breaking Khmer combining marks."""
    import re
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    parts = [p.strip() for p in re.split(r"(?<=[។.!?\n])\s*", cleaned) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for part in parts:
        if cur and len(cur) + 1 + len(part) <= max_chars:
            cur = f"{cur} {part}"
            continue
        if cur:
            chunks.append(cur)
            cur = ""
        if len(part) <= max_chars:
            cur = part
            continue
        # Sub-split long single sentence by spaces, then by safe Khmer grapheme boundary
        start = 0
        while start < len(part):
            if len(part) - start <= max_chars:
                chunks.append(part[start:].strip())
                break
            end = start + max_chars
            sp = part.rfind(" ", start + 20, end)
            if sp != -1:
                chunks.append(part[start:sp].strip())
                start = sp + 1
                continue
            # Avoid cutting inside Khmer dependent vowels / signs / coeng (U+17B6..U+17DD)
            while end > start + 20 and 0x17B6 <= ord(part[end - 1]) <= 0x17DD:
                end -= 1
            while end > start + 20 and (0x17B6 <= ord(part[end]) <= 0x17DD or ord(part[end - 1]) == 0x17D2):
                end -= 1
            chunks.append(part[start:end].strip())
            start = end
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c]

class VoCPMTTSService:
    r"""
    Unified Khmer TTS Engine supporting:
    1. Local VoxCPM Engine (running in d:\project_pos\tools\suport\VoxCPM)
    2. Remote VoCPM / Cloud Khmer TTS API
    """

    def __init__(self, api_key: str = "", api_url: str = DEFAULT_VOCPM_API_URL, mode: str = "auto"):
        self.api_key = api_key.strip() if api_key else ""
        self.api_url = api_url.strip() if api_url else DEFAULT_VOCPM_API_URL
        self.mode = mode  # "local", "cloud", or "auto"

        # Local VoxCPM engine: installed add-on (DATA_DIR/engines/voxcpm) -> developer
        # VoxCPM/.venv checkout -> not installed. See voxcpm_engine_installer.resolve_engine.
        engine = resolve_engine()
        self.engine_kind = engine.kind if engine else None
        if engine:
            self.voxcpm_dir, self.local_worker, self.local_python = engine.cwd, engine.worker, engine.python
        else:
            self.voxcpm_dir = ENGINE_DIR
            self.local_worker = ENGINE_DIR / "voxcpm_worker.py"
            self.local_python = venv_python(ENGINE_DIR / ".venv")

    def has_local_voxcpm(self) -> bool:
        """Check if a local VoxCPM engine (add-on or developer checkout) is available."""
        return self.local_worker.exists() and self.local_python.exists()

    def is_clone_daemon_ready(self) -> bool:
        """Return True when VoxCPM Persistent Daemon is already loaded in memory."""
        return _VOXCPM_DAEMON._proc is not None and _VOXCPM_DAEMON._proc.poll() is None

    def prewarm_clone_daemon(self, progress_cb: Optional[Callable[[str], None]] = None) -> bool:
        """Pre-load VoxCPM2 into GPU VRAM in background ONLY when user chooses Voice Clone."""
        global _PREWARM_RUNNING
        if not self.has_local_voxcpm():
            return False
        if self.is_clone_daemon_ready():
            if progress_cb:
                progress_cb("GPU VoxCPM រួចរាល់ក្នុង Memory ហើយ!")
            return True
        with _PREWARM_LOCK:
            if _PREWARM_RUNNING:
                return False
            _PREWARM_RUNNING = True
        try:
            def _notify(m: str):
                app_logger.info(m)
                if progress_cb:
                    progress_cb(m)
            with _VOXCPM_DAEMON._lock:
                _VOXCPM_DAEMON._ensure_started(self.local_python, self.local_worker, self.voxcpm_dir, _notify)
            if progress_cb:
                progress_cb("GPU VoxCPM រួចរាល់ក្នុង Memory!")
            return True
        except Exception as exc:
            app_logger.debug(f"Background VoxCPM prewarm note: {exc}")
            return False
        finally:
            with _PREWARM_LOCK:
                _PREWARM_RUNNING = False

    def _compute_cache_key(
        self,
        is_cloning: bool,
        voice_tag: str,
        text: str,
        speed: float,
        pitch: str,
        ref_path: Optional[str] = None,
        prompt_text: Optional[str] = None,
        steps: int = 8,
    ) -> Optional[Path]:
        if not config_manager.get("tts_cache_enabled", True):
            return None
        try:
            # The name formula is shared with the v1 -> v2 migration, which looks these files up.
            name = takes.v1_cache_name(is_cloning, voice_tag, text, speed, pitch,
                                       ref_path, prompt_text, steps)
            return _tts_cache_dir() / name
        except Exception:
            return None

    @staticmethod
    def _use_cached(cache_file: Optional[Path], out_path: Path) -> bool:
        """Copy a usable cache entry to `out_path` and mark it as just used.

        The mtime is refreshed so pruning, which keeps the newest files, keeps audio that is
        still being reused (least recently used, not first in first out).
        """
        try:
            if cache_file is None or not cache_file.exists() or cache_file.stat().st_size <= 1000:
                return False
            shutil.copy2(cache_file, out_path)
        except OSError:
            return False
        try:
            os.utime(cache_file)
        except OSError:
            pass
        return True

    def _save_to_cache(self, cache_file: Optional[Path], produced_path: str):
        if cache_file is None or not produced_path or not os.path.exists(produced_path):
            return
        tmp_path = cache_file.with_name(f".{cache_file.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            shutil.copy2(produced_path, tmp_path)
            os.replace(tmp_path, cache_file)
            os.utime(cache_file)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            return
        # Prune to the most recently used files. Other synthesis threads may add or remove
        # files meanwhile, so a file that disappears is skipped rather than aborting the prune.
        dated = []
        for p in cache_file.parent.glob("tts_*.wav"):
            try:
                dated.append((p.stat().st_mtime, p))
            except OSError:
                pass
        if len(dated) > TTS_CACHE_MAX_FILES:
            dated.sort(key=lambda item: item[0])
            for _, old in dated[: len(dated) - TTS_CACHE_KEEP_FILES]:
                try:
                    old.unlink()
                except OSError:
                    pass

    def synthesize(
        self,
        text: str,
        output_file_path: str,
        voice: str = "piseth",
        speed: float = 1.0,
        progress_cb: Optional[Callable[[str], None]] = None,
        reference_audio: Optional[str] = None,
        prompt_text: Optional[str] = None,
        control_instruction: Optional[str] = None,
        pitch: str = "+0Hz",
        steps: Optional[int] = None,
        result_info: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Write `text` as speech to `output_file_path` and return the path.

        `steps` overrides the voxcpm_steps setting for a clone. When `result_info` is given it
        receives "authentic": False if the offline fallback voice was used instead of Edge.
        """
        info = result_info if result_info is not None else {}
        info["authentic"] = True

        def notify(msg: str):
            app_logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        if not text or not text.strip():
            raise VoCPMTTSError("គ្មានអត្ថបទសម្រាប់បម្លែងជាសំឡេងឡើយ។")

        out_path = Path(output_file_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Strict separation between:
        # 1. Voice Cloning (VoxCPM) -> Strictly requires custom clone selection / reference audio
        # 2. Standard Khmer Voices (Piseth / Sreymom) -> Pure lightweight Standard TTS (NEVER falls back to VoxCPM)
        voice_lower = (voice or "").lower()
        is_named_standard = ("piseth" in voice_lower or "ពិសិដ្ឋ" in (voice or "") or
                             "sreymom" in voice_lower or "ស្រីមុំ" in (voice or ""))
        is_cloning = ((voice == "custom") or bool(reference_audio and os.path.exists(str(reference_audio)))) and not is_named_standard

        if is_cloning:
            notify("កំពុងផលិតសំឡេងតាមប្រព័ន្ធ AI Voice Cloning (VoxCPM)...")
            if not reference_audio or not os.path.exists(str(reference_audio)):
                raise VoCPMTTSError("Voice Clone (VoxCPM) ត្រូវការឯកសារសំឡេងគំរូ (Reference Audio) ជាមុនសិន!")
            steps = int(steps or config_manager.get("voxcpm_steps", 8) or 8)
            cache_file = self._compute_cache_key(
                True, "custom", text, speed, pitch, reference_audio, prompt_text, steps=steps
            )
            if self._use_cached(cache_file, out_path):
                notify("ទាញយកសំឡេង Clone ពី Cache លឿន (0.01s)!")
                return str(out_path)
            if self.has_local_voxcpm():
                res = self._synthesize_local(
                    text, str(out_path), voice, speed, notify,
                    reference_audio=reference_audio,
                    prompt_text=prompt_text,
                    control_instruction=control_instruction,
                    steps=steps,
                )
                self._save_to_cache(cache_file, res)
                return res
            else:
                raise VoCPMTTSError(
                    "មិនទាន់មានប្រព័ន្ធ VoxCPM លើកុំព្យូទ័រនេះទេ! "
                    "សូមជ្រើសរើសសំឡេងដើម (ពិសិដ្ឋ ឬ ស្រីមុំ) ដែលដំណើរការលឿន និងមិនប្រើប្រាស់ម៉ាស៊ីន។"
                )
        else:
            # Standard voices: ពិសិដ្ឋ (Piseth) or ស្រីមុំ (Sreymom)
            v_clean = "sreymom" if ("ស្រីមុំ" in (voice or "") or "sreymom" in voice_lower) else "piseth"
            cache_file = self._compute_cache_key(False, v_clean, text, speed, pitch)
            if self._use_cached(cache_file, out_path):
                notify(f"ផលិតសំឡេងស្តង់ដារ {'ពិសិដ្ឋ' if v_clean == 'piseth' else 'ស្រីមុំ'} ពី Cache លឿន!")
                return str(out_path)
            res, is_authentic = self._synthesize_standard_tts(text, str(out_path), v_clean, speed, notify, pitch=pitch)
            info["authentic"] = is_authentic
            if is_authentic:
                self._save_to_cache(cache_file, res)
            return res

    def _convert_mp3_to_wav(
        self,
        mp3_path: str,
        output_path: str,
        eff_speed: float,
        male_shift: bool = False,
        boost_clarity: bool = True,
    ) -> str:
        """Convert MP3 directly to 48kHz mono s16 PCM WAV with broadcast studio Khmer vocal EQ.
        Direct 48kHz output matches TtsEngine.SAMPLE_RATE so level_to_take skips a 2nd FFmpeg
        resample pass (2x fewer FFmpeg spawns during export)."""
        ffmpeg_bin = get_ffmpeg_binary()
        eff_speed = max(0.5, min(2.0, float(eff_speed or 1.0)))
        filters = ["highpass=f=70" if boost_clarity else "highpass=f=80"]
        if male_shift:
            pitch_ratio = 0.86
            comp_tempo = max(0.5, min(2.5, eff_speed / pitch_ratio))
            filters.append(f"aresample=48000,asetrate={int(round(48000 * pitch_ratio))},aresample=48000")
            if abs(comp_tempo - 1.0) >= 0.02:
                filters.append(f"atempo={comp_tempo:.3f}")
        else:
            if abs(eff_speed - 1.0) >= 0.02:
                filters.append(f"atempo={eff_speed:.3f}")
            if boost_clarity:
                # Studio broadcast vocal contour for Khmer Edge Neural:
                # warm chest body (185Hz), crisp consonant clarity (3.2kHz), subtle condenser air (8.5kHz)
                filters.append(
                    "equalizer=f=185:t=q:w=1.2:g=1.4,"
                    "equalizer=f=3200:t=q:w=1.4:g=1.6,"
                    "equalizer=f=8500:t=q:w=1.2:g=1.0,"
                    "volume=1.35,alimiter=limit=0.92"
                )
        filters.append("afade=t=in:d=0.010")

        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-threads", "2",
            "-i", mp3_path,
            "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
            "-filter:a", ",".join(filters),
            output_path,
        ]

        flags = no_window_flags()
        subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            check=True,
        )
        return output_path

    def _synthesize_fast_google_tts(
        self,
        cleaned_text: str,
        output_path: str,
        voice: str,
        speed: float,
    ) -> str:
        """Ultra-fast pure online Standard Khmer TTS (no VoxCPM fallback)."""
        import urllib.parse

        chunks = _split_tts_chunks(cleaned_text, max_chars=160)
        if not chunks:
            raise VoCPMTTSError("គ្មានអត្ថបទសម្រាប់បង្កើតសំឡេង Standard TTS ទេ។")

        sess = _get_http_session()
        mp3_parts = []
        for chunk in chunks:
            url = (
                "https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=km&q="
                + urllib.parse.quote(chunk)
            )
            resp = sess.get(url, timeout=6.0)
            resp.raise_for_status()
            if not resp.content or len(resp.content) < 200:
                raise VoCPMTTSError("Standard Khmer TTS បានត្រឡប់ទិន្នន័យសំឡេងទទេ។")
            mp3_parts.append(resp.content)

        temp_mp3 = str(Path(output_path).with_suffix(".gtts.mp3"))
        try:
            with open(temp_mp3, "wb") as f:
                f.write(b"".join(mp3_parts))
            return self._convert_mp3_to_wav(
                temp_mp3,
                output_path,
                eff_speed=speed,
                male_shift=(voice == "piseth"),
                boost_clarity=False,
            )
        finally:
            try:
                if os.path.exists(temp_mp3):
                    os.remove(temp_mp3)
            except Exception:
                pass

    def _fetch_edge_neural_mp3(
        self,
        cleaned_text: str,
        neural_voice: str,
        rate_str: str,
        temp_mp3: str,
        pitch: str = "+0Hz",
    ) -> None:
        """
        Fetch 100% authentic Microsoft Edge Neural audio (`km-KH-PisethNeural` / `km-KH-SreymomNeural`).
        Stage 1 (attempts 1-4): 96kbps HD + pitch through paced 2-slot WS pool.
        Stage 2 (attempts 5-8): 48kbps + +0Hz with backoff & session rotation.
        Stage 3 (rescue): official `edge_tts.Communicate` so voice identity NEVER switches mid-video.
        """
        is_long = len(cleaned_text) > 260

        full_voice = (
            "Microsoft Server Speech Text to Speech Voice (km-KH, PisethNeural)"
            if "Piseth" in neural_voice
            else "Microsoft Server Speech Text to Speech Voice (km-KH, SreymomNeural)"
        )

        def _build_ssml(use_pitch: bool) -> str:
            p_val = pitch.strip() if (use_pitch and pitch and pitch.strip()) else "+0Hz"
            return (
                "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
                f"<voice name='{full_voice}'><prosody pitch='{p_val}' rate='{rate_str}' volume='+0%'>"
                f"{escape(cleaned_text)}</prosody></voice></speak>"
            )

        last_err: Optional[Exception] = None
        backoffs = (0.0, 0.30, 0.55, 0.85, 1.15, 1.50)
        for attempt, wait_s in enumerate(backoffs):
            if wait_s > 0:
                time.sleep(wait_s)
            try:
                use_pitch = attempt < 3
                fmt = "audio-24khz-96kbitrate-mono-mp3" if attempt < 3 else "audio-24khz-48kbitrate-mono-mp3"
                mp3_bytes = _EDGE_WS_POOL.fetch(neural_voice, _build_ssml(use_pitch), fmt, is_long)
                with open(temp_mp3, "wb") as f:
                    f.write(mp3_bytes)
                return
            except Exception as exc:
                last_err = exc
                app_logger.debug(f"Edge Neural attempt {attempt + 1}/{len(backoffs)} ({neural_voice}): {exc or type(exc).__name__}")

        # Stage 3: Official edge_tts.Communicate rescue (authentic same voice, never surrogate!)
        try:
            mp3_bytes = _EDGE_WS_POOL.fetch_official(cleaned_text, neural_voice, rate_str)
            with open(temp_mp3, "wb") as f:
                f.write(mp3_bytes)
            return
        except Exception as exc:
            last_err = exc
            app_logger.debug(f"Edge Neural official rescue failed ({neural_voice}): {exc or type(exc).__name__}")

        raise RuntimeError(f"Edge Neural unavailable ({neural_voice}): {last_err}")

    def _synthesize_standard_tts(
        self,
        text: str,
        output_path: str,
        voice: str,
        speed: float,
        notify: Callable[[str], None],
        pitch: str = "+0Hz"
    ) -> tuple[str, bool]:
        neural_voice = "km-KH-PisethNeural" if voice == "piseth" else "km-KH-SreymomNeural"
        voice_label = "ពិសិដ្ឋ (Piseth - ប្រុស)" if voice == "piseth" else "ស្រីមុំ (Sreymom - ស្រី)"

        cleaned_text = _clean_tts_text(text) or text.strip()
        notify(f"កំពុងផលិតសំឡេងស្តង់ដារ {voice_label}...")

        # Apply lively speaking rate natively in Edge Neural SSML (up to +32%),
        # leaving only any overflow to pitch-preserving FFmpeg atempo.
        req_speed = max(0.65, min(1.80, float(speed or 1.0)))
        native_ratio = max(0.75, min(1.32, req_speed))
        rate_pct = int(round((native_ratio - 1.0) * 100))
        rate_str = f"{rate_pct:+d}%"
        residual_speed = req_speed / native_ratio

        temp_mp3 = str(Path(output_path).with_suffix(".edge.mp3"))
        try:
            self._fetch_edge_neural_mp3(cleaned_text, neural_voice, rate_str, temp_mp3, pitch=pitch)
            if os.path.exists(temp_mp3) and os.path.getsize(temp_mp3) > 200:
                try:
                    self._convert_mp3_to_wav(temp_mp3, output_path, eff_speed=residual_speed, male_shift=False)
                    notify(f"ផលិតសំឡេងដើម {voice_label} ជោគជ័យ!")
                    return output_path, True
                finally:
                    try:
                        if os.path.exists(temp_mp3):
                            os.remove(temp_mp3)
                    except Exception:
                        pass
        except Exception as tts_err:
            app_logger.warning(f"Edge Neural ({neural_voice}) failed: {tts_err}")
            try:
                if os.path.exists(temp_mp3):
                    os.remove(temp_mp3)
            except Exception:
                pass
            # Never silently inject Google Translate surrogate voice mid-video (which switches speaker
            # to robotic/pitched audio halfway through a Piseth/Sreymom video!).
            raise VoCPMTTSError(
                f"មិនអាចភ្ជាប់សំឡេង {voice_label} (Edge Neural TTS) បានទេ។ "
                f"សូមពិនិត្យអ៊ីនធឺណិត រួចសាកល្បងម្តងទៀត! ({tts_err})"
            )

        raise VoCPMTTSError(f"មិនអាចបង្កើតសំឡេងស្តង់ដារ {voice_label} បានទេ។")

    def _synthesize_local(
        self,
        text: str,
        output_path: str,
        voice: str,
        speed: float,
        notify: Callable[[str], None],
        reference_audio: Optional[str] = None,
        prompt_text: Optional[str] = None,
        control_instruction: Optional[str] = None,
        steps: Optional[int] = None,
    ) -> str:
        notify(f"កំពុងដំណើរការសំឡេងខ្មែរតាមរយៈ Local VoxCPM...")

        # Strict Voice Cloning (VoxCPM) — requires reference audio sample
        if not reference_audio or not os.path.exists(str(reference_audio)):
            raise VoCPMTTSError("Voice Clone (VoxCPM) ត្រូវការឯកសារសំឡេងគំរូ (Reference Audio) ជាមុនសិន!")
        ref_path = Path(reference_audio)
        clean_ref = _prepare_clean_clone_reference(str(ref_path))
        steps = max(4, min(20, int(steps or config_manager.get("voxcpm_steps", 8) or 8)))
        notify(f"កំពុងប្រើប្រាស់សំឡេង Clone ({ref_path.name} | {steps} steps)...")

        payload = {
            "text": text.strip(),
            "output": output_path,
            "reference_audio": clean_ref if os.path.exists(clean_ref) else str(ref_path),
            "prompt_text": str(prompt_text).strip() if (prompt_text and str(prompt_text).strip()) else "",
            "timesteps": steps,
        }

        notify("VoxCPM Daemon កំពុងសំយោគសំឡេងលឿន (In-Memory GPU/CPU)...")
        try:
            res_out = _VOXCPM_DAEMON.synthesize(
                self.local_python,
                self.local_worker,
                self.voxcpm_dir,
                payload,
                notify,
            )
            if os.path.exists(res_out) and os.path.getsize(res_out) > 1000:
                # Apply natural speaking speed (e.g. 1.10x - 1.20x) without altering pitch
                eff_speed = max(0.5, min(2.0, float(speed or 1.0)))
                if abs(eff_speed - 1.0) >= 0.03:
                    try:
                        ffmpeg_bin = get_ffmpeg_binary()
                        tmp_fast = str(Path(res_out).with_suffix(".fast.wav"))
                        flags = no_window_flags()
                        subprocess.run(
                            [ffmpeg_bin, "-y", "-i", res_out, "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
                             "-filter:a", f"atempo={eff_speed:.2f}", tmp_fast],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=flags,
                            check=True,
                        )
                        if os.path.exists(tmp_fast) and os.path.getsize(tmp_fast) > 1000:
                            os.replace(tmp_fast, res_out)
                    except Exception as sp_err:
                        app_logger.debug(f"Tempo adjustment skipped: {sp_err}")
                notify("Local VoxCPM បានបង្កើតសំឡេងខ្មែរដោយជោគជ័យ!")
                return res_out
            raise VoCPMTTSError("ដំណើរការ VoxCPM មិនបានបង្កើតឯកសារសំឡេងទេ")
        except Exception as e:
            app_logger.warning(f"Local VoxCPM execution failed: {e}")
            raise VoCPMTTSError(f"ការសំយោគសំឡេង Voice Clone (VoxCPM) បរាជ័យ: {e}")

    def _synthesize_cloud(self, text: str, output_path: str, voice: str, speed: float, notify: Callable[[str], None]) -> str:
        notify(f"កំពុងហៅ VoCPM Cloud API ({self.api_url}) សម្រាប់សំឡេង: {'ពិសិដ្ឋ' if voice == 'piseth' else 'ស្រីមុំ'}...")

        headers = {
            "User-Agent": "AIVideoStudio/1.0",
            "Content-Type": "application/json"
        }

        if self.api_key:
            auth_val = f"Bearer {self.api_key}" if not self.api_key.lower().startswith("bearer ") else self.api_key
            headers["Authorization"] = auth_val
            headers["x-api-key"] = self.api_key

        payload = {
            "text": text.strip(),
            "voice": voice.lower(),
            "speed": float(speed)
        }

        try:
            resp = requests.post(self.api_url, json=payload, headers=headers, timeout=90)
            if resp.status_code == 200:
                ct = resp.headers.get("Content-Type", "").lower()
                if any(t in ct for t in ["audio", "octet-stream", "wav", "mpeg"]):
                    with open(output_path, "wb") as f:
                        f.write(resp.content)
                    notify("ទាញយកឯកសារសំឡេងបានជោគជ័យ!")
                    return output_path

                try:
                    data = resp.json()
                    b64 = data.get("audio") or data.get("audio_base64") or data.get("data")
                    if b64:
                        with open(output_path, "wb") as f:
                            f.write(base64.b64decode(b64))
                        notify("បានទាញយកសំឡេងខ្មែរ (Base64) ជោគជ័យ!")
                        return output_path

                    url = data.get("url") or data.get("audio_url")
                    if url:
                        dl = requests.get(url, timeout=60)
                        with open(output_path, "wb") as f:
                            f.write(dl.content)
                        notify("ទាញយកសំឡេងពី Server ជោគជ័យ!")
                        return output_path
                except Exception:
                    pass

                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return output_path
            else:
                raise VoCPMTTSError(f"VoCPM Cloud Error ({resp.status_code}): {resp.text[:200]}")

        except Exception as e:
            app_logger.warning(f"VoCPM Cloud Synthesis failed: {e}")
            raise VoCPMTTSError(f"ការសំយោគសំឡេងតាម VoCPM Cloud បរាជ័យ: {e}")
