"""Local DocVault FastAPI server (binds 127.0.0.1 by default, strict mount & CSRF guardrails)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import markdown as md_lib
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import (
    DB_PATH,
    MOUNTS_PATH,
    MountConfigError,
    WEB_DIR,
    _MOUNTS_LOCK,
    ensure_runtime_dirs,
    load_mounts,
    save_mounts,
)
from .db import DocDatabase
from .extractor import extract_document
from .indexer import BackgroundIndexer
from .search import SearchError

_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


def _is_path_inside_mounts(target_path: str, mounts: list[dict[str, Any]]) -> bool:
    """Strictly verify via realpath + commonpath that target_path lies inside an enabled mount."""
    if not target_path:
        return False
    try:
        real_target = os.path.normcase(os.path.realpath(target_path))
    except OSError:
        return False
    for m in mounts:
        if not m.get("enabled", True):
            continue
        mp = str(m.get("path", "") or "").strip()
        if not mp:
            continue
        try:
            real_root = os.path.normcase(os.path.realpath(mp))
            if os.path.commonpath([real_target, real_root]) == real_root:
                return True
        except (OSError, ValueError):
            continue
    return False


def _extract_hostname(raw_host: str) -> str:
    host = (raw_host or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]


def _verify_local_host(request: Request) -> None:
    """Enforce loopback Host header on all endpoints to prevent DNS rebinding."""
    host = _extract_hostname(request.headers.get("host") or "")
    if host and host not in _ALLOWED_HOSTS:
        raise HTTPException(status_code=403, detail="Non-local Host header is forbidden")


def _verify_local_write(request: Request) -> None:
    """Enforce localhost Host/Origin and custom X-DocVault-Request header on mutating endpoints."""
    _verify_local_host(request)
    origin = request.headers.get("origin") or ""
    if origin:
        m = re.match(r"^https?://(\[[^\]]+\]|[^:/]+)", origin.lower())
        if not m or m.group(1) not in _ALLOWED_HOSTS:
            raise HTTPException(status_code=403, detail="Cross-origin write request is forbidden")
    if request.headers.get("x-docvault-request") != "1":
        raise HTTPException(status_code=403, detail="Missing required X-DocVault-Request header")


def _open_path_in_os(target: str, *, reveal: bool = False) -> None:
    """Open a local file or reveal it in the system file manager across Windows, macOS, and Linux."""
    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer.exe", f"/select,{target}"])
        else:
            os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        cmd = ["open", "-R", target] if reveal else ["open", target]
        subprocess.Popen(cmd)
    else:
        open_target = os.path.dirname(target) if reveal else target
        subprocess.Popen(["xdg-open", open_target])


class SavedSearchBody(BaseModel):
    name: str
    filters: dict[str, Any]


class DocPatchBody(BaseModel):
    category: str | None = None
    starred: bool | None = None
    tags: list[str] | None = None


class MountCreateBody(BaseModel):
    name: str
    path: str
    group: str = "Custom"
    ai_exclude: bool = False


class MountUpdateBody(BaseModel):
    enabled: bool | None = None
    ai_exclude: bool | None = None


def create_app(
    *,
    db_path: Path = DB_PATH,
    mounts_path: Path = MOUNTS_PATH,
    enable_background: bool = True,
) -> FastAPI:
    ensure_runtime_dirs(Path(db_path).parent)
    db = DocDatabase(db_path)

    def get_mounts() -> list[dict[str, Any]]:
        return load_mounts(mounts_path)

    indexer = BackgroundIndexer(db, get_mounts)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_background:
            indexer.start(initial_scan=True)
        try:
            yield
        finally:
            indexer.stop()

    app = FastAPI(title="Local DocVault", lifespan=lifespan)
    app.state.db = db
    app.state.indexer = indexer
    app.state.mounts_path = mounts_path

    @app.middleware("http")
    async def local_security_middleware(request: Request, call_next):
        host = _extract_hostname(request.headers.get("host") or "")
        if host and host not in _ALLOWED_HOSTS:
            return JSONResponse(
                {"detail": "Non-local Host header is forbidden"},
                status_code=403,
                headers={"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
            )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    if WEB_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index_page():
        idx_file = WEB_DIR / "index.html"
        if not idx_file.is_file():
            return HTMLResponse("<h1>Local DocVault web assets missing</h1>", status_code=500)
        return HTMLResponse(idx_file.read_text(encoding="utf-8"))

    @app.get("/api/status")
    def api_status():
        return {
            "ok": True,
            "indexer": indexer.status(),
            "last_scan_at": db.get_last_scan_at(),
        }

    @app.get("/api/health")
    def api_health(deep: bool = Query(default=True)):
        return {
            "ok": True,
            "db": db.inspect_health(deep=deep),
            "indexer": indexer.status(),
        }

    @app.get("/api/overview")
    def api_overview():
        data = db.get_overview(get_mounts())
        data["indexer"] = indexer.status()
        return data

    @app.exception_handler(MountConfigError)
    async def invalid_mounts(request: Request, exc: MountConfigError):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.exception_handler(SearchError)
    async def invalid_search(request: Request, exc: SearchError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.get("/api/searches")
    def list_searches():
        return {"items": db.saved_searches()}

    @app.post("/api/searches", status_code=201)
    def save_search(body: SavedSearchBody, request: Request):
        _verify_local_write(request)
        saved = db.save_search(body.name, body.filters)
        if saved is None:
            raise HTTPException(status_code=409, detail="A search with this name already exists")
        return saved

    @app.delete("/api/searches/{search_id}")
    def delete_search(search_id: int, request: Request):
        _verify_local_write(request)
        if not 1 <= search_id < 2**63 or not db.delete_search(search_id):
            raise HTTPException(status_code=404, detail="Saved search not found")
        return {"ok": True}

    @app.get("/api/documents")
    def api_documents(
        q: str = Query(default=""),
        category: str = Query(default=""),
        mount_id: str = Query(default=""),
        fmt: str = Query(default=""),
        tag: str = Query(default=""),
        starred: bool = Query(default=False),
        modified_from: str = Query(default=""),
        modified_to: str = Query(default=""),
        sort: str = Query(default="mtime_desc"),
        page: int = Query(default=1, ge=1, le=2**31 - 1),
        page_size: int = Query(default=50, ge=1, le=100),
    ):
        return db.query_documents(
            q=q,
            category=category,
            mount_id=mount_id,
            fmt=fmt,
            tag=tag,
            starred_only=starred,
            modified_from=modified_from,
            modified_to=modified_to,
            sort=sort,
            page=page,
            page_size=page_size,
        )

    @app.get("/api/documents/{doc_id}/preview")
    def api_document_preview(doc_id: int):
        doc = db.get_document(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        mounts = get_mounts()
        if not _is_path_inside_mounts(doc["path"], mounts):
            raise HTTPException(status_code=403, detail="Target file is outside enabled mounts")

        ext = doc["ext"].lower()
        fmt = doc["fmtGroup"]
        payload: dict[str, Any] = {
            **{k: v for k, v in doc.items() if k != "content"},
            "previewMode": "text",
            "renderedHtml": "",
            "rawText": "",
            "structured": {},
            "pdfUrl": "",
        }
        if not doc["exists"]:
            payload["previewMode"] = "missing"
            return payload

        if fmt == "pdf":
            payload["previewMode"] = "pdf"
            payload["pdfUrl"] = f"/api/documents/{doc_id}/raw"
            payload["rawText"] = doc["content"]  # Bounded at index time, including late hits.
            return payload

        ext_res = extract_document(doc["path"], for_preview=True)
        if fmt == "markdown":
            raw_md = ext_res.structured.get("raw_markdown") or ext_res.text
            rendered = md_lib.markdown(
                raw_md,
                extensions=["fenced_code", "tables", "nl2br", "sane_lists"],
            )
            payload["previewMode"] = "markdown"
            payload["renderedHtml"] = rendered
            payload["rawText"] = raw_md
        elif fmt == "excel" and ext_res.structured.get("sheets"):
            payload["previewMode"] = "sheets"
            payload["structured"] = ext_res.structured
            payload["rawText"] = ext_res.text
        elif fmt == "ppt" and ext_res.structured.get("slides"):
            payload["previewMode"] = "slides"
            payload["structured"] = ext_res.structured
            payload["rawText"] = ext_res.text
        elif ext in (".doc", ".xls", ".ppt") and not (ext_res.text or doc["content"]):
            payload["previewMode"] = "legacy"
            payload["rawText"] = ""
        else:
            payload["previewMode"] = "text"
            payload["rawText"] = ext_res.text or doc["content"]

        if ext_res.extract_note and not payload["extractNote"]:
            payload["extractNote"] = ext_res.extract_note
        return payload

    @app.get("/api/documents/{doc_id}/raw")
    def api_document_raw(doc_id: int):
        doc = db.get_document(doc_id)
        if not doc or not doc["exists"]:
            raise HTTPException(status_code=404, detail="File not found")
        if not _is_path_inside_mounts(doc["path"], get_mounts()):
            raise HTTPException(status_code=403, detail="Access outside enabled mounts is forbidden")
        if doc["ext"].lower() == ".pdf":
            return FileResponse(
                doc["path"],
                media_type="application/pdf",
                filename=doc["filename"],
                content_disposition_type="inline",
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": (
                        "default-src 'none'; object-src 'self'; "
                        "style-src 'unsafe-inline'; frame-ancestors 'self'"
                    ),
                },
            )
        return FileResponse(
            doc["path"],
            media_type="application/octet-stream",
            filename=doc["filename"],
            content_disposition_type="attachment",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @app.patch("/api/documents/{doc_id}")
    def api_patch_document(doc_id: int, body: DocPatchBody, request: Request):
        _verify_local_write(request)
        kwargs: dict[str, Any] = {}
        if "category" in body.model_fields_set:
            kwargs["manual_category"] = body.category
        if body.starred is not None:
            kwargs["starred"] = body.starred
        if body.tags is not None:
            kwargs["tags"] = body.tags
        try:
            updated = db.update_document_meta(doc_id, **kwargs)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Document not found")
        return updated

    @app.post("/api/documents/{doc_id}/open")
    def api_open_document(doc_id: int, request: Request, reveal: bool = Query(default=False)):
        _verify_local_write(request)
        doc = db.get_document(doc_id)
        if not doc or not doc["exists"]:
            raise HTTPException(status_code=404, detail="File not found")
        if not _is_path_inside_mounts(doc["path"], get_mounts()):
            raise HTTPException(status_code=403, detail="Access outside enabled mounts is forbidden")

        target = os.path.normpath(doc["path"])
        try:
            _open_path_in_os(target, reveal=reveal)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Failed to open path: {exc}") from exc
        return {"ok": True, "path": target, "reveal": reveal}

    @app.post("/api/scan")
    def api_trigger_scan(request: Request, force: bool = Query(default=False)):
        _verify_local_write(request)
        indexer.trigger_now(force=force)
        return {"ok": True, "status": indexer.status()}

    @app.get("/api/mounts")
    def api_list_mounts():
        return {"mounts": get_mounts(), "categories": db._categories()}

    @app.post("/api/mounts")
    def api_add_mount(body: MountCreateBody, request: Request):
        _verify_local_write(request)
        raw_path = body.path.strip().strip('"').strip("'")
        if not raw_path or not os.path.isdir(raw_path):
            raise HTTPException(status_code=400, detail=f"Directory does not exist: {raw_path}")
        norm = os.path.normpath(os.path.abspath(raw_path))
        with _MOUNTS_LOCK:
            mounts = get_mounts()
            for m in mounts:
                if os.path.normcase(os.path.normpath(m["path"])) == os.path.normcase(norm):
                    raise HTTPException(status_code=409, detail="Directory is already mounted")
            new_mount = {
                "id": f"m_{uuid.uuid4().hex[:8]}",
                "name": body.name.strip() or Path(norm).name,
                "path": norm,
                "group": body.group.strip() or "Custom",
                "enabled": True,
                "readonly": True,
                "ai_exclude": bool(body.ai_exclude),
            }
            mounts.append(new_mount)
            save_mounts(mounts, mounts_path)
        indexer.trigger_now(force=False)
        return JSONResponse(new_mount, status_code=201)

    @app.patch("/api/mounts/{mount_id}")
    def api_update_mount(mount_id: str, body: MountUpdateBody, request: Request):
        _verify_local_write(request)
        with _MOUNTS_LOCK:
            mounts = get_mounts()
            hit = next((m for m in mounts if m["id"] == mount_id), None)
            if not hit:
                raise HTTPException(status_code=404, detail="Mount not found")
            if body.enabled is not None:
                hit["enabled"] = bool(body.enabled)
            if body.ai_exclude is not None:
                hit["ai_exclude"] = bool(body.ai_exclude)
            save_mounts(mounts, mounts_path)
        if body.enabled is not None:
            indexer.trigger_now(force=False)
        return hit

    @app.delete("/api/mounts/{mount_id}")
    def api_delete_mount(mount_id: str, request: Request):
        _verify_local_write(request)
        with _MOUNTS_LOCK:
            mounts = get_mounts()
            remaining = [m for m in mounts if m["id"] != mount_id]
            if len(remaining) == len(mounts):
                raise HTTPException(status_code=404, detail="Mount not found")
            save_mounts(remaining, mounts_path)
        indexer.trigger_now(force=False)
        return {"ok": True, "removed": mount_id}

    return app
