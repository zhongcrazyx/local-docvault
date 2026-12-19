"""Local DocVault command-line interface."""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

from .ai_classify import (
    DEFAULT_AI_WORK_DIR,
    export_batches,
    import_results,
    load_ai_config,
    resolve_api_key,
    run_api_classify,
)
from .config import (
    DATA_DIR,
    DB_PATH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    MOUNTS_PATH,
    MountConfigError,
    PROJECT_ROOT,
    ensure_runtime_dirs,
    load_mounts,
    save_mounts,
)
from .db import DocDatabase
from .search import SearchError


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .server import create_app

    ensure_runtime_dirs(DB_PATH.parent)
    app = create_app(
        db_path=DB_PATH,
        mounts_path=MOUNTS_PATH,
        enable_background=not args.no_bg,
    )
    print(f"Local DocVault listening on http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    ocr = None
    if args.ocr:
        from .ocr import LocalOCR, OcrUnavailable

        try:
            ocr = LocalOCR(args.ocr_lang or "eng")
        except OcrUnavailable as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
    elif args.ocr_lang:
        raise SearchError("--ocr-lang requires --ocr")
    ensure_runtime_dirs(DB_PATH.parent)
    db = DocDatabase(DB_PATH)
    mounts = load_mounts(MOUNTS_PATH)
    stats = db.sync_mounts(mounts, force=args.force, ocr=ocr)
    overview = db.get_overview(mounts)
    print(
        json.dumps(
            {
                "scan": stats,
                "total": overview["total"],
                "categories": [
                    {"id": c["id"], "name": c["name"], "count": c["count"]}
                    for c in overview["categories"]
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import run

    return run(DB_PATH, MOUNTS_PATH)


def cmd_search(args: argparse.Namespace) -> int:
    """Fast read-only full-text search without starting the web server."""
    if not 1 <= args.limit <= 100 or not 1 <= args.page <= 2**31 - 1:
        raise SearchError("Use a positive page number and a limit from 1 to 100")
    if not DB_PATH.is_file():
        print(json.dumps({"ok": False, "error": "docvault.db is not initialized. Run `docvault scan` first."}))
        return 1
    db = DocDatabase(DB_PATH, readonly=True)
    res = db.query_documents(
        q=args.query,
        category=args.category,
        mount_id=args.mount,
        fmt=args.fmt,
        tag=args.tag,
        starred_only=args.starred,
        modified_from=args.modified_from,
        modified_to=args.modified_to,
        sort="relevance" if args.query.strip() else "mtime_desc",
        page=args.page,
        page_size=args.limit,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    print(f"Found {res['total']} document(s) (page {args.page}, showing {len(res['items'])}):")
    for idx, it in enumerate(res["items"], start=(args.page - 1) * args.limit + 1):
        tags_str = (" [" + ", ".join(f"#{t}" for t in it["tags"]) + "]") if it["tags"] else ""
        sub = f"/{it['subcategory']}" if it["subcategory"] else ""
        print(f"[{idx}] ({it['ext']}) {it['title']}  —  {it['categoryName']}{sub}{tags_str}")
        print(f"    Path: {it['path']}")
        if it["matchPages"]:
            print("    Pages: " + ", ".join(map(str, it["matchPages"])))
        if it.get("snippet"):
            print(f"    Snippet: {it['snippet'][:140]}")
    return 0


def cmd_backfill_legacy(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    db = DocDatabase(DB_PATH)
    stats = db.backfill_legacy_office(force=args.force)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    mounts = load_mounts(MOUNTS_PATH)
    if not DB_PATH.is_file():
        msg = {"ok": False, "error": "docvault.db is not initialized. Run `docvault scan` or `docvault init-demo` first."}
        print(json.dumps(msg, ensure_ascii=False))
        return 1
    db = DocDatabase(DB_PATH)
    health = db.inspect_health()
    enabled_mounts = [m for m in mounts if m.get("enabled", True)]
    valid_mounts = [m for m in enabled_mounts if os.path.isdir(m["path"])]
    ok = bool(health["ok"] and health["documents"] > 0)
    warnings = list(health.get("warnings", []))
    if len(valid_mounts) < len(enabled_mounts):
        warnings.append("Some enabled mounts are currently unavailable; existing index entries are preserved")
    status = "FAIL" if not ok else ("WARN" if warnings else "PASS")
    report = {
        "ok": ok,
        "status": status,
        "warnings": warnings,
        "mounts": f"{len(valid_mounts)}/{len(enabled_mounts)}",
        "documents": health["documents"],
        "fts_rows": health["fts_rows"],
        "missing_on_disk": health["missing_on_disk"],
        "quick_check": health["quick_check"],
        "last_scan_at": health["last_scan_at"],
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        warn_hint = f" ({'; '.join(warnings)})" if warnings else ""
        print(
            f"[{status}] Local DocVault: {report['documents']} docs / "
            f"FTS {report['fts_rows']} / mounts {report['mounts']} / "
            f"missing {report['missing_on_disk']} · quick_check={report['quick_check'][0]}{warn_hint}"
        )
    return 0 if report["ok"] else 1


def cmd_mount(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    action = args.mount_action
    mounts = load_mounts(MOUNTS_PATH)

    if action == "list":
        if args.json:
            print(json.dumps(mounts, ensure_ascii=False, indent=2))
            return 0
        if not mounts:
            print("No mounts configured. Run `docvault mount add <folder>` or `docvault init-demo`.")
            return 0
        for m in mounts:
            state = "enabled" if m.get("enabled", True) else "disabled"
            ai_flag = ", ai_exclude" if m.get("ai_exclude") else ""
            exists_flag = "" if os.path.isdir(m.get("path", "")) else " [MISSING]"
            print(f"- {m['id']}: {m['name']} ({state}{ai_flag}) -> {m['path']}{exists_flag}")
        return 0

    if action == "add":
        raw_path = args.path.strip().strip('"').strip("'")
        if not raw_path or not os.path.isdir(raw_path):
            print(f"Error: directory does not exist: {raw_path}", file=sys.stderr)
            return 1
        norm = os.path.normpath(os.path.abspath(raw_path))
        for m in mounts:
            if os.path.normcase(os.path.normpath(m["path"])) == os.path.normcase(norm):
                print(f"Already mounted as {m['id']} ({m['name']}): {m['path']}")
                return 0
        new_mount = {
            "id": f"m_{uuid.uuid4().hex[:8]}",
            "name": (args.name or "").strip() or Path(norm).name,
            "path": norm,
            "group": (args.group or "Custom").strip() or "Custom",
            "enabled": True,
            "readonly": True,
            "ai_exclude": bool(args.ai_exclude),
        }
        mounts.append(new_mount)
        save_mounts(mounts, MOUNTS_PATH)
        print(json.dumps({"ok": True, "mount": new_mount}, ensure_ascii=False, indent=2))
        if args.scan:
            db = DocDatabase(DB_PATH)
            stats = db.sync_mounts(mounts)
            print(json.dumps({"scan": stats}, ensure_ascii=False, indent=2))
        return 0

    if action == "remove":
        remaining = [m for m in mounts if m["id"] != args.mount_id]
        if len(remaining) == len(mounts):
            print(f"Error: mount not found: {args.mount_id}", file=sys.stderr)
            return 1
        save_mounts(remaining, MOUNTS_PATH)
        print(json.dumps({"ok": True, "removed": args.mount_id}, ensure_ascii=False))
        return 0

    return 1


def _demo_dir() -> Path:
    # Never treat an arbitrary folder in the caller's working directory as a demo.
    bundled = Path(__file__).resolve().parent / "samples"
    if bundled.is_dir():
        return bundled
    checkout = PROJECT_ROOT / "examples" / "sample-docs"
    if (PROJECT_ROOT / "pyproject.toml").is_file() and checkout.is_dir():
        return checkout.resolve()
    raise MountConfigError("Bundled sample documents not found. Reinstall Local DocVault.")


def cmd_init_demo(args: argparse.Namespace) -> int:
    """Mount bundled sample-docs and run initial scan for a 10-second quickstart."""
    ensure_runtime_dirs(DB_PATH.parent)
    demo_dir = _demo_dir()
    norm = os.path.normpath(os.path.abspath(str(demo_dir)))

    mounts = load_mounts(MOUNTS_PATH)
    existing = next(
        (m for m in mounts if os.path.normcase(os.path.normpath(m["path"])) == os.path.normcase(norm)),
        None,
    )
    if existing is None:
        mounts.append(
            {
                "id": "demo_samples" if not any(m["id"] == "demo_samples" for m in mounts)
                      else f"demo_{uuid.uuid4().hex[:8]}",
                "name": "Sample Docs",
                "path": norm,
                "group": "Demo",
                "enabled": True,
                "readonly": True,
                "ai_exclude": False,
            }
        )
        save_mounts(mounts, MOUNTS_PATH)

    db = DocDatabase(DB_PATH)
    stats = db.sync_mounts(mounts, force=False)
    overview = db.get_overview(mounts)
    result = {
        "ok": True,
        "demo_dir": norm,
        "indexed_total": overview["total"],
        "scan": stats,
        "next_step": f"docvault serve --host {args.host} --port {args.port}",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.serve:
        return cmd_serve(argparse.Namespace(host=args.host, port=args.port, no_bg=False))
    return 0


def cmd_ai_export(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    db = DocDatabase(DB_PATH)
    out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_AI_WORK_DIR
    res = export_batches(
        db,
        out_dir=out_dir,
        batch_size=args.batch_size,
        scope=args.scope,
        excerpt_chars=args.excerpt_chars,
        include_tagged=args.include_tagged,
        include_excluded=args.include_excluded,
        mounts_path=MOUNTS_PATH,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_ai_import(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    db = DocDatabase(DB_PATH)
    res_dir = Path(args.results_dir) if args.results_dir else DEFAULT_AI_WORK_DIR / "results"
    res = import_results(
        db,
        results_dir=res_dir,
        dry_run=args.dry_run,
        min_confidence=args.min_confidence,
        overwrite_manual=args.overwrite_manual,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_ai_classify(args: argparse.Namespace) -> int:
    ensure_runtime_dirs(DB_PATH.parent)
    if args.check_config:
        cfg = load_ai_config()
        key = resolve_api_key(cfg)
        masked = (key[:4] + "****" + key[-4:]) if len(key) >= 10 else ("(set)" if key else "(missing)")
        print(
            json.dumps(
                {
                    "ok": bool(key),
                    "provider": cfg.get("provider"),
                    "base_url": cfg.get("base_url"),
                    "model": cfg.get("model"),
                    "api_key_env": cfg.get("api_key_env"),
                    "api_key_file": cfg.get("api_key_file"),
                    "api_key_masked": masked,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if key else 1

    db = DocDatabase(DB_PATH)
    res = run_api_classify(
        db,
        base_url=args.base_url,
        api_key=args.api_key,
        model=args.model,
        scope=args.scope,
        batch_size=args.batch_size,
        concurrency=args.concurrency,
        limit_batches=args.limit_batches,
        auto_import=not args.no_import,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docvault",
        description="Local DocVault — privacy-first local full-text document indexer & reader",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Start the local web server")
    p_serve.add_argument("--host", default=DEFAULT_HOST)
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_serve.add_argument("--no-bg", action="store_true", help="Disable background incremental polling")
    p_serve.set_defaults(func=cmd_serve)

    p_scan = sub.add_parser("scan", help="Incrementally scan all enabled mounts")
    p_scan.add_argument("--force", action="store_true", help="Force full text re-extraction for all files")
    p_scan.add_argument("--ocr", action="store_true", help="Reindex PDFs with local OCR on pages without text")
    p_scan.add_argument("--ocr-lang", help="Tesseract language codes for --ocr (default eng, e.g. chi_sim+eng)")
    p_scan.set_defaults(func=cmd_scan)

    p_mcp = sub.add_parser("mcp", help="Serve read-only search over stdio (requires the mcp extra)")
    p_mcp.set_defaults(func=cmd_mcp)

    p_doc = sub.add_parser("doctor", help="Run read-only index and FTS5 health checks")
    p_doc.add_argument("--json", action="store_true", help="Output JSON report")
    p_doc.set_defaults(func=cmd_doctor)

    p_search = sub.add_parser("search", help="Search indexed documents directly from the CLI")
    p_search.add_argument("query", nargs="?", default="", help="Search terms (body, title, tags, path)")
    p_search.add_argument("--category", default="", help="Filter by category ID")
    p_search.add_argument("--fmt", default="", help="Filter by format group (pdf/word/excel/ppt/markdown/text/html/ebook)")
    p_search.add_argument("--tag", default="", help="Filter by exact tag name")
    p_search.add_argument("--mount", default="", help="Filter by mount ID")
    p_search.add_argument("--starred", action="store_true", help="Show starred documents only")
    p_search.add_argument("--modified-from", default="", help="First local modification date (YYYY-MM-DD)")
    p_search.add_argument("--modified-to", default="", help="Last local modification date (YYYY-MM-DD)")
    p_search.add_argument("--page", type=int, default=1, help="Result page, starting at 1")
    p_search.add_argument("--limit", type=int, default=10, help="Maximum results to display (default: 10)")
    p_search.add_argument("--json", action="store_true", help="Output JSON response")
    p_search.set_defaults(func=cmd_search)

    p_mount = sub.add_parser("mount", help="Manage read-only mounted document directories")
    mount_sub = p_mount.add_subparsers(dest="mount_action", required=True)

    p_mlist = mount_sub.add_parser("list", help="List configured mounts")
    p_mlist.add_argument("--json", action="store_true", help="Output JSON list")
    p_mlist.set_defaults(func=cmd_mount)

    p_madd = mount_sub.add_parser("add", help="Add a local directory mount")
    p_madd.add_argument("path", help="Absolute or relative path to an existing folder")
    p_madd.add_argument("--name", default="", help="Display name for the mount")
    p_madd.add_argument("--group", default="Custom", help="Group label for organization")
    p_madd.add_argument("--ai-exclude", action="store_true", help="Exclude this mount from AI classification exports")
    p_madd.add_argument("--scan", action="store_true", help="Run an incremental scan immediately after adding")
    p_madd.set_defaults(func=cmd_mount)

    p_mrm = mount_sub.add_parser("remove", help="Remove a mount by ID (never deletes original files)")
    p_mrm.add_argument("mount_id", help="Mount ID to remove")
    p_mrm.set_defaults(func=cmd_mount)

    p_demo = sub.add_parser("init-demo", help="Mount bundled sample docs and run initial scan")
    p_demo.add_argument("--serve", action="store_true", help="Start the web server immediately after scanning")
    p_demo.add_argument("--host", default=DEFAULT_HOST)
    p_demo.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_demo.set_defaults(func=cmd_init_demo)

    p_bf = sub.add_parser("backfill-legacy", help="Re-extract text for legacy .doc/.xls/.ppt files")
    p_bf.add_argument("--force", action="store_true", help="Re-extract even if text is already present")
    p_bf.set_defaults(func=cmd_backfill_legacy)

    p_exp = sub.add_parser("ai-export", help="Export prioritized JSON batches + PROMPT.md for offline AI classification")
    p_exp.add_argument("--scope", choices=["all", "unsorted"], default="all")
    p_exp.add_argument("--batch-size", type=int, default=40)
    p_exp.add_argument("--excerpt-chars", type=int, default=280)
    p_exp.add_argument("--out-dir", default="")
    p_exp.add_argument("--include-tagged", action="store_true")
    p_exp.add_argument("--include-excluded", action="store_true", help="Include mounts marked ai_exclude=true")
    p_exp.set_defaults(func=cmd_ai_export)

    p_imp = sub.add_parser("ai-import", help="Validate and import AI classification results into docvault.db")
    p_imp.add_argument("--results-dir", default="")
    p_imp.add_argument("--dry-run", action="store_true")
    p_imp.add_argument("--min-confidence", type=float, default=0.4)
    p_imp.add_argument("--overwrite-manual", action="store_true")
    p_imp.set_defaults(func=cmd_ai_import)

    p_ai = sub.add_parser("ai-classify", help="Batch-classify documents via an OpenAI-compatible API")
    p_ai.add_argument("--check-config", action="store_true", help="Verify AI config without calling the API")
    p_ai.add_argument("--base-url", default="")
    p_ai.add_argument("--api-key", default="")
    p_ai.add_argument("--model", default="")
    p_ai.add_argument("--scope", choices=["all", "unsorted"], default="all")
    p_ai.add_argument("--batch-size", type=int, default=0)
    p_ai.add_argument("--concurrency", type=int, default=0)
    p_ai.add_argument("--limit-batches", type=int, default=0)
    p_ai.add_argument("--no-import", action="store_true")
    p_ai.set_defaults(func=cmd_ai_classify)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (MountConfigError, SearchError) as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
