"""Small helpers shared by the Pleje modules."""

from urllib.parse import urlparse


def normalize_url(raw_url: str) -> str | None:
    """Return a base URL without trailing slash, or None if it is not http(s)."""
    cleaned = raw_url.strip().rstrip("/")
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return cleaned


def task_label(title: str, device: str | None) -> str:
    """Return a task title that is clear on its own, like 'Replace filter (Boiler)'."""
    if not device or device.casefold() in title.casefold():
        return title
    return f"{title} ({device})"
