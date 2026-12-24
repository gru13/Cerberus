"""Intent: Define the errors of the logging module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class LoggingSetupError(CerberusError):
    """The logger cannot create or open its log file."""

    code: ClassVar[str] = "logging.setup.failed"
    message: ClassVar[str] = "The logger cannot write the log file."
