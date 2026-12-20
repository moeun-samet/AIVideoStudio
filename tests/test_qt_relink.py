"""P2-8 (T-Q15, T-I5): relink in the editor (plan 3.6). Missing media are marked on open, the
preview shows the relink banner and does not play, video clips draw the missing pattern,
export is blocked; the dialog takes the same file at once, a same-length file after the
user confirms, refuses anything else; batch relink finds the other files in the new folder,
all as one undoable edit."""
import os
import shutil

import pytest

pytest.importorskip("PySide6")

from src.core import media_info  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import media_indexer as mi  # noqa: E402
from src.ui_qt.dialogs import relink as R  # noqa: E402
from src.ui_qt.panels.media import RELINK_TEXT, MediaRow  # noqa: E402
from src.ui_qt.preview_panel import RELINK_BANNER_TEXT  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.toasts import ERROR  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async, tmp_prefs  # noqa: E402,F401
from tests.test_qt_timeline import make_window  # noqa: E402

S = 1_000_000
DUR = 12 * S


def write(path, data: bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def probe_for(duration_us=DUR, w=1920, h=1080):
    def probe(_path):
        return {"has_video": True, "duration_us": duration_us, "w": w, "h": h}
    return probe


def project_in(folder, names=("a.mp4", "b.mp4")):
    """Media files written under `folder`, fingerprinted, one video clip each."""
    p = T.new_project("relink")
    for i, name in enumerate(names, 1):
        path = write(os.path.join(folder, name), f"video {name} ".encode() * 1000)
        m = T.Media(id=f"m_{i}", path=path, duration_us=DUR,
                    video=T.VideoInfo(w=1920, h=1080, fps=[25, 1], codec="h264"))
        m.fingerprint = media_info.fingerprint(path, DUR)
        p.media.append(m)
        p.timeline.video.clips.append(T.VideoClip(f"c_{i}", m.id, 0, DUR, (i - 1) * DUR))
    return T.check(p)


# ------------------------------------------------------------------ core


def test_mark_missing_both_ways_and_unchanged_is_the_same_project(tmp_path):
    p = project_in(tmp_path / "A")
    assert mi.mark_missing(p) is p
    os.remove(p.media[1].path)
    q = mi.mark_missing(p)
    assert [m.status for m in q.media] == ["ok", "missing"]
    write(p.media[1].path, b"back")
    assert [m.status for m in mi.mark_missing(q).media] == ["ok", "ok"]


def test_relink_all_is_one_project_change(tmp_path):
    p = project_in(tmp_path / "A")
    shutil.move(str(tmp_path / "A"), str(tmp_path / "B"))
    p = mi.mark_missing(p)
    new = [str(tmp_path / "B" / n) for n in ("a.mp4", "b.mp4")]
    q = mi.relink_all(p, [(f"m_{i}", path, media_info.fingerprint(path, DUR)) for i, path in enumerate(new, 1)])
    assert [m.path for m in q.media] == new and [m.status for m in q.media] == ["ok", "ok"]


# ------------------------------------------------------------------ the dialog


def dialog(qtbot, media, probe=None, **pickers):
    d = R.RelinkMediaDialog(media, probe or probe_for(), **pickers)
    qtbot.addWidget(d)
    got = []
    d.relinked.connect(lambda mid, path: got.append((mid, path)))
    return d, got


def test_dialog_shows_the_old_path_size_and_duration(qtbot, tmp_path):
    m = project_in(tmp_path / "A").media[0]
    d, _ = dialog(qtbot, m)
    texts = [v.text() for v in d.values.values()]
    assert texts[0] == m.path
    assert texts[1].endswith(" MB") or texts[1].endswith(" GB")
    assert texts[2].startswith("00:12")
    assert d.choose.text() == R.CHOOSE_TEXT and d.search.text() == R.SEARCH_TEXT
    assert not d.use.isEnabled()


def test_the_same_file_is_taken_at_once(qtbot, tmp_path):
    p = project_in(tmp_path / "A")
    shutil.move(str(tmp_path / "A"), str(tmp_path / "B"))
    new = str(tmp_path / "B" / "a.mp4")
    d, got = dialog(qtbot, p.media[0], pick_file=lambda: new)
    d.choose.click()
    assert got == [("m_1", new)] and d.match.kind == mi.EXACT


def test_a_same_length_file_waits_for_the_user(qtbot, tmp_path):
    p = project_in(tmp_path / "A")
    other = write(str(tmp_path / "B" / "render.mp4"), b"other bytes")
    d, got = dialog(qtbot, p.media[0])
    d.try_path(other)
    assert d.match.kind == mi.SAME_LENGTH and got == []
    assert d.use.isEnabled() and "same length" in d.result.text()
    d.use.click()
    assert got == [("m_1", other)]


def test_anything_else_is_refused_with_the_reason(qtbot, tmp_path):
    p = project_in(tmp_path / "A")
    other = write(str(tmp_path / "B" / "short.mp4"), b"short")
    d, got = dialog(qtbot, p.media[0], probe=probe_for(duration_us=5 * S))
    d.try_path(other)
    assert d.match.kind == mi.REFUSED and not d.use.isEnabled()
    assert "duration" in d.result.text()
    d.confirm()
    assert got == []


def test_search_folder_finds_the_file_below_it(qtbot, tmp_path):
    p = project_in(tmp_path / "A")
    shutil.move(str(tmp_path / "A"), str(tmp_path / "B" / "deep"))
    write(str(tmp_path / "B" / "decoy.mp4"), b"decoy")
    d, got = dialog(qtbot, p.media[1], pick_folder=lambda: str(tmp_path / "B"))
    d.search.click()
    assert got == [("m_2", str(tmp_path / "B" / "deep" / "b.mp4"))]
    d2, got2 = dialog(qtbot, p.media[1], probe=lambda _p: None)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert d2.search_folder(str(empty)).reason == R.NOT_FOUND_TEXT and got2 == []


# ------------------------------------------------------------------ in the editor


@pytest.fixture
def moved(qapp, qtbot, store, tmp_path):
    """A project whose two files moved from A to B after it was saved."""
    p = project_in(tmp_path / "A")
    shutil.move(str(tmp_path / "A"), str(tmp_path / "B"))
    w = make_window(qapp, qtbot, store, p, keep_paths=True)
    w.doc._probe = probe_for()
    return w


def test_missing_media_are_marked_and_block_preview_and_export(moved):
    w = moved
    assert [m.status for m in w.doc.project.media] == ["missing", "missing"]
    assert len(w.doc.stack) == 0                               # marking is not an undo step
    assert w.preview.relink_banner.isVisible()
    assert w.preview.relink_text.text() == f"{RELINK_BANNER_TEXT} (2)"
    assert w._missing_on_track()
    clips = [i for i in w.timeline.lanes.clip_items if isinstance(i, I.VideoClipItem)]
    assert clips and all(i.data_.missing for i in clips)
    w._export()
    assert w.toasts.current is not None and w.toasts.current.kind == ERROR
    assert w.relink_dialog is not None and w.relink_dialog.isVisible()


def test_relinking_one_file_finds_the_other_and_undoes_as_one(moved, tmp_path):
    w = moved
    w.preview.relink_button.click()
    d = w.relink_dialog
    assert d is not None and d.media.id == "m_1"
    d.try_path(str(tmp_path / "B" / "a.mp4"))                  # same file: taken at once
    pr = w.doc.project
    assert [m.path for m in pr.media] == [str(tmp_path / "B" / "a.mp4"), str(tmp_path / "B" / "b.mp4")]
    assert [m.status for m in pr.media] == ["ok", "ok"]
    assert len(w.doc.stack) == 1
    assert not w.preview.relink_banner.isVisible() and not w._missing_on_track()
    assert w.toasts.current is not None and "(Relinked)" in w.toasts.current.text
    assert "2" in w.toasts.current.text
    w.doc.undo()
    assert [m.status for m in w.doc.project.media] == ["missing", "missing"]
    assert w.preview.relink_banner.isVisible()


def test_media_panel_relink_button_opens_the_dialog_for_that_file(moved):
    w = moved
    rows = {r.media_id: r for r in w.media_panel.findChildren(MediaRow)}
    assert not rows["m_2"].relink_btn.isHidden() and rows["m_2"].relink_btn.text() == RELINK_TEXT
    rows["m_2"].relink_btn.click()
    assert w.relink_dialog is not None and w.relink_dialog.media.id == "m_2"
