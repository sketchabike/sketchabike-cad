# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Take the README's screenshots of the web page (PRD FR-25) into docs/img/.

Usage: python tools/readme_shots.py [--url URL] [--out docs/img]

The page is the one at --url, else at $SABCAD_WEB_URL, else a local build served from
127.0.0.1 with the engine files named by $SABCAD_ENGINE_DIR (as tests/e2e_web does). With none
of the three the script stops and says so; no address is written into this file. Chromium, a
fixed 1280 x 800 viewport, with the beta banner closed so the images show the tool only. Any
console error or page error stops the script.

The five images (`SHOTS`): the side view, the Chainstays tab, the Seat stays tab with the
butted seat stay warning, the 3D view, and page 1 of the PDF the page's PDF button downloads,
rendered by Poppler.
"""

import argparse
import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SHOTS = ("web-side.png", "web-chainstays.png", "web-seatstays-warning.png", "web-3d.png",
         "web-pdf-page-1.png")
VIEWPORT = {"width": 1280, "height": 800}
LOAD_MS = 120_000
PDF_WIDTH_PX = 1600
NO_SOURCE = ("readme_shots: no page to photograph. Pass --url, or set SABCAD_WEB_URL, or set "
             "SABCAD_ENGINE_DIR to the folder holding the pinned engine files to build and "
             "serve the page locally.")


class PageError(RuntimeError):
    """The page logged an error while it was being photographed."""


def _settle(page) -> None:
    """The drawing has stopped working, and the layout has had a moment to paint."""
    page.wait_for_function(
        "document.getElementById('drawing').getAttribute('aria-busy') === 'false'")
    page.wait_for_timeout(1500)


def _take(page, out: Path, tmp: Path) -> list[Path]:
    page.wait_for_selector('[data-engine="ready"]', state="attached", timeout=LOAD_MS)
    page.wait_for_function("document.getElementById('numbers').textContent.includes('Stack')")
    page.get_by_role("button", name="Dismiss beta notice").click()
    _settle(page)
    page.screenshot(path=out / "web-side.png")

    with page.expect_download(timeout=LOAD_MS) as started:
        page.get_by_role("button", name="PDF", exact=True).click()
    pdf = tmp / "default.pdf"
    started.value.save_as(pdf)
    subprocess.run(
        ["pdftoppm", "-f", "1", "-l", "1", "-scale-to-x", str(PDF_WIDTH_PX), "-scale-to-y", "-1",
         "-png", "-singlefile", str(pdf), str(out / "web-pdf-page-1")],
        check=True, capture_output=True)

    page.get_by_role("tab", name="3D").click()
    page.wait_for_selector("#view-3d canvas", state="visible", timeout=LOAD_MS)
    page.wait_for_selector("#model-spinner", state="hidden", timeout=LOAD_MS)
    page.wait_for_function(
        "document.getElementById('view-3d').getAttribute('aria-busy') === 'false'")
    page.wait_for_timeout(2000)
    page.screenshot(path=out / "web-3d.png")

    page.get_by_role("tab", name="Chainstays").click()
    _settle(page)
    page.screenshot(path=out / "web-chainstays.png")

    page.get_by_role("tab", name="Seat stays").click()
    page.get_by_label("Seat stay top", exact=True).select_option(label="Butted")
    overlap = page.get_by_label("Seat stay overlap (mm)", exact=True)
    overlap.click()
    overlap.press("ControlOrMeta+a")
    overlap.press_sequentially("12")
    page.wait_for_function(
        "document.getElementById('warnings').textContent.includes('by only 12')")
    _settle(page)
    page.screenshot(path=out / "web-seatstays-warning.png")
    return [out / name for name in SHOTS]


def main(url: str, out: Path) -> list[Path]:
    """Photograph the page at `url` into `out`; return the five files, in `SHOTS` order."""
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    (ROOT / "tmp").mkdir(exist_ok=True)
    errors: list[str] = []
    with sync_playwright() as pw, tempfile.TemporaryDirectory(dir=ROOT / "tmp") as tmp:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport=VIEWPORT, accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda m: m.type == "error" and errors.append(m.text))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            files = _take(page, out, Path(tmp))
        finally:
            browser.close()
    errors = [e for e in errors if "/favicon.ico" not in e]
    if errors:
        raise PageError("the page logged errors: " + "; ".join(errors))
    return files


def _serve_local(engine_dir: Path, workdir: Path):
    """Build the page into `workdir` and serve it; return the server and its URL."""
    sys.path.insert(0, str(ROOT / "tests" / "e2e_web"))
    from conftest import _Handler  # the harness's server: .gz siblings sent gzip-encoded

    from tools.build_web import build

    site = build(workdir / "dist", engine_dir=engine_dir)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_Handler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default=os.environ.get("SABCAD_WEB_URL"))
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "img")
    args = parser.parse_args(argv)
    engine = os.environ.get("SABCAD_ENGINE_DIR")
    if not args.url and not engine:
        print(NO_SOURCE, file=sys.stderr)
        return 2
    (ROOT / "tmp").mkdir(exist_ok=True)
    server = None
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as workdir:
        try:
            url = args.url
            if not url:
                server, url = _serve_local(Path(engine), Path(workdir))
            for path in main(url, args.out):
                print(path)
        finally:
            if server:
                server.shutdown()
                server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(cli())
