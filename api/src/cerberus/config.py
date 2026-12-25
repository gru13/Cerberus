"""Intent: Load the process settings from the CERBERUS_* environment variables.

Why: User settings in the database are a different thing (story 8.2.4).
Code outside this module does not branch on `mode` (story 8.3.1).
"""

from pathlib import Path
from typing import Final, Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, ValidationError, field_validator
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, SettingsConfigDict

from cerberus.errors import ConfigInvalidError, DetailValue

ENV_PREFIX = "CERBERUS_"
DATABASE_URL_DEFAULT = "postgresql://cerberus@127.0.0.1:5432/cerberus"
DATA_DIR_DEFAULT = Path("~/.cerberus")
DOCKER_HOST_DEFAULT = "unix:///var/run/docker.sock"
# Why: these are LiteralString constants, which PydanticCustomError requires.
DATABASE_URL_ERROR: Final = "database_url"
DATA_DIR_ERROR: Final = "data_dir"
DOCKER_HOST_ERROR: Final = "docker_host"
DATABASE_URL_REASON: Final = "Use a postgresql URL."
DATA_DIR_REASON: Final = "Use an absolute path."
DOCKER_HOST_REASON: Final = "Use unix:///path or tcp://host:port."
# Why: fixed reasons never repeat the input value, which can be a password.
REASONS = {
    "mode": "Use local or hosted.",
    "database_url": DATABASE_URL_REASON,
    "data_dir": DATA_DIR_REASON,
    "docker_host": DOCKER_HOST_REASON,
    "log_level": "Use debug, info, warning, or error.",
}

type LogLevel = Literal["debug", "info", "warning", "error"]


class Settings(BaseSettings):
    """Settings of one Cerberus process.

    Functional: Holds the validated values; `database_url` stays hidden in repr and dumps.
    Technical: Frozen pydantic-settings model; reads the environment only, not a `.env` file.
    Invariants: `data_dir` is absolute; `database_url` has a postgresql scheme.
        `docker_host` is a unix socket path or a TCP host with a port.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, extra="ignore", frozen=True, hide_input_in_errors=True
    )

    mode: Literal["local", "hosted"] = "local"
    database_url: SecretStr = SecretStr(DATABASE_URL_DEFAULT)
    data_dir: Path = DATA_DIR_DEFAULT
    docker_host: str = DOCKER_HOST_DEFAULT
    log_level: LogLevel = "info"

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        """Accept only a postgresql URL.

        Functional: Accepts `postgresql://` and `postgresql+<driver>://` URLs.
        Technical: Parses with urlsplit; reading `port` rejects a bad port.
        Errors: PydanticCustomError (not a postgresql URL).
        """
        try:
            parts = urlsplit(value.get_secret_value())
            _ = parts.port
        except ValueError:
            valid = False
        else:
            driver_scheme = parts.scheme.startswith("postgresql+")
            has_slashes = value.get_secret_value().startswith(f"{parts.scheme}://")
            valid = has_slashes and (parts.scheme == "postgresql" or driver_scheme)
        if not valid:
            raise PydanticCustomError(DATABASE_URL_ERROR, DATABASE_URL_REASON)
        return value

    @field_validator("data_dir")
    @classmethod
    def _expand_data_dir(cls, value: Path) -> Path:
        """Expand `~` and require an absolute path.

        Functional: Returns the absolute data directory; does not create it.
        Technical: Uses Path.expanduser, which fails for an unknown user.
        Errors: PydanticCustomError (the path is not absolute).
        """
        try:
            expanded = value.expanduser()
        except RuntimeError:
            expanded = value
        if not expanded.is_absolute():
            raise PydanticCustomError(DATA_DIR_ERROR, DATA_DIR_REASON)
        return expanded

    @field_validator("docker_host")
    @classmethod
    def _check_docker_host(cls, value: str) -> str:
        """Accept only `unix:///path` or `tcp://host:port`.

        Functional: Rejects other schemes, a user name, a query, and a fragment.
        Technical: Parses with urlsplit; reading `port` rejects a bad port.
        Errors: PydanticCustomError (not a Docker host of these two forms).
        """
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            valid = False
        else:
            plain = value.isprintable() and "?" not in value and "#" not in value
            unix = value.startswith("unix:///") and len(parts.path) > 1
            tcp = value.startswith("tcp://") and bool(parts.hostname) and bool(port)
            tcp = tcp and not parts.path and "@" not in parts.netloc and " " not in value
            valid = plain and (unix or tcp)
        if not valid:
            raise PydanticCustomError(DOCKER_HOST_ERROR, DOCKER_HOST_REASON)
        return value


def load_settings() -> Settings:
    """Load the settings, or name each bad environment variable.

    Functional: Returns valid settings; the error details map variable names to short reasons.
    Technical: Converts the pydantic ValidationError to fixed reasons by field name.
    Errors: ConfigInvalidError (a variable has a bad value).
    Why: The raise is outside the `except` block. The pydantic error holds input values, so it
        must not be the cause or the context that a traceback prints.
    """
    try:
        return Settings()
    except ValidationError as exc:
        fields = [str(error["loc"][0]) for error in exc.errors(include_input=False)]
    details: dict[str, DetailValue] = {
        f"{ENV_PREFIX}{field.upper()}": REASONS[field] for field in fields
    }
    raise ConfigInvalidError(details=details)
