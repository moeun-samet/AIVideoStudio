"""2-Stage Smart Khmer Prompt Normalizer & Sequence Planner.

Stage 1 pre-parses messy, misspelled, or copy-paste-duplicated Khmer prompts (~0.4-0.8s via a
fast LLM, with an instant deterministic Khmer fallback) to:
  1. Remove accidental duplicate copy-pasted paragraphs/clauses.
  2. Fix common Khmer spelling & phonetic typos in context (e.g. 'ប្រាប' -> 'ប្រាប់',
     'បចែករំលែងក្រៅ' -> 'ចែករំលែកក្រោយ', 'លំអិត' -> 'លម្អិត').
  3. Extract explicit sequence instructions ('...សិន', 'ដំបូង', 'មុន', 'ចាំ...ក្រោយ')
     into ordered chronological steps aligned to video timestamps [start..end].
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.core.logger import app_logger
from src.utils.script_utils import (
    format_sec_timecode,
    parse_timecode_sec,
    sanitize_khmer_only,
)

# Frequent casual / phonetic Khmer & English typing errors ordered longest-first (regex-safe)
_KHMER_TYPO_FIXES: Tuple[Tuple[str, str, str], ...] = (
    (r"បចែករំលែងក្រៅ|ចែករំលែងក្រៅ|ចែករំលែកក្រៅ", "ចែករំលែកក្រោយ", "ចែករំលែងក្រៅ → ចែករំលែកក្រោយ"),
    (r"បចែករំលែង|ចែករំលែង|បចែករំលែក", "ចែករំលែក", "ចែករំលែង → ចែករំលែក"),
    (r"និងតែនៅក្នុងប្រាប(?!់)", "ប៉ុន្តែនៅក្នុងវីដេអូសូមប្រាប់", "ប្រាប → ប្រាប់"),
    (r"ចូលអ្នកនិយាយ", "សូមអ្នកនិយាយ", "ចូលអ្នក → សូមអ្នក"),
    (r"លំអិតវា(?:ឱ្យ|អោយ)ល្អ", "លម្អិតឱ្យបានល្អ", "លំអិត → លម្អិត"),
    (r"លំអិត", "លម្អិត", "លំអិត → លម្អិត"),
    (r"ប្រាប(?!់)|ប្រាប់់+", "ប្រាប់", "ប្រាប → ប្រាប់"),
    (r"ស្ដាប(?!់)", "ស្ដាប់", "ស្ដាប → ស្ដាប់"),
    (r"សំលេង", "សំឡេង", "សំលេង → សំឡេង"),
    (r"អោយ", "ឱ្យ", "អោយ → ឱ្យ"),
    (r"ខ្ញ(?=បង្រៀន|ចង់|នឹង|សូម|បាទ)", "ខ្ញុំ", "ខ្ញ → ខ្ញុំ"),
    (r"\bexplane\b", "explain", "explane → explain"),
    (r"\bsumarize\b|\bsummarizee\b", "summarize", "sumarize → summarize"),
    (r"\btutrial\b|\btutorail\b", "tutorial", "tutrial → tutorial"),
    (r"\bintroduc\b|\bintroduse\b", "introduce", "introduse → introduce"),
    (r"\bpros\s*&\s*cons\b", "pros and cons", "pros & cons"),
)


_KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")


def _normalize_digits(text: str) -> str:
    """Convert Khmer Unicode digits (០-៩) to ASCII digits (0-9) for reliable timecode parsing."""
    return (text or "").translate(_KHMER_DIGITS)


def _tc_str_to_sec(tc: str) -> float:
    parts = [int(p) for p in re.split(r"[:：]", tc.strip()) if p.isdigit()]
    if len(parts) == 2:
        return parts[0] * 60.0 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600.0 + parts[1] * 60.0 + parts[2]
    if len(parts) == 1:
        return float(parts[0])
    return 0.0


def extract_explicit_timestamp_cues(raw_goal: str, video_duration_sec: float) -> List[Dict[str, Any]]:
    """Extract explicit minute/second instructions from ANY user prompt across all video types.

    Supports formats such as:
      - `00:00 - 00:15 និយាយពី...` / `0:15–0:35: ...` / `[00:15 -> 00:35] ...`
      - `ចាប់ពី 0:10 ដល់ 0:30 ត្រូវនិយាយ...` / `នាទី 0:20 ទៅ 0:45 ...`
      - `នាទីទី 1:10 ...` / `នៅវិនាទី 15 ...` / `at 00:25 ...`
      - Both ASCII digits (`0-9`) and Khmer digits (`០-៩`).
    """
    dur = max(6.0, float(video_duration_sec or 60.0))
    txt = _normalize_digits(str(raw_goal or "").strip())
    if not txt:
        return []

    tc_pat = r"\d{1,2}[:：]\d{2}(?:[:：]\d{2})?"
    range_re = re.compile(
        rf"(?:\[)?(?:ចាប់ពី|ពី|នៅ|នាទីទី|នាទី|ម៉ោង|at|from|between)?\s*({tc_pat})\s*"
        rf"(?:-|–|—|->|ដល់|ទៅ|to)\s*"
        rf"(?:នាទីទី|នាទី|ចុងវីដេអូ)?\s*({tc_pat}|ចុង(?:វីដេអូ)?|end)?(?:\])?\s*[:៖\-]?\s*",
        flags=re.IGNORECASE,
    )
    single_tc_re = re.compile(
        rf"(?:នៅ|ត្រង់|ចាប់ពី|នាទីទី|នាទី|ម៉ោង|at|minute|min)\s*({tc_pat})\s*[:៖\-]?\s*"
        rf"|(?:\b({tc_pat})\s*(?=[\u1780-\u17FFa-zA-Z]))",
        flags=re.IGNORECASE,
    )
    sec_re = re.compile(
        r"(?:\[)?(?:នៅ|ចាប់ពី|ត្រង់|ពី|at|from)?\s*(?:វិនាទី(?:ទី)?\s*(\d{1,4})|(\d{1,4})\s*(?:s|sec|secs|seconds?)\b)"
        r"(?:\s*(?:-|–|—|->|ដល់|ទៅ|to)\s*(?:វិនាទី(?:ទី)?\s*)?(?:(\d{1,4})\s*(?:s|sec|secs|seconds?)?\b|(ចុង(?:វីដេអូ)?|end)))?(?:\])?\s*[:៖\-]?\s*",
        flags=re.IGNORECASE,
    )

    spans: List[Tuple[int, int, float, Optional[float]]] = []
    for m in range_re.finditer(txt):
        s_sec = _tc_str_to_sec(m.group(1))
        g2 = (m.group(2) or "").strip().lower()
        if not g2:
            continue
        e_sec = dur if g2 in ("ចុង", "ចុងវីដេអូ", "end") else _tc_str_to_sec(g2)
        if e_sec <= s_sec:
            e_sec = None
        spans.append((m.start(), m.end(), s_sec, e_sec))

    def _overlaps(pos: int) -> bool:
        return any(a <= pos < b for a, b, _, _ in spans)

    for m in sec_re.finditer(txt):
        if _overlaps(m.start()):
            continue
        s_raw = m.group(1) or m.group(2)
        if not s_raw:
            continue
        s_sec = float(int(s_raw))
        e_sec: Optional[float] = None
        if m.group(3):
            e_sec = float(int(m.group(3)))
        elif m.group(4):
            e_sec = dur
        spans.append((m.start(), m.end(), s_sec, e_sec))

    for m in single_tc_re.finditer(txt):
        if _overlaps(m.start()):
            continue
        tc_val = m.group(1) or m.group(2)
        if not tc_val:
            continue
        spans.append((m.start(), m.end(), _tc_str_to_sec(tc_val), None))

    spans.sort(key=lambda x: x[0])
    if not spans:
        return []

    cues: List[Dict[str, Any]] = []
    for i, (_st, end_pos, s_sec, e_sec) in enumerate(spans):
        next_start_pos = spans[i + 1][0] if i + 1 < len(spans) else len(txt)
        body = txt[end_pos:next_start_pos].strip(" \t\r\n.,;។-|->")
        # Strip trailing connector conjunctions left right before next timestamp cue
        body = re.sub(r"(?:\s+(?:ហើយ|និង|បន្ទាប់មក|រួច|ចំណែក|and|then))+$", "", body, flags=re.IGNORECASE).strip(" ។.,")
        if not body:
            body = f"អត្ថាធិប្បាយឈុតម៉ោង {format_sec_timecode(s_sec)}"
        cues.append({
            "start_s": max(0.0, min(dur - 0.5, s_sec)),
            "end_s": None if e_sec is None else max(0.5, min(dur, e_sec)),
            "instruction": sanitize_khmer_only(body),
            "pinned": True,
        })

    # Sort chronologically and resolve missing ends + fill unpinned gaps smoothly
    cues.sort(key=lambda c: c["start_s"])
    for i, c in enumerate(cues):
        if c["end_s"] is None or c["end_s"] <= c["start_s"]:
            c["end_s"] = cues[i + 1]["start_s"] if i + 1 < len(cues) else dur
            if c["end_s"] <= c["start_s"]:
                c["end_s"] = min(dur, c["start_s"] + 4.0)

    steps: List[Dict[str, Any]] = []
    cur = 0.0
    for c in cues:
        s_s = max(cur, c["start_s"])
        e_s = max(s_s + 0.8, min(dur, c["end_s"]))
        if s_s - cur >= 2.5:
            steps.append({
                "order": len(steps) + 1,
                "phase": "បើកក្បាល" if cur < 0.5 else "បន្ថែម",
                "start": format_sec_timecode(cur),
                "end": format_sec_timecode(s_s),
                "instruction": "បើកក្បាលណែនាំ ឬបន្តសាច់រឿងឱ្យស៊ីចង្វាក់នឹងអេក្រង់មុនចូលចំណុចបន្ទាប់",
                "pinned": False,
            })
        steps.append({
            "order": len(steps) + 1,
            "phase": "តាមម៉ោងកំណត់",
            "start": format_sec_timecode(s_s),
            "end": format_sec_timecode(e_s),
            "instruction": c["instruction"],
            "pinned": True,
        })
        cur = e_s

    if dur - cur >= 2.5:
        steps.append({
            "order": len(steps) + 1,
            "phase": "បិទបញ្ចប់",
            "start": format_sec_timecode(cur),
            "end": format_sec_timecode(dur),
            "instruction": "សង្ខេប និងបិទបញ្ចប់វីដេអូឱ្យបានរលូនតាមសាច់រឿង",
            "pinned": False,
        })
    elif steps:
        steps[-1]["end"] = format_sec_timecode(dur)
    return steps


def _strip_exact_halves(text: str) -> Tuple[str, bool]:
    """Detect accidental double-paste (A + A) even when joined with no space."""
    s = text.strip()
    n = len(s)
    if n < 24:
        return s, False
    half = n // 2
    for delta in (0, -1, 1, -2, 2):
        split = half + delta
        if split <= 10 or split >= n - 10:
            continue
        left = s[:split].strip()
        right = s[split:].strip(" \t\r\n.,។")
        left_cmp = left.strip(" \t\r\n.,។")
        if left_cmp and right and (left_cmp == right or (len(left_cmp) > 25 and right.startswith(left_cmp[:25]) and left_cmp.startswith(right[:25]))):
            return left, True
    return s, False


def deduplicate_and_clean_goal(raw_goal: str) -> Tuple[str, List[str]]:
    """Remove accidental copy-paste duplicates and fix common casual Khmer spelling typos."""
    fixes: List[str] = []
    txt = sanitize_khmer_only(str(raw_goal or "").strip())
    if not txt:
        return "", fixes

    # 1. Strip full double-paste (e.g. paragraph pasted twice back-to-back)
    txt, was_halved = _strip_exact_halves(txt)
    if was_halved:
        fixes.append("លុបប្រយោគស្ទួន ២ ដង")

    # 2. Deduplicate repeated sentences separated by Khmer/Latin punctuation or newlines
    parts = [p.strip() for p in re.split(r"(?<=[។.!?\n])", txt) if p.strip()]
    deduped: List[str] = []
    seen = set()
    removed_dup = False
    for p in parts:
        key = re.sub(r"[\s។.,!?]+", "", p).lower()
        if key and key in seen and len(key) >= 12:
            removed_dup = True
            continue
        if key:
            seen.add(key)
        deduped.append(p)
    if removed_dup and "លុបប្រយោគស្ទួន ២ ដង" not in fixes:
        fixes.append("លុបឃ្លាស្ទួនចេញ")
    txt = " ".join(deduped).strip() if deduped else txt

    # 3. Apply common Khmer & English spelling/typo fixes (single regex pass per pattern)
    for pattern, right, note in _KHMER_TYPO_FIXES:
        new_txt, count = re.subn(pattern, right, txt, flags=re.IGNORECASE)
        if count > 0:
            txt = new_txt
            if note not in fixes and len(fixes) < 6:
                fixes.append(note)

    # 4. Pre-reorder explicit Khmer "...ប្រាប់ពី X សិន ចាំ/ទើប Y (ក្រោយ)" so smaller fast LLMs
    # always see the user's true Step 1 BEFORE Step 2 instead of top-to-bottom raw order!
    seq_match = re.search(
        r"(?:ប៉ុន្តែនៅក្នុងវីដេអូ|និងតែនៅក្នុង|នៅក្នុងវីដេអូ)?\s*(?:សូម)?ប្រាប់ពី([^។]+?)សិន\s*(?:រួច)?(?:ចាំ|ហើយចាំ|ទើប)?\s*(?:និយាយ|ចែករំលែក|បន្ត)([^។]*)",
        txt,
    )
    if seq_match:
        first_part = seq_match.group(1).strip(" ។.,")
        prefix_body = txt[:seq_match.start()].strip(" ។.,")
        extra_tail = seq_match.group(2).replace("ក្រោយ", "").strip(" ។.,")
        second_part = " ".join(x for x in (prefix_body, extra_tail) if x).strip()
        if first_part and second_part:
            txt = f"ដំបូង (ជំហានទី ១): សូមប្រាប់ពី{first_part}។ បន្ទាប់មក (ជំហានទី ២): {second_part}។"
            fixes.append("រៀបលំដាប់៖ ប្រាប់មុន (សិន) → ពន្យល់ក្រោយ")

    txt = re.sub(r"\s+", " ", txt).strip()
    return txt, fixes


def _polish_plan_steps(
    raw_steps: Any,
    video_duration_sec: float,
    fallback_goal: str,
) -> List[Dict[str, Any]]:
    dur = max(6.0, float(video_duration_sec or 30.0))
    steps: List[Dict[str, Any]] = []
    if isinstance(raw_steps, list):
        for idx, item in enumerate(raw_steps):
            if not isinstance(item, dict):
                continue
            instr = sanitize_khmer_only(str(item.get("instruction") or "").strip())
            if not instr:
                continue
            phase = sanitize_khmer_only(str(item.get("phase") or f"ជំហាន {idx + 1}").strip())
            steps.append({
                "order": len(steps) + 1,
                "phase": phase,
                "start": str(item.get("start") or "").strip(),
                "end": str(item.get("end") or "").strip(),
                "instruction": instr,
            })

    if not steps:
        steps = [
            {"order": 1, "phase": "ដំបូង", "start": "00:00", "end": format_sec_timecode(dur * 0.30), "instruction": fallback_goal},
            {"order": 2, "phase": "បន្ទាប់", "start": format_sec_timecode(dur * 0.30), "end": format_sec_timecode(dur * 0.85), "instruction": fallback_goal},
            {"order": 3, "phase": "បិទបញ្ចប់", "start": format_sec_timecode(dur * 0.85), "end": format_sec_timecode(dur), "instruction": "សង្ខេប និងគន្លឹះសំខាន់ៗ"},
        ]

    # Normalize timestamps cleanly end-to-end [00:00 -> dur]
    n = len(steps)
    prev_end = 0.0
    for idx, st in enumerate(steps):
        s_sec = parse_timecode_sec(st["start"]) if st["start"] else (dur * idx / n)
        e_sec = parse_timecode_sec(st["end"]) if st["end"] else (dur * (idx + 1) / n)
        if idx == 0:
            s_sec = 0.0
        else:
            s_sec = prev_end
        if idx == n - 1:
            e_sec = dur
        else:
            min_e = min(dur - 1.0, s_sec + max(3.0, dur * 0.14))
            max_e = dur - max(2.0, (n - idx - 1) * 3.0)
            if e_sec < min_e or e_sec > max_e:
                e_sec = s_sec + (dur - s_sec) / max(1, (n - idx))
            e_sec = max(min_e, min(max_e, e_sec))
        st["start"] = format_sec_timecode(s_sec)
        st["end"] = format_sec_timecode(e_sec)
        st["order"] = idx + 1
        prev_end = e_sec
    return steps


def _tone_closing_instruction(tone: str) -> str:
    t = (tone or "").lower()
    if any(k in t for k in ("story", "សម្រាយ", "និទាន")):
        return "បិទបញ្ចប់សាច់រឿងឱ្យមានអារម្មណ៍ជក់ចិត្ត និងចងចាំ"
    if any(k in t for k in ("marketing", "review", "ផ្សព្វផ្សាយ", "ទាក់ទាញ")):
        return "សង្ខេបអត្ថប្រយោជន៍ខ្លាំងបំផុត និង Call-to-Action"
    if any(k in t for k in ("formal", "ផ្លូវការ", "ព័ត៌មាន")):
        return "សង្ខេបខ្លឹមសារសំខាន់ៗប្រកបដោយភាពផ្លូវការ"
    if any(k in t for k in ("fun", "សប្បាយ", "កំប្លែង")):
        return "បិទបញ្ចប់បែបរស់រវើក និងរួសរាយជាមួយអ្នកទស្សនា"
    return "សង្ខេប និងគន្លឹះប្រើប្រាស់ល្អៗប្រចាំថ្ងៃ"


def heuristic_prompt_plan(raw_goal: str, video_duration_sec: float = 60.0, tone: str = "") -> Dict[str, Any]:
    """Instant offline fallback normalizer, timestamp cue extractor, and bilingual sequence detector."""
    cleaned, fixes = deduplicate_and_clean_goal(raw_goal)
    dur = max(6.0, float(video_duration_sec or 30.0))

    # Priority 1: Explicit user minute/second timestamp instructions (Khmer or English)
    ts_steps = extract_explicit_timestamp_cues(cleaned, dur)
    if ts_steps:
        if "កំណត់តាមម៉ោង/នាទីក្នុង Prompt ១០០%" not in fixes:
            fixes.append("កំណត់តាមម៉ោង/នាទីក្នុង Prompt ១០០%")
        return {
            "normalized_goal": cleaned,
            "sequence_steps": ts_steps,
            "detected_fixes": fixes,
            "has_timestamp_pins": True,
            "source": "timestamp_cues",
        }

    # Priority 2: Look for explicit Khmer or English sequential steps
    norm_seq = re.search(r"ដំបូង\s*\(ជំហានទី\s*១\):\s*([^។]+)[។.]\s*បន្ទាប់មក\s*\(ជំហានទី\s*២\):\s*(.+)", cleaned)
    seq_match = re.search(
        r"(?:សូម)?ប្រាប់ពី([^។]+?)សិន\s*(?:រួច)?(?:ចាំ|ហើយចាំ|ទើប)?(?:និយាយ|ចែករំលែក|បន្ត)([^។]*)",
        cleaned,
    )
    en_seq = re.search(
        r"\bfirst[,:\s]+([^.;]+?)[.;,]?\s*(?:and\s+)?then[,:\s]+([^.;]+)(?:[.;,]?\s*(?:and\s+)?(?:finally|lastly)[,:\s]+(.+))?",
        cleaned,
        flags=re.IGNORECASE,
    )
    closing_instr = _tone_closing_instruction(tone)
    if norm_seq or seq_match:
        if norm_seq:
            first_inst = norm_seq.group(1).strip(" ។.,")
            second_topic = norm_seq.group(2).strip(" ។.,")
        else:
            first_topic = seq_match.group(1).strip()
            prefix_body = cleaned[:seq_match.start()].strip(" ។.,")
            second_extra = seq_match.group(2).replace("ក្រោយ", "").strip(" ។.,")
            first_inst = f"ដំបូងបង្ហាញពី{first_topic} ជាជំហានៗឱ្យច្បាស់លាស់"
            second_topic = " ".join(x for x in (prefix_body, second_extra) if x).strip() or cleaned
        if "រៀបលំដាប់៖ ប្រាប់មុន (សិន) → ពន្យល់ក្រោយ" not in fixes:
            fixes.append("រៀបលំដាប់៖ ប្រាប់មុន (សិន) → ពន្យល់ក្រោយ")
        split1 = dur * 0.28
        split2 = dur * 0.85
        raw_steps = [
            {
                "order": 1,
                "phase": "ដំបូង",
                "start": "00:00",
                "end": format_sec_timecode(split1),
                "instruction": first_inst,
            },
            {
                "order": 2,
                "phase": "បន្ទាប់",
                "start": format_sec_timecode(split1),
                "end": format_sec_timecode(split2),
                "instruction": f"បន្ទាប់មកពន្យល់លម្អិត៖ {second_topic}",
            },
            {
                "order": 3,
                "phase": "បិទបញ្ចប់",
                "start": format_sec_timecode(split2),
                "end": format_sec_timecode(dur),
                "instruction": closing_instr,
            },
        ]
        norm_goal = f"១) {raw_steps[0]['instruction']} ២) {raw_steps[1]['instruction']}"
    elif en_seq:
        p1 = en_seq.group(1).strip(" .,;")
        p2 = en_seq.group(2).strip(" .,;")
        p3 = (en_seq.group(3) or closing_instr).strip(" .,;")
        if "រៀបលំដាប់តាម First → Then" not in fixes:
            fixes.append("រៀបលំដាប់តាម First → Then")
        split1 = dur * 0.30
        split2 = dur * 0.80
        raw_steps = [
            {"order": 1, "phase": "ដំបូង", "start": "00:00", "end": format_sec_timecode(split1), "instruction": p1},
            {"order": 2, "phase": "បន្ទាប់", "start": format_sec_timecode(split1), "end": format_sec_timecode(split2), "instruction": p2},
            {"order": 3, "phase": "បិទបញ្ចប់", "start": format_sec_timecode(split2), "end": format_sec_timecode(dur), "instruction": p3},
        ]
        norm_goal = f"1) {p1} -> 2) {p2} -> 3) {p3}"
    else:
        split1 = dur * 0.25
        split2 = dur * 0.85
        raw_steps = [
            {"order": 1, "phase": "ដំបូង", "start": "00:00", "end": format_sec_timecode(split1), "instruction": f"បើកក្បាលតាមទម្រង់សំឡេង៖ {cleaned}"},
            {"order": 2, "phase": "បន្ទាប់", "start": format_sec_timecode(split1), "end": format_sec_timecode(split2), "instruction": cleaned},
            {"order": 3, "phase": "បិទបញ្ចប់", "start": format_sec_timecode(split2), "end": format_sec_timecode(dur), "instruction": closing_instr},
        ]
        norm_goal = cleaned

    return {
        "normalized_goal": norm_goal,
        "sequence_steps": _polish_plan_steps(raw_steps, dur, cleaned),
        "detected_fixes": fixes or ["រៀបចំគោលបំណងរួចរាល់"],
        "source": "heuristic",
    }


def build_smart_prompt_parser_messages(
    cleaned_goal: str,
    tone: str,
    video_duration_sec: float,
    visual_context: str = "",
) -> Tuple[str, str]:
    """Build Stage-1 Fast AI Pre-Parser messages."""
    dur = max(6.0, float(video_duration_sec or 30.0))
    dur_fmt = format_sec_timecode(dur)
    sys_msg = (
        "You are a Universal Bilingual (Khmer + English) Prompt Normalization & Video Sequencing Assistant (Stage 1 Pre-Parser) for ANY video genre "
        "(Tutorial, Storytelling/Movie Recap, Product Review, News/Formal, Sharing Tips, Vlog, Comedy).\n"
        "The creator may write their prompt in **Khmer**, **English**, or **Mixed Khmer+English** — including casual spelling, abbreviations, "
        "copy-pasted duplicates, explicit timestamps, or out-of-order sentences.\n"
        "YOUR JOB:\n"
        "1. Understand the creator's TRUE intent 100% whether written in English, Khmer, or mixed Khmer+English across ANY selected Tone, "
        "fixing accidental spelling/phonetic typos (both Khmer like 'ប្រាប'->'ប្រាប់', 'លំអិត'->'លម្អិត' and casual English typos).\n"
        "2. Remove duplicated sentences/phrases cleanly.\n"
        "3. EXPLICIT TIMESTAMP PRIORITY (NON-NEGOTIABLE): If the prompt specifies what to say at ANY specific minute/second "
        "(e.g. '00:00-00:15', 'from 0:15 to 0:45', 'at 15s', 'នាទី 0:20 ដល់ 0:45', 'វិនាទីទី 10'), preserve those EXACT [start -> end] timestamps and instructions "
        "in sequence_steps, while filling any remaining uncovered time slots smoothly from 00:00 to total duration!\n"
        "4. SEQUENCE ORDERING: If no timestamps are given, obey order cues in Khmer ('...សិន ចាំ...ក្រោយ', 'ដំបូង') or English ('First... then... finally...', 'Step 1... Step 2...').\n"
        "5. Express the normalized plan clearly in pure Cambodian Khmer Unicode (ក–អ) + essential English technical/brand terms. ZERO Thai/Lao/Chinese/Burmese characters!\n"
        "6. Output strictly valid JSON with exact keys: normalized_goal, detected_fixes, sequence_steps (2 to 6 ordered steps covering 00:00 to total duration)."
    )
    ctx_block = f"\n\nVIDEO VISUAL ANCHORS:\n{visual_context[:900]}" if visual_context else ""
    usr_msg = f"""Raw User Prompt:
{cleaned_goal}

Tone: {tone}
Total Video Duration: {dur_fmt} ({int(round(dur))}s){ctx_block}

Return strictly valid JSON:
{{
  "normalized_goal": "ប្រយោគគោលដៅដែលបានកែអក្ខរាវិរុទ្ធ និងរៀបលំដាប់ត្រឹមត្រូវ ១០០%",
  "detected_fixes": ["កែអក្ខរាវិរុទ្ធ ...", "រៀបលំដាប់៖ ... មុន → ... ក្រោយ"],
  "sequence_steps": [
    {{"order": 1, "phase": "ដំបូង", "start": "00:00", "end": "00:17", "instruction": "អ្វីដែលត្រូវនិយាយមុនគេ (ដំបូង)..."}},
    {{"order": 2, "phase": "បន្ទាប់", "start": "00:17", "end": "00:46", "instruction": "អ្វីដែលត្រូវនិយាយលម្អិតបន្ទាប់..."}},
    {{"order": 3, "phase": "បិទបញ្ចប់", "start": "00:46", "end": "{dur_fmt}", "instruction": "សង្ខេប និងគន្លឹះប្រចាំថ្ងៃ"}}
  ]
}}"""
    return sys_msg, usr_msg


def _parse_json_safe(raw_text: str) -> Optional[Dict[str, Any]]:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text or "", flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _finalize_llm_plan(
    parsed: Dict[str, Any],
    base_fixes: List[str],
    cleaned_goal: str,
    dur: float,
    source_tag: str,
) -> Dict[str, Any]:
    norm_goal = sanitize_khmer_only(str(parsed.get("normalized_goal") or cleaned_goal).strip())
    llm_fixes = [
        sanitize_khmer_only(str(x).strip())
        for x in (parsed.get("detected_fixes") or [])
        if str(x or "").strip()
    ]
    merged_fixes: List[str] = []
    for f in base_fixes + llm_fixes:
        if f and f not in merged_fixes:
            merged_fixes.append(f)
    steps = _polish_plan_steps(parsed.get("sequence_steps"), dur, norm_goal)
    return {
        "normalized_goal": norm_goal or cleaned_goal,
        "sequence_steps": steps,
        "detected_fixes": merged_fixes[:5] or ["រៀបលំដាប់ Prompt ស្វ័យប្រវត្តិ"],
        "source": source_tag,
    }


def plan_smart_prompt(
    raw_goal: str,
    video_duration_sec: float = 60.0,
    tone: str = "",
    visual_context: str = "",
    groq_api_key: str = "",
    gemini_api_key: str = "",
) -> Dict[str, Any]:
    """Run Stage-1 Smart Prompt Understanding (~0.5s with Groq/Gemini, instant fallback offline)."""
    cleaned_goal, base_fixes = deduplicate_and_clean_goal(raw_goal)
    if not cleaned_goal:
        return {"normalized_goal": "", "sequence_steps": [], "detected_fixes": [], "source": "empty"}

    dur = max(6.0, float(video_duration_sec or 30.0))
    # Always honor explicit user timestamp cues deterministically first so minute-by-minute
    # commands never drift or get overwritten by an LLM summary.
    explicit_ts = extract_explicit_timestamp_cues(cleaned_goal, dur)
    if explicit_ts:
        if "កំណត់តាមម៉ោង/នាទីក្នុង Prompt ១០០%" not in base_fixes:
            base_fixes.append("កំណត់តាមម៉ោង/នាទីក្នុង Prompt ១០០%")
        return {
            "normalized_goal": cleaned_goal,
            "sequence_steps": explicit_ts,
            "detected_fixes": base_fixes,
            "has_timestamp_pins": True,
            "source": "timestamp_cues",
        }

    sys_msg, usr_msg = build_smart_prompt_parser_messages(cleaned_goal, tone, dur, visual_context)

    if groq_api_key and groq_api_key.strip():
        headers = {
            "Authorization": f"Bearer {groq_api_key.strip()}",
            "Content-Type": "application/json",
        }
        for model_id in ("openai/gpt-oss-20b", "llama-3.1-8b-instant", "llama-3.3-70b-versatile"):
            payload: Dict[str, Any] = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": usr_msg},
                ],
                "temperature": 0.15,
                "max_completion_tokens": 1200,
            }
            if "gpt-oss" in model_id:
                payload["reasoning_effort"] = "low"
            try:
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=14,
                )
                if resp.status_code == 200:
                    parsed = _parse_json_safe(resp.json()["choices"][0]["message"]["content"])
                    if parsed and parsed.get("sequence_steps"):
                        return _finalize_llm_plan(parsed, base_fixes, cleaned_goal, dur, f"groq:{model_id}")
            except Exception as exc:
                app_logger.debug(f"Smart prompt parser note ({model_id}): {exc}")

    if gemini_api_key and gemini_api_key.strip():
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=gemini_api_key.strip(), http_options=types.HttpOptions(timeout=20000))
            for gm in ("gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    resp = client.models.generate_content(
                        model=gm,
                        contents=[usr_msg],
                        config=types.GenerateContentConfig(
                            system_instruction=sys_msg,
                            response_mime_type="application/json",
                            temperature=0.15,
                        ),
                    )
                    parsed = _parse_json_safe(resp.text or "")
                    if parsed and parsed.get("sequence_steps"):
                        return _finalize_llm_plan(parsed, base_fixes, cleaned_goal, dur, f"gemini:{gm}")
                except Exception:
                    continue
        except Exception as exc:
            app_logger.debug(f"Gemini smart prompt parser note: {exc}")

    return heuristic_prompt_plan(raw_goal, dur, tone=tone)


def format_plan_for_generator(plan: Optional[Dict[str, Any]]) -> str:
    """Render structured Stage-1 PromptPlan into strict chronological instructions for Stage-2."""
    if not isinstance(plan, dict):
        return ""
    steps = plan.get("sequence_steps") or []
    norm_goal = str(plan.get("normalized_goal") or "").strip()
    if not steps:
        return norm_goal
    lines = []
    if norm_goal:
        lines.append(f"Normalized Goal: {norm_goal}")
    lines.append("STRICT CHRONOLOGICAL OUTLINE (OBEY THIS EXACT STEP ORDER — DO NOT REORDER):")
    for st in steps:
        lines.append(
            f"- STEP {st.get('order', '?')} ({st.get('phase', '')}) [{st.get('start', '00:00')} -> {st.get('end', '00:10')}]: "
            f"{st.get('instruction', '')}"
        )
    return "\n".join(lines)
