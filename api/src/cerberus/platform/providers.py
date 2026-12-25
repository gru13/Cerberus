"""Intent: Choose what each deployment mode provides (decision 0001).

A provider is an object that does one job, such as auth or blob storage, behind a fixed
interface. Each mode can use a different one, and the code that calls it stays the same.

Why: This is the only module that reads `settings.mode`.
    It has no KeyProvider and no EventBus: stories 8.3.3 and 8.4.4 add them.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import HTTPConnection

from cerberus.config import Settings
from cerberus.platform.blobs import BlobStore, LocalFolder
from cerberus.platform.errors import HostedModeError, ProviderMissingError
from cerberus.platform.identity.auth import AuthProvider, LocalAuth
from cerberus.platform.identity.roles import Role
from cerberus.platform.identity.schemas import IdentitySeed
from cerberus.platform.interfaces import ContentSource, ImageProvider, SandboxExecutor

LOCAL_NAME = "local"


# ==================== DATA ====================


# :::sch:::cfg:::
# build functions, not objects
class ModuleProviders(BaseModel):
    """The builders of the providers that other modules own.

    Why: Initiatives 2 and 4 pass their local builders here through `create_app`, so
        `platform/` does not import them and does not change.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    images: Callable[[Settings], ImageProvider] | None = None
    sandbox: Callable[[Settings], SandboxExecutor] | None = None
    content: Callable[[Settings], ContentSource] | None = None


# :::sch:::ctx:::
# finished, shared objects
class Providers(BaseModel):
    """The providers that one running API uses."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    auth: AuthProvider
    blobs: BlobStore
    images: ImageProvider | None
    sandbox: SandboxExecutor | None
    content: ContentSource | None


# ==================== HELPERS ====================


def _is_local(settings: Settings) -> bool:
    """Tell if the settings ask for local mode."""
    return settings.mode == "local"


# error when missing
def required[T](provider: T | None, name: str) -> T:
    """Return a provider that a request cannot do without.

    Functional: A missing provider stops the request with 503.
    Technical: A None check; `name` goes into the error details.
    Errors: ProviderMissingError (the provider is None).
    """
    if provider is None:
        raise ProviderMissingError(details={"provider": name})
    return provider


# ==================== CORE ====================


# :::fac:::
# first local user
def identity_seed(settings: Settings) -> IdentitySeed | None:
    """Return the identity that the database must hold from the first start.

    Functional: Local mode gives the local user with all roles. Hosted mode gives nothing.
    Technical: A fixed value; no I/O.
    """
    if not _is_local(settings):
        return None
    return IdentitySeed(
        org_slug=LOCAL_NAME,
        org_name="Local",
        handle=LOCAL_NAME,
        display_name="Local user",
        roles=frozenset(Role),
    )


# :::fac:::
def build_providers(
    settings: Settings,
    factory: async_sessionmaker[AsyncSession],
    modules: ModuleProviders,
) -> Providers:
    """Build the providers of the deployment mode.

    Functional: Local mode gives local auth, a blob folder, and the module providers.
    Technical: Calls each module builder one time; no I/O of its own.
    Errors: HostedModeError (the mode is hosted).
    Why: LocalAuth gives all roles to every caller, so hosted mode must not use it.
    """
    if not _is_local(settings):
        raise HostedModeError
    return Providers(
        auth=LocalAuth(factory, org_slug=LOCAL_NAME, handle=LOCAL_NAME),
        blobs=LocalFolder(settings.data_dir),
        images=modules.images(settings) if modules.images else None,
        sandbox=modules.sandbox(settings) if modules.sandbox else None,
        content=modules.content(settings) if modules.content else None,
    )


# :::dep:::
def get_providers(connection: HTTPConnection) -> Providers:
    """Return the providers that the lifespan puts on the application."""
    return connection.app.state.providers


# :::dep:::
type ProvidersDep = Annotated[Providers, Depends(get_providers)]
