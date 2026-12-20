"""Take identity: what a narration take is made from, and the names it is stored under.

A take's file name is `spec_hash(spec)` (plan 3.4): a hash of the engine, voice, NFC text,
speed (2 dp), pitch, reference-audio hash, prompt text, steps and engine revision. The hash
depends only on the spec, so undoing a text edit finds the old take again without synthesis.

`v1_cache_name` reproduces the v1 TTS cache file name (`vocpm_service._compute_cache_key`
delegates to it), so migration can find audio the old app already produced.

No Tk or Qt here; this module is shared by core (migration) and services (the TTS engine).
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import unicodedata
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from src.core import timecode

ENGINES = ("edge", "voxcpm")
# Bump an engine's revision when its output for the same spec changes (new model, new
# post-processing): every take made by the old revision then reads as stale.
ENGINE_REVS: Dict[str, str] = {"edge": "edge-1", "voxcpm": "voxcpm2-1"}
STANDARD_VOICES = ("piseth", "sreymom")
AUDIO_DIR = "audio"
HASH_LEN = 24
V1_MIN_CACHE_BYTES = 1000  # v1 treats smaller cache files as broken


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", (text or "").strip())


@dataclass(frozen=True)
class TakeSpec:
    engine: str
    voice_id: str
    text: str
    speed: float = 1.0
    pitch: str = "+0Hz"
    ref_audio_sha256: str = ""
    prompt_text: str = ""
    steps: int = 0
    engine_rev: str = ""

    def canonical(self) -> Dict[str, Any]:
        """The fields that decide the audio, normalised so equal specs hash equally."""
        d = asdict(self)
        d["text"] = nfc(self.text)
        d["speed"] = round(float(self.speed or 1.0), 2)
        d["pitch"] = str(self.pitch or "+0Hz")
        d["prompt_text"] = nfc(self.prompt_text)
        d["steps"] = int(self.steps or 0)
        d["engine_rev"] = self.engine_rev or ENGINE_REVS.get(self.engine, "")
        if self.engine != "voxcpm":  # Edge ignores these; keep them out of its hash
            d["ref_audio_sha256"], d["prompt_text"], d["steps"] = "", "", 0
        return d


@functools.lru_cache(maxsize=8192)
def spec_hash(spec: TakeSpec) -> str:
    """Specs are frozen, so the hash is memoised: statuses are recomputed on every edit (B5)."""
    blob = json.dumps(spec.canonical(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:HASH_LEN]


def take_rel_path(take_hash: str) -> str:
    """Where a take lives inside its project folder."""
    return f"{AUDIO_DIR}/{take_hash}.wav"


def spec_for(voice: Mapping[str, Any], text: str, speed: float, pitch: str) -> TakeSpec:
    """A spec from a voice dict as stored in settings.default_voice or segment.voice."""
    engine = voice.get("engine") or "edge"
    voxcpm = engine == "voxcpm"
    return TakeSpec(
        engine=engine, voice_id=str(voice.get("voice_id") or ""), text=text,
        speed=speed, pitch=pitch,
        ref_audio_sha256=str(voice.get("ref_sha256") or "") if voxcpm else "",
        prompt_text=str(voice.get("prompt_text") or "") if voxcpm else "",
        steps=int(voice.get("steps") or 0) if voxcpm else 0,
    )


def segment_spec(project, segment) -> TakeSpec:
    """The spec of a segment: its own voice, speed and pitch, or the project defaults."""
    s = project.settings
    voice = segment.voice or s.get("default_voice") or {}
    speed = segment.speed if segment.speed is not None else s.get("default_speed", 1.0)
    pitch = segment.pitch if segment.pitch is not None else s.get("default_pitch", "+0Hz")
    return spec_for(voice, segment.text, speed, pitch)


# ------------------------------------------------------------------ files
def file_sha256(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def wav_duration_us(path) -> Optional[int]:
    """Length of a PCM WAV file, or None when it cannot be read."""
    try:
        with wave.open(str(path), "rb") as w:
            rate = w.getframerate()
            if rate <= 0:
                return None
            return timecode.s_to_us(w.getnframes() / rate)
    except (OSError, EOFError, wave.Error):
        return None


def wav_info(path) -> Optional[Dict[str, int]]:
    try:
        with wave.open(str(path), "rb") as w:
            return {"sample_rate": w.getframerate(), "channels": w.getnchannels(),
                    "sample_width": w.getsampwidth()}
    except (OSError, EOFError, wave.Error):
        return None


# ------------------------------------------------------------------ v1 cache
def v1_ref_sig(ref_path: Optional[str]) -> str:
    """The reference-audio part of a v1 cache key (name, mtime and size, not content)."""
    if not ref_path or not os.path.exists(str(ref_path)):
        return ""
    st = os.stat(str(ref_path))
    return f"{os.path.basename(str(ref_path))}|{st.st_mtime_ns}|{st.st_size}"


def v1_cache_name(is_cloning: bool, voice_tag: str, text: str, speed: float, pitch: str,
                  ref_path: Optional[str] = None, prompt_text: Optional[str] = None,
                  steps: int = 8) -> str:
    """The v1 TTS cache file name, byte for byte as the v1 app computes it."""
    ref_sig = v1_ref_sig(ref_path) if is_cloning else ""
    raw_key = (f"{'clone' if is_cloning else 'std_v4_edge'}|{voice_tag}|{text.strip()}|"
               f"{round(float(speed or 1.0), 2)}|{pitch}|{ref_sig}|{str(prompt_text or '').strip()}|"
               f"{steps if is_cloning else 0}")
    return f"tts_{hashlib.sha256(raw_key.encode('utf-8')).hexdigest()[:24]}.wav"


def v1_cache_hit(cache_dir: Optional[Path], name: str) -> Optional[Path]:
    """The cache file if v1 would use it (present and larger than a broken stub)."""
    if cache_dir is None:
        return None
    p = Path(cache_dir) / name
    try:
        return p if p.is_file() and p.stat().st_size > V1_MIN_CACHE_BYTES else None
    except OSError:
        return None
