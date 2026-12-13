"""Optional AI semantic classification and tagging engine for Local DocVault.

Supports two non-destructive workflows (writes ONLY to docvault.db, never modifies original files):
1. Offline batch workflow:
   - `ai-export`: exports prioritized JSON batches + PROMPT.md (respecting mount `ai_exclude: true`)
   - `ai-import`: validates JSON/JSONL results, creates an online SQLite WAL backup,
     and atomically updates categories, subcategories, tags, and FTS5 index
2. Direct API workflow (any OpenAI-compatible endpoint):
   - `ai-classify`: reads `ai_config.json` (supports `api_key_env` and `api_key_file`) with resume support
"""
from __future__ import annotations

import concurrent.futures
import json
import math
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
import uuid
from contextlib import closing, nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import (
    DATA_DIR,
    MOUNTS_PATH,
    get_category_map,
    load_categories,
    load_mounts,
)
from .db import DocDatabase, _tags_to_text

AI_CONFIG_PATH = DATA_DIR / "ai_config.json"
DEFAULT_AI_WORK_DIR = DATA_DIR / "ai_batches"
BACKUP_DIR = DATA_DIR / "backups"

# Generic folder hints that typically contain mixed/unorganized documents
_UNSORTED_PATH_HINTS = (
    "downloads",
    "inbox",
    "misc",
    "unsorted",
    "temp",
    "tmp",
    "desktop",
)


def _atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    """Atomically write a text file via a unique sibling temp file + os.replace."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / (
        f".{target.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        tmp.write_text(content, encoding=encoding)
        os.replace(tmp, target)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def load_ai_config(config_path: Path = AI_CONFIG_PATH) -> dict[str, Any]:
    default_cfg: dict[str, Any] = {
        "provider": "openai-compatible",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key_file": "",
        "api_key_env": "OPENAI_API_KEY",
        "batch_size": 30,
        "concurrency": 2,
        "timeout_sec": 90,
    }
    config_path = Path(config_path)
    if config_path.is_file():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                default_cfg.update(raw)
        except (OSError, ValueError):
            pass
    return default_cfg


def resolve_api_key(cfg: dict[str, Any], cli_key: str = "") -> str:
    """Resolve API key in order: CLI flag > env var > api_key_file > config field."""
    if cli_key and cli_key.strip():
        return cli_key.strip()
    env_name = str(cfg.get("api_key_env") or "OPENAI_API_KEY")
    env_val = os.environ.get(env_name, "").strip()
    if env_val:
        return env_val
    fallback_env = os.environ.get("DOCVAULT_AI_API_KEY", "").strip()
    if fallback_env:
        return fallback_env
    key_file = str(cfg.get("api_key_file") or "").strip()
    if key_file and os.path.isfile(key_file):
        try:
            text = Path(key_file).read_text(encoding="utf-8-sig").strip()
            for ln in text.splitlines():
                s = ln.strip()
                if not s or s.startswith("#"):
                    continue
                if "=" in s and not s.startswith("sk-"):
                    s = s.split("=", 1)[1].strip().strip('"').strip("'")
                if s:
                    return s
        except OSError:
            pass
    return str(cfg.get("api_key") or "").strip()


def _priority_rank(row: dict[str, Any]) -> tuple[int, str, int]:
    """Sort documents so uncategorized and unsorted folders appear in earlier batches."""
    p_lower = (row.get("rel_path") or row.get("path") or "").lower()
    if (row.get("auto_category") or "uncategorized") == "uncategorized":
        return (0, p_lower, int(row["id"]))
    if any(h in p_lower for h in _UNSORTED_PATH_HINTS):
        return (1, p_lower, int(row["id"]))
    if not (row.get("subcategory") or "").strip():
        return (2, p_lower, int(row["id"]))
    return (3, p_lower, int(row["id"]))


def _is_unsorted_row(row: dict[str, Any]) -> bool:
    return _priority_rank(row)[0] <= 1


def build_system_prompt(categories: list[dict[str, Any]] | None = None) -> str:
    cats = categories if categories is not None else load_categories()
    cat_lines = "\n".join(f'- "{c["id"]}": {c["name"]} ({c.get("desc", "")})' for c in cats)
    return (
        "You are a precise local document classification and tagging assistant.\n"
        "You will receive a JSON array of document metadata objects "
        "(id, filename, rel_path, current_category, excerpt).\n"
        "For each document, choose the most accurate category ID, a concise subcategory, "
        "and 1 to 3 specific topic tags based on the excerpt and filename.\n\n"
        "Allowed category IDs (choose strictly from this list):\n"
        f"{cat_lines}\n\n"
        "Output requirements:\n"
        "1. Output ONLY a valid JSON array with the exact same length and IDs as the input.\n"
        "2. Each element must follow this schema:\n"
        '   {"id": 123, "category": "research", "subcategory": "Search Architecture", '
        '"tags": ["sqlite", "fts5"], "confidence": 0.92}\n'
        "3. Tags: 1-3 concise, meaningful keywords (no leading '#', avoid generic words like 'document' or 'file').\n"
        "4. If excerpt is empty (e.g., scanned PDF), infer carefully from filename and rel_path "
        "and set confidence between 0.5 and 0.75.\n"
    )


def _make_offline_prompt(
    batch_count: int,
    total_docs: int,
    scope: str,
    categories: list[dict[str, Any]],
) -> str:
    cat_table = "\n".join(f"- `{c['id']}`: {c['name']} — {c.get('desc', '')}" for c in categories)
    return f"""# Local DocVault — Offline AI Classification Prompt

> Generated: {datetime.now().isoformat(timespec="seconds")} · Scope: `{scope}` · Documents: **{total_docs}** · Batches: **{batch_count}**

---

## Instructions for Your AI Assistant / Batch Runner

```text
Please classify and tag the exported Local DocVault batches following these rules:

1. Input files: `batches/batch_001.json` through `batches/batch_{batch_count:03d}.json`
   (ordered by priority so uncategorized and unsorted folders come first).
2. Output files: write one matching JSON file per batch to `results/batch_XXX.json`.
   Resume support: if `results/batch_XXX.json` already exists, skip it and move to the next batch.
3. Safety rule: ONLY read from `batches/` and write to `results/`. Never modify original files or SQLite databases.
4. Allowed category IDs (pick strictly one per document):
{cat_table}
5. Output format: pure JSON array with one object per input document (matching `id`):
   [
     {{"id": 123, "category": "work", "subcategory": "Q1 Roadmap", "tags": ["planning", "milestone"], "confidence": 0.92}}
   ]
   - subcategory: short 2-32 character topic label.
   - tags: 1-3 concise keywords without '#' (avoid generic words like "doc" or "file").
   - confidence: float between 0.0 and 1.0.
```

---

## Importing Results Back into Local DocVault

Once one or more `results/batch_XXX.json` files are ready, run:

```bash
docvault ai-import --results-dir ./results
```

- Automatically creates an online SQLite WAL backup before modifying `docvault.db`.
- Never touches original files on disk.
- Preserves existing manual categories unless `--overwrite-manual` is passed.
"""


def export_batches(
    db: DocDatabase,
    *,
    out_dir: Path = DEFAULT_AI_WORK_DIR,
    batch_size: int = 40,
    scope: str = "all",
    excerpt_chars: int = 280,
    include_tagged: bool = False,
    include_excluded: bool = False,
    mounts: list[dict[str, Any]] | None = None,
    mounts_path: Path = MOUNTS_PATH,
) -> dict[str, Any]:
    """Export prioritized JSON batches and PROMPT.md for offline or API AI classification."""
    out_dir = Path(out_dir)
    batches_dir = out_dir / "batches"
    results_dir = out_dir / "results"
    batches_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    # Refresh input batches while preserving completed results/
    for old_f in batches_dir.glob("batch_*.json"):
        old_f.unlink()

    effective_mounts = mounts if mounts is not None else load_mounts(mounts_path)
    excluded_mount_ids = {
        str(m["id"]) for m in effective_mounts if m.get("ai_exclude", False)
    }

    with closing(db.connect(readonly=True)) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, path, mount_id, rel_path, filename, ext, fmt_group, title, "
                "auto_category, manual_category, subcategory, tags_json, substr(content, 1, ?) AS excerpt "
                "FROM documents",
                (max(120, excerpt_chars * 2),),
            ).fetchall()
        ]

    filtered: list[dict[str, Any]] = []
    skipped_privacy = 0
    skipped_tagged = 0
    for r in rows:
        if (not include_excluded) and r["mount_id"] in excluded_mount_ids:
            skipped_privacy += 1
            continue
        if not include_tagged:
            try:
                existing_tags = json.loads(r.get("tags_json") or "[]")
            except ValueError:
                existing_tags = []
            if r.get("manual_category") or existing_tags:
                skipped_tagged += 1
                continue
        if scope == "unsorted" and not _is_unsorted_row(r):
            continue
        filtered.append(r)

    filtered.sort(key=_priority_rank)

    bsz = max(1, min(100, int(batch_size)))
    batch_files: list[str] = []
    for idx in range(0, len(filtered), bsz):
        chunk = filtered[idx : idx + bsz]
        bnum = idx // bsz + 1
        payload = []
        for item in chunk:
            excerpt = re.sub(r"\s+", " ", item.get("excerpt") or "").strip()[:excerpt_chars]
            payload.append(
                {
                    "id": item["id"],
                    "filename": item["filename"],
                    "rel_path": item["rel_path"],
                    "fmt": item["fmt_group"],
                    "title": item["title"],
                    "current_category": item["manual_category"] or item["auto_category"],
                    "current_subcategory": item["subcategory"],
                    "excerpt": excerpt,
                }
            )
        bpath = batches_dir / f"batch_{bnum:03d}.json"
        _atomic_write_text(bpath, json.dumps(payload, ensure_ascii=False, indent=2))
        batch_files.append(str(bpath))

    prompt_path = out_dir / "PROMPT.md"
    _atomic_write_text(
        prompt_path,
        _make_offline_prompt(len(batch_files), len(filtered), scope, db._categories()),
    )

    return {
        "ok": True,
        "scope": scope,
        "exported_docs": len(filtered),
        "batch_count": len(batch_files),
        "batch_size": bsz,
        "skipped_privacy": skipped_privacy,
        "skipped_already_classified": skipped_tagged,
        "batches_dir": str(batches_dir),
        "results_dir": str(results_dir),
        "prompt_path": str(prompt_path),
    }


def parse_ai_json_array(raw_text: str) -> list[dict[str, Any]]:
    """Tolerantly parse an LLM-produced JSON array (handles fenced ```json blocks and prose)."""
    s = raw_text.strip()
    if s.startswith("\ufeff"):
        s = s[1:]
    if "```" in s:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, re.IGNORECASE)
        if m:
            s = m.group(1).strip()
    try:
        data = json.loads(s)
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return [x for x in data["items"] if isinstance(x, dict)]
    except ValueError:
        pass
    lb = s.find("[")
    rb = s.rfind("]")
    if lb != -1 and rb > lb:
        data = json.loads(s[lb : rb + 1])
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    raise ValueError("Failed to parse response as a valid JSON array")


def _backup_database(
    db: DocDatabase | Path,
    backup_dir: Path | None = None,
) -> Path | None:
    """Create a consistent snapshot using SQLite's native online backup API (captures uncheckpointed WAL)."""
    if isinstance(db, DocDatabase):
        db_path = db.db_path
        lock_ctx: Any = db._write_lock
    else:
        db_path = Path(db)
        lock_ctx = nullcontext()

    if not db_path.is_file():
        return None

    target_dir = Path(backup_dir) if backup_dir is not None else BACKUP_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = target_dir / f"docvault-before-ai-import-{ts}.db"
    if dst.exists():
        dst = target_dir / f"docvault-before-ai-import-{ts}-{uuid.uuid4().hex[:6]}.db"

    tmp = target_dir / f".{dst.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    with lock_ctx:
        try:
            src_conn = db.connect() if isinstance(db, DocDatabase) else sqlite3.connect(str(db_path), timeout=30.0)
            try:
                dst_conn = sqlite3.connect(str(tmp), timeout=30.0)
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()
            os.replace(tmp, dst)
        except BaseException:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise
    return dst


def import_results(
    db: DocDatabase,
    *,
    results_dir: Path = DEFAULT_AI_WORK_DIR / "results",
    dry_run: bool = False,
    min_confidence: float = 0.4,
    overwrite_manual: bool = False,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate and safely import AI classification results into docvault.db."""
    results_dir = Path(results_dir)
    if not results_dir.is_dir():
        return {"ok": False, "error": f"Results directory not found: {results_dir}"}

    files = sorted(list(results_dir.glob("*.json")) + list(results_dir.glob("*.jsonl")))
    if not files:
        return {"ok": False, "error": f"No result files found in: {results_dir}"}

    cat_map = get_category_map(db._categories())
    parsed_rows: dict[int, dict[str, Any]] = {}
    bad_files: list[str] = []
    invalid_items = 0

    for fp in files:
        try:
            text = fp.read_text(encoding="utf-8-sig")
            if fp.suffix.lower() == ".jsonl":
                items = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            else:
                items = parse_ai_json_array(text)
        except Exception as exc:
            bad_files.append(f"{fp.name}: {exc}")
            continue

        for it in items:
            if not isinstance(it, dict):
                invalid_items += 1
                continue
            try:
                doc_id = int(it["id"])
            except (KeyError, TypeError, ValueError):
                invalid_items += 1
                continue
            cat = str(it.get("category") or "").strip()
            if cat not in cat_map:
                invalid_items += 1
                continue
            raw_conf = it.get("confidence", 0.8)
            if raw_conf is None:
                conf = 0.8
            else:
                try:
                    conf = float(raw_conf)
                except (TypeError, ValueError):
                    invalid_items += 1
                    continue
            if not math.isfinite(conf) or conf < min_confidence:
                invalid_items += 1
                continue
            raw_tags = it.get("tags") or []
            if isinstance(raw_tags, str):
                raw_tags = re.split(r"[,，、\s]+", raw_tags)
            tags = list(
                dict.fromkeys(
                    str(t).strip().lstrip("#")[:20]
                    for t in raw_tags
                    if str(t).strip().lstrip("#")
                )
            )[:4]
            subcat = str(it.get("subcategory") or "").strip()[:32]
            parsed_rows[doc_id] = {
                "category": cat,
                "subcategory": subcat,
                "tags": tags,
                "confidence": conf,
            }

    stats: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "result_files": len(files),
        "bad_files": bad_files,
        "valid_records": len(parsed_rows),
        "invalid_items": invalid_items,
        "applied": 0,
        "category_changed": 0,
        "skipped_missing_id": 0,
        "skipped_manual": 0,
        "backup_path": "",
    }
    if not parsed_rows or dry_run:
        return stats

    with db._write_lock:
        backup = _backup_database(db, backup_dir=backup_dir)
        if backup:
            stats["backup_path"] = str(backup)

        with closing(db.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for doc_id, rec in parsed_rows.items():
                    old = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
                    if old is None:
                        stats["skipped_missing_id"] += 1
                        continue
                    if old["manual_category"] and not overwrite_manual:
                        stats["skipped_manual"] += 1
                        continue

                    try:
                        old_tags = json.loads(old["tags_json"] or "[]")
                        if not isinstance(old_tags, list):
                            old_tags = []
                    except ValueError:
                        old_tags = []
                    merged_tags = list(dict.fromkeys([*old_tags, *rec["tags"]]))[:6]
                    new_tags_json = json.dumps(merged_tags, ensure_ascii=False)
                    new_tags_text = _tags_to_text(new_tags_json)
                    new_subcat = rec["subcategory"] or old["subcategory"]
                    new_cat = rec["category"]
                    if new_cat != (old["manual_category"] or old["auto_category"]):
                        stats["category_changed"] += 1

                    db._delete_fts_row(conn, old)
                    conn.execute(
                        "UPDATE documents SET manual_category = ?, subcategory = ?, tags_json = ?, tags_text = ? "
                        "WHERE id = ?",
                        (new_cat, new_subcat, new_tags_json, new_tags_text, doc_id),
                    )
                    db._sync_fts_row(conn, doc_id)
                    stats["applied"] += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    return stats


def _call_openai_compat(
    base_url: str,
    api_key: str,
    model: str,
    batch_items: list[dict[str, Any]],
    *,
    timeout_sec: int = 90,
    categories: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": build_system_prompt(categories)},
            {"role": "user", "content": json.dumps(batch_items, ensure_ascii=False)},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    content = raw["choices"][0]["message"]["content"]
    return parse_ai_json_array(content)


def run_api_classify(
    db: DocDatabase,
    *,
    work_dir: Path = DEFAULT_AI_WORK_DIR,
    base_url: str = "",
    api_key: str = "",
    model: str = "",
    scope: str = "all",
    batch_size: int = 0,
    concurrency: int = 0,
    limit_batches: int = 0,
    auto_import: bool = True,
    backup_dir: Path | None = None,
    mounts: list[dict[str, Any]] | None = None,
    config_path: Path = AI_CONFIG_PATH,
) -> dict[str, Any]:
    """Classify batches via an OpenAI-compatible Chat Completions API with resume support."""
    cfg = load_ai_config(config_path)
    eff_url = (base_url or cfg.get("base_url") or "https://api.openai.com/v1").strip()
    eff_model = (model or cfg.get("model") or "gpt-4o-mini").strip()
    eff_key = resolve_api_key(cfg, api_key)
    eff_bsz = batch_size or int(cfg.get("batch_size") or 30)
    eff_conc = max(1, min(6, concurrency or int(cfg.get("concurrency") or 2)))
    timeout_sec = int(cfg.get("timeout_sec") or 90)

    if not eff_key:
        return {
            "ok": False,
            "error": "No API key found. Set OPENAI_API_KEY, configure ai_config.json, or pass --api-key.",
        }

    work_dir = Path(work_dir)
    batches_dir = work_dir / "batches"
    results_dir = work_dir / "results"
    if not list(batches_dir.glob("batch_*.json")):
        export_batches(db, out_dir=work_dir, batch_size=eff_bsz, scope=scope, mounts=mounts)

    pending = [
        bf for bf in sorted(batches_dir.glob("batch_*.json"))
        if not (results_dir / bf.name).is_file()
    ]
    if limit_batches > 0:
        pending = pending[:limit_batches]

    categories = db._categories()
    succeeded = 0
    failed: list[str] = []

    def _worker(bf: Path) -> tuple[str, str]:
        items = json.loads(bf.read_text(encoding="utf-8"))
        out = _call_openai_compat(
            eff_url,
            eff_key,
            eff_model,
            items,
            timeout_sec=timeout_sec,
            categories=categories,
        )
        _atomic_write_text(
            results_dir / bf.name,
            json.dumps(out, ensure_ascii=False, indent=2),
        )
        return bf.name, ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=eff_conc) as ex:
        fut_map = {ex.submit(_worker, bf): bf.name for bf in pending}
        for fut in concurrent.futures.as_completed(fut_map):
            bname = fut_map[fut]
            try:
                fut.result()
                succeeded += 1
            except (urllib.error.URLError, ValueError, KeyError, OSError) as exc:
                failed.append(f"{bname}: {exc}")

    summary: dict[str, Any] = {
        "ok": len(failed) == 0,
        "base_url": eff_url,
        "model": eff_model,
        "batches_attempted": len(pending),
        "batches_succeeded": succeeded,
        "batches_failed": failed,
    }
    if auto_import and succeeded > 0:
        summary["import"] = import_results(db, results_dir=results_dir, backup_dir=backup_dir)
    return summary
