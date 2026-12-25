"""Intent: Expose the health routes of the API (story 8.1.4)."""

from cerberus.platform.health.router import router as health_router

__all__ = ["health_router"]
