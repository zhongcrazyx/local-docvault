"""Local-only fixtures for PDF indexing and the optional agent interface."""
from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from docvault import cli
from docvault.config import save_mounts
from docvault.db import DocDatabase
from docvault.mcp_server import search_index
from docvault.ocr import LocalOCR, OcrUnavailable
from docvault.search import SearchError


def write_pdf(path: Path, *pages: str) -> None:
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=300)
        if not text:
            continue
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = stream
    with path.open("wb") as out:
        writer.write(out)


class PdfSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.docs = self.root / "library"
        self.docs.mkdir()
        self.mount = {"id": "books", "path": str(self.docs)}
        self.config = self.root / "mounts.json"
        save_mounts([self.mount], self.config)
        self.db = DocDatabase(self.root / "docvault.db")
        self.pdf = self.docs / "guide.pdf"
        write_pdf(self.pdf, "Introduction", "", "Searchable paper", "More PAPER")

    def test_pdf_pages_and_metadata_only_matches(self):
        self.db.sync_mounts([self.mount])
        result = self.db.query_documents(q="paper")["items"][0]
        self.assertEqual(result["matchPages"], [3, 4])
        self.assertEqual(result["snippet"], "Searchable paper")
        self.assertEqual(self.db.query_documents(q="guide")["items"][0]["matchPages"], [])
        self.assertEqual(self.db.query_documents(q="introduction paper")["items"][0]["matchPages"], [1, 3, 4])
        with contextlib.closing(self.db.connect()) as conn:
            conn.execute("UPDATE documents SET content=replace(content, char(12), ' ')")
            conn.commit()
        self.assertEqual(self.db.query_documents(q="pa")["items"][0]["matchPages"], [])

    def test_ocr_reprocesses_only_pdfs_and_only_empty_pages(self):
        (self.docs / "other.txt").write_text("notes")
        self.db.sync_mounts([self.mount])
        ocr = Mock(return_value="发票\f明细")
        stats = self.db.sync_mounts([self.mount], ocr=ocr)
        self.assertEqual((stats["ocr_pages"], stats["skipped"]), (1, 1))
        ocr.assert_called_once()
        self.assertEqual(ocr.call_args.args[:2], (self.pdf, 2))
        self.assertEqual(self.db.query_documents(q="明细")["items"][0]["matchPages"], [2])
        self.assertEqual(self.db.sync_mounts([self.mount])["skipped"], 2)
        self.assertEqual(self.db.query_documents(q="发票")["total"], 1)
        self.db.sync_mounts([self.mount], force=True)
        self.assertEqual(self.db.query_documents(q="发票")["total"], 0)

    def test_truncated_first_page_keeps_its_page_number(self):
        with patch("docvault.extractor.MAX_INDEX_CHARS", 10):
            self.db.sync_mounts([self.mount])
        item = self.db.query_documents(q="intro")["items"][0]
        self.assertEqual(item["matchPages"], [1])
        self.assertEqual(item["extractStatus"], "partial")
        self.assertEqual(self.db.query_documents(q="paper")["total"], 0)

    def test_scan_skips_file_links_outside_mount(self):
        other = self.root / "outside.pdf"
        self.pdf.rename(other)
        try:
            self.pdf.symlink_to(other)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Unprivileged Windows hosts may forbid creating file links.
            # Model just the lstat result there. Linux exercises a real link.
            self.pdf.touch()
            lstat = os.lstat

            def linked(path, *args, **kwargs):
                if Path(path) == self.pdf:
                    return Mock(st_mode=stat.S_IFLNK)
                return lstat(path, *args, **kwargs)

            fake = patch("docvault.db.os.lstat", side_effect=linked)
            fake.start()
            self.addCleanup(fake.stop)
        ocr = Mock()
        self.assertEqual(self.db.sync_mounts([self.mount], ocr=ocr)["scanned"], 0)
        ocr.assert_not_called()

    def test_local_ocr_uses_pipes_and_safely_handles_timeouts(self):
        with patch("docvault.ocr.shutil") as tools, \
             patch("docvault.ocr.subprocess.run") as run:
            tools.which.side_effect = lambda name: name
            run.side_effect = [Mock(stdout=s) for s in (b"eng\n", b"", b"image", b"Invoice")]
            ocr = LocalOCR("eng")
            self.db.sync_mounts([self.mount], ocr=ocr)
            self.assertEqual(self.db.query_documents(q="Invoice")["items"][0]["matchPages"], [2])
            self.assertEqual(run.call_args.kwargs["input"], b"image")
            self.assertLessEqual(run.call_args.kwargs["timeout"], 10)
            run.side_effect = subprocess.TimeoutExpired("pdftoppm", 1)
            stats = self.db.sync_mounts([self.mount], ocr=ocr)
            self.assertEqual(stats["failed_pages"], 1)
            item = self.db.query_documents(q="paper")["items"][0]
            self.assertEqual(item["extractStatus"], "partial")
            self.assertEqual(item["matchPages"], [3, 4])

    def test_missing_ocr_tools_fail_before_scan(self):
        with self.assertRaises(OcrUnavailable):
            LocalOCR("../../other")
        with patch("docvault.ocr.shutil") as tools, \
             patch.object(cli, "DocDatabase") as db, contextlib.redirect_stderr(io.StringIO()):
            tools.which.return_value = None
            self.assertEqual(cli.main(["scan", "--ocr"]), 2)
            db.assert_not_called()

    @unittest.skipUnless(os.environ.get("DOCVAULT_TEST_OCR") == "1", "Needs Poppler, Tesseract and Pillow")
    def test_image_only_pdf_via_local_cli(self):
        from PIL import Image, ImageDraw, ImageFont

        image = Image.new("RGB", (1600, 600), "white")
        font = ImageFont.truetype("DejaVuSans.ttf", 100)
        ImageDraw.Draw(image).text((100, 210), "DOCUMENT SEARCH", font=font, fill="black")
        image.save(self.pdf, format="PDF", resolution=150)
        self.db.sync_mounts([self.mount])
        self.assertEqual(self.db.query_documents(q="document")["total"], 0)
        with patch.object(cli, "DB_PATH", self.db.db_path), patch.object(cli, "MOUNTS_PATH", self.config), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["scan", "--ocr"]), 0)
        self.assertEqual(json.loads(output.getvalue())["scan"]["ocr_pages"], 1)
        result = self.db.query_documents(q="document search")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["matchPages"], [1])

    def test_readonly_search_rechecks_mounts_and_limits_exposure(self):
        sub = self.docs / "restricted"
        sub.mkdir()
        (sub / "secret.txt").write_text("paper")
        self.db.sync_mounts([self.mount])

        def search(limit=1):
            return search_index(self.db.db_path, self.config, "paper", limit)

        self.assertEqual(search()["total"], 2)
        save_mounts([self.mount, {"id": "private", "path": str(sub), "ai_exclude": True}], self.config)
        result = search()
        self.assertEqual(result["total"], 1)
        self.assertEqual(set(result["items"][0]), {"id", "filename", "title", "snippet", "matchPages"})
        self.assertEqual(result["items"][0]["matchPages"], [3, 4])
        for change in ({"id": "other"}, {"path": str(sub), "enabled": False},
                       {"ai_exclude": True}, {"enabled": False}, {"path": str(self.root / "lib")}):
            save_mounts([{**self.mount, **change}], self.config)
            self.assertEqual(search()["total"], 0)
        with self.assertRaises(SearchError):
            search(21)
        self.config.unlink()
        self.assertEqual(search()["total"], 0)
        self.assertFalse(self.config.exists())
        with contextlib.closing(DocDatabase(self.db.db_path, readonly=True).connect()) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM documents")

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "Install the mcp extra to test stdio")
    def test_mcp_stdio_entrypoint(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.db.sync_mounts([self.mount])
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-X", "utf8", "-m", "docvault", "mcp"],
            env={**os.environ, "DOCVAULT_DATA_DIR": str(self.root)},
        )

        async def exercise():
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], ["search"])
                self.assertTrue(tools[0].annotations.readOnlyHint)
                reply = await session.call_tool("search", {"query": "paper"})
                result = json.loads(reply.content[0].text)
                self.assertEqual(result["items"][0]["matchPages"], [3, 4])
                self.assertNotIn(str(self.root), str(result))

        asyncio.run(asyncio.wait_for(exercise(), timeout=30))
