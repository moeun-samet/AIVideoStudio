import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Callable, Optional
from src.core.constants import APP_LOG_PATH
from src.core.paths import ensure_dirs

# Ensure data/logs/cache dirs exist before the first handler opens the log file
ensure_dirs()

class CallbackHandler(logging.Handler):
    """Custom logging handler that dispatches log messages to a GUI callback."""
    def __init__(self, callback: Optional[Callable[[str, str], None]] = None):
        super().__init__()
        self.callback = callback

    def emit(self, record):
        if self.callback:
            try:
                msg = self.format(record)
                self.callback(msg, record.levelname)
            except Exception:
                self.handleError(record)

def setup_logger(name: str = "AIVideoStudio") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    if not logger.handlers:
        # File handler
        file_handler = RotatingFileHandler(
            APP_LOG_PATH, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)

        # Console handler (windowed/frozen builds have no stdout)
        if sys.stdout is not None:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(logging.INFO)
            console_formatter = logging.Formatter("[%(asctime)s] [%(levelname)s]: %(message)s", datefmt="%H:%M:%S")
            console_handler.setFormatter(console_formatter)
            logger.addHandler(console_handler)

    return logger

app_logger = setup_logger()
