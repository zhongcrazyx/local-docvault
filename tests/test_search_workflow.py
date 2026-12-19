"""Search workflows exercised with an isolated library and no external services."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from docvault import cli
from docvault.config import load_mounts, save_mounts
from docvault.db import DocDatabase
from docvault.server import create_app


class SearchWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db_path = self.root / "data" / "index.db"
        self.mounts_path = self.db_path.with_name("mounts.json")
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.mounts = [{"id": "main", "path": str(self.docs), "name": "Test", "enabled": True}]
        save_mounts(self.mounts, self.mounts_path)
        for name, stamp in (
            ("early", datetime(2024, 2, 28, 23, 59, 59)),
            ("first", datetime(2024, 2, 29)),
            ("last", datetime(2024, 2, 29, 23, 59, 59, 500000)),
            ("late", datetime(2024, 3, 1)),
        ):
            path = self.docs / f"{name}.txt"
            path.write_text("Report 月报", encoding="utf-8")
            os.utime(path, (stamp.timestamp(), stamp.timestamp()))
        self.db = DocDatabase(self.db_path)
        self.db.sync_mounts(self.mounts)
        self.headers = {"X-DocVault-Request": "1"}

    def client(self):
        return TestClient(create_app(
            db_path=self.db_path, mounts_path=self.mounts_path, enable_background=False,
        ), base_url="http://127.0.0.1")

    def test_calendar_day_includes_last_fractional_second(self):
        filters = dict(q="Report 月报", modified_from="2024-02-29", modified_to="2024-02-29")
        with self.client() as client:
            data = client.get("/api/documents", params=filters).json()
        self.assertEqual([item["filename"] for item in data["items"]], ["last.txt", "first.txt"])
        self.assertEqual(self.db.query_documents(modified_to="2024-02-29")["total"], 3)
        self.assertEqual(self.db.query_documents(modified_from="2024-03-01")["total"], 1)

    def test_invalid_dates_are_not_silently_ignored(self):
        with self.client() as client:
            for filters in ({"modified_from": "2023-02-29"}, {"modified_to": "20240301"},
                            {"modified_from": "2024-03-01", "modified_to": "2024-02-29"}):
                self.assertEqual(client.get("/api/documents", params=filters).status_code, 422)

    def test_query_limits_apply_to_saved_and_live_searches(self):
        with self.client() as client:
            for query in ("abc\x00def", "x" * 1025, " ".join(str(i) for i in range(65))):
                self.assertEqual(client.get("/api/documents", params={"q": query}).status_code, 422)
                res = client.post("/api/searches", headers=self.headers,
                                  json={"name": "test", "filters": {"q": query}})
                self.assertEqual(res.status_code, 422)
            self.assertEqual(client.get("/api/documents", params={"page": 2**64}).status_code, 422)
            self.assertEqual(client.get("/api/documents", params={"q": "月报 " * 70}).json()["total"], 4)

    def test_cli_date_pagination_and_validation(self):
        out = io.StringIO()
        with patch.object(cli, "DB_PATH", self.db_path), redirect_stdout(out):
            rc = cli.main(["search", "月报", "--modified-from", "2024-02-29", "--modified-to",
                           "2024-02-29", "--limit", "1", "--page", "2", "--json"])
            self.assertEqual(rc, 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["items"][0]["filename"], "first.txt")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["search", "--modified-from", "not-a-date"]), 2)

    def test_saved_search_survives_restart_and_uses_live_results(self):
        payload = {"name": "  Reports  ", "filters": {"q": "月报", "mount_id": "main",
                   "modified_from": "2024-02-29", "sort": "mtime_desc"}}
        with self.client() as client:
            self.assertEqual(client.post("/api/searches", json=payload).status_code, 403)
            res = client.post("/api/searches", json=payload, headers=self.headers)
            self.assertEqual(res.status_code, 201)
            self.assertEqual(client.post("/api/searches", json=payload, headers=self.headers).status_code, 409)
            self.assertEqual(res.json()["name"], "Reports")
        new_doc = self.docs / "new.txt"
        new_doc.write_text("月报", encoding="utf-8")
        stamp = datetime(2024, 3, 2).timestamp()
        os.utime(new_doc, (stamp, stamp))
        self.db.sync_mounts(self.mounts)
        with self.client() as client:
            saved, = client.get("/api/searches").json()["items"]
            self.assertEqual(saved, res.json())
            hits = client.get("/api/documents", params=saved["filters"]).json()
            self.assertEqual(hits["total"], 4)
            target = f"/api/searches/{saved['id']}"
            self.assertEqual(client.delete(target).status_code, 403)
            self.assertEqual(client.delete(target, headers=self.headers).status_code, 200)
            self.assertEqual(client.delete(target, headers=self.headers).status_code, 404)
            self.assertEqual(client.get("/api/searches").json()["items"], [])
            self.assertEqual(client.get("/api/documents").json()["total"], 5)

    def test_bad_presets_never_persist(self):
        with self.client() as client:
            for name, filters in ((" ", {}), ("x" * 81, {}), ("one", {"modified_to": "bad"}),
                                  ("two", {"page": 5}), ("three", {"sort": "unknown"})):
                r = client.post("/api/searches", json={"name": name, "filters": filters}, headers=self.headers)
                self.assertEqual(r.status_code, 422)
            self.assertEqual(client.get("/api/searches").json()["items"], [])

    def test_damaged_mount_config_is_not_overwritten(self):
        self.mounts_path.write_bytes(b"[incomplete")
        with patch.object(cli, "DB_PATH", self.db_path), patch.object(cli, "MOUNTS_PATH", self.mounts_path), \
                redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertNotEqual(cli.main(["init-demo"]), 0)
        self.assertEqual(self.mounts_path.read_bytes(), b"[incomplete")

    def test_demo_id_collision_does_not_replace_an_unrelated_mount(self):
        save_mounts([{**self.mounts[0], "id": "demo_samples"}], self.mounts_path)
        with patch.object(cli, "DB_PATH", self.db_path), patch.object(cli, "MOUNTS_PATH", self.mounts_path), \
                redirect_stdout(io.StringIO()):
            for _ in range(2):
                self.assertEqual(cli.main(["init-demo"]), 0)
        mounts = load_mounts(self.mounts_path)
        self.assertEqual(len(mounts), 2)
        self.assertEqual(len({item["id"] for item in mounts}), 2)
        self.assertEqual(mounts[0]["path"], str(self.docs))
