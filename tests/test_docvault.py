"""Isolated unit and integration tests for Local DocVault."""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest import mock
from unittest.mock import patch

from fastapi.testclient import TestClient

from docvault.classifier import classify_document
from docvault.config import load_categories, load_mounts, save_mounts
from docvault.db import DocDatabase
from docvault.extractor import extract_document
from docvault.server import _is_path_inside_mounts, create_app


def _make_sample_docx(path: Path, text: str) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def _make_sample_xlsx(path: Path) -> None:
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheets><sheet name="Budget" sheetId="1" r:id="rId1" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>'
    )
    ss = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>Item</t></si><si><t>CloudStorage</t></si><si><t>预算汇总</t></si></sst>"
    )
    sh = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" t="s"><v>2</v></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/sharedStrings.xml", ss)
        zf.writestr("xl/worksheets/sheet1.xml", sh)


def _make_sample_pptx(path: Path) -> None:
    slide = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        "<a:p><a:r><a:t>Distributed Search Overview</a:t></a:r></a:p>"
        "<a:p><a:r><a:t>全文检索架构与增量同步设计</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide)


class TestDocVault(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.docs_dir = self.root / "library"
        (self.docs_dir / "work").mkdir(parents=True)
        (self.docs_dir / "research").mkdir(parents=True)
        (self.docs_dir / "finance").mkdir(parents=True)

        (self.docs_dir / "work" / "roadmap.md").write_text(
            "# Q1 Engineering Roadmap\n\nLocal indexing uses SQLite WAL storage and 增量同步策略.\n",
            encoding="utf-8",
        )
        _make_sample_docx(
            self.docs_dir / "research" / "architecture_notes.docx",
            "Trigram inverted index with 中文分词回退策略 for low latency.",
        )
        _make_sample_xlsx(self.docs_dir / "finance" / "q1_budget.xlsx")
        _make_sample_pptx(self.docs_dir / "research" / "search_slides.pptx")
        # Temporary Office lock file must be ignored
        (self.docs_dir / "research" / "~$architecture_notes.docx").write_text("lock", encoding="utf-8")

        self.mounts = [
            {
                "id": "main_lib",
                "name": "Test Library",
                "path": str(self.docs_dir),
                "group": "Workspace",
                "enabled": True,
                "readonly": True,
                "ai_exclude": False,
            }
        ]
        self.db_path = self.root / "test.db"
        self.mounts_path = self.root / "mounts.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_extractors_for_md_docx_xlsx_pptx_csv(self) -> None:
        r_md = extract_document(self.docs_dir / "work" / "roadmap.md")
        self.assertEqual(r_md.title, "Q1 Engineering Roadmap")
        self.assertIn("增量同步策略", r_md.text)

        r_docx = extract_document(self.docs_dir / "research" / "architecture_notes.docx")
        self.assertIn("中文分词回退策略", r_docx.text)

        r_xlsx = extract_document(self.docs_dir / "finance" / "q1_budget.xlsx", for_preview=True)
        self.assertIn("CloudStorage", r_xlsx.text)
        self.assertIn("[Sheet: Budget]", r_xlsx.text)
        self.assertEqual(r_xlsx.structured["sheets"][0]["name"], "Budget")

        r_pptx = extract_document(self.docs_dir / "research" / "search_slides.pptx", for_preview=True)
        self.assertIn("全文检索架构", r_pptx.text)
        self.assertIn("[Slide 1]", r_pptx.text)
        self.assertEqual(len(r_pptx.structured["slides"]), 1)

        # Malformed CSV with bare CR and unclosed quotes must not crash extraction
        weird_csv = self.docs_dir / "finance" / "malformed.csv"
        weird_csv.write_bytes(b'col1,col2\rval1,val2\r\n"unclosed,val3\n')
        r_csv = extract_document(weird_csv, for_preview=True)
        self.assertEqual(r_csv.extract_status, "ok")
        self.assertIn("val1", r_csv.text)

    def test_generic_classifier_and_custom_categories_override(self) -> None:
        cat_work, sub_work = classify_document(
            str(self.docs_dir / "work" / "roadmap.md"), "main_lib", str(self.docs_dir)
        )
        self.assertEqual(cat_work, "work")
        self.assertEqual(sub_work, "work")

        cat_fin, sub_fin = classify_document(
            str(self.docs_dir / "finance" / "2026" / "invoice.xlsx"), "main_lib", str(self.docs_dir)
        )
        self.assertEqual(cat_fin, "finance")
        self.assertEqual(sub_fin, "2026")

        cat_kw, _ = classify_document(
            str(self.docs_dir / "misc" / "onboarding_handbook.md"), "main_lib", str(self.docs_dir)
        )
        self.assertEqual(cat_kw, "guides")

        cat_unk, sub_unk = classify_document(
            str(self.docs_dir / "random_folder" / "alpha_beta.txt"), "main_lib", str(self.docs_dir)
        )
        self.assertEqual(cat_unk, "uncategorized")
        self.assertEqual(sub_unk, "random_folder")

        # Custom categories.json override
        cats_file = self.root / "categories.json"
        cats_file.write_text(
            json.dumps(
                [
                    {
                        "id": "legal",
                        "name": "Legal & Compliance",
                        "desc": "NDAs and compliance filings",
                        "keywords": ["nda", "compliance", "gdpr"],
                    }
                ]
            ),
            encoding="utf-8",
        )
        custom_cats = load_categories(cats_file)
        cat_custom, _ = classify_document(
            str(self.docs_dir / "inbox" / "vendor_nda_2026.pdf"),
            "main_lib",
            str(self.docs_dir),
            categories=custom_cats,
        )
        self.assertEqual(cat_custom, "legal")

    def test_sync_search_and_manual_override_preserved(self) -> None:
        db = DocDatabase(self.db_path)
        s1 = db.sync_mounts(self.mounts)
        self.assertEqual(s1["added"], 4)  # ~$ lock file skipped

        # 3+ char CJK uses FTS5 trigram
        res_fts = db.query_documents(q="全文检索")
        self.assertEqual(res_fts["total"], 1)
        self.assertEqual(res_fts["items"][0]["fmtGroup"], "ppt")

        # 2 char short term uses escaped LIKE fallback
        res_short = db.query_documents(q="预算")
        self.assertEqual(res_short["total"], 1)
        self.assertEqual(res_short["items"][0]["fmtGroup"], "excel")

        # Manual category, star, and tags must survive force rescan
        doc_id = res_short["items"][0]["id"]
        db.update_document_meta(doc_id, manual_category="work", starred=True, tags=["priority"])
        db.sync_mounts(self.mounts, force=True)
        doc = db.get_document(doc_id)
        assert doc is not None
        self.assertEqual(doc["category"], "work")
        self.assertTrue(doc["starred"])
        self.assertEqual(doc["tags"], ["priority"])

        # Deleted file is cleaned up on next incremental sync
        (self.docs_dir / "research" / "search_slides.pptx").unlink()
        s2 = db.sync_mounts(self.mounts)
        self.assertEqual(s2["removed"], 1)
        self.assertTrue(db.inspect_health()["ok"])

    def test_offline_mount_keeps_fts_and_manual_metadata_until_reconnected(self) -> None:
        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)
        doc_id = db.query_documents(q="全文检索")["items"][0]["id"]
        db.update_document_meta(doc_id, manual_category="guides", starred=True, tags=["keep"])
        offline = self.docs_dir.rename(self.root / "offline")

        stats = db.sync_mounts(self.mounts)
        self.assertEqual(stats["removed"], 0)
        self.assertEqual(stats["incomplete_mounts"], ["main_lib"])
        self.assertEqual(db.query_documents(q="全文检索")["items"][0]["id"], doc_id)

        offline.rename(self.docs_dir)
        stats = db.sync_mounts(self.mounts)
        self.assertEqual((stats["skipped"], stats["incomplete_mounts"]), (4, []))
        doc = db.get_document(doc_id)
        assert doc is not None
        self.assertEqual((doc["manualCategory"], doc["starred"], doc["tags"]), ("guides", True, ["keep"]))
        self.assertEqual(db.sync_mounts([{**self.mounts[0], "enabled": False}])["removed"], 4)

    def test_incomplete_walk_preserves_only_affected_mount(self) -> None:
        db = DocDatabase(self.db_path)
        other = self.root / "other"
        other.mkdir()
        sample = other / "sample.md"
        sample.write_text("sample content", encoding="utf-8")
        mounts = [*self.mounts, {"id": "other", "path": str(other), "enabled": True}]
        db.sync_mounts(mounts)
        sample.unlink()
        real_walk = os.walk

        def walk_with_error(root, onerror=None):
            if Path(root) == self.docs_dir:
                if onerror:
                    onerror(PermissionError("unreadable subdirectory"))
                return iter(())
            return real_walk(root, onerror=onerror)

        with patch("docvault.db.os.walk", side_effect=walk_with_error):
            stats = db.sync_mounts(mounts)
        self.assertEqual((stats["removed"], stats["incomplete_mounts"]), (1, ["main_lib"]))
        self.assertEqual(db.query_documents()["total"], 4)

    def test_incremental_scan_reads_content_only_for_changes(self) -> None:
        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)

        def deny_body_reads(action, table, column, schema, source):
            if (action, table, column) == (sqlite3.SQLITE_READ, "documents", "content"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        orig_connect = db.connect

        def guarded_connect(*args, **kwargs):
            conn = orig_connect(*args, **kwargs)
            conn.set_authorizer(deny_body_reads)
            return conn

        with patch.object(db, "connect", side_effect=guarded_connect):
            self.assertEqual(db.sync_mounts(self.mounts)["skipped"], 4)

        path = self.docs_dir / "work" / "roadmap.md"
        path.write_text("# Updated Plan\nFresh unique token alpha9988.", encoding="utf-8")
        self.assertEqual(db.sync_mounts(self.mounts)["updated"], 1)
        self.assertEqual(db.query_documents(q="增量同步策略")["total"], 0)
        self.assertEqual(db.query_documents(q="alpha9988")["total"], 1)
        path.unlink()
        self.assertEqual(db.sync_mounts(self.mounts)["removed"], 1)
        with closing(db.connect()) as check:
            check.execute("INSERT INTO documents_fts(documents_fts, rank) VALUES ('integrity-check', 1)")

    def test_api_csrf_mount_crud_and_preview_endpoints(self) -> None:
        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        client = TestClient(app, base_url="http://127.0.0.1:8190")

        ov = client.get("/api/overview")
        self.assertEqual(ov.status_code, 200)
        self.assertEqual(ov.json()["total"], 4)
        self.assertEqual(ov.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(ov.headers.get("referrer-policy"), "no-referrer")
        self.assertEqual(ov.headers.get("x-frame-options"), "SAMEORIGIN")

        # DNS rebinding guard: non-local Host must be blocked even on read-only GET endpoints
        for read_path in ("/api/overview", "/api/documents"):
            rebind = client.get(read_path, headers={"Host": "evil.example:8190"})
            self.assertEqual(rebind.status_code, 403)
        self.assertEqual(client.get("/api/overview", headers={"Host": "localhost:8190"}).status_code, 200)
        self.assertEqual(client.get("/api/overview", headers={"Host": "[::1]:8190"}).status_code, 200)

        docs = client.get("/api/documents?q=增量同步策略").json()
        self.assertEqual(docs["total"], 1)
        doc_id = docs["items"][0]["id"]

        prev = client.get(f"/api/documents/{doc_id}/preview")
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.json()["previewMode"], "markdown")

        # Missing X-DocVault-Request header must be rejected with 403
        r_forbid = client.patch(f"/api/documents/{doc_id}", json={"starred": True})
        self.assertEqual(r_forbid.status_code, 403)

        # Cross-origin Origin header must be rejected with 403
        r_xorigin = client.patch(
            f"/api/documents/{doc_id}",
            json={"starred": True},
            headers={"X-DocVault-Request": "1", "Origin": "https://evil.example"},
        )
        self.assertEqual(r_xorigin.status_code, 403)

        # Valid write succeeds
        r_ok = client.patch(
            f"/api/documents/{doc_id}",
            json={"starred": True, "tags": ["milestone"]},
            headers={"X-DocVault-Request": "1"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["starred"])

        # Mount CRUD with ai_exclude flag
        extra_dir = self.root / "private_vault"
        extra_dir.mkdir()
        r_add = client.post(
            "/api/mounts",
            json={"name": "Private Vault", "path": str(extra_dir), "ai_exclude": True},
            headers={"X-DocVault-Request": "1"},
        )
        self.assertEqual(r_add.status_code, 201)
        new_mid = r_add.json()["id"]
        self.assertTrue(r_add.json()["ai_exclude"])

        r_patch = client.patch(
            f"/api/mounts/{new_mid}",
            json={"ai_exclude": False},
            headers={"X-DocVault-Request": "1"},
        )
        self.assertEqual(r_patch.status_code, 200)
        self.assertFalse(r_patch.json()["ai_exclude"])

        r_del = client.delete(f"/api/mounts/{new_mid}", headers={"X-DocVault-Request": "1"})
        self.assertEqual(r_del.status_code, 200)

    def test_ai_export_import_privacy_exclude_and_key_file(self) -> None:
        from docvault.ai_classify import export_batches, import_results, parse_ai_json_array, resolve_api_key

        private_dir = self.root / "private_notes"
        private_dir.mkdir()
        (private_dir / "tax_2026.txt").write_text("Private financial record", encoding="utf-8")
        mounts = [
            *self.mounts,
            {
                "id": "priv_mount",
                "name": "Private",
                "path": str(private_dir),
                "enabled": True,
                "readonly": True,
                "ai_exclude": True,
            },
        ]
        db = DocDatabase(self.db_path)
        db.sync_mounts(mounts)

        work_dir = self.root / "ai_work"
        exp = export_batches(db, out_dir=work_dir, batch_size=2, scope="all", mounts=mounts)
        self.assertEqual(exp["exported_docs"], 4)
        self.assertEqual(exp["skipped_privacy"], 1)
        self.assertEqual(exp["batch_count"], 2)
        self.assertTrue((work_dir / "PROMPT.md").is_file())

        docs = db.query_documents(mount_id="main_lib", page_size=10)["items"]
        target_id = docs[0]["id"]
        fenced = (
            "```json\n"
            f'[{{"id": {target_id}, "category": "guides", "subcategory": "Indexing", '
            '"tags": ["sqlite", "fts5"], "confidence": 0.95}]\n'
            "```"
        )
        parsed = parse_ai_json_array(fenced)
        self.assertEqual(len(parsed), 1)
        (work_dir / "results" / "batch_001.json").write_text(fenced, encoding="utf-8")

        imp = import_results(
            db,
            results_dir=work_dir / "results",
            dry_run=False,
            backup_dir=self.root / "backups",
        )
        self.assertTrue(imp["ok"])
        self.assertEqual(imp["applied"], 1)
        self.assertTrue(Path(imp["backup_path"]).is_file())
        self.assertEqual(Path(imp["backup_path"]).parent, self.root / "backups")

        updated = db.get_document(target_id)
        assert updated is not None
        self.assertEqual(updated["category"], "guides")
        self.assertEqual(updated["subcategory"], "Indexing")
        self.assertIn("sqlite", updated["tags"])

        by_tag = db.query_documents(tag="sqlite")
        self.assertEqual(by_tag["total"], 1)
        self.assertTrue(db.inspect_health()["ok"])

        kf = self.root / "fake_key.txt"
        kf.write_text("demo-secret-key-12345\n", encoding="utf-8")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_api_key({"api_key_file": str(kf)}), "demo-secret-key-12345")

    def test_backfill_legacy_and_disguised_doc(self) -> None:
        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)
        fake_doc = self.docs_dir / "research" / "legacy_report.doc"
        fake_doc.write_text(
            "<html><body><h1>Legacy Benchmark</h1><p>Consistent snapshot recovery verified</p></body></html>",
            encoding="utf-8",
        )
        db.sync_mounts(self.mounts)
        hit = db.query_documents(q="snapshot recovery")
        self.assertEqual(hit["total"], 1)
        self.assertEqual(hit["items"][0]["ext"], ".doc")
        bf = db.backfill_legacy_office(force=True)
        self.assertEqual(bf["updated"], 1)
        self.assertTrue(db.inspect_health()["ok"])

    def test_skip_noise_and_transient_dirs(self) -> None:
        noise_dirs = (
            ".git",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            "dist",
            "build",
            "Cache",
            "Code Cache",
            "IndexedDB",
            "leveldb",
            "_tmp_job_01",
            ".staging_out",
        )
        for dname in noise_dirs:
            d = self.docs_dir / dname
            d.mkdir(parents=True, exist_ok=True)
            (d / "noise.log").write_text("build cache noise", encoding="utf-8")
            (d / "old.md").write_text("# ignored noise", encoding="utf-8")
        db = DocDatabase(self.db_path)
        stats = db.sync_mounts(self.mounts)
        self.assertEqual(stats["added"], 4)

        # Previously indexed transient record must be safely purged with FTS consistency
        with closing(db.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO documents (path, path_key, mount_id, rel_path, filename, ext, fmt_group, size, mtime, title, summary, content) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(self.docs_dir / "_tmp_job_01" / "stale.log"),
                    str(self.docs_dir / "_tmp_job_01" / "stale.log").lower(),
                    "main_lib",
                    "_tmp_job_01/stale.log",
                    "stale.log",
                    ".log",
                    "text",
                    10,
                    1.0,
                    "stale",
                    "old log",
                    "old transient marker",
                ),
            )
            doc_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            db._sync_fts_row(conn, doc_id)
            conn.commit()
        stats2 = db.sync_mounts(self.mounts)
        self.assertEqual(stats2["removed"], 1)
        self.assertEqual(db.query_documents(q="transient")["total"], 0)
        self.assertTrue(db.inspect_health()["ok"])

    def test_doctor_warns_on_missing_and_passes_after_scan(self) -> None:
        from docvault import cli

        save_mounts(self.mounts, self.mounts_path)
        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)

        (self.docs_dir / "research" / "search_slides.pptx").unlink()
        health_warn = db.inspect_health()
        self.assertTrue(health_warn["ok"])
        self.assertEqual(health_warn["status"], "WARN")
        self.assertEqual(health_warn["missing_on_disk"], 1)

        buf = io.StringIO()
        with (
            mock.patch.object(cli, "DB_PATH", self.db_path),
            mock.patch.object(cli, "MOUNTS_PATH", self.mounts_path),
            redirect_stdout(buf),
        ):
            rc = cli.cmd_doctor(argparse.Namespace(json=False))
        self.assertEqual(rc, 0)
        self.assertIn("[WARN]", buf.getvalue())
        self.assertIn("missing 1", buf.getvalue())

        db.sync_mounts(self.mounts)
        health_pass = db.inspect_health()
        self.assertEqual(health_pass["status"], "PASS")
        self.assertEqual(health_pass["missing_on_disk"], 0)

        buf2 = io.StringIO()
        with (
            mock.patch.object(cli, "DB_PATH", self.db_path),
            mock.patch.object(cli, "MOUNTS_PATH", self.mounts_path),
            redirect_stdout(buf2),
        ):
            rc2 = cli.cmd_doctor(argparse.Namespace(json=False))
        self.assertEqual(rc2, 0)
        self.assertIn("[PASS]", buf2.getvalue())
        self.assertIn("missing 0", buf2.getvalue())

    def test_raw_endpoint_blocks_html_xss_and_secures_pdf(self) -> None:
        html_file = self.docs_dir / "work" / "xss_test.html"
        html_file.write_text("<html><body><script>alert('xss')</script>hello</body></html>", encoding="utf-8")
        pdf_file = self.docs_dir / "work" / "sample.pdf"
        pdf_file.write_bytes(b"%PDF-1.4\n%fake\n")

        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        client = TestClient(app, base_url="http://127.0.0.1:8190")

        html_doc = app.state.db.query_documents(q="xss_test.html")["items"][0]
        r_html = client.get(f"/api/documents/{html_doc['id']}/raw")
        self.assertEqual(r_html.status_code, 200)
        self.assertTrue(r_html.headers["content-type"].startswith("application/octet-stream"))
        self.assertTrue(r_html.headers["content-disposition"].lower().startswith("attachment"))
        self.assertEqual(r_html.headers.get("x-content-type-options"), "nosniff")
        csp_html = r_html.headers.get("content-security-policy", "")
        self.assertIn("default-src 'none'", csp_html)
        self.assertIn("sandbox", csp_html)

        pdf_doc = app.state.db.query_documents(q="sample.pdf")["items"][0]
        r_pdf = client.get(f"/api/documents/{pdf_doc['id']}/raw")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.headers["content-type"].startswith("application/pdf"))
        self.assertTrue(r_pdf.headers["content-disposition"].lower().startswith("inline"))
        self.assertEqual(r_pdf.headers.get("x-content-type-options"), "nosniff")
        csp_pdf = r_pdf.headers.get("content-security-policy", "")
        self.assertIn("default-src 'none'", csp_pdf)
        self.assertIn("object-src 'self'", csp_pdf)

    def test_is_path_inside_mounts_disabled_and_sibling_prefix(self) -> None:
        sibling_dir = self.root / "library2"
        sibling_dir.mkdir()
        sibling_file = sibling_dir / "secret.md"
        sibling_file.write_text("# secret", encoding="utf-8")

        # Sibling directory sharing the same path prefix must be rejected
        self.assertFalse(_is_path_inside_mounts(str(sibling_file), self.mounts))
        # Enabled mount allows inner file
        self.assertTrue(_is_path_inside_mounts(str(self.docs_dir / "work" / "roadmap.md"), self.mounts))
        # Traversal outside mount must be rejected
        self.assertFalse(
            _is_path_inside_mounts(str(self.docs_dir / ".." / "library2" / "secret.md"), self.mounts)
        )
        # Disabled mount must be rejected
        disabled_mounts = [{**self.mounts[0], "enabled": False}]
        self.assertFalse(_is_path_inside_mounts(str(self.docs_dir / "work" / "roadmap.md"), disabled_mounts))

        # End-to-end check: disabling a mount returns 403 for both /raw and /preview
        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        doc_id = app.state.db.query_documents(q="trigram")["items"][0]["id"]
        save_mounts(disabled_mounts, self.mounts_path)
        client = TestClient(app, base_url="http://127.0.0.1:8190")
        self.assertEqual(client.get(f"/api/documents/{doc_id}/raw").status_code, 403)
        self.assertEqual(client.get(f"/api/documents/{doc_id}/preview").status_code, 403)

    @unittest.skipUnless(sys.platform == "win32", "Windows drive-root mount test")
    def test_is_path_inside_mounts_windows_drive_root(self) -> None:
        drive_mounts = [{"id": "drv", "path": "D:\\", "enabled": True}]
        self.assertTrue(_is_path_inside_mounts(r"D:\shared\report.pdf", drive_mounts))
        self.assertFalse(_is_path_inside_mounts(r"C:\Windows\win.ini", drive_mounts))

    def test_wal_online_backup_captures_uncheckpointed_wal_and_begin_immediate(self) -> None:
        from docvault.ai_classify import _backup_database, import_results

        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)
        docs = db.query_documents(page_size=10)["items"]
        target_id = docs[0]["id"]

        # Hold a read transaction to block WAL auto-checkpoint, then write new metadata
        hold_reader = db.connect(readonly=True)
        try:
            hold_reader.execute("BEGIN")
            hold_reader.execute("SELECT COUNT(*) FROM documents").fetchone()

            db.update_document_meta(target_id, starred=True, tags=["wal_verified"])
            wal_file = Path(str(self.db_path) + "-wal")
            self.assertTrue(wal_file.exists() and wal_file.stat().st_size > 0)

            iso_backup_dir = self.root / "iso_backups"
            backup_path = _backup_database(db, backup_dir=iso_backup_dir)
            assert backup_path is not None
            self.assertEqual(backup_path.parent, iso_backup_dir)
            self.assertTrue(backup_path.is_file())
        finally:
            hold_reader.close()

        with closing(sqlite3.connect(str(backup_path))) as bconn:
            self.assertEqual([r[0] for r in bconn.execute("PRAGMA quick_check").fetchall()], ["ok"])
            row = bconn.execute("SELECT starred, tags_json FROM documents WHERE id = ?", (target_id,)).fetchone()
            self.assertEqual(row[0], 1)
            self.assertIn("wal_verified", row[1])

        fake_doc = self.docs_dir / "work" / "trace_legacy.doc"
        fake_doc.write_text("<html><body><h1>Trace</h1><p>Atomic transaction test</p></body></html>", encoding="utf-8")
        db.sync_mounts(self.mounts)

        def trace_calls(fn):
            sqls: list[str] = []
            orig_connect = db.connect

            def traced_connect(*args, **kwargs):
                c = orig_connect(*args, **kwargs)
                if not kwargs.get("readonly", False):
                    c.set_trace_callback(sqls.append)
                return c

            with patch.object(db, "connect", side_effect=traced_connect):
                fn()
            return sqls

        s_meta = trace_calls(lambda: db.update_document_meta(target_id, tags=["tx_tag"]))
        self.assertIn("BEGIN IMMEDIATE", s_meta)
        self.assertLess(s_meta.index("BEGIN IMMEDIATE"), next(i for i, s in enumerate(s_meta) if "SELECT * FROM documents" in s))

        s_bf = trace_calls(lambda: db.backfill_legacy_office(force=True))
        self.assertIn("BEGIN IMMEDIATE", s_bf)
        self.assertLess(s_bf.index("BEGIN IMMEDIATE"), next(i for i, s in enumerate(s_bf) if "SELECT * FROM documents" in s))

        res_dir = self.root / "trace_ai_res"
        res_dir.mkdir()
        (res_dir / "batch_001.json").write_text(
            f'[{{"id": {target_id}, "category": "research", "subcategory": "Testing", "tags": ["atomic"], "confidence": 0.9}}]',
            encoding="utf-8",
        )
        s_imp = trace_calls(
            lambda: import_results(db, results_dir=res_dir, backup_dir=self.root / "iso_backups2", overwrite_manual=True)
        )
        self.assertIn("BEGIN IMMEDIATE", s_imp)
        self.assertLess(s_imp.index("BEGIN IMMEDIATE"), next(i for i, s in enumerate(s_imp) if "SELECT * FROM documents" in s))

        with closing(db.connect()) as check:
            check.execute("INSERT INTO documents_fts(documents_fts, rank) VALUES ('integrity-check', 1)")

    def test_status_and_shallow_health_skip_quick_check_and_isfile(self) -> None:
        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        client = TestClient(app, base_url="http://127.0.0.1:8190")

        orig_connect = app.state.db.connect
        sqls: list[str] = []

        def traced_connect(*args, **kwargs):
            c = orig_connect(*args, **kwargs)
            c.set_trace_callback(sqls.append)
            return c

        with (
            patch.object(app.state.db, "connect", side_effect=traced_connect),
            patch("docvault.db.os.path.isfile", side_effect=AssertionError("must not stat files")),
        ):
            r_status = client.get("/api/status")
            self.assertEqual(r_status.status_code, 200)
            st_data = r_status.json()
            self.assertTrue(st_data["ok"])
            self.assertIn("indexer", st_data)
            self.assertTrue(bool(st_data["last_scan_at"]))

            r_shallow = client.get("/api/health?deep=false")
            self.assertEqual(r_shallow.status_code, 200)
            sh_data = r_shallow.json()
            self.assertTrue(sh_data["ok"])
            self.assertFalse(sh_data["db"]["deep"])
            self.assertEqual(sh_data["db"]["documents"], 4)

        self.assertFalse(any("quick_check" in s.lower() for s in sqls))

        r_deep = client.get("/api/health")
        self.assertEqual(r_deep.status_code, 200)
        self.assertEqual(r_deep.json()["db"]["quick_check"], ["ok"])
        self.assertEqual(r_deep.json()["db"]["fts_rows"], 4)

    def test_sync_and_backfill_extract_outside_write_lock(self) -> None:
        from docvault import db as db_mod

        db = DocDatabase(self.db_path)
        fake_doc = self.docs_dir / "work" / "concurrent.doc"
        fake_doc.write_text("<html><body><h1>Concurrent</h1><p>Extracted outside write lock</p></body></html>", encoding="utf-8")
        db.sync_mounts(self.mounts)
        target_id = db.query_documents(q="trigram")["items"][0]["id"]

        orig_extract = db_mod.extract_document
        lock_free_observed: list[bool] = []
        concurrent_write_ok: list[bool] = []

        def spy_extract(path, *, for_preview=False):
            probe_result: list[bool] = []

            def probe():
                acquired = db._write_lock.acquire(blocking=False)
                if acquired:
                    db._write_lock.release()
                probe_result.append(acquired)
                if not concurrent_write_ok:
                    res = db.update_document_meta(target_id, starred=True, tags=["concurrent_ok"])
                    concurrent_write_ok.append(bool(res and res["starred"]))

            t = threading.Thread(target=probe)
            t.start()
            t.join(timeout=5.0)
            lock_free_observed.append(bool(probe_result and probe_result[0]))
            return orig_extract(path, for_preview=for_preview)

        with patch.object(db_mod, "extract_document", side_effect=spy_extract):
            db.sync_mounts(self.mounts, force=True)
            self.assertTrue(lock_free_observed and all(lock_free_observed))
            self.assertEqual(concurrent_write_ok, [True])

            lock_free_observed.clear()
            bf = db.backfill_legacy_office(force=True)
            self.assertEqual(bf["updated"], 1)
            self.assertTrue(lock_free_observed and all(lock_free_observed))

        doc = db.get_document(target_id)
        assert doc is not None
        self.assertTrue(doc["starred"])
        self.assertIn("concurrent_ok", doc["tags"])
        with closing(db.connect()) as check:
            check.execute("INSERT INTO documents_fts(documents_fts, rank) VALUES ('integrity-check', 1)")

    def test_large_search_page_keeps_late_snippets_and_stable_ties(self) -> None:
        db = DocDatabase(self.db_path)
        with closing(db.connect()) as conn:
            conn.executemany(
                "INSERT INTO documents (path, path_key, mount_id, rel_path, filename, ext, fmt_group, content) "
                "VALUES (?, ?, 'sample', ?, 'same.md', '.md', 'text', ?)",
                [(str(i), str(i), str(i), "x" * 50000 + " zz") for i in range(12)],
            )
            conn.commit()
        first = db.query_documents(q="zz", sort="size_desc", page_size=6)
        second = db.query_documents(q="zz", sort="size_desc", page_size=6, page=2)
        self.assertEqual(first["total"], 12)
        docs = first["items"] + second["items"]
        self.assertEqual([doc["id"] for doc in docs], list(range(12, 0, -1)))
        self.assertTrue(all("zz" in doc["snippet"] and len(doc["snippet"]) < 200 for doc in docs))

    def test_mixed_search_like_escape_exact_tag_and_readonly_reads(self) -> None:
        (self.docs_dir / "work" / "percent_test.md").write_text(
            "# Percent Test\n\nTarget SLA reached 100% reliability.\n",
            encoding="utf-8",
        )
        (self.docs_dir / "work" / "underscore_test.md").write_text(
            "# Underscore Test\n\nIdentifier foo_bar follows snake case.\n",
            encoding="utf-8",
        )
        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)

        # 1. Mixed long + short search terms: FTS5 narrows candidates, LIKE filters short term
        mixed = db.query_documents(q="Trigram 回退", sort="relevance")
        self.assertEqual(mixed["total"], 1)
        self.assertEqual(mixed["items"][0]["filename"], "architecture_notes.docx")

        with closing(db.connect(readonly=True)) as conn:
            plan_rows = conn.execute(
                "EXPLAIN QUERY PLAN SELECT d.id FROM documents d "
                "JOIN documents_fts ON documents_fts.rowid = d.id "
                "WHERE documents_fts MATCH ? AND d.content LIKE ? ESCAPE '\\'",
                ('"Trigram"', "%回退%"),
            ).fetchall()
            plan_text = " ".join(str(r["detail"]) for r in plan_rows)
            self.assertIn("documents_fts", plan_text)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 15000)

        # 2. Escaped LIKE wildcards: '%' and '_' match literally
        pct_hit = db.query_documents(q="%")
        self.assertEqual(pct_hit["total"], 1)
        self.assertEqual(pct_hit["items"][0]["filename"], "percent_test.md")

        us_hit = db.query_documents(q="foo_bar")
        self.assertEqual(us_hit["total"], 1)
        self.assertEqual(us_hit["items"][0]["filename"], "underscore_test.md")

        # 3. Exact tag match via json_each avoids substring/wildcard false positives
        items = db.query_documents(page_size=20)["items"]
        db.update_document_meta(items[0]["id"], tags=["sql"])
        db.update_document_meta(items[1]["id"], tags=["sqlite"])
        db.update_document_meta(items[2]["id"], tags=["100%sla"])
        self.assertEqual(db.query_documents(tag="sql")["total"], 1)
        self.assertEqual(db.query_documents(tag="sql")["items"][0]["id"], items[0]["id"])
        self.assertEqual(db.query_documents(tag="%")["total"], 0)
        self.assertEqual(db.query_documents(tag="100%sla")["total"], 1)

        # 4. Read paths exclusively use readonly=True
        ro_flags: list[bool] = []
        orig_connect = db.connect

        def spy_connect(readonly: bool = False):
            ro_flags.append(readonly)
            return orig_connect(readonly=readonly)

        with patch.object(db, "connect", side_effect=spy_connect):
            db.get_overview(self.mounts)
            db.query_documents(q="trigram")
            db.get_document(items[0]["id"])
            db.get_last_scan_at()
        self.assertEqual(ro_flags, [True, True, True, True])

    def test_extractor_hardening_and_gbk_markdown_preview(self) -> None:
        from docvault import extractor as ext_mod

        # 1. PPTX index mode extracts cover slide title
        r_pptx_idx = extract_document(self.docs_dir / "research" / "search_slides.pptx", for_preview=False)
        self.assertEqual(r_pptx_idx.title, "Distributed Search Overview")

        # 2. Legacy Office header sniffing must not read entire file
        fake_doc = self.docs_dir / "work" / "head_only.doc"
        fake_doc.write_bytes(b"NOT_OLE2_CONTENT" * 10)
        fake_xls = self.docs_dir / "work" / "head_only.xls"
        fake_xls.write_bytes(b"NOT_XLS_CONTENT" * 10)
        fake_ppt = self.docs_dir / "work" / "head_only.ppt"
        fake_ppt.write_bytes(b"NOT_PPT_CONTENT" * 10)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("must not read whole file")):
            self.assertEqual(extract_document(fake_doc).extract_status, "metadata_only")
            self.assertEqual(extract_document(fake_xls).extract_status, "metadata_only")
            self.assertEqual(extract_document(fake_ppt).extract_status, "metadata_only")

        # 3. XLSX zip-bomb guard + early-stop across sheets
        with patch.object(ext_mod, "MAX_ZIP_ENTRY_BYTES", 64):
            r_bomb = extract_document(self.docs_dir / "finance" / "q1_budget.xlsx", for_preview=False)
            self.assertIn(r_bomb.extract_status, ("partial", "metadata_only"))
            self.assertIn("safety size limit", r_bomb.extract_note)

        multi_xlsx = self.docs_dir / "finance" / "multi_early_stop.xlsx"
        wb_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheets>"
            '<sheet name="Sheet1" sheetId="1" r:id="rId1" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
            '<sheet name="Sheet2" sheetId="2" r:id="rId2" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
            "</sheets></workbook>"
        )
        rows_xml = "".join(
            f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>Row-{i}-payload-ABCDEFGH</t></is></c></row>'
            for i in range(1, 50)
        )
        sh1_xml = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{rows_xml}</sheetData></worksheet>'
        sh2_xml = '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>SECOND_SHEET_SENTINEL</t></is></c></row></sheetData></worksheet>'
        with zipfile.ZipFile(multi_xlsx, "w") as zf:
            zf.writestr("xl/workbook.xml", wb_xml)
            zf.writestr("xl/worksheets/sheet1.xml", sh1_xml)
            zf.writestr("xl/worksheets/sheet2.xml", sh2_xml)
        r_early = ext_mod._extract_xlsx(multi_xlsx, limit=80, include_structured=False)
        self.assertLessEqual(len(r_early.text), 80)
        self.assertNotIn("SECOND_SHEET_SENTINEL", r_early.text)

        # 4. Bounded reading for text/HTML/CSV + UTF-8 multi-byte boundary trim
        sample_html = self.docs_dir / "work" / "bounded.html"
        sample_html.write_text("<html><title>Bounded Page</title><body><p>Clean body text</p></body></html>", encoding="utf-8")
        sample_csv = self.docs_dir / "work" / "bounded.csv"
        sample_csv.write_text("colA,colB\nalpha,beta\n", encoding="utf-8")
        with patch.object(Path, "read_bytes", side_effect=AssertionError("must not read whole file")):
            self.assertIn("增量同步策略", extract_document(self.docs_dir / "work" / "roadmap.md").text)
            self.assertIn("Clean body text", extract_document(sample_html).text)
            self.assertIn("alpha", extract_document(sample_csv).text)

        utf8_bytes = ("本地文档全文检索索引引擎" * 50).encode("utf-8")
        decoded = ext_mod._decode_bytes(utf8_bytes[:-1], truncated=True)
        self.assertNotIn("\ufffd", decoded)
        self.assertIn("本地文档全文检索", decoded)

        # 5. GB18030 Markdown preview preserves indentation with zero U+FFFD
        gbk_md = self.docs_dir / "work" / "gbk_notes.md"
        md_content = "# 检索架构笔记\n\n支持自动编码探测与代码块缩进。\n\n```python\n    def demo():\n        return 1\n```\n"
        gbk_md.write_bytes(md_content.encode("gb18030"))
        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        client = TestClient(app, base_url="http://127.0.0.1:8190")
        doc_id = app.state.db.query_documents(q="gbk_notes.md")["items"][0]["id"]
        prev = client.get(f"/api/documents/{doc_id}/preview").json()
        self.assertEqual(prev["previewMode"], "markdown")
        self.assertIn("自动编码探测", prev["rawText"])
        self.assertNotIn("\ufffd", prev["rawText"])
        self.assertIn("    def demo():", prev["rawText"])

    def test_ai_bad_confidence_and_atomic_writes_and_concurrent_save_mounts(self) -> None:
        from docvault import ai_classify

        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)
        docs = db.query_documents(page_size=10)["items"]

        res_dir = self.root / "bad_conf_results"
        res_dir.mkdir()
        (res_dir / "batch_001.json").write_text(
            "[\n"
            f'  {{"id": {docs[0]["id"]}, "category": "work", "subcategory": "Valid", "tags": ["ok"], "confidence": 0.91}},\n'
            f'  {{"id": {docs[1]["id"]}, "category": "work", "subcategory": "Bad1", "tags": ["no"], "confidence": "high"}},\n'
            f'  {{"id": {docs[2]["id"]}, "category": "work", "subcategory": "Bad2", "tags": ["no"], "confidence": []}},\n'
            f'  {{"id": {docs[3]["id"]}, "category": "work", "subcategory": "Bad3", "tags": ["no"], "confidence": "nan"}}\n'
            "]\n",
            encoding="utf-8",
        )
        imp = ai_classify.import_results(
            db,
            results_dir=res_dir,
            backup_dir=self.root / "bad_conf_backups",
        )
        self.assertTrue(imp["ok"])
        self.assertEqual(imp["applied"], 1)
        self.assertEqual(imp["invalid_items"], 3)

        work_dir = self.root / "api_cls_work"
        with patch.object(
            ai_classify,
            "_call_openai_compat",
            return_value=[{"id": docs[1]["id"], "category": "research", "subcategory": "Search", "tags": ["atomic"], "confidence": 0.9}],
        ):
            summary = ai_classify.run_api_classify(
                db,
                work_dir=work_dir,
                api_key="demo-test-token",
                batch_size=10,
                concurrency=1,
                auto_import=True,
                backup_dir=self.root / "api_cls_backups",
                mounts=self.mounts,
            )
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["batches_succeeded"], 1)
        self.assertEqual(list((work_dir / "results").glob("*.tmp")), [])
        self.assertTrue((work_dir / "results" / "batch_001.json").is_file())

        def _save_worker(i: int) -> None:
            save_mounts([{**self.mounts[0], "name": f"Mount-{i}"}], self.mounts_path)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_save_worker, i) for i in range(24)]
            for f in futs:
                f.result()
        loaded = load_mounts(self.mounts_path)
        self.assertEqual(len(loaded), 1)
        self.assertTrue(loaded[0]["name"].startswith("Mount-"))
        self.assertEqual(list(self.mounts_path.parent.glob("*.tmp")), [])

    def test_cross_platform_open_document_win_mac_linux(self) -> None:
        from docvault import server as srv_mod

        save_mounts(self.mounts, self.mounts_path)
        app = create_app(db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False)
        app.state.db.sync_mounts(self.mounts)
        client = TestClient(app, base_url="http://127.0.0.1:8190")
        doc = app.state.db.query_documents(q="trigram")["items"][0]
        doc_id = doc["id"]
        target = os.path.normpath(doc["path"])

        # Windows open & reveal
        with (
            patch.object(srv_mod.sys, "platform", "win32"),
            patch.object(srv_mod.os, "startfile", create=True) as mock_start,
            patch.object(srv_mod.subprocess, "Popen") as mock_popen,
        ):
            r1 = client.post(f"/api/documents/{doc_id}/open", headers={"X-DocVault-Request": "1"})
            self.assertEqual(r1.status_code, 200)
            mock_start.assert_called_once_with(target)

            r2 = client.post(f"/api/documents/{doc_id}/open?reveal=true", headers={"X-DocVault-Request": "1"})
            self.assertEqual(r2.status_code, 200)
            mock_popen.assert_called_once_with(["explorer.exe", f"/select,{target}"])

        # macOS open & reveal
        with (
            patch.object(srv_mod.sys, "platform", "darwin"),
            patch.object(srv_mod.subprocess, "Popen") as mock_popen,
        ):
            self.assertEqual(
                client.post(f"/api/documents/{doc_id}/open", headers={"X-DocVault-Request": "1"}).status_code,
                200,
            )
            mock_popen.assert_called_with(["open", target])

            self.assertEqual(
                client.post(f"/api/documents/{doc_id}/open?reveal=true", headers={"X-DocVault-Request": "1"}).status_code,
                200,
            )
            mock_popen.assert_called_with(["open", "-R", target])

        # Linux open & reveal
        with (
            patch.object(srv_mod.sys, "platform", "linux"),
            patch.object(srv_mod.subprocess, "Popen") as mock_popen,
        ):
            self.assertEqual(
                client.post(f"/api/documents/{doc_id}/open", headers={"X-DocVault-Request": "1"}).status_code,
                200,
            )
            mock_popen.assert_called_with(["xdg-open", target])

            self.assertEqual(
                client.post(f"/api/documents/{doc_id}/open?reveal=true", headers={"X-DocVault-Request": "1"}).status_code,
                200,
            )
            mock_popen.assert_called_with(["xdg-open", os.path.dirname(target)])

    def test_cli_mount_search_init_demo_and_lazy_uvicorn(self) -> None:
        from docvault import cli

        # Verify importing docvault.cli in a clean subprocess does not eagerly import uvicorn
        proc = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-c",
                "import sys, docvault.cli; assert 'uvicorn' not in sys.modules",
            ],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        # CLI mount add -> list -> scan -> search -> remove
        cli_db = self.root / "cli_data" / "docvault.db"
        cli_mounts = self.root / "cli_data" / "mounts.json"
        with (
            mock.patch.object(cli, "DATA_DIR", self.root / "cli_data"),
            mock.patch.object(cli, "DB_PATH", cli_db),
            mock.patch.object(cli, "MOUNTS_PATH", cli_mounts),
        ):
            buf_add = io.StringIO()
            with redirect_stdout(buf_add):
                rc = cli.main(["mount", "add", str(self.docs_dir), "--name", "CLI Lib", "--ai-exclude", "--scan"])
            self.assertEqual(rc, 0)
            added = json.loads(buf_add.getvalue().split("}\n{")[0] + "}")
            mount_id = added["mount"]["id"]
            self.assertTrue(added["mount"]["ai_exclude"])

            buf_list = io.StringIO()
            with redirect_stdout(buf_list):
                rc = cli.main(["mount", "list", "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(json.loads(buf_list.getvalue())), 1)

            buf_search = io.StringIO()
            with redirect_stdout(buf_search):
                rc = cli.main(["search", "trigram", "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf_search.getvalue())["total"], 1)

            buf_rm = io.StringIO()
            with redirect_stdout(buf_rm):
                rc = cli.main(["mount", "remove", mount_id])
            self.assertEqual(rc, 0)
            self.assertEqual(load_mounts(cli_mounts), [])

            # init-demo mounts bundled examples/sample-docs and scans cleanly
            buf_demo = io.StringIO()
            with redirect_stdout(buf_demo):
                rc = cli.main(["init-demo"])
            self.assertEqual(rc, 0)
            demo_res = json.loads(buf_demo.getvalue())
            self.assertTrue(demo_res["ok"])
            self.assertGreaterEqual(demo_res["indexed_total"], 4)

    def test_skip_chromium_profile_storage_dirs(self) -> None:
        profile_root = self.docs_dir / "browser_profile" / "Default"
        for rel in (
            "Session Storage/000003.log",
            "Local Storage/000003.log",
            "EdgeCoupons/coupons_data.db/000004.log",
            "shared_proto_db/metadata/000003.log",
            "Extension Rules/000003.log",
        ):
            p = profile_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("leveldb noise", encoding="utf-8")

        db = DocDatabase(self.db_path)
        db.sync_mounts(self.mounts)
        res = db.query_documents(mount_id="main_lib", page_size=50)
        paths = [item["path"].replace("\\", "/") for item in res["items"]]
        self.assertFalse(any("browser_profile" in p for p in paths), f"unexpected noise indexed: {paths}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
