"""Intent: Connect the logger to its output sinks."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from cerberus.config import Settings
from cerberus.platform.constants import MB
from cerberus.platform.logging.errors import LoggingSetupError
from cerberus.platform.logging.events import EVENT_LOGGER_NAME
from cerberus.platform.logging.library import JsonLineFormatter, is_wanted

LOG_FILE_NAME = "cerberus.jsonl"
LOG_FILE_BYTES_MAX = 10 * MB
LOG_BACKUP_COUNT = 5
LOG_DIR_MODE = 0o700
HANDLER_NAME = "cerberus"
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")

# ==================== HELPERS ====================


def _open_log_file(data_dir: Path) -> RotatingFileHandler:
    """Create the log directory and open the rotating log file.

    Functional: The log directory is private to its owner.
    Technical: mkdir plus chmod, because the umask can change the mkdir mode.
    Limits: 10 MB per file, 5 backups.
    Errors: LoggingSetupError (the directory or file is not writable).
    """
    log_dir = data_dir / "logs"
    try:
        data_dir.mkdir(mode=LOG_DIR_MODE, parents=True, exist_ok=True)
        log_dir.mkdir(mode=LOG_DIR_MODE, exist_ok=True)
        log_dir.chmod(LOG_DIR_MODE)
        return RotatingFileHandler(
            log_dir / LOG_FILE_NAME,
            maxBytes=LOG_FILE_BYTES_MAX,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError as exc:
        details = {"path": str(log_dir), "reason": type(exc).__name__}
        raise LoggingSetupError(details=dict(details)) from exc


# ==================== CORE ====================


# :::inf:::
def reset_logging() -> None:
    """Remove and close the handlers that `configure_logging` added.

    Functional: Leaves handlers from other code in place.
    Technical: Finds our handlers on the root logger by their name.
    """
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == HANDLER_NAME]:
        root.removeHandler(handler)
        handler.close()
    logging.captureWarnings(False)


# :::inf:::
def configure_logging(settings: Settings, *, service: str) -> None:
    """Send all logs as JSON lines to stdout and to `<data_dir>/logs`.

    Functional: A second call replaces the first setup; lines do not repeat.
    Technical: Two stdlib handlers on the root logger; uvicorn loggers propagate to them.
    Errors: LoggingSetupError (the log file is not writable).
    """
    file_handler = _open_log_file(settings.data_dir)
    reset_logging()
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    for handler in (logging.StreamHandler(sys.stdout), file_handler):
        handler.set_name(HANDLER_NAME)
        handler.setFormatter(JsonLineFormatter(service))
        handler.addFilter(is_wanted)
        root.addHandler(handler)
    # Why: `uvicorn cerberus.main:app` installs plain text handlers before it loads the app.
    for name in UVICORN_LOGGERS:
        library_logger = logging.getLogger(name)
        library_logger.handlers.clear()
        library_logger.propagate = True
    logging.getLogger(EVENT_LOGGER_NAME).setLevel(settings.log_level.upper())
    logging.captureWarnings(True)
