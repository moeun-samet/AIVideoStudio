"""P1-6 in the editor: imported media is indexed in the background once the project is on
disk, the Media panel row shows the progress and then the sprite's first frame, the result is
a saved system update (not an undo step), failures stay on the row, and the timeline draws
the sprite's thumbnails on video clips and the peaks as the original-audio waveform."""
import pytest

pytest.importorskip("PySide6")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from src.core import project_store as ps  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import media_indexer as mi  # noqa: E402
from src.ui_qt import indexing  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.bridge import call_async  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.indexing import IndexController  # noqa: E402
from src.ui_qt.media_assets import MediaAssets, Sprite  # noqa: E402
from src.ui_qt.panels.media import INDEX_FAILED_TEXT, pill_for  # noqa: E402
from src.ui_qt.theme import qss  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, sync_async, tmp_prefs  # noqa: E402,F401

S = 1_000_000
CELL_COLOURS = [QColor(20 * i, 120, 220 - 15 * i) for i in range(12)]


@pytest.fixture
def store(tmp_path):
    return ps.ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")


def write_fake_derived(project, media_id, project_dir, amplitude=0.8):
    """What index_media leaves behind, for a 12 s 1280x720 fake probe: a 10x2 sprite whose
    cells have distinct colours, and peaks at `amplitude`."""
    m = project.media_by_id(media_id)
    paths = mi.cache_paths(media_id)
    (project_dir / "cache").mkdir(parents=True, exist_ok=True)
    count, cols, rows = mi.sprite_grid(m.duration_us, mi.thumb_interval_us(m.duration_us))
    img = QImage(160 * cols, 90 * rows, QImage.Format.Format_RGB32)
    for i in range(count):
        for y in range(90):
            for x in range(160):
                img.setPixelColor((i % cols) * 160 + x, (i // cols) * 90 + y, CELL_COLOURS[i])
    assert img.save(str(project_dir / paths["thumbs"]), "JPG", 100)
    np.save(str(project_dir / paths["peaks"]), np.full(m.duration_us * 200 // S, amplitude, dtype=np.float16))
    (project_dir / paths["proxy"]).write_bytes(b"proxy")
    sha = m.fingerprint.head_tail_sha256
    return mi.IndexResult(media_id, sha, mi.derived_record(m, paths, sha))


class FakeIndex:
    def __init__(self, window_ref, fail=None, sha=None):
        self.calls, self.seen, self.window_ref, self.fail, self.sha = [], [], window_ref, fail, sha

    def __call__(self, project, media_id, project_dir, ffmpeg, on_progress, cancel):
        self.calls.append(media_id)
        on_progress("peaks", 1.0)
        on_progress("sprite", 0.5)
        w = self.window_ref()
        row = next(r for r in w.media_panel.rows if r.media_id == media_id)
        self.seen.append((row.pill.text(), row.pill.kind))
        if self.fail:
            raise self.fail
        result = write_fake_derived(project, media_id, project_dir)
        if self.sha:
            result.source_sha = self.sha
        return result


def make_window(qapp, qtbot, store, index_fn=None, run_async=sync_async, probe=fake_probe, **kw):
    qss.apply_theme(qapp)
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=probe, run_async=sync_async, save_delay_ms=0)
    holder = {}
    if index_fn is None:
        index_fn = FakeIndex(lambda: holder["w"], **kw)
    ctrl = IndexController(doc, index_fn=index_fn, run_async=run_async, **({"ffmpeg": kw["ffmpeg"]} if "ffmpeg" in kw else {}))
    w = EditorWindow(session, config=CONFIG, document=doc, indexer=ctrl)
    holder["w"] = w
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    qapp.processEvents()
    return w, index_fn


def import_clip(w, qtbot, tmp_path, name="clip.mp4", data=b"x" * 64):
    clip = tmp_path / name
    clip.write_bytes(data)
    w.doc.import_paths([str(clip)])
    qtbot.waitUntil(lambda: w.doc.persisted)
    return clip


# ------------------------------------------------------------------ the indexing flow


def test_import_is_indexed_after_the_first_save(qapp, qtbot, store, tmp_path):
    w, fake = make_window(qapp, qtbot, store)
    events = []
    w.indexer.progressChanged.connect(lambda mid: events.append((mid, w.indexer.state(mid))))
    import_clip(w, qtbot, tmp_path)
    qtbot.waitUntil(lambda: bool(w.doc.project.media[0].derived))
    assert fake.calls == ["m_1"]
    assert fake.seen == [("កំពុងរៀបចំ 20%", "generating")]          # peaks 10% + half the sprite's 20%
    assert ("m_1", ("indexing", 0.0)) in events and events[-1] == ("m_1", None)
    m = w.doc.project.media[0]
    assert m.derived["thumbs"] == "cache/m_1_thumbs.jpg" and m.status == "ok"
    (row,) = w.media_panel.rows
    assert (row.pill.text(), row.pill.kind) == ("រួចរាល់", "ready")
    assert row.sprite is not None and row.thumb.pixmap().size().width() == 62
    assert QColor(row.thumb.pixmap().toImage().pixel(31, 17)).getRgb()[:3] == pytest.approx(
        CELL_COLOURS[0].getRgb()[:3], abs=6)
    # a system update: not an undo step, and saved
    assert len(w.doc.stack) == 1 and w.doc.stack.undo_label.startswith("នាំចូល")
    qtbot.waitUntil(lambda: w.doc.save_state == "saved")
    assert store.load(w.doc.project.id).project.media[0].derived["peaks"] == "cache/m_1_peaks.npy"
    w.indexer.schedule()
    assert fake.calls == ["m_1"]                                     # nothing left to do


def test_timeline_draws_thumbnails_and_waveform(qapp, qtbot, store, tmp_path):
    w, _fake = make_window(qapp, qtbot, store)
    import_clip(w, qtbot, tmp_path)
    qtbot.waitUntil(lambda: bool(w.doc.project.media[0].derived))
    qapp.processEvents()
    lanes = w.timeline.lanes
    (video,) = lanes.items_on("video")
    (orig,) = lanes.items_on("orig_audio")
    assert isinstance(video.sprite, Sprite) and orig.pieces[0].peaks is not None
    img = lanes.view.viewport().grab().toImage()

    def at(scene_x, scene_y):
        p = lanes.view.mapFromScene(QPointF(scene_x, scene_y))
        return QColor(img.pixel(p.x(), p.y())).getRgb()[:3]

    tiles = video.thumb_rects(video.rect())
    assert tiles[1][0].left() - tiles[0][0].right() == pytest.approx(2)       # 2 px gaps
    for target, src_us in tiles[1:4]:
        expected = CELL_COLOURS[src_us // S].getRgb()[:3]
        assert at(target.center().x(), target.bottom() - 4) == pytest.approx(expected, abs=8)
    r = orig.rect()
    wave = QColor("#4FB39A").getRgb()[:3]
    assert at(r.center().x(), r.center().y()) == wave
    assert at(r.center().x(), r.top() + 2) != wave                    # 0.8 of half the height


def test_failure_stays_on_the_row_and_is_not_retried(qapp, qtbot, store, tmp_path):
    w, fake = make_window(qapp, qtbot, store, fail=mi.IndexFailed("proxy: FFmpeg exited with 1: moov atom not found"))
    shown = []
    w.doc.message.connect(lambda kind, text: shown.append(text))
    import_clip(w, qtbot, tmp_path)
    qtbot.waitUntil(lambda: bool(fake.calls))
    (row,) = w.media_panel.rows
    assert (row.pill.text(), row.pill.kind) == (INDEX_FAILED_TEXT, "error")
    assert "moov atom not found" in row.pill.toolTip() and shown == []
    w.doc.do(T.set_title, "again", label="rename")
    assert fake.calls == ["m_1"]
    fake.fail = None
    w.indexer.retry("m_1")
    assert fake.calls == ["m_1", "m_1"] and w.doc.project.media[0].derived
    assert row.pill.text() == "រួចរាល់"


def test_a_file_changed_since_import_is_not_indexed_in_a_loop(qapp, qtbot, store, tmp_path):
    w, fake = make_window(qapp, qtbot, store, sha="other-bytes")
    import_clip(w, qtbot, tmp_path)
    qtbot.waitUntil(lambda: bool(fake.calls))
    qapp.processEvents()
    assert fake.calls == ["m_1"] and not w.doc.project.media[0].derived
    assert w.indexer.state("m_1") == (indexing.FAILED, indexing.CHANGED_TEXT)


class Deferred:
    """run_async that holds jobs until `finish` runs them."""

    def __init__(self):
        self.jobs = []

    def __call__(self, fn, on_done, on_error=None):
        self.jobs.append((fn, on_done, on_error))

    def finish(self):
        fn, on_done, on_error = self.jobs.pop(0)
        try:
            result = fn()
        except Exception as exc:
            on_error(exc)
        else:
            on_done(result)


def test_queue_follows_the_project_and_closing_cancels(qapp, qtbot, store, tmp_path):
    deferred = Deferred()
    cancels = []

    def index_fn(project, media_id, project_dir, ffmpeg, on_progress, cancel):
        cancels.append(cancel)
        return write_fake_derived(project, media_id, project_dir)

    w, _ = make_window(qapp, qtbot, store, index_fn=index_fn, run_async=deferred)
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    a.write_bytes(b"a" * 64)
    b.write_bytes(b"b" * 64)
    w.doc.import_paths([str(a)])
    qtbot.waitUntil(lambda: w.doc.persisted)
    w.doc.import_paths([str(b)])
    assert w.indexer.running == "m_1" and w.indexer.queue == ["m_2"]
    assert [r.pill.text() for r in w.media_panel.rows] == ["កំពុងរៀបចំ 0%"] * 2
    w.doc.undo()                                        # m_2 is gone: dropped from the queue
    assert w.indexer.queue == [] and w.indexer.state("m_2") is None
    w.doc.redo()
    assert w.indexer.queue == ["m_2"]
    deferred.finish()                                   # m_1 done, m_2 starts
    assert w.doc.project.media_by_id("m_1").derived and w.indexer.running == "m_2"
    w.close()
    assert w.indexer.queue == [] and not w.indexer.enabled
    deferred.finish()                                   # the job was told to stop
    assert cancels[-1].is_set


def test_an_opened_project_is_indexed_and_removed_media_skipped(qapp, qtbot, store, tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    p = T.new_project("opened")
    from src.core.media_info import media_from_probe
    p.media.append(media_from_probe("m_1", str(clip), fake_probe(str(clip))))
    p.media.append(media_from_probe("m_2", str(tmp_path / "gone.mp4"), fake_probe("")))
    p.media[1].status = "ok"                            # moved away since: not indexed
    store.project_dir(p.id).mkdir(parents=True)
    store.save(p)
    qss.apply_theme(qapp)
    session = EditorSession(store)
    session.open(p.id)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    calls = []

    def index_fn(project, media_id, project_dir, ffmpeg, on_progress, cancel):
        calls.append(media_id)
        return write_fake_derived(project, media_id, project_dir)

    w = EditorWindow(session, config=CONFIG, document=doc,
                     indexer=IndexController(doc, index_fn=index_fn, run_async=sync_async))
    qtbot.addWidget(w)
    assert calls == ["m_1"] and doc.project.media_by_id("m_1").derived


# ------------------------------------------------------------------ the real indexer


@pytest.mark.media
def test_real_index_run_in_the_editor(qapp, qtbot, store, media):
    from src.ui_qt.document import _default_probe
    from tests.media import ffmpeg_binary
    w, _ = make_window(qapp, qtbot, store, index_fn=mi.index_media, run_async=call_async,
                       probe=_default_probe, ffmpeg=ffmpeg_binary())
    progress = []
    w.indexer.progressChanged.connect(lambda mid: progress.append(w.indexer.state(mid)))
    w.doc.import_paths([str(media.path("clip_16x9"))])
    qtbot.waitUntil(lambda: bool(w.doc.project.media and w.doc.project.media[0].derived), timeout=60_000)
    assert any(s and s[0] == "indexing" and 0 < s[1] < 1 for s in progress)
    (row,) = w.media_panel.rows
    assert row.pill.text() == "រួចរាល់" and row.sprite is not None
    (video,) = w.timeline.lanes.items_on("video")
    (orig,) = w.timeline.lanes.items_on("orig_audio")
    assert video.sprite.count == 3 and len(orig.pieces[0].peaks.values) == 600
    qtbot.waitUntil(lambda: w.doc.save_state == "saved")
    assert store.load(w.doc.project.id).project.media[0].derived["proxy"] == "cache/m_1_proxy720.mp4"


# ------------------------------------------------------------------ pieces


def test_column_peaks():
    v = np.array([0.1, 0.9, 0.2, 0.3, 0.5, 0.4, 0.0, 0.7], dtype=np.float16)
    per = 1_000_000                                     # one peak per µs keeps the numbers small
    assert list(I.column_peaks(v, per, 0, 2, 4)) == pytest.approx([0.9, 0.3, 0.5, 0.7], abs=1e-3)
    assert list(I.column_peaks(v, per, 0, 3, 3)) == pytest.approx([0.9, 0.5, 0.7], abs=1e-3)
    assert list(I.column_peaks(v, per, 0, 0.5, 4)) == pytest.approx([0.1, 0.1, 0.9, 0.9], abs=1e-3)
    assert list(I.column_peaks(v, per, 6, 2, 3)) == pytest.approx([0.7, 0, 0], abs=1e-3)
    assert list(I.column_peaks(v, per, 1, 2, 2)) == pytest.approx([0.9, 0.5], abs=1e-3)
    assert len(I.column_peaks(v, per, 0, 1, 0)) == 0 and len(I.column_peaks([], per, 0, 1, 3)) == 3


def sprite(count=12, cols=10):
    return Sprite(QImage(160 * cols, 90 * 2, QImage.Format.Format_RGB32), S, 160, 90, cols, count)


def test_sprite_cells_and_clip_tiles():
    sp = sprite()
    assert sp.cell(0).getRect() == (0, 0, 160, 90)
    assert sp.cell(10 * S + 5).getRect() == (0, 90, 160, 90)
    assert sp.cell(11 * S).getRect() == (160, 90, 160, 90)
    assert sp.cell(99 * S) == sp.cell(11 * S) and sp.cell(-5) == sp.cell(0)
    from src.ui_qt.timeline.model import VideoView
    v = VideoView("c", "m_1", 2 * S, 6 * S, "Clip A", src_in_us=5 * S)
    item = I.VideoClipItem(0, 56, v, sprite=sp)
    item.place(100, 500)                                # 4 s over 400 px
    tiles = item.thumb_rects(item.rect())
    th = 56 - 2 * item.inset - 2
    assert tiles[0][0].getRect() == pytest.approx((101, item.inset + 1, th * 16 / 9, th))
    assert tiles[1][0].left() == pytest.approx(101 + th * 16 / 9 + 2)
    assert [t[1] for t in tiles[:2]] == [5 * S + 10_000, int(5 * S + (tiles[1][0].left() - 100) * 10_000)]
    assert tiles[-1][0].right() == pytest.approx(499)
    part = item.thumb_rects(QRectF(300, 0, 20, 56))
    assert len(part) == 1 and part[0][0].left() <= 300 < part[0][0].right() + 2


def test_media_assets_use_only_matching_files(tmp_path):
    from src.core.media_info import media_from_probe
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x" * 64)
    p = T.new_project("a")
    p.media.append(media_from_probe("m_1", str(clip), fake_probe(str(clip))))
    assets = MediaAssets(lambda: tmp_path)
    assert assets.sprite(p.media[0]) is None and assets.peaks(p.media[0]) is None and assets.sprite(None) is None
    p = mi.apply_result(p, write_fake_derived(p, "m_1", tmp_path))
    m = p.media[0]
    sp, pk = assets.sprite(m), assets.peaks(m)
    assert (sp.count, sp.cols, sp.interval_us) == (12, 10, S) and pk.per_sec == 200 and len(pk.values) == 2400
    assert assets.sprite(m) is sp                       # cached
    import os
    st = os.stat(tmp_path / "cache" / "m_1_peaks.npy")
    write_fake_derived(p, "m_1", tmp_path, amplitude=0.3)
    os.utime(tmp_path / "cache" / "m_1_peaks.npy", ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert float(assets.peaks(m).values[0]) == pytest.approx(0.3, abs=1e-3)
    other = T.Media.from_dict({**m.to_dict(), "derived": {**m.derived, "source_sha": "x"}})
    assert assets.sprite(other) is None and assets.peaks(other) is None


def test_pill_text():
    m = T.Media(id="m_1", path="/a.mp4", duration_us=S)
    assert pill_for(m) == ("រួចរាល់", "ready", "")
    assert pill_for(m, ("indexing", 0.426)) == ("កំពុងរៀបចំ 42%", "generating", "")
    assert pill_for(m, ("failed", "bad")) == (INDEX_FAILED_TEXT, "error", "bad")
    m.status = "missing"
    assert pill_for(m, ("indexing", 0.5)) == ("បាត់ឯកសារ", "error", "")


def test_system_updates_are_saved_but_not_undo_steps(qapp, store, tmp_path):
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=60_000)
    events = []
    doc.changed.connect(events.append)
    doc.do(T.set_title, "one", label="rename")
    assert doc.save()
    assert doc.apply_system(T.set_aspect, "9:16") and events[-1] == "system"
    assert doc.save_state == "unsaved" and len(doc.stack) == 1
    doc.flush()
    assert store.load(doc.project.id).project.settings["canvas"]["aspect"] == "9:16"
    doc.undo()                                          # the title step; the system change stays
    assert doc.project.title != "one" and doc.project.settings["canvas"]["aspect"] == "9:16"
    assert doc.apply_system(lambda p: p.media_by_id("nope")) is False


def test_a_failed_save_of_a_system_update_is_retried_on_close(qapp, store, monkeypatch):
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=60_000)
    doc.do(T.set_title, "one", label="rename")
    assert doc.save()
    real_save, writes = store.save, []

    def flaky(p):
        writes.append(p.settings.get("canvas", {}).get("aspect"))
        if len(writes) == 1:
            raise OSError("disk full")
        real_save(p)

    monkeypatch.setattr(store, "save", flaky)
    doc.apply_system(T.set_aspect, "9:16")
    assert not doc.save() and doc.save_state == "failed"
    doc.flush()                                         # closing: the update is written
    assert writes == ["9:16", "9:16"] and doc.save_state == "saved"
    doc.flush()
    assert doc.save() and len(writes) == 2              # nothing new to write


def test_stale_progress_and_cancel_are_ignored(qapp, store):
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async)
    ctrl = IndexController(doc, index_fn=lambda *a, **k: None, run_async=sync_async)
    ctrl._on_step("m_9", "proxy", 0.5)                  # a job that is no longer running
    assert ctrl.state("m_9") is None
    ctrl.running = "m_9"
    ctrl._failed("m_9", mi.Cancelled("proxy"))
    assert ctrl.state("m_9") is None and ctrl.running is None
    ctrl.running = "m_9"
    ctrl._failed("m_9", mi.IndexFailed("proxy: boom"))
    assert ctrl.state("m_9") == (indexing.FAILED, "proxy: boom")


def test_waveform_follows_the_source_time_and_level():
    from src.ui_qt.media_assets import Peaks
    ramp = np.linspace(0, 1, 2000).astype(np.float16)    # 10 s at 200/s
    piece = I.WavePiece(0, 4 * S, 5 * S, Peaks(ramp, 200))   # timeline 0-4 s shows source 5-9 s
    item = I.OrigAudioItem(0, 44, "x", show_label=False, pieces=[piece])
    item.span = (0, 4 * S)
    item.place(0, 401)
    lines = item.wave_lines(item.rect())
    half = item.rect().height() / 2 - 4
    assert lines[0][0] == pytest.approx(1.5) and len(lines) == 399
    assert lines[0][1] == pytest.approx(float(ramp[1000:1002].max()) * half, rel=0.02)   # source 5.0 s
    assert lines[-1][1] == pytest.approx(float(ramp[1796:1798].max()) * half, rel=0.02)  # source ~9 s
    assert I.OrigAudioItem(0, 44, "x", False, [I.WavePiece(0, S, 0, None)]).pieces[0].peaks is None


def test_model_keeps_the_source_in_point():
    from src.ui_qt.timeline import model
    p = T.new_project("m")
    p.media.append(T.Media(id="m_1", path="/a.mp4", duration_us=10 * S))
    p.timeline.video.clips.append(T.VideoClip("c_1", "m_1", 2 * S, 6 * S, 0))
    (v,) = model.build(p).video
    assert (v.start_us, v.end_us, v.src_in_us) == (0, 4 * S, 2 * S)
