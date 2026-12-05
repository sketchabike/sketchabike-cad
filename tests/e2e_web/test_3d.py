# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The 3D tab (PRD FR-29), and the STL cache it shares with the STL download (FR-28, FR-30).

The tests open the 3D tab and type as a person would. The page counts the stl requests it
sends to the engine in `window.__stlRequests`, its one test hook for this. A test init script
(TIMELINE, not part of the page) records when the page sends each request and gets each
reply, and when the shown update or the shown 3D model changes. Some tests serve a changed
copy of the bridge through Playwright's routing (a test double at the network level) to slow
a request down or to raise inside it.

The tests that draw the model are marked `webgl`: in Firefox they run on a private Xvfb display
(see conftest). What the view drew is read back from a screenshot of its canvas.
"""

import base64
from pathlib import Path

import pytest
from conftest import (FILE_FAULTS, FRAME, STL_TIMEOUT_MS, core_text, download, field, open_ready,
                      retype, screenshot, serve_bridge, slow, wait_text)
from playwright.sync_api import expect

from sabcad.params import defaults
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.web

SEAT_ANGLE = "Seat tube angle (deg)"
HEAD_ANGLE = "Head tube angle (deg)"
DESIGN_NAME = "Design name"
VIEW = "#view-3d"
SPINNER = "#model-spinner"
MODEL_TIMEOUT_MS = 30_000  # the STL takes well under a second, slowed by at most 3 s here
STL_DELAY_S = 0.4  # FR-29: the STL is asked for this long after the last valid update

# Records, in order, with times from performance.now() in ms: each request the page sends to
# the engine ({at, sent: op, id}), each reply it gets ({at, reply: id, superseded}), and each
# change of the update shown in the drawing or of the model shown in the 3D view ({at, update,
# stl}). A test init script, not part of the page.
TIMELINE = """
window.__timeline = [];
const log = (entry) => window.__timeline.push({at: performance.now(), ...entry});
const watched = new WeakSet();
const post = Worker.prototype.postMessage;
Worker.prototype.postMessage = function (message, ...rest) {
  if (!watched.has(this)) {
    watched.add(this);
    this.addEventListener('message', (event) => {
      if (event.data && event.data.type === 'reply') {
        log({reply: event.data.reply.id, superseded: Boolean(event.data.reply.superseded)});
      }
    });
  }
  log({sent: message && message.op, id: message && message.id});
  return post.call(this, message, ...rest);
};
new MutationObserver(() => {
  const update = document.getElementById('drawing')?.dataset.updateId ?? null;
  const stl = document.getElementById('view-3d')?.dataset.stlId ?? null;
  const last = window.__timeline.findLast((e) => 'update' in e);
  if (!last || last.update !== update || last.stl !== stl) log({update, stl});
}).observe(document, {subtree: true, attributes: true,
                      attributeFilter: ['data-update-id', 'data-stl-id']});
"""

# What the 3D view drew: a PNG of its canvas, decoded in the page. Pixels that differ from the
# background (the commonest colour) are the model's: their count and their bounding box
# [left, top, right, bottom]. Interior pixels are model pixels whose eight neighbours are all
# model pixels, so not the edges, where antialiasing blends the model into the background:
# their count, and their count per grey level (16 levels), which shows the shading.
DRAWN = """async (png) => {
  const image = new Image();
  image.src = `data:image/png;base64,${png}`;
  await image.decode();
  const canvas = document.createElement('canvas');
  [canvas.width, canvas.height] = [image.width, image.height];
  const context = canvas.getContext('2d');
  context.drawImage(image, 0, 0);
  const {data, width, height} = context.getImageData(0, 0, image.width, image.height);
  const colours = new Map();
  for (let i = 0; i < data.length; i += 4) {
    const key = (data[i] << 16) | (data[i + 1] << 8) | data[i + 2];
    colours.set(key, (colours.get(key) ?? 0) + 1);
  }
  const common = [...colours].reduce((a, b) => (b[1] > a[1] ? b : a))[0];
  const background = [common >> 16, (common >> 8) & 255, common & 255];
  const model = new Uint8Array(width * height);
  const box = [width, height, -1, -1];
  let count = 0;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = 4 * (y * width + x);
      const off = Math.abs(data[i] - background[0]) + Math.abs(data[i + 1] - background[1])
        + Math.abs(data[i + 2] - background[2]);
      if (off <= 24) continue;
      model[y * width + x] = 1;
      count += 1;
      box[0] = Math.min(box[0], x);
      box[1] = Math.min(box[1], y);
      box[2] = Math.max(box[2], x);
      box[3] = Math.max(box[3], y);
    }
  }
  const levels = new Array(16).fill(0);
  let interior = 0;
  for (let y = 1; y < height - 1; y++) {
    for (let x = 1; x < width - 1; x++) {
      let all = true;
      for (let dy = -1; dy <= 1 && all; dy++) {
        for (let dx = -1; dx <= 1 && all; dx++) all = model[(y + dy) * width + x + dx] === 1;
      }
      if (!all) continue;
      const i = 4 * (y * width + x);
      interior += 1;
      levels[Math.floor((data[i] + data[i + 1] + data[i + 2]) / 48)] += 1;
    }
  }
  return {width, height, count, box, interior, levels};
}"""

# A browser without WebGL: every WebGL context is refused. window.__webgl2Asked counts the
# times the page asked for a WebGL 2 context. A test init script.
NO_WEBGL = """window.__webgl2Asked = 0;
const getContext = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
  if (kind === 'webgl2') window.__webgl2Asked += 1;
  return /webgl/.test(kind) ? null : getContext.call(this, kind, ...rest);
};"""
NO_WEBGL2_TEXT = ("The 3D view needs WebGL 2, which this browser does not provide. "
                  "The drawings and downloads still work.")

# Lose ("lose") or restore ("restore") the 3D view's WebGL context through the
# WEBGL_lose_context extension, and settle once the browser has said so and two frames have
# passed. The extension is kept from before the loss: a lost context gives no extensions.
CONTEXT = """(step) => new Promise((resolve) => {
  const canvas = document.querySelector('#view-3d canvas');
  window.__loseContext ??= canvas.getContext('webgl2').getExtension('WEBGL_lose_context');
  const event = step === 'lose' ? 'webglcontextlost' : 'webglcontextrestored';
  canvas.addEventListener(event, () => requestAnimationFrame(() => requestAnimationFrame(resolve)),
                          {once: true});
  if (step === 'lose') window.__loseContext.loseContext();
  else window.__loseContext.restoreContext();
})"""


# --- driving and reading the page ---------------------------------------------------------

def open_3d(page) -> None:
    page.get_by_role("tab", name="3D").click()


def stl_requests(page) -> int:
    return page.evaluate("window.__stlRequests")


def wait_stl_requests(page, count: int) -> None:
    page.wait_for_function("(n) => window.__stlRequests === n", arg=count)


def update_id(page):
    return page.locator("#drawing").get_attribute("data-update-id")


def stl_id(page):
    return page.locator(VIEW).get_attribute("data-stl-id")


def wait_model(page) -> None:
    """Wait until the 3D view shows the model of the update the drawing shows, and the spinner
    has gone."""
    page.wait_for_function("""() => {
      const shown = document.getElementById('view-3d').dataset.stlId;
      return shown !== undefined && shown === document.getElementById('drawing').dataset.updateId;
    }""", timeout=MODEL_TIMEOUT_MS)
    expect(page.locator(SPINNER)).to_be_hidden()


def drawn(page) -> dict:
    """What the 3D view drew (DRAWN), on screen, less a 2 px edge, where the view's rounded
    border shows."""
    box = page.locator(f"{VIEW} canvas").bounding_box()
    png = page.screenshot(clip={"x": box["x"] + 2, "y": box["y"] + 2,
                                "width": box["width"] - 4, "height": box["height"] - 4})
    return page.evaluate(DRAWN, base64.b64encode(png).decode("ascii"))


def timeline(page) -> list[dict]:
    return page.evaluate("window.__timeline")


# --- the model ----------------------------------------------------------------------------

@pytest.mark.webgl
def test_3d_shows_model(page, site):
    """FR-29: the 3D tab shows the frame's STL, drawn with three.js. A spinner shows while the
    STL is made (the bridge's stl slowed by 1 s) and goes once the model is drawn. The mesh has
    more than 1000 triangles (`data-triangles`) and is the shown update's (`data-stl-id`);
    opening the tab sent the one stl request. The camera frames the model: all of it is in
    view and it fills more than half the view's width or height. It is lit: inside its edges,
    at least three grey levels each cover 2 % of it (an unlit model is one flat grey there).
    Dragging turns it (orbit controls); Reset view frames it again exactly as at first. Zoomed out as
    far as the wheel goes, it is small but still drawn."""
    serve_bridge(page, slow(1.0), functions=("_stl",))
    open_ready(page, site)
    assert stl_requests(page) == 0
    open_3d(page)
    expect(page.locator(SPINNER)).to_be_visible()
    wait_model(page)
    canvas = page.locator(f"{VIEW} canvas")
    expect(canvas).to_be_visible()
    assert int(page.locator(VIEW).get_attribute("data-triangles")) > 1000
    assert stl_requests(page) == 1
    first = drawn(page)
    left, top, right, bottom = first["box"]
    assert first["count"] > 0.02 * first["width"] * first["height"], first
    assert left > 0 and top > 0, first
    assert right < first["width"] - 1 and bottom < first["height"] - 1, first
    assert right - left > first["width"] / 2 or bottom - top > first["height"] / 2, first
    assert first["interior"] > first["count"] / 4, first
    assert sum(n > 0.02 * first["interior"] for n in first["levels"]) >= 3, first
    screenshot(page, "3d-view")
    box = canvas.bounding_box()
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(*middle)
    page.mouse.down()
    page.mouse.move(middle[0] + 150, middle[1] + 40, steps=10)
    page.mouse.up()
    turned = drawn(page)
    assert turned != first
    page.get_by_role("button", name="Reset view").click()
    assert drawn(page) == first
    page.mouse.move(*middle)
    for _ in range(20):  # each step far beyond what the controls allow, so fully zoomed out
        page.mouse.wheel(0, 2000)
    far = drawn(page)
    assert 0 < far["count"] < first["count"] / 10, far  # small, and not cut off


@pytest.mark.webgl
def test_3d_updates_after_typing(page, site):
    """FR-29: with the 3D tab open, a new Seat tube angle re-renders the model shortly after
    typing stops: the stl request goes 400 ms after the update for 74.50 is shown, not
    before, and the 3D view then shows that update's model (`data-stl-id`). Then, as for the
    drawings (FR-28), invalid input (Head tube angle 95) leaves the last model shown, greyed,
    and asks for no STL."""
    page.add_init_script(TIMELINE)
    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    before = stl_id(page)
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    wait_model(page)
    after = stl_id(page)
    assert after != before
    events = timeline(page)
    shown = next(e["at"] for e in events if e.get("update") == after)
    asked = [e["at"] for e in events if e.get("sent") == "stl"]
    assert len(asked) == stl_requests(page) >= 2
    assert STL_DELAY_S - 0.01 <= (asked[-1] - shown) / 1000 < STL_DELAY_S + 2, events
    retype(field(page, HEAD_ANGLE), "95")
    wait_text(page, "#problems", core_text({**defaults(), "seat_angle": 74.5, "head_angle": 95.0}))
    expect(page.locator(f"{VIEW} canvas")).to_have_css("opacity", "0.3")
    page.wait_for_timeout(1000)
    assert stl_id(page) == after
    assert stl_requests(page) == len(asked)


@pytest.mark.webgl
def test_reset_view_button(page, site):
    """FR-28: on the 3D tab the view-reset button reads "Reset view" with the tooltip "Show
    the whole drawing", and a click after the model is turned frames it exactly as at first."""
    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    button = page.get_by_role("button", name="Reset view")
    expect(button).to_have_text("Reset view")
    expect(button).to_have_attribute("title", "Show the whole drawing")
    first = drawn(page)
    box = page.locator(f"{VIEW} canvas").bounding_box()
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(*middle)
    page.mouse.down()
    page.mouse.move(middle[0] + 150, middle[1] + 40, steps=10)
    page.mouse.up()
    assert drawn(page) != first
    button.click()
    assert drawn(page) == first


@pytest.mark.webgl
def test_no_stl_when_tab_closed(page, site):
    """FR-29: no STL is made while the 3D tab is closed and no STL download waits. Typing on
    the Side, Chainstays and Seat stays tabs sends no stl request (`window.__stlRequests`), even well after the
    400 ms delay. Opening the 3D tab sends one; after closing it, typing sends none again."""
    open_ready(page, site)
    for tab, typed, value in (("Side", "74.50", 74.5), ("Chainstays", "74.00", 74.0),
                              ("Seat stays", "74.25", 74.25)):
        page.get_by_role("tab", name=tab).click()
        retype(field(page, SEAT_ANGLE), typed)
        wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": value}))
    page.wait_for_timeout(1500)
    assert stl_requests(page) == 0
    open_3d(page)
    wait_model(page)
    assert stl_requests(page) == 1
    page.get_by_role("tab", name="Side").click()
    retype(field(page, SEAT_ANGLE), "73.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 73.5}))
    page.wait_for_timeout(1500)
    assert stl_requests(page) == 1


@pytest.mark.webgl
def test_stale_stl_dropped(page, site):
    """FR-28, FR-29: the newest values win in the 3D view. With the 3D tab open, three values
    are typed fast: the STL of the first (the bridge's stl slowed by 2 s) comes back after the
    other two were typed, and is not shown. The 3D view only ever shows the model of the update
    the drawing shows, and it ends with the last update's."""
    serve_bridge(page, slow(2.0), functions=("_stl",))
    page.add_init_script(TIMELINE)
    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    retype(field(page, SEAT_ANGLE), "73.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 73.5}))
    first = update_id(page)
    wait_stl_requests(page, 2)  # the STL of 73.50 is being made
    retype(field(page, SEAT_ANGLE), "74.00")
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    wait_model(page)
    assert stl_id(page) == update_id(page) != first
    events = timeline(page)
    second = [e["id"] for e in events if e.get("sent") == "stl"][1]
    assert any(e.get("reply") == second and not e["superseded"] for e in events), \
        "the STL of 73.50 came back"
    changes = [e for e in events if "stl" in e]
    shown = [b for a, b in zip([{"stl": None}] + changes, changes) if b["stl"] != a["stl"]]
    assert all(e["stl"] == e["update"] for e in shown), shown
    assert first not in [e["stl"] for e in shown]


@pytest.mark.webgl
def test_superseded_stl_answered_by_newest(page, site):
    """FR-28, FR-30: an stl request that the worker drops for a newer one (superseded) is
    answered with the newer one's STL, never with an error. While a PDF is made (the bridge's
    pdf slowed by 3 s), the 3D tab is opened, so its stl request waits; Seat tube angle 74.50
    is typed and STL clicked at once, and the download's request replaces the 3D view's. No
    error shows; the download is the STL of 74.50 (a second STL download, from the cache, is
    the same file); and the 3D view ends with the model of the update shown."""
    serve_bridge(page, slow(3.0), functions=("_pdf",))
    page.add_init_script(TIMELINE)
    open_ready(page, site)
    files = []
    page.on("download", lambda d: files.append(d))
    page.get_by_role("button", name="PDF", exact=True).click()
    open_3d(page)
    wait_stl_requests(page, 1)
    retype(field(page, SEAT_ANGLE), "74.50")
    with page.expect_download(predicate=lambda d: d.suggested_filename.endswith(".stl"),
                              timeout=STL_TIMEOUT_MS) as got:
        page.get_by_role("button", name="STL", exact=True).click()
    stl = Path(got.value.path())
    check_stl(stl)
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    wait_model(page)
    events = timeline(page)
    first = next(e["id"] for e in events if e.get("sent") == "stl")
    assert any(e.get("reply") == first and e["superseded"] for e in events), events
    expect(page.locator("#internal-error")).to_be_hidden()
    expect(page.locator("#file-problems")).to_be_hidden()
    requests = stl_requests(page)
    assert Path(download(page, "STL").path()).read_bytes() == stl.read_bytes()
    assert stl_requests(page) == requests
    assert [d.suggested_filename for d in files if d.suggested_filename.endswith(".pdf")]


@pytest.mark.webgl
def test_download_shares_3d_stl(page, site):
    """FR-30, FR-29: one STL serves both the 3D view and the download. STL clicked while the
    3D view's STL is being made (the bridge's stl slowed by 2 s) sends no second request: the
    download is that STL, and the view shows it."""
    serve_bridge(page, slow(2.0), functions=("_stl",))
    open_ready(page, site)
    open_3d(page)
    wait_stl_requests(page, 1)
    expect(page.locator(SPINNER)).to_be_visible()
    got = download(page, "STL")
    check_stl(Path(got.path()))
    wait_model(page)
    assert stl_requests(page) == 1


@pytest.mark.webgl
def test_3d_redrawn_after_context_restored(page, site):
    """FR-29: a lost WebGL context is drawn again when the browser restores it. The context is
    lost and then restored through WEBGL_lose_context: once restored, the view shows the model
    exactly as before."""
    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    first = drawn(page)
    page.evaluate(CONTEXT, "lose")
    page.evaluate(CONTEXT, "restore")
    assert drawn(page) == first


# --- without WebGL 2, and errors (FR-29, FR-32) ---------------------------------------------

def test_3d_without_webgl2(page, site):
    """FR-29: in a browser without WebGL 2 (every WebGL context refused), the 3D pane says so
    in one plain line, with no "Internal error", and the view asks for no STL, even after
    typing with the tab open or opening the tab again; the browser is asked only once. The
    drawings and the STL download still work."""
    page.add_init_script(NO_WEBGL)
    open_ready(page, site)
    open_3d(page)
    message = page.locator("#model-message")
    expect(message).to_be_visible()
    expect(message).to_have_text(NO_WEBGL2_TEXT)
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    page.get_by_role("tab", name="Side").click()
    open_3d(page)
    page.wait_for_timeout(1500)
    assert stl_requests(page) == 0
    assert page.evaluate("window.__webgl2Asked") == 1
    expect(page.locator("#internal-error")).to_be_hidden()
    expect(page.locator(SPINNER)).to_be_hidden()
    expect(page.locator(f"{VIEW} canvas")).to_have_count(0)
    screenshot(page, "3d-no-webgl2")
    check_stl(Path(download(page, "STL").path()))
    assert stl_requests(page) == 1
    expect(page.locator("#internal-error")).to_be_hidden()


@pytest.mark.webgl
def test_3d_load_retried(page, site, console):
    """FR-32, FR-29: if three.js fails to load (model.js aborted once), "Internal error" says so
    and no STL is asked for; opening the 3D tab again loads it and shows the model."""
    console.allow(r"model\.js")  # the browser reports the failed fetch
    fetched = []

    def abort_once(route):
        fetched.append(route.request.url)
        if len(fetched) == 1:
            route.abort()
        else:
            route.continue_()

    page.route("**/model.js", abort_once)
    open_ready(page, site)
    open_3d(page)
    error = page.locator("#internal-error")
    expect(error).to_be_visible()
    error.get_by_text("Details").click()
    expect(page.locator("#internal-error-detail")).to_contain_text("model.js")
    page.wait_for_timeout(1000)
    assert stl_requests(page) == 0
    page.get_by_role("tab", name="Side").click()
    open_3d(page)
    wait_model(page)
    assert len(fetched) == 2
    assert stl_requests(page) == 1


# The bridge's stl, for a request that mentions "garbled", answers with an ASCII STL that
# holds no facets (for `serve_bridge`). It is longer than a binary STL's 84-byte header, so
# it is read as text, and comes out empty.
GARBLED_STL = """    if "garbled" in json.dumps(req):
        text = "solid garbled\\n" + "not a facet\\n" * 20 + "endsolid garbled\\n"
        (out / "garbled.stl").write_text(text, encoding="ascii")
        return {"ok": True, "file": "garbled.stl"}
"""


@pytest.mark.webgl
@pytest.mark.parametrize("fault, cause", [
    ("boom", "RuntimeError: a fault planted by the test"),
    ("garbled", "no triangles"),
], ids=["stl-traceback", "unreadable-stl"])
def test_3d_errors_shown(page, site, fault, cause):
    """FR-32, FR-29: a model that cannot be made or read says why. A traceback from the
    bridge's stl, or an STL with no triangles in it, shows "Internal error" with the cause
    under Details, and leaves the frame's state as it was (FR-30). The spinner goes, and the
    view does not keep asking for the STL."""
    serve_bridge(page, FILE_FAULTS + GARBLED_STL, functions=("_stl",))
    open_ready(page, site)
    update = update_id(page)
    field(page, DESIGN_NAME).fill(fault)
    expect(page.locator("#drawing")).not_to_have_attribute("data-update-id", update)
    before = page.evaluate(FRAME)
    open_3d(page)
    error = page.locator("#internal-error")
    expect(error).to_be_visible(timeout=MODEL_TIMEOUT_MS)
    error.get_by_text("Details").click()
    expect(page.locator("#internal-error-detail")).to_contain_text(cause)
    expect(page.locator(SPINNER)).to_be_hidden()
    assert page.evaluate(FRAME) == before
    assert before["disabled"] == [False, False, False, False]
    assert stl_id(page) is None
    page.wait_for_timeout(1500)
    assert stl_requests(page) == 1
    screenshot(page, f"3d-error-{fault}")
