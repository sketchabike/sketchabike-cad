# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Browser-test harness for the web page (PRD section 7, "Web").

Every test in this folder is marked `web` and is left out of the default run. Run them with:

    SABCAD_ENGINE_DIR=/path/to/engine/files \\
        uv run --extra dev pytest -m web tests/e2e_web

`site` builds the page with tools/build_web.py into a temporary folder and serves it on
127.0.0.1, sending the large files gzip-encoded from their .gz siblings, as the container in
deploy/ does. With SABCAD_WEB_URL set, the tests use that URL instead (a deployed copy).
`page` runs each test once per required browser, Chromium and Firefox (FR-33). A test can
run in WebKit instead, which is best effort (section 7): it is skipped, with the reason, where
WebKit cannot run (not installed, or missing system libraries). Any browser dialog fails the
test, because there must be no trust prompt (FR-26), and so does any console error that the
test did not expect. That includes an error no handler caught: the page shows it as "Internal
error" and takes it from the browser, so the browser reports no page error, but the page logs
it to the console (web/app.js, `uncaught`).

The browsers run headless, except for tests marked `webgl` (the 3D view, FR-29) in Firefox.
Headless Firefox finds no WebGL driver on a host without EGL ("Exhausted GL driver options"),
while in a window on an X display it draws with Mesa's software renderer. Those tests
therefore run Firefox in a window on a private Xvfb display, so they need Xvfb. Headless
Chromium draws WebGL with SwiftShader.
"""

import functools
import http.server
import importlib.util
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect, sync_playwright

from sabcad.cli import design_from_text
from sabcad.design_io import FORMAT_VERSION
from sabcad.numbers import numbers_text
from sabcad.params import defaults
from sabcad.validate import Problem, check

REPO = Path(__file__).resolve().parents[2]
ENGINE_ENV = "SABCAD_ENGINE_DIR"
URL_ENV = "SABCAD_WEB_URL"
BROWSERS = ("chromium", "firefox")
BEST_EFFORT = ("webkit",)  # section 7: skipped where it cannot run
READY_TIMEOUT_MS = 120_000
SHOTS = REPO / "tmp" / "test-output" / "web"
# Browsers ask for /favicon.ico on their own; the site has none.
ALWAYS_ALLOWED = (re.compile(r"/favicon\.ico$"),)
DOWNLOADS = ("#download-pdf", "#download-stl", "#download-cutlist", "#save-json")
BRIDGE = "**/py/sabcad_web/bridge.py"
STL_TIMEOUT_MS = 120_000
XVFB_SCREEN = "1920x1080x24"


def wait_ready(page) -> None:
    """Wait until the engine is ready: `[data-engine="ready"]`, at most 120 s. If the engine
    fails instead, fail at once with the page's failure detail."""
    page.wait_for_selector('[data-engine="ready"], [data-engine="failed"]', state="attached",
                           timeout=READY_TIMEOUT_MS)
    if page.locator("body").get_attribute("data-engine") == "failed":
        pytest.fail(f"the engine failed to load: {page.locator('#engine-error').text_content()}")


def screenshot(page, name: str, full_page: bool = False) -> Path:
    """Save a screenshot for a visual check, as tmp/test-output/web/<name>-<browser>.png: the
    viewport, or with `full_page` the whole page."""
    path = SHOTS / f"{name}-{page.context.browser.browser_type.name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=path, full_page=full_page)
    return path


# --- what the core shows ------------------------------------------------------------------

def core_text(values: dict) -> str:
    """The core's numbers text for these values: the numbers, or the problems (FR-28)."""
    return numbers_text(*check(values))


def core_type_problem(values: dict) -> str:
    """The core's problem text for values that are not all numbers, judged as the command line
    judges a design file (FR-13, FR-27)."""
    _, _, problems = design_from_text(
        json.dumps({"format_version": FORMAT_VERSION, "values": values}))
    return numbers_text(None, [Problem((), m) for m in problems])


# --- driving the page ---------------------------------------------------------------------

def field(page, label: str):
    return page.get_by_label(label, exact=True)


def retype(field, text: str) -> None:
    """Select the field's text and type over it key by key, as a person would."""
    field.click()
    field.press("ControlOrMeta+a")
    if text:
        field.press_sequentially(text)
    else:
        field.press("Backspace")


def wait_text(page, selector: str, text: str, timeout: float = 30_000) -> None:
    """Wait until the element's text is exactly `text`, line breaks included."""
    try:
        page.wait_for_function("([s, t]) => document.querySelector(s)?.textContent === t",
                               arg=[selector, text], timeout=timeout)
    except PlaywrightTimeout:
        assert page.locator(selector).text_content() == text, f"{selector} after {timeout} ms"


def open_ready(page, site) -> None:
    page.goto(site)
    wait_ready(page)
    wait_text(page, "#numbers", core_text(defaults()))


def expect_downloads(page, enabled: bool) -> None:
    for selector in DOWNLOADS:
        button = page.locator(selector)
        expect(button).to_be_enabled() if enabled else expect(button).to_be_disabled()


def download(page, button: str):
    """Click a top-bar button and return the download it starts."""
    with page.expect_download(timeout=STL_TIMEOUT_MS) as started:
        page.get_by_role("button", name=button, exact=True).click()
    return started.value


# The frame's state, which a file request must leave as it was (FR-30, FR-32): the four
# buttons' disabled states, the frame's own problems (null while hidden) and the greying.
FRAME = """() => ({
  disabled: ['download-pdf', 'download-stl', 'save-json', 'load-json'].map(
    (id) => document.getElementById(id).disabled),
  problems: document.getElementById('problems').hidden
    ? null : document.getElementById('problems').textContent,
  stale: document.getElementById('drawing').classList.contains('stale'),
})"""

# For `serve_bridge`: two faults, for a request that mentions "boom" (it raises: `call`
# answers with the traceback) or "crash" (it aborts the engine itself).
FILE_FAULTS = """    if "boom" in json.dumps(req):
        raise RuntimeError("a fault planted by the test")
    if "crash" in json.dumps(req):
        import os as _os
        _os.abort()
"""


# Counts the requests the page sends to the worker, by op, into window.__ops (a test init
# script).
COUNT_OPS_SCRIPT = """
window.__ops = [];
const post = Worker.prototype.postMessage;
Worker.prototype.postMessage = function (message, ...rest) {
  window.__ops.push(message && message.op);
  return post.call(this, message, ...rest);
};
"""


def slow(seconds: float) -> str:
    """For `serve_bridge`: the bridge function waits `seconds` first."""
    return f"    import time as _t\n    _t.sleep({seconds})\n"


def serve_bridge(page, insert: str, functions: tuple[str, ...] = ("_update",)) -> None:
    """Serve the bridge with `insert` (Python lines) run first in each of `functions` (a test
    double at the network level, not a page hook)."""
    heads = [f"def {name}(req, out):\n" for name in functions]

    def handle(route):
        response = route.fetch()
        text = response.text()
        missing = [head for head in heads if head not in text]
        if missing:
            route.fulfill(status=500, body=f"test: the bridge has no {missing} to change")
            return
        for head in heads:
            text = text.replace(head, head + insert, 1)
        headers = {k: v for k, v in response.headers.items()
                   if k.lower() not in ("last-modified", "etag", "content-length")}
        headers["cache-control"] = "no-store"  # never served again once the route is gone
        route.fulfill(status=response.status, headers=headers, body=text)

    page.route(BRIDGE, handle)


def accepts(header: str | None, coding: str) -> bool:
    """Whether an Accept-Encoding header accepts `coding`, by name or by "*", with a q-value
    above 0 (RFC 9110, section 12.5.3). A q-value that is not a number counts as 1, as the
    container's Caddy reads it."""
    weights = {}
    for item in (header or "").split(","):
        name, *parameters = [part.strip() for part in item.split(";")]
        weight = 1.0
        for parameter in parameters:
            key, _, value = parameter.partition("=")
            if key.strip().lower() == "q":
                try:
                    weight = float(value)
                except ValueError:
                    pass
        if name:
            weights[name.lower()] = weight
    return weights.get(coding, weights.get("*", 0.0)) > 0


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Static files with the MIME types the page needs, served as the container in deploy/
    serves them (FR-34): a file with a .gz sibling goes out as that sibling, gzip-encoded,
    to a browser that accepts gzip (see `accepts`)."""

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".js": "text/javascript",
        ".mjs": "text/javascript",
    }

    def send_head(self):
        path = Path(self.translate_path(self.path))
        gz = path.with_name(f"{path.name}.gz")
        if not accepts(self.headers.get("Accept-Encoding"), "gzip") or not gz.is_file():
            return super().send_head()
        body = open(gz, "rb")
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(gz.stat().st_size))
        self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        return body


def _build():
    spec = importlib.util.spec_from_file_location("build_web", REPO / "tools" / "build_web.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build


@pytest.fixture(scope="session")
def site(tmp_path_factory):
    """The base URL of the page, ending in "/"."""
    url = os.environ.get(URL_ENV)
    if url:
        yield url.rstrip("/") + "/"
        return
    engine = os.environ.get(ENGINE_ENV)
    if not engine:
        pytest.skip(f"set {ENGINE_ENV} to the folder holding the pinned engine files")
    out = _build()(tmp_path_factory.mktemp("web") / "dist", engine_dir=Path(engine))
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_Handler, directory=str(out)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _start_xvfb() -> tuple[subprocess.Popen, str]:
    """Start Xvfb on a free display; return the process and the display (":N")."""
    read, write = os.pipe()
    try:
        xvfb = subprocess.Popen(
            ["Xvfb", "-displayfd", str(write), "-screen", "0", XVFB_SCREEN, "-nolisten", "tcp"],
            pass_fds=(write,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        os.close(read)
        pytest.fail("the 3D tests need Xvfb to give Firefox WebGL (see this file's docstring)")
    finally:
        os.close(write)
    with os.fdopen(read) as pipe:
        number = pipe.readline().strip()
    if not number:
        xvfb.kill()
        xvfb.wait()
        pytest.fail("Xvfb did not report a display number")
    return xvfb, f":{number}"


@pytest.fixture(scope="session")
def browsers():
    """Launch each browser once per session, on first use: `get(name)` headless, or
    `get(name, webgl=True)` able to draw WebGL (see this file's docstring)."""
    with sync_playwright() as pw:
        launched = {}
        xvfb = []

        def get(name, webgl=False):
            windowed = webgl and name == "firefox"
            if (name, windowed) not in launched:
                options = {}
                if windowed:
                    if not xvfb:
                        xvfb.append(_start_xvfb())
                    options = {"headless": False, "env": {**os.environ, "DISPLAY": xvfb[0][1]}}
                launched[name, windowed] = getattr(pw, name).launch(**options)
            return launched[name, windowed]

        try:
            yield get
        finally:
            for browser in launched.values():
                browser.close()
            for process, _ in xvfb:
                process.terminate()
                process.wait(10)


class Console:
    """Console errors seen in a test. A test that provokes an error on purpose (a failed
    engine load) allows it with `allow(pattern)`, matched against the error's text and URL."""

    def __init__(self):
        self.errors = []
        self.allowed = list(ALWAYS_ALLOWED)

    def allow(self, pattern: str) -> None:
        self.allowed.append(re.compile(pattern))

    def record(self, text: str, url: str) -> None:
        self.errors.append((text, url))

    def unexpected(self) -> list:
        return [(t, u) for t, u in self.errors
                if not any(p.search(t) or p.search(u) for p in self.allowed)]


@pytest.fixture
def console():
    return Console()


@pytest.fixture
def context_options():
    """Options for the test's browser context (Playwright's `new_context`); a test can
    parametrize them, for example to set a time zone."""
    return {}


def _launch_problem(error: PlaywrightError) -> str:
    """The first line of Playwright's reason for not launching a browser."""
    lines = [line.strip(" ║╔╗╚╝═") for line in
             str(error).removeprefix("BrowserType.launch:").splitlines()]
    return next((line for line in lines if line), str(error))


@pytest.fixture(params=BROWSERS)
def page(request, browsers, console, context_options):
    """A fresh page (its own context, so an empty cache) in each required browser. A test may
    name a best-effort browser instead, `@pytest.mark.parametrize("page", ["webkit"],
    indirect=True)`; it is skipped, with the reason, where that browser cannot launch."""
    webgl = request.node.get_closest_marker("webgl") is not None
    try:
        browser = browsers(request.param, webgl=webgl)
    except PlaywrightError as error:
        if request.param not in BEST_EFFORT:
            raise
        pytest.skip(f"{request.param} cannot run here (best effort): {_launch_problem(error)}")
    context = browser.new_context(**context_options)
    dialogs = []
    context.on("console", lambda m: m.type == "error" and console.record(
        m.text, (m.location or {}).get("url", "")))
    page = context.new_page()
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    page.on("pageerror", lambda e: console.record(f"uncaught: {e}", page.url))
    yield page
    context.close()
    assert dialogs == [], f"a browser dialog appeared (FR-26: no trust prompt): {dialogs}"
    assert console.unexpected() == [], f"console errors: {console.unexpected()}"
