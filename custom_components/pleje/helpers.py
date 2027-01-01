"""Small helpers shared by the Pleje modules."""

from ipaddress import ip_address
import re
from urllib.parse import urlparse


def normalize_url(raw_url: str) -> str | None:
    """Return a base URL without trailing slash, or None if it is not http(s)."""
    try:
        parsed = urlparse(raw_url.strip())
        port = parsed.port
    except ValueError:
        return None
    # The origin also appears in a Markdown link. Reject credentials and delimiters.
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or port == 0
        or not re.fullmatch(r"(?:[\w.-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]+)?", parsed.netloc)
    ):
        return None
    # Pleje lives at the root, but people copy the address of a page
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def is_loopback(url: str) -> bool:
    """Return whether an address only works on the machine it belongs to."""
    host = urlparse(url).hostname or ""
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def task_label(title: str, device: str | None) -> str:
    """Return a task title that is clear on its own, like 'Replace filter (Boiler)'."""
    if not device or device.casefold() in title.casefold():
        return title
    return f"{title} ({device})"
