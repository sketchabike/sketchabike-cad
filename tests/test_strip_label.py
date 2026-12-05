# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The developed strip's length label stands clear of every bend tick and line (PRD FR-18,
FR-19, FR-28), in the drawing the core writes and in the PDF.

The label's box (the core's own text box: 0.25 x size below the baseline to 1 x size above)
keeps at least the label gap (3 mm at 3.5 mm text, `annotation_scale` for other sizes) from
every line and arc of the strip view outside its own dimension: the strip's outline and
centre line, the arc ticks, the cap angle and the rest. (Its own dimension line is the gap
away by construction.) On screen the label is enlarged about its baseline, so a label on the
strip's side of its dimension line grows into the ticks; the web test
(tests/e2e_web/test_labels.py, test_strip_length_label_clear_of_lines) holds the same rule at
the screen's size.

This extends the label-against-line check of test_curve_drawing.py
(test_labels_clear_on_every_view, which holds a 0.2 mm margin) to the strip's length label with
the label gap as the margin, and to the PDF.
"""

import math

import pdf_tools
import pytest
from test_curve_drawing import ALL, MIXED, SS, _all_segments, make, texts, views_of

from sabcad.drawing.dims import LABEL_GAP, annotation_scale
from sabcad.drawing.primitives import Marked, text_box, text_width
from sabcad.drawing.sheet import make_pdf

WRAP = dict(ss_top_style="wraparound")
DESIGNS = {"wrap": WRAP, "wrap bent below": dict(WRAP, **SS), "bent seat stay": SS,
           "bent seat stay, butted": dict(SS, ss_top_style="butted"), "all bent": ALL,
           "mixed": MIXED}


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


def strip_groups(view):
    """The view's developed-strip length dimensions: (the group, its label)."""
    return [(top, texts(type("Group", (), {"items": top.items}))[0]) for top in view.items
            if isinstance(top, Marked) and top.tag.startswith("Dim")
            and top.tag.endswith("Developed")]


@pytest.mark.parametrize("name", list(DESIGNS))
def test_strip_length_label_clear_of_lines(name):
    """FR-18, FR-19: in each true-length view with a developed strip, the strip's length
    label is at least the label gap from every line and arc outside its own dimension."""
    frame, values = make(**DESIGNS[name])
    checked = 0
    for view_name, view in views_of(frame, values).items():
        for group, label in strip_groups(view):
            box = text_box(label)
            gap = LABEL_GAP * annotation_scale(label.size)
            for top in view.items:
                if top is group:
                    continue
                for seg in _all_segments([top]):
                    assert clearance(box, seg) >= gap - 1e-9, (name, view_name, label.text, seg)
            checked += 1
    assert checked, "the design has a developed strip"


@pytest.mark.parametrize("name", list(DESIGNS))
def test_strip_length_label_clear_of_lines_in_the_pdf(name, tmp_path):
    """FR-30: the same in the PDF's page 3: the strip's length label (its run, boxed as the
    text is set) is at least the label gap from every stroked line outside its own
    dimension."""
    frame, values = make(**DESIGNS[name])
    pdf = tmp_path / "sheet.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    stream = pdf_tools.content_streams(pdf.read_bytes())[2]
    paths = pdf_tools.stroked_paths(stream)
    runs = [r for r in pdf_tools.text_runs(stream)
            if any(t.endswith("Developed") and t.startswith("Dim") for t in r[0])]
    assert runs, "page 3 has a developed strip's length label"
    for tags, text, size, origin, angle in runs:
        box = pdf_tools.run_quad(origin, angle, text_width(text, size), size)
        gap = LABEL_GAP * annotation_scale(size)
        for path_tags, _, _, points in paths:
            if tags[-1] in path_tags:
                continue
            for seg in zip(points, points[1:]):
                assert clearance(box, seg) >= gap - 1e-9, (name, text, path_tags, seg)
