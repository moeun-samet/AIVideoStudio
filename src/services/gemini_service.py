import os
import sys
import time
import json
import re
import tempfile
import subprocess
import threading
from typing import Dict, Any, Optional, Callable
from google import genai
from google.genai import types

from src.utils.platform_utils import no_window_flags
from src.core.logger import app_logger
from src.core.exceptions import GeminiServiceError, ConfigurationError
from src.utils.script_utils import (
    SegmentStreamParser,
    build_khmer_purity_repair_prompt,
    build_khmer_script_prompts,
    find_foreign_script_chars,
    parse_timecode_sec,
    polish_script_data,
    polish_stream_segment,
    script_has_foreign_chars,
)

class GeminiVideoAnalyzer:
    """Service to upload video to Gemini, analyze content, and generate Khmer voiceover scripts."""

    def __init__(self, api_key: str, model_name: str = "gemini-3.5-flash"):
        if not api_key:
            raise ConfigurationError("Gemini API Key ត្រូវបានទាមទារ! សូមកំណត់ក្នុង Settings ជាមុនសិន។")
        self.api_key = api_key
        self.model_name = model_name
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=180000))

    def analyze_and_generate(
        self,
        video_path: str,
        user_goal: str,
        tone: str = "បង្រៀន / អប់រំ (Educational & Step-by-Step)",
        voice_gender: str = "neutral",
        speech_speed: float = 1.0,
        smart_prompt: bool = True,
        plan_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        progress_cb: Optional[Callable[[str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        segment_cb: Optional[Callable[[int, Dict[str, str]], None]] = None,
        stage_cb: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """Upload, analyze and write the script. With `segment_cb(index, segment)` the script
        streams (P3-1): each segment is reported as soon as it is complete, cleaned for
        zero-Thai Khmer like the final result; the returned data is still the full result of
        the unchanged pipeline (purity repair, polish), which the caller reconciles with what
        it was shown. A model that fails to stream falls back to the plain call. `stage_cb`
        reports "script" when the video is analysed and the script starts."""

        def notify(msg: str):
            app_logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        if cancel_check and cancel_check():
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

        from src.utils.ffmpeg_utils import probe_video, get_ffmpeg_binary, detect_hardware_encoder
        meta = probe_video(video_path)
        v_dur = float(meta.get("duration", 60.0))

        # Compress videos >3MB to crisp 540p proxy (using NVENC GPU if available) for rapid upload
        upload_path = video_path
        temp_proxy = None
        try:
            if os.path.getsize(video_path) > 3 * 1024 * 1024:
                notify("កំពុងបង្រួមទំហំវីដេអូបណ្ដោះអាសន្ន ដើម្បី Upload លឿន...")
                ffmpeg_bin = get_ffmpeg_binary()
                hw = detect_hardware_encoder()
                vcodec_args = (
                    ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "28"]
                    if hw.get("codec") == "h264_nvenc"
                    else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "27"]
                )
                fd, temp_proxy = tempfile.mkstemp(suffix=".mp4", prefix="gemini_fast_")
                os.close(fd)
                flags = no_window_flags()
                res = subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-i", video_path,
                        "-vf", "scale=-2:480", "-r", "1",
                        *vcodec_args,
                        "-an", temp_proxy
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    timeout=60
                )
                if (res.returncode != 0 or not os.path.exists(temp_proxy)) and hw.get("codec") == "h264_nvenc":
                    res = subprocess.run(
                        [
                            ffmpeg_bin, "-y", "-i", video_path,
                            "-vf", "scale=-2:480", "-r", "1",
                            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                            "-an", temp_proxy
                        ],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, timeout=60
                    )
                if res.returncode == 0 and os.path.exists(temp_proxy) and os.path.getsize(temp_proxy) > 1024:
                    if os.path.getsize(temp_proxy) < os.path.getsize(video_path):
                        upload_path = temp_proxy
        except Exception as comp_err:
            app_logger.debug(f"Fast proxy compression skipped: {comp_err}")

        notify(f"កំពុង Upload វីដេអូទៅកាន់ Gemini Cloud File API...")
        uploaded_file = None
        try:
            uploaded_file = self.client.files.upload(file=upload_path)
            notify(f"Upload បានជោគជ័យ (File ID: {uploaded_file.name})")

            if cancel_check and cancel_check():
                raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

            notify("កំពុងរង់ចាំ Gemini វិភាគ និងដំណើរការស៊ុមរូបភាពនៃវីដេអូ (Processing frames)...")
            # Fast polling (0.8s) with cancellation support
            poll_count = 0
            while uploaded_file.state.name == "PROCESSING":
                time.sleep(0.8)
                if cancel_check and cancel_check():
                    raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
                poll_count += 1
                uploaded_file = self.client.files.get(name=uploaded_file.name)
                if poll_count % 5 == 0:
                    notify("Gemini កំពុងបន្តដំណើរការវីដេអូ...")

            if uploaded_file.state.name == "FAILED":
                raise GeminiServiceError("ដំណើរការវីដេអូនៅ Gemini បរាជ័យ (Video processing failed).")

            if cancel_check and cancel_check():
                raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

            notify("វីដេអូរួចរាល់! កំពុងរៀបចំលំដាប់ Prompt និងសាច់រឿងតាមទម្រង់សំឡេង...")

            prompt_plan: Optional[Dict[str, Any]] = None
            if smart_prompt and user_goal.strip():
                from src.utils.prompt_planner import plan_smart_prompt
                prompt_plan = plan_smart_prompt(
                    raw_goal=user_goal,
                    video_duration_sec=v_dur,
                    tone=tone,
                    gemini_api_key=self.api_key,
                )
                if plan_cb and prompt_plan:
                    plan_cb(prompt_plan)

            system_instruction, prompt = build_khmer_script_prompts(
                user_goal=user_goal,
                video_duration_sec=v_dur,
                tone=tone,
                voice_gender=voice_gender,
                has_video=True,
                speech_speed=speech_speed,
                prompt_plan=prompt_plan,
            )

            # Use proven low-latency Flash models first (skip high-503 candidates unless needed)
            priority_models = [
                "gemini-2.5-flash",
                "gemini-2.0-flash",
                "gemini-2.5-flash-lite",
                "gemini-3.5-flash",
                self.model_name,
            ]
            candidate_gemini_models = []
            for pm in priority_models:
                if pm and pm not in candidate_gemini_models:
                    candidate_gemini_models.append(pm)

            data = None
            last_gem_err = None
            if stage_cb:
                stage_cb("script")

            def _stream_text(model_id: str, cfg) -> Optional[str]:
                """The response text, reporting each segment as it completes; None when
                the model does not stream (the caller makes the plain call)."""
                parser = SegmentStreamParser()
                prev_end, index = 0.0, 0
                try:
                    stream = self.client.models.generate_content_stream(
                        model=model_id, contents=[uploaded_file, prompt], config=cfg)
                    for chunk in stream:
                        if cancel_check and cancel_check():
                            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
                        for raw_seg in parser.feed(getattr(chunk, "text", None) or ""):
                            seg = polish_stream_segment(raw_seg, prev_end, v_dur, first=index == 0)
                            if seg is None:
                                continue
                            prev_end = parse_timecode_sec(seg["end"])
                            segment_cb(index, seg)
                            index += 1
                except InterruptedError:
                    raise
                except Exception as stream_err:
                    if index == 0:
                        app_logger.warning(f"Gemini streaming unavailable on {model_id}: {stream_err}")
                        return None
                    raise
                return parser.text

            def _try_generate(model_id: str) -> Optional[Dict[str, Any]]:
                nonlocal last_gem_err
                notify(f"Gemini កំពុងរៀបរៀង Script ជាមួយ Model: {model_id}...")
                streamed_text: Optional[str] = None
                try:
                    cfg = types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        temperature=0.72,
                        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
                        thinking_config=types.ThinkingConfig(thinking_budget=160),
                    )
                    if segment_cb is not None:
                        streamed_text = _stream_text(model_id, cfg)
                    response = None if streamed_text is not None else self.client.models.generate_content(
                        model=model_id,
                        contents=[uploaded_file, prompt],
                        config=cfg,
                    )
                except Exception as cfg_err:
                    # Fallback if a specific model rejects thinking_config or media_resolution
                    err_s = str(cfg_err).lower()
                    if any(k in err_s for k in ("thinking", "media_resolution", "invalid_argument")):
                        response = self.client.models.generate_content(
                            model=model_id,
                            contents=[uploaded_file, prompt],
                            config=types.GenerateContentConfig(
                                system_instruction=system_instruction,
                                response_mime_type="application/json",
                                temperature=0.72,
                            ),
                        )
                    else:
                        raise cfg_err

                notify("Gemini បានឆ្លើយតប និងបង្កើត Script រួចរាល់!")
                raw_text = (streamed_text if streamed_text is not None else response.text).strip()
                try:
                    parsed = json.loads(raw_text)
                except Exception:
                    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
                    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
                    parsed = json.loads(cleaned)

                # Layer 2 Khmer-purity auto-repair if any Thai/foreign glyphs slipped in
                if isinstance(parsed, dict) and script_has_foreign_chars(parsed):
                    bad_map: Dict[str, str] = {}
                    for k in ("title", "summary"):
                        if isinstance(parsed.get(k), str) and find_foreign_script_chars(parsed[k]):
                            bad_map[k] = parsed[k]
                    segs = parsed.get("segments") or []
                    for idx, seg in enumerate(segs):
                        if isinstance(seg, dict) and find_foreign_script_chars(seg.get("text", "")):
                            bad_map[f"seg_{idx}"] = str(seg.get("text", ""))
                    if bad_map:
                        app_logger.warning(f"Detected Thai/foreign script in {len(bad_map)} Gemini fields; running Khmer-purity repair...")
                        notify("កំពុងត្រួតពិនិត្យ និងកែអក្សរខ្មែរសុទ្ធ ១០០% (គ្មានអក្សរថៃ)...")
                        sys_r, usr_r = build_khmer_purity_repair_prompt(bad_map)
                        try:
                            rep_resp = self.client.models.generate_content(
                                model=model_id,
                                contents=[usr_r],
                                config=types.GenerateContentConfig(
                                    system_instruction=sys_r,
                                    response_mime_type="application/json",
                                    temperature=0.2,
                                ),
                            )
                            rt = (rep_resp.text or "").strip()
                            rt = re.sub(r"^```(?:json)?\s*", "", rt, flags=re.MULTILINE)
                            rt = re.sub(r"\s*```$", "", rt, flags=re.MULTILINE)
                            fixed = json.loads(rt)
                            if isinstance(fixed, dict):
                                for k in ("title", "summary"):
                                    if isinstance(fixed.get(k), str) and fixed[k].strip():
                                        parsed[k] = fixed[k].strip()
                                for idx, seg in enumerate(segs):
                                    fk = f"seg_{idx}"
                                    if isinstance(fixed.get(fk), str) and fixed[fk].strip():
                                        seg["text"] = fixed[fk].strip()
                        except Exception as rep_err:
                            app_logger.debug(f"Gemini Khmer-purity repair note: {rep_err}")

                out = polish_script_data(parsed, v_dur)
                if prompt_plan:
                    out["prompt_plan"] = prompt_plan
                return out

            for current_model in candidate_gemini_models:
                if cancel_check and cancel_check():
                    raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
                try:
                    data = _try_generate(current_model)
                    if data:
                        break
                except Exception as model_err:
                    app_logger.warning(f"Gemini model '{current_model}' failed: {model_err}. Trying fallback...")
                    last_gem_err = str(model_err)

            # Lazy fallback: only query models.list() if all fast priority models failed
            if not data:
                try:
                    for m in self.client.models.list():
                        if cancel_check and cancel_check():
                            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
                        clean_name = getattr(m, "name", "").replace("models/", "")
                        if clean_name and clean_name not in candidate_gemini_models and any(x in clean_name for x in ["flash", "pro"]):
                            if not any(x in clean_name for x in ["tts", "image", "audio", "banana"]):
                                try:
                                    data = _try_generate(clean_name)
                                    if data:
                                        break
                                except Exception as model_err:
                                    last_gem_err = str(model_err)
                except InterruptedError:
                    raise
                except Exception as d_err:
                    app_logger.debug(f"Dynamic Gemini model list note: {d_err}")

            # Non-blocking remote file cleanup so UI receives script immediately
            if uploaded_file:
                fname = uploaded_file.name
                def _bg_cleanup():
                    try:
                        self.client.files.delete(name=fname)
                    except Exception as e:
                        app_logger.debug(f"Cloud file delete note: {e}")
                threading.Thread(target=_bg_cleanup, daemon=True).start()

            if not data:
                raise GeminiServiceError(f"Gemini មិនអាចបង្កើត Script បានទេ: {last_gem_err}")

            return data

        except InterruptedError:
            try:
                if uploaded_file:
                    self.client.files.delete(name=uploaded_file.name)
            except Exception:
                pass
            raise
        except Exception as e:
            app_logger.error(f"Gemini Analysis Error: {e}", exc_info=True)
            raise GeminiServiceError(f"កំហុសក្នុងការហៅ Gemini API: {e}")
        finally:
            if temp_proxy and os.path.exists(temp_proxy):
                try:
                    os.remove(temp_proxy)
                except Exception:
                    pass
