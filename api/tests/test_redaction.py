"""Intent: Test that secrets never stay in log values."""

import pytest

from cerberus.platform.logging.redaction import redact_text, redact_value

# Why: fake secrets are built in parts, so the pre-commit hook does not block this file.
FAKE_SECRETS = [
    "sk-" + "ant-" + "a1" * 12,
    "sk-" + "proj-" + "b2" * 12,
    "ghp_" + "c3" * 18,
    "github_" + "pat_" + "d4" * 18,
    "AKIA" + "ABCDEFGH" * 2,
    "gsk_" + "e5" * 12,
    "AIza" + "f" * 35,
]


@pytest.mark.parametrize("secret", FAKE_SECRETS)
def test_secret_value_in_a_sentence(secret: str) -> None:
    assert redact_text(f"The key is {secret} now.") == "The key is [redacted] now."


def test_bearer_token() -> None:
    assert redact_text("Authorization: Bearer " + "abc123" * 4) == "Authorization: [redacted]"


def test_private_key_block() -> None:
    begin = "-----BEGIN " + "RSA PRIVATE KEY-----"
    end = "-----END " + "RSA PRIVATE KEY-----"

    assert redact_text(f"a {begin}\nMIIE\n{end} b") == "a [redacted] b"
    assert redact_text(f"a {begin}\nMIIE") == "a [redacted]"


@pytest.mark.parametrize("password", ["plainpw", "p@ss", "pa/ss#w?d", "12ab"])
def test_url_password(password: str) -> None:
    cleaned = redact_text(f"connect postgresql://user:{password}@db:5432/c failed")

    assert cleaned == "connect postgresql://user:[redacted]@db:5432/c failed"


def test_assigned_secret_in_text() -> None:
    assert redact_text("host=db password=plainpw x") == "host=db password=[redacted] x"


@pytest.mark.parametrize(
    "text",
    [
        "The task-runner-abcdefghij stops.",
        "http://127.0.0.1:8000/a@b",
        "postgresql://cerberus@127.0.0.1:5432/cerberus",
        "The token count is 12.",
    ],
)
def test_innocent_text_stays(text: str) -> None:
    assert redact_text(text) == text


def test_secret_keys_at_every_level() -> None:
    value = {
        "api_key": "a",
        "nested": [{"Authorization": "b", "db_password": "c", "set-cookie": "d"}],
        "database_url": "e",
        "github_token": {"x": "f"},
    }

    assert redact_value(value) == {
        "api_key": "[redacted]",
        "nested": [
            {"Authorization": "[redacted]", "db_password": "[redacted]", "set-cookie": "[redacted]"}
        ],
        "database_url": "[redacted]",
        "github_token": "[redacted]",
    }


def test_innocent_keys_stay() -> None:
    value = {"token_count": 3, "input_tokens": 4, "secretary": "x", "ok": True, "none": None}

    assert redact_value(value) == value


def test_other_objects_and_deep_values() -> None:
    class Holder:
        def __repr__(self) -> str:
            return "Holder " + FAKE_SECRETS[0]

    deep: object = "bottom"
    for _ in range(20):
        deep = [deep]

    assert redact_value(Holder()) == "Holder [redacted]"
    assert "bottom" not in str(redact_value(deep))
    assert redact_value(FAKE_SECRETS[0].encode()) == "b'[redacted]'"


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        ("password: hunter2 x", "password: [redacted] x"),
        ("{'password': 'hunter 2'}", "{'password': '[redacted]'}"),
        ('{"api_key": "hunter2", "n": 1}', '{"api_key": "[redacted]", "n": 1}'),
        ("api-key = hunter2", "api-key = [redacted]"),
        ("token='hunter2'", "token='[redacted]'"),
        ("db_password: b'hunter2'", "db_password: b'[redacted]'"),
        ('secret: "hun\\"ter2" x', 'secret: "[redacted]" x'),
        ('password: "hunter2', 'password: "[redacted]'),
    ],
)
def test_labelled_secret_in_text(text: str, cleaned: str) -> None:
    assert redact_text(text) == cleaned
    assert redact_text(cleaned) == cleaned


@pytest.mark.parametrize(
    "text",
    [
        "token_count: 5",
        "input_tokens: 4",
        "'token_count': 5",
        "The password is not correct.",
        "secretary: x",
    ],
)
def test_innocent_labels_stay(text: str) -> None:
    assert redact_text(text) == text
