# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The guide, the footer, the phone layout and WebKit (PRD FR-33, section 7).

The tests click the page's own buttons, as a person would. The guide's "Show me" buttons are
checked by what they show on the page; the footer's versions against the site's own
`version.json`, and its links against the list FR-33 gives. The phone layout is measured at
390 × 844 and saved as screenshots for a check by eye. WebKit is best effort (section 7):
its smoke test is skipped, with the reason, where WebKit cannot run.
"""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

import pdf_tools
from conftest import REPO, download, field, open_ready, screenshot
from playwright.sync_api import expect

from sabcad.drawing.sheet import make_pdf
from sabcad.params import defaults
from sabcad.validate import check

pytestmark = pytest.mark.web

# FR-33: the guide's steps, in order, and the ids of what each one's "Show me" highlights.
STEPS = [
    ("Layout and name", ["group-layout"]),
    ("Geometry", ["group-geometry"]),
    ("Front end", ["group-front-end"]),
    ("Rear triangle and Tubes", ["group-rear-triangle", "group-tubes"]),
    ("Check the numbers and drawing", ["views", "numbers"]),
    ("Download and print the PDF", ["download-pdf"]),
]
HIGHLIGHT_MS = 3000
PYTHONSCAD = "https://github.com/pythonscad/pythonscad"
RELEASE = json.loads((REPO / "web" / "engine.lock.json").read_text())["release"]
# FR-33: the footer's links, by name: the repository, the license, the source of the engine
# served at its release tag (FR-34), and the miter-template generator of PRD section 2.
LINKS = {
    "Source": "https://github.com/sketchabike/sketchabike-cad",
    "License: GPL-2.0-or-later":
        "https://github.com/sketchabike/sketchabike-cad/blob/main/LICENSE",
    "PythonSCAD source (GPL-2.0)": f"{PYTHONSCAD}/tree/{RELEASE}",
    "Miter templates": "https://miter.sketchabike.com/",
}
SHORT_SHA = 12
PHONE = {"viewport": {"width": 390, "height": 844}}
NARROW = {"viewport": {"width": 900, "height": 700}}  # a narrow desktop window
FOCUS_IN_GUIDE = "() => document.getElementById('guide').contains(document.activeElement)"

HIGHLIGHTED = "() => [...document.querySelectorAll('.highlight')].map((e) => e.id)"
# Records how long #download-pdf keeps .highlight, in ms, into window.__highlightMs.
TIME_HIGHLIGHT = """() => {
  const target = document.getElementById('download-pdf');
  let since = null;
  new MutationObserver(() => {
    const on = target.classList.contains('highlight');
    if (on && since === null) since = performance.now();
    if (!on && since !== null) window.__highlightMs = performance.now() - since;
  }).observe(target, {attributes: true, attributeFilter: ['class']});
}"""


def guide_steps(page):
    return page.locator("#guide .step")


def open_guide(page):
    page.get_by_role("button", name="? Guide", exact=True).click()
    guide = page.locator("#guide")
    expect(guide).to_be_visible()
    expect(guide_steps(page)).to_have_count(len(STEPS))
    return guide


def show_me(page, number: int) -> None:
    """Click "Show me" in step `number` (from 1)."""
    guide_steps(page).nth(number - 1).get_by_role("button", name="Show me").click()


def box(page, selector: str) -> dict:
    return page.locator(selector).bounding_box()


def overlap(a: dict, b: dict) -> bool:
    return (a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
            and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"])


# --- the guide ----------------------------------------------------------------------------

def test_guide_show_me_highlights(page, site):
    """FR-33: the "?" guide has the six steps from the first input to a printed PDF, in
    order. With the guide open, the drawing and the numbers still fit across their pane.
    Each step's "Show me" opens the group it describes (every group is closed first) or
    focuses the button, and highlights it, and only it, for 3 s; the target is visible and in
    view, beside the guide. The guide closes again."""
    open_ready(page, site)
    for summary in page.locator("#inputs details.group:not(#group-tapers, #group-curves) > summary").all():
        summary.click()
    expect(page.locator("#inputs details[open]")).to_have_count(0)
    guide = open_guide(page)
    expect(page.get_by_role("button", name="? Guide")).to_have_attribute("aria-expanded", "true")
    assert [h.strip() for h in guide_steps(page).locator("h3").all_text_contents()] == [
        title for title, _ in STEPS]
    widths = page.evaluate(
        "() => ['drawing', 'numbers'].map((id) => [id, document.getElementById(id).scrollWidth,"
        " document.getElementById(id).clientWidth])")
    assert all(scroll <= client for _, scroll, client in widths), f"cut off: {widths}"
    screenshot(page, "guide-open")
    page.evaluate(TIME_HIGHLIGHT)
    for number, (title, ids) in enumerate(STEPS, start=1):
        show_me(page, number)
        assert page.evaluate(HIGHLIGHTED) == ids, title
        for i in ids:
            target = page.locator(f"#{i}")
            expect(target).to_be_visible()
            expect(target).to_have_class(re.compile(r"\bhighlight\b"))
            if i.startswith("group-"):
                expect(target).to_have_js_property("open", True)
        expect(page.locator(f"#{ids[0]}")).to_be_in_viewport()
        expect(guide).to_be_visible()
        assert not overlap(box(page, f"#{ids[0]}"), box(page, "#guide")), title
        if number == 1:
            expect(page.locator("#group-layout > summary")).to_be_focused()
            screenshot(page, "guide-show-me")
    expect(page.locator("#download-pdf")).to_be_focused()
    page.wait_for_function("() => window.__highlightMs !== undefined",
                           timeout=HIGHLIGHT_MS + 3000)
    # A timer never fires early, but on a busy machine it can fire late.
    assert HIGHLIGHT_MS - 250 <= page.evaluate("window.__highlightMs") <= HIGHLIGHT_MS + 1000
    assert page.evaluate(HIGHLIGHTED) == []
    page.get_by_role("button", name="Close the guide").click()
    expect(guide).to_be_hidden()
    expect(page.get_by_role("button", name="? Guide")).to_have_attribute("aria-expanded",
                                                                         "false")


def expect_closed_to_guide_button(page) -> None:
    """The guide is closed, and the focus is back on "? Guide"."""
    opener = page.get_by_role("button", name="? Guide", exact=True)
    expect(page.locator("#guide")).to_be_hidden()
    expect(opener).to_have_attribute("aria-expanded", "false")
    expect(opener).to_be_focused()


def test_guide_keyboard(page, site):
    """FR-33: opening the guide focuses it. On a desktop, Escape with the focus inside the
    guide closes it, and so does its × button; either way the focus returns to "? Guide".
    An Escape outside the guide, here one that closes the open menu, leaves the guide open.
    On a desktop the guide is a panel, not a modal dialog."""
    page.goto(site)
    guide = open_guide(page)
    expect(guide).to_be_focused()
    expect(guide).not_to_have_attribute("role", "dialog")
    expect(guide).not_to_have_attribute("aria-modal", "true")
    page.keyboard.press("Escape")
    expect_closed_to_guide_button(page)

    open_guide(page)
    page.get_by_role("button", name="Close the guide").click()
    expect_closed_to_guide_button(page)

    open_guide(page)
    page.locator("#menu > summary").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#menu")).to_have_js_property("open", True)
    page.keyboard.press("Escape")
    expect(page.locator("#menu")).to_have_js_property("open", False)
    page.keyboard.press("Escape")  # the focus is on the menu, outside the guide
    expect(guide).to_be_visible()
    page.locator("#guide .guide-intro").click()  # back inside the guide
    expect(guide).to_be_focused()
    page.keyboard.press("Escape")
    expect_closed_to_guide_button(page)


def test_escape_in_form_keeps_guide(page, site):
    """FR-33: on a desktop, an Escape typed in a form field while the guide is open leaves the
    guide open and the focus in the field."""
    page.goto(site)
    guide = open_guide(page)
    seat = field(page, "Seat tube angle (deg)")
    seat.click()
    page.keyboard.press("Escape")
    expect(guide).to_be_visible()
    expect(seat).to_be_focused()


# --- the footer ---------------------------------------------------------------------------

def test_footer_links_and_versions(page, site):
    """FR-33, FR-34: the footer gives the Sketch-A-Bike CAD version, and the engine's date and
    short sha256, as the site's `version.json` has them, and the running engine's version once it
    is ready. It links the repository, the license, the PythonSCAD source of the engine
    served at its release tag (built from `version.json`) and the miter-template generator,
    as listed."""
    open_ready(page, site)
    versions = page.request.get(f"{site}version.json").json()
    engine = versions["engine"]
    wasm = engine["sha256"]["pythonscad.wasm"]
    footer = page.locator("footer")
    expect(footer).to_be_in_viewport()
    expect(footer.locator("#version-sabcad")).to_have_text(f"Sketch-A-Bike CAD {versions['sabcad']}")
    expect(footer.locator("#version-engine")).to_have_text(
        f"engine files of {engine['last_modified']}, sha256 {wasm[:SHORT_SHA]}")
    expect(footer.locator("#version-engine")).to_have_attribute(
        "title", f"pythonscad.wasm sha256 {wasm}")
    expect(footer.locator("#engine-version")).to_be_visible()
    links = footer.get_by_role("link")
    assert dict(zip([t.strip() for t in links.all_inner_texts()],
                    [a.get_attribute("href") for a in links.all()])) == LINKS
    assert (engine["source"], engine["release"]) == (PYTHONSCAD, RELEASE)


def test_footer_stays_on_one_line_at_1280(page, site):
    """FR-33: with the versions and all four links loaded, the footer at 1280 x 800 is one
    line: every item sits at the same height (within a pixel), and the footer is no taller
    than one line of its text plus its padding."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    expect(page.locator("#version-engine")).not_to_be_empty()
    boxes = page.locator("footer").evaluate("""(footer) => ({
      tops: [...footer.children].map((c) => c.getBoundingClientRect().top),
      bottoms: [...footer.children].map((c) => c.getBoundingClientRect().bottom),
      height: footer.getBoundingClientRect().height,
      line: parseFloat(getComputedStyle(footer).lineHeight) ||
            1.5 * parseFloat(getComputedStyle(footer).fontSize),
      padding: parseFloat(getComputedStyle(footer).paddingTop) +
               parseFloat(getComputedStyle(footer).paddingBottom) + 1,
    })""")
    assert len(boxes["tops"]) == 7
    assert max(boxes["tops"]) - min(boxes["tops"]) <= 1, boxes
    assert boxes["height"] <= boxes["line"] + boxes["padding"] + 4, boxes


GUIDE = "**/guide.html"
VERSIONS = "**/version.json"


def _not_found(route):
    route.fulfill(status=404, body="not found")


def _versions_without(key: str):
    """Serve version.json without the engine's `key` (a test double at the network level)."""
    def handle(route):
        response = route.fetch()
        versions = response.json()
        del versions["engine"][key]
        route.fulfill(response=response, json=versions)
    return handle


@pytest.mark.parametrize("key", ["release", "source"])
def test_versions_without_engine_release_fail_visibly(page, site, key):
    """FR-33, FR-34: a version.json without the engine's release tag or repository, from
    which the source link is built, is incomplete: the footer says the versions could not
    load, naming what is missing, and the source link stays the repository's own page."""
    page.route(VERSIONS, _versions_without(key))
    page.goto(site)
    expect(page.locator("#version-sabcad")).to_have_text(
        re.compile(rf"^The versions could not load: .*version\.json lacks engine\.{key}\b"))
    expect(page.get_by_role("link", name="PythonSCAD source (GPL-2.0)")).to_have_attribute(
        "href", PYTHONSCAD)


def _guide_with(changes: dict):
    """Serve guide.html with each key replaced by its value (a test double at the network
    level)."""
    def handle(route):
        text = route.fetch().text()
        for old, new in changes.items():
            assert old in text, f"guide.html has no {old!r} to change"
            text = text.replace(old, new, 1)
        route.fulfill(status=200, content_type="text/html", body=text)
    return handle


def test_guide_and_versions_fail_visibly(page, site, console):
    """FR-33, FR-32 (no error is swallowed): a guide or a version.json that cannot load says
    so where it would show; without version.json the PythonSCAD source link stays the
    repository's own page. A "Show me" whose target is not on the page, or is not a valid
    selector, shows "Internal error" with the cause in its details, and clears the highlight
    an earlier "Show me" left."""
    console.allow(r"guide\.html|version\.json")  # the browser reports the 404s
    page.route(GUIDE, _not_found)
    page.route(VERSIONS, _not_found)
    page.goto(site)
    expect(page.locator("#version-sabcad")).to_have_text(
        re.compile(r"^The versions could not load: .*404"))
    expect(page.get_by_role("link", name="PythonSCAD source (GPL-2.0)")).to_have_attribute(
        "href", PYTHONSCAD)
    page.get_by_role("button", name="? Guide", exact=True).click()
    expect(page.locator("#guide-body")).to_have_text(
        re.compile(r"^The guide could not load: .*404"))
    page.unroute(GUIDE)
    page.route(GUIDE, _guide_with({'data-target="#views, #numbers"': 'data-target="["',
                                   'data-target="#download-pdf"': 'data-target="#nowhere"'}))
    page.reload()
    open_guide(page)
    expect(page.locator("#group-layout")).to_be_attached()
    expect(page.locator("#internal-error")).to_be_hidden()
    for step, cause in ((6, "#nowhere"), (5, "SyntaxError")):
        show_me(page, 1)
        assert page.evaluate(HIGHLIGHTED) == ["group-layout"]
        show_me(page, step)
        assert page.evaluate(HIGHLIGHTED) == [], f"step {step} left a highlight"
        expect(page.locator("#internal-error")).to_be_visible()
        expect(page.locator("#internal-error-detail")).to_contain_text(cause)


# --- phones -------------------------------------------------------------------------------

def no_sideways_scroll(page) -> None:
    widths = page.evaluate("""() => {
      const root = document.scrollingElement;
      window.scrollTo(1000, window.scrollY);
      return [root.scrollWidth, root.clientWidth, window.scrollX];
    }""")
    assert widths[0] <= widths[1] and widths[2] == 0, f"scrolls sideways: {widths}"


def test_guide_title(page, site):
    """FR-33: the guide's own page is titled with the product name."""
    html = page.request.get(f"{site}guide.html").text()
    assert "<title>Sketch-A-Bike CAD guide</title>" in html


@pytest.mark.parametrize("width", [1280, 1000, 700, 390])
def test_top_bar_title_does_not_overlap_tabs(page, site, width):
    """FR-33: the page is titled "Sketch-A-Bike CAD"; at every width the top bar's title
    stays on one line, clear of the buttons beside it, and nothing scrolls sideways. A
    screenshot of the bar is saved for a check by eye."""
    page.set_viewport_size({"width": width, "height": 800})
    open_ready(page, site)
    assert page.title() == "Sketch-A-Bike CAD"
    title, actions = box(page, ".topbar h1"), box(page, ".topbar .actions")
    one_line = page.evaluate(
        "() => parseFloat(getComputedStyle(document.querySelector('.topbar h1')).fontSize)")
    assert title["height"] <= one_line * 1.8, "the title wraps"
    assert not overlap(title, actions), (title, actions)
    assert title["x"] >= 0 and title["x"] + title["width"] <= width
    no_sideways_scroll(page)
    path = screenshot(page, f"top-bar-{width}")
    browser = path.stem.rsplit("-", 1)[1]
    page.locator(".topbar").screenshot(path=path.with_name(f"top-bar-only-{width}-{browser}.png"))


@pytest.mark.parametrize("context_options", [PHONE], ids=["390x844"])
def test_phone_layout(page, site, context_options):
    """FR-33: on a phone (390 × 844) the page is one column: the drawing pane first, then the
    numbers, then the form, and nothing scrolls sideways. The guide is full screen, a modal
    dialog that keeps the focus inside it (Tab and Shift+Tab wrap around); Escape closes it
    wherever the focus is, back to "? Guide", and its "Show me" closes it to show the target.
    The screenshots are saved for a check by eye."""
    open_ready(page, site)
    width = PHONE["viewport"]["width"]
    drawing, numbers, form = box(page, "#drawing"), box(page, "#numbers"), box(page, "#inputs")
    assert drawing["y"] < numbers["y"] < numbers["y"] + numbers["height"] <= form["y"]
    for pane in (drawing, form):
        assert pane["x"] == pytest.approx(0, abs=1)
        assert pane["width"] == pytest.approx(width, abs=1)
    no_sideways_scroll(page)
    screenshot(page, "phone-layout", full_page=True)

    guide = open_guide(page)
    assert box(page, "#guide") == pytest.approx(
        {"x": 0, "y": 0, "width": width, "height": PHONE["viewport"]["height"]}, abs=1)
    no_sideways_scroll(page)
    screenshot(page, "phone-guide")
    expect(guide).to_have_attribute("role", "dialog")
    expect(guide).to_have_attribute("aria-modal", "true")
    expect(guide).to_be_focused()
    stops = guide.locator("button").count() + 2  # every control, and around once more
    for key in ["Tab"] * stops + ["Shift+Tab"] * stops:
        page.keyboard.press(key)
        assert page.evaluate(FOCUS_IN_GUIDE), f"{key} took the focus out of the guide"
    page.keyboard.press("Escape")
    expect_closed_to_guide_button(page)

    open_guide(page)  # the dialog closes on Escape wherever the focus is
    page.locator("#param-seat_angle").focus()
    page.keyboard.press("Escape")
    expect_closed_to_guide_button(page)

    open_guide(page)
    show_me(page, 2)
    expect(guide).to_be_hidden()
    expect(page.locator("#group-geometry")).to_have_class(re.compile(r"\bhighlight\b"))
    expect(page.locator("#group-geometry")).to_be_in_viewport()
    screenshot(page, "phone-show-me")


# --- narrow desktops ----------------------------------------------------------------------

@pytest.mark.parametrize("context_options", [NARROW], ids=["900x700"])
def test_narrow_desktop_guide_overlay(page, site, context_options):
    """FR-33: in a narrow desktop window (900 × 700) the open guide lies over the right of the
    drawing pane, which keeps the size it has with the guide closed; the inputs keep theirs.
    It is a panel, not a modal dialog. Escape closes it, back to "? Guide", and its "Show me"
    closes it to show the target, which it covered. The screenshots are saved for a check by
    eye."""
    open_ready(page, site)
    drawing, inputs = box(page, "#drawing"), box(page, "#inputs")
    guide = open_guide(page)
    assert box(page, "#drawing") == pytest.approx(drawing, abs=0.5)
    assert box(page, "#inputs") == pytest.approx(inputs, abs=0.5)
    over = box(page, "#guide")
    assert over["x"] > drawing["x"]
    assert over["x"] + over["width"] == pytest.approx(drawing["x"] + drawing["width"], abs=1)
    assert over["y"] == pytest.approx(drawing["y"], abs=1)
    assert over["height"] == pytest.approx(drawing["height"], abs=1)
    expect(guide).not_to_have_attribute("role", "dialog")
    no_sideways_scroll(page)
    screenshot(page, "narrow-guide")
    page.keyboard.press("Escape")
    expect_closed_to_guide_button(page)

    open_guide(page)
    assert overlap(box(page, "#views"), box(page, "#guide"))
    show_me(page, 5)
    expect(guide).to_be_hidden()
    expect(page.locator("#views")).to_have_class(re.compile(r"\bhighlight\b"))
    expect(page.locator("#views")).to_be_in_viewport()
    screenshot(page, "narrow-show-me")


# --- WebKit -------------------------------------------------------------------------------

@pytest.mark.parametrize("page", ["webkit"], indirect=True)
def test_webkit_smoke(page, site):
    """FR-33 (PRD section 7: WebKit is best effort): in WebKit the engine becomes ready, the
    numbers are the core's for the defaults, and the PDF download is the core's `make_pdf`,
    byte for byte, for the date in its title block. Skipped, with the reason, where WebKit
    cannot run."""
    open_ready(page, site)
    pdf = Path(download(page, "PDF").path())
    dates = set(re.findall(r"Date: (\d{4}-\d{2}-\d{2})", pdf_tools.text(pdf)))
    assert len(dates) == 1, dates
    frame, problems = check(defaults())
    assert problems == []
    assert pdf.read_bytes() == make_pdf(frame, defaults(), dates.pop())
    screenshot(page, "webkit-ready")

