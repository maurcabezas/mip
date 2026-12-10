"""Typed domain exception hierarchy for MIP."""

from __future__ import annotations


class MIPError(Exception):
    """Base exception for all MIP domain errors."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str, *, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if error_code is not None:
            self.error_code = error_code


class ConfigurationError(MIPError):
    """Raised when runtime configuration violates security or schema invariants."""

    status_code = 500
    error_code = "configuration_error"


class AuthenticationError(MIPError):
    """Raised when API or proxy authentication fails."""

    status_code = 401
    error_code = "authentication_failed"


class DatabaseUnavailableError(MIPError):
    """Raised when PostgreSQL is unreachable or unhealthy."""

    status_code = 503
    error_code = "database_unavailable"
