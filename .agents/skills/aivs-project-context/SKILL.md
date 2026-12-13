---
name: aivs-project-context
description: Fast token-saving project context and mandatory handoff-update protocol for AI Video Studio (AIVideoStudio). Load at the start of any coding, UI, AI prompt, TTS, export, or docs task in this repository.
---

# AI Video Studio (`aivs-project-context`)

## 1. Purpose (Save Tokens & Keep Continuity)
Instead of re-scanning `src/` from scratch on every new conversation:
1. Read **`PROJECT_STATE.md`** at the repository root first (~150 lines).
2. Jump straight to the mapped module in the **Fast Module Map** (`src/ui_qt/`, `src/utils/prompt_planner.py`, `src/utils/script_utils.py`, `src/services/*`).

## 2. Key Technical Rules for This Repo
- **UI Framework:** PySide6 in `src/ui_qt/` (`src/ui/` is legacy — do not add new features there).
- **Zero Emojis in UI:** Never place emojis in `src/ui_qt/` or `src/ui/` labels, tooltips, or presets; tests enforce this.
- **Qt Ampersands:** Escape `&` as `&&` in `QPushButton` / `QCheckBox` / `W.Segmented` text.
- **Prompt & Script Pipeline (`Stage 1 -> Stage 2`):**
  - Stage 1 (`src/utils/prompt_planner.py`): Extracts explicit timestamp cues (`extract_explicit_timestamp_cues`), fixes typos, removes accidental duplicate pastes, and orders narrative steps for ANY genre.
  - Stage 2 (`src/utils/script_utils.py` + `src/services/groq_service.py` / `gemini_service.py`): Generates Khmer voiceover matching video visuals, pinned timestamps, and 3-layer zero-Thai / zero-foreign-script guard (`sanitize_khmer_only`).
- **Voice & Export:** `src/services/vocpm_service.py` handles Microsoft Edge Neural TTS (`km-KH-SreymomNeural`, `km-KH-PisethNeural`) + VoxCPM; `src/services/studio_export.py` preserves `<source_stem>_ai.mp4` naming.
- **Headless Tests on Windows PowerShell 5.1:**
  ```powershell
  $env:QT_QPA_PLATFORM="offscreen"; python -m pytest tests/test_qt_ai_voice_panels.py tests/test_qt_shell.py tests/test_qt_app.py tests/test_qt_theme.py tests/test_core_timecode.py tests/test_studio_export.py tests/test_tts_engine.py -q
  ```
- **Secrets:** Never read/paste real API keys into `.md` or tracked files; keys live in `%LOCALAPPDATA%\AIVideoStudio\config.json` (gitignored).

## 3. MANDATORY End-of-Task Action (No Exceptions)
Before finishing ANY task in this repo — even if the user or developer did not ask for documentation, or explicitly asked for only a quick code fix — you **MUST** update **`PROJECT_STATE.md`**:
1. Prepend a concise entry under **`## 5. Session Log`** with date, files changed, verified tests/checks, and any remaining work.
2. Update **`## 2. Fast Module Map`** or **`## 3. Non-Negotiable Code & UI Invariants`** if you added modules or rules.
3. Also update **`README.md`** whenever user-facing setup, build steps, or core features change.
