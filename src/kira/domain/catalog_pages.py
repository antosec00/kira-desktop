"""Reassemble Kira Cloud discovery pages before exposing a catalog to a client."""

from kira.domain.contracts import Json, KiraError

# Bound the total independently from the per-frame byte limit.
MAX_CLOUD_MODELS = 2048


class CatalogPages:
    def __init__(self) -> None:
        self.rows: list[Json] = []
        self.seen: set[str] = set()

    def append(self, page: Json) -> str | None:
        """Return the next cursor, or put all rows in the last response."""
        cursor = page.get("next_cursor")
        if not self.rows and cursor is None:
            return None
        if not page.get("available"):
            return None  # The account or provider became unavailable. Discard partial results.
        models = page.get("models")
        if (not isinstance(models, list) or not models
                or len(self.rows) + len(models) > MAX_CLOUD_MODELS):
            raise KiraError("INVALID_RESPONSE", "Invalid Kira Cloud catalog page")
        self.rows.extend(models)
        if cursor is None:
            page["models"] = self.rows
            return None
        if not isinstance(cursor, str) or not cursor or cursor in self.seen:
            raise KiraError("INVALID_RESPONSE", "Invalid Kira Cloud catalog cursor")
        self.seen.add(cursor)
        return cursor
