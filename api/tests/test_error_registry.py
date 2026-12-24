"""Intent: Test the registry of error codes."""

import importlib
import pkgutil
from typing import ClassVar

import pytest

import cerberus
from cerberus.errors import CerberusError, ConfigInvalidError
from cerberus.platform.http.errors import ErrorRegistryError
from cerberus.platform.http.registry import build_registry, error_classes

WORDS_MAX = 20


def import_all() -> None:
    for module in pkgutil.walk_packages(cerberus.__path__, "cerberus."):
        importlib.import_module(module.name)


def test_all_codes_are_unique_dotted_names() -> None:
    import_all()

    classes = error_classes()
    registry = build_registry(classes)

    assert len(registry) == len(classes)
    assert {"cerberus.error", "config.invalid", "logging.setup.failed"} <= set(registry)
    assert registry["config.invalid"].class_name == "ConfigInvalidError"


def test_all_titles_are_short_sentences() -> None:
    import_all()

    for entry in build_registry(error_classes()).values():
        assert len(entry.title.split()) <= WORDS_MAX, entry.code
        assert entry.title.endswith("."), entry.code
        assert 400 <= entry.status <= 599, entry.code


def test_duplicate_code_fails() -> None:
    with pytest.raises(ErrorRegistryError) as caught:
        build_registry([ConfigInvalidError, ConfigInvalidError])

    assert caught.value.details["reason"] == "duplicate"


@pytest.mark.parametrize("code", ["flat", "Upper.case", "a..b", "a.b-c", "a.", ""])
def test_malformed_code_fails(code: str) -> None:
    class Bad(CerberusError):
        pass

    Bad.code = code

    with pytest.raises(ErrorRegistryError) as caught:
        build_registry([Bad])

    assert caught.value.details["reason"] == "form"


def test_classes_of_tests_are_not_registered() -> None:
    class Local(CerberusError):
        code: ClassVar[str] = "test.local"

    assert Local not in error_classes()
