"""Intent: Define the errors of the Docker client."""

from typing import ClassVar

from cerberus.errors import CerberusError


class DockerUnavailableError(CerberusError):
    """The Docker service does not answer."""

    code: ClassVar[str] = "docker.unavailable"
    message: ClassVar[str] = "Docker does not answer. Start Docker, then try again."
    http_status: ClassVar[int] = 503


class DockerFailedError(CerberusError):
    """A Docker command fails or takes too long; the details give the end of its message."""

    code: ClassVar[str] = "docker.failed"
    message: ClassVar[str] = "A Docker command fails."
    http_status: ClassVar[int] = 502
