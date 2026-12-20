"""P2-7 (T-Q11): track headers (Lock, Mute, Hide), the original-audio volume and Duck, and
what reaches the preview: mute and volume of the source sound, a black picture for a hidden
video track, dimmed lanes, and no drag on a locked track."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from src.core import timeline as T  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.player.controller import PlayerController  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import view as V  # noqa: E402
from tests.test_qt_player import FakeMpv  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async, tmp_prefs  # noqa: E402,F401

S = 1_000_000


class FakeView(QWidget):
    """Stands in for MpvView: records set_hidden."""
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.hidden = False

    def set_hidden(self, hidden):
        self.hidden = bool(hidden)

    def release(self):
        pass


@pytest.fixture
def fake():
    return FakeMpv()


@pytest.fixture
def editor(qapp, qtbot, store, fake, tmp_path):
    qss.apply_theme(qapp)
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc, player=ctl, player_view=FakeView())
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    w.doc.import_paths([str(clip)])
    qtbot.waitUntil(lambda: w.doc.has_media)
    return w


def button(w, track, key):
    return w.timeline.headers.headers[track].buttons[key]


# ------------------------------------------------------------------ the controller


def test_controller_sends_mute_and_a_cubic_volume_once(qapp, fake):
    ctl = PlayerController(fake, tick_ms=60_000)
    ctl.set_volume(0.125)                       # mpv volume is cubic: 0.125 linear is 50
    assert fake.volume == 50.0
    ctl.set_volume(1.0)
    assert fake.volume == 100.0
    ctl.set_muted(True)
    assert fake.mute is True
    fake.mute = "untouched"
    ctl.set_muted(True)                         # unchanged: not sent again
    assert fake.mute == "untouched"
    ctl.set_volume(0.0)
    assert fake.volume == 0.0
    ctl.shutdown()


# ------------------------------------------------------------------ the editor


def test_header_buttons_set_track_flags_with_undo(editor):
    b = button(editor, "voice", "lock")
    b.click()
    assert editor.doc.project.timeline.track("voice").locked
    editor.doc.undo()
    assert not editor.doc.project.timeline.track("voice").locked
    assert not b.isChecked()                    # the header follows the project back
    button(editor, "sub", "eye").click()
    assert editor.doc.project.timeline.track("sub").hidden


def test_muting_original_audio_or_video_mutes_the_preview(editor, fake):
    assert fake.__dict__.get("mute") in (None, False)
    button(editor, "orig_audio", "mute").click()
    assert fake.mute is True
    button(editor, "orig_audio", "mute").click()
    assert fake.mute is False
    button(editor, "video", "mute").click()     # the video's sound is the original audio
    assert fake.mute is True and editor.doc.project.timeline.track("orig_audio").muted
    assert button(editor, "orig_audio", "mute").isChecked() and button(editor, "video", "mute").isChecked()
    editor.doc.undo()
    assert fake.mute is False and not button(editor, "video", "mute").isChecked()


def test_original_volume_from_the_inspector_reaches_the_preview(editor, fake):
    clip = editor.doc.project.timeline.video.clips[0].id
    editor.timeline.lanes.select_clip("video", clip)
    vi = editor.video_inspector
    assert vi.volume.value() == 15 and fake.volume == round(100 * 0.15 ** (1 / 3), 2)
    vi.volume.setValue(64)
    assert editor.doc.project.timeline.track("orig_audio").gain == 0.64
    assert fake.volume == round(100 * 0.64 ** (1 / 3), 2)
    vi.duck.setChecked(False)
    assert not editor.doc.project.timeline.track("orig_audio").duck["enabled"]
    assert "Duck" not in editor.timeline.lanes.model.orig_label


def test_hidden_video_track_turns_the_picture_black(editor):
    assert editor.player_view.hidden is False
    button(editor, "video", "eye").click()
    assert editor.player_view.hidden is True
    editor.doc.undo()
    assert editor.player_view.hidden is False


def test_hidden_and_muted_tracks_draw_dimmed(editor):
    lanes = editor.timeline.lanes
    video = [i for i in lanes.clip_items if i.kind == "video"]
    assert video and all(i.opacity() == 1.0 for i in video)
    editor.doc.do(T.set_track_flags, "voice", muted=True, label="mute")
    assert lanes.track_opacity("voice") == V.MUTED_OPACITY
    button(editor, "video", "eye").click()
    video = [i for i in lanes.clip_items if i.kind == "video"]
    assert all(i.opacity() == V.HIDDEN_OPACITY for i in video)


def test_a_locked_track_selects_but_does_not_drag(editor, qapp):
    lanes = editor.timeline.lanes
    editor.doc.do(T.split_video, 4 * S, label="split")
    button(editor, "video", "lock").click()
    item = next(i for i in lanes.clip_items if i.kind == "video" and isinstance(i, I.VideoClipItem))
    vp = lanes.view.viewport()
    r = item.rect()
    start = lanes.view.mapFromScene(QPointF(item.x0 + r.width() / 2, r.center().y()))
    end = start + type(start)(60, 0)

    def send(kind, pos):
        button_ = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), button_, buttons,
                                               Qt.KeyboardModifier.NoModifier))
    before = len(editor.doc.stack)
    send(QEvent.Type.MouseButtonPress, start)
    send(QEvent.Type.MouseMove, end)
    send(QEvent.Type.MouseButtonRelease, end)
    assert lanes.selection == [("video", item.clip_key)]
    assert len(editor.doc.stack) == before
    assert editor.toasts.current is None or editor.toasts.current.kind != "error"


def test_muted_chip_uses_the_spec_amber(editor):
    b = button(editor, "orig_audio", "mute")
    assert tokens.color("track.chip.muted.bg") in b.styleSheet()
