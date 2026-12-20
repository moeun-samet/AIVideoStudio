"""T-S5: the subtitle a user sees in the preview is the subtitle the export burns in.

For every preset the same project ASS is rendered twice:

* by libmpv, through PlayerController.configure_subtitles / set_subtitles (the preview path),
  grabbed with ``screenshot-to-file ... subtitles``;
* by FFmpeg's ``ass`` filter with the export fonts dir and complex shaping (the export path,
  see services/export_jobs.py).

Over the subtitle's bounding box (padded) the two frames must reach SSIM >= 0.98. Scoring only
that box keeps a missing subtitle from passing on the strength of an identical background; the
flat grey source keeps decoder colour conversion and noise out of the score.
"""
import re
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from src.core import subtitle_style as sst  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services.export_jobs import _ffmpeg_path  # noqa: E402
from src.services import subtitle_renderer as sr  # noqa: E402
from src.ui_qt.editor_window import _prepare_export_fonts_dir  # noqa: E402
from src.ui_qt.player.controller import PlayerController  # noqa: E402
from src.utils import libmpv  # noqa: E402
from tests.media import ffmpeg_binary  # noqa: E402

S = 1_000_000
W, H = 1280, 720
GREY = "0x3A3F4A"
AT_S = 1.0  # mid-cue, so the karaoke highlight has moved onto the text
TEXT = "សួស្តីអ្នកទាំងអស់គ្នា ថ្ងៃនេះយើងរៀន"
MIN_SSIM = 0.98
PAD = 12
MAX_COLOUR_DRIFT = 6.0  # per RGB channel, averaged over the subtitle box

needs_libmpv = pytest.mark.skipif(libmpv.find_libmpv() is None, reason="libmpv not built (packaging/thirdparty)")


def _ffmpeg(argv):
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _ssim_tool() -> str:
    import imageio_ffmpeg  # the full build: has the ssim filter on every platform
    return imageio_ffmpeg.get_ffmpeg_exe()


def _project(preset: str) -> T.Project:
    p = T.new_project("wysiwyg")
    p.settings["canvas"] = {"aspect": "original", "w": W, "h": H}
    p.segments.append(T.Segment(id="s_1", text=TEXT))
    p.timeline.sub.clips.append(T.SubtitleClip(id="t_1", segment="s_1", start_us=0, end_us=2 * S))
    return T.set_subtitle_style(p, preset=preset)


@pytest.fixture(scope="module")
def grey_clip(tmp_path_factory):
    out = tmp_path_factory.mktemp("wysiwyg") / "grey.mp4"
    res = _ffmpeg([ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi",
                   "-i", f"color=c={GREY}:size={W}x{H}:rate=30:d=2", "-pix_fmt", "yuv420p", str(out)])
    if res.returncode != 0:
        pytest.skip(f"cannot build the grey clip: {res.stderr.strip()[-200:]}")
    return out


@pytest.fixture(scope="module")
def fonts_dir(tmp_path_factory):
    return _prepare_export_fonts_dir(tmp_path_factory.mktemp("export_fonts"))


def _export_frame(ass: Path, clip: Path, fonts: str, out: Path) -> None:
    # -ss after -i keeps source timestamps, so the ass filter sees t = AT_S like mpv does.
    res = _ffmpeg([ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(clip),
                   "-ss", f"{AT_S:g}", "-vf",
                   f"ass='{_ffmpeg_path(str(ass))}':fontsdir='{_ffmpeg_path(fonts)}':shaping=complex",  # as export_jobs
                   "-frames:v", "1", str(out)])
    if res.returncode != 0 and "No such filter" in res.stderr:
        pytest.skip("this FFmpeg has no ass filter")
    assert res.returncode == 0, res.stderr[-400:]


def _ink_box(path: Path):
    """Bounding box of the pixels that are not the grey background, or None."""
    import numpy as np
    from PIL import Image
    px = np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)
    bg = np.array([int(GREY[2:4], 16), int(GREY[4:6], 16), int(GREY[6:8], 16)], dtype=np.int16)
    ys, xs = np.nonzero(np.abs(px - bg).max(axis=2) > 24)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _preview_frame(qtbot, ass: Path, clip: Path, fonts: str, out: Path) -> None:
    from src.ui_qt.player.controller import create_mpv
    ctl = PlayerController(create_mpv(vo="null", ao="null"))
    try:
        ctl.configure_subtitles(fonts)
        ctl.set_source(str(clip))
        qtbot.waitUntil(lambda: ctl._file_ready, timeout=5000)
        ctl.set_subtitles(str(ass))
        ctl.seek(int(AT_S * S))
        qtbot.waitUntil(lambda: bool(ctl.mpv.sub_text), timeout=3000)
        qtbot.waitUntil(lambda: abs((ctl.mpv.time_pos or 0) - AT_S) < 0.02, timeout=3000)
        # With vo=null the paused frame can be grabbed before libass has drawn onto it; take
        # it again until the subtitle is there. One that never shows still fails the test.
        deadline = time.monotonic() + 3
        while True:
            ctl.mpv.command("screenshot-to-file", str(out), "subtitles")
            if _ink_box(out) is not None or time.monotonic() > deadline:
                break
            qtbot.wait(50)
    finally:
        ctl.shutdown()


def _padded(box):
    return max(0, box[0] - PAD), max(0, box[1] - PAD), min(W, box[2] + PAD), min(H, box[3] + PAD)


def _mean_rgb(path: Path, box):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB").crop(_padded(box)), dtype=float).reshape(-1, 3).mean(axis=0)


def _ssim(a: Path, b: Path, box) -> float:
    """Luma SSIM of a and b inside box (x0, y0, x1, y1), padded by PAD. Luma, because the export
    blends onto a 4:2:0 frame and so softens colour edges that the RGB screenshot keeps sharp;
    colour is checked separately, on the box average."""
    x0, y0, x1, y1 = _padded(box)
    crop = f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0},format=gray"
    res = _ffmpeg([_ssim_tool(), "-hide_banner", "-nostdin", "-i", str(a), "-i", str(b),
                   "-lavfi", f"[0:v]{crop}[a];[1:v]{crop}[b];[a][b]ssim", "-f", "null", "-"])
    found = re.findall(r"All:([0-9.]+)", res.stderr)
    assert found, res.stderr[-400:]
    return float(found[-1])


@needs_libmpv
@pytest.mark.media
@pytest.mark.parametrize("preset", sst.PRESET_ORDER)
def test_preview_frame_matches_export_frame(qapp, qtbot, grey_clip, fonts_dir, tmp_path, preset):
    ass = tmp_path / f"{preset}.ass"
    ass.write_text("\n".join(sr.ass_lines(_project(preset))), encoding="utf-8")
    exported, previewed = tmp_path / "export.png", tmp_path / "preview.png"
    _export_frame(ass, grey_clip, fonts_dir, exported)
    _preview_frame(qtbot, ass, grey_clip, fonts_dir, previewed)
    box = _ink_box(exported)
    assert box is not None, "the export frame shows no subtitle"
    assert _ink_box(previewed) is not None, "the preview frame shows no subtitle"
    score = _ssim(previewed, exported, box)
    assert score >= MIN_SSIM, f"{preset}: SSIM {score:.4f} < {MIN_SSIM}"
    drift = abs(_mean_rgb(previewed, box) - _mean_rgb(exported, box)).max()
    assert drift <= MAX_COLOUR_DRIFT, f"{preset}: average colour differs by {drift:.1f}"


@pytest.mark.media
def test_a_frame_without_the_subtitle_fails_the_threshold(grey_clip, fonts_dir, tmp_path):
    """Guards against a vacuous pass: if either renderer dropped the subtitle, T-S5 fails."""
    ass = tmp_path / "box_pill.ass"
    ass.write_text("\n".join(sr.ass_lines(_project("box_pill"))), encoding="utf-8")
    with_sub, without = tmp_path / "with.png", tmp_path / "without.png"
    _export_frame(ass, grey_clip, fonts_dir, with_sub)
    res = _ffmpeg([ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(grey_clip),
                   "-ss", f"{AT_S:g}", "-frames:v", "1", str(without)])
    assert res.returncode == 0, res.stderr[-400:]
    assert _ink_box(without) is None
    assert _ssim(with_sub, without, _ink_box(with_sub)) < 0.5
