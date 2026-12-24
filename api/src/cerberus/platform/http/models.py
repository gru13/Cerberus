"""Intent: Define the body of every HTTP error response (RFC 9457)."""

from pydantic import BaseModel, ConfigDict

from cerberus.errors import DetailValue

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_PREFIX = "/problems/"


class Problem(BaseModel):
    """Problem details of one failed request; every error response has these keys.

    Functional: Clients branch on `code` or `type`; `request_id` finds the log lines.
    Technical: `type` is a relative URI reference made from the code; it names the problem and
        no page has to exist there. `title` is the fixed message of the error class.
    Why: `instance` is absent, because `request_id` already names the occurrence.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    title: str
    status: int
    code: str
    request_id: str
    details: dict[str, DetailValue]
