"""Intent: Expose the HTTP error format of the API (story 8.1.3)."""

from cerberus.platform.http.handlers import install_error_format

__all__ = ["install_error_format"]
