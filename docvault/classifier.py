"""Generic rule-based document classifier powered by configurable categories."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .config import load_categories

_TOKEN_SPLIT_RE = re.compile(r"[\s\-_./\\()\[\]{},;:]+")


def _tokens_of(text: str) -> set[str]:
    return {tok for tok in _TOKEN_SPLIT_RE.split(text.lower()) if tok}


def _keyword_matches(keyword: str, text_lower: str, tokens: set[str]) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    # For short ASCII keywords (<= 3 chars, e.g. "cv", "api", "faq"), require whole-token match
    if kw.isascii() and len(kw) <= 3:
        return kw in tokens
    return kw in tokens or kw in text_lower


def _match_category(
    text: str,
    categories: list[dict[str, Any]],
) -> str | None:
    if not text:
        return None
    text_lower = text.lower()
    tokens = _tokens_of(text_lower)

    # Pass 1: exact match against category id or lowercase name
    for cat in categories:
        cid = cat["id"]
        if cid == "uncategorized":
            continue
        cname = str(cat.get("name") or "").lower()
        if text_lower == cid.lower() or text_lower == cname or cid.lower() in tokens:
            return cid

    # Pass 2: keyword match
    for cat in categories:
        cid = cat["id"]
        if cid == "uncategorized":
            continue
        for kw in cat.get("keywords") or []:
            if _keyword_matches(kw, text_lower, tokens):
                return cid

    return None


def classify_document(
    file_path: str,
    mount_id: str,
    mount_path: str,
    *,
    categories: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return (category_id, subcategory_label) using configurable folder and keyword rules."""
    _ = mount_id  # Reserved for future per-mount rule hooks
    cats = categories if categories is not None else load_categories()

    norm_full = os.path.normpath(file_path)
    norm_mount = os.path.normpath(mount_path)
    try:
        rel = os.path.relpath(norm_full, norm_mount)
    except ValueError:
        rel = os.path.basename(norm_full)

    rel_parts = [p for p in Path(rel).parts[:-1] if p not in (".", "..", "")]
    top_dir = rel_parts[0] if rel_parts else ""
    filename_stem = Path(norm_full).stem

    # 1. Prefer matching the top-level relative directory name
    if top_dir:
        matched = _match_category(top_dir, cats)
        if matched:
            sub = rel_parts[1] if len(rel_parts) >= 2 else top_dir
            return matched, sub

    # 2. Match deeper relative directories or filename stem against category keywords
    for part in rel_parts[1:]:
        matched = _match_category(part, cats)
        if matched:
            return matched, top_dir or part

    matched = _match_category(filename_stem, cats)
    if matched:
        return matched, top_dir

    # 3. Fallback to uncategorized
    fallback = "uncategorized"
    if not any(c["id"] == fallback for c in cats) and cats:
        fallback = cats[-1]["id"]
    return fallback, top_dir
