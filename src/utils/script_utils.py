import re
from typing import Any, Dict, List, Optional, Tuple

from src.core.constants import NARRATION_STYLES, NARRATION_TONE_PRESETS


def parse_timecode_sec(tc_val: Any) -> float:
    """Convert MM:SS, HH:MM:SS, or numeric timecode into seconds."""
    try:
        tc = str(tc_val).strip()
        parts = tc.split(":")
        if len(parts) == 2:
            return float(parts[0]) * 60.0 + float(parts[1])
        if len(parts) == 3:
            return float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2])
        return max(0.0, float(tc))
    except Exception:
        return 0.0


def format_sec_timecode(sec: float) -> str:
    """Format seconds as MM:SS, rounded to whole seconds. For prompts and display only:
    segment times use format_timecode_precise so they keep hundredths."""
    total = max(0, int(round(sec)))
    return f"{total // 60:02d}:{total % 60:02d}"


def format_timecode_precise(sec: float) -> str:
    """Format seconds as MM:SS.cc (hundredths), or MM:SS when the hundredths are zero.

    Used for every segment start and end that the app writes, so subtitles and saved projects
    stay within 5 ms of the audio. Negative values become 00:00.
    """
    total_cs = max(0, int(round(float(sec) * 100)))
    minutes, rest_cs = divmod(total_cs, 6000)
    seconds, cs = divmod(rest_cs, 100)
    if cs:
        return f"{minutes:02d}:{seconds:02d}.{cs:02d}"
    return f"{minutes:02d}:{seconds:02d}"


_TIMECODE_INPUT_RE = re.compile(r"^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:[.,]\d*)?)\s*$")


def parse_timecode_input(text: str) -> Optional[float]:
    """Parse a timecode typed by the user. Returns None when it is not a valid timecode.

    Accepts SS, SS.cc, MM:SS, MM:SS.cc and HH:MM:SS(.cc). A comma works as the decimal mark.
    Seconds (and minutes, when hours are given) must be below 60.
    """
    m = _TIMECODE_INPUT_RE.match(str(text or ""))
    if not m:
        return None
    a, b, sec_txt = m.groups()
    seconds = float(sec_txt.replace(",", "."))
    if a is not None and b is not None:
        hours, minutes = int(a), int(b)
        if minutes >= 60 or seconds >= 60:
            return None
        return hours * 3600 + minutes * 60 + seconds
    if a is not None:
        if seconds >= 60:
            return None
        return int(a) * 60 + seconds
    return seconds


def effective_voice_params(tone: str, speech_speed: float) -> Tuple[float, str]:
    """TTS speed and pitch used for a narration: the speech speed setting times the tone's rate,
    and the tone's pitch. An unknown tone means rate 1.0 and pitch +0Hz."""
    preset = NARRATION_TONE_PRESETS.get(tone, {})
    return float(speech_speed) * float(preset.get("rate_mult", 1.0)), str(preset.get("pitch", "+0Hz"))


def get_tone_preset(tone: str) -> Dict[str, Any]:
    """Return the closest NARRATION_TONE_PRESETS entry safely."""
    if tone in NARRATION_TONE_PRESETS:
        return NARRATION_TONE_PRESETS[tone]
    t_low = (tone or "").lower()
    for key, val in NARRATION_TONE_PRESETS.items():
        if key.lower() == t_low or (t_low and t_low in key.lower()):
            return val
    return NARRATION_TONE_PRESETS[NARRATION_STYLES[0]]


def build_khmer_script_prompts(
    user_goal: str,
    video_duration_sec: float,
    tone: str,
    voice_gender: str = "neutral",
    has_video: bool = True,
) -> Tuple[str, str]:
    """Build cohesive, tone-accurate Khmer voiceover system & user prompts."""
    dur = max(4.0, float(video_duration_sec or 30.0))
    dur_fmt = format_sec_timecode(dur)
    preset = get_tone_preset(tone)
    wps = float(preset.get("words_per_sec", 3.6))
    target_total_words = max(24, int(round(dur * wps)))
    ideal_segs = max(2, min(16, int(round(dur / 4.8))))
    avg_seg_words = max(15, int(round(target_total_words / max(1, ideal_segs))))
    tone_directive = preset.get("llm_directive", "")
    example_hook = preset.get("example_hook", "")

    if voice_gender == "male":
        speaker_rule = (
            "SPEAKER PERSONA (ប្រុស / Piseth): Speak naturally as a male Cambodian narrator. "
            "Use natural male perspective ('ខ្ញុំបាទ', 'យើង', 'អ្នកទាំងអស់គ្នា', 'បងប្អូន') and NEVER female pronouns ('នាងខ្ញុំ', 'ចាស')."
        )
    elif voice_gender == "female":
        speaker_rule = (
            "SPEAKER PERSONA (ស្រី / Sreymom): Speak naturally as a warm female Cambodian narrator. "
            "Use natural female perspective ('នាងខ្ញុំ', 'ចាស', 'យើង', 'មិត្តៗ', 'អ្នកទាំងអស់គ្នា') and NEVER male pronouns ('ខ្ញុំបាទ', 'បាទ')."
        )
    else:
        speaker_rule = (
            "SPEAKER PERSONA (Custom Clone Voice): Speak naturally in first-person everyday Khmer "
            "('ខ្ញុំ', 'គ្នាយើង', 'អ្នកទាំងអស់គ្នា', 'បងប្អូន') matching the selected tone seamlessly."
        )

    visual_rule = (
        "VIDEO ACTION & MOTION SYNC (CRITICAL): Watch EVERY visual frame, cursor click, screen transition, and movement from 00:00 to the end. "
        "Anchor each segment's [start, end] timestamps EXACTLY to when that visual action or scene cut begins and ends on screen, "
        "and size the Khmer word count of each segment proportionally to its exact slot duration ((end - start) * words_per_sec) so the voice finishes right on cue before the next movement."
        if has_video
        else "TOPIC GROUNDING: Focus 100% on the user's video topic/goal with concrete, vivid, engaging stages from start to finish."
    )

    system_instruction = (
        "You are an award-winning Cambodian scriptwriter and voiceover director. "
        "Your mission is to write spoken Khmer narration that sounds 100% genuine, captivating, full of warmth and life, "
        "richly detailed, and tightly matched to BOTH the selected Narration Tone and exact video timing.\n\n"
        f"{tone_directive}\n\n"
        f"{speaker_rule}\n\n"
        f"{visual_rule}\n\n"
        "RICH & NATURAL KHMER VOICEOVER RULES (STRICT):\n"
        "1. RICH SPOKEN STORYTELLING — NEVER DRY OR SKIMPY (កុំខ្លីពេក និងកុំសោះកក្បោះ): "
        f"Every single segment MUST contain at least 2 connected spoken clauses (~{max(15, avg_seg_words - 3)} to {min(30, avg_seg_words + 6)} Khmer words per segment, around {wps:.1f} words/sec). "
        "Never write bare, dry 1-line UI captions (e.g. avoid skimpy lines like 'ចុចប៊ូតុងនេះដើម្បីចាប់ផ្ដើម។'). "
        "Always add the WHY, a practical tip, vivid imagery, emotional reaction, or audience connection so listening feels lively and rewarding.\n"
        "2. REAL SPOKEN KHMER, ZERO ROBOTIC TRANSLATION: Write natural everyday Cambodian speech as spoken aloud by a seasoned creator. "
        "STRICTLY AVOID stiff bookish translation-ese ('ប្រកបដោយភាព...', 'ដ៏មានប្រយោជន៍បំផុត', 'ជាអាទិ៍') "
        "and avoid starting consecutive segments with the same repetitive word ('បន្ទាប់មក... បន្ទាប់មក...').\n"
        "3. CONNECTED MEANING & FLOW: Every segment must bridge smoothly into the next like ONE engaging conversation or narrative arc from opening hook through conclusion.\n"
        "4. SUBTITLE & TTS READABILITY: Use accurate Khmer orthography with natural spaces between short clauses/phrases (every ~2-4 words) "
        "so subtitles wrap cleanly and TTS speaks with lively rhythm. Keep English UI/brand terms ONLY when visible on screen or essential (e.g., Sign up, Google).\n"
        f"5. TIMELINE & DURATION FIT: Cover EXACTLY 00:00 to {dur_fmt} ({int(round(dur))} seconds) in ~{ideal_segs} continuous segments totaling roughly ~{target_total_words} spoken words.\n"
        "6. Output strictly valid JSON only (no markdown code fences, no bullet symbols inside text)."
    )

    prompt = f"""ប្រធានបទ / គោលបំណងវីដេអូ (User Goal):
{user_goal}

ទម្រង់សំឡេងដែលត្រូវសរសេរតាម (Narration Tone):
{tone}

រយៈពេលវីដេអូសរុប (Total Duration): {dur_fmt} ({int(round(dur))} វិនាទី)

លក្ខខណ្ឌតម្រូវចាំបាច់:
1. ត្រូវសរសេរតាមទម្រង់សំឡេង "{tone}" ១០០% — ពាក្យពេចន៍ ចង្វាក់និយាយ និងអារម្មណ៍ត្រូវឆ្លុះបញ្ចាំងស្ទីលនេះច្បាស់លាស់ មានទឹកដមរស់រវើកពីដើមដល់ចប់។
2. និយាយឱ្យទាន់នឹងចលនាក្នុងវីដេអូ (Motion Sync): កំណត់ម៉ោង [start, end] តាមការផ្លាស់ប្តូរឈុតឬសកម្មភាពពិតលើអេក្រង់ និងកំណត់ប្រវែងពាក្យឱ្យសមាមាត្រនឹងរយៈពេលឈុតនីមួយៗ (~{wps:.1f} ពាក្យ/វិនាទី) កុំឱ្យវែងលើសម៉ោងដែលធ្វើឱ្យសំឡេងរត់យឺតជាងរូបភាព។
3. ហាមសរសេរឃ្លាខ្លីៗ ១ ប្រយោគស្ងួតហួតហែង ឬសោះកក្បោះ! គ្រប់ឈុត (Segment) ត្រូវមានយ៉ាងតិច ២ ឃ្លាភ្ជាប់ន័យគ្នា (ប្រមាណ {max(14, avg_seg_words - 2)} ទៅ {min(28, avg_seg_words + 5)} ពាក្យក្នុង ១ ឈុត) ដោយពន្យល់ទាំងសកម្មភាព ហេតុផល គន្លឹះសំខាន់ ឬអារម្មណ៍ទាក់ទាញ។
4. ចែកជាឈុត (Segments) លាតសន្ធឹងពី 00:00 រហូតដល់ {dur_fmt} (~{ideal_segs} ឈុត សរុបប្រហែល ~{target_total_words} ពាក្យខ្មែរ) ដើម្បីឱ្យសាច់រឿងហូរហែសមល្មមនឹងចលនាវីដេអូ។
5. ហាមដាក់សញ្ញា markdown (`**`, `- `, `1. `) នៅក្នុងអត្ថបទ `text`។

Return strictly valid JSON:
{{
  "title": "ចំណងជើងទាក់ទាញតាមទម្រង់សំឡេង",
  "summary": "សេចក្តីសង្ខេបខ្លឹមសារវីដេអូជាភាសាខ្មែរពេញលេញ",
  "full_script": "អត្ថបទ Script និយាយពេញលេញដែលភ្ជាប់គ្រប់ឃ្លាទាំងអស់យ៉ាងរស់រវើក...",
  "segments": [
    {{
      "start": "00:00",
      "end": "00:05",
      "text": "{example_hook}"
    }}
  ]
}}
"""
    return system_instruction, prompt


def _clean_spoken_khmer(text: str) -> str:
    """Strip markdown artifacts/bullet prefixes that break TTS pronunciation."""
    if not text:
        return ""
    t = str(text).strip()
    t = re.sub(r"\*{1,3}([^*]*)\*{1,3}", r"\1", t)
    t = re.sub(r"^[\s#>*•\-–—]+", "", t)
    t = re.sub(r"^\d+[\.)]\s+", "", t)
    t = t.replace('"', "").replace("`", "")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def polish_script_data(data: Any, video_duration_sec: float) -> Dict[str, Any]:
    """Normalize LLM response (dict or list), fix timecodes, clean TTS text, and rebuild full_script."""
    if isinstance(data, list):
        if len(data) > 0 and isinstance(data[0], dict):
            if "segments" in data[0] or "full_script" in data[0]:
                data = data[0]
            else:
                data = {"segments": data}
        else:
            data = {}
    if not isinstance(data, dict):
        return {"title": "", "summary": "", "full_script": "", "segments": []}

    dur = max(1.0, float(video_duration_sec or 30.0))
    raw_segs = data.get("segments") or []
    cleaned_segs: List[Dict[str, str]] = []

    for seg in raw_segs:
        if not isinstance(seg, dict):
            continue
        txt = _clean_spoken_khmer(seg.get("text", ""))
        if not txt:
            continue
        cleaned_segs.append({
            "start": str(seg.get("start", "00:00")).strip(),
            "end": str(seg.get("end", "00:05")).strip(),
            "text": txt,
        })

    # Fallback if model put everything in full_script without usable segments
    if not cleaned_segs:
        fallback_full = _clean_spoken_khmer(data.get("full_script", ""))
        if fallback_full:
            sentences = [s.strip() for s in re.split(r"(?<=[។.!?])\s+", fallback_full) if s.strip()]
            if not sentences:
                sentences = [fallback_full]
            slice_dur = dur / len(sentences)
            for idx, sent in enumerate(sentences):
                cleaned_segs.append({
                    "start": format_timecode_precise(idx * slice_dur),
                    "end": format_timecode_precise(min(dur, (idx + 1) * slice_dur)),
                    "text": sent,
                })

    # Ensure strictly monotonic non-overlapping timecodes within [0, dur]
    prev_end = 0.0
    n = len(cleaned_segs)
    for idx, seg in enumerate(cleaned_segs):
        s_sec = parse_timecode_sec(seg["start"])
        e_sec = parse_timecode_sec(seg["end"])
        if idx == 0 and s_sec > 1.5:
            s_sec = 0.0
        s_sec = max(prev_end, min(dur - 0.5, s_sec))
        if e_sec <= s_sec + 0.4:
            remaining = max(1.0, dur - s_sec)
            e_sec = min(dur, s_sec + remaining / max(1, n - idx))
        if idx == n - 1 and e_sec < dur - 2.0 and dur - s_sec <= 12.0:
            e_sec = dur
        e_sec = min(dur, max(s_sec + 0.5, e_sec))
        seg["start"] = format_timecode_precise(s_sec)
        seg["end"] = format_timecode_precise(e_sec)
        prev_end = e_sec

    data["segments"] = cleaned_segs
    if cleaned_segs:
        data["full_script"] = " ".join(s["text"] for s in cleaned_segs)
    else:
        data["full_script"] = _clean_spoken_khmer(data.get("full_script", ""))
    return data
