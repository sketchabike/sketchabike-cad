# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""README and its examples (PRD FR-24, FR-25)."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pdf_tools
import pytest

from sabcad import design_io
from sabcad.params import defaults
from sabcad.validate import check

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = {"example-diamond": ("diamond", "Example diamond"),
            "example-hellenic": ("hellenic", "Example Hellenic")}


@pytest.mark.parametrize("stem", sorted(EXAMPLES))
def test_example_design_is_current_and_valid(stem):
    """FR-25: each example design file loads, passes validation, and is the current
    defaults with only its layout and design name set, so a change to the defaults that
    is not carried into the examples fails here."""
    layout, name = EXAMPLES[stem]
    values = design_io.load(REPO / "docs" / "example" / f"{stem}.sabcad.json")
    assert values == dict(defaults(), layout=layout, design_name=name)
    frame, problems = check(values)
    assert problems == [] and frame is not None


def test_example_pdfs_exist():
    """FR-25: the example PDF of each example design sits beside it."""
    for stem in EXAMPLES:
        pdf = REPO / "docs" / "example" / f"{stem}.pdf"
        assert pdf.read_bytes().startswith(b"%PDF-")


def test_readme_leads_with_the_web_page():
    """FR-24: the first section after the title block is "What it looks like", and the
    browser section comes before the command line one."""
    text = (REPO / "README.md").read_text()
    h2 = re.findall(r"^## (.+)$", text, re.MULTILINE)
    assert h2[0] == "What it looks like"
    assert h2.index("Using it in the browser") < h2.index("Command line")


def test_readme_has_no_app_section():
    """FR-24: the desktop app is retired; the README names neither it nor its keys, nor a
    drafting marker. (Its entry file, AppImage and subcommand are checked, in every tracked
    file, by test_retired_app.py.)"""
    text = (REPO / "README.md").read_text()
    for stale in ("desktop app", "PythonSCAD app", "F5", "F6", "frame.json"):
        assert stale not in text, stale
    # the draft's own markers, as HTML comments
    assert "name pending rename decision" not in text
    assert not re.search(r"<!--[^>]*\b(DRAFT|changes note)\b", text, re.IGNORECASE)


def test_readme_links_resolve():
    """FR-24, FR-25: every relative link and image in the README points at a file in the
    repository."""
    text = (REPO / "README.md").read_text()
    targets = [t for t in re.findall(r"\]\(([^)\s]+)\)", text) if "://" not in t]
    assert targets, "README has no relative links"
    anchors = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
               for h in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE)}
    missing = [t for t in targets
               if (t[1:] not in anchors if t.startswith("#") else not (REPO / t).is_file())]
    assert missing == []


REGENERATE = (
    "Regenerate the examples: for each design in docs/example/, run `python -m sabcad "
    "--no-stl docs/example/<stem>.sabcad.json`, then for the diamond `pdftoppm -scale-to-x "
    "1600 -scale-to-y -1 -png docs/example/example-diamond.pdf "
    "docs/example/example-diamond-page` (see the README), and commit the results.")


def _page_texts(pdf: Path) -> list[str]:
    """Each page's text without the title block's date line, the one thing that varies by
    day."""
    count = len(pdf_tools.page_sizes_pt(pdf))
    return [re.sub(r"Date: \d{4}-\d{2}-\d{2}", "", pdf_tools.text(pdf, n))
            for n in range(1, count + 1)]


@pytest.mark.parametrize("stem", sorted(EXAMPLES))
def test_example_outputs_are_current(stem, tmp_path):
    """FR-25: the committed example PDF has the page count and the text, and the committed
    cut list CSV the bytes, that the command line makes from the example design now."""
    folder = REPO / "docs" / "example"
    design = tmp_path / f"{stem}.sabcad.json"
    shutil.copy(folder / f"{stem}.sabcad.json", design)
    run = subprocess.run([sys.executable, "-m", "sabcad", "--no-stl", str(design)],
                         capture_output=True, text=True, cwd=REPO)
    assert run.returncode == 0, run.stderr
    committed, fresh = folder / f"{stem}.pdf", tmp_path / f"{stem}.pdf"
    assert len(pdf_tools.page_sizes_pt(committed)) == len(pdf_tools.page_sizes_pt(fresh)), \
        f"{stem}.pdf has a stale page count. {REGENERATE}"
    assert _page_texts(committed) == _page_texts(fresh), \
        f"{stem}.pdf text is stale. {REGENERATE}"
    csv_name = f"{stem}-cutlist.csv"
    assert (folder / csv_name).read_bytes() == (tmp_path / csv_name).read_bytes(), \
        f"{csv_name} is stale or missing. {REGENERATE}"
