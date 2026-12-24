"""Intent: List every error code of the imported Cerberus error classes."""

import re
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from cerberus.errors import CerberusError
from cerberus.platform.http.errors import ErrorRegistryError

CODE_PATTERN = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
CLASSES_MAX = 1000


class ErrorEntry(BaseModel):
    """One registered error code."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    class_name: str
    title: str
    status: int


def error_classes() -> list[type[CerberusError]]:
    """Return CerberusError and each subclass that the cerberus package defines.

    Functional: Sees only imported modules; the registry test imports all of them first.
    Technical: Walks `__subclasses__` with a queue and no recursion.
    Limits: 1000 classes.
    """
    found: list[type[CerberusError]] = [CerberusError]
    for parent in found:
        for child in parent.__subclasses__():
            if child not in found and len(found) < CLASSES_MAX:
                found.append(child)
    return [c for c in found if c.__module__.split(".")[0] == "cerberus"]


def build_registry(classes: Iterable[type[CerberusError]]) -> dict[str, ErrorEntry]:
    """Map each error code to its entry.

    Functional: Each code is a lowercase dotted name and belongs to one class.
    Technical: One pass; a subclass that inherits a code counts as a duplicate.
    Errors: ErrorRegistryError (a duplicate code or a bad form).
    """
    registry: dict[str, ErrorEntry] = {}
    for cls in classes:
        if CODE_PATTERN.fullmatch(cls.code) is None:
            raise ErrorRegistryError(details={"class_name": cls.__name__, "reason": "form"})
        if cls.code in registry:
            raise ErrorRegistryError(details={"class_name": cls.__name__, "reason": "duplicate"})
        registry[cls.code] = ErrorEntry(
            code=cls.code, class_name=cls.__name__, title=cls.message, status=cls.http_status
        )
    return registry
