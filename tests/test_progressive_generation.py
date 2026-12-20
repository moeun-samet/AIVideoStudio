"""P3-1 progressive generation (plan 7.6, design editor-02): the streamed script parser, the
Gemini stream wiring, and the editor writing segments and queueing voices as they arrive."""
import json
import random
import threading
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from src.core import takes  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services.tts_engine import TakeResult  # noqa: E402
from src.utils.script_utils import (SegmentStreamParser, ideal_segment_count, parse_timecode_sec,  # noqa: E402
                                    polish_stream_segment)
from src.ui_qt.voice_jobs import VoiceJobs  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

KHMER = ["សួស្តីបងប្អូន \"ទាំងអស់\" គ្នា", "ថ្ងៃនេះយើងនឹង\\រៀនពី Gmail", "ចុចប៊ូតុង Compose ដើម្បីសរសេរ"]
SCRIPT = {"segments": [{"start": "00:00", "end": "00:04", "text": KHMER[0]},
                       {"start": "00:05", "end": "00:09", "text": KHMER[1]},
                       {"start": "00:10", "end": "00:15", "text": KHMER[2]}]}


# --------------------------------------------------------------------- parser (T-G1)
def _feed_in_pieces(raw: bytes, cuts):
    parser = SegmentStreamParser()
    out, last = [], 0
    for c in sorted(cuts) + [len(raw)]:
        out += parser.feed(raw[last:c])
        last = c
    return parser, out


def test_parser_yields_each_segment_once_whatever_the_chunking():
    raw = json.dumps(SCRIPT, ensure_ascii=False).encode("utf-8")
    rng = random.Random(7)
    for _ in range(120):
        cuts = rng.sample(range(1, len(raw)), rng.randint(1, 30))
        parser, out = _feed_in_pieces(raw, cuts)
        assert [s["text"] for s in out] == KHMER
        assert parser.count == 3


def test_parser_handles_a_cut_inside_an_escape_and_a_khmer_character():
    raw = json.dumps(SCRIPT, ensure_ascii=False).encode("utf-8")
    esc = raw.index(b"\\\\")                      # the escaped backslash in KHMER[1]
    kh = raw.index("ស".encode("utf-8")) + 1        # inside a 3-byte character
    for cut in (esc + 1, kh, kh + 1):
        _, out = _feed_in_pieces(raw, [cut])
        assert [s["text"] for s in out] == KHMER


def test_parser_emits_a_segment_as_soon_as_its_object_closes():
    raw = json.dumps(SCRIPT, ensure_ascii=False)
    first_end = raw.index("}") + 1
    parser = SegmentStreamParser()
    assert parser.feed(raw[:first_end - 1]) == []
    got = parser.feed(raw[first_end - 1:first_end])
    assert [s["text"] for s in got] == [KHMER[0]]


def test_parser_accepts_a_bare_list_and_a_fenced_reply():
    bare = json.dumps(SCRIPT["segments"], ensure_ascii=False)
    assert len(SegmentStreamParser().feed(bare)) == 3
    fenced = "```json\n" + json.dumps(SCRIPT, ensure_ascii=False) + "\n```"
    assert len(SegmentStreamParser().feed(fenced)) == 3


def test_stream_polish_keeps_order_and_strips_thai():
    sec = parse_timecode_sec
    a = polish_stream_segment({"start": "00:00", "end": "00:04", "text": "សួស្តី"}, 0.0, 30.0, True)
    assert sec(a["start"]) == 0.0 and sec(a["end"]) > sec(a["start"])
    b = polish_stream_segment({"start": "00:02", "end": "00:01", "text": "ទាំងអស់ สวัสดี គ្នា"}, sec(a["end"]), 30.0, False)
    assert sec(b["start"]) >= sec(a["end"]) and sec(b["end"]) > sec(b["start"])
    assert not any("\u0e00" <= ch <= "\u0e7f" for ch in b["text"])
    assert ideal_segment_count(60) == 12


# ------------------------------------------------------------- Gemini stream (T-G1)
class _Chunk:
    def __init__(self, text):
        self.text = text


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _fake_client(pieces, stream_error=None):
    calls = {"plain": 0, "stream": 0}

    class Files:
        def upload(self, file):
            return _Obj(name="files/1", state=_Obj(name="ACTIVE"))

        def get(self, name):
            return _Obj(name=name, state=_Obj(name="ACTIVE"))

        def delete(self, name):
            pass

    class Models:
        def generate_content_stream(self, **kw):
            calls["stream"] += 1
            if stream_error:
                raise stream_error
            return iter(_Chunk(p) for p in pieces)

        def generate_content(self, **kw):
            calls["plain"] += 1
            return _Chunk("".join(pieces))

    return _Obj(files=Files(), models=Models()), calls


def _analyzer(monkeypatch, tmp_path, client):
    from src.services import gemini_service as gs
    import src.utils.ffmpeg_utils as fu
    monkeypatch.setattr(fu, "probe_video", lambda path: {"duration": 30.0})
    analyzer = gs.GeminiVideoAnalyzer.__new__(gs.GeminiVideoAnalyzer)
    analyzer.api_key, analyzer.model_name, analyzer.client = "k", "gemini-test", client
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x" * 100)
    return analyzer, str(video)


def test_gemini_streams_segments_through_the_callback(monkeypatch, tmp_path):
    raw = json.dumps(SCRIPT, ensure_ascii=False)
    client, calls = _fake_client([raw[i:i + 9] for i in range(0, len(raw), 9)])
    analyzer, video = _analyzer(monkeypatch, tmp_path, client)
    seen, stages = [], []
    data = analyzer.analyze_and_generate(video, "Gmail", smart_prompt=False,
                                         segment_cb=lambda i, s: seen.append((i, s)),
                                         stage_cb=stages.append)
    assert stages == ["script"]
    assert [i for i, _ in seen] == [0, 1, 2]
    assert [s["text"] for _, s in seen] == [s["text"] for s in data["segments"]]
    assert calls == {"plain": 0, "stream": 1}


def test_gemini_falls_back_to_the_plain_call_when_streaming_fails(monkeypatch, tmp_path):
    raw = json.dumps(SCRIPT, ensure_ascii=False)
    client, calls = _fake_client([raw], stream_error=RuntimeError("no stream here"))
    analyzer, video = _analyzer(monkeypatch, tmp_path, client)
    seen = []
    data = analyzer.analyze_and_generate(video, "Gmail", smart_prompt=False,
                                         segment_cb=lambda i, s: seen.append(s))
    assert seen == [] and len(data["segments"]) == 3
    assert calls == {"plain": 1, "stream": 1}


# ------------------------------------------------------------ editor flow (T-G2)
def fake_take(request, project_dir, progress_cb=None, cancelled=None, gate=None):
    if gate is not None:
        gate.wait(5)
    h = takes.spec_hash(request.spec)
    rel = takes.take_rel_path(h)
    path = Path(project_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")
    if progress_cb:
        progress_cb({"progress": 0.5})
    return TakeResult(h, path, T.Take(file=rel, duration_us=2_000_000), False)


class FakeAnalyzer:
    """Writes SCRIPT segment by segment; waits at `hold` after the first `pause_after`."""
    pause_after = 2
    hold = None
    started = None

    def __init__(self, api_key):
        pass

    def analyze_and_generate(self, segment_cb=None, stage_cb=None, cancel_check=None, **kw):
        stage_cb("script")
        items = []
        for i, item in enumerate(SCRIPT["segments"]):
            if i == self.pause_after and self.hold is not None:
                FakeAnalyzer.started.set()
                self.hold.wait(5)
            if cancel_check():
                raise InterruptedError("stopped")
            seg = {"start": 5.0 * i, "end": 5.0 * i + 4, "text": item["text"]}
            items.append(seg)
            segment_cb(i, seg)
        return {"segments": items}


@pytest.fixture
def gen_win(qapp, qtbot, store, monkeypatch):  # noqa: F811
    from src.services import gemini_service as gs
    monkeypatch.setattr(gs, "GeminiVideoAnalyzer", FakeAnalyzer)
    FakeAnalyzer.hold = threading.Event()
    FakeAnalyzer.started = threading.Event()
    gate = threading.Event()
    jobs = VoiceJobs(render=lambda *a, **k: fake_take(*a, gate=gate, **k))
    w = make_window(qapp, qtbot, store, F.design_project(), voice_jobs=jobs)
    w.config = dict(CONFIG, gemini_api_key="test-key")
    w.gate = gate
    yield w
    FakeAnalyzer.hold.set()
    gate.set()


def texts(w):
    return [s.text for s in w.doc.project.segments]


def test_segments_land_on_the_timeline_while_the_script_is_written(gen_win, qtbot):
    w = gen_win
    old = texts(w)
    w._generate_script("Gmail tutorial", "friendly")
    assert not w.ai_panel.gen_card.isHidden()
    qtbot.waitUntil(lambda: texts(w) == KHMER[:2], timeout=3000)   # the old script is gone
    assert texts(w) != old
    assert w._gen is not None and not w._gen["script_done"]
    assert len(w.doc.project.timeline.voice.clips) == 2
    assert len(w.doc.project.timeline.sub.clips) == 2
    FakeAnalyzer.hold.set()
    qtbot.waitUntil(lambda: w._gen is not None and w._gen["script_done"], timeout=3000)
    assert texts(w) == KHMER
    w.gate.set()
    qtbot.waitUntil(lambda: w._gen is None, timeout=5000)
    assert w.ai_panel.gen_card.isHidden()


def test_each_segment_gets_its_voice_and_the_take_attaches(gen_win, qtbot):
    w = gen_win
    FakeAnalyzer.hold.set()
    w.gate.set()
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: w._gen is None, timeout=5000)
    p = w.doc.project
    assert len(p.segments) == 3
    for clip in p.timeline.voice.clips:
        assert clip.take and clip.take in p.takes
    assert w.voice_jobs.counts() == (3, 3)


def test_the_card_counts_written_segments_and_voices(gen_win, qtbot):
    w = gen_win
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: len(texts(w)) == 2 and texts(w) == KHMER[:2], timeout=3000)
    state = w._gen_state()
    assert state["written"] == 2 and not state["analyzing"]
    assert state["voices_total"] == 2 and state["voices_done"] == 0
    status = w.timeline.toolbar.status
    qtbot.waitUntil(lambda: "#1, #2" in status.full_text, timeout=3000)
    assert status.full_text.startswith("សំឡេង 0/2")
    assert set(w.voice_jobs.progress()) == {s.id for s in w.doc.project.segments}


def test_generated_script_is_one_undo_step(gen_win, qtbot):
    w = gen_win
    old = texts(w)
    FakeAnalyzer.hold.set()
    w.gate.set()
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: w._gen is None, timeout=5000)
    assert texts(w) == KHMER
    w.doc.undo()
    assert texts(w) == old


def test_stop_keeps_written_segments_and_cancels_voices(gen_win, qtbot):
    w = gen_win
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: texts(w) == KHMER[:2], timeout=3000)
    assert FakeAnalyzer.started.wait(3)
    w.ai_panel.gen_card.stop.click()
    assert w._gen is None
    FakeAnalyzer.hold.set()
    w.gate.set()
    qtbot.waitUntil(lambda: not w.voice_jobs.busy, timeout=5000)
    qtbot.wait(100)
    assert texts(w) == KHMER[:2]                       # the third never came


def test_a_user_edit_during_generation_wins_over_the_final_text(gen_win, qtbot):
    w = gen_win
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: texts(w) == KHMER[:2], timeout=3000)
    sid = w.doc.project.segments[0].id
    w.doc.do(T.update_segment_text, sid, "កែដោយអ្នកប្រើ", label="edit")
    FakeAnalyzer.hold.set()
    w.gate.set()
    qtbot.waitUntil(lambda: w._gen is None, timeout=5000)
    assert texts(w) == ["កែដោយអ្នកប្រើ"] + KHMER[1:]


def test_without_a_stream_the_script_lands_at_the_end(gen_win, qtbot, monkeypatch):
    w = gen_win

    def no_stream(self, segment_cb=None, stage_cb=None, **kw):
        return {"segments": [{"start": 0.0, "end": 4.0, "text": KHMER[0]},
                             {"start": 5.0, "end": 9.0, "text": KHMER[1]}]}
    monkeypatch.setattr(FakeAnalyzer, "analyze_and_generate", no_stream)
    w.gate.set()
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: w._gen is None, timeout=5000)
    assert texts(w) == KHMER[:2]
    assert all(c.take for c in w.doc.project.timeline.voice.clips)


def test_a_failed_voice_marks_its_segment(qapp, qtbot, store, monkeypatch):  # noqa: F811
    from src.services import gemini_service as gs
    monkeypatch.setattr(gs, "GeminiVideoAnalyzer", FakeAnalyzer)
    FakeAnalyzer.hold = None

    def broken(*a, **k):
        raise RuntimeError("edge offline")
    jobs = VoiceJobs(render=broken)
    w = make_window(qapp, qtbot, store, F.design_project(), voice_jobs=jobs)
    w.config = dict(CONFIG, gemini_api_key="test-key")
    w._generate_script("Gmail tutorial", "friendly")
    qtbot.waitUntil(lambda: w._gen is None, timeout=8000)
    assert all(s.last_error for s in w.doc.project.segments)
