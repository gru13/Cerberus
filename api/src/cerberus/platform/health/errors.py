"""Intent: Define the errors of the health module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class NotReadyError(CerberusError):
    """One or more readiness checks fail; the details name the result of each check."""

    code: ClassVar[str] = "health.not_ready"
    message: ClassVar[str] = "The API is not ready."
    http_status: ClassVar[int] = 503
