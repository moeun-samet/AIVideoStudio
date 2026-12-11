# AI Video Studio - Enterprise Khmer Voiceover & Video Pipeline

កម្មវិធី Desktop (Python GUI) កម្រិតអាជីព (Enterprise Grade) រចនាបថ **ខ្មៅប្រផេះ (Dark Slate / Charcoal `#0f0f11` & `#1b1b1f`)** **គ្មាន Emoji (No Emojis)** ដោយប្រើ **Geometric Vector Icons & Refined Typography** សម្រាប់ដំណើរការបង្កើតវីដេអូបង្រៀន (Tutorial/Education) ឬវីដេអូផ្សព្វផ្សាយដោយស្វ័យប្រវត្តិតាមរយៈ **Gemini API** និង **VoCPM (Khmer TTS: ពិសិដ្ឋ / ស្រីមុំ)**។

---

### រចនាសម្ព័ន្ធ Project (Clean Architecture & Folder Structure)

```
d:\project_pos\tools\suport\
│
├── assets\
│   └── icons\                  # Vector-like PNG Icons (គ្មាន Emoji)
│
├── logs\
│   └── app.log                 # File កត់ត្រារាល់ Logs នៃដំណើរការប្រព័ន្ធ
│
├── output\                     # Folder ផ្ទុកឯកសារសំឡេង និងវីដេអូសម្រេច
│
├── src\
│   ├── core\
│   │   ├── config.py           # Configuration Management (config.json)
│   │   ├── constants.py        # Default Settings, Endpoints, Voice Metadata
│   │   ├── exceptions.py       # Custom App Exceptions
│   │   └── logger.py           # Multi-handler Structured Logging
│   │
│   ├── services\
│   │   ├── gemini_service.py   # Upload Video -> Gemini 2.5 Analysis -> Khmer Script
│   │   ├── vocpm_service.py    # Dedicated VoCPM Client (ពិសិដ្ឋ & ស្រីមុំ)
│   │   └── video_processor.py  # FFmpeg Audio Ducking & Video Muxing Pipeline
│   │
│   ├── ui\
│   │   ├── theme.py            # Dark Slate Gray Colors & Font Definitions
│   │   ├── icons.py            # Dynamic Icon Generation & Caching
│   │   ├── main_window.py      # App Controller & Tab Navigation
│   │   └── components\
│   │       ├── sidebar.py      # Navigation Sidebar
│   │       ├── studio_tab.py   # Studio: Video Upload, Goal, Review, 1-Click Run
│   │       ├── clone_tab.py    # Voice Clone: Upload Audio Sample, Test & Set Active
│   │       ├── settings_tab.py # Settings: Gemini Key, VoCPM Token & URL
│   │       ├── guide_tab.py    # សៀវភៅណែនាំលម្អិត
│   │       └── log_viewer.py   # Real-time Terminal Log Console
│   │
│   └── utils\
│       ├── ffmpeg_utils.py     # FFmpeg Probing & Binary Locator
│       └── file_utils.py       # Formatters, Sanitizers, Helpers
│
├── config.json                 # Auto-generated application configuration
├── requirements.txt            # Python Dependencies
├── main.py                     # Entry point ចម្បង
├── build_exe.py                # PyInstaller Compiler Script
├── build_exe.bat               # Batch file ចុច Build ទៅជា .EXE
├── run.bat                     # Batch file ចុចបើកដំណើរការកម្មវិធីភ្លាមៗ
└── README.md                   # ឯកសារណែនាំគម្រោង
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

### របៀបដំណើរការ (How to Run & Build)

1. **ដំណើរការកម្មវិធីភ្លាមៗ (Run):**
   - ចុច double-click លើ [run.bat](file:///d:/project_pos/tools/suport/run.bat) ឬវាយ `python main.py` ក្នុង terminal។

2. **បម្លែងទៅជា `.exe` (Build to Standalone EXE):**
   - ចុច double-click លើ [build_exe.bat](file:///d:/project_pos/tools/suport/build_exe.bat)។
   - វានឹងដំណើរការ PyInstaller ដោយស្វ័យប្រវត្តិនាំចេញជាឯកសារ `dist\AIVideoStudio.exe` មួយគ្រាប់ដែលមិនបាច់ត្រូវការ Python លើម៉ាស៊ីនផ្សេងក៏អាចបើកដំណើរការបាន!
