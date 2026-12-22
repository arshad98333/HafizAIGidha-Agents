"""Browser tests of the web UI: the real API serving the built UI, driven with Playwright.

    cd apps/web && npm ci && npm run build && cd ../..
    uv run playwright install chromium      # once (CI does this); or GHIDHA_E2E_CHROME=/path/to/chrome
    uv run pytest tests/e2e

Skipped when the UI is not built or no browser is available.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "apps/web/dist/index.html"
ADMIN = "arshad@arshadify.online"

playwright_sync = pytest.importorskip("playwright.sync_api")
if not DIST.is_file():
    pytest.skip("web UI not built (cd apps/web && npm ci && npm run build)", allow_module_level=True)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _serve(extra_env: dict[str, str]) -> Iterator[str]:
    port = _free_port()
    env = {
        **os.environ,
        "GHIDHA_ENV": "local",
        "GHIDHA_USE_FAKES": "true",
        "GHIDHA_AUTH_DISABLED": "false",
        "GHIDHA_ADMIN_EMAILS": ADMIN,
        "GHIDHA_EXACT_CACHE_ENABLED": "false",
        "GHIDHA_CORPUS_DIR": str(ROOT / "corpus"),
        "GHIDHA_WEB_DIST_DIR": str(ROOT / "apps/web/dist"),
        # the shipped defaults, whatever the calling shell exports (the eval runners raise them)
        "GHIDHA_TOKEN_LIMIT_DAILY": "250000",
        "GHIDHA_TOKEN_LIMIT_MONTHLY": "5000000",
        **extra_env,
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "ghidha_api.main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("API did not start")
    try:
        yield base
    finally:
        proc.terminate()
        proc.wait(10)


@pytest.fixture(scope="session")
def server() -> Iterator[str]:
    yield from _serve({})


@pytest.fixture(scope="session")
def entra_server() -> Iterator[str]:
    """Sign-in configured for an Entra tenant (the popup itself is Microsoft's, not tested here)."""
    yield from _serve(
        {
            "GHIDHA_ENTRA_SPA_CLIENT_ID": "11111111-2222-3333-4444-555555555555",
            "GHIDHA_ENTRA_AUTHORITY": "https://arshadify.ciamlogin.com/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/v2.0",
        }
    )


@pytest.fixture(scope="session")
def work_server() -> Iterator[str]:
    """A workforce tenant: work accounts only, so no self sign-up."""
    yield from _serve(
        {
            "GHIDHA_ENTRA_SPA_CLIENT_ID": "11111111-2222-3333-4444-555555555555",
            "GHIDHA_ENTRA_AUTHORITY": "https://login.microsoftonline.com/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/v2.0",
        }
    )


@pytest.fixture(scope="session")
def limited_server() -> Iterator[str]:
    """A one-token daily allowance: the first answer runs, the next is refused."""
    yield from _serve({"GHIDHA_TOKEN_LIMIT_DAILY": "1"})


@pytest.fixture(scope="module")  # not session: sync Playwright holds an event loop that would
def browser():  # break every asyncio test that runs after the browser tests
    chrome = os.environ.get("GHIDHA_E2E_CHROME") or (
        "/usr/bin/google-chrome" if Path("/usr/bin/google-chrome").exists() else None
    )
    with playwright_sync.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=chrome) if chrome else p.chromium.launch()
        except Exception as exc:  # no browser installed
            pytest.skip(f"no browser for e2e tests: {exc}")
        yield b
        b.close()


@pytest.fixture
def new_page(browser):
    """A fresh browser profile per call (its own cookies), English, light theme."""
    contexts = []

    def _make(lang: str = "en", width: int = 1440):
        ctx = browser.new_context(viewport={"width": width, "height": 900})
        ctx.add_init_script(
            f"localStorage.setItem('ghidha.lang','{lang}');localStorage.setItem('ghidha.theme','light')"
        )
        contexts.append(ctx)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        return page

    yield _make
    for ctx in contexts:
        ctx.close()


def sign_in(page, base: str, email: str = ADMIN) -> None:
    page.goto(f"{base}/app/")
    page.fill("#dev-email", email)
    page.get_by_role("button", name="Continue").click()
