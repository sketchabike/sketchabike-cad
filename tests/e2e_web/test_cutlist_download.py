# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The Cut list download (PRD FR-30, FR-35): its button follows the other downloads' rules, and
the file is the core's `cut_list_csv` for the same values, named by the FR-15c rule."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import (COUNT_OPS_SCRIPT, core_text, download, expect_downloads, field, open_ready,
                      retype, serve_bridge, slow, wait_text)
from playwright.sync_api import expect

from sabcad.cutlist import cut_list, cut_list_csv
from sabcad.params import defaults
from sabcad.validate import check, safe_name

pytestmark = pytest.mark.web

BUTTON = "#download-cutlist"
HEAD_ANGLE = "Head tube angle (deg)"
DESIGN_NAME = "Design name"


def core_csv(values: dict) -> bytes:
    frame, problems = check(values)
    assert problems == []
    return cut_list_csv(cut_list(frame, values)).encode("utf-8")


def test_button_disabled_until_ready_and_while_invalid(page, site):
    """FR-30: the button is disabled before the engine is ready, enabled when it is ready
    and the input is valid, and disabled again while the input is invalid."""
    page.goto(site)
    expect(page.locator(BUTTON)).to_be_disabled()
    expect(page.locator("body")).to_have_attribute("data-engine", "loading")
    open_ready(page, site)
    expect_downloads(page, enabled=True)
    retype(field(page, HEAD_ANGLE), "95")
    expect(page.locator(BUTTON)).to_be_disabled()
    retype(field(page, HEAD_ANGLE), "73")
    expect(page.locator(BUTTON)).to_be_enabled()


def test_cutlist_equals_core_csv(page, site):
    """FR-30, FR-35: the download is `<safe_name(design_name)>-cutlist.csv`, and its bytes
    are the core's CSV for the same values, here after a change to the form."""
    open_ready(page, site)
    retype(field(page, HEAD_ANGLE), "72")
    values = {**defaults(), "head_angle": 72.0}
    wait_text(page, "#numbers", core_text(values))
    got = download(page, "Cut list")
    assert got.suggested_filename == "Untitled-cutlist.csv"
    assert Path(got.path()).read_bytes() == core_csv(values)


def test_cutlist_name_is_sanitised_as_the_pdf_name_is(page, site):
    """FR-15c, FR-30: a design name with characters unsafe in file names gives the cut list
    the name the PDF gets, plus `-cutlist.csv`."""
    name = 'Ward/Shop: frame "#2"?'
    open_ready(page, site)
    retype(field(page, DESIGN_NAME), name)
    values = {**defaults(), "design_name": name}
    wait_text(page, "#numbers", core_text(values))
    pdf = download(page, "PDF")
    csv = download(page, "Cut list")
    stem = safe_name(name)
    assert stem != name and "/" not in stem
    assert pdf.suggested_filename == stem + ".pdf"
    assert csv.suggested_filename == stem + "-cutlist.csv"
    assert Path(csv.path()).read_bytes() == core_csv(values)


def test_busy_while_made_and_second_click_ignored(page, site):
    """FR-30: while the cut list is being made its button shows busy, and a second click
    is ignored: one request, one download."""
    page.add_init_script(COUNT_OPS_SCRIPT)
    serve_bridge(page, slow(2.0), functions=("_cutlist",))
    open_ready(page, site)
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    button = page.locator(BUTTON)
    button.click()
    expect(button).to_have_attribute("aria-busy", "true")
    button.click()
    expect(button).to_have_attribute("aria-busy", "false", timeout=30_000)
    page.wait_for_timeout(500)
    assert page.evaluate("window.__ops").count("cutlist") == 1
    assert len(downloads) == 1
    assert downloads[0].suggested_filename == "Untitled-cutlist.csv"
