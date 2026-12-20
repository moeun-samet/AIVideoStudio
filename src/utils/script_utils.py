import json
import re
from typing import Any, Dict, List, Optional, Tuple

from src.core import timecode
from src.core.constants import NARRATION_STYLES, NARRATION_TONE_PRESETS


def parse_timecode_sec(tc_val: Any) -> float:
    """Seconds from a v1 timecode (MM:SS, MM:SS.cc, HH:MM:SS) or a number; 0.0 when unreadable."""
    return timecode.us_to_s(timecode.parse_or(tc_val, 0))


def format_sec_timecode(sec: float) -> str:
    """Format seconds as MM:SS, rounded to whole seconds. For prompts and display only:
    segment times use format_timecode_precise so they keep hundredths."""
    return timecode.format_whole(timecode.s_to_us(max(0.0, float(sec))))


def format_timecode_precise(sec: float) -> str:
    """Format seconds as MM:SS.cc (hundredths), or MM:SS when the hundredths are zero.

    Used for every segment start and end that the app writes, so subtitles and saved projects
    stay within 5 ms of the audio. Negative values become 00:00.
    """
    return timecode.format_cc(timecode.s_to_us(float(sec)))


def parse_timecode_input(text: str) -> Optional[float]:
    """Parse a timecode typed by the user. Returns None when it is not a valid timecode.

    Accepts SS, SS.cc, MM:SS, MM:SS.cc and HH:MM:SS(.cc). A comma works as the decimal mark.
    Seconds (and minutes, when hours are given) must be below 60.
    """
    us = timecode.parse_input(text)
    return None if us is None else timecode.us_to_s(us)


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


# Foreign scripts that LLMs occasionally code-switch into Khmer outputs
# (Thai \u0E00-\u0E7F, Lao \u0E80-\u0EFF, Myanmar \u1000-\u109F, Kana/CJK/Hangul)
_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u0E00-\u0E7F\u0E80-\u0EFF\u1000-\u109F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]"
)

# Common Thai words that multilingual LLMs occasionally leak into Khmer narration.
# Ordered longest-first so compound words translate cleanly before short particles.
_THAI_TO_KHMER_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("ข้อดีและข้อเสีย", "គុណសម្បត្តិ និងគុណវិបត្តិ"),
    ("ฐานข้อมูล", "មូលដ្ឋានទិន្នន័យ"),
    ("ประสิทธิภาพ", "ប្រសិទ្ធភាព"),
    ("นักพัฒนา", "អ្នកអភិវឌ្ឍន៍"),
    ("การใช้งาน", "ការប្រើប្រាស់"),
    ("เซิร์ฟเวอร์", "ម៉ាស៊ីនមេ"),
    ("อัตโนมัติ", "ស្វ័យប្រវត្តិ"),
    ("ตัวอย่าง", "ឧទាហរណ៍"),
    ("โปรเจกต์", "គម្រោង"),
    ("ข้อจำกัด", "កម្រិតកំណត់"),
    ("ความเร็ว", "ល្បឿន"),
    ("เชื่อมต่อ", "ភ្ជាប់"),
    ("ข้อเสีย", "គុណវិបត្តិ"),
    ("ข้อดี", "គុណសម្បត្តិ"),
    ("เริ่มต้น", "ចាប់ផ្ដើម"),
    ("สำหรับ", "សម្រាប់"),
    ("ทำงาน", "ដំណើរការ"),
    ("ข้อมูล", "ទិន្នន័យ"),
    ("บันทึก", "រក្សាទុក"),
    ("ปัญหา", "បញ្ហា"),
    ("ระบบ", "ប្រព័ន្ធ"),
    ("สร้าง", "បង្កើត"),
    ("หรือ", "ឬ"),
    ("และ", "និង"),
    ("ด้วย", "ដោយ"),
    ("กับ", "ជាមួយ"),
    ("จาก", "ពី"),
    ("ของ", "របស់"),
    ("ง่าย", "ងាយស្រួល"),
    ("เร็ว", "លឿន"),
    ("มาก", "ខ្លាំង"),
    ("ฟรี", "ឥតគិតថ្លៃ"),
    ("ครับ", ""),
    ("ค่ะ", ""),
    ("นะ", ""),
    ("ที่", "ដែល"),
    ("ใน", "ក្នុង"),
    ("ได้", "បាន"),
    ("ไม่", "មិន"),
    ("มี", "មាន"),
    ("เป็น", "ជា"),
    ("ใช้", "ប្រើ"),
    ("ดี", "ល្អ"),
)


def find_foreign_script_chars(text: str) -> List[str]:
    """Return any Thai/Lao/Myanmar/CJK characters found inside a Khmer string."""
    if not text:
        return []
    return _FOREIGN_SCRIPT_RE.findall(str(text))


def script_has_foreign_chars(data: Any) -> bool:
    """Return True if any generated title, summary, full_script, or segment contains Thai/foreign script."""
    if isinstance(data, str):
        return bool(_FOREIGN_SCRIPT_RE.search(data))
    if isinstance(data, list):
        return any(script_has_foreign_chars(item) for item in data)
    if isinstance(data, dict):
        for key in ("title", "summary", "full_script", "text"):
            val = data.get(key)
            if isinstance(val, str) and _FOREIGN_SCRIPT_RE.search(val):
                return True
        segs = data.get("segments")
        if isinstance(segs, list):
            return any(script_has_foreign_chars(s) for s in segs)
    return False


def sanitize_khmer_only(text: str) -> str:
    """Deterministic zero-Thai/foreign-script safety gate.

    Replaces standalone leaked Thai words (bounded by non-Thai characters so unknown Thai
    compounds are never partially corrupted) with natural Khmer equivalents first, then strips
    any residual Thai/Lao/Myanmar/CJK characters so zero foreign glyphs ever reach the UI,
    subtitles, or TTS engine.
    """
    if not text:
        return ""
    t = str(text)
    if not _FOREIGN_SCRIPT_RE.search(t):
        return t
    for thai_word, kh_word in _THAI_TO_KHMER_PAIRS:
        if thai_word in t:
            pattern = r"(?<![\u0E00-\u0E7F])" + re.escape(thai_word) + r"(?![\u0E00-\u0E7F])"
            t = re.sub(pattern, f" {kh_word} " if kh_word else " ", t)
    # Strip any remaining foreign-script characters
    t = _FOREIGN_SCRIPT_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def build_khmer_purity_repair_prompt(contaminated_map: Dict[str, str]) -> Tuple[str, str]:
    """Build a fast, surgical LLM repair prompt to rewrite ONLY lines containing Thai/foreign script."""
    import json
    sys_msg = (
        "You are a native Cambodian Khmer language proofreader. "
        "Your ONLY job is to rewrite the provided JSON string values into 100% pure, natural spoken Cambodian Khmer.\n"
        "STRICT RULES:\n"
        "1. Replace EVERY Thai (ก-ฮ), Lao, Vietnamese, Chinese, Japanese, Korean, or Burmese word with natural Cambodian Khmer Unicode (ក-អ).\n"
        "2. Keep standard English tech/brand terms (like Neon, PostgreSQL, Serverless, API, Free Tier, Branching, SQL, Cloud) as English.\n"
        "3. Preserve the EXACT original meaning, length, and tone.\n"
        "4. Return strictly valid JSON with the EXACT same keys and ZERO non-Khmer/non-English characters."
    )
    user_msg = (
        "Fix all Thai or foreign script characters in the JSON values below into 100% pure Cambodian Khmer:\n"
        + json.dumps(contaminated_map, ensure_ascii=False, indent=2)
    )
    return sys_msg, user_msg


def ideal_segment_count(video_duration_sec: float) -> int:
    """How many segments the script prompt asks for (also the progress card's estimate)."""
    dur = max(4.0, float(video_duration_sec or 30.0))
    return max(2, min(14, int(round(dur / 5.2))))


def build_khmer_script_prompts(
    user_goal: str,
    video_duration_sec: float,
    tone: str,
    voice_gender: str = "neutral",
    has_video: bool = True,
    speech_speed: float = 1.0,
    prompt_plan: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """Build cohesive, goal-first, pure-Khmer voiceover system & user prompts."""
    dur = max(4.0, float(video_duration_sec or 30.0))
    dur_fmt = format_sec_timecode(dur)
    preset = get_tone_preset(tone)
    base_wps = float(preset.get("words_per_sec", 3.5))
    speed_scale = max(0.85, min(1.45, float(speech_speed or 1.0)))
    # Scale word density to match actual playback speed so TTS fills each slot without dead silence
    wps = round(base_wps * speed_scale, 2)
    target_total_words = max(28, int(round(dur * wps * 0.96)))
    ideal_segs = ideal_segment_count(dur)
    avg_seg_words = max(18, int(round(target_total_words / max(1, ideal_segs))))
    seg_min_words = max(16, avg_seg_words - 3)
    seg_max_words = max(seg_min_words + 8, min(42, avg_seg_words + 6))
    tone_directive = preset.get("llm_directive", "")
    example_hook = preset.get("example_hook", "")

    if voice_gender == "male":
        speaker_rule = (
            "SPEAKER PERSONA (ប្រុស): Speak naturally as a male Cambodian narrator. "
            "Use natural male perspective ('ខ្ញុំបាទ', 'យើង', 'អ្នកទាំងអស់គ្នា', 'បងប្អូន') — NEVER female pronouns ('នាងខ្ញុំ', 'ចាស') "
            "and NEVER introduce yourself by the English voice ID 'Piseth'."
        )
    elif voice_gender == "female":
        speaker_rule = (
            "SPEAKER PERSONA (ស្រី): Speak naturally as a warm female Cambodian narrator. "
            "Use natural female perspective ('នាងខ្ញុំ', 'ចាស', 'យើង', 'មិត្តៗ', 'អ្នកទាំងអស់គ្នា') — NEVER male pronouns ('ខ្ញុំបាទ', 'បាទ') "
            "and NEVER introduce yourself by the English voice ID 'Sreymom'."
        )
    else:
        speaker_rule = (
            "SPEAKER PERSONA (Custom Clone Voice): Speak naturally in first-person everyday Khmer "
            "('ខ្ញុំ', 'គ្នាយើង', 'អ្នកទាំងអស់គ្នា', 'បងប្អូន') matching the selected tone seamlessly."
        )

    goal_rule = (
        "RULE #1 — USER GOAL & ORDERING ARE THE HIGHEST PRIORITY (OBEY 100% — NEVER IGNORE):\n"
        "- The User Goal below is the creator's DIRECT COMMAND. Read EVERY single question, sub-topic, and request inside it "
        "(for example: what a tool is used for, its pros/គុណសម្បត្តិ, its cons/គុណវិបត្តិ, how it works, practical tips, detailed explanation).\n"
        "- STRICT ORDERING CUES: If the User Goal specifies an order using words like 'សិន', 'ដំបូង', 'មុន', 'បន្ទាប់', 'ចាំ...ក្រោយ' "
        "(e.g. 'ប្រាប់ពីរបៀបចូលសិន ចាំនិយាយចែករំលែកក្រោយ'), you MUST obey that EXACT order — put Part 1 FIRST (aligned with opening/navigation screens) "
        "and Part 2 SECOND (aligned with the main explanation window). Ignore accidental duplicate copy-pasted text.\n"
        "- You MUST explicitly, thoroughly, and deeply answer EVERY SINGLE POINT asked in the User Goal.\n"
        "- NEVER sacrifice the User Goal just to describe random mouse movements, browser menus, search autocomplete suggestions, or irrelevant URL hashes/IDs (e.g. NEVER read internal IDs like 'org-bitter-lab-96716175' or state your own English voice ID 'Piseth')."
    )

    visual_rule = (
        "RULE #2 — SMART VISUAL SYNC + STATIC-SCREEN EXPLANATION WINDOWS (CRITICAL):\n"
        "- Use the video visuals as a helpful chronological anchor, NOT a cage:\n"
        "  (a) When the screen opens/switches to the main website or app, connect naturally to it without narrating browser noise "
        "(STRICTLY IGNORE Chrome 'New Tab', 'Gmail', 'All Bookmarks', random search autocomplete junk like 'neon colors', or unrelated footer links unless the User Goal asks for them).\n"
        "  (b) When the screen PAUSES or stays on the same page / moves slowly (a 'DEDICATED EXPLANATION WINDOW'), "
        "the creator INTENTIONALLY left that screen open to give you room to speak deeply! "
        "NEVER go silent and NEVER invent filler about random buttons — use the ENTIRE static window to explain every aspect of the User Goal thoroughly "
        "(e.g., definition & purpose -> detailed pros -> detailed cons -> practical advice & takeaway)."
        if has_video
        else "RULE #2 — TOPIC GROUNDING: Focus 100% on the user's video topic/goal with concrete, deep, well-structured explanation from start to finish."
    )

    khmer_purity_rule = (
        "RULE #3 — 100% PURE KHMER SCRIPT ONLY (ហាមអក្សរថៃ ឬភាសាដទៃដាច់ខាត ១០០%):\n"
        "- Write EXCLUSIVELY in authentic Cambodian Khmer Unicode (ក–អ) plus necessary English technical/brand terms "
        "(e.g., Neon, PostgreSQL, Serverless, API, Free Tier, Branching, Cloud, SQL).\n"
        "- STRICTLY FORBIDDEN: ZERO Thai characters (ก–ฮ, ะ–์ — e.g. NEVER write ฟรี, ข้อดี, ข้อเสีย, ฐานข้อมูล, ครับ, และ, ที่), "
        "ZERO Lao, ZERO Vietnamese, ZERO Chinese/Japanese/Korean, ZERO Burmese characters.\n"
        "- Double-check EVERY single word before emitting JSON so ZERO Thai letters appear anywhere!"
    )

    system_instruction = (
        "You are an award-winning Cambodian scriptwriter, tech communicator, and voiceover director. "
        "Your mission is to write spoken Khmer narration that obeys the creator's User Goal 100%, "
        "sounds completely authentic and captivating in pure Cambodian Khmer, and flows continuously from 00:00 to the end of the video with zero dead-air gaps.\n\n"
        f"{goal_rule}\n\n"
        f"{visual_rule}\n\n"
        f"{khmer_purity_rule}\n\n"
        f"{tone_directive}\n\n"
        f"{speaker_rule}\n\n"
        "CONTINUOUS STORYTELLING & PACING RULES (STRICT):\n"
        "1. RICH, THOROUGH SPOKEN EXPLANATION — NEVER SKIMPY OR DRY: "
        f"Every single segment MUST contain at least 2–3 connected spoken clauses (~{seg_min_words} to {seg_max_words} Khmer words per segment, around {wps:.1f} words/sec). "
        "Always deliver real substance, concrete examples, clear pros/cons when asked, and practical value.\n"
        "2. ZERO DEAD SILENCE — CONTINUOUS EDGE-TO-EDGE TIMELINE: "
        f"Cover the ENTIRE video continuously from 00:00 to {dur_fmt} ({int(round(dur))} seconds) in ~{ideal_segs} back-to-back segments "
        f"(totaling ~{target_total_words} spoken words). Every segment's `start` MUST equal the previous segment's `end` (0.0s gaps!) "
        "so the narrator speaks smoothly even when the screen stays still!\n"
        "3. REAL SPOKEN KHMER, ZERO ROBOTIC TRANSLATION OR RAW PREFIX TAGS: Write natural everyday Cambodian speech as spoken aloud by a seasoned creator. "
        "NEVER start a spoken line with raw English/label prefixes like 'Tips:', 'Note:', 'Pros:', 'Cons:', 'Step 1:' — instead speak naturally in Khmer "
        "('គន្លឹះសំខាន់មួយទៀតគឺ...', 'ចំណុចខ្លាំងដំបូងគឺ...', 'ចំណែកគុណវិបត្តិដែលគួរដឹងវិញគឺ...'). "
        "Avoid stiff bookish translation-ese ('ប្រកបដោយភាព...', 'ជាអាទិ៍'), avoid repeating the same starter word across consecutive segments, "
        "and avoid inventing unverified exact pricing or GB/row quota numbers unless visible on screen.\n"
        "4. SUBTITLE & TTS READABILITY: Use accurate Khmer orthography with natural spaces between short clauses (every ~2–4 words) "
        "so subtitles wrap cleanly and TTS speaks with lively rhythm.\n"
        "5. Output strictly valid JSON only (no markdown code fences, no bullet symbols inside text)."
    )

    goal_section = user_goal
    if isinstance(prompt_plan, dict) and prompt_plan.get("sequence_steps"):
        steps_txt = "\n".join(
            f"  STEP {st.get('order', i + 1)} ({st.get('phase', '')}) [{st.get('start', '00:00')} -> {st.get('end', dur_fmt)}]: {st.get('instruction', '')}"
            for i, st in enumerate(prompt_plan["sequence_steps"])
        )
        norm_g = str(prompt_plan.get("normalized_goal") or user_goal).strip()
        ts_rule = (
            "\nEXPLICIT TIMESTAMP COMMANDS ACTIVE: The creator explicitly specified WHAT TO SAY at EACH exact time range above. "
            "You MUST align generated segments inside those EXACT [start -> end] windows and narrate ONLY that step's requested topic in each window!"
            if prompt_plan.get("has_timestamp_pins")
            else ""
        )
        goal_section = (
            f"Cleaned User Intent: {norm_g}\n"
            f"MANDATORY EXECUTION ORDER (MUST FOLLOW EXACT TIMESTAMPS STEP 1 -> STEP 2 -> ...):\n"
            f"{steps_txt}{ts_rule}"
        )

    prompt = f"""គោលបំណង និងការបញ្ជាផ្ទាល់របស់អ្នកប្រើប្រាស់ (USER GOAL — សំខាន់បំផុត ត្រូវធ្វើតាម ១០០%):
{goal_section}

ទម្រង់សំឡេងដែលត្រូវសរសេរតាម (Narration Tone):
{tone}

រយៈពេលវីដេអូសរុប (Total Duration): {dur_fmt} ({int(round(dur))} វិនាទី) · ល្បឿននិយាយ (Speed): {speed_scale:.2f}x

លក្ខខណ្ឌតម្រូវចាំបាច់បំផុត (ត្រូវគោរពគ្រប់ចំណុច):
1. **ស្តាប់បង្គាប់តាម USER GOAL ១០០%**: បំបែកគ្រប់សំណួរ និងចំណុចទាំងអស់ដែលអ្នកប្រើបានសរសេរក្នុង User Goal ខាងលើ ហើយពន្យល់ឱ្យបានក្បោះក្បាយលម្អិត គ្រប់ជ្រុងជ្រោយ (បើសួរពីតួនាទី/ប្រើដើម្បីអ្វី ត្រូវពន្យល់ច្បាស់; បើសួរពីគុណសម្បត្តិ និងគុណវិបត្តិ ត្រូវរៀបរាប់ទាំងគុណសម្បត្តិជាក់ស្តែង និងគុណវិបត្តិ/កម្រិតកំណត់ឱ្យបានគ្រប់គ្រាន់ និងស៊ីជម្រៅ!)។
2. **ពេលអេក្រង់នៅស្ងៀម ឬ Mouse មិនសូវរង្គើ = កន្លែងសម្រាប់និយាយពន្យល់លម្អិត**: ហាមស្ងាត់! ហាមអានតែប៊ូតុង ឬពាក្យឥតប្រយោជន៍លើ Browser (ដូចជា New Tab, Gmail, autocomplete មិនពាក់ព័ន្ធ)! ប្រើពេលវេលាពេញមួយវីដេអូពី 00:00 ដល់ {dur_fmt} ដើម្បីអត្ថាធិប្បាយតាម User Goal ឱ្យហូរហែឥតដាច់។
3. **អក្សរខ្មែរសុទ្ធ ១០០% — ហាមដាច់ខាតកុំឱ្យមានអក្សរថៃ (ก-ฮ) ឬភាសាបរទេសក្រៅពីពាក្យបច្ចេកទេសអង់គ្លេស** (ឧ. Neon, PostgreSQL, Serverless, Free Tier, Branching)។ ត្រួតពិនិត្យគ្រប់ពាក្យមុនបញ្ចេញ JSON!
4. **និយាយពេញម៉ោងគ្មានចន្លោះស្ងាត់**: ចែកជា ~{ideal_segs} ឈុតជាប់ៗគ្នាពី 00:00 ដល់ {dur_fmt} (start ឈុតថ្មី = end ឈុតមុន គ្មានចន្លោះស្ងាត់!) ដោយឈុតនីមួយៗមាន ~{seg_min_words}–{seg_max_words} ពាក្យ (សរុប ~{target_total_words} ពាក្យ) ឱ្យសមនឹងល្បឿន {speed_scale:.2f}x។
5. ត្រូវសរសេរតាមទម្រង់សំឡេង "{tone}" ១០០% មានទឹកដមរស់រវើក និងហាមដាក់សញ្ញា markdown (`**`, `- `, `1. `) ក្នុង `text`។

Return strictly valid JSON:
{{
  "title": "ចំណងជើងទាក់ទាញជាអក្សរខ្មែរសុទ្ធ",
  "summary": "សេចក្តីសង្ខេបខ្លឹមសារវីដេអូជាអក្សរខ្មែរសុទ្ធពេញលេញ",
  "full_script": "អត្ថបទ Script និយាយពេញលេញដែលភ្ជាប់គ្រប់ឃ្លាទាំងអស់យ៉ាងក្បោះក្បាយ និងរស់រវើក...",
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
    """Strip markdown artifacts/bullet prefixes and enforce zero Thai/foreign-script leakage."""
    if not text:
        return ""
    t = str(text).strip()
    t = re.sub(r"\*{1,3}([^*]*)\*{1,3}", r"\1", t)
    t = re.sub(r"^[\s#>*•\-–—]+", "", t)
    t = re.sub(r"^\d+[\.)]\s+", "", t)
    t = t.replace('"', "").replace("`", "")
    t = sanitize_khmer_only(t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def polish_script_data(data: Any, video_duration_sec: float) -> Dict[str, Any]:
    """Normalize LLM response (dict or list), enforce zero Thai/foreign chars, close dead-air gaps,
    fix timecodes, clean TTS text, and rebuild full_script."""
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
    if isinstance(data.get("title"), str):
        data["title"] = _clean_spoken_khmer(data["title"])
    if isinstance(data.get("summary"), str):
        data["summary"] = _clean_spoken_khmer(data["summary"])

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

    # Ensure strictly monotonic, continuous, non-overlapping timecodes within [0, dur]
    # closing accidental dead-air silence gaps so narration flows smoothly end-to-end.
    prev_end = 0.0
    n = len(cleaned_segs)
    for idx, seg in enumerate(cleaned_segs):
        s_sec = parse_timecode_sec(seg["start"])
        e_sec = parse_timecode_sec(seg["end"])
        if idx == 0 and s_sec > 1.0:
            s_sec = 0.0
        elif idx > 0 and s_sec - prev_end > 0.35:
            # Pull forward to eliminate awkward dead-air gaps between spoken segments
            s_sec = prev_end
        s_sec = max(prev_end, min(dur - 0.5, s_sec))
        if e_sec <= s_sec + 0.4:
            remaining = max(1.0, dur - s_sec)
            e_sec = min(dur, s_sec + remaining / max(1, n - idx))
        if idx == n - 1 and e_sec < dur - 1.0:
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


# ------------------------------------------------------------------ streaming (P3-1)
def polish_stream_segment(seg: Any, prev_end: float, video_duration_sec: float,
                          first: bool) -> Optional[Dict[str, str]]:
    """One segment as it arrives from a stream, cleaned like `polish_script_data` does: the
    same Khmer cleaning (zero Thai/foreign glyphs) and the same timecode rules, except the
    two that need the total count (the last segment's end is fixed when the stream ends).
    Returns None for a segment without speakable text."""
    if not isinstance(seg, dict):
        return None
    txt = _clean_spoken_khmer(seg.get("text", ""))
    if not txt:
        return None
    dur = max(1.0, float(video_duration_sec or 30.0))
    s_sec = parse_timecode_sec(str(seg.get("start", "00:00")).strip())
    e_sec = parse_timecode_sec(str(seg.get("end", "00:05")).strip())
    if first and s_sec > 1.0:
        s_sec = 0.0
    elif not first and s_sec - prev_end > 0.35:
        s_sec = prev_end
    s_sec = max(prev_end, min(dur - 0.5, s_sec))
    if e_sec <= s_sec + 0.4:
        e_sec = min(dur, s_sec + 4.0)
    e_sec = min(dur, max(s_sec + 0.5, e_sec))
    return {"start": format_timecode_precise(s_sec), "end": format_timecode_precise(e_sec), "text": txt}


class SegmentStreamParser:
    """Incremental reader of a streamed JSON script: `feed(chunk)` returns the segment objects
    completed by that chunk, in order (plan R7, T-G2).

    Segments are the objects of the array under a "segments" key at any depth, or of a root
    array of objects with "text". Chunks may split anywhere: inside a string, an escape or a
    multi-byte character (bytes are decoded incrementally). Text before the root value (a
    ```json fence) is skipped. An element that does not parse is skipped, not fatal: the
    caller still parses the whole text at the end."""

    def __init__(self):
        import codecs
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.text = ""
        self._pos = 0
        # open containers: [kind, start, is_element]; kind "{", "[" or "S" (a segments array)
        self._stack: List[list] = []
        self._in_string = False
        self._escape = False
        self._str_start = -1
        self._last_string = ""
        self._key = ""                       # the key whose value comes next ("" if none)
        self._done = False                   # the root value has closed
        self.count = 0

    def feed(self, chunk) -> List[Dict[str, Any]]:
        if isinstance(chunk, (bytes, bytearray)):
            chunk = self._decoder.decode(bytes(chunk))
        if not chunk:
            return []
        self.text += chunk
        out: List[Dict[str, Any]] = []
        t, i, n, st = self.text, self._pos, len(self.text), self._stack
        while i < n and not self._done:
            c = t[i]
            if self._in_string:
                if self._escape:
                    self._escape = False
                elif c == "\\":
                    self._escape = True
                elif c == '"':
                    self._in_string = False
                    if st and st[-1][0] == "{":
                        try:
                            self._last_string = json.loads(t[self._str_start:i + 1])
                        except ValueError:
                            self._last_string = ""
            elif c == '"':
                if st:
                    self._in_string = True
                    self._str_start = i
            elif c == "{":
                st.append(["{", i, bool(st) and st[-1][0] == "S"])
                self._key = ""
            elif c == "[":
                segments = not st or (st[-1][0] == "{" and self._key == "segments")
                st.append(["S" if segments else "[", i, False])
                self._key = ""
            elif c == ":":
                if st and st[-1][0] == "{":
                    self._key = self._last_string if isinstance(self._last_string, str) else ""
            elif c == ",":
                self._key = ""
            elif c in "}]" and st:
                kind, start, element = st.pop()
                self._key = ""
                if c == "}" and element:
                    seg = self._element(t[start:i + 1])
                    if seg is not None:
                        out.append(seg)
                if not st:
                    self._done = True
            i += 1
        self._pos = i
        self.count += len(out)
        return out

    def _element(self, raw: str) -> Optional[Dict[str, Any]]:
        try:
            obj = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(obj, dict) or "segments" in obj or "text" not in obj:
            return None
        return obj
