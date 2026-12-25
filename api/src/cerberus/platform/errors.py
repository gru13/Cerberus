"""Intent: Define the errors of the platform providers."""

from typing import ClassVar

from cerberus.errors import CerberusError


class HostedModeError(CerberusError):
    """The settings ask for hosted mode, which this version cannot run."""

    code: ClassVar[str] = "providers.hosted_unsupported"
    message: ClassVar[str] = "This version does not support hosted mode."


class ProviderMissingError(CerberusError):
    """A request needs a provider that no module gives to the factory."""

    code: ClassVar[str] = "providers.missing"
    message: ClassVar[str] = "No module supplies this provider."
    http_status: ClassVar[int] = 503


class BlobKeyError(CerberusError):
    """A key does not follow the key rule; the details give the reason, not the key."""

    code: ClassVar[str] = "blob.key.invalid"
    message: ClassVar[str] = "The blob key is not valid."


class BlobNotFoundError(CerberusError):
    """A caller reads a key that holds no blob."""

    code: ClassVar[str] = "blob.not_found"
    message: ClassVar[str] = "The store does not find this blob."
    http_status: ClassVar[int] = 404


class BlobTooLargeError(CerberusError):
    """A blob is larger than the limit of the store."""

    code: ClassVar[str] = "blob.too_large"
    message: ClassVar[str] = "The blob is too large."
    http_status: ClassVar[int] = 413


class BlobStoreError(CerberusError):
    """The storage behind the store fails; the details name the class of the cause."""

    code: ClassVar[str] = "blob.store.failed"
    message: ClassVar[str] = "The blob store cannot complete the operation."
    http_status: ClassVar[int] = 503
