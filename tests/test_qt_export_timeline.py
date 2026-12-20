"""P5-1/P5-2 in the editor: Export opens the export dialog (editor-07a); its choices become
one undoable edit; the project as edited (cuts, gaps, style) goes to
`StudioExport.run_project`; progress shows "ជំហាន n/3", percent and time left; a finished
export opens Video ready (editor-07b); errors and cancel stay in the dialog."""
import os

import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.services import studio_export as se  # noqa: E402
from src.ui_qt import editor_window as ew  # noqa: E402
from src.ui_qt.dialogs import export as xd  # noqa: E402
from src.ui_qt.dialogs import video_ready as vr  # noqa: E402
from src.ui_qt.panels import export as xp  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000


# ---------------------------------------------------------------- pure helpers
def test_progress_texts():
    assert xd.clock(41) == "00:41" and xd.clock(3725) == "1:02:05"
    assert xd.remaining_s(0.5, 50) is None and xd.remaining_s(10, 2) is None
    assert xd.remaining_s(10, 50) == pytest.approx(10)
    assert xd.progress_meta(64, 41) == "64% · នៅសល់ 00:41" and xd.progress_meta(5, None) == "5%"
    assert xd.step_text(3, "បញ្ចូលអក្សររត់") == "កំពុង Render… ជំហាន 3/3 បញ្ចូលអក្សររត់"
    assert xd.range_text((12 * S, 100 * S)) == "In / Out 00:12–01:40" and xd.range_text(None) == "In / Out —"
    assert vr.info_line(261, (1920, 1080), int(62.8 * (1 << 20)), True) == "04:21 · 1920×1080 · 62.8 MB · + SRT"
    assert vr.info_line(5, None, 0, False) == "00:05"
    assert vr.took_text(112) == "ចំណាយពេល 1 នាទី 52 វិនាទី" and vr.took_text(9) == "ចំណាយពេល 9 វិនាទី"
    assert xp.subs_summary(True, True) == "Burn-in + SRT" and xp.subs_summary(False, True) == "SRT"


# ---------------------------------------------------------------- the dialogs
def test_export_dialog_fields_progress_and_cancel(qapp, qtbot, tmp_path):
    d = xd.ExportDialog(str(tmp_path), "gmail-tutorial_khmer", quality="1080p", aspect="16:9",
                        burn_subs=True, srt=False, length_us=261 * S, encoder="VideoToolbox GPU")
    qtbot.addWidget(d)
    assert d.width() == xd.WIDTH and d.name_edit.text() == "gmail-tutorial_khmer.mp4"
    assert d.range_all.text() == "ទាំងមូល 04:21.00" and not d.range_io.isEnabled()
    assert d.status_label.text() == "Encoder: VideoToolbox GPU"
    d.name_edit.setText("clip")
    d.srt_chk.setChecked(True)
    d.aspect_seg.set_value("9:16")
    o = d.options()
    assert (o.path, o.quality, o.aspect, o.burn_subs, o.srt, o.use_range) == (
        os.path.join(str(tmp_path), "clip.mp4"), "1080p", "9:16", True, True, False)
    asked = []
    d.exportRequested.connect(asked.append)
    d.export_btn.click()
    assert asked and asked[0].path.endswith("clip.mp4")

    d.set_running(True)
    assert d.export_btn.text() == xd.RUNNING_TEXT and not d.export_btn.isEnabled()
    assert not d.quality_combo.isEnabled() and not d.bar.isHidden()
    d.set_step(3, "បញ្ចូលអក្សររត់")
    d.set_progress(50, now=d._started + 10)
    assert d.status_label.text().endswith("ជំហាន 3/3 បញ្ចូលអក្សររត់") and d.bar.value() == 50
    assert d.meta_label.text() == "50% · នៅសល់ 00:10"
    d.set_progress(40, now=d._started + 11)          # never goes back
    assert d.bar.value() == 50
    cancels = []
    d.cancelRequested.connect(lambda: cancels.append(1))
    d.cancel_btn.click()                               # while running: a cancel request, not a close
    assert cancels == [1] and d.status_label.text() == xd.CANCELLING_TEXT and d.result() == 0
    d.set_error("នាំចេញមិនបាន៖ boom")
    assert d.export_btn.isEnabled() and d.export_btn.text() == xd.EXPORT_TEXT and "boom" in d.status_label.text()


def test_video_ready_card_and_buttons(qapp, qtbot, tmp_path):
    out = tmp_path / "gmail.mp4"
    out.write_bytes(b"x" * 2048)
    opened, revealed = [], []
    d = vr.VideoReadyDialog(str(out), 261, (1920, 1080), str(tmp_path / "gmail.srt"), 112,
                            opener=lambda p: opened.append(p) or True, revealer=lambda p: revealed.append(p) or True)
    qtbot.addWidget(d)
    assert d.width() == vr.WIDTH and d.info_label.text() == "04:21 · 1920×1080 · 0.0 MB · + SRT"
    assert d.took_label.text() == "ចំណាយពេល 1 នាទី 52 វិនាទី"
    d.folder_btn.click()
    d.open_btn.click()
    assert revealed == [str(out)] and opened == [str(out)]


# ---------------------------------------------------------------- the editor
@pytest.fixture
def editor(qapp, qtbot, store, tmp_prefs, tmp_path, monkeypatch):  # noqa: F811
    p = F.design_project()
    p = T.ripple_delete(p, 100 * S, 110 * S)                 # a cut inside clip B
    assert len(p.timeline.video.clips) == 3
    w = make_window(qapp, qtbot, store, p)
    monkeypatch.setattr(ew, "call_async", lambda work, done, err: _sync(work, done, err))
    monkeypatch.setattr(se.StudioExport, "run", lambda *a, **k: pytest.fail("v1 rows path used"))
    monkeypatch.setattr(ew.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: pytest.fail("file dialog")))
    return w


def _sync(work, done, err):
    try:
        result = work()
    except Exception as exc:   # noqa: BLE001
        err(exc)
    else:
        done(result)


def test_export_runs_from_the_dialog_and_shows_video_ready(editor, qtbot, tmp_path, monkeypatch):
    w = editor
    seen = {}

    def run_project(self, project, req, cb):
        seen.update(project=project, req=req)
        cb.step(1, se.STEP_VOICE)
        cb.step(3, se.STEP_SUBS)
        Path = type(tmp_path)
        Path(req.output_video).write_bytes(b"mp4")
        srt = Path(req.output_video).with_suffix(".srt")
        srt.write_text("1\n", encoding="utf-8")
        return se.StudioExportResult(req.output_video, project, [], str(srt), 4.0, "720p", "CPU (libx264)")

    monkeypatch.setattr(se.StudioExport, "run_project", run_project)
    w._export()
    d = w._export_dialog
    assert isinstance(d, xd.ExportDialog) and w._scrim_widget.isVisible()
    d.folder = str(tmp_path)
    d.name_edit.setText("final")
    d.quality_combo.setCurrentIndex(d.quality_combo.findData("720p"))
    d.srt_chk.setChecked(True)
    steps = len(w.doc.stack._steps)
    d.export_btn.click()

    sent = seen["project"]
    assert [(c.src_in_us, c.src_out_us, c.start_us) for c in sent.timeline.video.clips] == \
        [(c.src_in_us, c.src_out_us, c.start_us) for c in w.doc.project.timeline.video.clips]
    assert seen["req"].quality == "720p" and seen["req"].subtitle_styles["default"]
    assert len(w.doc.stack._steps) == steps + 1                       # the choices: one undo step
    assert w.doc.project.export["quality"] == "720p" and w.doc.project.export["srt"] is True
    qtbot.waitUntil(lambda: w._export_dialog is None, timeout=2000)
    ready = w._ready_dialog
    assert isinstance(ready, vr.VideoReadyDialog) and ready.output == str(tmp_path / "final.mp4")
    assert (tmp_path / "final.mp4").is_file() and (tmp_path / "final.srt").is_file()   # SRT moved beside it
    assert "+ SRT" in ready.info_label.text()
    assert w.export_panel.summary_values["encoder"].text() == "CPU (libx264)"
    assert w.export_panel.summary_values["quality"].text() == "720p · Fast"
    assert w.export_panel.summary_values["subs"].text() == "Burn-in + SRT"
    ready.close_btn.click()
    assert not w._scrim_widget.isVisible()


@pytest.mark.parametrize("exc,expected", [(RuntimeError("Edge មិនឆ្លើយតប"), "នាំចេញមិនបាន៖ Edge មិនឆ្លើយតប"),
                                          (InterruptedError("cancel"), "បានបោះបង់ការនាំចេញវីដេអូ។")])
def test_export_errors_stay_in_the_dialog(editor, tmp_path, monkeypatch, exc, expected):
    w = editor

    def boom(self, project, req, cb):
        raise exc
    monkeypatch.setattr(se.StudioExport, "run_project", boom)
    w._export()
    d = w._export_dialog
    d.folder = str(tmp_path)
    d.export_btn.click()
    assert w._export_dialog is d and d.isVisible() and not d.running
    assert d.status_label.text() == expected and d.export_btn.isEnabled()
    assert w._ready_dialog is None
    d.close_btn.click()
    assert w._export_dialog is None and not w._scrim_widget.isVisible()


def test_in_out_marks_give_the_range_option(editor, tmp_path, monkeypatch):
    w = editor
    seen = {}

    def run_project(self, project, req, cb):
        seen["req"] = req
        type(tmp_path)(req.output_video).write_bytes(b"mp4")
        return se.StudioExportResult(req.output_video, project, [], None, 2.0, "540p", "CPU ultrafast (preview)")

    monkeypatch.setattr(se.StudioExport, "run_project", run_project)
    w._export()
    d = w._export_dialog
    assert not d.range_io.isEnabled()                       # no marks yet
    d.close_btn.click()
    w.doc.do(T.set_in_point, 12 * S, label="In")
    w.doc.do(T.set_out_point, 100 * S, label="Out")
    w._export()
    d = w._export_dialog
    assert d.range_io.isEnabled() and d.range_io.text() == "In / Out 00:12–01:40"
    d.folder = str(tmp_path)
    d.range_io.setChecked(True)
    d.quality_combo.setCurrentIndex(d.quality_combo.findData("540p"))
    d.export_btn.click()
    assert seen["req"].range_us == (12 * S, 100 * S) and seen["req"].quality == "540p"
    assert w._io_range(w.doc.project) == (12 * S, 100 * S)
    q = T.set_out_point(T.set_in_point(w.doc.project, None), None)
    assert w._io_range(q) is None
    assert w._io_range(T.set_in_point(q, 50 * S)) == (50 * S, T.timeline_length(q))
