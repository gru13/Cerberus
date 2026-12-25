"""Intent: Keep every test away from the real environment."""

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog

from backup_support import postgres_tools
from cerberus.platform.logging import reset_logging
from cerberus.platform.logging.events import EVENT_LOGGER_NAME
from database import empty_database, migrated_database, session_database

__all__ = ["empty_database", "migrated_database", "postgres_tools", "session_database"]


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in [n for n in os.environ if n.upper().startswith("CERBERUS_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CERBERUS_DATA_DIR", str(tmp_path / "data"))
    structlog.contextvars.clear_contextvars()
    yield
    reset_logging()
    logging.getLogger(EVENT_LOGGER_NAME).setLevel(logging.NOTSET)
    structlog.contextvars.clear_contextvars()
