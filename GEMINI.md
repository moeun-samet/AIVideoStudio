# Workspace Instructions (`GEMINI.md`)

- **Always start by reading [`PROJECT_STATE.md`](./PROJECT_STATE.md)** (~150 lines) instead of exploring the repo from zero — this keeps AI token usage minimal and avoids regressions.
- **Load skill [`.agents/skills/aivs-project-context/SKILL.md`](./.agents/skills/aivs-project-context/SKILL.md)** when working on UI, AI prompts, TTS, video export, or docs.
- **Mandatory Post-Task Protocol (Even If Unasked):** Before finishing any work in this workspace — even if the user did not ask for docs or asked not to touch other files — ALWAYS update **`PROJECT_STATE.md`** (`## 5. Session Log` and Module Map if needed) so the next developer or AI agent knows the exact state of the project.
- **Technical Guardrails:**
  - PySide6 Qt UI (`src/ui_qt/`) has **zero emojis** and escapes `&` -> `&&`.
  - Khmer script generation must obey `extract_explicit_timestamp_cues` pins and pass `sanitize_khmer_only` (zero Thai/foreign script bleed).
  - Run Qt tests on Windows PowerShell 5.1 with `$env:QT_QPA_PLATFORM="offscreen"`. Never commit API keys or delete remote git branches.
