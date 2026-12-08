# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The at-fit label estimate and the shared designs for it (PRD FR-28).

The web page shows every label at max(true size, 9 px) about its anchor, with the whole drawing
fitted, with the computed margin about it (sabcad.drawing.compose.screen_margin), into the drawing
pane (854 x 410 px: a 1280 x 720 window gives 411.6 in Chromium, 410.4 in Firefox). The core's
text box (sabcad.drawing.primitives.text_box) stands in for the browser's glyph box; its widths
match the browser's within 0.3 percent. So the layout rules can be held in Python, with no
browser; tests/e2e_web/test_labels.py is the gate.
"""

import re
from dataclasses import replace

import pdf_tools
from test_strip_label import clearance

from sabcad.drawing.compose import PANE, SCREEN_MARGIN, screen_margin
from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Polyline, Text, View,
                                       arc_points, text_box)
from sabcad.drawing.rear import rear_views
from sabcad.drawing.side import side_view
from sabcad.params import PARAMS, defaults
from sabcad.validate import check

PANEL = PANE  # the drawing pane's px
MIN_PX = 9.0  # a label is never smaller than this on screen
MARGIN = SCREEN_MARGIN  # mm: the least margin about the drawing's bbox in the whole view

B_BENDS = dict(chainstay_bend1_pos=200.0, chainstay_bend1_offset=20.0, chainstay_bend1_radius=300.0,
               chainstay_bend2_pos=330.0, chainstay_bend2_offset=22.0, chainstay_bend2_radius=300.0,
               seat_stay_bend1_pos=250.0, seat_stay_bend1_offset=16.0, seat_stay_bend1_radius=300.0,
               seat_stay_bend2_pos=380.0, seat_stay_bend2_offset=10.0, seat_stay_bend2_radius=300.0)
BENT = dict(chainstay_bend1_offset=20.0, seat_stay_bend1_offset=12.0, seat_stay_bend1_plane=90.0,
            fork_blade_bend1_pos=150.0, fork_blade_bend1_offset=15.0)
WRAPS = {"wrap": dict(ss_top_style="wraparound"),
         "wrap above top tube": dict(ss_top_style="wraparound", seat_tube_extension=80.0,
                                     seat_stay_offset=-30.0)}
# Bends that crowd their labels (FR-18, FR-28): close bends of different offsets, bends on
# either side of the chord, and a bend near the dropout, where the plane's heading is.
CROWDED = {
    "bends close, different offsets": dict(
        chainstay_bend1_pos=200.0, chainstay_bend1_offset=30.0, chainstay_bend1_radius=50.0,
        chainstay_bend2_pos=230.0, chainstay_bend2_offset=8.0, chainstay_bend2_radius=50.0),
    # bend 2 is off, as it was before the default curved it
    "negative offset": dict(chainstay_bend1_pos=200.0, chainstay_bend1_offset=-20.0,
                            chainstay_bend1_radius=300.0, chainstay_bend2_offset=0.0),
    "mixed signs": dict(
        chainstay_bend1_pos=200.0, chainstay_bend1_offset=20.0, chainstay_bend1_radius=250.0,
        chainstay_bend2_pos=330.0, chainstay_bend2_offset=-22.0, chainstay_bend2_radius=250.0),
    "bend near the dropout": dict(seat_stay_bend1_pos=40.0, seat_stay_bend1_offset=25.0,
                                  seat_stay_bend1_radius=40.0)}
REAR_DROPOUTS = next(p for p in PARAMS if p.name == "rear_dropout").choices

CASES = {"defaults": defaults(),
         "B": {**defaults(), **B_BENDS},
         "B butted": {**defaults(), **B_BENDS, "ss_top_style": "butted"},
         "B wraparound": {**defaults(), **B_BENDS, "ss_top_style": "wraparound"},
         "B hellenic": {**defaults(), **B_BENDS, "layout": "hellenic"},
         **{f"dropout {style}": {**defaults(), "rear_dropout": style} for style in REAR_DROPOUTS},
         "BENT": {**defaults(), **BENT},
         # a big frame: the Side tab fits at about 0.30 px/mm, its labels 30 mm tall (FR-28)
         "tall": {**defaults(), "fork_length": 600.0, "head_tube_length": 300.0},
         # the rear tire's lines are obstacles to every label (FR-28); 60 is the default's
         "tire 20": {**defaults(), "rear_tire_width": 20.0},
         "tire 130": {**defaults(), "rear_tire_width": 130.0},
         "tire 130 hellenic": {**defaults(), "rear_tire_width": 130.0, "layout": "hellenic"},
         "tire 130 wraparound": {**defaults(), "rear_tire_width": 130.0,
                                 "ss_top_style": "wraparound"},
         **{name: {**defaults(), **changes} for name, changes in WRAPS.items()},
         **{name: {**defaults(), **changes} for name, changes in CROWDED.items()}}


def frame_of(values: dict):
    frame, problems = check(values)
    assert not problems, problems[0].message
    return frame


def side_of(values: dict) -> View:
    return side_view(frame_of(values), bb_shell_od=values["bb_shell_od"])


def rear_of(values: dict) -> list[View]:
    """[dropout_side, chainstay_true, seat_stay_true] of the design."""
    return rear_views(frame_of(values), rear_old=values["rear_old"],
                      dropout_thickness=values["dropout_thickness"],
                      ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
                      rear_dropout=values["rear_dropout"])


def texts(items) -> list[Text]:
    """Every Text of `items` (or of a View), the Marked groups flattened."""
    out = []
    for it in getattr(items, "items", items):
        if isinstance(it, Marked):
            out += texts(it.items)
        elif isinstance(it, Text):
            out.append(it)
    return out


def margin_of(view: View) -> float:
    """The margin the page draws `view` with: the bridge's, as the label rule sets it."""
    return screen_margin(view)


def px_per_mm(view: View) -> float:
    """The whole-drawing view's scale: the bbox and its margin fitted into the pane."""
    x0, y0, x1, y1 = view.bbox()
    m = margin_of(view)
    return min(PANEL[0] / (x1 - x0 + 2 * m), PANEL[1] / (y1 - y0 + 2 * m))


def enlarged(t: Text, k: float) -> list:
    """The label's box as shown at `k` px/mm: at least MIN_PX tall, about its anchor."""
    return text_box(replace(t, size=max(t.size, MIN_PX / k)))


def label_overlaps(view: View, k: float | None = None) -> list[tuple[str, str]]:
    """The pairs of labels of `view` that overlap once enlarged, at `k` px/mm (default: the
    whole-drawing view's)."""
    k = k or px_per_mm(view)
    boxes = [(t.text, enlarged(t, k)) for t in texts(view)]
    return [(a, b) for i, (a, box_a) in enumerate(boxes) for b, box_b in boxes[i + 1:]
            if pdf_tools.overlap(box_a, box_b)]


def _segments(items) -> list[tuple]:
    out = []
    for it in items:
        if isinstance(it, Marked):
            out += _segments(it.items)
        elif isinstance(it, Line):
            out.append((it.a, it.b))
        elif isinstance(it, Polyline):
            out += list(zip(it.points, it.points[1:]))
        elif isinstance(it, (Arc, Circle)):
            pts = (arc_points(it.center, it.r, it.start_deg, it.end_deg) if isinstance(it, Arc)
                   else arc_points(it.center, it.r, 0, 360))
            out += list(zip(pts, pts[1:]))
    return out


def _labeled(items, tags=()):
    """(the tags of the groups about it, outermost first, the Text) for every Text of `items`."""
    for it in items:
        if isinstance(it, Marked):
            yield from _labeled(it.items, (*tags, it.tag))
        elif isinstance(it, Text):
            yield tags, it


def near_lines(view: View, k: float, within: str) -> list[tuple[str, str, float]]:
    """(label, its innermost group's tag, gap in px) for every label inside a group whose tag
    matches the regex `within` that, enlarged at `k` px/mm, is nearer than 2 screen px to a line
    or arc of the view. A label without descenders has its ink from the baseline up."""
    lines, near = _segments(view.items), []
    for tags, t in _labeled(view.items):
        if not any(re.search(within, g) for g in tags):
            continue
        box = enlarged(t, k)
        if not set(t.text) & set("gjpqy,;()[]{}|_@"):
            # the box runs 0.25 x size below the baseline to 1 x size above: the baseline is
            # 0.2 of the way up
            lift = [(box[3][0] - box[0][0]) * 0.2, (box[3][1] - box[0][1]) * 0.2]
            box = [(box[0][0] + lift[0], box[0][1] + lift[1]),
                   (box[1][0] + lift[0], box[1][1] + lift[1]), *box[2:]]
        near += [(t.text, tags[-1], round(clearance(box, seg) * k, 2)) for seg in lines
                 if clearance(box, seg) * k < 2.0]
    return sorted(set(near))


def uncentered(items: list) -> list:
    """`items` with each in-line label's anchor of the along views' station, length and far spacing
    rows blanked: a tab centers those labels on their lines for the size it shows them at (FR-19a),
    so it differs from the printed layout in that alone, which the centering test holds."""
    out = []
    for item in items:
        if isinstance(item, Marked):
            inline = item.tag.split("Along")[-1].startswith(("Station", "Length", "SpacingFar"))
            item = Marked(item.tag, tuple(
                replace(i, at=(0.0, 0.0)) if inline and isinstance(i, Text) else i
                for i in uncentered(item.items)))
        out.append(item)
    return out
