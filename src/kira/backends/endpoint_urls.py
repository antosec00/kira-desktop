"""HTTP origins used to bind provider credentials to their destination."""

import httpx

from kira.domain.contracts import KiraError


def http_origin(value: str) -> tuple[str, bytes]:
    """Return HTTPX's normalized scheme and authority, including any nondefault port."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise KiraError("INVALID_ARGUMENT", "Invalid HTTP endpoint address") from exc
    return url.scheme, url.netloc
