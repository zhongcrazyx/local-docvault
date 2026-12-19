"""Configuration, runtime paths, file formats, categories, and mount storage."""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
WEB_DIR = PACKAGE_DIR / "web"


def _resolve_data_dir() -> Path:
    env_dir = os.environ.get("DOCVAULT_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.cwd() / "data").resolve()


DATA_DIR = _resolve_data_dir()
LOGS_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "docvault.db"
MOUNTS_PATH = DATA_DIR / "mounts.json"
CATEGORIES_PATH = DATA_DIR / "categories.json"

DEFAULT_HOST = os.environ.get("DOCVAULT_HOST", "127.0.0.1").strip() or "127.0.0.1"
try:
    DEFAULT_PORT = int(os.environ.get("DOCVAULT_PORT", "8190"))
except ValueError:
    DEFAULT_PORT = 8190
BG_POLL_SECONDS = 90.0

# Indexed document extensions (automatically skips media, binaries, archives, images)
DOC_EXT_TO_GROUP: dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".log": "text",
    ".rtf": "text",
    ".pdf": "pdf",
    ".docx": "word",
    ".doc": "word",
    ".xlsx": "excel",
    ".xls": "excel",
    ".csv": "excel",
    ".pptx": "ppt",
    ".ppt": "ppt",
    ".html": "html",
    ".htm": "html",
    ".epub": "ebook",
}

FORMAT_LABELS: dict[str, str] = {
    "markdown": "Markdown",
    "pdf": "PDF",
    "word": "Word",
    "excel": "Spreadsheets",
    "ppt": "Presentations",
    "text": "Plain Text",
    "html": "Web / HTML",
    "ebook": "E-Books",
}

# Generic development, build, cache, and system noise directories skipped during scan (lowercase exact match)
SKIP_DIR_NAMES: set[str] = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "site-packages",
    ".pnpm-store",
    "dist",
    "build",
    "target",
    "coverage",
    ".next",
    ".nuxt",
    ".ds_store",
    "cache",
    "_cache",
    "cache_data",
    "code cache",
    "gpucache",
    "gpu_cache",
    "indexeddb",
    "leveldb",
    "session storage",
    "local storage",
    "extension rules",
    "extension scripts",
    "extension state",
    "shared_proto_db",
    "site characteristics database",
    "edgecoupons",
    "sync data",
    "webstorage",
    "dawncache",
    "shader cache",
    "service worker",
    "blob_storage",
    "_backup",
    "_backups",
    "_tmp",
    "_trash",
    "vendor",
    "third_party",
    "logs",
    "test-results",
    "playwright-report",
}

# Transient directory prefixes skipped during scan (lowercase prefix match)
SKIP_DIR_PREFIXES: tuple[str, ...] = ("_tmp_", ".staging", ".cache_")

# Temporary Office/editor lock files skipped during scan
SKIP_FILE_PREFIXES: tuple[str, ...] = ("~$", ".~", "._")

# Extraction safety limits to prevent oversized files or scanned books from stalling indexing
MAX_EXTRACT_FILE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_PDF_EXTRACT_BYTES = 15 * 1024 * 1024   # 15 MB+ PDFs are indexed by metadata with native embed preview
PDF_EXTRACT_TIMEOUT_SEC = 2.5
MAX_INDEX_CHARS = 40_000
MAX_PREVIEW_CHARS = 120_000

# Empty by default: users explicitly mount their own folders via CLI or Web UI
DEFAULT_MOUNTS: list[dict[str, Any]] = []

# 8 general-purpose default categories (order determines sidebar ordering)
DEFAULT_CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "work",
        "name": "Work & Projects",
        "desc": "Project specs, roadmaps, sprint plans, and team documents",
        "keywords": [
            "work", "project", "projects", "roadmap", "spec", "proposal",
            "sprint", "client", "deliverable", "architecture", "design",
            "工作", "项目", "方案", "需求",
        ],
    },
    {
        "id": "research",
        "name": "Research & Papers",
        "desc": "Papers, literature reviews, benchmarks, and analytical reports",
        "keywords": [
            "research", "paper", "papers", "study", "analysis", "report",
            "reports", "benchmark", "survey", "thesis", "experiment",
            "研究", "调研", "论文", "报告", "分析",
        ],
    },
    {
        "id": "notes",
        "name": "Notes & Knowledge",
        "desc": "Meeting minutes, reading summaries, journals, and personal wikis",
        "keywords": [
            "note", "notes", "memo", "journal", "summary", "minutes",
            "meeting", "wiki", "knowledge", "draft", "reading",
            "笔记", "纪要", "总结", "会议",
        ],
    },
    {
        "id": "finance",
        "name": "Finance & Ops",
        "desc": "Budgets, expenses, invoices, contracts, and financial sheets",
        "keywords": [
            "finance", "financial", "budget", "invoice", "invoices",
            "expense", "expenses", "tax", "receipt", "ledger", "contract",
            "payroll", "accounting", "财务", "预算", "报销", "发票", "合同",
        ],
    },
    {
        "id": "guides",
        "name": "Guides & Tutorials",
        "desc": "How-to guides, manuals, playbooks, and onboarding documentation",
        "keywords": [
            "guide", "guides", "tutorial", "tutorials", "howto", "manual",
            "handbook", "playbook", "onboarding", "cheatsheet", "faq",
            "教程", "指南", "手册", "入门",
        ],
    },
    {
        "id": "reference",
        "name": "Reference & Books",
        "desc": "Standards, specifications, API docs, ebooks, and reference libraries",
        "keywords": [
            "reference", "references", "docs", "documentation", "standard",
            "rfc", "ebook", "ebooks", "book", "books", "library", "api",
            "参考", "文档", "标准", "书籍",
        ],
    },
    {
        "id": "personal",
        "name": "Personal",
        "desc": "Personal records, resumes, travel plans, and private notes",
        "keywords": [
            "personal", "private", "resume", "cv", "travel", "health",
            "home", "family", "diary", "life", "个人", "简历", "生活", "旅行",
        ],
    },
    {
        "id": "uncategorized",
        "name": "Uncategorized",
        "desc": "Documents not yet matched to a specific category",
        "keywords": [],
    },
]


def _normalize_category(item: dict[str, Any]) -> dict[str, Any] | None:
    cat_id = str(item.get("id") or "").strip()
    if not cat_id:
        return None
    name = str(item.get("name") or cat_id).strip()
    desc = str(item.get("desc") or item.get("description") or "").strip()
    raw_kw = item.get("keywords") or []
    keywords = [str(k).strip().lower() for k in raw_kw if str(k).strip()] if isinstance(raw_kw, list) else []
    return {
        "id": cat_id,
        "name": name,
        "desc": desc,
        "keywords": keywords,
    }


def load_categories(categories_path: Path | None = None) -> list[dict[str, Any]]:
    """Load default categories merged with optional overrides from DATA_DIR/categories.json."""
    target = Path(categories_path) if categories_path is not None else CATEGORIES_PATH
    base: list[dict[str, Any]] = [
        {**c, "keywords": list(c.get("keywords", []))}
        for c in DEFAULT_CATEGORIES
    ]
    if not target.is_file():
        return base

    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return base

    if not isinstance(raw, list) or not raw:
        return base

    merged_by_id: dict[str, dict[str, Any]] = {c["id"]: c for c in base}
    order: list[str] = [c["id"] for c in base]
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        norm = _normalize_category(entry)
        if not norm:
            continue
        cid = norm["id"]
        if cid in merged_by_id:
            # Merge partial overrides with default fields
            existing = dict(merged_by_id[cid])
            existing["name"] = norm["name"] or existing["name"]
            if "desc" in entry or "description" in entry:
                existing["desc"] = norm["desc"]
            if "keywords" in entry:
                existing["keywords"] = norm["keywords"]
            merged_by_id[cid] = existing
        else:
            merged_by_id[cid] = norm
            # Insert custom categories before 'uncategorized'
            if "uncategorized" in order:
                order.insert(order.index("uncategorized"), cid)
            else:
                order.append(cid)

    return [merged_by_id[cid] for cid in order]


def get_category_map(categories: list[dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    cats = categories if categories is not None else load_categories()
    return {c["id"]: c for c in cats}


CATEGORIES: list[dict[str, Any]] = load_categories()
CATEGORY_MAP: dict[str, dict[str, Any]] = {c["id"]: c for c in CATEGORIES}


def ensure_runtime_dirs(data_dir: Path = DATA_DIR) -> None:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)


_MOUNTS_LOCK = threading.RLock()


class MountConfigError(ValueError):
    """Do not fall back to an empty library when existing mount settings cannot be read."""


def load_mounts(mounts_path: Path = MOUNTS_PATH, *, readonly: bool = False) -> list[dict[str, Any]]:
    """Read mount definitions; initializes an empty list on first run."""
    mounts_path = Path(mounts_path)
    if not readonly:
        mounts_path.parent.mkdir(parents=True, exist_ok=True)
    with _MOUNTS_LOCK:
        try:
            raw = json.loads(mounts_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            if readonly:
                return []
            save_mounts(DEFAULT_MOUNTS, mounts_path)
            return [dict(m) for m in DEFAULT_MOUNTS]
        except (OSError, ValueError) as exc:
            raise MountConfigError("Cannot read mounts.json. Check permissions and JSON syntax.") from exc
    if not isinstance(raw, list) or not all(
        isinstance(m, dict) and all(isinstance(m.get(k), str) and m[k].strip() for k in ("id", "path"))
        for m in raw
    ):
        raise MountConfigError("Expected a list of mounts with an id and path in mounts.json.")
    if len({m["id"] for m in raw}) != len(raw):
        raise MountConfigError("Duplicate mount IDs in mounts.json. Give each folder a distinct ID.")
    return raw


def save_mounts(mounts: list[dict[str, Any]], mounts_path: Path = MOUNTS_PATH) -> None:
    """Atomically write mount definitions using a unique temporary file + os.replace."""
    mounts_path = Path(mounts_path)
    mounts_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(mounts, ensure_ascii=False, indent=2)
    with _MOUNTS_LOCK:
        tmp = mounts_path.parent / (
            f".{mounts_path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
        )
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, mounts_path)
        except BaseException:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise
