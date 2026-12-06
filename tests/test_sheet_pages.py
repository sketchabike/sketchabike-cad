# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The layout sheet's pages 2 and 3 after the plan went (FR-17, FR-19, FR-19a, FR-21).

Page 2 is the side view with both along-the-stay views; page 3 the details, with no plan.
Page 1 is pinned by a digest of its content stream, recorded from the sheet as it was before
the along views replaced the plan.
"""

import hashlib
import math

import pdf_tools
import pytest
from fit import CASES as FIT_CASES
from fit import frame_of

from sabcad.drawing.compose import page2_view, page3_views
from sabcad.drawing.sheet import make_pdf
from sabcad.params import defaults
from sabcad.pdf.page import MARGIN, MIN_TITLE_HEIGHT
from sabcad.solve import solve
from straight import straight_defaults

TODAY = "2026-12-01"
PT = 72 / 25.4

# SHA-256 of page 1's content stream for the straight defaults on TODAY: rendered before the switch,
# and again when the overview gained the tire's arcs (the other pages' digests did not change),
# and again when it gained the fork crown's outline (FR-18; the overview's items are the
# earlier ones and the outline, shown by tests/test_crown.py and the Side view's tests).
PAGE_1_DIGEST = "fb6cf17d8a2d888ee4c3d6e4419a3fabbc16d2b29b8e28156d57b858927e4ed7"
# What only the plan drew: the BB shell outline, O.L.D., the chainstay spacing at the BB and the
# seat stay spacing at the top.
PLAN_TAGS = {"OutlineBbShell", "DimOld", "DimCsBb", "DimSsTop"}

DESIGNS = {"defaults": defaults(), "hellenic": {**defaults(), "layout": "hellenic"},
           "B wrap": {**defaults(), **FIT_CASES["B wraparound"]}}


def _frame(name):
    values = DESIGNS[name]
    return values, (frame_of(values) if name == "B wrap" else solve(values))


def _tags(stream):
    return {t for tags, *_ in pdf_tools.stroked_paths(stream) for t in tags}


def test_pdf_pages():
    """FR-17: four pages; page 1, the overview, is byte for byte what it was, on the design the
    digest was recorded on (the defaults with straight stays and blades), the tire's arcs
    added, and the crown's outline."""
    values = straight_defaults()
    streams = pdf_tools.content_streams(make_pdf(solve(values), values, TODAY))
    assert len(streams) == 4
    assert hashlib.sha256(streams[0].encode("latin-1")).hexdigest() == PAGE_1_DIGEST


@pytest.mark.parametrize("name", DESIGNS)
def test_page2_holds_side_and_both_along_views(name, tmp_path):
    """FR-17, FR-19a, FR-21: page 2 has the side view and both along views at 1:1, and its size
    is the content's bounding box plus margins and title block, rounded up to whole mm."""
    values, frame = _frame(name)
    data = make_pdf(frame, values, TODAY)
    stream = pdf_tools.content_streams(data)[1]
    assert {"seatstayalong", "chainstayalong", "CenterTopTube"} <= _tags(stream)
    [(_, _, _, top)] = [p for p in pdf_tools.stroked_paths(stream) if "CenterTopTube" in p[0]]
    assert math.dist(top[0], top[-1]) == pytest.approx(frame.numbers["tube_length:top_tube"],
                                                        abs=0.01)
    path = tmp_path / "sheet.pdf"
    path.write_bytes(data)
    w, h = (v / PT for v in pdf_tools.page_sizes_pt(path)[1])
    x0, y0, x1, y1 = page2_view(frame, values).bbox()
    assert w == pytest.approx(round(w), abs=0.01) and h == pytest.approx(round(h), abs=0.01)
    assert w >= x1 - x0 + 2 * MARGIN - 0.01
    assert h >= y1 - y0 + 2 * MARGIN + MIN_TITLE_HEIGHT - 0.01


@pytest.mark.parametrize("name", DESIGNS)
def test_page3_has_no_plan(name):
    """FR-19: page 3 is the dropout view and both true-length views (and the bend table); none
    of what only the plan drew."""
    values, frame = _frame(name)
    tags = _tags(pdf_tools.content_streams(make_pdf(frame, values, TODAY))[2])
    assert not tags & PLAN_TAGS
    assert "AxleDropoutSide" in tags
    assert any(t.startswith("CenterChainstay") for t in tags)
    assert [v.name for v in page3_views(frame, values)] == [
        "dropout_side", "chainstay_true", "seat_stay_true"]
