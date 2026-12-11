import os
import sys
from pathlib import Path

# Resolve base paths for both direct python run and PyInstaller .exe bundle
if getattr(sys, "frozen", False):
    # Running inside PyInstaller bundled .exe
    EXE_DIR = Path(sys.executable).resolve().parent
    # If placed inside dist/, check if root is parent, else EXE_DIR
    if (EXE_DIR.parent / "VoxCPM").exists():
        ROOT_DIR = EXE_DIR.parent
    else:
        ROOT_DIR = EXE_DIR
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", ROOT_DIR))
    ASSETS_DIR = BUNDLE_DIR / "assets"
else:
    # Running directly with python interpreter
    ROOT_DIR = Path(__file__).resolve().parent.parent.parent
    ASSETS_DIR = ROOT_DIR / "assets"

SRC_DIR = ROOT_DIR / "src"
ICONS_DIR = ASSETS_DIR / "icons"
LOGS_DIR = ROOT_DIR / "logs"
OUTPUT_DIR = ROOT_DIR / "output"
APP_CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AIVideoStudio" / "cache"


def get_default_user_videos_dir() -> Path:
    """Return user's personal Videos / Downloads / Desktop folder (never inside project temp/cache)."""
    for candidate in (Path.home() / "Videos", Path.home() / "Downloads", Path.home() / "Desktop", OUTPUT_DIR):
        try:
            if candidate.exists() and candidate.is_dir():
                return candidate
        except Exception:
            pass
    return Path.home()

CONFIG_FILE_PATH = ROOT_DIR / "config.json"
APP_LOG_PATH = LOGS_DIR / "app.log"

# Default Model & API Settings
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
SUPPORTED_GEMINI_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite"
]

DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
SUPPORTED_GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "allam-2-7b"
]

# VoCPM / Khmer TTS Endpoints & Voices
DEFAULT_VOCPM_API_URL = "https://api.vocpm.net/api/v1/tts"
VOCPM_VOICES = {
    "piseth": {
        "id": "piseth",
        "name_km": "ពិសិដ្ឋ",
        "gender": "ប្រុស (Male)",
        "desc": "សំឡេងបុរស ច្បាស់ រៀបរយ ពិរោះ ស័ក្តិសមសម្រាប់វីដេអូបង្រៀន"
    },
    "sreymom": {
        "id": "sreymom",
        "name_km": "ស្រីមុំ",
        "gender": "ស្រី (Female)",
        "desc": "សំឡេងស្រ្តី ទន់ភ្លន់ ធម្មជាតិ ពិរោះ ស័ក្តិសមសម្រាប់ព័ត៌មាន និងការណែនាំ"
    }
}

# Tone / Narration Styles
NARRATION_STYLES = [
    "បង្រៀន / អប់រំ (Educational & Step-by-Step)",
    "ធម្មជាតិ / ផ្លូវការ (Formal & Professional)",
    "ផ្សព្វផ្សាយ / ទាក់ទាញ (Marketing & Engaging)",
    "សម្រាយរឿង / និទាន (Storytelling & Dramatic)",
    "សប្បាយរីករាយ / កំប្លែង (Fun & Energetic)",
    "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)"
]

NARRATION_TONE_PRESETS = {
    "បង្រៀន / អប់រំ (Educational & Step-by-Step)": {
        "rate_mult": 1.14,
        "pitch": "+2Hz",
        "words_per_sec": 3.5,
        "hint_km": "ពន្យល់ច្បាស់ៗ ជាជំហានងាយយល់ ដូចអ្នកបង្ហាត់បង្រៀនផ្ទាល់",
        "style": "Warm, enthusiastic, expressive Cambodian teacher explaining clearly with engaging energy",
        "example_hook": "សួស្ដីអ្នកទាំងអស់គ្នា ថ្ងៃនេះខ្ញុំនឹងបង្ហាញវិធីដ៏ងាយស្រួលបំផុត ដើម្បីជួយឱ្យអ្នកធ្វើការងារនេះបានរហ័ស និងចំណេញពេលវេលាច្រើនជាងមុន។",
        "llm_directive": (
            "TONE = EDUCATIONAL CREATOR (បង្រៀន / អប់រំ):\n"
            "- Speak like a smart, warm, enthusiastic Cambodian YouTuber/creator teaching a friend beside you — never a dry 1-line UI label.\n"
            "- For every step shown on screen, explain BOTH WHAT to do AND WHY it helps or what tip to watch out for.\n"
            "- Use varied, lively conversational bridges (តោះមកមើលចំណុចសំខាន់នេះវិញ, កន្លែងនេះងាយស្រួលមែនទែន, ចំណុចពិសេសបន្ទាប់គឺ..., កុំភ្លេចចំណាំកន្លែងនេះណា!). Never repeat the exact same starter word consecutively."
        ),
    },
    "ធម្មជាតិ / ផ្លូវការ (Formal & Professional)": {
        "rate_mult": 1.05,
        "pitch": "-3Hz",
        "words_per_sec": 3.2,
        "hint_km": "សុភាព រៀបរយ ច្បាស់លាស់ ល្បឿនស្វាហាប់ ស័ក្តិសមសម្រាប់ព័ត៌មាន ឬបទបង្ហាញ",
        "style": "Confident, articulate, polished professional Cambodian broadcast narrator",
        "example_hook": "សូមស្វាគមន៍មកកាន់ការបង្ហាញលម្អិតអំពីប្រធានបទដ៏សំខាន់នាថ្ងៃនេះ ដែលនឹងជួយបើកទូលាយការយល់ដឹងថ្មីបន្ថែមទៀតដល់លោកអ្នក។",
        "llm_directive": (
            "TONE = FORMAL / DOCUMENTARY BROADCAST (ធម្មជាតិ / ផ្លូវការ):\n"
            "- Speak like an articulate Cambodian TV/documentary anchor: confident, substantive, respectful, and richly informative (never bare skeletal summaries).\n"
            "- Develop each point with clear context, real significance, and polished transitions.\n"
            "- Connect observations smoothly (ជាក់ស្ដែងយើងសង្កេតឃើញថា..., ទន្ទឹមនឹងនេះផងដែរ..., ចំណុចគួរឱ្យចាប់អារម្មណ៍បំផុតនោះគឺ...)."
        ),
    },
    "ផ្សព្វផ្សាយ / ទាក់ទាញ (Marketing & Engaging)": {
        "rate_mult": 1.22,
        "pitch": "+6Hz",
        "words_per_sec": 3.9,
        "hint_km": "ស្វាហាប់ ទាក់ទាញចំណាប់អារម្មណ៍លឿន បញ្ជាក់គុណប្រយោជន៍ និងជំរុញការចុច",
        "style": "High-energy, persuasive, exciting Cambodian commercial narrator",
        "example_hook": "ចង់ចំណេញពេលវេលាទ្វេដង ហើយបង្កើនប្រសិទ្ធភាពការងារឱ្យកាន់តែអស្ចារ្យមែនទេ? មកមើលចំណុចពិសេសមួយនេះទាំងអស់គ្នា ធានាថាមិនខកបំណងឡើយ!",
        "llm_directive": (
            "TONE = MARKETING & HIGH-RETENTION PROMO (ផ្សព្វផ្សាយ / ទាក់ទាញ):\n"
            "- Open with an irresistible hook addressing a real viewer desire or pain point.\n"
            "- Paint the tangible benefits and excitement behind what appears on screen with vivid, persuasive spoken Khmer.\n"
            "- Keep momentum high across every line and close with a warm, motivating Call-To-Action."
        ),
    },
    "សម្រាយរឿង / និទាន (Storytelling & Dramatic)": {
        "rate_mult": 1.06,
        "pitch": "-4Hz",
        "words_per_sec": 3.2,
        "hint_km": "ទឹកដមរៀបរាប់សាច់រឿង មានមនោសញ្ចេតនា ទាញអារម្មណ៍តាមដានពីដើមដល់ចប់",
        "style": "Expressive, emotional, captivating Cambodian storyteller with dramatic pacing",
        "example_hook": "គ្រាន់តែបើកឆាកឡើងភ្លាម បរិយាកាសដ៏ចម្លែកមួយបានគ្របដណ្ដប់ពេញផ្ទាំងឈុត ដែលធ្វើឱ្យគ្រប់គ្នានៅទីនោះចាប់ផ្ដើមមានអារម្មណ៍ងឿងឆ្ងល់មិនស្ទើរឡើយ។",
        "llm_directive": (
            "TONE = STORYTELLING / MOVIE RECAP (សម្រាយរឿង / និទាន):\n"
            "- NEVER open with classroom/tutorial greetings like 'សួស្ដីអ្នកទាំងអស់គ្នា ថ្ងៃនេះយើងនឹងសិក្សាពី...'. Pull the listener straight into the scene!\n"
            "- Narrate like a beloved Cambodian movie-recap creator: rich sensory details, inner feelings, suspense, and emotional weight in every scene.\n"
            "- Weave a gripping arc from opening atmosphere -> rising twist -> unforgettable climax so nothing feels flat or rushed."
        ),
    },
    "សប្បាយរីករាយ / កំប្លែង (Fun & Energetic)": {
        "rate_mult": 1.20,
        "pitch": "+8Hz",
        "words_per_sec": 3.8,
        "hint_km": "រួសរាយ កំប្លែងលេងសើចបែប Vlog ដូចនិយាយជាមួយមិត្តភក្តិ",
        "style": "Upbeat, cheerful, lively, friendly Cambodian vlog narrator",
        "example_hook": "អូហូ គ្នាយើងមើលឈុតនេះចុះ! គ្រាន់តែចូលមកដល់ភ្លាមគឺឡូយហួសស្មានតែម្ដង តោះចូលទៅឆែកមើលទាំងអស់គ្នាថាតើមានអ្វីពិសេសខ្លះ!",
        "llm_directive": (
            "TONE = FUN / VLOG / HUMOROUS CREATOR (សប្បាយរីករាយ / កំប្លែង):\n"
            "- Sound like a witty, expressive Cambodian friend chatting casually with viewers (គ្នាយើង, មើលចុះ, ឡូយកប់, អត់គួរឱ្យជឿសោះ!).\n"
            "- Give fun reactions AND real playful commentary on each moment instead of short dry remarks.\n"
            "- Keep the energy infectious, relatable, and conversational from start to finish."
        ),
    },
    "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)": {
        "rate_mult": 1.12,
        "pitch": "+1Hz",
        "words_per_sec": 3.4,
        "hint_km": "ចែករំលែកបទពិសោធន៍ គន្លឹះល្អៗ និងចំណេះដឹងដោយស្មោះត្រង់ ដូចនិយាយប្រាប់មិត្តភក្តិ",
        "style": "Sincere, warm, helpful Cambodian creator sharing personal experience and practical tips",
        "example_hook": "សួស្ដីអ្នកទាំងអស់គ្នា ថ្ងៃនេះខ្ញុំចង់ចែករំលែកបទពិសោធន៍ និងគន្លឹះល្អៗមួយចំនួន ដែលខ្ញុំធ្លាប់សាកល្បងហើយឃើញថាពិតជាមានប្រយោជន៍មែនទែន។",
        "llm_directive": (
            "TONE = SHARING & PRACTICAL TIPS (ចែករំលែក / ចំណេះដឹង):\n"
            "- Speak like a sincere, generous Cambodian friend sharing real-life experience, lessons learned, and practical shortcuts from the heart — warm and relatable, never lecturing.\n"
            "- Highlight helpful insights, personal takeaways, common mistakes to avoid, and why a tip matters in real use.\n"
            "- Use natural sharing phrases (ខ្ញុំចង់ចែករំលែកបន្តិចថា..., បទពិសោធន៍ផ្ទាល់របស់ខ្ញុំគឺ..., កន្លែងនេះជួយបានច្រើនមែនទែន..., សង្ឃឹមថាគន្លឹះនេះមានប្រយោជន៍ដល់អ្នកទាំងអស់គ្នាណា!)."
        ),
    },
}

# Supported Video Extensions
SUPPORTED_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm")
