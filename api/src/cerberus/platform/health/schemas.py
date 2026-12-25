"""Intent: Define the bodies of the health responses."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

type CheckStatus = Literal["pass", "fail"]


class Live(BaseModel):
    """Reply of the liveness endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["live"]


class Checks(BaseModel):
    """Result of each readiness check."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    database: CheckStatus
    docker: CheckStatus
    disk: CheckStatus
    data_dir: CheckStatus


class Ready(BaseModel):
    """Reply of the readiness endpoint when every check passes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready"]
    checks: Checks
