"""SQLite WAL + FTS5 trigram full-text index and document metadata storage layer."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import threading
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .classifier import classify_document
from .config import (
    DB_PATH,
    DOC_EXT_TO_GROUP,
    FORMAT_LABELS,
    SKIP_DIR_NAMES,
    SKIP_DIR_PREFIXES,
    SKIP_FILE_PREFIXES,
    get_category_map,
    load_categories,
)
from .extractor import PageOCR, extract_document
from .search import SearchError, modified_bounds, query_terms, validate_preset


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _norm_path(p: str) -> str:
    return os.path.normpath(os.path.abspath(p))


def _norm_key(p: str) -> str:
    return os.path.normcase(_norm_path(p))


def _escape_like(term: str) -> str:
    """Escape SQLite LIKE wildcards for use with ESCAPE '\\'."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_WRITE_BATCH_SIZE = 32


def _build_snippet(text: str, terms: list[str], radius: int = 80) -> str:
    """Locate the first query match in text and return a plain-text context snippet."""
    if not text:
        return ""
    lower = text.lower()
    hit_pos = -1
    for t in terms:
        pos = lower.find(t.lower())
        if pos != -1:
            hit_pos = pos
            break
    if hit_pos == -1:
        return text[:180] + ("…" if len(text) > 180 else "")
    start = max(0, hit_pos - radius)
    end = min(len(text), hit_pos + radius + 60)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    frag = re.sub(r"\s+", " ", text[start:end]).strip()
    return f"{prefix}{frag}{suffix}"


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    path_key TEXT NOT NULL UNIQUE,
    mount_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    filename TEXT NOT NULL,
    ext TEXT NOT NULL,
    fmt_group TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    page_count INTEGER NOT NULL DEFAULT 0,
    extract_status TEXT NOT NULL DEFAULT 'ok',
    extract_note TEXT NOT NULL DEFAULT '',
    auto_category TEXT NOT NULL DEFAULT 'uncategorized',
    manual_category TEXT,
    subcategory TEXT NOT NULL DEFAULT '',
    starred INTEGER NOT NULL DEFAULT 0,
    tags_json TEXT NOT NULL DEFAULT '[]',
    tags_text TEXT NOT NULL DEFAULT '',
    indexed_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_docs_mount ON documents(mount_id);
CREATE INDEX IF NOT EXISTS idx_docs_cat ON documents(auto_category);
CREATE INDEX IF NOT EXISTS idx_docs_manual_cat ON documents(manual_category);
CREATE INDEX IF NOT EXISTS idx_docs_fmt ON documents(fmt_group);
CREATE INDEX IF NOT EXISTS idx_docs_mtime ON documents(mtime DESC);
CREATE INDEX IF NOT EXISTS idx_docs_starred ON documents(starred);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    title,
    filename,
    rel_path,
    subcategory,
    tags_text,
    content,
    content='documents',
    content_rowid='id',
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    filters TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _tags_to_text(tags_json: str) -> str:
    try:
        items = json.loads(tags_json or "[]")
        if isinstance(items, list):
            return " ".join(str(x).strip() for x in items if str(x).strip())
    except ValueError:
        pass
    return ""


class DocDatabase:
    """Thread-safe SQLite WAL + FTS5 trigram store with short-term LIKE fallback."""

    def __init__(self, db_path: Path = DB_PATH, categories_path: Path | None = None, *, readonly: bool = False):
        self.db_path = Path(db_path)
        self.categories_path = categories_path
        self.readonly = readonly
        self._write_lock = threading.RLock()
        if not readonly:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_schema()

    def _categories(self) -> list[dict[str, Any]]:
        if self.categories_path is not None:
            return load_categories(self.categories_path)
        sibling_cats = self.db_path.parent / "categories.json"
        if sibling_cats.is_file():
            return load_categories(sibling_cats)
        return load_categories()

    def connect(self, readonly: bool = False) -> sqlite3.Connection:
        readonly = readonly or self.readonly
        if readonly:
            uri = self.db_path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=15.0, check_same_thread=False)
        else:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 15000")
        if not readonly:
            conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self._write_lock:
            with closing(self.connect()) as conn:
                conn.executescript(SCHEMA_SQL)
                conn.commit()

    def _sync_fts_row(self, conn: sqlite3.Connection, doc_id: int) -> None:
        row = conn.execute(
            "SELECT id, title, filename, rel_path, subcategory, tags_json, content FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        if row is None:
            return
        conn.execute(
            "INSERT INTO documents_fts(rowid, title, filename, rel_path, subcategory, tags_text, content) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row["title"],
                row["filename"],
                row["rel_path"],
                row["subcategory"],
                _tags_to_text(row["tags_json"]),
                row["content"],
            ),
        )

    def _delete_fts_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        conn.execute(
            "INSERT INTO documents_fts(documents_fts, rowid, title, filename, rel_path, subcategory, tags_text, content) "
            "VALUES ('delete', ?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row["title"],
                row["filename"],
                row["rel_path"],
                row["subcategory"],
                _tags_to_text(row["tags_json"]),
                row["content"],
            ),
        )

    def _delete_fts_by_id(self, conn: sqlite3.Connection, doc_id: int) -> None:
        # FTS5 requires the original indexed values; read inside the same write transaction.
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is not None:
            self._delete_fts_row(conn, row)

    def sync_mounts(
        self,
        mounts: list[dict[str, Any]],
        *,
        force: bool = False,
        ocr: PageOCR | None = None,
        progress_cb=None,
    ) -> dict[str, Any]:
        """Incrementally sync enabled mounts without overwriting manual categories, stars, or tags."""
        started = time.monotonic()
        stats: dict[str, Any] = {
            "scanned": 0,
            "added": 0,
            "updated": 0,
            "skipped": 0,
            "removed": 0,
            "errors": 0,
            "elapsed_sec": 0.0,
        }
        if ocr:
            stats.update(ocr_pages=0, failed_pages=0)
        enabled_mounts = [m for m in mounts if m.get("enabled", True)]
        incomplete_mounts: set[str] = set()
        categories = self._categories()

        # Collect existing files on disk; prefer more specific nested mounts first
        disk_files: dict[str, tuple[str, str, str, int, float]] = {}
        ordered_mounts = sorted(
            enabled_mounts,
            key=lambda m: len(_norm_path(m.get("path") or "")),
            reverse=True,
        )

        for mount in ordered_mounts:
            mount_id = str(mount["id"])
            if not os.path.isdir(mount.get("path") or ""):
                incomplete_mounts.add(mount_id)
                continue
            mount_root = _norm_path(mount["path"])

            def mark_incomplete(_error, mid=mount_id):
                incomplete_mounts.add(mid)

            def _skip_dir(dp_root: str, dname: str) -> bool:
                low = dname.lower()
                if low in SKIP_DIR_NAMES or dname.startswith(".") or low.startswith(SKIP_DIR_PREFIXES):
                    return True
                full_d = os.path.join(dp_root, dname)
                try:
                    info = os.lstat(full_d)
                except OSError as exc:
                    mark_incomplete(exc)
                    return True
                return stat.S_ISLNK(info.st_mode) or (
                    os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
                )

            for dp, dns, fns in os.walk(mount_root, onerror=mark_incomplete):
                dns[:] = [d for d in dns if not _skip_dir(dp, d)]
                for fn in fns:
                    if fn.startswith(SKIP_FILE_PREFIXES):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if ext not in DOC_EXT_TO_GROUP:
                        continue
                    full_path = _norm_path(os.path.join(dp, fn))
                    pkey = _norm_key(full_path)
                    if pkey in disk_files:
                        continue
                    try:
                        st = os.lstat(full_path)
                        if not stat.S_ISREG(st.st_mode):
                            continue
                    except FileNotFoundError:
                        continue
                    except OSError:
                        incomplete_mounts.add(mount_id)
                        continue
                    disk_files[pkey] = (full_path, mount_id, mount_root, int(st.st_size), float(st.st_mtime))
            if not os.path.isdir(mount_root):
                incomplete_mounts.add(mount_id)

        stats["scanned"] = len(disk_files)
        stats["incomplete_mounts"] = sorted(incomplete_mounts)

        # Phase 1: short read-only snapshot of lightweight metadata (no content read, no write lock)
        with closing(self.connect(readonly=True)) as conn:
            existing: dict[str, dict[str, Any]] = {
                row["path_key"]: {
                    "id": int(row["id"]),
                    "mount_id": row["mount_id"],
                    "size": int(row["size"]),
                    "mtime": float(row["mtime"]),
                }
                for row in conn.execute(
                    "SELECT id, path_key, mount_id, size, mtime FROM documents"
                )
            }

        stale_ids = [
            info["id"] for k, info in existing.items()
            if k not in disk_files and info["mount_id"] not in incomplete_mounts
        ]
        to_process: list[tuple[str, str, str, str, int, float]] = []
        for pkey, (full_path, mount_id, mount_root, size, mtime) in disk_files.items():
            old = existing.get(pkey)
            if (
                not force
                and not (ocr and full_path.lower().endswith(".pdf"))
                and old is not None
                and old["mount_id"] == mount_id
                and old["size"] == size
                and abs(old["mtime"] - mtime) < 0.01
            ):
                stats["skipped"] += 1
                continue
            to_process.append((pkey, full_path, mount_id, mount_root, size, mtime))

        # Phase 2a: remove stale entries in small BEGIN IMMEDIATE batches
        for start in range(0, len(stale_ids), _WRITE_BATCH_SIZE):
            batch_ids = stale_ids[start : start + _WRITE_BATCH_SIZE]
            with self._write_lock:
                with closing(self.connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for doc_id in batch_ids:
                            row = conn.execute(
                                "SELECT * FROM documents WHERE id = ?",
                                (doc_id,),
                            ).fetchone()
                            if row is None:
                                continue
                            self._delete_fts_row(conn, row)
                            conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
                            stats["removed"] += 1
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise

        # Phase 2b: extract outside _write_lock, then commit in small BEGIN IMMEDIATE batches
        total_to_process = len(disk_files)
        done_count = stats["skipped"]
        for start in range(0, len(to_process), _WRITE_BATCH_SIZE):
            chunk = to_process[start : start + _WRITE_BATCH_SIZE]
            prepared: list[tuple[Any, ...]] = []
            for pkey, full_path, mount_id, mount_root, size, mtime in chunk:
                try:
                    rel_path = os.path.relpath(full_path, mount_root)
                except ValueError:
                    rel_path = os.path.basename(full_path)

                ext = os.path.splitext(full_path)[1].lower()
                fmt_group = DOC_EXT_TO_GROUP.get(ext, "text")
                auto_cat, subcat = classify_document(
                    full_path,
                    mount_id,
                    mount_root,
                    categories=categories,
                )
                if ocr and ext == ".pdf":
                    ext_res = extract_document(full_path, ocr=ocr)
                    stats["ocr_pages"] += ext_res.structured.get("ocr_pages", 0)
                    stats["failed_pages"] += ext_res.structured.get("failed_pages", 0)
                else:
                    ext_res = extract_document(full_path, for_preview=False)
                if ext_res.extract_status == "error":
                    stats["errors"] += 1

                prepared.append(
                    (
                        pkey,
                        full_path,
                        mount_id,
                        rel_path,
                        os.path.basename(full_path),
                        ext,
                        fmt_group,
                        size,
                        mtime,
                        ext_res.title or Path(full_path).stem,
                        ext_res.summary,
                        ext_res.text,
                        ext_res.page_count,
                        ext_res.extract_status,
                        ext_res.extract_note,
                        auto_cat,
                        subcat,
                    )
                )
                done_count += 1
                if progress_cb:
                    progress_cb(done_count, total_to_process, full_path)

            with self._write_lock:
                with closing(self.connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for item in prepared:
                            (
                                pkey, full_path, mount_id, rel_path, filename,
                                ext, fmt_group, size, mtime, title, summary, text,
                                page_count, extract_status, extract_note, auto_cat, subcat,
                            ) = item
                            now_iso = _now_iso()
                            old = conn.execute(
                                "SELECT * FROM documents WHERE path_key = ?",
                                (pkey,),
                            ).fetchone()
                            if old is None:
                                cur = conn.execute(
                                    "INSERT INTO documents ("
                                    "path, path_key, mount_id, rel_path, filename, ext, fmt_group, "
                                    "size, mtime, title, summary, content, page_count, "
                                    "extract_status, extract_note, auto_category, subcategory, indexed_at"
                                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (
                                        full_path, pkey, mount_id, rel_path, filename,
                                        ext, fmt_group, size, mtime, title, summary, text,
                                        page_count, extract_status, extract_note,
                                        auto_cat, subcat, now_iso,
                                    ),
                                )
                                self._sync_fts_row(conn, int(cur.lastrowid))
                                stats["added"] += 1
                            else:
                                self._delete_fts_row(conn, old)
                                conn.execute(
                                    "UPDATE documents SET "
                                    "path = ?, mount_id = ?, rel_path = ?, filename = ?, ext = ?, fmt_group = ?, "
                                    "size = ?, mtime = ?, title = ?, summary = ?, content = ?, page_count = ?, "
                                    "extract_status = ?, extract_note = ?, auto_category = ?, subcategory = ?, indexed_at = ? "
                                    "WHERE id = ?",
                                    (
                                        full_path, mount_id, rel_path, filename,
                                        ext, fmt_group, size, mtime, title, summary, text,
                                        page_count, extract_status, extract_note,
                                        auto_cat, subcat, now_iso, old["id"],
                                    ),
                                )
                                self._sync_fts_row(conn, int(old["id"]))
                                stats["updated"] += 1
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise

        stats["elapsed_sec"] = round(time.monotonic() - started, 2)
        with self._write_lock:
            with closing(self.connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.execute(
                        "INSERT OR REPLACE INTO scan_meta(key, value) VALUES ('last_scan_at', ?)",
                        (_now_iso(),),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO scan_meta(key, value) VALUES ('last_scan_stats', ?)",
                        (json.dumps(stats, ensure_ascii=False),),
                    )
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

        return stats

    def get_last_scan_at(self) -> str:
        """Lightweight read-only query for last scan timestamp (no full DB scan, no disk stat)."""
        with closing(self.connect(readonly=True)) as conn:
            row = conn.execute(
                "SELECT value FROM scan_meta WHERE key = 'last_scan_at'"
            ).fetchone()
        return row[0] if row else ""

    def get_overview(self, mounts: list[dict[str, Any]]) -> dict[str, Any]:
        cats = self._categories()
        with closing(self.connect(readonly=True)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            starred = conn.execute("SELECT COUNT(*) FROM documents WHERE starred = 1").fetchone()[0]
            cat_rows = conn.execute(
                "SELECT COALESCE(manual_category, auto_category) AS cat, COUNT(*) AS cnt "
                "FROM documents GROUP BY cat"
            ).fetchall()
            cat_counts = {r["cat"]: r["cnt"] for r in cat_rows}

            fmt_rows = conn.execute(
                "SELECT fmt_group, COUNT(*) AS cnt FROM documents GROUP BY fmt_group"
            ).fetchall()
            fmt_counts = {r["fmt_group"]: r["cnt"] for r in fmt_rows}

            mount_rows = conn.execute(
                "SELECT mount_id, COUNT(*) AS cnt FROM documents GROUP BY mount_id"
            ).fetchall()
            mount_counts = {r["mount_id"]: r["cnt"] for r in mount_rows}

            tag_counter: dict[str, int] = {}
            for (tj,) in conn.execute("SELECT tags_json FROM documents WHERE tags_json != '[]'").fetchall():
                try:
                    for t in json.loads(tj):
                        if t:
                            tag_counter[t] = tag_counter.get(t, 0) + 1
                except ValueError:
                    continue

            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM scan_meta").fetchall()
            }

        categories = [
            {
                "id": c["id"],
                "name": c["name"],
                "desc": c.get("desc", ""),
                "count": cat_counts.get(c["id"], 0),
            }
            for c in cats
        ]
        formats = [
            {"id": k, "label": v, "count": fmt_counts.get(k, 0)}
            for k, v in FORMAT_LABELS.items()
            if fmt_counts.get(k, 0) > 0
        ]
        mount_list = [
            {
                **m,
                "exists": os.path.isdir(m.get("path", "")),
                "count": mount_counts.get(m["id"], 0),
            }
            for m in mounts
        ]
        top_tags = [
            {"name": k, "count": v}
            for k, v in sorted(tag_counter.items(), key=lambda x: (-x[1], x[0]))[:30]
        ]
        return {
            "total": total,
            "starred": starred,
            "categories": categories,
            "formats": formats,
            "mounts": mount_list,
            "tags": top_tags,
            "lastScanAt": meta.get("last_scan_at", ""),
        }

    def saved_searches(self) -> list[dict[str, Any]]:
        with closing(self.connect(readonly=True)) as conn:
            return [
                {"id": row["id"], "name": row["name"], "filters": json.loads(row["filters"])}
                for row in conn.execute("SELECT id, name, filters FROM saved_searches ORDER BY id DESC")
            ]

    def save_search(self, name: str, filters: dict[str, Any]) -> dict[str, Any] | None:
        name = validate_preset(name, filters)
        with self._write_lock, closing(self.connect()) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO saved_searches(name, filters) VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
                (name, json.dumps(filters, ensure_ascii=False)),
            )
            if not cursor.rowcount:
                return None
            return {"id": cursor.lastrowid, "name": name, "filters": filters}

    def delete_search(self, search_id: int) -> bool:
        with self._write_lock, closing(self.connect()) as conn, conn:
            return bool(conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,)).rowcount)

    def extract_excerpt(
        self, doc_id: int, *, page: int | None = None, offset: int = 0, max_chars: int = 4000,
        visible: Callable[[str, str], bool] | None = None,
    ) -> dict[str, Any] | None:
        if (page is not None and page < 1) or offset < 0 or not 1 <= max_chars <= 16000:
            raise SearchError("Use page >= 1, offset >= 0 and max_chars from 1 to 16000")
        if not 1 <= doc_id < 2**63:
            return None
        with closing(self.connect(readonly=True)) as conn:
            row = conn.execute(
                "SELECT id, mount_id, path, title, filename, fmt_group, page_count, "
                "content, extract_status, extract_note FROM documents WHERE id = ?", (doc_id,),
            ).fetchone()
        if row is None or (visible is not None and not visible(row["mount_id"], row["path"])):
            return None
        text = row["content"] or ""
        available = text.count("\f") + 1
        # A legacy multi-page PDF may have no indexed page boundaries.
        if available == 1 and row["fmt_group"] == "pdf" and row["page_count"] != 1:
            available = 0
        if page is not None:
            if page > available:
                raise SearchError("Page outside indexed range")
            text = text.split("\f")[page - 1]
        end = offset + max_chars
        return {
            "id": row["id"], "title": row["title"] or row["filename"],
            "filename": row["filename"], "fmtGroup": row["fmt_group"],
            "pageCount": row["page_count"], "availablePages": available, "page": page,
            "offset": offset, "totalChars": len(text), "truncated": end < len(text),
            "text": text[offset:end], "extractStatus": row["extract_status"],
            "extractNote": row["extract_note"],
        }

    def aggregate_facets(
        self, *, q: str = "", category: str = "", fmt: str = "",
        modified_from: str = "", modified_to: str = "",
        visible: Callable[[str, str], bool] | None = None,
    ) -> dict[str, Any]:
        source, where, params, _, _ = self._document_filters(
            q, category, fmt, modified_from, modified_to, visible,
        )
        names = get_category_map(self._categories())
        categories, formats, months = Counter(), Counter(), Counter()
        with closing(self.connect(readonly=True)) as conn:
            if visible is not None:
                conn.create_function("is_visible", 2, visible)
            for cat, group, mtime in conn.execute(
                "SELECT COALESCE(d.manual_category, d.auto_category), d.fmt_group, d.mtime "
                f"{source}{where}", params,
            ):
                categories[cat] += 1
                formats[group] += 1
                months[datetime.fromtimestamp(mtime).strftime("%Y-%m")] += 1

        def ranked(counts):
            return sorted(counts.items(), key=lambda item: (-item[1], item[0]))

        return {
            "total": sum(categories.values()),
            "byCategory": [{"id": k, "name": names.get(k, {}).get("name", k), "count": n}
                           for k, n in ranked(categories)],
            "byFormat": [{"fmt": k, "label": FORMAT_LABELS.get(k, k), "count": n}
                         for k, n in ranked(formats)],
            "byMonth": [{"month": k, "count": months[k]} for k in sorted(months, reverse=True)],
        }

    @staticmethod
    def _document_filters(
        q: str, category: str, fmt: str, modified_from: str, modified_to: str,
        visible: Callable[[str, str], bool] | None, mount_id: str = "", tag: str = "",
        starred_only: bool = False,
    ) -> tuple[str, str, list[Any], list[str], bool]:
        where: list[str] = []
        params: list[Any] = []
        join_fts = False
        if visible is not None:
            where.append("is_visible(d.mount_id, d.path)")
        lower, upper = modified_bounds(modified_from, modified_to)
        if lower is not None:
            where.append("d.mtime >= ?")
            params.append(lower)
        if upper is not None:
            where.append("d.mtime < ?")
            params.append(upper)

        terms = query_terms(q)
        if terms:
            # SQLite trigram requires >=3 chars per term: use FTS5 for long terms and escaped LIKE for short terms
            long_terms = [t for t in terms if len(t) >= 3]
            short_terms = [t for t in terms if len(t) < 3]
            if long_terms:
                join_fts = True
                fts_expr = " AND ".join('"' + t.replace('"', '""') + '"' for t in long_terms)
                where.append("documents_fts MATCH ?")
                params.append(fts_expr)
            for t in short_terms:
                like = f"%{_escape_like(t)}%"
                where.append(
                    "(d.title LIKE ? ESCAPE '\\' OR d.filename LIKE ? ESCAPE '\\' OR d.rel_path LIKE ? ESCAPE '\\' "
                    "OR d.subcategory LIKE ? ESCAPE '\\' OR d.tags_text LIKE ? ESCAPE '\\' OR d.content LIKE ? ESCAPE '\\')"
                )
                params.extend([like, like, like, like, like, like])

        if category:
            where.append("COALESCE(d.manual_category, d.auto_category) = ?")
            params.append(category)
        if mount_id:
            where.append("d.mount_id = ?")
            params.append(mount_id)
        if fmt:
            where.append("d.fmt_group = ?")
            params.append(fmt)
        if starred_only:
            where.append("d.starred = 1")
        if tag:
            where.append("EXISTS (SELECT 1 FROM json_each(d.tags_json) WHERE value = ?)")
            params.append(tag)

        from_clause = (
            "FROM documents d JOIN documents_fts ON documents_fts.rowid = d.id"
            if join_fts
            else "FROM documents d"
        )
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        return from_clause, where_sql, params, terms, join_fts

    def query_documents(
        self,
        *,
        q: str = "",
        category: str = "",
        mount_id: str = "",
        fmt: str = "",
        tag: str = "",
        starred_only: bool = False,
        modified_from: str = "",
        modified_to: str = "",
        sort: str = "mtime_desc",
        page: int = 1,
        page_size: int = 50,
        visible: Callable[[str, str], bool] | None = None,
    ) -> dict[str, Any]:
        page = max(1, page)
        page_size = max(1, min(100, page_size))
        offset = (page - 1) * page_size
        cat_map = get_category_map(self._categories())

        from_clause, where_sql, params, terms, join_fts = self._document_filters(
            q, category, fmt, modified_from, modified_to, visible, mount_id, tag, starred_only,
        )
        order_map = {
            "mtime_desc": "d.mtime DESC, d.id DESC",
            "mtime_asc": "d.mtime ASC, d.id ASC",
            "name_asc": "d.filename COLLATE NOCASE ASC, d.id ASC",
            "size_desc": "d.size DESC, d.id DESC",
        }
        order_sql = (
            "bm25(documents_fts), d.mtime DESC, d.id DESC"
            if (join_fts and sort == "relevance")
            else order_map.get(sort, "d.mtime DESC, d.id DESC")
        )

        with closing(self.connect(readonly=True)) as conn:
            # Keep counts, page IDs and snippets on the same read snapshot.
            if visible is not None:
                conn.create_function("is_visible", 2, visible)
            conn.execute("BEGIN")
            total = conn.execute(
                f"SELECT COUNT(*) {from_clause}{where_sql}", params
            ).fetchone()[0]

            # Sort IDs only. Never carry full document bodies through the sorter.
            page_ids = [row[0] for row in conn.execute(
                f"SELECT d.id {from_clause}{where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            )]
            if not page_ids:
                return {"total": total, "page": page, "pageSize": page_size, "items": []}

            placeholders = ",".join("?" for _ in page_ids)
            rows = conn.execute(
                f"SELECT d.id, d.path, d.mount_id, d.rel_path, d.filename, d.ext, d.fmt_group, "
                f"d.size, d.mtime, d.title, d.summary, d.page_count, d.extract_status, d.extract_note, "
                f"d.auto_category, d.manual_category, d.subcategory, d.starred, d.tags_json, "
                f"{'d.content' if terms else 'NULL'} AS match_text "
                f"FROM documents d WHERE d.id IN ({placeholders})",
                page_ids,
            )
            by_id = {}
            for r in rows:
                eff_cat = r["manual_category"] or r["auto_category"]
                body = r["match_text"]
                match_pages = []
                if body and r["ext"] == ".pdf" and ("\f" in body or r["page_count"] == 1):
                    # A pre-0.3 multi-page index has no boundaries. Never guess.
                    pages = body.split("\f")
                    needles = [term.lower() for term in terms]
                    for number, page_text in enumerate(pages, 1):
                        folded = page_text.lower()
                        if any(needle in folded for needle in needles):
                            match_pages.append(number)
                    if match_pages:
                        body = pages[match_pages[0] - 1]
                snippet = _build_snippet(body, terms) if terms else r["summary"]
                try:
                    tags = json.loads(r["tags_json"] or "[]")
                except ValueError:
                    tags = []
                by_id[r["id"]] = {
                    "id": r["id"],
                    "path": r["path"],
                    "mountId": r["mount_id"],
                    "relPath": r["rel_path"],
                    "filename": r["filename"],
                    "ext": r["ext"],
                    "fmtGroup": r["fmt_group"],
                    "fmtLabel": FORMAT_LABELS.get(r["fmt_group"], r["ext"]),
                    "size": r["size"],
                    "mtime": r["mtime"],
                    "title": r["title"] or r["filename"],
                    "snippet": snippet,
                    "matchPages": match_pages,
                    "pageCount": r["page_count"],
                    "extractStatus": r["extract_status"],
                    "extractNote": r["extract_note"],
                    "category": eff_cat,
                    "categoryName": cat_map.get(eff_cat, {}).get("name", eff_cat),
                    "isManualCategory": r["manual_category"] is not None,
                    "subcategory": r["subcategory"],
                    "starred": bool(r["starred"]),
                    "tags": tags,
                }
        items = [by_id[doc_id] for doc_id in page_ids]
        return {
            "total": total,
            "page": page,
            "pageSize": page_size,
            "items": items,
        }

    def get_document(self, doc_id: int) -> dict[str, Any] | None:
        cat_map = get_category_map(self._categories())
        with closing(self.connect(readonly=True)) as conn:
            r = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if r is None:
            return None
        eff_cat = r["manual_category"] or r["auto_category"]
        try:
            tags = json.loads(r["tags_json"] or "[]")
        except ValueError:
            tags = []
        return {
            "id": r["id"],
            "path": r["path"],
            "mountId": r["mount_id"],
            "relPath": r["rel_path"],
            "filename": r["filename"],
            "ext": r["ext"],
            "fmtGroup": r["fmt_group"],
            "fmtLabel": FORMAT_LABELS.get(r["fmt_group"], r["ext"]),
            "size": r["size"],
            "mtime": r["mtime"],
            "title": r["title"] or r["filename"],
            "summary": r["summary"],
            "content": r["content"],
            "pageCount": r["page_count"],
            "extractStatus": r["extract_status"],
            "extractNote": r["extract_note"],
            "category": eff_cat,
            "autoCategory": r["auto_category"],
            "manualCategory": r["manual_category"],
            "categoryName": cat_map.get(eff_cat, {}).get("name", eff_cat),
            "subcategory": r["subcategory"],
            "starred": bool(r["starred"]),
            "tags": tags,
            "indexedAt": r["indexed_at"],
            "exists": os.path.isfile(r["path"]),
        }

    def update_document_meta(
        self,
        doc_id: int,
        *,
        manual_category: str | None = ...,  # type: ignore[assignment]
        starred: bool | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        cat_map = get_category_map(self._categories())
        with self._write_lock:
            with closing(self.connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    old = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
                    if old is None:
                        conn.rollback()
                        return None
                    new_manual = old["manual_category"]
                    if manual_category is not ...:
                        if manual_category in ("", None, "auto"):
                            new_manual = None
                        elif manual_category in cat_map:
                            new_manual = manual_category
                        else:
                            raise ValueError(f"Unknown category: {manual_category}")

                    new_starred = int(starred) if starred is not None else int(old["starred"])
                    if tags is not None:
                        clean_tags = list(dict.fromkeys(str(t).strip()[:30] for t in tags if str(t).strip()))
                        new_tags_json = json.dumps(clean_tags, ensure_ascii=False)
                    else:
                        new_tags_json = old["tags_json"]

                    self._delete_fts_row(conn, old)
                    new_tags_text = _tags_to_text(new_tags_json)
                    conn.execute(
                        "UPDATE documents SET manual_category = ?, starred = ?, tags_json = ?, tags_text = ? WHERE id = ?",
                        (new_manual, new_starred, new_tags_json, new_tags_text, doc_id),
                    )
                    self._sync_fts_row(conn, doc_id)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
        return self.get_document(doc_id)

    def backfill_legacy_office(self, *, force: bool = False) -> dict[str, Any]:
        """Re-extract legacy .doc/.xls/.ppt text outside _write_lock while preserving categories and tags."""
        started = time.monotonic()
        stats = {"checked": 0, "updated": 0, "empty_or_failed": 0, "elapsed_sec": 0.0}

        with closing(self.connect(readonly=True)) as conn:
            cond = "" if force else " AND length(trim(content)) = 0"
            candidates = [
                (int(r["id"]), r["path"])
                for r in conn.execute(
                    f"SELECT id, path FROM documents WHERE ext IN ('.doc', '.xls', '.ppt'){cond}"
                ).fetchall()
            ]
        stats["checked"] = len(candidates)

        for start in range(0, len(candidates), _WRITE_BATCH_SIZE):
            chunk = candidates[start : start + _WRITE_BATCH_SIZE]
            extracted: list[tuple[int, Any]] = []
            for doc_id, p in chunk:
                if not os.path.isfile(p):
                    stats["empty_or_failed"] += 1
                    continue
                extracted.append((doc_id, extract_document(p, for_preview=False)))

            if not extracted:
                continue

            with self._write_lock:
                with closing(self.connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for doc_id, res in extracted:
                            old = conn.execute(
                                "SELECT * FROM documents WHERE id = ?",
                                (doc_id,),
                            ).fetchone()
                            if old is None:
                                continue
                            if not res.text:
                                conn.execute(
                                    "UPDATE documents SET extract_status = ?, extract_note = ? WHERE id = ?",
                                    (res.extract_status, res.extract_note, doc_id),
                                )
                                stats["empty_or_failed"] += 1
                                continue
                            self._delete_fts_row(conn, old)
                            conn.execute(
                                "UPDATE documents SET summary = ?, content = ?, page_count = ?, "
                                "extract_status = ?, extract_note = ?, indexed_at = ? WHERE id = ?",
                                (
                                    res.summary,
                                    res.text,
                                    res.page_count,
                                    res.extract_status,
                                    res.extract_note,
                                    _now_iso(),
                                    doc_id,
                                ),
                            )
                            self._sync_fts_row(conn, doc_id)
                            stats["updated"] += 1
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
        stats["elapsed_sec"] = round(time.monotonic() - started, 2)
        return stats

    def inspect_health(self, *, deep: bool = True) -> dict[str, Any]:
        """Read-only database integrity and FTS5 sync check."""
        with closing(self.connect(readonly=True)) as conn:
            docs_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            last_scan = conn.execute(
                "SELECT value FROM scan_meta WHERE key = 'last_scan_at'"
            ).fetchone()
            if not deep:
                return {
                    "ok": True,
                    "status": "PASS",
                    "warnings": [],
                    "quick_check": [],
                    "documents": docs_count,
                    "fts_rows": None,
                    "missing_on_disk": None,
                    "last_scan_at": last_scan[0] if last_scan else "",
                    "deep": False,
                }
            quick = [r[0] for r in conn.execute("PRAGMA quick_check").fetchall()]
            fts_count = conn.execute("SELECT COUNT(*) FROM documents_fts").fetchone()[0]
            missing_on_disk = sum(
                1 for (p,) in conn.execute("SELECT path FROM documents").fetchall()
                if not os.path.isfile(p)
            )
        ok = (quick == ["ok"] and docs_count == fts_count)
        warnings: list[str] = []
        if missing_on_disk > 0:
            warnings.append(
                f"{missing_on_disk} indexed file(s) are currently missing on disk; verify mounts and run scan"
            )
        status = "FAIL" if not ok else ("WARN" if warnings else "PASS")
        return {
            "ok": ok,
            "status": status,
            "warnings": warnings,
            "quick_check": quick,
            "documents": docs_count,
            "fts_rows": fts_count,
            "missing_on_disk": missing_on_disk,
            "last_scan_at": last_scan[0] if last_scan else "",
        }
