"""Intent: Define the errors of the HTTP layer."""

from typing import ClassVar

from cerberus.errors import CerberusError


class HttpNotFoundError(CerberusError):
    """No route or resource matches the request path."""

    code: ClassVar[str] = "http.not_found"
    message: ClassVar[str] = "The server does not find this resource."
    http_status: ClassVar[int] = 404


class HttpMethodNotAllowedError(CerberusError):
    """The path exists, but not for this method."""

    code: ClassVar[str] = "http.method_not_allowed"
    message: ClassVar[str] = "The resource does not allow this method."
    http_status: ClassVar[int] = 405


class HttpStatusError(CerberusError):
    """Any other HTTP error; the response keeps the status of that error."""

    code: ClassVar[str] = "http.error"
    message: ClassVar[str] = "The request fails."
    http_status: ClassVar[int] = 400


class RequestInvalidError(CerberusError):
    """A path, query, header, or body field of the request is not valid."""

    code: ClassVar[str] = "request.invalid"
    message: ClassVar[str] = "The request is not valid."
    http_status: ClassVar[int] = 422


class InternalError(CerberusError):
    """Code raises an error that the API does not expect."""

    code: ClassVar[str] = "internal.error"
    message: ClassVar[str] = "The server has an internal error."
    http_status: ClassVar[int] = 500


class ErrorRegistryError(CerberusError):
    """Two error classes share a code, or a code has a bad form."""

    code: ClassVar[str] = "errors.registry.invalid"
    message: ClassVar[str] = "The error code registry is not valid."
