# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Every label of a stay's true-length views stands clear of every line (PRD FR-18, FR-19,
FR-28, FR-30), in the drawing the core writes and in the PDF.

The views are the seat stay's and the chainstay's: a straight stay's, a bent stay's developed
strip with its bend-plane views, a wrap's strip with its join and ring views. Each label's box
(the core's text box: 0.25 x size below the baseline to 1 x size above) is at least 0.5 mm from
every line and arc of its view, its own dimension's lines and extension lines included: no
exemption. On screen the label is enlarged about its baseline (FR-28), which the core's
geometry cannot show, so the same rule at the screen's size, 2 px, is held in the browsers
(tests/e2e_web/test_labels.py, test_every_strip_label_clear_of_every_line); the placement
that makes it hold is in sabcad.drawing.rear (LABEL_ROOM, TRUE_LABEL_GAP).

This extends the label-against-line check of test_curve_drawing.py
(test_labels_clear_on_every_view, 0.2 mm, the label boxes shrunk) to every true-length view,
with a margin, no exemptions, and the PDF.
"""

import math

import pdf_tools
import pytest
from test_curve_drawing import ALL, MIXED, SS, _all_segments, make, texts, views_of

from sabcad.drawing.primitives import text_box, text_width
from sabcad.drawing.sheet import make_pdf

WRAP = dict(ss_top_style="wraparound")
BENT_SS = dict(SS, seat_stay_bend1_offset=12.0)
DESIGNS = {
    "defaults": {},
    "capped straight, cap 20": dict(ss_cap_angle=20.0),
    "capped bent, cap 0": SS,
    "capped bent, cap 20": dict(SS, ss_cap_angle=20.0),
    "butted straight": dict(ss_top_style="butted"),
    "butted bent": dict(SS, ss_top_style="butted"),
    "wrap": WRAP,
    "wrap, seat stay bent below": dict(WRAP, **SS),
    "all bent": ALL,
    "mixed": MIXED,
}
MARGIN = 0.5  # mm at print scale: every label's box from every line, its own dimension's included


def clearance(box, segment) -> float:
    """The least distance from the convex `box` to the segment (0 where they touch)."""
    if pdf_tools.overlap(box, list(segment)):
        return 0.0

    def to_segment(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        s = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)
        s = min(1.0, max(0.0, s))
        return math.dist(p, (a[0] + s * dx, a[1] + s * dy))

    edges = list(zip(box, box[1:] + box[:1]))
    return min([to_segment(p, *segment) for p in box]
               + [to_segment(p, a, b) for p in segment for a, b in edges])


@pytest.mark.parametrize("name", list(DESIGNS))
def test_every_label_clear_of_every_line(name):
    """FR-18, FR-19: in each seat stay and chainstay true-length view (a straight stay's, a
    bent stay's developed strip, a wrap's), every label's box is at least 0.5 mm from every
    line and arc of the view, those of its own dimension and its extension lines included:
    no exemption."""
    frame, values = make(**DESIGNS[name])
    checked = 0
    for view_name, view in views_of(frame, values).items():
        if not view_name.endswith("_true"):
            continue
        segs = _all_segments(view.items)
        for label in texts(view):
            box = text_box(label)
            for seg in segs:
                assert clearance(box, seg) >= MARGIN, (name, view_name, label.text, seg)
            checked += 1
    assert checked >= 4


@pytest.mark.parametrize("name", list(DESIGNS))
def test_every_label_clear_of_every_line_in_the_pdf(name, tmp_path):
    """FR-30: the same in the PDF's page 3: every text run's box is at least 0.5 mm from every
    stroked line of the true-length views (the paths and runs tagged with a stay's true-length
    groups), those of its own dimension included."""
    frame, values = make(**DESIGNS[name])
    pdf = tmp_path / "sheet.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    stream = pdf_tools.content_streams(pdf.read_bytes())[2]
    paths = pdf_tools.stroked_paths(stream)
    ours = ("SeatStay", "Chainstay")
    runs = [r for r in pdf_tools.text_runs(stream)
            if any(t.startswith(("Dim", "Center", "Outline")) and t.endswith(("True", "Developed",
                   "Tip", "CapAngle", "Ticks")) and any(o in t for o in ours) for t in r[0])]
    assert runs
    for tags, text, size, origin, angle in runs:
        box = pdf_tools.run_quad(origin, angle, text_width(text, size), size)
        for path_tags, _, _, points in paths:
            if not any(any(o in t for o in ours) and t.endswith(
                    ("True", "Developed", "Tip", "CapAngle", "Ticks")) for t in path_tags):
                continue
            for seg in zip(points, points[1:]):
                assert clearance(box, seg) >= MARGIN, (name, text, path_tags, seg)
