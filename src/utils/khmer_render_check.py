"""
A one-line Khmer subtitle rendered by an FFmpeg program with libass (plan 8.3): the check that
the FFmpeg we ship shapes and draws Khmer. Standard library only, so the native build gate
(packaging/thirdparty/check_native.py) runs it without the app's dependencies; the smoke test
uses it through src.utils.ffmpeg_utils.
"""
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict

KHMER_CHECK_TEXT = "ស្ត្រី ក្រុមហ៊ុន"
KHMER_CHECK_FONT = "Hanuman-Regular.ttf"
_CHECK_W, _CHECK_H = 320, 180


def khmer_subtitle_check(ffmpeg: str, fonts_dir, timeout: float = 60.0) -> Dict[str, Any]:
    """Render one Khmer ASS line (coeng stacks, a vowel above) over a black lavfi frame with
    libass, as export does (plan 8.3). Returns {"lit": pixels drawn, "error": text or ""}.
    Runs in a temp dir with relative names, so no path needs filter escaping."""
    out: Dict[str, Any] = {"lit": 0, "error": ""}
    font = Path(fonts_dir) / KHMER_CHECK_FONT
    if not font.is_file():
        out["error"] = f"font missing: {font}"
        return out
    ass = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BorderStyle, "
           "Outline, Alignment, MarginV\nStyle: Default,Hanuman,40,&H00FFFFFF,&H00000000,1,0,5,0\n\n"
           "[Events]\nFormat: Layer, Start, End, Style, Text\n"
           "Dialogue: 0,0:00:00.00,0:00:05.00,Default,%s\n") % (_CHECK_W, _CHECK_H, KHMER_CHECK_TEXT)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy2(font, Path(tmp) / KHMER_CHECK_FONT)
        Path(tmp, "check.ass").write_text(ass, encoding="utf-8")
        argv = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-f", "lavfi",
                "-i", f"color=c=black:s={_CHECK_W}x{_CHECK_H}:d=1", "-vf", "ass=check.ass:fontsdir=.",
                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        try:
            res = subprocess.run(argv, cwd=tmp, capture_output=True, timeout=timeout,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            out["error"] = f"ffmpeg did not run: {e}"
            return out
    if res.returncode != 0 or len(res.stdout) != _CHECK_W * _CHECK_H:
        out["error"] = (res.stderr or b"").decode("utf-8", "replace").strip()[-300:] or f"rc={res.returncode}"
        return out
    out["lit"] = sum(1 for b in res.stdout if b > 128)
    return out
