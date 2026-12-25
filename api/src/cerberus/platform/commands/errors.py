"""Intent: Define the errors of the command runner."""

from typing import ClassVar

from cerberus.errors import CerberusError


class ProgramMissingError(CerberusError):
    """A program that Cerberus needs is not on PATH."""

    code: ClassVar[str] = "command.program_missing"
    message: ClassVar[str] = "A necessary program is not on this computer."
    http_status: ClassVar[int] = 503
