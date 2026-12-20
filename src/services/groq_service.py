import json
import os
import re
import subprocess
import sys
import tempfile
import requests
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable
from src.core.logger import app_logger
from src.core.exceptions import GeminiServiceError
from src.utils.script_utils import (
    build_khmer_purity_repair_prompt,
    build_khmer_script_prompts,
    find_foreign_script_chars,
    format_sec_timecode,
    polish_script_data,
    script_has_foreign_chars,
)


def _ocr_images_windows(image_paths: List[str]) -> List[str]:
    """Run Windows 10/11 built-in WinRT OCR over a list of keyframe images in a single
    fast PowerShell process (~1.5s for 6-8 frames, zero external packages)."""
    if sys.platform != "win32" or not image_paths:
        return []
    import base64
    from src.utils.platform_utils import no_window_flags
    paths_json = json.dumps([os.path.abspath(p) for p in image_paths], ensure_ascii=False)
    ps_script = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
        "$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]\n"
        "$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]\n"
        "$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]\n"
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
        "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]\n"
        "function Await($WinRtTask, $ResultType) {\n"
        "  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)\n"
        "  $netTask = $asTask.Invoke($null, @($WinRtTask))\n"
        "  $netTask.Wait(-1) | Out-Null\n"
        "  $netTask.Result\n"
        "}\n"
        "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()\n"
        "if ($null -eq $engine) { Write-Output '[]'; exit 0 }\n"
        f"$files = @'\n{paths_json}\n'@ | ConvertFrom-Json\n"
        "$out = @()\n"
        "foreach ($fp in $files) {\n"
        "  try {\n"
        "    $f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($fp)) ([Windows.Storage.StorageFile])\n"
        "    $s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])\n"
        "    $d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])\n"
        "    $b = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])\n"
        "    $r = Await ($engine.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])\n"
        "    $out += [string]$r.Text\n"
        "    $s.Dispose()\n"
        "  } catch { $out += '' }\n"
        "}\n"
        "ConvertTo-Json -InputObject $out -Compress\n"
    )
    encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=no_window_flags(),
            timeout=25,
        )
        raw = (res.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, str):
            return [parsed]
        if isinstance(parsed, list):
            return [str(x or "") for x in parsed]
    except Exception as exc:
        app_logger.debug(f"Windows OCR skipped: {exc}")
    return []


_BROWSER_NOISE_PHRASES = (
    "Ask Google or type URL",
    "Customize Chrome",
    "All Bookmarks",
    "Ask Gemini",
    "New Tab",
    "Do more with AI Mode",
    "DO more With Al Ode",
    "AI Mode",
    "Al Mode",
    "A1 Mode",
    "Create, summarize, plan",
    "Reimagine, illustrate, edit",
    "Collapse menu",
    "Ctrl+K",
    "ctrlK",
)
_BROWSER_NOISE_TOKENS = {
    "gmail", "gmai", "images", "linages", "maps", "news", "translate", "bookmarks",
    "chrome", "shortcut", "customize",
}


def _clean_ocr_text(raw: str, max_chars: int = 240) -> str:
    """Keep readable Latin/Khmer UI & page labels while discarding browser chrome noise and garbled OCR."""
    if not raw:
        return ""
    text = str(raw)
    for phrase in _BROWSER_NOISE_PHRASES:
        text = re.sub(re.escape(phrase), " ", text, flags=re.IGNORECASE)
    tokens = []
    for tok in re.split(r"\s+", text.strip()):
        if len(tok) < 2:
            continue
        if tok.lower().strip(".,:;!?()[]") in _BROWSER_NOISE_TOKENS:
            continue
        # Keep ASCII alphanumeric / URL / Khmer tokens; skip high-garbage symbol runs
        good = sum(1 for ch in tok if ch.isascii() and (ch.isalnum() or ch in ".-_/:@+") or ("\u1780" <= ch <= "\u17ff"))
        if good / max(1, len(tok)) >= 0.72:
            tokens.append(tok)
    joined = " ".join(tokens)
    return joined[:max_chars]


def _ocr_similarity(a: str, b: str) -> float:
    """Token Jaccard similarity between two cleaned OCR snapshots to detect static screens."""
    sa = {w.lower() for w in re.findall(r"[A-Za-z0-9\u1780-\u17ff]{2,}", a or "")}
    sb = {w.lower() for w in re.findall(r"[A-Za-z0-9\u1780-\u17ff]{2,}", b or "")}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def extract_video_visual_context(
    video_path: str,
    duration_sec: float,
    groq_api_key: str = "",
    progress_cb: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> str:
    """Extract a timestamped storyboard of what ACTUALLY appears on screen (Windows Native OCR
    on 6-8 evenly spaced keyframes) + optional spoken transcript via Groq Whisper so Groq AI
    writes a script tightly grounded in the real video content rather than guessing."""
    if not video_path or not os.path.isfile(video_path):
        return ""
    if cancel_check and cancel_check():
        raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

    from src.utils.ffmpeg_utils import get_ffmpeg_binary, probe_video
    from src.utils.platform_utils import no_window_flags

    ff = get_ffmpeg_binary()
    flags = no_window_flags()
    dur = max(2.0, float(duration_sec or 30.0))
    n_frames = max(6, min(10, int(round(dur / 5.5)) + 1))

    if progress_cb:
        progress_cb(f"កំពុងអានរូបភាព និងអក្សរលើអេក្រង់វីដេអូ ({n_frames} ឈុត)...")

    lines: List[str] = []
    fname = os.path.basename(video_path)
    lines.append(f"Video file name: {fname} (total length: {format_sec_timecode(dur)})")

    with tempfile.TemporaryDirectory(prefix="aivs_ocr_") as tdir:
        frame_files: List[str] = []
        timestamps: List[float] = []
        # Extract keyframes fast using input seeking (-ss before -i)
        for i in range(n_frames):
            if cancel_check and cancel_check():
                raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
            ts = min(max(0.2, dur - 0.3), (dur * i) / float(n_frames) + 0.3)
            out_img = os.path.join(tdir, f"kf_{i:02d}.png")
            r = subprocess.run(
                [ff, "-y", "-ss", f"{ts:.2f}", "-i", video_path, "-vf", "scale=1280:-2", "-frames:v", "1", out_img],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                timeout=12,
            )
            if r.returncode == 0 and os.path.isfile(out_img):
                frame_files.append(out_img)
                timestamps.append(ts)

        if frame_files:
            ocr_texts = _ocr_images_windows(frame_files)
            # Group consecutive identical/near-identical screens so long static windows are
            # explicitly surfaced as DEDICATED EXPLANATION WINDOWS instead of dead pauses!
            groups: List[Dict[str, Any]] = []
            for ts, raw_txt in zip(timestamps, ocr_texts):
                cleaned = _clean_ocr_text(raw_txt, max_chars=240)
                if not cleaned:
                    continue
                if groups and (cleaned == groups[-1]["text"] or _ocr_similarity(cleaned, groups[-1]["text"]) >= 0.55):
                    groups[-1]["end"] = ts
                    groups[-1]["count"] += 1
                else:
                    groups.append({"start": ts, "end": ts, "text": cleaned, "count": 1})

            for idx, grp in enumerate(groups):
                s_tc = format_sec_timecode(grp["start"])
                next_s = groups[idx + 1]["start"] if idx + 1 < len(groups) else dur
                span_s = max(1.0, next_s - grp["start"])
                e_tc = format_sec_timecode(next_s)
                if grp["count"] >= 2 or span_s >= 10.0:
                    lines.append(
                        f"[{s_tc} -> {e_tc}] ({int(round(span_s))}s DEDICATED EXPLANATION WINDOW on this screen — "
                        f"creator intentionally paused here so you have {int(round(span_s))} full seconds to thoroughly "
                        f"explain ALL points in User Goal without stopping): {grp['text']}"
                    )
                else:
                    lines.append(f"[{s_tc} -> {e_tc}] Screen transition: {grp['text']}")

        # If original video has spoken audio, transcribe quickly with Groq Whisper (whisper-large-v3-turbo)
        if groq_api_key and not (cancel_check and cancel_check()):
            try:
                meta = probe_video(video_path)
                if meta.get("has_audio"):
                    # AAC in .m4a (Whisper accepts it): every FFmpeg the app may use has an AAC
                    # encoder, while our own FFmpeg program has no MP3 encoder on macOS
                    speech_path = os.path.join(tdir, "orig_speech.m4a")
                    r_a = subprocess.run(
                        [ff, "-y", "-i", video_path, "-vn", "-t", "120", "-ac", "1", "-ar", "16000",
                         "-c:a", "aac", "-b:a", "32k", speech_path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=flags,
                        timeout=15,
                    )
                    if r_a.returncode == 0 and os.path.isfile(speech_path) and 2000 < os.path.getsize(speech_path) < 12 * 1024 * 1024:
                        with open(speech_path, "rb") as af:
                            wr = requests.post(
                                "https://api.groq.com/openai/v1/audio/transcriptions",
                                headers={"Authorization": f"Bearer {groq_api_key}"},
                                files={"file": ("audio.m4a", af, "audio/mp4")},
                                data={"model": "whisper-large-v3-turbo", "response_format": "text"},
                                timeout=18,
                            )
                        if wr.status_code == 200:
                            tr = (wr.text or "").strip()
                            if len(tr) >= 10:
                                lines.append(f"Original audio transcript: {tr[:800]}")
            except Exception as w_err:
                app_logger.debug(f"Groq Whisper audio context skipped: {w_err}")

    return "\n".join(lines) if len(lines) > 1 else ""


class GroqScriptGenerator:
    """Service to generate Khmer voiceover narration scripts using Groq LLM API."""

    def __init__(self, api_key: str, model_name: str = "llama-3.1-8b-instant"):
        self.api_key = api_key.strip()
        self.model_name = model_name or "llama-3.1-8b-instant"
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"

    def generate_script(
        self,
        user_goal: str,
        video_duration_sec: float = 60.0,
        tone: str = "បង្រៀន / អប់រំ (Educational & Step-by-Step)",
        voice_gender: str = "neutral",
        video_path: Optional[str] = None,
        speech_speed: float = 1.0,
        smart_prompt: bool = True,
        plan_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        progress_cb: Optional[Callable[[str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None
    ) -> Dict[str, Any]:
        
        def notify(msg: str):
            app_logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        if cancel_check and cancel_check():
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

        visual_context = ""
        if video_path and os.path.isfile(video_path):
            visual_context = extract_video_visual_context(
                video_path=video_path,
                duration_sec=video_duration_sec,
                groq_api_key=self.api_key,
                progress_cb=notify,
                cancel_check=cancel_check,
            )

        prompt_plan: Optional[Dict[str, Any]] = None
        if smart_prompt and user_goal.strip():
            notify("កំពុងវិភាគ កែអក្ខរាវិរុទ្ធ និងរៀបលំដាប់ Prompt ស្វ័យប្រវត្តិ...")
            from src.utils.prompt_planner import plan_smart_prompt
            prompt_plan = plan_smart_prompt(
                raw_goal=user_goal,
                video_duration_sec=video_duration_sec,
                tone=tone,
                visual_context=visual_context,
                groq_api_key=self.api_key,
            )
            if plan_cb and prompt_plan:
                plan_cb(prompt_plan)

        if cancel_check and cancel_check():
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

        notify("Groq AI កំពុងរៀបរៀង Script តាមលំដាប់ និងគោលបំណងវីដេអូ...")

        system_instruction, prompt = build_khmer_script_prompts(
            user_goal=user_goal,
            video_duration_sec=video_duration_sec,
            tone=tone,
            voice_gender=voice_gender,
            has_video=bool(visual_context),
            speech_speed=speech_speed,
            prompt_plan=prompt_plan,
        )
        if visual_context:
            prompt += (
                "\n\n=== VIDEO VISUAL TIMELINE (SUPPORTING ANCHOR — USER GOAL STILL COMES FIRST!) ===\n"
                "Below is what appears on screen chronologically. Use it smartly:\n"
                "1. During opening/transition screens, smoothly introduce the topic shown on screen (IGNORE Google search autocomplete suggestions, bookmarks, or unrelated links).\n"
                "2. Whenever you see a 'DEDICATED EXPLANATION WINDOW' (where the screen stays on the same page for many seconds), "
                "use ALL of that time to deliver your DEEPEST, MOST COMPLETE explanation of EVERY question in USER GOAL (what it's for, pros, cons, practical tips) — NEVER just read random sidebar buttons!\n"
                "3. Keep narration 100% pure Cambodian Khmer (ZERO Thai characters!) and continuous from 00:00 to the very end:\n"
                f"{visual_context}\n"
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.65,
            "max_completion_tokens": 8192,
        }

        # Blacklist of known decommissioned, TTS/audio, safety, or non-chat models
        excluded_keywords = [
            "whisper", "orpheus", "canopylabs", "tts", "playai", "audio", "speech", "bark",
            "guard", "safeguard", "moderation", "embed", "compound",
            "gemma2", "deepseek-r1", "llama-3.1-70b", "llama-3.2-3b", "llama-3.2-1b",
            "llama-3.2-11b", "vision", "decommissioned"
        ]

        # Dynamically discover active chat models from Groq for this user's account
        discovered_groq = []
        try:
            r = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=8)
            if r.status_code == 200:
                for item in r.json().get("data", []):
                    if item.get("active") is False:
                        continue
                    mid = item.get("id", "")
                    if mid and not any(x in mid.lower() for x in excluded_keywords):
                        discovered_groq.append(mid)
                if discovered_groq:
                    app_logger.info(f"Groq live active models detected: {discovered_groq}")
        except Exception as groq_err:
            app_logger.debug(f"Dynamic Groq model list note: {groq_err}")

        # Top known production & current LLM models (gpt-oss / llama before smaller qwen/allam)
        safe_priority = [
            "llama-3.3-70b-versatile",
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "meta-llama/llama-4-maverick-17b-128e-instruct",
            "llama-3.1-8b-instant",
            "qwen/qwen3.8-27b",
            "qwen/qwen3-32b",
            "allam-2-7b"
        ]

        candidate_models = []
        # 1. User configured model if valid chat LLM
        if self.model_name and not any(x in self.model_name.lower() for x in excluded_keywords):
            if not discovered_groq or self.model_name in discovered_groq:
                candidate_models.append(self.model_name)

        # 2. Add safe priority models that exist in discovered or as fallback
        for sp in safe_priority:
            if discovered_groq:
                if sp in discovered_groq and sp not in candidate_models:
                    candidate_models.append(sp)
            else:
                if sp not in candidate_models:
                    candidate_models.append(sp)

        # 3. Add any other discovered live chat models
        for dm in discovered_groq:
            if dm not in candidate_models:
                candidate_models.append(dm)

        def _parse_json_content(raw_text: str) -> Dict[str, Any]:
            cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text or "", flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.MULTILINE)
            cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
            try:
                return json.loads(cleaned)
            except Exception:
                match = re.search(r"\{[\s\S]*\}", cleaned)
                if match:
                    return json.loads(match.group(0))
                raise

        def _repair_foreign_scripts(parsed_obj: Dict[str, Any], model_id: str) -> Dict[str, Any]:
            """Layer 2 Khmer-purity auto-repair: rewrite ONLY fields containing Thai/foreign letters."""
            if not script_has_foreign_chars(parsed_obj):
                return parsed_obj
            bad_map: Dict[str, str] = {}
            for k in ("title", "summary"):
                if isinstance(parsed_obj.get(k), str) and find_foreign_script_chars(parsed_obj[k]):
                    bad_map[k] = parsed_obj[k]
            segs = parsed_obj.get("segments") or []
            for idx, seg in enumerate(segs):
                if isinstance(seg, dict) and find_foreign_script_chars(seg.get("text", "")):
                    bad_map[f"seg_{idx}"] = str(seg.get("text", ""))
            if not bad_map:
                return parsed_obj
            app_logger.warning(f"Detected Thai/foreign script in {len(bad_map)} Groq fields; running fast Khmer-purity repair...")
            notify("កំពុងត្រួតពិនិត្យ និងកែអក្សរខ្មែរសុទ្ធ ១០០% (គ្មានអក្សរថៃ)...")
            sys_r, usr_r = build_khmer_purity_repair_prompt(bad_map)
            rep_payload: Dict[str, Any] = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": sys_r},
                    {"role": "user", "content": usr_r},
                ],
                "temperature": 0.2,
                "max_completion_tokens": 4096,
            }
            if "gpt-oss" in model_id.lower():
                rep_payload["reasoning_effort"] = "low"
            elif "qwen3" in model_id.lower():
                rep_payload["reasoning_effort"] = "none"
            try:
                rr = requests.post(self.api_url, headers=headers, json=rep_payload, timeout=25)
                if rr.status_code == 200:
                    rc = rr.json()["choices"][0]["message"]["content"]
                    fixed = _parse_json_content(rc)
                    if isinstance(fixed, dict):
                        for k in ("title", "summary"):
                            if isinstance(fixed.get(k), str) and fixed[k].strip():
                                parsed_obj[k] = fixed[k].strip()
                        for idx, seg in enumerate(segs):
                            fk = f"seg_{idx}"
                            if isinstance(fixed.get(fk), str) and fixed[fk].strip():
                                seg["text"] = fixed[fk].strip()
            except Exception as rep_err:
                app_logger.debug(f"Groq Khmer-purity repair note (falling back to deterministic sanitizer): {rep_err}")
            return parsed_obj

        last_error = None
        for current_model in candidate_models:
            if cancel_check and cancel_check():
                raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")
            low_m = current_model.lower()
            # Skip tiny context models (e.g. 4k context) for long multi-segment prompts if larger LLMs exist
            req_payload = dict(payload)
            req_payload["model"] = current_model
            if "gpt-oss" in low_m:
                # Reduce hidden reasoning overhead so JSON output never exhausts completion tokens
                req_payload["reasoning_effort"] = "low"
            elif "qwen3" in low_m:
                req_payload["reasoning_effort"] = "none"
            try:
                notify(f"Groq AI កំពុងរៀបរៀង Script ជាមួយ Model: {current_model}...")
                resp = requests.post(self.api_url, headers=headers, json=req_payload, timeout=60)
                if resp.status_code == 400 and ("reasoning_effort" in resp.text or "unsupported" in resp.text.lower()):
                    req_payload.pop("reasoning_effort", None)
                    resp = requests.post(self.api_url, headers=headers, json=req_payload, timeout=60)

                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    parsed = _parse_json_content(content)
                    if parsed and parsed.get("segments"):
                        parsed = _repair_foreign_scripts(parsed, current_model)
                        notify("Groq AI បានបង្កើត Script រួចរាល់ដោយជោគជ័យ!")
                        out = polish_script_data(parsed, video_duration_sec)
                        if prompt_plan:
                            out["prompt_plan"] = prompt_plan
                        return out
                    last_error = "Model បានឆ្លើយតបប៉ុន្តែគ្មាន segments JSON"
                    continue

                if resp.status_code == 401:
                    raise GeminiServiceError("កូនសោ Groq API មិនត្រឹមត្រូវ ឬផុតកំណត់ (Invalid API Key)។ សូមពិនិត្យក្នុង 'ការកំណត់ប្រព័ន្ធ'។")

                app_logger.warning(f"Groq model '{current_model}' unavailable ({resp.status_code}): {resp.text}")
                if "model_terms_required" not in resp.text or not last_error:
                    last_error = resp.text
                continue
            except GeminiServiceError:
                raise
            except (requests.exceptions.RequestException, ValueError, KeyError) as re_err:
                app_logger.warning(f"Groq model '{current_model}' parse/network note: {re_err}")
                if not last_error:
                    last_error = str(re_err)
                continue

        raise GeminiServiceError(f"កំហុសក្នុងការហៅ Groq API: {last_error or 'គ្មាន Model ណាមួយដំណើរការទេ'}")
