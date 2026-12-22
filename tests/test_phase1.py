import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from dec.api import create_app
from dec.core.config import Settings
from dec.core.security import (
    Forbidden,
    NotFound,
    create_user,
    password_hash,
    reset_password,
    validate_password,
)
from dec.ingestion import parse
from dec.integrations.azure_devops import AzureRepos
from dec.models import RepositoryRequest
from dec.repositories.store import DDL
from dec.services.rebate import large_query, seed, workbook
from dec.workflows import analyze_mapping, generate_tests, review_sql


class PhaseOne(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(database=str(self.root / "app.db"), inline_worker=False)
        self.app = create_app(self.settings)
        self.s = self.app.state.service
        self.db = self.s.db
        self.user = create_user(self.db, "owner", "test12", self.settings)
        self.p = self.s.create_project(self.user, "../../unsafe")
        self.base = "/api/projects/" + self.p
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.auth = {"Authorization": "Bearer " + self.login("test12").json()["token"]}
        self.client.headers.update(self.auth)

    def login(self, pw):
        return self.client.post("/api/login", json={"username": "owner", "password": pw})

    def test_checkout_layout(self):
        from dec.repositories.store import Store
        from dec.services.service import Service
        from dec.worker.__main__ import main

        self.assertTrue(callable(main))
        service = Service(Store("data/dataspec.db"), Settings())
        self.assertEqual(service.root, Path("workspaces").absolute())
        self.assertEqual(self.client.get("/static/workspace.js").status_code, 200)
        self.assertEqual(self.client.get("/workspaces/").status_code, 404)

    def test_policy_reset_and_legacy(self):
        for invalid in ["short", "abcdef", "123456", "a1" + "x" * 19]:
            with self.assertRaises(ValueError):
                validate_password(invalid, self.settings)
        validate_password("a1" + "x" * 18, self.settings)
        with self.assertRaises(ValueError):
            validate_password("abc123", replace(self.settings, password_strong=True))
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET password=? WHERE id=?", (password_hash("legacy" * 6), self.user)
            )
        self.assertEqual(self.login("legacy" * 6).status_code, 200)
        reset_password(self.db, "owner", "new123", self.settings)
        self.assertEqual(self.client.get("/api/me").status_code, 401)
        self.assertEqual(self.login("new123").status_code, 200)
        self.assertEqual(
            self.db.one("SELECT role FROM members WHERE user_id=?", (self.user,))["role"], "owner"
        )

    def test_api_password(self):
        self.assertEqual(
            self.client.put("/api/password", json={"current": "test12", "password": "bad"}).status_code,
            422,
        )
        response = self.client.put("/api/password", json={"current": "test12", "password": "example2"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.login("example2").status_code, 200)
        self.assertEqual(self.login("test12").status_code, 401)
        invalid = self.client.post("/api/login", json={"password": "a" * 140})
        self.assertNotIn("a" * 140, invalid.text)

    def test_workspace_upload_and_archive(self):
        p = self.client.post("/api/projects", json={"name": "../../unsafe"}).json()["id"]
        self.assertNotEqual(p, self.p)
        self.assertTrue((self.root / "workspaces" / p / "documents").is_dir())
        r = self.client.post(
            self.base + "/documents",
            files={"file": ("code.py", b"raise RuntimeError('never run')")},
            data={"category": "PySpark Script"},
        )
        self.assertEqual(r.status_code, 201)
        d = r.json()["id"]
        url = self.base + "/documents/" + d
        self.assertIn("RuntimeError", self.client.get(url).text)
        self.assertEqual(self.client.get(url.replace(self.p, p)).status_code, 404)
        self.assertEqual(self.client.post(url + "/reprocess").status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(self.s.documents(self.user, self.p))
        self.assertEqual(
            self.db.one("SELECT original FROM artifacts WHERE document_id=?", (d,))["original"],
            b"raise RuntimeError('never run')",
        )
        with self.assertRaises(ValueError):
            self.s.ingest(self.user, p, "../bad.txt", b"x")
        with self.assertRaises(ValueError):
            self.s.ingest(self.user, p, "bad.exe", b"x")

    def test_folder_versions(self):
        directory = Path(self.client.get(self.base + "/folder").json()["path"])
        file = directory / "a.sql"
        file.write_text("select 1")
        (directory / "other.bin").write_bytes(b"x")
        (directory / "broken.xlsx").write_bytes(b"broken")

        def scan():
            return {x["filename"]: x for x in self.client.post(self.base + "/scan").json()}

        first = scan()
        self.assertEqual(first["broken.xlsx"]["status"], "failed")
        self.assertEqual(first["other.bin"]["status"], "skipped")
        self.assertTrue(scan()["a.sql"]["duplicate"])
        file.write_text("select 2")
        self.assertEqual(scan()["a.sql"]["revision"], "2")
        docs = self.s.documents(self.user, self.p)
        self.assertEqual(len(docs), 3)
        self.assertTrue(all(d["source"] == "WORKSPACE_FOLDER" for d in docs))
        with self.assertRaises(ValueError):
            self.s.submit(self.user, self.p, "analysis", [first["broken.xlsx"]["id"]])
        with self.assertRaises(Forbidden):
            self.s.scan("stranger", self.p)

    def test_mapping(self):
        doc = parse("m.xlsx", workbook(2), self.settings)[2]
        self.assertTrue(analyze_mapping(doc)["business_keys"])
        tests = generate_tests(doc)
        self.assertTrue(any("UPPER(" in x["sql"] for x in tests["test_cases"]))
        self.assertTrue(tests["warnings"])
        bad = parse(
            "m.csv",
            b"source_table,source_column,target_table,target_column\n\na,,t,id\na,c,t,id",
            self.settings,
        )[2]
        self.assertEqual(bad["mapping"][0]["row"], 3)
        self.assertTrue(any("Missing" in i["issue"] for i in analyze_mapping(bad)["issues"]))
        self.assertTrue(any("Multiple" in i["issue"] for i in analyze_mapping(bad)["issues"]))

    def test_large_sql(self):
        sql = large_query()
        self.assertGreater(len(sql.splitlines()), 1500)
        r = review_sql(sql)
        self.assertFalse(r["warnings"])
        self.assertEqual(r["findings"][0]["line"], 2)
        self.assertEqual(r["findings"][0]["section"], "tier_0")
        self.assertIn("bronze.rebates", r["sections"][1]["dependencies"])
        self.assertTrue(review_sql("select from")["warnings"])
        self.assertFalse(review_sql("-- SELECT *\nSELECT 'SELECT *'")["findings"])

    def test_rules_and_schema(self):
        doc = parse("m.xlsx", workbook(2), self.settings)[2]
        r = review_sql(
            "SELECT * FROM bronze.rebates s JOIN gold.settlements t ON s.rebate_id=t.rebate_id WHERE lower(region)='east'",
            options={"schema": doc["mapping"], "disabled_rules": ["projection"]},
        )
        self.assertTrue({"types", "function", "pushdown"} <= set(r["counts"]))
        self.assertNotIn("projection", r["counts"])
        self.assertNotIn("secret123", str(review_sql("SELECT * FROM a -- password=secret123")))

    def test_seed_and_batch(self):
        p = seed(self.s, "owner")
        self.assertEqual(seed(self.s, "owner"), p)
        docs = self.s.documents(self.user, p)
        self.assertEqual(len(docs), 11)
        ids = [d["id"] for d in docs if d["kind"] == "sql"]
        with self.assertRaises(NotFound):
            self.s.submit(self.user, self.p, "sql_review", ids)
        j = self.s.submit(self.user, p, "sql_review", ids)
        self.assertTrue(self.s.work_once())
        report = self.s.report(self.user, p, j)
        self.assertEqual(len(report["result"]["reviews"]), 2)
        self.assertEqual(report["status"], "pending")

    def test_azure(self):
        settings = replace(
            self.settings, azure_pat="fake-test-value", azure_scope=self.p + "/org/team/repo"
        )
        body = RepositoryRequest(sample=False, organization="org", project="team", repository="repo")

        def handler(req):
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.host, "dev.azure.com")
            self.assertNotIn(settings.azure_pat, str(req.url))
            if "path" in req.url.params:
                self.assertEqual(req.url.params["versionDescriptor.versionType"], "commit")
                return httpx.Response(200, content=b"SELECT 42")
            page = "continuationToken" in req.url.params
            return httpx.Response(
                200,
                headers={} if page else {"x-ms-continuationtoken": "next"},
                json={"value": [{"path": "/b.sql" if page else "/a.sql", "commitId": "b" * 40}]},
            )

        connector = AzureRepos(settings, httpx.MockTransport(handler))
        self.assertEqual(len(connector.run(self.s, self.user, self.p, body, True)), 2)
        self.assertFalse(self.s.documents(self.user, self.p))
        connector.run(self.s, self.user, self.p, body, False)
        docs = self.s.documents(self.user, self.p)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[0]["repository"]["commit"], "b" * 40)
        self.assertNotIn(settings.azure_pat, str(docs))
        self.assertEqual(
            len(
                self.client.post(self.base + "/azure?probe=false", json={"path": "/rebates.sql"}).json()
            ),
            1,
        )
        for code in (401, 403, 404, 500):
            adapter = AzureRepos(
                settings, httpx.MockTransport(lambda req, status=code: httpx.Response(status))
            )
            with self.assertRaises(ValueError):
                adapter.run(self.s, self.user, self.p, body, True)

        def timeout(req):
            raise httpx.ReadTimeout("fake-test-value")

        with self.assertRaisesRegex(ValueError, "network"):
            AzureRepos(settings, httpx.MockTransport(timeout)).run(self.s, self.user, self.p, body, True)

    def test_legacy_migration(self):
        path = self.root / "old.db"
        raw = sqlite3.connect(path)
        raw.executescript("\n".join(line for line in DDL.splitlines() if "artifacts" not in line))
        raw.execute("INSERT INTO users VALUES('u','owner',?)", (password_hash("legacy1"),))
        raw.execute("INSERT INTO projects VALUES('p','legacy',1)")
        raw.execute("INSERT INTO members VALUES('p','u','owner')")
        raw.execute(
            """INSERT INTO documents VALUES('d','p','old.txt','h','1','document','{"pages":[{"text":"kept"}]}',1)"""
        )
        raw.execute(
            "INSERT INTO jobs(id,project_id,author,kind,payload,state,created) VALUES('j','p','u','analysis','{}','completed',1)"
        )
        raw.execute("INSERT INTO reports VALUES('j','p','u','analysis','{}','pending','',NULL,1,NULL)")
        raw.commit()
        raw.close()
        app = create_app(replace(self.settings, database=str(path)))
        self.assertTrue(list((self.root / "backups").glob("legacy-*.db")))
        with TestClient(app) as client:
            token = client.post("/api/login", json={"username": "owner", "password": "legacy1"}).json()[
                "token"
            ]
            client.headers.update({"Authorization": "Bearer " + token})
            self.assertIn("LEGACY", client.get("/api/projects/p/documents").text)
            self.assertIn("kept", client.get("/api/projects/p/documents/d").text)
            self.assertEqual(client.get("/api/projects/p/reports/j").json()["status"], "pending")
