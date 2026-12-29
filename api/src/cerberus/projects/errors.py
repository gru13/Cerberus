"""Intent: Define the errors of the projects module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class ContentUnavailableError(CerberusError):
    """The content repository cannot be fetched or read."""

    code: ClassVar[str] = "content.unavailable"
    message: ClassVar[str] = "Cerberus cannot read the content repository."
    http_status: ClassVar[int] = 503


class ContentInvalidError(CerberusError):
    """The repository has a problem that stops the whole sync."""

    code: ClassVar[str] = "content.invalid"
    message: ClassVar[str] = "The content repository is not valid."
    http_status: ClassVar[int] = 422


class SyncBusyError(CerberusError):
    """A second sync starts while one runs."""

    code: ClassVar[str] = "content.sync_busy"
    message: ClassVar[str] = "A different sync runs now. Try again later."
    http_status: ClassVar[int] = 409


class SyncFailedError(CerberusError):
    """The sync stops for an unknown reason."""

    code: ClassVar[str] = "content.sync_failed"
    message: ClassVar[str] = "The sync fails."


class ProjectBuildError(CerberusError):
    """The image of a project does not build."""

    code: ClassVar[str] = "project.build_failed"
    message: ClassVar[str] = "The project image does not build."
    http_status: ClassVar[int] = 422
