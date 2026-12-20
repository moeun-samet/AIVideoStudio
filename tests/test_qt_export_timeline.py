"""P5-1 in the editor: Export hands the project as edited (cuts, gaps, style) to the compiler
path, `StudioExport.run_project`, instead of rebuilding v1 rows from the script."""
import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.services import studio_export as se  # noqa: E402
from src.ui_qt import editor_window as ew  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000


def test_export_sends_the_edited_timeline(qapp, qtbot, store, tmp_prefs, tmp_path, monkeypatch):  # noqa: F811
    p = F.design_project()
    p = T.ripple_delete(p, 100 * S, 110 * S)                 # a cut inside clip B
    assert len(p.timeline.video.clips) == 3
    w = make_window(qapp, qtbot, store, p)
    out = tmp_path / "final.mp4"
    seen = {}

    def run_project(self, project, req, cb):
        seen.update(project=project, req=req)
        out.write_bytes(b"mp4")
        return se.StudioExportResult(str(out), project, [], None, 1.0, "original")

    monkeypatch.setattr(se.StudioExport, "run_project", run_project)
    monkeypatch.setattr(se.StudioExport, "run", lambda *a, **k: pytest.fail("v1 rows path used"))
    monkeypatch.setattr(ew.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    monkeypatch.setattr(ew, "call_async", lambda work, done, err: done(work()))
    dialogs = []
    monkeypatch.setattr(w, "_show_dialog", lambda icon, title, text: dialogs.append(text) or 0)

    w._export(quality="720p")
    sent = seen["project"]
    assert [(c.src_in_us, c.src_out_us, c.start_us) for c in sent.timeline.video.clips] == \
        [(c.src_in_us, c.src_out_us, c.start_us) for c in w.doc.project.timeline.video.clips]
    assert seen["req"].quality == "720p" and seen["req"].subtitle_styles["default"]
    assert dialogs and str(out) in dialogs[-1]
