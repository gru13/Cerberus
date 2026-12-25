"""Intent: Test the LocalFolder blob store."""

import asyncio
import os
import stat
from pathlib import Path

import pytest

from cerberus.platform import blobs
from cerberus.platform.blobs import BlobStore, LocalFolder
from cerberus.platform.errors import (
    BlobKeyError,
    BlobNotFoundError,
    BlobStoreError,
    BlobTooLargeError,
)

KEY = "runs/r1/diff.patch"
BAD_KEYS = [
    "runs/../secret.key",
    "runs/..",
    "/runs/a",
    "runs//a",
    "runs/a/",
    "runs/.hidden",
    "secret.key",
    "logs/x",
    "runs/a\n",
    "runs\\a",
    "runs",
    "runs/" + "a" * 129,
    "runs" + ("/" + "a" * 100) * 6,
]


# :::hlp:::
def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def files_under(path: Path) -> list[str]:
    return sorted(p.name for p in path.rglob("*") if p.is_file())


# :::tst:::unit:::
def test_local_folder_is_a_blob_store(tmp_path: Path) -> None:
    assert isinstance(LocalFolder(tmp_path), BlobStore)


def test_get_returns_the_bytes_of_put(tmp_path: Path) -> None:
    store = LocalFolder(tmp_path / "data")

    asyncio.run(store.put(KEY, b"\x00first\n"))

    assert asyncio.run(store.get(KEY)) == b"\x00first\n"
    assert asyncio.run(store.exists(KEY))
    assert (tmp_path / "data" / KEY).read_bytes() == b"\x00first\n"


def test_put_replaces_an_existing_blob(tmp_path: Path) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"a long first value"))

    asyncio.run(store.put(KEY, b"second"))

    assert asyncio.run(store.get(KEY)) == b"second"
    assert files_under(tmp_path) == ["diff.patch"]


def test_delete_twice_gives_no_error(tmp_path: Path) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"x"))

    asyncio.run(store.delete(KEY))
    asyncio.run(store.delete(KEY))

    assert not asyncio.run(store.exists(KEY))


def test_get_of_a_missing_blob_fails(tmp_path: Path) -> None:
    with pytest.raises(BlobNotFoundError):
        asyncio.run(LocalFolder(tmp_path).get(KEY))


def test_a_directory_is_not_a_blob(tmp_path: Path) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"x"))

    assert not asyncio.run(store.exists("runs/r1"))
    with pytest.raises(BlobNotFoundError):
        asyncio.run(store.get("runs/r1"))
    asyncio.run(store.delete("runs/r1"))
    assert asyncio.run(store.get(KEY)) == b"x"


@pytest.mark.parametrize("key", BAD_KEYS)
def test_every_method_rejects_a_bad_key(tmp_path: Path, key: str) -> None:
    store = LocalFolder(tmp_path / "data")
    calls = (
        lambda: store.put(key, b"x"),
        lambda: store.get(key),
        lambda: store.exists(key),
        lambda: store.delete(key),
    )

    for call in calls:
        with pytest.raises(BlobKeyError) as caught:
            asyncio.run(call())
        assert caught.value.details in ({"reason": "form"}, {"reason": "length"})

    assert list(tmp_path.iterdir()) == []


def test_a_key_at_the_length_limits_works(tmp_path: Path) -> None:
    key = "snapshots" + ("/" + "a" * 128) * 3 + "/" + "b" * 115
    store = LocalFolder(tmp_path)

    asyncio.run(store.put(key, b"x"))

    assert len(key) == 512
    assert asyncio.run(store.get(key)) == b"x"


def test_put_rejects_a_blob_that_is_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(blobs, "BLOB_BYTES_MAX", 4)
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"1234"))

    with pytest.raises(BlobTooLargeError):
        asyncio.run(store.put(KEY, b"12345"))

    assert asyncio.run(store.get(KEY)) == b"1234"


def test_get_rejects_a_file_that_is_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"12345"))
    monkeypatch.setattr(blobs, "BLOB_BYTES_MAX", 4)

    with pytest.raises(BlobTooLargeError):
        asyncio.run(store.get(KEY))


def test_a_failed_replace_keeps_the_old_blob(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put(KEY, b"old"))

    def fail(source: str, target: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(BlobStoreError) as caught:
        asyncio.run(store.put(KEY, b"new"))

    assert caught.value.details == {"reason": "PermissionError"}
    assert asyncio.run(store.get(KEY)) == b"old"
    assert files_under(tmp_path) == ["diff.patch"]


def test_files_and_directories_are_private(tmp_path: Path) -> None:
    probe = tmp_path / "probe"
    probe.touch()
    probe.chmod(0o600)
    if mode(probe) != 0o600:
        pytest.skip("This file system ignores chmod.")
    root = tmp_path / "data"
    old_umask = os.umask(0)
    try:
        asyncio.run(LocalFolder(root).put(KEY, b"x"))
    finally:
        os.umask(old_umask)

    assert [mode(root), mode(root / "runs"), mode(root / "runs/r1")] == [0o700] * 3
    assert mode(root / KEY) == 0o600


def test_a_file_in_place_of_a_directory_fails(tmp_path: Path) -> None:
    store = LocalFolder(tmp_path)
    asyncio.run(store.put("runs/r1", b"x"))

    calls = (
        lambda: store.put(KEY, b"y"),
        lambda: store.get(KEY),
        lambda: store.exists(KEY),
        lambda: store.delete(KEY),
    )

    for call in calls:
        with pytest.raises(BlobStoreError):
            asyncio.run(call())
    assert asyncio.run(store.get("runs/r1")) == b"x"
