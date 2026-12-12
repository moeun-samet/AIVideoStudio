"""TTS engine: take identity, content-hashed references, 48 kHz levelled takes (T-E1..T-E3)."""
import math
import os
import wave

import numpy as np
import pytest

from src.core import takes
from src.core import timeline as T
from src.core.takes import TakeSpec
from src.services import tts_engine as te
from tests.media import ffmpeg_binary


def write_tone(path, seconds=1.0, rate=24000, channels=1, amp=4000, hz=440):
    n = int(rate * seconds)
    x = (amp * np.sin(2 * np.pi * hz * np.arange(n) / rate)).astype(np.int16)
    if channels > 1:
        x = np.repeat(x[:, None], channels, axis=1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())
    return str(path)


def read(path):
    with wave.open(str(path), "rb") as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        return w.getframerate(), w.getnchannels(), pcm


class FakeTTS:
    def __init__(self, rate=24000, channels=2, amp=4000, authentic=True, fail=False):
        self.calls = []
        self.rate, self.channels, self.amp, self.authentic, self.fail = rate, channels, amp, authentic, fail

    def __call__(self, text, out, **kw):
        self.calls.append((text, out, kw))
        if self.fail:
            raise RuntimeError("network down")
        kw["result_info"]["authentic"] = self.authentic
        return write_tone(out, 1.5, self.rate, self.channels, self.amp)


@pytest.fixture
def engine_and_fake():
    fake = FakeTTS()
    return te.TtsEngine(synthesize=fake, ffmpeg=ffmpeg_binary()), fake


EDGE = TakeSpec("edge", "piseth", "សួស្ដី", 1.06, "+2Hz")


# ---------------------------------------------------------------- T-E3 output format and levelling
def test_take_is_48k_mono_and_levelled(engine_and_fake, tmp_path):
    engine, fake = engine_and_fake
    res = engine.render(te.TakeRequest(EDGE), tmp_path)
    assert res.path == tmp_path / "audio" / f"{takes.spec_hash(EDGE)}.wav" and not res.cached
    rate, ch, pcm = read(res.path)
    assert (rate, ch) == (48000, 1)
    assert int(np.max(np.abs(pcm.astype(np.int32)))) == pytest.approx(28000, abs=1)
    assert res.take.duration_us == pytest.approx(1_500_000, abs=1000)
    assert res.take.peak_dbfs == pytest.approx(20 * math.log10(28000 / 32768), abs=0.01)
    assert res.take.file == takes.take_rel_path(res.take_hash) and res.take.authentic
    assert not list((tmp_path / "cache").iterdir()) and len(list((tmp_path / "audio").iterdir())) == 1


def test_48k_input_needs_no_ffmpeg_and_silence_stays_silent(tmp_path):
    engine = te.TtsEngine(synthesize=FakeTTS(rate=48000, channels=1, amp=100), ffmpeg="/no/such/ffmpeg")
    res = engine.render(te.TakeRequest(EDGE), tmp_path)
    rate, _, pcm = read(res.path)
    assert rate == 48000 and int(np.max(np.abs(pcm))) == 100     # below the floor: not boosted
    assert res.take.duration_us == 1_500_000


def test_import_audio_for_migration(tmp_path):
    src = write_tone(tmp_path / "v1.wav", 1.0, 24000, 1, 9000)
    dst = tmp_path / "p" / "audio" / "x.wav"
    te.TtsEngine(ffmpeg=ffmpeg_binary()).import_audio(src, dst)
    rate, ch, pcm = read(dst)
    assert (rate, ch, len(pcm)) == (48000, 1, 48000) and abs(int(np.max(np.abs(pcm))) - 28000) <= 1


# ---------------------------------------------------------------- T-E1 hash stability, reuse
def test_existing_take_is_reused_without_synthesis(engine_and_fake, tmp_path):
    engine, fake = engine_and_fake
    first = engine.render(te.TakeRequest(EDGE), tmp_path)
    again = engine.render(te.TakeRequest(TakeSpec("edge", "piseth", " សួស្ដី ", 1.0601, "+2Hz")), tmp_path)
    assert again.cached and again.take_hash == first.take_hash and len(fake.calls) == 1
    other = engine.render(te.TakeRequest(TakeSpec("edge", "piseth", "សួស្ដី", 1.10, "+2Hz")), tmp_path)
    assert other.take_hash != first.take_hash and len(fake.calls) == 2


def test_edge_and_voxcpm_arguments(engine_and_fake, tmp_path):
    engine, fake = engine_and_fake
    engine.render(te.TakeRequest(TakeSpec("edge", "sreymom", "ក", 1.2, "+6Hz")), tmp_path)
    _, _, kw = fake.calls[-1]
    assert (kw["voice"], kw["speed"], kw["pitch"], kw["reference_audio"]) == ("sreymom", 1.2, "+6Hz", None)
    spec = TakeSpec("voxcpm", "voice_dara", "ខ", 1.0, "+0Hz", "ab" * 32, "ជំរាបសួរ", 10)
    engine.render(te.TakeRequest(spec, ref_path="/voices/dara.wav"), tmp_path)
    _, _, kw = fake.calls[-1]
    assert (kw["voice"], kw["reference_audio"], kw["prompt_text"], kw["steps"]) == \
        ("custom", "/voices/dara.wav", "ជំរាបសួរ", 10)


def test_fallback_voice_is_marked_not_authentic(tmp_path):
    engine = te.TtsEngine(synthesize=FakeTTS(authentic=False), ffmpeg=ffmpeg_binary())
    res = engine.render(te.TakeRequest(EDGE), tmp_path)
    assert res.take.authentic is False
    assert engine.discard(tmp_path, res.take_hash) and not res.path.exists()


def test_cancel_and_failure_leave_nothing(tmp_path):
    fake = FakeTTS(fail=True)
    engine = te.TtsEngine(synthesize=fake, ffmpeg=ffmpeg_binary())
    with pytest.raises(te.TakeCancelled):
        engine.render(te.TakeRequest(EDGE), tmp_path, cancelled=lambda: True)
    assert fake.calls == []
    with pytest.raises(RuntimeError):
        engine.render(te.TakeRequest(EDGE), tmp_path)
    assert not (tmp_path / "audio").exists() or not list((tmp_path / "audio").iterdir())
    assert not list((tmp_path / "cache").iterdir())


# ---------------------------------------------------------------- T-E2 reference hashed by content
def test_reference_is_hashed_by_content(tmp_path):
    ref = tmp_path / "dara.wav"
    write_tone(ref, 1.0)
    profile = {"id": "voice_dara", "name": "Dara", "file_path": str(ref)}
    spec = lambda: takes.spec_for(te.voxcpm_voice(profile, "ជំរាបសួរ", 10), "ក", 1.0, "+0Hz")
    before = takes.spec_hash(spec())
    os.utime(ref, ns=(1, 1))                                   # touched: v1 lost every take here
    copy = tmp_path / "copy.wav"
    copy.write_bytes(ref.read_bytes())
    assert takes.spec_hash(spec()) == before
    assert takes.spec_hash(takes.spec_for(te.voxcpm_voice(dict(profile, file_path=str(copy)), "ជំរាបសួរ", 10),
                                          "ក", 1.0, "+0Hz")) == before
    write_tone(ref, 1.0, hz=660)                               # new recording: new takes
    assert takes.spec_hash(spec()) != before


def test_request_for_a_segment_uses_overrides_and_the_reference(tmp_path):
    p = T.new_project("x")
    p.settings["default_voice"] = {"engine": "voxcpm", "voice_id": "v", "ref_path": "/r.wav", "ref_sha256": "aa",
                                   "prompt_text": "p", "steps": 8}
    p.settings["default_speed"] = 1.1
    seg = T.Segment(id="s_1", text="ក")
    req = te.request_for(p, seg)
    assert req.ref_path == "/r.wav" and req.spec.speed == 1.1 and req.spec.engine == "voxcpm"
    seg.voice, seg.speed = {"engine": "edge", "voice_id": "sreymom"}, 1.3
    req = te.request_for(p, seg)
    assert req.ref_path is None and (req.spec.voice_id, req.spec.speed) == ("sreymom", 1.3)


# ---------------------------------------------------------------- the service's new arguments
def test_service_reports_fallback_and_passes_steps(monkeypatch, tmp_path):
    from src.services import vocpm_service as vs
    svc = vs.VoCPMTTSService.__new__(vs.VoCPMTTSService)
    saved, keys = [], []
    monkeypatch.setattr(svc, "_save_to_cache", lambda f, r: saved.append(r), raising=False)
    monkeypatch.setattr(svc, "_compute_cache_key", lambda *a, **k: keys.append((a, k)) or None, raising=False)
    monkeypatch.setattr(svc, "_synthesize_standard_tts", lambda *a, **k: (str(tmp_path / "o.wav"), False), raising=False)
    info = {}
    svc.synthesize("ក", str(tmp_path / "o.wav"), voice="piseth", result_info=info)
    assert info == {"authentic": False} and saved == []
    ref = write_tone(tmp_path / "ref.wav")
    monkeypatch.setattr(svc, "has_local_voxcpm", lambda: True, raising=False)
    got = {}
    monkeypatch.setattr(svc, "_synthesize_local", lambda *a, **k: got.update(k) or str(tmp_path / "o.wav"), raising=False)
    info = {}
    svc.synthesize("ក", str(tmp_path / "o.wav"), voice="custom", reference_audio=ref, steps=12, result_info=info)
    assert got["steps"] == 12 and keys[-1][1]["steps"] == 12 and info == {"authentic": True}


def test_local_clone_payload_uses_the_given_steps(monkeypatch, tmp_path):
    from src.services import vocpm_service as vs
    svc = vs.VoCPMTTSService.__new__(vs.VoCPMTTSService)
    svc.local_python = svc.local_worker = svc.voxcpm_dir = tmp_path
    sent = {}

    def daemon(python, worker, cwd, payload, notify):
        sent.update(payload)
        raise vs.VoCPMTTSError("stop here")

    monkeypatch.setattr(vs._VOXCPM_DAEMON, "synthesize", daemon)
    monkeypatch.setattr(vs, "_prepare_clean_clone_reference", lambda p: p)
    ref = write_tone(tmp_path / "ref.wav")
    for steps, expect in ((12, 12), (None, None), (50, 20)):
        sent.clear()
        with pytest.raises(vs.VoCPMTTSError):
            svc._synthesize_local("ក", str(tmp_path / "o.wav"), "custom", 1.0, lambda m: None,
                                  reference_audio=ref, steps=steps)
        if expect is None:   # not given: the voxcpm_steps setting, clamped
            expect = max(4, min(20, int(vs.config_manager.get("voxcpm_steps", 8) or 8)))
        assert sent["timesteps"] == expect
