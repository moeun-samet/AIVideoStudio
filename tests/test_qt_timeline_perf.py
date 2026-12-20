"""P2-9 (B4): the timeline keeps pan and zoom inside a 60 fps frame with a one-hour source and
500 segments. Timings are measured by hand (PROJECT_STATE, P2-9); these tests pin down the
mechanisms so they do not regress: clips a few pixels wide are batched into one item, the
waveform only computes the columns on screen, and peak lookups only touch the peaks they need."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor, QImage  # noqa: E402

from src.core import takes  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import media_indexer as mi  # noqa: E402
from src.ui_qt.media_assets import Peaks, Sprite  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import scale  # noqa: E402
from src.ui_qt.timeline.view import TimelineArea  # noqa: E402

S = 1_000_000
HOUR = 3600 * S


def big_project(n_seg=500, n_video=100):
    p = T.new_project("bench")
    p.media.append(T.Media(id="m_1", path="/videos/hour.mp4", duration_us=HOUR,
                           video=T.VideoInfo(w=3456, h=2164, fps=[60, 1], codec="h264")))
    step = HOUR // n_video
    for i in range(n_video):
        p.timeline.video.clips.append(T.VideoClip(f"c_{i}", "m_1", i * step, (i + 1) * step, i * step))
    slot = HOUR // n_seg
    for i in range(n_seg):
        seg = T.Segment(id=f"s_{i}", text="សួស្តី", anchor=T.Anchor("m_1", i * slot))
        p.segments.append(seg)
        h = takes.spec_hash(takes.segment_spec(p, seg))
        p.takes[h] = T.Take(file=f"audio/{h}.wav", duration_us=int(slot * 0.8))
        p.timeline.voice.clips.append(T.VoiceClip(id=f"v_{i}", segment=seg.id, start_us=i * slot, take=h))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=seg.id, start_us=i * slot,
                                                   end_us=i * slot + int(slot * 0.9)))
    return T.check(p)


class Assets:
    """One-hour peaks and a sprite, as the indexer would make them."""

    def __init__(self):
        rng = np.random.default_rng(1)
        self.hour = Peaks(rng.random(3600 * mi.PEAKS_PER_SEC).astype(np.float16), mi.PEAKS_PER_SEC)
        img = QImage(1600, 3240, QImage.Format.Format_RGB32)
        img.fill(0x335577)
        self.strip = Sprite(img, 10 * S, 160, 90, 10, 360)
        self.take = Peaks(rng.random(6 * mi.PEAKS_PER_SEC).astype(np.float16), mi.PEAKS_PER_SEC)

    def sprite(self, _m):
        return self.strip

    def peaks(self, _m):
        return self.hour

    def take_peaks(self, _h, _t):
        return self.take


@pytest.fixture
def area(qapp, qtbot):
    qss.apply_theme(qapp)
    a = TimelineArea()
    a.assets = Assets()
    qtbot.addWidget(a)
    a.resize(1440, 316)
    a.show()
    qtbot.waitExposed(a)
    a.set_project(big_project())
    return a


def naive_column_peaks(values, per_sec, src0_us, us_per_px, columns):
    v = np.asarray(values, dtype=np.float32)
    out = np.zeros(columns, dtype=np.float32)
    for c in range(columns):
        lo = int((src0_us + c * us_per_px) * per_sec / 1_000_000)
        hi = int((src0_us + (c + 1) * us_per_px) * per_sec / 1_000_000)
        lo, hi = max(0, min(lo, len(v))), max(0, min(hi, len(v)))
        hi = min(max(hi, lo + 1), len(v))
        if lo < len(v):
            out[c] = v[lo:hi].max()
    return out


@pytest.mark.parametrize("src0,us_per_px,columns", [
    (0, 50_000, 40), (1_234_567, 3_000, 300), (59_000_000, 400_000, 20), (0, 1_000, 10)])
def test_column_peaks_matches_the_plain_reading(src0, us_per_px, columns):
    rng = np.random.default_rng(7)
    values = rng.random(60 * 200).astype(np.float16)
    got = I.column_peaks(values, 200, src0, us_per_px, columns)
    assert np.allclose(got, naive_column_peaks(values, 200, src0, us_per_px, columns))


def test_an_hour_fitted_draws_narrow_clips_in_one_batch(area):
    area.set_zoom(scale.fit_pps(HOUR, area.lanes_width()), 0)
    narrow = [it for it in area.clip_items if it.rect().width() < I.SOLID_W]
    assert len(narrow) >= 900                                  # sub and voice clips are ~3 px
    assert all(not it.isVisible() for it in narrow)
    assert area.narrow.count == len(narrow)
    assert len(area.narrow.batches) <= 6                       # a few colours, one draw call each
    # the batch paints in the clip colours
    sub = next(it for it in narrow if it.kind == "sub")
    img = area.view.viewport().grab().toImage()
    pt = area.view.mapFromScene(sub.rect().center())
    assert QColor(img.pixel(pt.x(), pt.y())).name().upper() in (
        tokens.color("sub.clip.bg").upper(), tokens.color("sub.clip.border").upper())


def test_a_selected_narrow_clip_draws_itself_with_its_border(area):
    area.set_zoom(scale.fit_pps(HOUR, area.lanes_width()), 0)
    before = area.narrow.count
    area.select_clip("voice", "v_10")
    it = next(i for i in area.clip_items if (i.kind, i.clip_key) == ("voice", "v_10"))
    assert it.isVisible() and area.narrow.count == before - 1
    area.select_clip("", "")
    assert not it.isVisible() and area.narrow.count == before


def test_zooming_in_brings_the_clips_back(area):
    area.set_zoom(scale.fit_pps(HOUR, area.lanes_width()), 0)
    area.set_zoom(scale.fit_pps(60 * S, area.lanes_width()), 0)
    assert area.narrow.count == 0
    assert all(it.isVisible() for it in area.clip_items)


def test_the_waveform_computes_only_the_columns_on_screen(area):
    area.set_zoom(scale.fit_pps(10 * S, area.lanes_width()), 0)    # the lane is ~500 000 px wide
    orig = next(it for it in area.clip_items if isinstance(it, I.OrigAudioItem))
    assert orig.rect().width() > 100_000
    lines = orig.wave_lines(orig.visible_rect(None))
    assert 0 < len(lines) <= area.view.viewport().width() + 8
    voice = next(it for it in area.clip_items if isinstance(it, I.VoiceClipItem) and it.isVisible())
    shown = voice.visible_rect(None)
    assert shown.width() <= area.view.viewport().width() + 8
