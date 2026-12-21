# AI Video Studio (`AIVideoStudio`) — Khmer AI Screen-Recording & Voiceover Studio

កម្មវិធី **AI Video Studio** (PySide6 Desktop Application) សម្រាប់វិភាគវីដេអូអេក្រង់ និងវីដេអូទូទៅ បង្កើតស្គ្រីបជាភាសាខ្មែរតាមគោលដៅ និងម៉ោងកំណត់ច្បាស់លាស់ រួមជាមួយសំឡេង **Microsoft Edge Neural TTS ខ្មែរ** (ឬ **VoxCPM Voice Cloning**) និង Timeline Editor សម្រាប់កាត់ត និង Export ជា MP4។

> **សម្រាប់ Developer & AI Agent:** សូមអាន [`PROJECT_STATE.md`](./PROJECT_STATE.md) មុនគេដើម្បីដឹងពីស្ថានភាពគម្រោង និងសន្សំសំចៃ AI Token ព្រមទាំងអនុវត្ត Skill [`.agents/skills/aivs-project-context/SKILL.md`](./.agents/skills/aivs-project-context/SKILL.md)។ រាល់ការកែប្រែគម្រោង **ត្រូវតែ Update [`PROJECT_STATE.md`](./PROJECT_STATE.md)** មុនបិទការងារជានិច្ច។

---

## មុខងារសំខាន់ៗ (Core Features)

1. **Universal Smart Prompt + Explicit Timestamp Engine (`2-Stage Pipeline`):**
   - **Stage 1 (`src/utils/prompt_planner.py`):** ជួសជុលពាក្យខុសអក្ខរាវិរុទ្ធ (Typos), លុបកំណត់ត្រាដែល Paste ស្ទួនៗគ្នា, រៀបលំដាប់ការនិយាយ (Tutorial, Storytelling, Review, Sharing, News, Comedy ។ល។) និងចាប់យក **ម៉ោង/វិនាទីកំណត់** (`00:00 - 00:18`, លេខខ្មែរ `០០:១០ ដល់ ០០:២៥`, `វិនាទីទី 40`) ដើម្បីចាក់សោ (`pinned: True`) ឱ្យ AI និយាយតាមពេលវេលាជាក់ស្តែងភ្លាមៗ។
   - **Stage 2 (`src/utils/script_utils.py` + Groq / Gemini Vision):** វិភាគរូបភាពពីវីដេអូ (OCR + Visual Scene Detection) រួមផ្សំជាមួយគម្រោងជំហាន Stage 1 និង **3-Layer Zero-Thai Guard** ធានាស្គ្រីបភាសាខ្មែរស្អាត ១០០% គ្មានអក្សរថៃ ឬអក្សរបរទេសលាយឡំ។
   - **Preview Plan Card (`AiPanel`):** អនុញ្ញាតឱ្យមើល និងកែសម្រួលជំហានគម្រោងមុននឹងបង្កើតស្គ្រីបពេញ។

2. **សំឡេងខ្មែរធម្មជាតិ និង Voice Cloning (`src/services/vocpm_service.py`):**
   - **Microsoft Edge Neural TTS (លំនាំដើម):** `km-KH-PisethNeural` (ប្រុស) និង `km-KH-SreymomNeural` (ស្រី) ប្រើ WebSocket Pool ល្បឿនលឿន (គ្មានការលាយសំឡេង Google Translate) និង Preview Sample បានភ្លាមៗ។
   - **VoxCPM Voice Cloning (Optional Add-on):** គាំទ្រការ Clone សំឡេងផ្ទាល់ខ្លួន និងទាញយក Model ពីក្នុងទំព័រ **Settings**។

3. **Studio Timeline Editor & Full-Page Settings (`src/ui_qt/`):**
   - **Media Library & Interactive Timeline:** បង្ហាញ Preview វីដេអូ, Waveform, Subtitles Track, Voice Track, Cute Talking Mascot, Dual/Split Clipping, Text Overlays និង Ducking សំឡេងដើម។
   - **Full-Page Settings (`SettingsPanel`):** គ្រប់គ្រង API Keys (Groq & Gemini), លៃតម្រូវពណ៌ Theme ផ្ទាល់ខ្លួន (Custom UI Colors), សម្អាតទិន្នន័យបណ្តោះអាសន្ន (`storage_cleaner.py`) និងដំឡើង VoxCPM។
   - **Wheel Scroll Guard:** ការពារការ Scroll Mouse លើ UI Panel កុំឱ្យរំកិលតម្លៃ Slider ឬ Speed ដោយអចេតនា។
   - **Export ឆ្លាតវៃ (`studio_export.py` & `export_jobs.py`):** រក្សាឈ្មោះឯកសារដើម (`<source_name>_ai.mp4`), Burn Subtitles (`subtitle_renderer.py`), Animate Mascot តាមកម្រិតសំឡេង និងល្បឿន Export លឿនជាមួយ Progress Bar %។

4. **UI/UX Design Reference (Figma):**
   - រចនាបថពេញលេញលើ Figma (3 Pages: Design Tokens, Editor Workspace, Panels & Flows):
     https://www.figma.com/design/qEisCm82McaTdayC5Ed1fk

### ទំព័រដើម និង Editor (Phase 6a)
- កម្មវិធីបើកលើ **ទំព័រដើម (Home)**៖ គម្រោង (Ctrl+1), សំឡេង Clone (Ctrl+2), ការកំណត់ (Ctrl+3), មគ្គុទ្ទេសក៍ (Ctrl+4)។ **គម្រោងថ្មី** (Ctrl+N) ឬចុចលើគម្រោង ដើម្បីបើក Editor។ លើ macOS ប្រើ ⌘ ជំនួស Ctrl។
- របៀបប្រើជាជំហានៗ និងផ្លូវកាត់ក្តារចុចទាំងអស់ នៅក្នុងទំព័រ **មគ្គុទ្ទេសក៍ (Guide)**។
- Studio ចាស់ (Classic, CustomTkinter) ត្រូវបានដកចេញក្នុង Phase 6b។ គម្រោងចាស់ៗបើកបានធម្មតាក្នុង Editor។
- បញ្ជីប្រៀបធៀបមុខងារ៖ [`docs/editor-redesign/PARITY_CHECKLIST.md`](docs/editor-redesign/PARITY_CHECKLIST.md)។

---


## រចនាសម្ព័ន្ធគម្រោង (Architecture)

```text
suport/
├── main.py                              # Entrypoint ចម្បង (PySide6 Qt Studio)
├── run.bat                              # Script សម្រាប់ Run កម្មវិធីលើ Windows
├── packaging/                           # បង្កើត Windows Installer និង macOS DMG
├── PROJECT_STATE.md                     # ឯកសារតាមដានស្ថានភាពគម្រោង (Token-Saver Ledger)
├── AGENTS.md / GEMINI.md                # ច្បាប់សម្រាប់ AI Agent & Handoff Protocol
├── .agents/skills/aivs-project-context/ # Skill សម្រាប់រក្សាទុក Context និង Update State
├── src/
│   ├── core/config.py                   # រក្សាទុក Config ក្នុង %LOCALAPPDATA%\AIVideoStudio\
│   ├── utils/
│   │   ├── prompt_planner.py            # Stage 1 Smart Prompt + Explicit Timestamp Pinning
│   │   ├── script_utils.py              # Stage 2 Prompt Builder + 3-Layer Zero-Thai Guard
│   │   └── ffmpeg_utils.py              # FFmpeg duration/probe utilities
│   ├── services/
│   │   ├── groq_service.py              # Groq Vision OCR + Timed Khmer Script Generator
│   │   ├── gemini_service.py            # Gemini Vision + Script Fallback
│   │   ├── vocpm_service.py             # Edge Neural TTS WS Pool & VoxCPM Daemon
│   │   ├── media_indexer.py             # Waveform, Thumbnails & Safe Windows File Replace
│   │   ├── studio_export.py             # MP4 Render, Subtitle Burn & Mascot Overlay Mix
│   │   └── storage_cleaner.py           # Cache & Temp Render Cleanup
│   └── ui_qt/
│       ├── app.py / editor_window.py    # PySide6 Studio Shell, Timeline & Dock Navigation
│       ├── wheel_guard.py / widgets.py  # Custom Widgets, WheelScrollGuard & Theme Engine
│       ├── home/                        # Home Window: Projects, Voices, Settings, Guide
│       └── panels/                      # Media, AI, Voice, Edit, Export, Full-Page Settings
└── tests/                               # Pytest Unit & Headless Qt UI Verification Suite
```

---

## របៀបដំណើរការ និង Test (Quick Start & Testing)

### 1. ដំណើរការកម្មវិធី (Run Application)
```powershell
.\run.bat
```
ឬ Run ដោយផ្ទាល់តាម Python:
```powershell
python main.py
```

### 2. ដំណើរការ Automated Tests (Windows PowerShell 5.1)
```powershell
$env:QT_QPA_PLATFORM="offscreen"; python -m pytest tests/test_qt_ai_voice_panels.py tests/test_qt_shell.py tests/test_qt_app.py tests/test_qt_theme.py tests/test_core_timecode.py tests/test_studio_export.py tests/test_tts_engine.py -q
```

### 3. Build Installer (Windows & macOS)
```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # Windows
```
```bash
packaging/build_macos.sh                                               # macOS (Apple Silicon)
```
លទ្ធផលស្ថិតក្នុង `dist/`។ ព័ត៌មានលម្អិត៖ `docs/BUILDING.md` (ត្រូវ Build ពេលត្រូវការ Deploy)។

---

## សុវត្ថិភាព និងទីតាំងរក្សាទុកទិន្នន័យ (Security & Local Storage)

- **API Keys & User Settings** (`config.json`, `voice_profiles.json`) ត្រូវរក្សាទុកក្នុង `%LOCALAPPDATA%\AIVideoStudio\` ដោយស្វ័យប្រវត្តិ និងត្រូវបាន **Gitignore** ទាំងស្រុង — **ហាម Commit API Key ចូល Repository ជាដាច់ខាត**។
- **Projects & Temp Cache** ក៏រក្សាទុកក្នុង AppData ដើម្បីរក្សាថតកូដឱ្យស្អាត និងអាចលុបសម្អាតពីក្នុង **Settings → Storage Cleaner**។
