"""Optional local Chromium end-to-end test. Run only with Playwright installed."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

from dec.core.config import Settings
from dec.core.security import create_user
from dec.repositories.store import Store
from dec.services.service import Service


def main():
    with tempfile.TemporaryDirectory() as tmp:
        database = str(Path(tmp) / "ui.db")
        env = dict(
            os.environ,
            DEC_DATABASE=database,
            DEC_INLINE_WORKER="1",
            DEC_API_URL="http://127.0.0.1:8765",
            DEC_MCP_ENABLED="1",
            DEC_ALLOW_REMOTE_DOCUMENTS="0",
            DEC_LOCAL_MODEL="",
            DEC_WORKSPACE_ROOT=str(Path(tmp) / "workspaces"),
        )
        db = Store(database)
        db.initialize()
        svc = Service(db, Settings(database=database))
        owner = create_user(db, "browser_user", "browser-pass-123")
        p = svc.create_project(owner, "Retail migration QA")
        svc.ingest(owner, p, "mapping_v1.csv", Path("samples/mapping_v1.csv").read_bytes())
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "dec.api:app", "--host", "127.0.0.1", "--port", "8765"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(60):
                try:
                    if httpx.get("http://127.0.0.1:8765/api/health", trust_env=False).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Server startup failed")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True, executable_path=os.getenv("DEC_CHROMIUM_PATH")
                )
                page = browser.new_page(viewport={"width": 1400, "height": 900})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto("http://127.0.0.1:8765/")
                page.locator("#login input[name=username]").fill("browser_user")
                page.locator("#login input[name=password]").fill("browser-pass-123")
                page.get_by_role("button", name="Sign in", exact=True).click()
                page.get_by_text("Engineering capabilities", exact=True).wait_for()
                page.screenshot(path=str(Path(tmp) / "overview.png"))
                page.locator('[data-view="governance"]').click()
                page.get_by_role("button", name="Run synthetic evaluation").click()
                page.get_by_text("rag.precision_at_1", exact=True).first.wait_for()
                page.locator('[data-view="connections"]').click()
                page.get_by_role("button", name="Test MCP connection").click()
                page.get_by_text("analyze_cte_dependencies", exact=True).wait_for()
                assert not page.locator('option[value="agent"]').count()

                page.locator('[data-view="ingestion"]').click()
                page.locator("#files").set_input_files(
                    ["samples/customer_transform.sql", "samples/migration_spec.md"]
                )
                page.locator("#upload button").click()
                page.locator("#outcomes .parsed").nth(1).wait_for()
                page.locator('[data-view="sql_review"]').click()
                page.locator("#sql_review select[name=first] option").first.wait_for(state="attached")
                page.locator("#sql_review select[name=first]").select_option(index=0)
                page.locator("#sql_review select[name=mode]").select_option("ai")
                page.locator("#sql_review form button").click()
                page.locator("#report-list button").first.click()
                page.get_by_text("deterministic fallback / disabled", exact=True).wait_for()
                page.locator("#jobs-list .graph-trace summary").first.click()
                page.locator("#jobs-list .graph-trace").first.get_by_text(
                    "LLM calls 0", exact=False
                ).wait_for()
                page.locator("#report-detail .pair").first.wait_for(state="attached")
                page.locator("#report-detail summary").first.click()
                page.locator("#report-detail .pair").first.wait_for()
                page.locator('[data-view="tests"]').click()
                page.locator("#tests select[name=first]").select_option(index=1)
                page.get_by_role("button", name="Generate draft report").click()
                page.get_by_text("Draft job queued.", exact=False).wait_for()
                for _ in range(15):
                    time.sleep(0.4)
                    page.get_by_role("button", name="Refresh", exact=True).click()
                    time.sleep(0.1)
                    if page.locator("#report-list button").count() >= 2:
                        break
                page.locator("#report-list button").first.click()
                page.get_by_text("Generated", exact=False).first.wait_for()
                page.get_by_role("button", name="Knowledge Assistant", exact=True).click()
                page.locator("textarea[name=question]").fill("What is the customer_id mapping?")
                page.get_by_role("button", name="Search & answer").click()
                page.get_by_text("Answer · extractive", exact=True).wait_for()
                if errors:
                    raise RuntimeError(str(errors))
                page.set_viewport_size({"width": 390, "height": 844})
                page.get_by_role("button", name="Overview", exact=True).click()
                assert page.locator("body").evaluate("e=>e.scrollWidth") <= 391, "Mobile page overflows"
                page.locator('[data-view="change-password"]').click()
                form = page.locator("#password-form")
                form.locator("[name=current]").fill("browser-pass-123")
                form.locator("[name=password]").fill("updated-pass-456")
                form.locator("[name=confirm]").fill("mismatch")
                form.locator("button").click()
                page.get_by_text("New passwords do not match.").wait_for()
                form.locator("[name=confirm]").fill("updated-pass-456")
                form.locator("button").click()
                page.get_by_text("Password changed. Sign in with your new password.").wait_for()
                page.locator("#login input[name=username]").fill("browser_user")
                page.locator("#login input[name=password]").fill("updated-pass-456")
                page.locator("#login button").click()
                page.get_by_text("Engineering capabilities", exact=True).wait_for()
                assert not errors, errors
                browser.close()
            print(
                "Browser smoke passed: login, navigation, queued report, report open, evidence search, mobile width."
            )
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
