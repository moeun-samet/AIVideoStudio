"""Phase 0a-5: a TTS cache hit refreshes the entry, so pruning keeps recently used audio
(bug F15: hits kept the old mtime, so pruning was first-in-first-out and evicted popular takes)."""
import os
import time

import pytest

from src.services import vocpm_service
from src.services.vocpm_service import VoCPMTTSService

WAV_BYTES = b"RIFF" + b"\0" * 2000  # size > 1000, which is what counts as a usable cache entry


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    d = tmp_path / "tts_cache"
    d.mkdir()
    monkeypatch.setattr(vocpm_service, "_tts_cache_dir", lambda: d)
    return d


@pytest.fixture
def service(monkeypatch):
    svc = VoCPMTTSService()

    def no_network(*args, **kwargs):
        raise AssertionError("a cache hit must not synthesize")

    monkeypatch.setattr(svc, "_synthesize_standard_tts", no_network)
    monkeypatch.setattr(svc, "_synthesize_local", no_network)
    return svc


def _fill(cache_dir, count, oldest_name):
    """`count` cache files, one second apart; `oldest_name` is the oldest."""
    base = time.time() - 10_000
    names = [oldest_name] + [f"tts_filler{i:04d}.wav" for i in range(count - 1)]
    for i, name in enumerate(names):
        p = cache_dir / name
        p.write_bytes(WAV_BYTES)
        os.utime(p, (base + i, base + i))
    return cache_dir / oldest_name


def test_hit_on_the_oldest_entry_survives_the_next_prune(cache_dir, service, tmp_path):
    text = "សួស្តី បងប្អូន"
    key = service._compute_cache_key(False, "piseth", text, 1.0, "+0Hz")
    oldest = _fill(cache_dir, 181, key.name)

    out = tmp_path / "out.wav"
    service.synthesize(text, str(out), voice="piseth", speed=1.0)  # cache hit
    assert out.read_bytes() == WAV_BYTES

    produced = tmp_path / "new.wav"
    produced.write_bytes(WAV_BYTES)
    service._save_to_cache(cache_dir / "tts_brandnew.wav", str(produced))  # 182 files: prune to 150

    assert len(list(cache_dir.glob("tts_*.wav"))) == 150
    assert oldest.exists(), "the entry that was just used was evicted"
    assert (cache_dir / "tts_brandnew.wav").exists()


def test_clone_cache_hit_also_refreshes_the_entry(cache_dir, service, tmp_path):
    ref = tmp_path / "my_voice.wav"
    ref.write_bytes(WAV_BYTES)
    text = "សួស្តី"
    steps = int(vocpm_service.config_manager.get("voxcpm_steps", 8) or 8)
    key = service._compute_cache_key(True, "custom", text, 1.0, "+0Hz", str(ref), None, steps=steps)
    key.write_bytes(WAV_BYTES)
    os.utime(key, (1_000_000, 1_000_000))

    service.synthesize(text, str(tmp_path / "out.wav"), voice="custom", speed=1.0, reference_audio=str(ref))
    assert key.stat().st_mtime > time.time() - 60


def test_an_entry_too_small_to_be_audio_is_not_used(cache_dir, tmp_path):
    entry = cache_dir / "tts_tiny.wav"
    entry.write_bytes(b"RIFF")
    assert VoCPMTTSService._use_cached(entry, tmp_path / "out.wav") is False
    assert not (tmp_path / "out.wav").exists()
    assert VoCPMTTSService._use_cached(None, tmp_path / "out.wav") is False


def test_prune_keeps_the_most_recently_used(cache_dir, service, tmp_path):
    _fill(cache_dir, 181, "tts_a.wav")
    files = sorted(cache_dir.glob("tts_*.wav"), key=lambda p: p.stat().st_mtime)
    produced = tmp_path / "new.wav"
    produced.write_bytes(WAV_BYTES)
    service._save_to_cache(cache_dir / "tts_new.wav", str(produced))
    kept = set(cache_dir.glob("tts_*.wav"))
    assert kept == set(files[-149:]) | {cache_dir / "tts_new.wav"}


def test_a_file_vanishing_during_the_prune_does_not_stop_it(cache_dir, service, tmp_path, monkeypatch):
    _fill(cache_dir, 181, "tts_a.wav")
    real_stat = vocpm_service.Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self.name == "tts_filler0005.wav":
            raise FileNotFoundError(self)
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(vocpm_service.Path, "stat", flaky_stat)
    produced = tmp_path / "new.wav"
    produced.write_bytes(WAV_BYTES)
    service._save_to_cache(cache_dir / "tts_new.wav", str(produced))
    monkeypatch.undo()
    # 181 files were readable (182 minus the vanishing one), pruned to 150; the unreadable one is left
    assert len(list(cache_dir.glob("tts_*.wav"))) == 151
