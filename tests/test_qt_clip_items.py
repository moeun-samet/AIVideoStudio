"""T-Q7 (P2-1): clip items per the component sheet (design editor-components, editor-03).
Take peaks from the WAV, the voice waveform mapped through the clip's tempo, the generating
fill, the selection border and trim handles on every clip kind, the overflow body and tail,
and level of detail for narrow clips."""
import os
import wave

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QGraphicsScene  # noqa: E402

from src.core import segment_status as ss  # noqa: E402
from src.core import timecode  # noqa: E402
from src.services import media_indexer as mi  # noqa: E402
from src.ui_qt import media_assets as MA  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import model, scale  # noqa: E402
from src.ui_qt.timeline.view import ROWS  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = timecode.US_PER_S
ST = tokens.STATUS
ROW_Y, ROW_H = ROWS["voice"]


def write_wav(path, seconds, rate=48_000, loud_until_s=None, amp=0.5, channels=1):
    """A tone at `amp` up to loud_until_s (default: all of it), silence after."""
    n = int(seconds * rate)
    t = np.arange(n)
    pcm = (np.sin(2 * np.pi * 440 * t / rate) * amp * 32767).astype("<i2")
    if loud_until_s is not None:
        pcm[int(loud_until_s * rate):] = 0
    if channels > 1:
        pcm = np.repeat(pcm, channels)
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def peaks_of(seconds, loud_until_s, amp=0.5):
    n = int(seconds * mi.PEAKS_PER_SEC)
    v = np.zeros(n, dtype=np.float16)
    v[:int(loud_until_s * mi.PEAKS_PER_SEC)] = amp
    return MA.Peaks(v, mi.PEAKS_PER_SEC)


def voice_view(status=ss.READY, start=0, end=4 * S, **kw):
    kw.setdefault("label", "4.0s" if status == ss.READY else model.STATUS_TEXT.get(status, ""))
    kw.setdefault("audio_start_us", start)
    return model.VoiceView("v_1", "s_1", 1, start, end, status, kw.pop("label"), **kw)


def render(item, x0=0, x1=400, size=(420, 80), selected=False, extra=()):
    """The item placed at [x0, x1) on a bg.timeline image; scene y is the track row."""
    item.span = (item.data_.start_us, item.data_.end_us) if item.data_ is not None else (0, 1)
    item.place(x0, x1)
    item.selected_flag = selected
    scene = QGraphicsScene()
    scene.addItem(item)
    for other in extra:
        scene.addItem(other)
    img = QImage(size[0], size[1], QImage.Format.Format_ARGB32)
    img.fill(QColor(tokens.COLORS["bg.timeline"]))
    p = QPainter(img)
    scene.render(p, QRectF(0, 0, *size), QRectF(0, ROW_Y, *size))
    p.end()
    for it in (item, *extra):
        scene.removeItem(it)
    return img


def px(img, x, y):
    return QColor(img.pixel(int(x), int(y - ROW_Y))).name().upper()


def blend(fg_hex, bg_hex, alpha):
    f, b = QColor(fg_hex), QColor(bg_hex)
    mix = [round(fc * alpha + bc * (1 - alpha)) for fc, bc in ((f.red(), b.red()), (f.green(), b.green()),
                                                               (f.blue(), b.blue()))]
    return QColor(*mix)


def close(hex_a, color_b, tol=3):
    a = QColor(hex_a)
    return all(abs(x - y) <= tol for x, y in ((a.red(), color_b.red()), (a.green(), color_b.green()),
                                              (a.blue(), color_b.blue())))


@pytest.fixture(autouse=True)
def theme(qapp):
    qss.apply_theme(qapp)


# ------------------------------------------------------------------ peaks (no display)


def test_wav_peaks_mono_stereo_and_bad_files(tmp_path):
    write_wav(tmp_path / "a.wav", 1.0, loud_until_s=0.5)
    v = MA.wav_peaks(tmp_path / "a.wav")
    assert len(v) == mi.PEAKS_PER_SEC
    assert float(v[:95].min()) == pytest.approx(0.5, abs=0.02) and float(v[105:].max()) == 0
    write_wav(tmp_path / "b.wav", 0.5, rate=44_100, channels=2)
    v = MA.wav_peaks(tmp_path / "b.wav")
    assert len(v) == pytest.approx(100, abs=1) and float(v.max()) == pytest.approx(0.5, abs=0.02)
    (tmp_path / "bad.wav").write_bytes(b"not a wav")
    assert MA.wav_peaks(tmp_path / "bad.wav") is None and MA.wav_peaks(tmp_path / "none.wav") is None


def test_take_peaks_are_cached_and_follow_the_file(tmp_path):
    assets = MA.MediaAssets(lambda: tmp_path)
    take = F.T.Take(file="audio/abc.wav", duration_us=S)
    assert assets.take_peaks("abc", take) is None                 # no file yet
    write_wav(tmp_path / "audio" / "abc.wav", 1.0, amp=0.25)
    pk = assets.take_peaks("abc", take)
    assert pk.per_sec == mi.PEAKS_PER_SEC and float(pk.values.max()) == pytest.approx(0.25, abs=0.02)
    assert assets.take_peaks("abc", take) is pk
    write_wav(tmp_path / "audio" / "abc.wav", 1.0, amp=0.75)
    st = os.stat(tmp_path / "audio" / "abc.wav")
    os.utime(tmp_path / "audio" / "abc.wav", ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert float(assets.take_peaks("abc", take).values.max()) == pytest.approx(0.75, abs=0.02)
    assert assets.take_peaks(None, take) is None and assets.take_peaks("abc", None) is None
    assets.clear()
    assert assets._cache == {}


# ------------------------------------------------------------------ model (no display)


def test_model_carries_take_tempo_and_generating_progress():
    p = F.design_project(draft=8)
    m = model.build(p)
    v = {c.number: c for c in m.voice}
    assert v[1].take == p.timeline.voice.clips[0].take and v[1].tempo == 1.0
    assert v[1].audio_start_us == v[1].start_us and v[1].progress is None
    assert v[5].take is not None                           # stale: the old audio is drawn
    assert v[6].tempo > 1.0 and v[6].take is not None      # overflow: fit squeezed it to the max
    assert v[8].take is None and v[8].audio_start_us is None
    m = model.build(p, progress={"s_2": 0.4, "s_6": 1.7})
    v = {c.number: c for c in m.voice}
    assert (v[2].status, v[2].label, v[2].progress, v[2].take) == (model.GENERATING, "កំពុងផលិត 40%", 0.4, None)
    assert v[6].status == model.GENERATING and v[6].progress == 1.0 and v[6].tail_end_us is None
    assert m.overflow_count == 0


# ------------------------------------------------------------------ painting


def test_ready_waveform_bars_follow_the_take_and_tempo(qapp):
    # 4 s on the timeline at 100 px/s; the take is loud for its first second only
    item = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(tempo=1.0), peaks=peaks_of(4, 1))
    img = render(item)
    bars = item.wave_bars(item.boundingRect())
    xs = [x for x, _h in bars]
    assert xs and all((x - 0.5) % I.WAVE_PITCH == 0 for x in xs)
    assert max(xs) < 101 and min(xs) < 10
    wr = item.wave_rect()
    want = blend(ST["ready"]["wave"], ST["ready"]["bg"], I.WAVE_OPACITY)
    bar_x = int(xs[3])
    assert close(px(img, bar_x, wr.center().y()), want)
    assert px(img, bar_x + 2, wr.center().y()) == ST["ready"]["bg"]       # between the bars
    assert px(img, 200, wr.center().y()) == ST["ready"]["bg"]             # silent part
    # at tempo 2 the same second of audio covers half a second of timeline
    item2 = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(tempo=2.0), peaks=peaks_of(8, 1))
    render(item2)
    assert max(x for x, _h in item2.wave_bars(item2.boundingRect())) < 51
    # a trimmed take starts later in the audio: nothing loud is left
    item3 = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(trim_in_us=S), peaks=peaks_of(4, 1))
    render(item3)
    assert item3.wave_bars(item3.boundingRect()) == []


def test_stale_waveform_colour_and_none_for_draft(qapp):
    item = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(ss.STALE), peaks=peaks_of(4, 4))
    img = render(item)
    x = int(item.wave_bars(item.boundingRect())[5][0])
    assert close(px(img, x, item.wave_rect().center().y()),
                 blend(ST["stale"]["wave"], ST["stale"]["bg"], I.WAVE_OPACITY))
    draft = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(ss.DRAFT, audio_start_us=None), peaks=peaks_of(4, 4))
    render(draft)
    assert draft.wave_bars(draft.boundingRect()) == []


def test_generating_fills_with_the_progress(qapp):
    v = voice_view(model.GENERATING, label=model.generating_label(0.4), progress=0.4)
    item = I.VoiceClipItem(ROW_Y, ROW_H, v)
    img = render(item)
    y = item.rect().bottom() - 6
    want = blend("#3B82F6", ST["generating"]["bg"], 0.28)
    assert close(px(img, 80, y), want)                     # inside the first 40%
    assert px(img, 300, y) == ST["generating"]["bg"]
    assert px(img, 0, y) == ST["generating"]["border"]


def test_selection_border_and_trim_handles_on_every_kind(qapp):
    white = tokens.color("selection")
    voice = I.VoiceClipItem(ROW_Y, ROW_H, voice_view())
    img = render(voice, selected=True)
    y = voice.rect().center().y() + 10
    left, right = voice.handle_rects()
    assert left.width() == right.width() == I.SELECT_W + I.HANDLE_W
    assert {px(img, x, y) for x in range(1, 8)} == {white}
    assert {px(img, x, y) for x in range(392, 399)} == {white}
    assert px(img, 9, y) == ST["ready"]["bg"]
    assert px(img, 200, voice.rect().top() + 0.5) == white           # 2 px top border
    img = render(voice, selected=False)
    assert px(img, 3, y) == ST["ready"]["bg"]
    sub = I.SubClipItem(ROW_Y, ROW_H, model.SubView("t_1", "s_1", 0, 4 * S, "សួស្តី"))
    img = render(sub, selected=True)
    assert px(img, 4, sub.rect().center().y()) == white
    video = I.VideoClipItem(ROW_Y, ROW_H, model.VideoView("c_1", "m_1", 0, 4 * S, "Clip A · 00:00–00:04"))
    img = render(video, selected=True)
    assert px(img, 396, video.rect().center().y()) == white


def test_overflow_body_is_open_on_the_right_and_the_tail_marks_the_slot(qapp):
    body = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(model.OVERFLOW, end=3 * S, tail_end_us=4 * S))
    tail = I.OverflowTailItem(ROW_Y, ROW_H, body.data_)
    tail.span = (3 * S, 4 * S)
    tail.place(300, 400)
    tail.setZValue(1)
    img = render(body, 0, 300, extra=(tail,))
    y = body.rect().center().y() + 8
    assert px(img, 0, y) == ST["overflow"]["border"]
    assert px(img, 299, y) != ST["overflow"]["border"]                # no right border
    edge = {px(img, 300, yy) for yy in range(int(tail.rect().top()) + 2, int(tail.rect().bottom()) - 2)}
    assert ST["overflow"]["boundary"] in edge                         # dashed white boundary
    assert len(edge) > 1


def test_narrow_clips_draw_only_their_box(qapp):
    item = I.VoiceClipItem(ROW_Y, ROW_H, voice_view(), peaks=peaks_of(4, 4))
    img = render(item, 0, 10)
    assert item.wave_bars(item.boundingRect()) == []
    assert px(img, 5, item.rect().center().y() + 10) == ST["ready"]["bg"]


# ------------------------------------------------------------------ in the editor


def test_editor_draws_take_waveforms_selection_and_progress(qapp, qtbot, store, tmp_path):
    p = F.design_project(draft=8)
    w = make_window(qapp, qtbot, store, p)
    for h, take in w.doc.project.takes.items():
        write_wav(os.path.join(str(w.project_dir()), take.file), take.duration_us / S)
    lanes = w.timeline.lanes
    lanes.set_project(w.doc.project)
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    lanes.view.horizontalScrollBar().setValue(0)
    qapp.processEvents()
    voice = {i.data_.number: i for i in lanes.items_on("voice") if isinstance(i, I.VoiceClipItem)}
    assert voice[1].peaks is not None and voice[8].peaks is None
    assert voice[1].wave_bars(voice[1].boundingRect())
    # a click selects the clip: white handles at both ends
    r = voice[2].rect()
    qtbot.mouseClick(lanes.view.viewport(), Qt.MouseButton.LeftButton, pos=lanes.view.mapFromScene(r.center()))
    qapp.processEvents()
    assert voice_item(lanes, 2).selected_flag
    img = lanes.view.viewport().grab().toImage()
    edge = lanes.view.mapFromScene(QPointF(r.left() + 3, r.center().y()))
    assert QColor(img.pixel(edge.x(), edge.y())).name().upper() == tokens.color("selection")
    # the job queue reports progress: the clip turns blue with its percentage
    lanes.set_voice_progress({"s_3": 0.5})
    assert voice_item(lanes, 3).data_.status == model.GENERATING
    assert voice_item(lanes, 3).data_.label == "កំពុងផលិត 50%"
    assert voice_item(lanes, 2).selected_flag                         # selection survives the rebuild
    lanes.set_voice_progress(None)
    assert voice_item(lanes, 3).data_.status == ss.READY


def voice_item(lanes, number):
    return next(i for i in lanes.items_on("voice") if isinstance(i, I.VoiceClipItem) and i.data_.number == number)
