"""Translate API errors into Home Assistant exceptions."""

from collections.abc import Iterator
from contextlib import contextmanager

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .api import (
    PlejeApiError,
    PlejeAuthError,
    PlejeBadRequestError,
    PlejeConflictError,
    PlejeConnectionError,
    PlejeNotFoundError,
    PlejeScopeError,
)
from .const import DOMAIN


def error_translation(err: PlejeApiError) -> tuple[str, dict[str, str] | None]:
    """Return translation key and placeholders for an API error."""
    if isinstance(err, PlejeScopeError):
        return "insufficient_scope", None
    if isinstance(err, PlejeAuthError):
        return "invalid_auth", None
    if isinstance(err, PlejeConnectionError) and err.status is None:
        return "cannot_connect", None
    # Pleje explains in its own words why it refused the request
    return "api_error", {"error": err.message}


def to_ha_error(err: PlejeApiError) -> HomeAssistantError:
    """Return the translated exception for an API error."""
    key, placeholders = error_translation(err)
    refused = isinstance(err, PlejeBadRequestError | PlejeNotFoundError | PlejeConflictError)
    return (ServiceValidationError if refused else HomeAssistantError)(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders,
    )


@contextmanager
def translated_errors() -> Iterator[None]:
    """Raise API errors inside the block as translated Home Assistant exceptions."""
    try:
        yield
    except PlejeApiError as err:
        raise to_ha_error(err) from err
