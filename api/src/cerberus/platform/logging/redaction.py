"""Intent: Remove secrets from the values of a log line.

Why: The value patterns follow .githooks/pre-commit, plus bearer tokens and URL passwords.
"""

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

REDACTED = "[redacted]"
DEPTH_MAX = 8

# Why: the match is on the end of the key, so `token_count` and `input_tokens` stay visible.
SECRET_KEY = re.compile(
    r"(api_?keys?|token|passwords?|passwd|secrets?|secret_key|access_key|private_key"
    r"|authorization|cookies?|database_url|dsn)$"
)
SECRET_VALUE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{16,}"
    r"|gsk_[A-Za-z0-9]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r")"
    r"|(?i:\bbearer)\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"(?s:.*?)(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
)
# Why: the lookahead keeps `host:8000/path@x`, which is a port, not a password.
URL_PASSWORD = re.compile(r"(://[^\s/:@\"']*:)(?![0-9]{1,5}[/?#])[^\s\"']+(@)")
# Why: matches `key=x`, `key: x`, and quoted forms. The key must end there, so `token_count: 5`
# and `input_tokens: 4` stay visible.
ASSIGNED_SECRET = re.compile(
    r"(?i)((?:password|passwd|secret|token|api[_-]?key)[\"']?[ \t]*[:=][ \t]*b?)"
    r"(?:([\"'])(?:\\.|(?!\2)[^\\\n])*(\2)?|[^&\s\"']+)"
)


def redact_text(text: str) -> str:
    """Replace secret-looking parts of a string.

    Functional: Returns the string with each secret replaced by `[redacted]`.
    Technical: Three regular expression passes; O(length).
    """
    text = SECRET_VALUE.sub(REDACTED, text)
    text = URL_PASSWORD.sub(rf"\g<1>{REDACTED}\g<2>", text)
    return ASSIGNED_SECRET.sub(rf"\g<1>\g<2>{REDACTED}\g<3>", text)


def is_secret_key(key: str) -> bool:
    """Tell if a field name means that its value is a secret."""
    return SECRET_KEY.search(key.lower().replace("-", "_")) is not None


def redact_value(value: object, depth: int = 0) -> object:
    """Return a JSON-safe copy of a value without secrets.

    Functional: Cleans mappings, sequences, models, and strings at every level.
    Technical: Recursive walk; other objects become a redacted `repr` string.
    Limits: 8 levels; a deeper value becomes `[redacted]`.
    """
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return redact_text(value)
    if depth >= DEPTH_MAX:
        return REDACTED
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if isinstance(value, Mapping):
        return redact_mapping(value, depth)
    if isinstance(value, list | tuple | set | frozenset):
        return [redact_value(item, depth + 1) for item in value]
    return redact_text(repr(value))


def redact_mapping(value: Mapping[Any, object], depth: int = 0) -> dict[str, object]:
    """Return a copy of a mapping without secrets.

    Functional: A secret key hides its whole value; other values are cleaned.
    Technical: Keys become redacted strings; values go through `redact_value`.
    """
    cleaned: dict[str, object] = {}
    for key, item in value.items():
        name = str(key)
        hidden = is_secret_key(name)
        cleaned[redact_text(name)] = REDACTED if hidden else redact_value(item, depth + 1)
    return cleaned
