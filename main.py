import sys
import os

# Suppress any child console/terminal windows globally on Windows GUI mode
if sys.platform == "win32":
    import subprocess
    _orig_popen = subprocess.Popen
    class _NoWindowPopen(_orig_popen):
        def __init__(self, *args, **kwargs):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)
    subprocess.Popen = _NoWindowPopen

# Ensure the root directory is on sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from src.utils.platform_utils import configure_tls_for_frozen

# Frozen builds: point HTTPS (requests, aiohttp, google-genai) at the bundled CA certificates
configure_tls_for_frozen()

from src.core.logger import app_logger
from src.core.paths import migrate_legacy_data

# Copy config/voices/projects from the old "next to the executable" layout into the
# per-user data folder. Must run before config/voice/project managers are imported.
migrate_legacy_data(app_logger)


def main():
    if "--smoke-test" in sys.argv:
        from src.smoke_test import run_smoke_test
        out = ""
        if "--smoke-out" in sys.argv:
            i = sys.argv.index("--smoke-out")
            out = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        sys.exit(run_smoke_test(out))

    try:
        from src.ui_qt.app import run_editor
    except ImportError as exc:
        app_logger.critical(f"The app cannot start: {exc}")
        print(f"The app cannot start: {exc}\nInstall its packages: python -m pip install -r requirements.txt",
              file=sys.stderr)
        sys.exit(1)
    sys.exit(run_editor(sys.argv[1:]))


if __name__ == "__main__":
    main()
