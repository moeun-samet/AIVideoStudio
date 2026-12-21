# AI Video Studio (`AIVideoStudio`) — Project State Ledger

> **Token-Saver Rule for AI Agents & Developers:** Read this file FIRST (~5 KB) instead of scanning the entire repository.
> **Mandatory Update Rule:** BEFORE finishing ANY task (even a small fix, even if the user did not ask or said not to touch extra files), you MUST update the **Last Updated**, **Done / Current Milestones**, and **Session Log** sections below with what you changed, tested, and committed.

---

## 1. Snapshot (Current Progress)

- **Project Name:** AI Video Studio (Khmer AI Screen-Recording Voiceover & Studio Editor)
- **Active Architecture:** PySide6 Home window + Qt Timeline Editor (`src/ui_qt/`) — the CustomTkinter UI (`src/ui/`) was removed in Phase 6b
- **Primary Branches:** `develop` (active work) & `main` (merged production baseline) — **NEVER delete remote branches**
- **Figma UI/UX Source of Truth:** https://www.figma.com/design/qEisCm82McaTdayC5Ed1fk (3 pages: Design Tokens, Editor Workspace, Panels & Flows)
- **Default TTS Engine:** Microsoft Edge Neural TTS (`km-KH-SreymomNeural`, `km-KH-PisethNeural`) via `src/services/vocpm_service.py`
- **Optional Voice Cloning:** Local VoxCPM daemon (`VoxCPM/` + Setting panel installer)

---

## 2. Fast Module Map (`Where Everything Lives`)

| Path | Responsibility |
| :--- | :--- |
| `main.py` | App entrypoint; launches PySide6 Qt Studio (`src/ui_qt/app.py`) |
| `src/core/config.py` | Persistent user config (`%LOCALAPPDATA%\AIVideoStudio\config.json` — gitignored) |
| `src/utils/prompt_planner.py` | **Stage 1 Smart Prompt**: typo repair, dedup, Khmer/ASCII explicit timestamp cue extraction (`extract_explicit_timestamp_cues`), and multi-genre sequence planning |
| `src/utils/script_utils.py` | **Stage 2 Script Builder & Guard**: multi-genre Khmer prompts, explicit timestamp pin enforcement, 3-layer Zero-Thai/Foreign-script sanitizer (`_FOREIGN_SCRIPT_RE`, `sanitize_khmer_only`) |
| `src/services/groq_service.py` | Groq Vision + LLM screen OCR & timed script generation (uses `prompt_planner` + `script_utils`) |
| `src/services/gemini_service.py` | Gemini Vision + LLM script generation fallback |
| `src/services/vocpm_service.py` | Edge Neural TTS (`edge-tts` WS + async pool) & VoxCPM daemon bridge (no Google Translate audio mixing) |
| `src/services/media_indexer.py` | FFmpeg clip probing, thumbnails, waveform peaks (`_safe_replace` Windows retry) |
| `src/services/studio_export.py` | Final MP4 rendering (`export_jobs.py`), subtitle burn-in (`subtitle_renderer.py`), cute mascot sync, ducked audio mix (`narration_mixer.py`) |
| `src/services/clone_voices.py` | Cloned voices: the dict a project stores (`voice_for`), repair of old ones, adding a sample |
| `src/services/storage_cleaner.py` | Cleanup cache/temp renders (`%LOCALAPPDATA%\AIVideoStudio\`) |
| `src/ui_qt/editor_window.py` | Main Qt Editor shell, timeline playback, dockable panels, Full-Page Settings navigation, Smart Prompt preview, export naming (`<source_stem>_ai.mp4`) |
| `src/ui_qt/shell.py` | The running app: Home window and one editor in turns (open, back to Projects, locks) |
| `src/ui_qt/home/` | Home window: `window.py` (sidebar, pages), `library_page.py` (project cards), `voices_page.py` (cloned voices), `settings_page.py`, `guide_page.py`, `thumbs.py` (card pictures) |
| `src/core/library.py` | Library items, filters, favourite / category / delete over `projects.json` (no Qt) |
| `src/ui_qt/panels/ai.py` | Goal & Video Purpose presets, Smart Prompt toggle + Preview Plan card, AI script controls |
| `src/ui_qt/panels/voice.py` | Khmer Neural voice selector, speed slider, Clone tab & sample preview |
| `src/ui_qt/panels/settings.py` | Full-Page Settings view: API keys (Groq/Gemini), custom UI theme colors, storage cleaner, VoxCPM installer |
| `src/ui_qt/settings_controller.py` & `engine_install.py` | What Settings does, for the editor and Home: save `config.json`, key tests, theme, storage, clone engine install |
| `src/ui_qt/wheel_guard.py` & `widgets.py` | Shared Qt controls + global `WheelScrollGuard` (blocks accidental slider/combo wheel changes) |
| `tests/` | Automated PySide6 + unit tests (`QT_QPA_PLATFORM=offscreen`) |

---

## 3. Non-Negotiable Code & UI Invariants

1. **Zero Emojis in UI Code:** `src/ui_qt/` must contain **zero Unicode emojis**. Use vector icons / Qt styles (`tests/` checks this).
2. **Qt Mnemonic Escaping:** Always write `&&` in `QPushButton`, `QCheckBox`, or segmented control labels when displaying literal `&`.
3. **Zero Foreign Script Leakage (Zero-Thai Guard):** Generated Khmer scripts/subtitles MUST pass `sanitize_khmer_only` with zero Thai (`\u0e00-\u0e7f`), Lao, or stray non-Khmer CJK characters.
4. **Universal Prompt & Timestamp Compliance:** Any prompt type (Tutorial, Sharing, Storytelling, Review, News, Comedy, etc.) + explicit time windows (`00:00 - 00:15`, Khmer numerals `០-៩`, `នាទី X ដល់ Y`, `វិនាទីទី X`) must be extracted by `extract_explicit_timestamp_cues()` (`pinned=True`) and strictly followed by Stage 2 script generation.
5. **Pure Edge Neural TTS:** Never silently mix Google Translate fallback audio into `km-KH-SreymomNeural` / `km-KH-PisethNeural` outputs.
6. **Wheel Safety:** Wrap interactive sliders/spinboxes/combos in `WheelScrollGuard` so scrolling panels never changes values accidentally.
7. **Windows / Security Hygiene:** Shell here is PowerShell 5.1 (use `;`, NOT `&&`). Never commit `%LOCALAPPDATA%\AIVideoStudio\config.json`, API keys, or `*.exe` installers.

---

## 4. Standard Commands (Windows PowerShell 5.1)

```powershell
# Run app locally
.\run.bat

# Run fast core test suite
$env:QT_QPA_PLATFORM="offscreen"; python -m pytest tests/test_qt_ai_voice_panels.py tests/test_qt_shell.py tests/test_qt_app.py tests/test_qt_theme.py tests/test_core_timecode.py tests/test_studio_export.py tests/test_tts_engine.py -q

# Build the installer (only when user requests deployment)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # Windows
packaging/build_macos.sh                                               # macOS (Apple Silicon); deletes dist/ first
```

---

## 5. Session Log (Append-Only — Add Newest Entry at Top)

### 2026-12-21 — Old build files removed
- **Completed (branch `chore/remove-legacy-build-files`):** deleted `legacy/` and `scripts/legacy/` (the pre-1.0 onefile build and the CustomTkinter setup wizard), approved by the user. Nothing used them; `packaging/` is the only build pipeline. They stay in git history (last commit with them: 0e64a7c).
- **Kept:** `src/core/paths.py` still copies user data from installs made with the old wizard.
- **Tests:** full suite 1056 passed (macOS, offscreen).
- **Next:** features from plan 7.9, when the user picks one. `docs/BUILDING.md` (the user's uncommitted edits) still mentions these folders and the Intel build.

### 2026-12-21 — P6b-2 Dependencies and packaging without the old UI (Phase 6b complete)
- **Completed (P6b-2, branch `refactor/p6b-2-dependencies`, stacked on P6b-1, PR #70):** customtkinter, OpenCV, Pillow (runtime) and Tcl/Tk are out of requirements, the spec, the notices and the installers. `requirements-qt.txt` is gone: `requirements.txt` has PySide6-Essentials and python-mpv, `requirements-build.txt` has pytest-qt and Pillow (icons, tests).
  - **Fix:** `setup_windows11.bat` never installed PySide6, so a new source setup on Windows could not start the Qt app. It also installs PySide6-Addons, for the Qt player used when libmpv was not built.
  - libmpv is now required in builds. `NO_QT` is gone, and so is the Intel Mac build (`build_intel`): there is no Intel libmpv.
  - The frozen smoke test fails if tkinter, PIL, cv2 or customtkinter is in the bundle.
- **Tests:** full suite 1056 passed, in the dev venv and in a new venv made from the two requirements files. Local PyInstaller build on macOS: frozen smoke test ok, app 214 MB (295 MB before). The `.bat` files were not run on a Windows PC.
- **Open:** the CI job `smoke (macos-15)` hung once (PR #69, first try) in `test_wysiwyg_golden._preview_frame`: main thread connecting a QTimer signal, mpv event thread waiting in `mpv_wait_event`. Not reproduced locally (108 runs of the file, and about 590 players with 158,000 timer connects). If it comes back, start from that stack.
- **Next:** Phase 6 is complete. The later features in plan 7.9 start only when the user asks. `legacy/` and `scripts/legacy/` (old build scripts) are still in the repo.

### 2026-12-21 — P6b-1 CustomTkinter UI removed
- **PRs #68 (P6a-3) and #69 (P6a-4):** Phase 6a done; both green in CI before merging.
- **Completed (P6b-1, branch `refactor/p6b-1-remove-classic`, stacked on P6a-4):** `src/ui/` is gone (Classic Studio, `khmer_ime.py`), with what only it used: `project_manager`, `video_processor`, `file_utils`, `editor_launch`, the Tk helpers in `platform_utils`, `StudioExport.run` (v1 rows), `merge_index`, `editor_qt_beta` and unused config defaults, 38 generated icon PNGs.
  - `--studio` / `--legacy` (old shortcuts) are accepted and open Home. Without PySide6 the app says what to install and exits 1.
  - **Kept on purpose:** `migrate_v1`, the `studio_*` config defaults and the legacy subtitle writer: they open and export projects made by the old app.
- **Tests:** the ones that ran through the old UI now use the Qt export path (a migrated v1 project through `run_project`). Full suite 1056 passed (macOS, offscreen). By hand on macOS: a v1 project opened, exported with a real Edge voice and SRT, and its v1 record stayed; `main.py --studio` opens Home.
- **Next:** P6b-2: drop customtkinter, OpenCV, Pillow and Tcl/Tk from requirements and builds, and put PySide6 in `requirements.txt` (`setup_windows11.bat` never installed it).

### 2026-12-21 — P6a-4 Guide page on Home (Phase 6a complete)
- **Completed (P6a-4, branch `feat/p6a-4-guide`, stacked on P6a-3, PR #68):** Home > **Guide** (Ctrl+4): four topics in numbered steps (API keys, making a video, subtitles and export, clone voices), each with a button to its page, and every shortcut of Home and the editor.
- **Rules:** text inside «» in `guide_page.TOPICS` is the exact name of a button or tab; a test fails when one is renamed. Shortcuts come from `shortcuts.REGISTRY` and `HomeWindow.home_shortcuts()`; do not type them into the guide.
- README describes the Home window instead of the Classic sidebar.
- **Files:** new `src/ui_qt/home/guide_page.py`, `tests/test_qt_guide.py` (7); changed `src/ui_qt/home/window.py`, `src/ui_qt/theme/icons.py` (guide, keyboard), `README.md`, `PARITY_CHECKLIST.md`.
- **Tests:** full suite 1102 passed (macOS, offscreen); screenshots checked at 1440x900 and 1100x700. Not tried by hand on Windows.
- **Next:** Phase 6b (remove CustomTkinter, OpenCV and `khmer_ime.py`), when the user asks. Still open: B1 on a Windows laptop.

### 2026-12-21 — P6a-3 Voice Clone page on Home; clones are really used
- **PRs #66 (P6a-1) and #67 (P6a-2) merged.**
- **Fixed (serious):** a cloned voice chosen in the Qt editor was never used. The panel stored engine `"clone"`; the take engine only knows `"voxcpm"`, so exports were narrated by Piseth and a single segment could not be made. Projects migrated with a clone showed a standard voice in the panel.
  - New `src/services/clone_voices.py` is the one place that builds, repairs and adds clone voices. Projects and last used values saved the old way are repaired on open. A deleted clone gives an error, never another voice.
  - **Rule:** build a clone voice only with `clone_voices.voice_for(profile)`, test for one with `clone_voices.is_clone(voice)`.
  - A Classic Studio clone default now carries over to new projects when the engine is installed. Before, it was stored as the standard voice "cloned" (heard as Piseth); last used values holding that become Piseth, so nothing changes by itself.
- **Completed (P6a-3, branch `feat/p6a-3-clone`):** Home > **Voices** (Ctrl+2; Settings is now Ctrl+3): list, search, play, add (audio or video), use in new projects, rename, delete, test a sentence. Without the engine a banner leads to Settings.
- **Voice list (`voice_manager`):** written atomically, read again when the other app changed it; a damaged list is kept as `voice_profiles.damaged.json` instead of being overwritten.
- `src/ui_qt/player/sample.py` `SamplePlayer`: sample playback shared by the editor and Home (moved from `EditorWindow`).
- **Tests are isolated further:** they start from the default config and no cloned voices, never the developer's.
- **Files:** new `src/services/clone_voices.py`, `src/ui_qt/player/sample.py`, `src/ui_qt/home/voices_page.py`, `src/ui_qt/dialogs/add_voice.py`, `tests/test_clone_voices.py` (9), `tests/test_qt_voices.py` (13); changed `src/core/voice_manager.py`, `src/ui_qt/{editor_window,document}.py`, `src/ui_qt/panels/voice.py`, `src/ui_qt/home/window.py`, `tests/conftest.py`, `PARITY_CHECKLIST.md`.
- **Tests:** full suite 1095 passed (macOS, offscreen). One segment made with the real VoxCPM engine from a project voice, and a sample played through libmpv, on macOS. Not tried by hand on Windows.
- **Next:** P6a-4 Guide page.

### 2026-12-21 — P6a-2 Settings on Home, one controller for both windows
- **Completed (P6a-2, branch `feat/p6a-2-settings`, stacked on P6a-1):**
  - Home has a **Settings page** (sidebar, Ctrl+2, Ctrl+,). It is the editor's Settings panel; the work moved out of `EditorWindow` into `src/ui_qt/settings_controller.py`, used by both.
  - New **General** tab: export folder (Export and Save SRT now start there), encoder (auto / CPU, with the detected one), clone quality, TTS cache. API keys have a **test** button (`src/services/api_keys.py` lists the provider's models; a refused key, a busy service and no connection read differently).
  - The clone engine download is one job for the app (`src/ui_qt/engine_install.py`): it goes on while moving between Home and the editor, and quitting cancels it.
- **Fixed:**
  - API keys and the auto-clean switch set in the Qt Settings were never written to `config.json`, so they were lost on exit.
  - Removing the VoxCPM engine always failed (it imported a function that does not exist). A failed install was reported as "cancelled".
  - "Clear old projects" deleted projects open in another editor and rewrote `projects.json` without its lock. Open projects are now skipped, for their caches too. On Home the action is hidden (with no project open it would mean all of them; the Projects page deletes chosen ones).
  - `ConfigManager.save()` wrote its whole in-memory copy, so the CTk and Qt apps could undo each other's settings. It now writes only the keys changed here, and writes atomically.
  - Primary buttons in Settings were outlines (an unscoped `background: transparent`).
- **Tests are isolated:** `tests/conftest.py` `config_file` (autouse) sends `config.json` writes to a temp file and restores the shared config.
- **Files:** new `src/services/api_keys.py`, `src/ui_qt/{settings_controller,engine_install}.py`, `src/ui_qt/home/settings_page.py`, `tests/test_config_manager.py` (4), `tests/test_qt_settings.py` (21); changed `src/core/config.py`, `src/services/storage_cleaner.py`, `src/ui_qt/{editor_window.py,home/window.py,panels/settings.py}`, `tests/conftest.py`, `PARITY_CHECKLIST.md`.
- **Tests:** full suite 1073 passed (macOS, offscreen). Home -> editor -> Home with theme and key changes checked in real windows on macOS.
- **Next:** P6a-3 Voice Clone page, P6a-4 Guide page.

### 2026-12-21 — P6a-1 Home window and Library in Qt; preview fix for saved projects
- **PR #65 (P5-5) merged.** Phase 6a started.
- **Fixed (player):** a saved project whose proxies already existed opened with a black preview, and did not play at all when the video had no sound. mpv loaded the source while the window was still being built and dropped the video ("No render context set").
  - `PlayerController.wait_for_output()` / `output_ready()` hold the first load until `MpvView.ready` (or `failed`).
  - mpv now starts paused; before, a project could start playing by itself on open.
- **Completed (P6a-1, branch `feat/p6a-1-home-library`):**
  - Without arguments the app starts on the new **Home window** (it used to start on an empty editor, with no way to reach existing projects). `--editor [--project <id>]` still starts in the editor.
  - `ui_qt/shell.py` (`AppShell`): Home and one editor in one process. "Projects" in the top bar saves, closes the editor, frees the lock and shows Home (it used to quit); it asks first while a script or export is running. Closed editors are deleted once no background job is left.
  - **Library page:** cards with picture, length, exported/draft, favourite, category; filters, search, open, open exported video / folder, delete, delete all, import (also by dropping videos).
  - Delete removes the project folder and record; source and exported videos stay. A project open in another editor cannot be deleted or change category.
  - **Index fixes (`project_store._index_saved`):** saves now write category, goal, source path, the last export and `segment_count`. An export from the Qt editor never reached the Library before, so it stayed "Draft". v1 `segments` are kept for Classic Studio.
  - Opening a project takes the Library's category (`EditorSession.open`).
- **Files:** new `src/core/library.py`, `src/ui_qt/shell.py`, `src/ui_qt/home/{__init__,window,library_page,thumbs}.py`, `src/ui_qt/dialogs/confirm.py`; changed `src/core/{project_store,timeline}.py`, `src/ui_qt/{app,bridge,editor_window}.py`, `src/ui_qt/theme/icons.py`, `src/ui_qt/player/{__init__,controller,view}.py`, `src/smoke_test.py`.
- **Tests:** new `tests/test_library.py` (9), `tests/test_qt_home.py` (22); `tests/test_qt_player.py` +3. Full suite 1048 passed (macOS, offscreen). Checked in real windows on macOS with libmpv: import, play, back to Home and reopen three times.
- **Measured:** Library refresh with 300 projects 0.24 s.
- **Next:** P6a-2 Settings on Home, then P6a-3 Voice Clone, P6a-4 Guide.

### 2026-12-20 — P5-5 parity checklist and cut-over
- **Completed (P5-5, branch `feat/p5-5-cutover`, stacked on P5-4):**
  - **Parity checklist:** new `docs/editor-redesign/PARITY_CHECKLIST.md` maps every CTk Studio control to the Qt editor.
    - Changed: 1-Click is now three steps; Log is now "open logs folder"; copy text is done in the inspector.
    - Dropped, with reasons: sort, auto-fit timings, script font size.
  - **Gaps closed in the editor:**
    - Project inspector: Category combo (`timeline.set_category`, `CATEGORIES`; an unknown older category is kept and shown) and narration level combo (`timeline.set_voice_boost`, `VOICE_BOOSTS` 100/125/150%; the preview and export already read `export.voice_boost`).
    - Settings > Storage: "បើកថត Log" (`SettingsPanel.logsRequested` → `EditorWindow._open_logs`).
  - **Cut-over (plan 7.1):**
    - `DEFAULT_CONFIG.editor_qt_beta = True`.
    - `config.apply_editor_cutover` turns the flag on once for configs saved during the beta (the `editor_cutover` marker); turning it off afterwards keeps Classic Studio.
    - `MainWindow._navigate`: sidebar Studio, Ctrl+1 and Guide links open the Qt editor, and the CTk window stays on its tab. It starts on the Library.
    - Library Edit opens the project in the editor. Ctrl+N / New project open a new editor (`editor_launch.open_studio` reuses a running new-project editor).
    - If the launch fails, Classic Studio opens.
    - Classic Studio stays for one release: the Library card's "បើកក្នុង Studio ចាស់ (Classic)" and the Settings switch ("Studio បើកក្នុង Editor ថ្មី"). The Classic Studio button reads "Editor ថ្មី".
  - README section on Studio and Classic Studio.
- **Files:** `src/core/config.py`, `src/core/timeline.py`, `src/utils/editor_launch.py`, `src/ui/main_window.py`, `src/ui/components/{library_tab,studio_tab,settings_tab}.py`, `src/ui_qt/{editor_window,app,__init__}.py`, `src/ui_qt/inspector/project.py`, `src/ui_qt/panels/settings.py`, `docs/editor-redesign/PARITY_CHECKLIST.md`, `README.md`; tests `tests/test_qt_app.py` (default on, one-time cut-over, `open_studio` reuse, CTk routing with the editor on/off/failing), new `tests/test_qt_parity.py`.
- **Tests:** test_qt_app 27, test_qt_parity 4 passed. Full suite 1014 passed (macOS, offscreen).
- **Phase 5 status:** P5-1..P5-5 done (PRs #61–#65). Open items:
  - B2 (Edge regenerate) is network-bound.
  - B1 on a Windows laptop is still to measure.
  - The packaging spec comment still says "beta". It was left alone because packaging work is in progress.
- **Next:** Phase 6a (Library, Settings, Clone and Guide move to Qt; the app boots into Qt).

### 2026-12-20 — P5-4 hardening and performance budgets
- **Completed (P5-4, branch `feat/p5-4-perf`, stacked on P5-3):**
  - **B5 open time:**
    - `EditorWindow.__init__` builds its widgets top-down (stylesheet and central widget first, every container attached before its children). Bottom-up construction re-resolved stylesheets for the whole subtree on each reparent.
    - Preview cues are built lazily (`_cues()`): only when the drag box shows or no mpv draws the subtitles.
    - `segment_status.statuses(p)` computes all statuses in one O(n) pass, used by the timeline model, `status_counts` and `needs_voice`.
    - `takes.spec_hash` is memoised (`TakeSpec` is frozen).
  - **Per-edit refresh:** `subtitle_renderer.laid_out(p)` copies only the subtitle clips instead of deep-copying the whole project. Used by `preview_cues`, `preview_lines` and `export_srt_lines`.
  - **Hardening:** `bridge._Job` ignores the "Signal source has been deleted" RuntimeError when a pool job finishes after its relay or the app is gone.
- **Measured (macOS M-series, offscreen, 500 segments / 100 clips):**
  - EditorWindow went from ~1.3 s to 0.63-0.69 s; launch total from ~1.5 s to 0.80-0.94 s (**B5 open: met**).
  - Edit refresh went from ~100 ms to ~74 ms (most of what is left is the undo stack's `Project.copy`).
  - 4-min 1080p export with 8 pieces and gaps: VideoToolbox 38 s (0.15x realtime), CPU 23 s (0.09x) (**B5 export: met**).
  - B2 Edge regenerate (20-word Khmer, 10 runs): median 4-7.5 s. Almost all of it is the Edge WebSocket fetch (3-8 s); the local leveling takes 0.04 s. **Not met on this network**; only streaming playback during the fetch could improve it.
  - B1 was measured in P1-5b (45 seeks/s on the Mac; the Windows laptop measurement is still open). B3/B4 are covered by tests.
- **Files:** `src/ui_qt/editor_window.py`, `src/ui_qt/bridge.py`, `src/ui_qt/timeline/model.py`, `src/core/segment_status.py`, `src/core/takes.py`, `src/services/subtitle_renderer.py`; new `tests/test_qt_perf_open.py` (statuses equal `base_status`, memoised hash, `laid_out` leaves the project alone and matches a deep copy, cues built only when drawn, a job outliving its relay).
- **Note:** a new Qt test that builds an `EditorWindow` must import `tmp_prefs` from `tests/test_qt_timeline.py`. Without it, the window reads (and on close writes) the real `editor_prefs.json`, and a saved theme leaks into `test_qt_theme`.
- **Tests:** test_qt_perf_open 7 passed. Full suite 1006 passed (macOS, offscreen).
- **Next:** P5-5 parity checklist and cut-over.

### 2026-12-20 — P5-3 quick preview (540p ultrafast) and the In/Out export range
- **Completed (P5-3, branch `feat/p5-3-range-preview`, stacked on P5-2):**
  - **In/Out range:**
    - `compile_timeline(p, range_us)` now records `offset_us`.
    - `plan` reads the narration master (which covers the whole timeline) from the range start (`ExportPlan.narr_input_args = ["-ss", offset]`); the output is bounded by the range length.
    - `subtitle_renderer.shift_to_range(p, lo, hi)` clips subtitle clips to the range and moves them into its time, so the burned-in ASS and the SRT match the range.
    - `StudioExportRequest.range_us`; `run_project` mixes the full timeline and compiles the range.
  - **Quick preview:**
    - Quality "540p" (`export_jobs.PREVIEW_QUALITY`): the short side is scaled to 540, same shape, never upscaled; a 16:9 / 9:16 canvas is halved (960x540 / 540x960).
    - Encoded with x264 `ultrafast` `crf 28` on the CPU only (no HW detection); encoder label "CPU ultrafast (preview)".
    - Overlay PNGs are rendered at the preview size.
    - `timeline.EXPORT_QUALITIES` gains "540p"; the export dialog and panel offer "540p · Quick preview".
  - Editor: `_io_range(p)` turns the In/Out marks into a range (a missing mark means start or end). The dialog's "In / Out 00:12–01:40" radio is enabled when marks exist and passes `range_us`.
- **Files:** `src/services/timeline_compiler.py`, `src/services/export_jobs.py`, `src/services/subtitle_renderer.py`, `src/services/studio_export.py`, `src/core/timeline.py`, `src/ui_qt/editor_window.py`, `src/ui_qt/dialogs/export.py`, `src/ui_qt/panels/export.py`; tests `tests/test_timeline_compiler.py` (T-C7 range and preview argv goldens `compile_range.json`, `compile_preview_16x9.json`, `shift_to_range`, a real 540p range export: 960x540, 3.0 s), `tests/test_studio_export.py` (range: narration seek, shifted ASS), `tests/test_qt_export_timeline.py` (In/Out radio → `range_us`).
- **Tests:** compiler 21, studio export 8, export dialogs 7 passed. Full suite 999 passed (macOS, offscreen).
- **Next:** P5-4 hardening and performance budgets B1-B5.

### 2026-12-20 — P5-2 Export dialog and Video ready dialog (editor-07a/07b)
- **Completed (P5-2, branch `feat/p5-2-export-dialog`, stacked on P5-1):**
  - New `src/ui_qt/dialogs/export.py`:
    - `ExportDialog` (560 px): file name (the "…" button picks another folder), Quality, Aspect segmented, Burn subtitles, Save SRT, Range radios ("ទាំងមូល 04:21.00" / "In / Out", enabled in P5-3).
    - Footer: "កំពុង Render… ជំហាន n/3 <step>", "64% · នៅសល់ 00:41", a 6 px bar, Cancel, and Export ("កំពុងនាំចេញ…" while running).
    - While an export runs, Cancel / × / Esc ask to cancel instead of closing.
    - Helpers `clock`, `remaining_s`, `progress_meta`, `step_text`, `range_text`; `Scrim` (rgba(8,8,10,0.72) over the editor).
  - New `src/ui_qt/dialogs/video_ready.py`: `VideoReadyDialog` (480 px) with a green check, a file card (96x54 thumbnail grabbed from the export, name, "04:21 · 1920×1080 · 62.8 MB · + SRT", "ចំណាយពេល 1 នាទី 52 វិនាទី") and Open video / Open folder / Close (`platform_utils.open_path` / `reveal_in_file_manager`).
  - Services:
    - `StudioCallbacks.step(n, label)`: `run_project` reports step 1 voice, 2 mix, 3 subtitles or render.
    - `StudioExportResult.encoder` comes from `NarrationExportJob.encoder_label`: the encoder of the attempt that succeeded, or "Stream copy".
    - `export_jobs.ExportQueue` runs exports one at a time in order; a waiting job can be cancelled; no UI yet (plan).
  - `timeline.set_export_options(p, aspect=, quality=, burn_subs=, srt=)` and `aspect_of(p)`: the dialog's choices become one undo step ("Export settings").
  - Editor:
    - `_export` opens the dialog instead of a save-file dialog; `_start_export(opts)` runs the export through the queue and forwards progress and steps to the dialog.
    - On success it closes the dialog and opens Video ready. Errors and cancel stay in the dialog.
    - The SRT is moved from the staged temp file to sit beside the video (before, it was left in the temp folder).
  - Export panel: summary rows "គុណភាព / Encoder / អក្សររត់" (`set_summary`, `subs_summary`), updated on refresh and after each export.
  - Theme: a checked, disabled checkbox now shows a muted fill (it looked unchecked while the dialog was locked).
- **Files:** new `src/ui_qt/dialogs/export.py`, `src/ui_qt/dialogs/video_ready.py`; `src/ui_qt/editor_window.py`, `src/ui_qt/panels/export.py`, `src/ui_qt/theme/qss.py`, `src/core/timeline.py`, `src/services/export_jobs.py`, `src/services/studio_export.py`; tests `tests/test_qt_export_timeline.py` (dialogs, editor flow, errors, cancel), `tests/test_timeline_compiler.py` (T-C6, encoder label, queue, `set_export_options`).
- **Tests:** export dialog/editor 6, compiler/queue 17 passed. Full suite 993 passed (macOS, offscreen).
- **Next:** P5-3 quick preview (540p ultrafast) and the In/Out range (T-C7).

### 2026-12-20 — P5-1 export compiler: the editor exports the timeline as edited
- **Completed (P5-1, branch `feat/p5-1-timeline-compiler`):**
  - New `src/services/timeline_compiler.py`:
    - `compile_timeline(p, range_us=None)` turns the video track into pieces, the same way as the preview EDL: clip ranges plus black/silent gaps. Splits that changed nothing merge back into one piece.
    - It takes the size and fps of the first clip; rotated media are swapped; other sizes are scaled and padded.
    - `plan(s, ct)` gives each clip piece its own `-ss/-t -i` input, with `setpts` and audio normalised to 48 kHz stereo and padded to the piece length. Gaps are `color` + `anullsrc`. Pieces join with `concat` into `[vcat]`/`[acat]`, then the existing aspect, quality, edits, ASS and overlay chain and the narration mastering + sidechain duck run unchanged.
    - An untouched timeline (one piece = the whole file) compiles to the single-source export, so stream copy is kept.
  - `export_jobs`:
    - `plan_export` is now `plan_video(s, has_audio, src, overlay_index, pre_parts)`; `ExportPlan` carries the input layout (`source_inputs`, `bg_label`, `narr_label`, `duration_s`).
    - `NarrationExportSettings.timeline` makes `NarrationExportJob` export a compiled timeline, with the same HW→CPU fallback that keeps ducking.
  - **Bug fix (shipping export):** `-shortest` with a filter graph stopped at a random point, so exports were up to 0.25 s short (or 0.2-0.3 s long). Measured on 8 runs: 3.76-4.00 s for a 4 s timeline. This is the cause of the macOS smoke flakes in `test_export_jobs` and `test_studio_export`. The output is now bounded with `-t <known length>`, falling back to `-shortest` only when the length is unknown. 16/16 runs are now exact. `tests/fixtures/export_argv_v1.json` was updated (`-shortest` → `-t 3.000000`).
  - `StudioExport.run_project(project, req, cb)` exports the editor's project as it stands:
    - It renders missing or stale takes (cached ones reused; blank lines are no longer sent to TTS), mixes to the timeline length, writes the subtitles from the laid-out spans, and compiles.
    - The editor's project is not changed. `StudioExportRequest.quality` overrides `project.export`.
  - The editor's `_export` now calls `run_project` instead of rebuilding v1 rows from the script. Before, cuts, deletes and gaps on the video track were ignored and the whole source was exported.
- **Files:** new `src/services/timeline_compiler.py`; `src/services/export_jobs.py`, `src/services/studio_export.py`, `src/ui_qt/editor_window.py`; tests: new `tests/test_timeline_compiler.py` (T-C1..T-C5 argv goldens `tests/golden/compile_*.json`, a real export of cuts + gap + silent clip checking length, size and a black gap), new `tests/test_qt_export_timeline.py`, `tests/test_studio_export.py` (`run_project` real export, take reuse), `tests/fixtures/export_argv_v1.json`.
- **Tests:** compiler 13, export_jobs 14, studio_export 7, editor export 1 passed. Full suite 984 passed (macOS, offscreen).
- **Next:** P5-2 Export dialog and Video ready dialog (editor-07a/07b), with T-C6 (HW→CPU keeps ducking).

### 2026-12-20 — P4-5 WYSIWYG golden (T-S5) and Edge word-timing spike (Q11)
- **Completed (P4-5, branch `feat/p4-5-wysiwyg-golden`, stacked on P4-4):**
  - New `tests/test_wysiwyg_golden.py` (T-S5), run for every preset:
    - The project ASS is rendered by libmpv through `PlayerController.configure_subtitles` / `set_subtitles` (`screenshot-to-file ... subtitles`) and by FFmpeg's `ass` filter with the export fonts dir, complex shaping and the export path escaping.
    - Source: a flat grey 1280x720 clip.
    - The test asserts:
      - Both frames show the subtitle.
      - Luma SSIM over the padded subtitle box is at least 0.98 (local scores: 0.985 karaoke to 0.9999).
      - The average colour in the box drifts by at most 6 per channel.
    - Luma, not RGB, because the export blends onto 4:2:0 and softens colour edges; whole-frame SSIM let a missing subtitle pass.
    - A guard test checks that a frame without the subtitle fails.
  - `editor_window._prepare_export_fonts_dir(out_dir=None)`: optional target folder so tests don't write to the app cache.
  - `docs/editor-redesign/SPIKES.md` Q11 (edge-tts 7.4.2, generic sample text):
    - Edge reports boundaries only at spaces, so plain Khmer gives phrase timing.
    - Joining words with U+200B gives per-word timing but makes the reading about 7 % longer.
    - Sreymom with WordBoundary often dropped connections.
    - Decision: word-level karaoke stays deferred. Phrase offsets could later replace the character-count split in `Cue.word_spans`.
- **Files:** `tests/test_wysiwyg_golden.py`, `src/ui_qt/editor_window.py`, `docs/editor-redesign/SPIKES.md`.
- **Tests:** `tests/test_wysiwyg_golden.py` 6 passed (5 presets plus the guard).
- **Phase 4 status:** P4-1..P4-5 done (PRs #56–#60).
- **Next:** Phase 5 (plan 7.8, export compiler and polish).

### 2026-12-20 — P4-4 subtitle link and unlink, SRT import and export (editor-06b)
- **Completed (P4-4, branch `feat/p4-4-subtitle-link-srt`, stacked on P4-3):**
  - `timeline.py` ops:
    - `set_subtitle_link(p, segment_id, timing=, text=, span=)`: unlinking timing freezes the laid-out span; unlinking text copies the segment text into `text_override`.
    - `set_subtitle_text(p, sid, text)` edits the override.
    - `import_srt(p, cues)`: one segment per cue, unlinked subtitle clips at the cue times, voice clips at cue starts, reusing takes. TimelineError when there are no cues.
  - `subtitle_renderer.export_srt_lines(p)` / `export_srt(p, path)`: SRT from the project with linked spans, the same cues the preview shows.
  - UI:
    - Script row context menu and the timeline subtitle-clip menu get "unlink/link timing" and "unlink/link text".
    - The Segment inspector shows an editable subtitle-text field while the text is unlinked.
    - The Subtitle panel footer has "Import .SRT" and "Export .SRT".
  - Editor:
    - `_set_subtitle_link`, `_set_subtitle_text`, `_import_srt(path=None)` (utf-8-sig, cp1252 fallback).
    - `_export_srt` now goes through `subtitle_renderer.export_srt`, replacing the legacy writer.
- **Files:** `src/core/timeline.py`, `src/services/subtitle_renderer.py`, `src/ui_qt/panels/script.py`, `src/ui_qt/panels/subtitle.py`, `src/ui_qt/inspector/segment.py`, `src/ui_qt/editor_window.py`, `tests/test_segment_ops.py`, new `tests/test_subtitle_link_srt.py`.
- **Tests:** `tests/test_subtitle_link_srt.py` 9 passed (T-S4 SRT round trip, unlink timing/text, menus, inspector field, editor import/export). Full suite 963 passed (macOS, offscreen).
- **Next:** P4-5 WYSIWYG golden (T-S5) and the Q11 Edge word-timing spike.

### 2026-12-20 — P4-3 drag position, Y chip, safe areas, 9:16 canvas (editor-06b)
- **Completed (P4-3, branch `feat/p4-3-subtitle-drag`, stacked on P4-2):**
  - New `src/ui_qt/player/subtitle_overlay.py`:
    - `SubtitleOverlay` (mouse-transparent) paints the safe-area guides: action safe 5 % dashed accent with an "Action safe" label, title safe 10 % dashed white, crisp whole-pixel lines. For the QtMultimedia fallback player (no libass) it also draws the current cue.
    - `SubtitleDragBox`: 1.5 px accent box, white side handles, chip "Y 68% · ក្រោម". Dragging (global mouse positions) moves the style `pos`; x snaps to the centre and the text stays inside the canvas.
    - Pure helpers `cue_rect`, `snap`, `scale_of`.
  - `subtitle_renderer.preview_cues(p)` / `cue_at`: cues wrapped exactly as the ASS writer wraps them, with linked spans, style and pos.
  - `preview_graph.canvas_vf(p)`: the export canvas in mpv `vf` at half size. 16:9 pad; 9:16 blur-fill with `gblur` (the LGPL libmpv has no GPL `boxblur`; verified with real mpv → 540x960). `PlayerController.set_video_filter(vf)`.
  - `FramePlaceholder` holds `sub_overlay` and `sub_box`. The transport's safe-area toggle is now enabled with media and drives the guides. PreviewPanel signals `subtitleMoved` / `subtitleDragStarted` / `subtitleDragFinished`, method `set_subtitle(...)`.
  - Editor:
    - `refresh` computes `_preview_cues` and sets the canvas vf.
    - `_update_subtitle_overlay` runs on playhead moves and selection changes.
    - The box shows while the Subtitle panel is open or a subtitle clip is selected (`_subtitle_editing`).
    - `_drag_subtitle` makes one undo step per drag (merge on a per-drag coalesce key).
- **Tests:** new `tests/test_subtitle_overlay.py` (10): T-Q14 drag → `\pos` in the ASS (one undo step), chip, guides pixels, fallback text, 9:16 fraction, real libmpv 9:16 canvas. Full suite: 955 passed.
- **Next:** P4-4 (unlink text/timing, SRT import/export, T-S4).

### 2026-12-20 — P4-2 Subtitle panel presets + Style inspector (editor-06a)
- **Completed (P4-2, branch `feat/p4-2-subtitle-style`, stacked on P4-1):**
  - The rail has a "អក្សររត់ (Subtitle)" tab after Voice (`rail.TABS`). The old subtitle sub-tab of Edit Video is gone, with its split and delete buttons; split and delete stay in the timeline menus.
  - `src/ui_qt/panels/subtitle.py` rewritten:
    - 2-column grid of `PresetCard`s (Clean, Bold Yellow, Box Pill, TikTok Center, Karaoke). Each draws "សួស្តី" with the preset's real font, colours, outline, box and karaoke split on a 52 px #3A3F4A frame.
    - Drag hint; burn-in checkbox (`burnChanged`); SRT export footer.
    - Header meta shows the aspect.
    - Signal `presetChosen`.
  - New `src/ui_qt/inspector/subtitle_style.py` (`SubtitleStyleInspector`):
    - Size slider with a mono value, chars/line field.
    - Text colour (5 swatches); highlight (4: yellow, the default preset's, plus the design's 3).
    - Outline with px; Box with %; position buttons លើ / កណ្តាល / ក្រោម; X / Y readout.
    - Emits `styleChanged(updates, coalesce_key)`: one undo step per control, and slider drags merge.
  - Editor:
    - `style_inspector` shows while the Subtitle panel is open and nothing but subtitle clips is selected (`_style_inspector_wanted`). `show_panel` re-syncs the inspector.
    - `_choose_subtitle_preset` (one undo step); `_set_subtitle_style(updates, coalesce_key)`.
- **Tests:** new `tests/test_subtitle_presets.py` (20): T-S1 cluster-safe lines, T-S2 golden `tests/golden/ass_preset_<key>.ass` per preset, T-S3 SRT/ASS share cues, all for every preset; plus the rail, inspector visibility, preset undo, control merging and burn-in. Updated `test_qt_ai_voice_panels`. Full suite: 945 passed.
- **Next:** P4-3 (drag position, Y chip, safe areas, 9:16 canvas, editor-06b).

### 2026-12-20 — P4-1 live ASS in mpv (Phase 4 start)
- **Completed (P4-1, branch `feat/p4-1-live-ass`):** the preview now shows the subtitles the export burns in, live.
  - New `src/core/subtitle_style.py`: one style model.
    - The editor edits `subtitle_styles["default"]`; burn-in is `export["burn_subs"]`.
    - Five presets (`clean`, `bold_yellow` = plan 3.2's default, `box_pill`, `tiktok_center`, `karaoke`), the design's swatches, position bands (`band`, `position_chip` "Y 68% · ក្រោម").
    - `normalize()` folds the develop editor's top-level keys (`color` name, `font_size`, `position`, `box`, `karaoke`, `enabled`) into the default style. `Project.from_dict` calls it.
  - `timeline.set_subtitle_style(**updates)` now edits the default style: `preset=` starts from a preset, fields are merged, `pos` is clamped, `enabled` sets burn_subs, and the old keys are translated. Editing a migrated `v1` style switches it to `custom` (the v2 writer).
  - `subtitle_renderer`:
    - `style_for` fills from the preset.
    - New `apply_linked_spans` (moved from `studio_export.sync_subtitles`, shared).
    - New `preview_lines(p)`: the export's ASS with linked spans from `narration_mixer.layout`; empty when burn-in is off, the track is hidden or there is no text.
  - Export: `StudioExportRequest.subtitle_styles` and `burn_subs` carry the editor's style into `build()`. The editor passes them instead of the `studio_sub_*` config keys, which used mismatched names, so size, position, karaoke and burn-in had no effect on export before.
  - New `src/ui_qt/subtitle_preview.py` (`SubtitlePreview`): writes `<project>/preview/subtitles.ass` atomically 150 ms after a change, skips unchanged documents, emits `ready(path|None)`.
  - `PlayerController`:
    - `configure_subtitles(fonts_dir)` sets `sub-ass-shaper=complex`, `embeddedfonts`, `sub-ass-override=no` and `sub-fonts-dir` (the export fonts dir).
    - `set_subtitles(path)`: `sub-add … select` once per loaded file, then `sub-reload`; re-added after `file-loaded`; `sub-remove` on None.
  - Editor: `subtitle_preview=` init param, `_init_subtitle_preview`, `_schedule_subtitle_preview` in refresh, `_on_subtitles_ready`; closed in closeEvent. The old Subtitle panel reads the v2 style.
- **Tests:** new `tests/test_subtitle_preview.py` (14, incl. B3: a style change reaches mpv in under 300 ms, and real libmpv shows and reloads the ASS via `sub-text`). `test_qt_ai_voice_panels` now expects v2 style keys. Full suite: 925 passed.
- **Next:** P4-2 (Subtitle panel presets + Style inspector, editor-06a).

### 2026-12-20 — P3-6 segment split, merge, insert, delete (end of Phase 3)
- **Completed (P3-6, branch `feat/p3-6-segment-ops`, stacked on P3-5):** script segments can be split, merged and inserted as one undo step each. Takes are re-used wherever a segment's spec hash matches one the project already has.
  - `src/core/timeline.py`, new pure ops:
    - `split_segment(p, sid, text_pos=None, at_us=None)`: the second half goes right after the original, with the same voice, speed, pitch, timing policy and subtitle style. The text cut defaults to the word break nearest the playhead's share of the span (`split_point`); the time cut defaults to the text proportion and is clamped 0.5 s inside the span (`MIN_SEGMENT_US`). The anchor comes from `timeline_to_source`.
    - `merge_segments(p, first, second=None)`: neighbours only. The subtitle spans both; the first keeps its voice clip. The join is " " or "" (Khmer often has no space), whichever already has a take, so split then merge gets the original voice back.
    - `insert_segment(p, at_us, text="", dur_us=None, index=None)`: in time order (or at `index`); the subtitle fills up to the next segment (0.5–4 s).
    - `reuse_takes(q, ids)` and the public helper `segment_span(p, sid)`.
  - `src/ui_qt/panels/script.py`: row context menu (Insert above / below, Split at playhead, Merge with next, Delete) via `context_menu(sid)`, with signals `insertRequested`, `splitRequested`, `mergeRequested`.
  - `src/ui_qt/inspector/segment.py`: "បំបែកឃ្លាត្រង់នេះ (Split here)" first in the text's context menu (`text_menu()`, `splitRequested(sid, caret)`).
  - `src/ui_qt/editor_window.py`:
    - New handlers `_split_segment`, `_split_segment_at_playhead`, `_merge_with_next`, `_insert_segment`, `_insert_segment_near`.
    - `_add_segment` now inserts at the playhead in time order.
    - `_split_subtitle_at_playhead` uses `split_segment` (one undo step, takes re-used).
- **Tests:** new `tests/test_segment_ops.py` (13, T-T7). Full suite green.
- **Phase 3 status:** P3-1..P3-6 done (PRs #50–#55).
- **Next:** Phase 4 (subtitle studio, P4-1 live ASS in mpv).

### 2026-12-20 — P3-5 narration preview mixing
- **Completed (P3-5, branch `feat/p3-5-narration-preview`, stacked on P3-4):** until now the preview played only the video EDL (original audio). The narration is now heard, mixed like the export.
  - `src/services/export_jobs.py`:
    - `audio_mix_filters(narr_in, bg_in, out, ...)` builds the export's audio graph and is shared with the preview, with `NARRATION_FILTERS`, `DEFAULT_DUCK`, `duck_filter()` and `duck_enabled()`.
    - `NarrationExportSettings.duck` comes from the orig_audio track's duck settings. Export now honours Duck off (plain amix).
    - Default argv is unchanged (the golden `export_argv_v1.json` still matches).
    - `studio_export` also drops the original audio when the track header has it muted.
  - `src/services/narration_mixer.render(..., cache=)`: processed takes are keyed by (take, trim, length, tempo, rate), so incremental equals full (T-X6).
  - New `src/ui_qt/narration_preview.py` (`NarrationPreview`):
    - It renders the master 350 ms after a change, on a worker, to `<project>/preview/narration-<n>.wav`.
    - Takes without files stay silent but keep their slot (`audible`).
    - `mix_key` skips unchanged renders, and old files are pruned (the current and previous files are kept).
    - It emits `ready(path or None)`.
  - New `src/ui_qt/player/preview_graph.py`: `audio_graph(p, source_aid, narration_aid)` builds the lavfi-complex from the export filters (gain, mute, keep_original_audio, duck, voice_boost).
  - `PlayerController.set_narration(path, graph_for)`:
    - `audio-add` adds an external track, `lavfi-complex` mixes it with the source, and the old track is removed after the swap. There is no reload and no seek.
    - The graph is cleared before each loadfile and re-applied on `file-loaded`. A source without sound gets the narration alone.
    - Verified with the real libmpv: the playhead keeps moving through graph swaps.
  - Editor:
    - `_init_narration_preview` runs when the player can mix; `_schedule_narration_preview` runs on each refresh.
    - `_apply_track_flags_to_preview`: with narration, mpv's mute and volume stay neutral and the original audio's gain, mute and duck go into the graph. Without narration, the P2-7 behaviour applies. The preview is closed in closeEvent.
  - Tests: new `tests/test_narration_preview.py` (14, incl. a real-libmpv swap test, marked media). `test_qt_player` expects the file-loaded callback. Fixed a 1/256 flake in `test_media_indexer` (`other.mov` could equal `rec.mov`). Full suite 898 passed locally.
- **Next:** P3-6 (segment split, merge, insert, delete with take reuse).

### 2026-12-20 — P3-4 timing policies + overflow, Issues popover
- **Completed (P3-4, branch `feat/p3-4-timing-issues`, stacked on P3-3):** the layout policies were already in `narration_mixer.layout` (P0-9: fit, push, overlap, with overflow), and the striped tail in the clip items (P2-1). This task adds the UI.
  - New `src/ui_qt/issues.py`:
    - `issues_for(p, voices)` lists error and overflow segments in script order.
    - `IssuesPopover`: a popup with the title "បញ្ហា (Issues) · N". Rows read "#6 · 00:58 · លើសពេល · +2.3s" plus the Khmer text; an error's tooltip is the error message. A row click emits `segmentChosen`. It shows an empty note when there are no issues.
    - `IssuesButton` ("N បញ្ហា", error colours, hidden at 0).
  - Rows are `QFrame`s, because the app QSS caps `QPushButton` heights.
  - The timeline toolbar gets the issues button (`issuesRequested`). The Project inspector's "បញ្ហា (Error/Overflow)" tile is clickable (`issuesRequested`). That inspector stays hidden under show-on-selection, so the toolbar button is the reachable entry.
  - Editor: `open_issues(anchor)`; `_go_to_issue` selects the clip and seeks. The issue count refreshes with each project change.
  - `SegmentInspector`: the overflow hint "សំឡេងវែងជាងចន្លោះ +N.Ns · សាក Push next ឬ Allow overlap" (error fg) shows under the timing control.
  - Tests: new `tests/test_qt_timing_issues.py` (10). They cover fit overflow + tail + hint, push clearing overflow and shifting the next take, overlap running into the next slot at tempo 1, undo, the popover open/select, errors joining the list, and the empty state. Full suite 884 passed locally.
- **Next:** P3-5 (narration preview mixing: regenerated audio heard without a playhead jump; preview ducking matches export).

### 2026-12-20 — P3-3 status machine + queue UI
- **Completed (P3-3, branch `feat/p3-3-status-queue`, stacked on P3-2):** design `editor-05`.
  - `src/core/segment_status.needs_voice(p)`: segments with text that are draft, stale or error.
  - `src/services/tts_jobs.py`:
    - `cancel(..., stop_running=True)` tells a running job nobody wants any more to stop. A render that gives up is reported as `cancelled`, not `failed`.
    - A new owner of a running job clears its stop flag.
  - `src/ui_qt/voice_jobs.py`:
    - `cancel_segments(ids)`: the segments stop generating at once. A job that is dropped but still finishes keeps its cached file and is not attached (`_dropped`).
    - New `segment_progress`.
  - `widgets.ProgressButton`: 36 h, `bg.active`. While working it shows a `status.generating` fill and the progress text.
  - `SegmentInspector`:
    - The stale hint "អត្ថបទបានកែ · សំឡេងចាស់ត្រូវផលិតឡើងវិញ" (amber dot) shows while stale, or while generating over an old take.
    - Pill "កំពុងផលិត N%".
    - The Regenerate button becomes "កំពុងផលិតឡើងវិញ… N%"; clicking it then cancels (`cancelRequested`).
    - The audio tile shows "—" unless the take is current.
  - `editor_window.py`:
    - `voice_status_text()` / `_update_voice_status()` drive the toolbar status: "N ឃ្លាត្រូវការសំឡេង"; "កំពុងផលិត #3 ឡើងវិញ · N ..."; the editor-02 counts while a script is generated. The status is set only when it changes. "ផលិតទាំងអស់ (Generate all)" shows when something needs a voice and a queue exists.
    - `_queue_voices(ids, now)` backs Regenerate (NOW priority), R (`_regenerate_selection`) and Generate all (NORMAL). It clears `last_error`, then shows the toast "កំពុងផលិតសំឡេងឃ្លា #n ឡើងវិញ… ឃ្លាផ្សេងមិនប៉ះពាល់" with "បោះបង់" (`_cancel_voices`).
  - Tests: new `tests/test_qt_voice_status.py` (10, on a gated fake engine). `test_qt_shortcuts` unbinds R explicitly. Full suite 874 passed locally.
- **Next:** P3-4 (timing policies + overflow, Issues popover).

### 2026-12-20 — P3-2 Script panel + Segment inspector
- **Completed (P3-2, branch `feat/p3-2-script-panel`, from main after #50):** design `editor-03`, plan 4.3 "Script row" and D12 script search.
  - `src/ui_qt/panels/script.py` rewrite:
    - Rows are painted by `SegmentDelegate`. Each row shows `#n`, the start (mono 12) and the status pill. Overflow and generating come from the timeline model; generating shows "កំពុងផលិត N%" with a fill.
    - Khmer text is 14 px with line height 1.75, at most two lines. The selected row uses `accent.row` with a 3 px accent border.
    - The header meta shows "8 ឃ្លា · 04:21". An empty note shows when there are no segments. The footer has Add / Delete.
    - `select_segment` (no echo), `update_statuses` (pills only).
    - Enter emits `editRequested`.
    - Search: an icon in the header opens a field (160-240 px) with a "n/N" counter. It filters by a case-insensitive substring over the text and `extra.note`, and highlights matches in `accent.soft`. Enter / Shift+Enter jump (with wrap), selecting and seeking; Esc clears and closes. It makes no project edit.
  - New `src/ui_qt/inspector/segment.py` (`SegmentInspector`):
    - Header "ឃ្លា #n (Segment)" with the status pill.
    - Text in `KhmerTextEdit` (15 px).
    - Voice combo (project default, Piseth, Sreymom, or the segment's clone voice) and a speed slider.
    - Start / end / audio tiles and the timing `Segmented`.
    - Play and Regenerate (labelled Generate for drafts).
    - Esc in the text emits `leaveRequested`.
  - `editor_window.py`:
    - The inspector shows for a single voice or subtitle selection (`_selected_segment_id`). Script row and timeline selection sync both ways.
    - `_edit_segment` (Enter) focuses the text; Esc returns focus to where editing started.
    - Ctrl/⌘+F runs `open_script_search`.
    - Voice/speed/timing changes go through `set_segments`; speed drags are coalesced.
    - `_regenerate_segment` queues the voice at NOW priority on `VoiceJobs`.
    - Add selects the new segment for typing.
    - The script panel refreshes after the timeline model, and the voice-jobs progress updates the pills and the inspector.
  - `widgets.Segmented(pad=)`. New icons `search` and `close`.
  - Tests: new `tests/test_qt_script_panel.py` (16). `test_qt_ai_voice_panels` now types in the Segment inspector. `test_qt_video_inspector` expects the Segment inspector for a voice clip. Full suite 864 passed locally.
- **Next:** P3-3 (status machine + queue UI, editor-05: ProgressButton, stale hint, "ផលិតទាំងអស់", cancel toast).

### 2026-12-20 — Editor rebuild Phase 3 started: P3-1 progressive generation
- **Completed (P3-1, branch `feat/p3-1-progressive-generation`):** progressive script generation (plan 7.6, design `editor-02`).
  - `src/utils/script_utils.py`: `SegmentStreamParser` (incremental UTF-8 JSON scanner; it reports each segment object as it closes; it handles `{"segments":[...]}`, bare lists, `[{"segments":[...]}]` and code fences); `polish_stream_segment` (the same zero-Thai clean-up `_clean_spoken_khmer` and ordering rules as the final polish); `ideal_segment_count` (used by the prompt builder, and its output is unchanged).
  - `src/services/gemini_service.py`: `analyze_and_generate(..., segment_cb, stage_cb)` streams with `generate_content_stream`. If the stream fails before its first segment, it falls back to the plain call. The returned data still goes through the unchanged pipeline (purity repair layer 2, `polish_script_data`).
  - `src/core/timeline.py`: `begin_generated_script`, `append_generated_segment`, `reconcile_generated_segment` (a user edit wins), `attach_take`, `set_segment_error`.
  - `src/core/commands.py`: `push/do(..., merge=True)` joins the top step with the same key, with no time window and across saves (`_stepped` flag set by undo/redo), so a streamed script is one undo step. `EditorDocument.do` passes `merge` through.
  - New `src/ui_qt/voice_jobs.py`: `VoiceJobs`, `TtsJobQueue` behind Qt signals (`takeReady`, `jobFailed`, `changed`). It provides per-segment progress and batch counts. It is created by the editor when a display is present, injected by tests, and off in offscreen runs.
  - New `src/ui_qt/panels/generation_card.py`: `GenerationProgressCard`, which shows three stages (analyse with elapsed time, script N/M, voices N/M), a hint and Stop. It replaces the AI panel's footer bar while a script is generated (`AiPanel.start_generation/show_generation/end_generation`).
  - `src/ui_qt/editor_window.py`:
    - `_generate_script` rewrite: segments land on the timeline as they are written, and the old script is cleared on the first one. Each segment's voice is queued at once.
    - At the end, the final script reconciles the streamed segments. Groq, or a model that does not stream, applies the script at the end, then queues every voice.
    - Stop (the card button or `cancelRequested`) cancels the model call and queued voices and keeps the segments already written.
    - Takes attach as system updates; failed voices set `last_error`.
    - The timeline toolbar shows "សំឡេង N/M រួចរាល់ · កំពុងផលិត #n" and the clips show progress (`set_voice_progress`).
    - Model notes go to the log, not the preview overlay. `voice_jobs.shutdown()` runs in closeEvent.
  - Tests: new `tests/test_progressive_generation.py` (15: parser chunking fuzz, a cut inside an escape or a Khmer byte, Gemini stream and fallback with a fake client, editor flow, voices attach, card counts, one undo step, Stop, user edit wins, non-stream path, failed voice). `make_window(..., voice_jobs=)`. Full suite 848 passed locally.
- **Next:** P3-2 (Script panel + Segment inspector, script search).

### 2026-12-20 — Editor rebuild Phase 2 started: P2-1 clip items
- **Context:** Phase 1 of `docs/editor-redesign/IMPLEMENTATION_PLAN.md` is complete (PRs #25-#38). Phase 2 builds on the Qt editor code from the `develop` merge (6fdb3d3) and brings it up to the plan and the `editor-03`/`editor-04`/`editor-components` designs. PR #39 fixes `main` CI after that merge.
- **Completed (P2-1, branch `feat/p2-1-clip-items`):**
  - `src/ui_qt/timeline/items.py`: every clip paints its body, then (selected) a 2 px white border with 6 px white trim handles at both ends. Voice clips draw the take waveform (1 px bars every 4 px at 80%, ready green / stale amber), mapped through the clip's tempo and trim. A `generating` state fills left to right with the progress. An overflow body has no right border, and the striped tail has a dashed white slot boundary. Clips narrower than 14 px draw only their box.
  - `src/ui_qt/timeline/model.py`: `VoiceView` carries take, trim, tempo, audio start and progress; `build(p, progress={segment: 0..1})` adds the `generating` status (Phase 3 job queue will feed it via `TimelineArea.set_voice_progress`).
  - `src/ui_qt/media_assets.py`: `wav_peaks()` + `MediaAssets.take_peaks()` (cached by take hash and mtime); added the missing `MediaAssets.clear()` that the storage cleaner already called.
  - Tests: new `tests/test_qt_clip_items.py` (10 tests). Full suite: 755 passed (macOS, offscreen).
- **Completed (P2-2, branch `feat/p2-2-snapping`, stacked on P2-1):**
  - New `src/ui_qt/timeline/snapping.py` (pure): targets are the playhead, 00:00, timeline end, markers, segment bounds (subtitle spans) and clip edges on every track except the dragged clip (and a dragged voice clip's linked subtitle); 8 px reach; a move snaps whichever edge is nearer.
  - `src/ui_qt/timeline/view.py`: drags snap live (Snap toggle on, Alt off), showing the dashed snap guide, the chip `Snap · 00:46.00 (+1.00s)` and, for trims, the white edge line (`items.SnapGuideItem`, `SnapChipItem`, `TrimEdgeItem`). Esc cancels. One signal on release = one undo step.
  - `src/ui_qt/editor_window.py`: removed the old 180 ms playhead-only snap; a refused move now puts the clip back (it used to stay where it was dropped).
  - Tests: new `tests/test_qt_snapping.py` (12). Full suite: 767 passed.
  - Known gap for P2-4: refused edits still show a modal `QMessageBox` with the model's English error text; P2-4's error toasts replace it.
- **Completed (P2-3, branch `feat/p2-3-video-inspector`, stacked on P2-2):**
  - **User decision (2026-12-20):** the right inspector column (320 px) shows only while a clip is selected and hides otherwise (develop had hidden it for a wide preview). Voice/subtitle selections get the Segment inspector in Phase 3; until then they leave it hidden.
  - New `src/ui_qt/inspector/video_clip.py` (`VideoClipInspector`, editor-04): title "Video clip B", thumbnail strip from the sprite, In/Out source timecodes (Enter applies, Esc/bad input revert, refused trims show the real values), duration, original-audio volume slider (coalesced into one undo step) + Duck, Split (enabled only with the playhead inside the clip) and Delete. Locked video track disables the clip edits.
  - `src/core/timeline.py`: `set_orig_duck()`. `editor_window.py`: `_sync_inspector` / `_set_inspector_visible` (inspector takes its width from the preview), wiring. Timeline: Esc with no drag clears the selection.
  - Orphaned voice clips (their video moment was cut out) are flagged with a dashed amber outline and a tooltip (`VoiceView.orphaned`).
  - Tests: new `tests/test_qt_video_inspector.py` (10). Full suite: 777 passed.
- **Completed (P2-4, branch `feat/p2-4-toasts-recovery`, stacked on P2-3):**
  - New `src/ui_qt/toasts.py` (`Toast`, `ToastHost`, editor-04 spec): one toast at a time at the preview's bottom-right (20 px from the inspector, 18 px above the timeline), auto-hide 6 s, info/progress/error kinds. Split, Delete, Ripple delete and segment delete show a toast with "មិនធ្វើវិញ (Undo)"; Undo only applies while that edit is still the latest.
  - `EditorWindow._message` now shows error toasts instead of a modal `QMessageBox` (refused edits, import and save failures).
  - Autosave: `project_store.Autosaver` ticked by a 1 s timer writes `project.autosave.json` after 5 s of unsaved changes (saves still happen 400 ms after each edit; this covers failed saves and crashes). `EditorDocument.dirty` added.
  - New `src/ui_qt/dialogs/recovery.py`: on open, an autosave newer than `project.json` offers Restore (one undo step, then saved) or Discard.
  - Tests: new `tests/test_qt_toasts_recovery.py` (10); `test_qt_shell`/`test_qt_snapping` now check error toasts. Full suite: 787 passed.
  - Follow-up fix on the same branch: the macOS CI smoke run segfaulted intermittently after the app tests that open and close a window at once (reproduced locally about 1 in 3 runs). The recovery check's single-shot timer now has the window as its context, and toasts report their own dismissal instead of a Python lambda on `destroyed`; 6 clean runs after.
- **Completed (P2-5a, branch `feat/p2-5a-markers-in-out`, stacked on P2-4):** P2-5 is split in two PRs.
  - `src/core/timeline.py`: `toggle_marker`, `remove_marker`, `set_in_point`, `set_out_point` (In/Out stay ordered).
  - Timeline: markers draw an 8 px accent triangle on the ruler and a 1 px accent line through the tracks (`items.MarkerLineItem`); the In/Out range is accent at 15% over the ruler. Markers were already snap targets (P2-2).
  - Editor keys: M toggles a marker at the playhead, I / O set In / Out (pressed again on the same spot, cleared), and S, Delete, Shift+Delete are now bound (they were in the registry but had no handler, so Delete did nothing). The Delete keys act on the selection only.
  - Tests: new `tests/test_qt_markers_in_out.py` (6); `test_qt_shortcuts` uses `regenerate` as its unbound example. Full suite: 793 passed.
- **Completed (P2-5b, branch `feat/p2-5b-multiselect`, stacked on P2-5a):** multi-select and Copy / Paste.
  - Core (`src/core/timeline.py`): `selection_segments`, `selection_video`, `delete_selection(p, sel, ripple)` (one edit), `set_segments(p, ids, voice=, speed=, timing_policy=)` (only the fields given), `copy_payload` (plain data with offsets) and `paste(p, payload, at_us)` → (project, pasted selection). Pasted segments get new ids, anchor to the footage under them and re-use their take; a video paste over another clip is refused.
  - Timeline (`timeline/view.py`, `items.py`): `TimelineArea.selection` list with `set_selection` / `toggle_selected` / `keys_in`. Shift / Ctrl / Cmd+click toggles a clip; a plain click on a clip in a multi-selection collapses to it. A press on empty lanes seeks (quick seek, exact on release) and a drag from there draws a `MarqueeItem` that selects the clips it touches (the old lane scrub; the ruler still scrubs).
  - New `src/ui_qt/inspector/multi.py` (MultiInspector): count, and for segments voice / speed / timing policy with mixed values shown as "—"; Delete. Speed drags coalesce into one undo step.
  - Editor: multi inspector in the inspector stack while 2+ clips are selected; Delete / Shift+Delete on a selection; Copy (Ctrl/Cmd+C, status line) and Paste (Ctrl/Cmd+V at the playhead, pasted clips selected, toast with Undo; refused paste shows an error toast). `shortcuts.py`: `copy`, `paste`, and `TEXT_EDIT_KEYS` so Copy / Paste / Cut / Select All stay with a focused text field.
  - Tests: new `tests/test_qt_multiselect.py` (10). Full suite 803 passed locally. PRs #43 (P2-4) and #44 (P2-5a) merged on green.
- **Completed (P2-6, branch `feat/p2-6-edl-preview`, stacked on P2-5b):** the EDL preview was already built in P1-5 (`src/ui_qt/player/edl.py`: inline `edl://` of the video track, proxy when current, black/silent lavfi filler for gaps; `PlayerController.set_source` reloads at the playhead, or after `RELOAD_IDLE_MS = 250` of edit idle while playing). P2-6 checks it through the editor (T-Q10). New `tests/test_qt_preview_edl.py` (4): paused split + delete loads the cut at once at the playhead, undo reloads, a plain delete leaves filler; playing edits reload within 300 ms of the last edit at the current position; ripple delete shortens the preview. No code change was needed.
- **Completed (P2-7, branch `feat/p2-7-track-headers`, stacked on P2-6):** track headers and the original audio, reflected in the preview.
  - `player/controller.py`: `set_muted` and `set_volume` for mpv (the track gain is linear as in export; mpv's volume is cubic, so `100 * gain ** (1/3)` is sent, only when it changes). Before, orig-audio mute and volume only reached the QtMultimedia fallback.
  - `player/view.py` (MpvView) and `qt_player.py` (QtVideoView): `set_hidden`, which paints black while the sound goes on. The editor's `_apply_track_flags_to_preview` sets it from the video track's Hide.
  - The video track has no `muted` in the schema: its header Mute now toggles and shows the original-audio Mute (it was silently dropped before).
  - Lanes: clips on a hidden track draw at `HIDDEN_OPACITY` 0.3, on a muted voice track at `MUTED_OPACITY` 0.55; a locked track's clips select but do not start a move or trim.
  - Header Muted chip uses the spec amber (`track.chip.muted.bg/fg`, plan 4.2).
  - Tests: new `tests/test_qt_track_headers.py` (8). Full suite 815 passed locally.
  - Not done here: Duck cannot be heard in the preview until narration is mixed into it (P3-5, `lavfi-complex`); Duck already shows in the orig-audio lane label and the inspector.
- **Fix on P2-7's branch:** the P2-6 reload test measured wall-clock time and failed on the macOS release runner (414 ms vs a 400 ms bound). It now checks the single-shot 250 ms reload timer instead.
- **Completed (P2-8, branch `feat/p2-8-relink`, stacked on P2-7):** relink in the editor (plan 3.6).
  - `services/media_indexer.py`: `mark_missing(p)` (the open-time check: gone files become `missing`, found ones `ok`; returns the same project when nothing changed) and `relink_all(p, [(id, path, fingerprint)])` (one undoable edit).
  - New `src/ui_qt/dialogs/relink.py` (RelinkMediaDialog): old path, size, duration; "Choose file..." and "Search folder..." (same name first, then up to 20 other videos nearest in size). Exact match accepted at once; same length waits for "Use this file"; refused shows the reason. Emits `relinked(media_id, path)`.
  - Editor: `_check_missing_media` on open (`apply_system`, no undo step); preview relink banner "រកមិនឃើញវីដេអូដើម" + Relink button (`preview_panel.show_missing`); preview gets no EDL while a clip's media is missing; export blocked with an error toast and the dialog; `_apply_relink` batch-relinks the other missing media found under the new folder (exact matches only), retries indexing, toast with Undo, and reopens the dialog if some are still missing.
  - Media panel: "រកឯកសារវិញ (Relink)" button on missing rows (`relinkMediaRequested`). Timeline: video clips on missing media draw a red hatch (`VideoView.missing`).
  - Tests: new `tests/test_qt_relink.py` (10). `tests/test_qt_timeline.make_window` now writes placeholder files for fixture media paths that do not exist (`keep_paths=True` to keep them missing). Full suite 825 passed locally.
- **Completed (P2-9, branch `feat/p2-9-performance`, from main after #48):** performance pass for B4 (timeline pan and zoom at 60 fps, paint under 16 ms).
  - Measured by hand on this Mac (offscreen, synchronous viewport repaint): a one-hour source, 500 segments (voice + sub) and 100 video clips, 1 101 clip items, with one-hour peaks and a sprite loaded. Before: fit-1h paint 17.6 ms, 1-min zoom 88 ms, 10-s zoom 630 ms (waveform computed for the whole lane), pan 101 ms. After: fit-1h 7.4 ms (max 8.1), 10-min 6.5, 1-min 4.3, 10-s 2.8, pan median 4.3 / max 4.8; zoom relayout at most ~5 ms.
  - `timeline/items.py`:
    - `ClipItem.visible_rect(opt)`: the exposed rect cut to what the views show; waveforms and thumbnails only cover that.
    - `column_peaks` slices the peaks under the columns before the float32 conversion and `reduceat` (it used to convert and scan the whole hour per call).
    - rect and boundingRect cached in `place()`.
    - Clips narrower than `SOLID_W` (2 × radius + 2) draw as plain rects (`solid_colors()` per class), and `NarrowClipsItem` batches them by colour into one paint (`TimelineArea._update_narrow`, also on selection; a selected clip always draws itself).
  - `theme/qss.qcolor` caches parsed colours (and returns copies).
  - Tests: new `tests/test_qt_timeline_perf.py` (8, structural, no wall-clock bounds). Full suite 833 passed locally.
  - Measured but not changed: one edit on the 500-segment project costs ~68 ms (mostly `Project.copy()` and the timeline rebuild); opening that project in the window takes ~1.1 s. Worth a look with the core model later (B5 wants open under 1 s).
- **Phase 2 status:** P2-1 to P2-9 done (PRs #40-#48 merged, P2-9 PR pending). Deferred: Duck audible in preview (P3-5), status `missing` set only on open and after relink (not live while editing).
- **Next:** Phase 3 (plan 7.6), starting with P3-1.

### 2026-12-13 — Universal Prompt + Explicit Timestamp Engine, Handoff Docs & `main` Merge
- **Completed:**
  - Added deterministic explicit timestamp cue extractor (`extract_explicit_timestamp_cues`) supporting ASCII & Khmer numerals (`០-៩`), ranges (`00:00 - 00:15`, `នាទី X ដល់ Y`), single anchors (`វិនាទីទី X`, `at HH:MM:SS`), and smooth gap filling across any video genre in `src/utils/prompt_planner.py`.
  - Updated `src/utils/script_utils.py` (`build_khmer_script_prompts`) to inject `EXPLICIT TIMESTAMP COMMANDS ACTIVE` pinned constraints when timestamp pins are present.
  - Added unit tests in `tests/test_qt_ai_voice_panels.py` (`test_explicit_timestamp_and_multi_genre_prompt_cues`), verified live timestamped Khmer script generation on `dbfree.mp4` (`HAS_TIMESTAMP_PINS: True`, `SEGMENTS_COUNT: 10`, `FOREIGN: []`), checked zero UI emojis (`EMOJI_HITS: []`), and passed `226 passed` across Qt UI, Timecode, Export, and TTS tests.
  - Created persistent AI handoff system (`PROJECT_STATE.md`, `AGENTS.md`, `GEMINI.md`, `.agents/skills/aivs-project-context/SKILL.md`) and updated `README.md`.
  - Merged `develop` -> `main` cleanly.
- **Next Suggested Focus (when user asks):** Build & deploy updated Windows installer (`AIVideoStudio_Setup.exe`) once user confirms release testing, or expand interactive timeline trim/multi-clip editing per Figma design.

### Earlier Verified Milestones (Already on `develop`)
- `aa5910f`: Implemented 2-Stage Smart Prompt Planner (typo repair, deduplication, sequence preview card in `AiPanel.smart_card`) + verified live on `dbfree.mp4`.
- Figma UI/UX complete (`qEisCm82McaTdayC5Ed1fk` — 3 pages, 854 nodes).
- `cd1d1ef`: Goal-first script structure + static-screen explanation windows, 3-layer zero-Thai guard, `<source>_ai.mp4` export stem, global `WheelScrollGuard`, full-page `SettingsPanel`, Edge TTS websocket resilience, `media_indexer` safe Windows file replace.
