import json
import re
import requests
from typing import Dict, Any, Optional, Callable
from src.core.logger import app_logger
from src.core.exceptions import GeminiServiceError
from src.utils.script_utils import build_khmer_script_prompts, polish_script_data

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
        progress_cb: Optional[Callable[[str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None
    ) -> Dict[str, Any]:
        
        def notify(msg: str):
            app_logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        if cancel_check and cancel_check():
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់ដោយអ្នកប្រើប្រាស់ (Cancelled)")

        notify("Groq AI កំពុងរៀបរៀង Script តាមទម្រង់សំឡេង...")

        system_instruction, prompt = build_khmer_script_prompts(
            user_goal=user_goal,
            video_duration_sec=video_duration_sec,
            tone=tone,
            voice_gender=voice_gender,
            has_video=False,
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
                        notify("Groq AI បានបង្កើត Script រួចរាល់ដោយជោគជ័យ!")
                        return polish_script_data(parsed, video_duration_sec)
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
