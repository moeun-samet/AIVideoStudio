from pathlib import Path
from typing import Optional, Callable, List, Dict, Any

from src.core.config import config_manager
from src.core.constants import ASSETS_DIR
from src.core.exceptions import VideoProcessingError
from src.utils.ffmpeg_utils import get_ffmpeg_binary, probe_video, detect_hardware_encoder
from src.services.subtitle_renderer import legacy_ass, legacy_srt
from src.services.export_jobs import (  # noqa: F401 - encode_attempts is re-exported
    NarrationExportJob, NarrationExportSettings, default_runner, encode_attempts)


def generate_ass_file(
    segments: List[Dict[str, Any]],
    output_ass: str,
    font_size: int = 38,
    color_choice: str = "yellow",
    res_x: int = 1920,
    res_y: int = 1080,
    sub_position: str = "bottom",
    sub_box: bool = False,
    karaoke_highlight: bool = True,
) -> str:
    """ASS for the CTk Studio: Khmer-safe chunks, bottom/center/top position, optional box and
    spoken-word highlight. The writer lives in `subtitle_renderer.legacy_ass` (output unchanged)."""
    return legacy_ass(segments, output_ass, font_size=font_size, color_choice=color_choice,
                      res_x=res_x, res_y=res_y, sub_position=sub_position, sub_box=sub_box,
                      karaoke_highlight=karaoke_highlight)


def generate_srt_file(segments: List[Dict[str, Any]], output_srt: str) -> str:
    """SubRip with the same Khmer-safe cues as the burned-in ASS."""
    return legacy_srt(segments, output_srt)


class VideoAudioProcessor:
    """Handles hardware-accelerated video rendering, studio audio mastering, subtitle burning, and MP4 export."""

    def __init__(self):
        self.ffmpeg_bin = get_ffmpeg_binary()

    def _run_ffmpeg_with_progress(
        self,
        cmd: List[str],
        duration: float,
        percent_cb: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> tuple[int, str]:
        """Run FFmpeg with progress and cancel (`ffmpeg_runner`: process-tree kill)."""
        return default_runner(cmd, duration, percent_cb=percent_cb, cancel_check=cancel_check)

    def merge_narration(
        self,
        video_path: str,
        narration_audio_path: str,
        output_path: str,
        keep_original_audio: bool = True,
        bg_audio_volume: float = 0.15,
        narration_volume: float = 1.0,
        subtitles_ass_path: Optional[str] = None,
        video_quality: str = "original",
        aspect_ratio: str = "original",
        progress_cb: Optional[Callable[[str], None]] = None,
        percent_cb: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> str:
        """The CTk export: resolves the app settings and runs `export_jobs.NarrationExportJob`."""
        settings = NarrationExportSettings(
            video_path=video_path, narration_path=narration_audio_path, output_path=output_path,
            keep_original_audio=keep_original_audio, bg_volume=bg_audio_volume,
            narration_volume=narration_volume, ass_path=subtitles_ass_path, quality=video_quality,
            aspect=aspect_ratio, hw_accel=str(config_manager.get("hw_accel", "auto")),
            fonts_dir=str(ASSETS_DIR / "fonts"), ffmpeg=self.ffmpeg_bin)
        job = NarrationExportJob(
            settings, probe=lambda p: probe_video(p), detect_encoder=lambda: detect_hardware_encoder(),
            runner=self._run_ffmpeg_with_progress, notify=progress_cb, percent=percent_cb)
        return job.run(cancel_check)
