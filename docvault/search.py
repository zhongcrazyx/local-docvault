"""Shared search validation for the web reader, CLI and saved filters."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any


class SearchError(ValueError):
    pass


def query_terms(query: str) -> list[str]:
    """Bound the number of FTS clauses and LIKE parameters for a search."""
    if "\x00" in query or len(query) > 1024:
        raise SearchError("Use at most 1024 characters without null bytes")
    terms = list(dict.fromkeys(query.split()))
    if len(terms) > 64:
        raise SearchError("Use at most 64 distinct search terms")
    return terms


def modified_bounds(start: str, end: str) -> tuple[float | None, float | None]:
    """Inclusive local calendar dates represented by a half-open timestamp range."""
    def midnight(value: str, offset: int) -> float | None:
        if not value:
            return None
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise SearchError("Use YYYY-MM-DD for modification dates")
        try:
            # Advance the calendar before converting, including on 23/25-hour days.
            return (datetime.fromisoformat(value) + timedelta(days=offset)).timestamp()
        except (ValueError, OSError, OverflowError) as exc:
            raise SearchError("Invalid or unsupported modification date") from exc

    lower, upper = midnight(start, 0), midnight(end, 1)
    if lower is not None and upper is not None and lower >= upper:
        raise SearchError("The start date must not be later than the end date")
    return lower, upper


def validate_preset(name: str, filters: dict[str, Any]) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 80 or not name.isprintable():
        raise SearchError("Use 1 to 80 printable characters for the search name")
    allowed = {"q", "category", "mount_id", "fmt", "tag", "modified_from", "modified_to", "sort"}
    for key, value in filters.items():
        if key == "starred" and isinstance(value, bool):
            continue
        if key not in allowed or not isinstance(value, str) or len(value) > 1024:
            raise SearchError("Invalid saved search filter")
    if filters.get("sort", "mtime_desc") not in {"mtime_desc", "mtime_asc", "relevance", "name_asc", "size_desc"}:
        raise SearchError("Unknown search order")
    query_terms(filters.get("q", ""))
    modified_bounds(filters.get("modified_from", ""), filters.get("modified_to", ""))
    return name
