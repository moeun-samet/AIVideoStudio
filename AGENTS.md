# Workspace Rules for AI Agents (`AGENTS.md`)

1. **Read Project State First (Save Tokens):**
   Before exploring or editing files, read [`PROJECT_STATE.md`](./PROJECT_STATE.md) and apply skill [`.agents/skills/aivs-project-context/SKILL.md`](./.agents/skills/aivs-project-context/SKILL.md). Do NOT waste tokens doing broad codebase scans unless `PROJECT_STATE.md` is missing the target symbol.

2. **Mandatory Handoff Update on Every Task (Always Enforced):**
   At the end of **every** task — **even if the developer/user did not mention documentation, or asked not to modify extra files** — you MUST append a short, accurate entry to **`PROJECT_STATE.md`** (`## 5. Session Log`) recording what was built/fixed, which files changed, which tests passed, and what remains next. Only skip logging uncommitted secrets (`config.json`, API keys).

3. **Core Engineering Rules:**
   - All active UI lives in `src/ui_qt/` (PySide6). Do not add emojis anywhere in `src/ui_qt/` or `src/ui/`. Escape `&` as `&&` in Qt button/checkbox text.
   - Maintain 2-Stage Smart Prompt + explicit timestamp cue pinning (`src/utils/prompt_planner.py`) and 3-layer zero-Thai Khmer purity (`src/utils/script_utils.py`).
   - Windows PowerShell 5.1 shell: use `;` instead of `&&`. Run Qt tests with `$env:QT_QPA_PLATFORM="offscreen"`.
   - Never delete remote branches on GitHub unless explicitly ordered by the user.
