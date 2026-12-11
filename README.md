# AI Video Studio - Enterprise Khmer Voiceover & Video Pipeline

កម្មវិធី Desktop (Python GUI) កម្រិតអាជីព (Enterprise Grade) រចនាបថ **ខ្មៅប្រផេះ (Dark Slate / Charcoal `#0f0f11` & `#1b1b1f`)** **គ្មាន Emoji (No Emojis)** ដោយប្រើ **Geometric Vector Icons & Refined Typography** សម្រាប់ដំណើរការបង្កើតវីដេអូបង្រៀន (Tutorial/Education) ឬវីដេអូផ្សព្វផ្សាយដោយស្វ័យប្រវត្តិតាមរយៈ **Gemini API** និង **VoCPM (Khmer TTS: ពិសិដ្ឋ / ស្រីមុំ)**។

---

### រចនាសម្ព័ន្ធ Project (Clean Architecture & Folder Structure)

```
AIVideoStudio/
│
├── main.py                     # Entry point ចម្បង (+ `--smoke-test`)
├── run.bat                     # ចុចបើកកម្មវិធីភ្លាមៗលើ Windows (ពី source)
├── requirements.txt            # Python Dependencies របស់កម្មវិធី
├── requirements-build.txt      # PyInstaller / pytest សម្រាប់ Build
│
├── assets/
│   ├── icons/                  # Vector-like PNG Icons + app.ico / app_logo.png
│   ├── fonts/                  # Font ខ្មែរ (Khmer OS Battambang, Kantumruy Pro)
│   └── voices/                 # សំឡេងគំរូដែលភ្ជាប់មកជាមួយកម្មវិធី
│
├── src/
│   ├── __version__.py          # លេខកំណែ, Bundle ID, Publisher (កន្លែងតែមួយ)
│   ├── smoke_test.py           # ការត្រួតពិនិត្យខ្លួនឯង (Headless self-check)
│   ├── core/
│   │   ├── paths.py            # ទីតាំង Folder ទាំងអស់ (User data, Logs, Cache, Assets)
│   │   ├── config.py           # Configuration Management (config.json)
│   │   ├── constants.py        # Default Settings, Endpoints, Voice Metadata
│   │   ├── logger.py           # Structured Logging (app.log)
│   │   ├── project_manager.py  # Project Library
│   │   └── voice_manager.py    # Voice Profiles
│   ├── services/
│   │   ├── gemini_service.py   # Upload Video -> Gemini Analysis -> Khmer Script
│   │   ├── vocpm_service.py    # VoxCPM Voice Clone Client
│   │   ├── voxcpm_engine_installer.py  # ដំឡើង/លុប ម៉ាស៊ីន Voice Clone ពី Settings
│   │   └── video_processor.py  # FFmpeg Audio Ducking & Video Muxing Pipeline
│   ├── ui/                     # Theme, Icons, Main Window, Tabs (components/)
│   └── utils/
│       ├── platform_utils.py   # ភាពខុសគ្នារវាង Windows / macOS / Linux
│       ├── ffmpeg_utils.py     # FFmpeg Probing & Binary Locator
│       └── file_utils.py       # Formatters, Sanitizers, Helpers
│
├── VoxCPM/                     # Source របស់ម៉ាស៊ីន Voice Clone + voxcpm_worker.py
├── packaging/                  # Build Scripts: PyInstaller spec, Inno Setup, macOS sign/DMG
├── .github/workflows/          # CI (Tests) និង Release (Installer Windows + macOS)
├── tests/                      # Unit Tests (pytest)
├── docs/BUILDING.md            # ការណែនាំលម្អិតពី Build / Release (English)
└── legacy/, scripts/legacy/    # Build Scripts ចាស់ (រក្សាទុកសម្រាប់ជាឯកសារយោងប៉ុណ្ណោះ)
```

---

### ដំណើរការការងារ (Workflow Pipeline)

```
[ជ្រើសរើស Video + បញ្ចូល Goal] 
          │
          ▼
[Gemini 2.5 Video Analysis] ────► វិភាគសកម្មភាពលើអេក្រង់វីដេអូ រួចសរសេរ Script ខ្មែរតាម Timecode
          │
          ▼
[Script Review & Editor] ────────► អ្នកប្រើប្រាស់អាចពិនិត្យ ឬកែសម្រួលអក្សរខ្មែរមុននឹងផលិតសំឡេង
          │
          ▼
[VoCPM Khmer TTS API] ──────────► បម្លែង Script ទៅជាសំឡេង ពិសិដ្ឋ (ប្រុស) ឬ ស្រីមុំ (ស្រី)
          │
          ▼
[FFmpeg Audio Ducking & Muxing] ─► បន្ថយសំឡេងដើម (Ducking) និងបញ្ចូលសំឡេងអត្ថាធិប្បាយទៅក្នុងវីដេអូ
          │
          ▼
[Output Video សម្រេច] ────────────► ទទួលបាន Video ដែលមានសំឡេងអត្ថាធិប្បាយយ៉ាងពិរោះ និងត្រឹមត្រូវ!
```

---

### ការដំឡើងកម្មវិធី (Install)

ទាញយក Installer ពីទំព័រ [Releases](https://github.com/moeun-samet/AIVideoStudio/releases)៖

- **Windows 10/11 (x64):** `AIVideoStudio-Setup-<version>-x64.exe` → ចុច Next រហូតដល់ចប់ (មិនត្រូវការសិទ្ធិ Admin)។ កម្មវិធីនឹងមាននៅក្នុង Start Menu។
- **macOS (Apple Silicon):** បើក `AIVideoStudio-<version>-arm64.dmg` → អូស **AI Video Studio** ចូលទៅក្នុង **Applications**។
  - បើ macOS ប្រាប់ថា "cannot be opened" (Build មិនទាន់មាន Developer ID)៖ ចុច Right-click លើកម្មវិធី → **Open** ម្តងដំបូង។

---

### ដំណើរការពី Source (Run from Source)

ត្រូវការ **Python 3.12**។

**Windows**
```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py        # ឬចុច double-click លើ run.bat
```

**macOS**
```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

ត្រួតពិនិត្យ៖ `python -m pytest -q` (Unit Tests) និង `python main.py --smoke-test` (ពិនិត្យខ្លួនឯងដោយមិនបើកផ្ទាំង, បង្ហាញលទ្ធផលជា JSON)។

---

### បង្កើត Installer (Build)

| ប្រព័ន្ធ | Command | លទ្ធផល |
|---|---|---|
| Windows (ត្រូវការ [Inno Setup 6](https://jrsoftware.org/isdl.php)) | `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1` | `dist\AIVideoStudio-Setup-<version>-x64.exe` |
| macOS (ត្រូវការ Xcode Command Line Tools) | `bash packaging/build_macos.sh` | `dist/AIVideoStudio-<version>-arm64.dmg` |

Script ទាំងពីរនឹង៖
- រត់ Tests;
- Build ដោយ PyInstaller;
- ពិនិត្យថាមិនមាន `config.json` ឬ API Key ជាប់ក្នុង Build;
- សាកល្បងកម្មវិធីដែលបាន Build;
- បង្កើត Installer។

ព័ត៌មានលម្អិត (Signing, Notarization, Environment Variables)៖ សូមមើល [docs/BUILDING.md](docs/BUILDING.md)។

### ការចេញផ្សាយ (Release)

1. ប្តូរលេខកំណែ `__version__` ក្នុង `src/__version__.py` រួច Commit។
2. បង្កើត Tag ហើយ Push៖ `git tag v1.0.1 && git push origin v1.0.1`
3. GitHub Actions (`release.yml`) នឹង Build និងសាកល្បងដំឡើង Installer ទាំង Windows និង macOS ដោយស្វ័យប្រវត្តិ។ បន្ទាប់មក វាបង្កើត GitHub Release ដែលមាន Installer ទាំងពីរ និង `SHA256SUMS.txt`។

**Code Signing (ស្រេចចិត្ត)៖**
- បន្ថែម Secrets ក្នុង GitHub → Settings → Secrets and variables → Actions៖
  - **macOS:** `MAC_CERT_P12_BASE64`, `MAC_CERT_PASSWORD`, `MAC_CODESIGN_IDENTITY`, `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD`
  - **Windows:** `WIN_CERT_PFX_BASE64` និង `WIN_CERT_PASSWORD` (ឬ `WIN_SIGN_CMD`)
- បើគ្មាន Secrets ទាំងនេះ Build នៅតែដំណើរការ ប៉ុន្តែគ្មាន Signature។

---

### ទីតាំងទិន្នន័យអ្នកប្រើ (Where User Data Lives)

កម្មវិធីមិនសរសេរអ្វីចូលក្នុង Folder កម្មវិធីទេ។ ការកំណត់ API Keys, Voice Profiles, សំឡេង Clone និង Projects ត្រូវបានរក្សាទុកនៅ៖

| | Windows | macOS |
|---|---|---|
| ការកំណត់ & ទិន្នន័យ | `%LOCALAPPDATA%\AIVideoStudio\` | `~/Library/Application Support/AIVideoStudio/` |
| Logs | `%LOCALAPPDATA%\AIVideoStudio\Logs\` | `~/Library/Logs/AIVideoStudio/` |
| Cache | `%LOCALAPPDATA%\AIVideoStudio\Cache\` | `~/Library/Caches/AIVideoStudio/` |
| វីដេអូដែលនាំចេញ (ប្តូរបានក្នុង Settings) | `Videos\AI Video Studio` | `~/Movies/AI Video Studio` |

- **ការផ្ទេរពីកំណែចាស់:** នៅពេលបើកលើកដំបូង កម្មវិធីនឹង **ចម្លង** (មិនមែនផ្លាស់ទី) `config.json`, `voice_profiles.json` និង `data/projects.json` ពី Folder ចាស់មកទីតាំងថ្មីដោយស្វ័យប្រវត្តិ។
- **Portable Mode:** ដាក់ឯកសារទទេឈ្មោះ `portable.flag` នៅក្បែរកម្មវិធី (ឬកំណត់ `AIVS_PORTABLE=1`)។ ពេលនោះ ទិន្នន័យទាំងអស់នឹងនៅក្បែរកម្មវិធីដូចកំណែចាស់។

**កំណត់កម្មវិធីឡើងវិញ (Reset):**
1. បិទកម្មវិធី។
2. លុប Folder ទិន្នន័យខាងលើ៖
   - **Windows:** `%LOCALAPPDATA%\AIVideoStudio`
   - **macOS:** `~/Library/Application Support/AIVideoStudio`, `~/Library/Caches/AIVideoStudio` និង `~/Library/Logs/AIVideoStudio`
3. បើកកម្មវិធីម្តងទៀត។ វីដេអូដែលបាននាំចេញរួច មិនត្រូវបានលុបទេ។

---

### ម៉ាស៊ីន Voice Clone (VoxCPM, ស្រេចចិត្ត)

Installer មិនរួមបញ្ចូល PyTorch ទេ ដើម្បីឱ្យ Installer តូច។

**របៀបដំឡើង:**
1. ទៅកាន់ **Settings → សំឡេង & ល្បឿន → ម៉ាស៊ីន Voice Clone**។
2. ចុច **ដំឡើង Voice Clone Engine**។
3. កម្មវិធីនឹងដំឡើង Python ឯកជន និង PyTorch ដោយស្វ័យប្រវត្តិ៖
   - **Windows:** ប្រើ CUDA បើមាន NVIDIA GPU
   - **macOS:** ប្រើ GPU របស់ Apple Silicon (MPS)
   - បើគ្មាន GPU ទេ វាប្រើ CPU

**ទំហំ:**
- ប្រហែល 1.4 GB នៅលើ Mac (Windows ជាមួយ CUDA ធំជាងនេះ)។
- លើកដំបូងដែលប្រើ Voice Clone កម្មវិធីនឹងទាញយក Model (~2.5 GB) បន្ថែម។

**របៀបលុប:** ចុច **លុប Engine ចេញ** ដើម្បីលុបតែម៉ាស៊ីន Voice Clone ប៉ុណ្ណោះ។ សំឡេង និងការកំណត់របស់អ្នកមិនត្រូវបានលុបទេ។
