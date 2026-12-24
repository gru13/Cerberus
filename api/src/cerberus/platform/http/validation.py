"""Intent: Describe the bad fields of a request without their values."""

import re
from collections.abc import Sequence
from typing import Any

from cerberus.errors import DetailValue
from cerberus.platform.logging.redaction import redact_text

FIELDS_MAX = 20
LOCATION_PARTS_MAX = 8
# Why: a part can be a key that the client chooses, so only a short plain name passes.
LOCATION_PART = re.compile(r"[A-Za-z0-9_-]{1,64}")
OMITTED_KEY = "fields_omitted"


def _location(parts: Sequence[object]) -> str:
    """Return a field location as a dotted name, with unsafe parts hidden."""
    texts = [str(part) for part in parts[:LOCATION_PARTS_MAX]]
    return redact_text(".".join(t if LOCATION_PART.fullmatch(t) else "?" for t in texts))


def field_details(errors: Sequence[Any]) -> dict[str, DetailValue]:
    """Map each bad field location to its pydantic error type.

    Functional: Gives entries such as `body.name: missing`; no input value and no message.
    Technical: Reads only `loc` and `type`; the first error of a location wins.
    Limits: 20 fields; `fields_omitted` counts the other errors.
    """
    details: dict[str, DetailValue] = {}
    for error in errors[:FIELDS_MAX]:
        details.setdefault(_location(error["loc"]), str(error["type"]))
    if len(errors) > FIELDS_MAX:
        details[OMITTED_KEY] = len(errors) - FIELDS_MAX
    return details
