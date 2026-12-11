import os
import sys
import threading
import subprocess
from pathlib import Path
from typing import Optional, Callable, List, Dict, Any

from src.utils.platform_utils import no_window_flags
from src.core.logger import app_logger
from src.core.config import config_manager
from src.core.constants import ASSETS_DIR
from src.core.exceptions import VideoProcessingError
from src.utils.ffmpeg_utils import get_ffmpeg_binary, probe_video, detect_hardware_encoder

def _parse_tc_to_sec(tc_val) -> float:
    try:
        tc = str(tc_val).strip()
        parts = tc.split(":")
        if len(parts) == 2:
            return float(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        return float(tc)
    except Exception:
        return 0.0

def _format_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def _format_srt_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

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
    """
    Generate Advanced SubStation Alpha (.ass) with dynamic bite-sized chunking,
    position control (bottom/center/top), optional pill backdrop box,
    and active spoken-word color tracking.
    """
    color_map = {
        "white": "&H00FFFFFF&",
        "yellow": "&H0000FFFF&",
        "cyan": "&H00FFFF00&",
        "green": "&H0000FF00&",
    }
    c_highlight = color_map.get(color_choice.lower(), "&H0000FFFF&")
    if color_choice.lower() == "white":
        c_highlight = "&H0000FFFF&"

    c_base = "&H00FFFFFF&"      # upcoming text is clean white
    c_past = "&H70FFFFFF&"      # past spoken text is soft white

    pos_low = (sub_position or "bottom").lower()
    if "center" in pos_low or "កណ្ដាល" in pos_low:
        alignment, margin_v = 5, 20
    elif "top" in pos_low or "លើ" in pos_low:
        alignment, margin_v = 8, 65
    else:
        alignment, margin_v = 2, 58

    if sub_box:
        border_style, outline_val, shadow_val = 3, 6, 0
        back_color = "&H96090B12"
    else:
        border_style, outline_val, shadow_val = 1, 3.5, 2
        back_color = "&H90000000"

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,Kantumruy Pro,{font_size},{c_base},&H000000FF,&H00000000,{back_color},0,0,0,0,100,100,0,0,{border_style},{outline_val},{shadow_val},{alignment},36,36,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]

    import re

    _khmer_cluster_re = re.compile(
        r"[\u1780-\u17B3](?:\u17D2[\u1780-\u17A2])*[\u17B4-\u17D1\u17D3\u17DD]*|."
    )

    _khmer_word_hints = (
        "ដើម្បី", "បន្ទាប់មក", "ដំបូង", "ចូលទៅកាន់", "គេហទំព័រ", "ផ្លូវការ",
        "របស់", "សម្រាប់", "ជាមួយ", "នៅលើ", "នៅក្នុង", "ត្រង់", "ហើយ",
        "និង", "ដែល", "ព្រោះ", "ដោយសារ", "ប៉ុន្តែ", "ដូច្នេះ", "ឥឡូវនេះ",
        "អ្នកអាច", "យើង", "ពាក្យថា", "ប៊ូតុង", "កម្មវិធី", "វីដេអូ"
    )

    def _split_khmer_safe_pieces(txt: str, max_piece_len: int = 38) -> List[tuple]:
        tokens = [w.strip() for w in re.split(r'\s+', txt) if w.strip()]
        pieces = []
        for t_idx, tok in enumerate(tokens):
            is_last_tok = (t_idx == len(tokens) - 1)
            if len(tok) <= max_piece_len:
                pieces.append((tok, "" if is_last_tok else " "))
            else:
                # Split at known Khmer word boundaries first so words like 'ផ្លូវការ' are never cut in half
                marked = tok
                for hw in _khmer_word_hints:
                    marked = marked.replace(hw, f"\u200b{hw}")
                word_parts = [p for p in marked.split("\u200b") if p]

                sub_parts = []
                cur = ""
                for wp in word_parts:
                    if cur and len(cur) + len(wp) > max_piece_len:
                        sub_parts.append(cur)
                        cur = wp
                    else:
                        cur += wp
                if cur:
                    sub_parts.append(cur)

                # If any single part is still huge, split only at cluster boundaries
                final_parts = []
                for sp in sub_parts:
                    if len(sp) <= max_piece_len:
                        final_parts.append(sp)
                    else:
                        clusters = _khmer_cluster_re.findall(sp)
                        c_cur = ""
                        for cl in clusters:
                            if c_cur and len(c_cur) + len(cl) > max_piece_len:
                                final_parts.append(c_cur)
                                c_cur = cl
                            else:
                                c_cur += cl
                        if c_cur:
                            final_parts.append(c_cur)

                for s_idx, sp in enumerate(final_parts):
                    sep = ("" if is_last_tok else " ") if s_idx == len(final_parts) - 1 else ""
                    pieces.append((sp, sep))
        return pieces

    def _group_pieces(pieces: List[tuple]) -> List[List[tuple]]:
        chunks = []
        cur_chk = []
        cur_len = 0
        for piece, sep in pieces:
            cur_chk.append((piece, sep))
            cur_len += len(piece)
            if len(cur_chk) >= 3 or cur_len >= 34:
                chunks.append(cur_chk)
                cur_chk = []
                cur_len = 0
        if cur_chk:
            chunks.append(cur_chk)
        return chunks

    for seg in segments:
        raw_text = seg.get("text", "").strip()
        if not raw_text:
            continue
        start_s = _parse_tc_to_sec(seg.get("start", "00:00"))
        end_s = _parse_tc_to_sec(seg.get("end", "00:05"))
        total_dur = max(0.6, end_s - start_s)

        pieces = _split_khmer_safe_pieces(raw_text)
        if not pieces:
            continue

        chunks = _group_pieces(pieces)
        total_weight = sum(sum(max(1, len(p)) for p, _ in chk) for chk in chunks)
        c_start = start_s

        for chk in chunks:
            chk_weight = sum(max(1, len(p)) for p, _ in chk)
            chk_dur = max(0.4, total_dur * (chk_weight / max(1, total_weight)))
            c_end = min(end_s, c_start + chk_dur)

            if not karaoke_highlight:
                plain_text = "".join(
                    f"{w}{'' if j == len(chk) - 1 else sep}"
                    for j, (w, sep) in enumerate(chk)
                )
                lines.append(
                    f"Dialogue: 0,{_format_ass_time(c_start)},{_format_ass_time(c_end)},Default,,0,0,0,,{{\\c{c_highlight}}}{plain_text}"
                )
                c_start = c_end
                continue

            w_start = c_start
            w_total_weight = sum(max(1, len(p)) for p, _ in chk)

            for w_idx, (w, _) in enumerate(chk):
                w_frac = max(1, len(w)) / max(1, w_total_weight)
                w_dur = max(0.15, chk_dur * w_frac)
                w_end = min(c_end, w_start + w_dur)
                if w_idx == len(chk) - 1:
                    w_end = c_end

                parts = []
                for j, (other_w, sep) in enumerate(chk):
                    sep_out = "" if j == len(chk) - 1 else sep
                    if j < w_idx:
                        parts.append(f"{{\\c{c_past}}}{other_w}{sep_out}")
                    elif j == w_idx:
                        parts.append(f"{{\\c{c_highlight}\\b1}}{other_w}{{\\b0}}{sep_out}")
                    else:
                        parts.append(f"{{\\c{c_base}}}{other_w}{sep_out}")

                line_text = "".join(parts)
                lines.append(f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Default,,0,0,0,,{line_text}")
                w_start = w_end

            c_start = c_end

    out_p = Path(output_ass)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(lines), encoding="utf-8")
    return str(out_p.resolve())

def generate_srt_file(segments: List[Dict[str, Any]], output_srt: str) -> str:
    """Generate SubRip Subtitle (.srt) file with Khmer-safe chunking."""
    lines = []
    idx = 1
    import re
    _khmer_cluster_re = re.compile(
        r"[\u1780-\u17B3](?:\u17D2[\u1780-\u17A2])*[\u17B4-\u17D1\u17D3\u17DD]*|."
    )

    for seg in segments:
        raw_text = seg.get("text", "").strip()
        if not raw_text:
            continue
        start_s = _parse_tc_to_sec(seg.get("start", "00:00"))
        end_s = _parse_tc_to_sec(seg.get("end", "00:05"))
        total_dur = max(0.6, end_s - start_s)

        tokens = [w.strip() for w in re.split(r'\s+', raw_text) if w.strip()]
        if not tokens:
            continue

        pieces = []
        for t_idx, tok in enumerate(tokens):
            is_last_tok = (t_idx == len(tokens) - 1)
            if len(tok) <= 18:
                pieces.append((tok, "" if is_last_tok else " "))
            else:
                clusters = _khmer_cluster_re.findall(tok)
                cur = ""
                sub_parts = []
                for cl in clusters:
                    if cur and len(cur) + len(cl) > 14:
                        sub_parts.append(cur)
                        cur = cl
                    else:
                        cur += cl
                if cur:
                    sub_parts.append(cur)
                for s_idx, sp in enumerate(sub_parts):
                    sep = ("" if is_last_tok else " ") if s_idx == len(sub_parts) - 1 else ""
                    pieces.append((sp, sep))

        chunks = []
        cur_chk = []
        cur_len = 0
        for piece, sep in pieces:
            cur_chk.append((piece, sep))
            cur_len += len(piece)
            if len(cur_chk) >= 3 or cur_len >= 18:
                chunks.append(cur_chk)
                cur_chk = []
                cur_len = 0
        if cur_chk:
            chunks.append(cur_chk)

        total_weight = sum(sum(max(1, len(p)) for p, _ in chk) for chk in chunks)
        c_start = start_s

        for chk in chunks:
            chk_weight = sum(max(1, len(p)) for p, _ in chk)
            chk_dur = max(0.4, total_dur * (chk_weight / max(1, total_weight)))
            c_end = min(end_s, c_start + chk_dur)

            chk_text = "".join(
                f"{p}{'' if j == len(chk) - 1 else sep}"
                for j, (p, sep) in enumerate(chk)
            )
            lines.append(str(idx))
            lines.append(f"{_format_srt_time(c_start)} --> {_format_srt_time(c_end)}")
            lines.append(chk_text)
            lines.append("")
            idx += 1
            c_start = c_end

    out_p = Path(output_srt)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(lines), encoding="utf-8")
    return str(out_p.resolve())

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
        flags = no_window_flags()
        # Inject real-time progress reporting to stdout without polluting stderr errors
        full_cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
        proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            bufsize=1,
            creationflags=flags,
        )
        # Continuously drain stderr in a background thread to prevent OS pipe buffer deadlock
        stderr_lines: List[str] = []

        def _drain_stderr():
            try:
                assert proc.stderr is not None
                for eline in proc.stderr:
                    stderr_lines.append(eline)
                    if len(stderr_lines) > 80:
                        stderr_lines.pop(0)
            except Exception:
                pass

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_err.start()

        last_reported = -1
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if cancel_check and cancel_check():
                    proc.kill()
                    raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
                line = raw_line.strip()
                if line.startswith("out_time_ms=") and duration > 0.2 and percent_cb:
                    try:
                        ms = int(line.split("=", 1)[1]) / 1_000_000.0
                        frac = max(0.0, min(1.0, ms / duration))
                        pct_int = int(frac * 100)
                        if pct_int >= last_reported + 5 or pct_int >= 99:
                            last_reported = pct_int
                            percent_cb(frac, f"FFmpeg កំពុងផ្គុំវីដេអូ {pct_int}%...")
                    except Exception:
                        pass
            rc = proc.wait()
            t_err.join(timeout=2.0)
            return rc, "".join(stderr_lines)
        except InterruptedError:
            try:
                proc.kill()
            except Exception:
                pass
            raise
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            raise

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
        
        def notify(msg: str):
            app_logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        if not os.path.exists(video_path):
            raise VideoProcessingError(f"រកមិនឃើញឯកសារវីដេអូដើម: {video_path}")
        if not os.path.exists(narration_audio_path):
            raise VideoProcessingError(f"រកមិនឃើញឯកសារសំឡេងអត្ថាធិប្បាយ: {narration_audio_path}")

        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)

        probe_info = probe_video(video_path)
        has_audio = probe_info.get("has_audio", False)
        duration = probe_info.get("duration", 0.0)

        notify(f"វីដេអូដើម: រយៈពេល {duration:.1f}s | សំឡេងដើម: {'មាន' if has_audio else 'គ្មាន'}")

        # Build video filter graph: Aspect Ratio Blur-Fill (optional) -> Quality Scale -> ASS Subtitles
        filter_complex_parts = []
        aspect_low = (aspect_ratio or "original").lower()
        cur_v = "0:v"

        if "9:16" in aspect_low or "tiktok" in aspect_low or "vertical" in aspect_low:
            notify("កំពុងបម្លែងទម្រង់ TikTok / Reels (9:16 Vertical Blur-Fill)...")
            filter_complex_parts.append(
                "[0:v]split=2[vmain][vbg];"
                "[vbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=22:2[vbgb];"
                "[vmain]scale=1080:1920:force_original_aspect_ratio=decrease[vfg];"
                "[vbgb][vfg]overlay=(W-w)/2:(H-h)/2[vasp]"
            )
            cur_v = "[vasp]"
        elif "16:9" in aspect_low or "youtube" in aspect_low:
            filter_complex_parts.append(
                "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2[vasp]"
            )
            cur_v = "[vasp]"

        post_vf = []
        if cur_v == "0:v":
            if video_quality == "1080p":
                post_vf.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")
                notify("កែសម្រួលទំហំវីដេអូទៅ 1080p Full HD...")
            elif video_quality == "720p":
                post_vf.append("scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2")
                notify("កែសម្រួលទំហំវីដេអូទៅ 720p HD...")

        if subtitles_ass_path and os.path.exists(subtitles_ass_path):
            ass_esc = str(Path(subtitles_ass_path).resolve()).replace('\\', '/').replace(':', '\\:')
            font_dir = str((ASSETS_DIR / "fonts").resolve()).replace('\\', '/').replace(':', '\\:')
            post_vf.append(f"ass='{ass_esc}':fontsdir='{font_dir}':shaping=complex")
            notify("បានភ្ជាប់ Subtitle អក្សរខ្មែរ (Kantumruy Pro + Complex Shaping)...")

        if post_vf:
            src_tag = cur_v if cur_v.startswith("[") else f"[{cur_v}]"
            filter_complex_parts.append(f"{src_tag}{','.join(post_vf)}[vout]")
            v_map = "[vout]"
            needs_reencode = True
        elif cur_v != "0:v":
            v_map = cur_v
            needs_reencode = True
        else:
            v_map = "0:v"
            needs_reencode = False

        # Audio Mastering Graph (studio voice clarity + automatic sidechain ducking)
        has_bg = has_audio and keep_original_audio and bg_audio_volume > 0.01
        narr_chain = f"[1:a]highpass=f=80,volume={narration_volume:.2f},acompressor=threshold=-16dB:ratio=2.2:attack=10:release=140:makeup=1.4,alimiter=limit=0.95"

        def _build_cmd(v_codec_args: List[str], use_sidechain: bool = True) -> List[str]:
            parts = list(filter_complex_parts)
            if has_bg:
                if use_sidechain:
                    parts.append(f"{narr_chain},asplit=2[narr_mix][narr_sc]")
                    parts.append(f"[0:a]volume={bg_audio_volume:.2f}[bg_vol]")
                    parts.append("[bg_vol][narr_sc]sidechaincompress=threshold=0.025:ratio=4.5:attack=40:release=260[bg_duck]")
                    parts.append("[bg_duck][narr_mix]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]")
                else:
                    parts.append(f"[0:a]volume={bg_audio_volume:.2f}[bg]")
                    parts.append(f"{narr_chain}[narr]")
                    parts.append("[bg][narr]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]")
            else:
                parts.append(f"{narr_chain}[aout]")

            c = [self.ffmpeg_bin, "-y", "-i", video_path, "-i", narration_audio_path]
            c.extend(["-filter_complex", ";".join(parts)])
            c.extend(["-map", v_map, "-map", "[aout]"])
            c.extend(v_codec_args)
            c.extend(["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out_file)])
            return c

        if has_bg:
            notify(f"កំពុងបន្ថយសំឡេងដើមស្វ័យប្រវត្តិ (Sidechain {int(bg_audio_volume*100)}%) & Studio Audio Mastering...")
        else:
            notify(f"កំពុងកែលម្អគុណភាពសំឡេងអត្ថាធិប្បាយ Studio ({int(narration_volume*100)}%)...")

        if needs_reencode:
            use_hw = str(config_manager.get("hw_accel", "auto")).lower() != "cpu"
            hw = detect_hardware_encoder() if use_hw else {
                "codec": "libx264", "label": "CPU (libx264)",
                "extra_args": ["-preset", "veryfast", "-crf", "21", "-threads", "0"], "is_hw": False
            }
            v_codec_primary = ["-c:v", hw["codec"], *hw["extra_args"], "-pix_fmt", "yuv420p"]
            v_codec_cpu = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-threads", "0"]
            notify(f"FFmpeg កំពុង Render វីដេអូតាមរយៈ {hw['label']}...")
        else:
            v_codec_primary = ["-c:v", "copy"]
            v_codec_cpu = v_codec_primary
            notify("FFmpeg កំពុង Muxing វីដេអូរហ័ស (Direct Copy Stream)...")

        try:
            rc, err_txt = self._run_ffmpeg_with_progress(
                _build_cmd(v_codec_primary, use_sidechain=True),
                duration, percent_cb=percent_cb, cancel_check=cancel_check
            )
            if rc != 0 and has_bg:
                app_logger.warning("Retrying audio mix without sidechaincompress...")
                rc, err_txt = self._run_ffmpeg_with_progress(
                    _build_cmd(v_codec_primary, use_sidechain=False),
                    duration, percent_cb=percent_cb, cancel_check=cancel_check
                )
            if rc != 0 and needs_reencode and hw.get("is_hw"):
                app_logger.warning(f"Hardware encoder {hw['codec']} failed; falling back to CPU libx264...")
                notify("កំពុងប្តូរទៅ CPU libx264 Encoder...")
                rc, err_txt = self._run_ffmpeg_with_progress(
                    _build_cmd(v_codec_cpu, use_sidechain=False),
                    duration, percent_cb=percent_cb, cancel_check=cancel_check
                )

            if rc != 0:
                app_logger.error(f"FFmpeg error: {err_txt}")
                raise VideoProcessingError(f"FFmpeg បញ្ចូលសំឡេង និងវីដេអូបរាជ័យ:\n{err_txt[-400:]}")

            notify("ផ្គុំសំឡេង, វីដេអូ និង Subtitle ខ្មែរសម្រេចជោគជ័យ ១០០%!")
            return str(out_file.resolve())

        except InterruptedError:
            raise
        except Exception as e:
            app_logger.error(f"Execution error in VideoAudioProcessor: {e}", exc_info=True)
            raise VideoProcessingError(f"ដំណើរការ FFmpeg បរាជ័យ: {e}")
