# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The beta banner and the Beta badge (PRD FR-33).

A yellow strip above the top bar asks visitors to report errors; its x hides it until the
next page load. It is static markup, so it works while the engine loads and when it fails.
"""

import re

import pytest
from conftest import open_ready, screenshot, wait_ready
from playwright.sync_api import expect
from test_guide_layout import PHONE, box, no_sideways_scroll
from test_labels import assert_readable_at_whole_view, show_tab

pytestmark = pytest.mark.web

LONG = ("Sketch-A-Bike CAD is in early beta - expect errors, weird rendering defects, and hair "
        "loss. Please report any errors you encounter!")
SHORT = "Early beta - please report any errors."
ISSUES = "https://github.com/sketchabike/sketchabike-cad/issues/new"
LINK_NAME = "report any errors (opens in a new tab)"


def test_banner_shows_at_load_with_its_link(page, site):
    """FR-33: at 1280 x 720 the banner is the first thing on the page, above the top bar, full
    width, with the long text; its link opens a new GitHub issue in a new tab."""
    open_ready(page, site)
    banner = page.locator("#beta-banner")
    expect(banner).to_be_visible()
    expect(page.locator(".beta-long")).to_have_text(LONG)
    expect(page.locator(".beta-short")).to_be_hidden()
    b, bar = box(page, "#beta-banner"), box(page, ".topbar")
    assert b["y"] == pytest.approx(0, abs=0.5) and b["width"] == pytest.approx(1280, abs=1)
    assert b["y"] + b["height"] == pytest.approx(bar["y"], abs=1)
    link = banner.get_by_role("link", name=LINK_NAME)
    expect(link).to_have_count(1)
    expect(link).to_have_text("report any errors")
    expect(link).to_have_attribute("href", ISSUES)
    expect(link).to_have_attribute("target", "_blank")
    expect(link).to_have_attribute("rel", re.compile(r"\bnoopener\b"))
    assert page.evaluate("() => getComputedStyle(document.getElementById('beta-banner')).backgroundColor") \
        == "rgb(255, 176, 32)"
    screenshot(page, "beta-banner")


def test_close_hides_until_reload(page, site):
    """FR-33: the x hides the banner and the top bar moves to the top; nothing is stored, so a
    reload shows the banner again."""
    open_ready(page, site)
    stored = page.evaluate("() => Object.keys(localStorage).sort()")
    page.get_by_role("button", name="Dismiss beta notice").click()
    expect(page.locator("#beta-banner")).to_be_hidden()
    assert box(page, ".topbar")["y"] == pytest.approx(0, abs=0.5)
    assert page.evaluate("() => Object.keys(localStorage).sort()") == stored
    page.reload()
    wait_ready(page)
    expect(page.locator("#beta-banner")).to_be_visible()


def test_close_by_keyboard_moves_focus_to_the_top_bar(page, site):
    """FR-33: closed with the keyboard, the focus moves to the top bar's first enabled button."""
    open_ready(page, site)
    page.locator("#beta-close").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#beta-banner")).to_be_hidden()
    expect(page.locator("#load-json")).to_be_focused()   # enabled once the engine is ready


def test_banner_works_without_the_engine(page, site, console):
    """FR-33, FR-32: the banner is there while the engine loads and when it fails; the x works."""
    console.allow(r"pythonscad\.data")
    page.route("**/engine/pythonscad.data", lambda route: route.abort())
    page.goto(site + "?engineTimeout=10")
    expect(page.locator("#beta-banner")).to_be_visible()
    page.wait_for_selector('[data-engine="failed"]', state="attached", timeout=60_000)
    page.get_by_role("button", name="Dismiss beta notice").click()
    expect(page.locator("#beta-banner")).to_be_hidden()
    expect(page.locator("#open-guide")).to_be_focused()  # the file buttons stay disabled


def test_drawing_keeps_its_size_with_the_banner(page, site):
    """FR-28, FR-33: at 1280 x 720 the open banner takes no height from the drawing pane: the
    pane's height and the Side tab's whole-view scale are the same with the banner open and
    closed, and the footer stays in view."""
    open_ready(page, site)
    open_pane = box(page, "#views")["height"]
    open_scale = assert_readable_at_whole_view(show_tab(page, "side"))
    expect(page.locator("footer")).to_be_in_viewport()
    page.locator("#beta-close").click()
    page.locator("#reset-view").click()
    assert box(page, "#views")["height"] == pytest.approx(open_pane, abs=0.5)
    assert assert_readable_at_whole_view(show_tab(page, "side")) == pytest.approx(open_scale, rel=1e-6)


@pytest.mark.parametrize("context_options", [PHONE], ids=["390x844"])
def test_phone_shows_the_short_banner(page, site, context_options):
    """FR-33: on a phone only the short text shows, its link as on desktop, with a 44 px
    close button, and nothing scrolls sideways."""
    open_ready(page, site)
    expect(page.locator(".beta-short")).to_have_text(SHORT)
    expect(page.locator(".beta-long")).to_be_hidden()
    expect(page.locator("#beta-banner").get_by_role("link", name=LINK_NAME)).to_have_attribute("href", ISSUES)
    close = box(page, "#beta-close")
    assert close["width"] >= 44 and close["height"] >= 44
    no_sideways_scroll(page)
    screenshot(page, "beta-banner-phone")


def test_badge_follows_the_title(page, site):
    """FR-33: a "Beta" badge, shown in capitals, follows the top bar's title; the document title
    is unchanged."""
    open_ready(page, site)
    badge = page.locator(".topbar h1 .beta-badge")
    expect(badge).to_have_text("Beta")
    assert badge.evaluate("(b) => getComputedStyle(b).textTransform") == "uppercase"
    assert page.title() == "Sketch-A-Bike CAD"
    assert box(page, ".beta-badge")["x"] > box(page, ".topbar h1")["x"]
