"""Intent: Test the provider factory."""

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import cerberus
from cerberus.config import Settings
from cerberus.main import create_app
from cerberus.platform.blobs import LocalFolder
from cerberus.platform.errors import HostedModeError
from cerberus.platform.identity.auth import LocalAuth
from cerberus.platform.interfaces import ImageProvider, ProjectImage, ProjectSource
from cerberus.platform.providers import ModuleProviders, ProvidersDep, required

PACKAGE = Path(cerberus.__file__).parent
FACTORY = PACKAGE / "platform" / "providers.py"


# :::hlp:::
def mode_reads(source: str) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        match node:
            case ast.Attribute(attr="mode", ctx=ast.Load()):
                lines.append(node.lineno)
            case ast.Call(func=ast.Name(id="getattr"), args=[_, ast.Constant(value="mode"), *_]):
                lines.append(node.lineno)
            case ast.Constant(value="CERBERUS_MODE"):
                lines.append(node.lineno)
    return lines


class FakeImages:
    async def prepare(self, name: str, source: ProjectSource) -> ProjectImage:
        return ProjectImage(reference=source.repo_path, image_id="fake")


def image_client(modules: ModuleProviders | None) -> TestClient:
    app = create_app(modules)

    @app.get("/images")
    async def images(providers: ProvidersDep) -> str:
        return type(required(providers.images, "images")).__name__

    return TestClient(app)


# :::tst:::unit:::
@pytest.mark.parametrize(
    "source",
    [
        "x = settings.mode",
        "x = load_settings().mode == 'local'",
        "x = getattr(settings, 'mode')",
        "x = getattr(settings, 'mode', None)",
        "x = os.environ['CERBERUS_MODE']",
    ],
)
def test_scanner_finds_a_mode_read(source: str) -> None:
    assert mode_reads(source) == [1]


@pytest.mark.parametrize(
    "source", ["x = settings.log_level", "x.mode = 1", "x = {'mode': 'Use local.'}"]
)
def test_scanner_accepts_other_code(source: str) -> None:
    assert mode_reads(source) == []


def test_only_the_factory_reads_the_mode() -> None:
    reads = {path: mode_reads(path.read_text(encoding="utf-8")) for path in PACKAGE.rglob("*.py")}

    assert len(reads.pop(FACTORY)) == 1
    assert {str(path): lines for path, lines in reads.items() if lines} == {}


def test_hosted_mode_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "hosted")

    with pytest.raises(HostedModeError), TestClient(create_app()):
        pass

    assert "This version does not support hosted mode." in capsys.readouterr().err


def test_local_mode_gives_local_providers() -> None:
    app = create_app()

    with TestClient(app):
        providers = app.state.providers

    assert isinstance(providers.auth, LocalAuth)
    assert isinstance(providers.blobs, LocalFolder)
    assert (providers.images, providers.sandbox, providers.content) == (None, None, None)


def test_module_builder_supplies_a_provider() -> None:
    built: list[Settings] = []

    def build(settings: Settings) -> ImageProvider:
        built.append(settings)
        return FakeImages()

    with image_client(ModuleProviders(images=build)) as client:
        assert client.get("/images").json() == "FakeImages"
        assert client.get("/images").status_code == 200

    assert len(built) == 1


def test_missing_provider_gives_503() -> None:
    with image_client(None) as client:
        response = client.get("/images")

    assert response.status_code == 503
    assert response.json()["code"] == "providers.missing"
    assert response.json()["details"] == {"provider": "images"}
