# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDF page 2, side elevation at 1:1: FR-17, FR-18, FR-20, FR-21, FR-22.

Lengths are read back from the PDF's own content stream (pt -> mm with 72/25.4) and text
with Poppler (tests/pdf_tools.py). Expected values come from the hand-worked examples and
the published frames' inputs in tests/data/reference_frames.py, not from the drawing code.
"""

import math
import re
from pathlib import Path

import pdf_tools
import pytest
from fit import B_BENDS

from data.reference_frames import HW1, HW2, PUBLISHED_FRAMES, actual_top_tube
from sabcad import __version__
from sabcad.drawing.dims import (
    along_label,
    angle_dim,
    axle_mark,
    break_dim_lines,
    linear_dim,
    upright,
)
from sabcad.drawing.primitives import Arc, Circle, Line, Marked, Text, View, text_width
from sabcad.drawing.rear import TRUE_LABEL_GAP
from sabcad.drawing.sheet import make_pdf, title_numbers
from sabcad.outputs import check_pdf
from straight import straight_defaults
from sabcad.solve import solve

PT = 72 / 25.4
TODAY = "2026-12-01"
OUT = Path(__file__).resolve().parent.parent / "tmp" / "test-output"

WIDTH_PT = {"outline": 0.35 * PT, "center": 0.25 * PT, "dim": 0.18 * PT}  # FR-21


def _published_values(ref):
    values = dict(ref["values"], design_name=ref["name"])
    values["top_tube_length"] = actual_top_tube(values, ref["reach"], ref["stack"])
    return values


CASES = {"HW-1": dict(HW1["values"], design_name="HW-1"),
         "HW-2": dict(HW2["values"], design_name="HW-2")}
CASES.update({ref["name"]: _published_values(ref) for ref in PUBLISHED_FRAMES})
# Range ends (PRD 5.2) that change the drawing's shape: zero rake (rake dimension of zero
# length), no steerer above the head tube, no lower stack, zero BB drop, longest steerer.
for _key, _value in (("fork_rake", 0.0), ("steerer_length_above", 0.0),
                     ("lower_stack", 0.0), ("bb_drop", 0.0), ("steerer_length_above", 300.0)):
    CASES[f"HW-1 {_key}={_value:g}"] = dict(CASES["HW-1"], **{_key: _value})
# Page 2 also draws the stays along themselves (FR-19a): the designs with bends, B's (the coming
# default), on each layout and each seat stay top, which the along views dimension most.
PAGE_2_ONLY = ("B", "B Hellenic", "B wrap", "B butted")
for _name, _changes in (("B", {}), ("B Hellenic", {"layout": "hellenic"}),
                        ("B wrap", {"ss_top_style": "wraparound"}),
                        ("B butted", {"ss_top_style": "butted"})):
    CASES[_name] = dict(straight_defaults(), design_name=_name, **B_BENDS, **_changes)


def _render(values, name):
    """Solve, write the sheet to tmp/test-output/<name>.pdf; return (frame, path,
    page 2's content stream)."""
    frame = solve(values)
    data = make_pdf(frame, values, TODAY)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / (re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".pdf")
    path.write_bytes(data)
    return frame, path, pdf_tools.content_streams(data)[1]


@pytest.fixture(scope="module")
def hw1():
    return _render(CASES["HW-1"], "side-HW-1")


@pytest.fixture(scope="module")
def hw2():
    return _render(CASES["HW-2"], "side-HW-2")


# --- content-stream reader (tests/pdf_tools.py) ------------------------------------

_paths = pdf_tools.stroked_paths


def _tagged(stream, tag):
    return [p for p in _paths(stream) if tag in p[0]]


def _bb_on_page(stream):
    """The BB center on the page: the lower end of the seat tube center line."""
    [(_, _, _, pts)] = _tagged(stream, "CenterSeatTube")
    return min(pts, key=lambda p: p[1])


def _length(pts):
    return math.dist(pts[0], pts[-1])


def _circles(stream):
    """(center, radius) of every closed path whose points are all equidistant."""
    found = []
    for _, _, closed, pts in _paths(stream):
        if not closed or len(pts) < 12:
            continue
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        radii = [math.dist((cx, cy), p) for p in pts]
        if max(radii) - min(radii) < 0.01 * max(radii):
            found.append(((cx, cy), max(radii)))
    return found


def _side(node):
    return (node[0], node[2])


# --- dimension helpers (FR-18, FR-21) -------------------------------------------------


def _lines(items, style):
    return [i for i in items if isinstance(i, Line) and i.style == style]


LABEL_GAP = 3.0  # FR-18: dimension line to the nearest edge of its label (dims.LABEL_GAP)
BOX = (-0.25, 1.0)  # a label's box, in text heights about its baseline (FR-21 text, 3.5 mm)


def _label_box(t: Text):
    """The label's rotated box, from its fields: centered on its anchor along the baseline."""
    assert t.anchor == "middle"
    w = text_width(t.text, t.size)
    c, s = math.cos(math.radians(t.angle_deg)), math.sin(math.radians(t.angle_deg))
    start = (t.at[0] - c * w / 2, t.at[1] - s * w / 2)
    return pdf_tools.run_quad(start, t.angle_deg, w, t.size)


def _center(quad):
    return (sum(p[0] for p in quad) / 4, sum(p[1] for p in quad) / 4)


def _dot(p, q):
    return p[0] * q[0] + p[1] * q[1]


def test_linear_dim_aligned():
    """FR-18: an aligned dimension: its dimension line is parallel to a-b, as long as a-b,
    `offset` away on the left of a->b; the label runs along it, beyond it on that side."""
    a, b = (0.0, 0.0), (300.0, 400.0)  # length 500, left normal (-0.8, 0.6)
    items = linear_dim(a, b, 20.0, "500.0mm")
    longest = max(_lines(items, "dim"), key=lambda ln: math.dist(ln.a, ln.b))
    assert math.dist(longest.a, longest.b) == pytest.approx(500.0, abs=1e-9)
    assert longest.a == pytest.approx((-16.0, 12.0))
    [label] = [i for i in items if isinstance(i, Text)]
    assert label.text == "500.0mm"
    assert label.angle_deg == pytest.approx(math.degrees(math.atan2(4, 3)))
    # Label box entirely beyond the dimension line (left side), not crossing it.
    assert all(_dot(p, (-0.8, 0.6)) > 20.0 for p in _label_box(label))


# (a, b, offset, direction, text, line ends A and B by hand, text angle, label above?)
# "Above" is the side the text's top faces; a label longer than its span goes on the
# outer side (away from a and b) instead.
ALONG_CASES = {
    "rising, outer side is above": (
        (0, 0), (300, 400), 20, None, "500.0mm", (-16, 12), (284, 412), 53.130102, True),
    "falling to the left: turned upright, label between line and feature": (
        (0, 0), (-300, -400), 20, None, "500.0mm", (16, -12), (-284, -412), 53.130102, True),
    "vertical up, line to the right: text at 90, label left of the line": (
        (0, 0), (50, 549.9), -60, (0, 1), "Stack 549.9mm", (60, 0), (60, 549.9), 90.0, True),
    "vertical down: still 90": (
        (0, 0), (0, -70), 40, (0, -1), "70.0mm", (40, 0), (40, -70), 90.0, True),
    "horizontal to the left: 0, not 180": (
        (0, 0), (-1008.1, 0), 30, (-1, 0), "WB 1008.1mm", (0, -30), (-1008.1, -30), 0.0, True),
    # 540 long at 107 degrees from +x, offset 45 along its left normal (cos 197, sin 197).
    "seat tube slope: -73": (
        (0, 0), (540 * math.cos(math.radians(107)), 540 * math.sin(math.radians(107))), 45,
        None, "540.0mm",
        (45 * math.cos(math.radians(197)), 45 * math.sin(math.radians(197))),
        (540 * math.cos(math.radians(107)) + 45 * math.cos(math.radians(197)),
         540 * math.sin(math.radians(107)) + 45 * math.sin(math.radians(197))), -73.0, True),
    "short span, label toward the feature: moves to the outer side": (
        (0, 0), (10, 0), -15, None, "10.0mm", (0, -15), (10, -15), 0.0, False),
    "short span, label toward the feature, vertical: moves to the outer side": (
        (0, 0), (-5, 0), 40, (0, -1), "0.0mm", (40, 0), (40, 0), 90.0, False),
    "zero span, label already on the outer side: stays there": (
        (0, 0), (-400, 0), 440, (0, 1), "0.0mm", (-440, 0), (-440, 0), 90.0, True),
}


@pytest.mark.parametrize("case", list(ALONG_CASES))
def test_linear_dim_text_along_line(case):
    """FR-18 dimension text and placement: the text runs along the dimension line at its
    angle turned upright, in (-90, 90] degrees (a vertical dimension has vertical text); its
    box center lies on the line's perpendicular bisector, LABEL_GAP + half the box height
    from the line (0.05 mm), on the side the text's top faces, unless the label is longer
    than the span and that side is the feature's: then on the other side."""
    a, b, offset, direction, text, A, B, angle, above = ALONG_CASES[case]
    items = linear_dim(a, b, offset, text, direction=direction)
    [label] = [i for i in items if isinstance(i, Text)]
    assert label.text == text
    assert label.angle_deg == pytest.approx(angle, abs=1e-4)
    if math.dist(A, B) > 0:
        assert any(ln.a == pytest.approx(A, abs=0.01) and ln.b == pytest.approx(B, abs=0.01)
                   for ln in _lines(items, "dim"))
    t = math.radians(angle)
    along, up = (math.cos(t), math.sin(t)), (-math.sin(t), math.cos(t))
    mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
    center = _center(_label_box(label))
    rel = (center[0] - mid[0], center[1] - mid[1])
    assert _dot(rel, along) == pytest.approx(0, abs=0.05)
    height = (BOX[1] - BOX[0]) * label.size
    assert _dot(rel, up) == pytest.approx((1 if above else -1) * (LABEL_GAP + height / 2),
                                          abs=0.05)


@pytest.mark.parametrize("size", [3.5, 7.0])
def test_along_label_any_size(size):
    """FR-18, FR-17: the placement holds for any text size: a 7 mm label on a horizontal
    line has its box center the label gap + half its own box height above the line's
    middle, the gap growing with the text (LABEL_GAP at 3.5 mm, twice that at 7 mm)."""
    label = along_label((0, 0), (100, 0), (1, 0), (0, 1), "100.0mm", size=size)
    assert label.size == size
    center = _center(_label_box(label))
    gap = LABEL_GAP * size / 3.5
    assert center == pytest.approx((50, gap + (BOX[1] - BOX[0]) * size / 2), abs=1e-9)


@pytest.mark.parametrize("deg", [math.nextafter(-90.0, 0.0), math.nextafter(90.0, 180.0),
                                 -90.0, 90.0, 270.0, -270.0, 1e-10 - 90.0])
def test_near_vertical_reads_bottom_to_top(deg):
    """FR-18: a vertical or near-vertical line (within 1e-9 degree, e.g. one ulp off) gives
    vertical text at exactly 90 degrees, reading bottom to top, never -89.99..."""
    assert upright(deg) == 90.0


def test_near_vertical_dimension():
    """FR-18: a dimension whose direction is a hair off vertical has text at 90 degrees."""
    items = linear_dim((0, 0), (0, 70), 40, "70.0mm", direction=(1e-13, -1))
    [label] = [i for i in items if isinstance(i, Text)]
    assert label.angle_deg == 90.0


@pytest.mark.parametrize("angle", [-90.0, 90.5, 180.0, -135.0])
def test_text_never_upside_down(angle):
    """FR-18: text is never upside down: a Text's angle must lie in (-90, 90] degrees."""
    with pytest.raises(ValueError, match="upright"):
        Text((0, 0), "1.0mm", angle_deg=angle)
    assert Text((0, 0), "1.0mm", angle_deg=90.0).angle_deg == 90.0


def test_bbox_includes_rotated_text():
    """FR-21: the bounding box (and so the page size) holds rotated text. "W" (Helvetica
    0.944 em) at 10 mm, turned 90 degrees from its start: it runs up 9.44 mm, its top
    faces -x (10 mm) and its descender room +x (2.5 mm)."""
    box = View("t", [Text((0, 0), "W", size=10, angle_deg=90)]).bbox()
    assert box == pytest.approx((-10.0, 0.0, 2.5, 9.44), abs=1e-9)


def test_linear_dim_direction():
    """FR-18: a horizontal/vertical dimension (stack, reach, WB, BB drop) measures the
    projection on `direction`, with the dimension line along it."""
    items = linear_dim((0.0, 0.0), (390.0, 550.0), 600.0, "Reach 390.0mm", direction=(1, 0))
    dim_lines = [ln for ln in _lines(items, "dim")
                 if ln.a == pytest.approx((0.0, 600.0)) and ln.b == pytest.approx((390.0, 600.0))]
    assert len(dim_lines) == 1


def test_angle_dim_and_axle_mark():
    """FR-18: an angle arc at the vertex with its label outside, horizontal; axle mark =
    r 3 mm circle and a 10 mm cross."""
    items = angle_dim((10.0, 20.0), 108.0, 180.0, 50.0, "72.0°")
    [arc] = [i for i in items if isinstance(i, Arc)]
    assert (arc.center, arc.r, arc.start_deg, arc.end_deg) == ((10.0, 20.0), 50.0, 108.0, 180.0)
    [label] = [i for i in items if isinstance(i, Text)]
    assert label.angle_deg == 0  # FR-18: angle labels stay horizontal
    xmin, ymin, xmax, ymax = View("t", [label]).bbox()
    corners = [(x, y) for x in (xmin, xmax) for y in (ymin, ymax)]
    assert min(math.dist(c, (10.0, 20.0)) for c in corners) > 50.0
    mark = axle_mark((5.0, 7.0))
    [circle] = [i for i in mark if isinstance(i, Circle)]
    assert (circle.center, circle.r) == ((5.0, 7.0), 3.0)
    cross = [i for i in mark if isinstance(i, Line)]
    assert sorted(math.dist(ln.a, ln.b) for ln in cross) == pytest.approx([10.0, 10.0])
    assert all(((ln.a[0] + ln.b[0]) / 2, (ln.a[1] + ln.b[1]) / 2) == pytest.approx((5.0, 7.0))
               for ln in cross)


# --- FR-18 labels -----------------------------------------------------------------------


def dim_labels(stream) -> dict:
    """{Dim group tag: its label's text}, read from the page's content stream. The along views'
    dimensions (Dim*Along*, on page 2 beside the side view) are left out: tests/test_along.py
    checks their labels."""
    out = {}
    for tags, text, _, _, _ in pdf_tools.text_runs(stream):
        tag = next((t for t in reversed(tags) if t.startswith("Dim")), None)
        if tag is None or "Along" in tag:
            continue  # title block and ruler, the along views' dimensions
        assert tag not in out, tag
        out[tag] = text
    return out


# FR-18 label text: lengths "<value>mm" with no name where the position says what they
# are; "Stack", "Reach", "WB" prefixes; angles "<value>°". HW-1's values by hand.
SIDE_LABELS_HW1 = {
    "DimSeatAngle": "73.0°", "DimHeadAngle": "72.0°", "DimSeatTube": "540.0mm",
    "DimTopTube": "550.0mm", "DimHeadTube": "140.0mm", "DimChainstay": "420.0mm",
    "DimBbDrop": "70.0mm", "DimFork": "370.0mm", "DimRake": "45.0mm",
    "DimStack": "Stack 549.9mm", "DimReach": "Reach 390.8mm", "DimWheelbase": "WB 1008.1mm",
}
# Labels a reader (pdftotext) reads whole: horizontal or vertical text.
SIDE_READ_WHOLE = ("DimSeatAngle", "DimHeadAngle", "DimBbDrop", "DimStack", "DimReach",
                   "DimWheelbase")


def test_side_labels(hw1):
    """FR-18: page 2 carries every required dimension and angle, labeled exactly as FR-18
    says, with HW-1's values (from the content stream); the horizontal and vertical ones
    read so in pdftotext too."""
    _, path, stream = hw1
    assert dim_labels(stream) == SIDE_LABELS_HW1
    text = pdf_tools.text(path, page=2)
    for tag in SIDE_READ_WHOLE:
        assert SIDE_LABELS_HW1[tag] in text, tag


@pytest.mark.parametrize("ref", PUBLISHED_FRAMES, ids=lambda r: r["name"])
def test_side_labels_published(ref):
    """FR-18: every required label of a published frame. Input-valued labels show its
    chart inputs (TT: the actual top tube that reproduces the chart's reach and stack);
    stack and reach the chart values; WB the solved wheelbase, and the published one
    within 1 mm where the chart gives it."""
    values = CASES[ref["name"]]
    frame, _, stream = _render(values, "side-" + ref["name"])
    v = ref["values"]
    assert dim_labels(stream) == {
        "DimSeatAngle": f"{v['seat_angle']:.1f}°", "DimHeadAngle": f"{v['head_angle']:.1f}°",
        "DimSeatTube": f"{v['seat_tube_length']:.1f}mm",
        "DimTopTube": f"{values['top_tube_length']:.1f}mm",
        "DimHeadTube": f"{v['head_tube_length']:.1f}mm",
        "DimChainstay": f"{v['chainstay_length']:.1f}mm", "DimBbDrop": f"{v['bb_drop']:.1f}mm",
        "DimFork": f"{v['fork_length']:.1f}mm", "DimRake": f"{v['fork_rake']:.1f}mm",
        "DimStack": f"Stack {ref['stack']:.1f}mm", "DimReach": f"Reach {ref['reach']:.1f}mm",
        "DimWheelbase": f"WB {frame.numbers['wheelbase']:.1f}mm"}
    if "wheelbase" in ref["published"]:
        wb = float(re.fullmatch(r"WB (\d+\.\d)mm", dim_labels(stream)["DimWheelbase"])[1])
        assert wb == pytest.approx(ref["published"]["wheelbase"], abs=1.0)


# --- FR-18 dimension text along its line, read back from the content stream -----------

TICK = 3.0  # the oblique tick across each end of a dimension line (dims.TICK)
VERTICAL = {"DimStack", "DimBbDrop", "DimOld", "DimCsDropout", "DimSsDropout", "DimCsBb",
            "DimSsTop"}


def _upright(deg: float) -> float:
    """An angle turned to (-90, 90] degrees: how text along that line reads upright."""
    while deg <= -90:
        deg += 180
    while deg > 90:
        deg -= 180
    return deg


def dimension_of(paths, tick: float = TICK):
    """A linear dimension's line ends A, B and unit direction, and the side (unit normal)
    its features are on, from its stroked paths: ticks are the `tick` mm segments whose
    midpoints are the line's ends; the rest, extension lines (or pieces of them, where they
    are broken behind another label), run from the features to just past the line. Pieces
    of the dimension line itself lie on A-B. None for an angle dimension (no ticks)."""
    segs = [pts for pts in paths if len(pts) == 2]
    ticks = [s for s in segs if math.dist(*s) == pytest.approx(tick, abs=0.01)]
    if not ticks:
        return None
    assert len(ticks) == 2
    A, B = (((s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2) for s in ticks)
    ext = [s for s in segs if s not in ticks and math.dist(*s) > 0.01
           and not (min(math.dist(s[0], A), math.dist(s[0], B)) < 1e-3
                    and min(math.dist(s[1], A), math.dist(s[1], B)) < 1e-3)]
    if math.dist(A, B) > 1e-6:
        u = ((B[0] - A[0]) / math.dist(A, B), (B[1] - A[1]) / math.dist(A, B))
        ext = [s for s in ext  # not a piece of the dimension line
               if max(abs((p[0] - A[0]) * u[1] - (p[1] - A[1]) * u[0]) for p in s) > 1e-3]
    else:  # zero span: the extension lines run square to the dimension line
        (p, q) = ext[0]
        u = ((q[1] - p[1]) / math.dist(p, q), -(q[0] - p[0]) / math.dist(p, q))
    n = (-u[1], u[0])
    far = [max(s, key=lambda p: abs(_dot((p[0] - A[0], p[1] - A[1]), n))) for s in ext]
    feature = [_dot((p[0] - A[0], p[1] - A[1]), n) for p in far]
    assert feature and (all(f > 0 for f in feature) or all(f < 0 for f in feature))
    sign = 1 if feature[0] > 0 else -1
    return A, B, u, (sign * n[0], sign * n[1])


# The dimensions of a stay's true-length views (their strips and bend-plane views), whose labels
# keep TRUE_LABEL_GAP from the line, not LABEL_GAP (PRD FR-18, FR-28).
TRUE_VIEW_DIM = re.compile(r"^Dim(SeatStay|Chainstay)(True|Developed|Tip|BendPos\d|BendOffset\d|RingSpan)$")


def check_dimension_text(stream) -> int:
    """FR-18: every linear dimension's label (in its Dim group) runs at its line's angle
    turned upright (0.01 degree), vertical dimensions at 90; its box center is on the line's
    perpendicular bisector, the label gap + half the box height from the line (0.05 mm), on
    the side the text's top faces, or, when the label is longer than the span and that
    side holds the features, on the other side. Angle labels are horizontal. Returns the
    number of linear dimensions checked.

    Ticks and the label gap are TICK and LABEL_GAP for 3.5 mm text and grow with the text
    (FR-17), so on any page they are read from the label's own size. The along views'
    dimensions (Dim*Along*) are not checked here: their labels are placed by their own rule,
    which tests/test_along.py checks."""
    groups: dict = {}
    for tags, _, _, pts in pdf_tools.stroked_paths(stream):
        tag = next((t for t in reversed(tags) if t.startswith("Dim")), None)
        if tag:
            groups.setdefault(tag, []).append(pts)
    checked = 0
    for tags, text, size, origin, angle in pdf_tools.text_runs(stream):
        tag = next((t for t in reversed(tags) if t.startswith("Dim")), None)
        if tag is None or "Along" in tag:
            continue  # title block and ruler, the along views' dimensions
        k = size / 3.5  # FR-17: ticks and gaps grow with the text
        tick, gap = TICK * k, LABEL_GAP * k
        if TRUE_VIEW_DIM.match(tag):  # a stay's true-length view: room for the enlarged label
            gap = TRUE_LABEL_GAP * k
        dim = dimension_of(groups.get(tag, []), tick)  # a flat stay's angle: a label only
        if dim is None:
            assert tag.endswith("Angle"), tag
            assert angle == pytest.approx(0, abs=1e-9), tag
            continue
        A, B, u, feature = dim
        line_angle = _upright(math.degrees(math.atan2(u[1], u[0])))
        assert -90 < angle <= 90, tag
        assert angle == pytest.approx(line_angle, abs=0.01), tag
        if tag in VERTICAL:
            assert angle == pytest.approx(90, abs=1e-9), tag
        w = text_width(text, size)
        center = _center(pdf_tools.run_quad(origin, angle, w, size))
        mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
        rel = (center[0] - mid[0], center[1] - mid[1])
        t = math.radians(angle)
        along, up = (math.cos(t), math.sin(t)), (-math.sin(t), math.cos(t))
        assert _dot(rel, along) == pytest.approx(0, abs=0.05), tag
        away = (gap + (BOX[1] - BOX[0]) * size / 2)
        moves = w > math.dist(A, B) and _dot(up, feature) > 0
        assert _dot(rel, up) == pytest.approx(-away if moves else away, abs=0.05), tag
        checked += 1
    return checked


@pytest.mark.parametrize("name", list(CASES))
def test_chainstay_dimension_clear_of_bb_line(name):
    """FR-18 placement: the chainstay dimension line is at least 40 mm from the chainstay's
    center line (both ends), and its label's top is at least 3 mm below BB height, clear of
    the BB drop dimension's extension line, which runs back from the BB at that height."""
    _, _, stream = _render(CASES[name], "side-" + name)
    A, B, _, _ = dimension_of([pts for tags, _, _, pts in _paths(stream)
                               if "DimChainstay" in tags])
    [(_, _, _, stay)] = _tagged(stream, "CenterChainstay")
    (x0, y0), (x1, y1) = stay[0], stay[-1]
    length = math.dist(stay[0], stay[-1])
    n = (-(y1 - y0) / length, (x1 - x0) / length)
    for end in (A, B):
        assert abs(_dot((end[0] - x0, end[1] - y0), n)) >= 40.0 - 1e-3, end
    _, bb_y = _bb_on_page(stream)
    [(_, top)] = [(t, max(y for _, y in quad)) for t, quad in label_quads(stream, shrink=0)
                  if t == dim_labels(stream)["DimChainstay"]]
    assert top <= bb_y - 3.0 + 1e-3


@pytest.mark.parametrize("name", list(CASES))
def test_side_dimension_text_along_line(name):
    """FR-18 dimension text and placement on page 2, for every case (check_dimension_text):
    all ten linear dimensions are checked."""
    _, _, stream = _render(CASES[name], "side-" + name)
    assert check_dimension_text(stream) == 10


def test_vertical_label_where_a_reader_finds_it(hw1):
    """FR-18, FR-21: a reader (pdftotext -bbox) finds the vertical Stack label left of its
    dimension line, between LABEL_GAP and LABEL_GAP + its box height from it, and centered
    on the line's middle (0.5 mm)."""
    _, path, stream = hw1
    [(A, B, _, _)] = [dimension_of([pts for tags, _, _, pts in pdf_tools.stroked_paths(stream)
                                  if "DimStack" in tags])]
    words = [box for w, box in pdf_tools.word_quads(path, page=2, shrink=0)
             if w in ("Stack", "549.9mm")
             and box[2][1] - box[0][1] > box[2][0] - box[0][0]]  # read as vertical text
    assert len(words) == 2
    xs = [p[0] for box in words for p in box]
    ys = [p[1] for box in words for p in box]
    assert A[0] == pytest.approx(B[0], abs=1e-6)
    assert A[0] - (LABEL_GAP + 1.25 * 3.5) - 0.2 <= min(xs) and max(xs) <= A[0] - LABEL_GAP
    assert (min(ys) + max(ys)) / 2 == pytest.approx((A[1] + B[1]) / 2, abs=0.5)


def test_title_block(hw1):
    """FR-20: page 2 has the title block (name, date, layout, version, derived numbers),
    the ruler note, and the sheet is a valid four-page PDF (FR-17)."""
    _, path, _ = hw1
    check_pdf(path, 4)
    text = pdf_tools.text(path, page=2)
    for s in ("HW-1", f"Date: {TODAY}", "Layout: diamond", f"Sketch-A-Bike CAD {__version__}",
              "Print at 100 % / actual size", "Trail", "63.2", "Front center", "598.1"):
        assert s in text, s


def test_title_block_3d_stay_lengths(hw1):
    """FR-20, PRD 5.3 tube_length: the title block's stay and blade lengths are the true 3D
    tube lengths and say so, so they cannot be confused with the mid-plane CS and Fork
    dimensions on the drawing (HW-1: CS 420.0 vs chainstay tube 421.9)."""
    _, path, _ = hw1
    text = pdf_tools.text(path, page=2)
    for label, value in (("Chainstay tube, true 3D", "421.9"),
                         ("Seat stay tube, true 3D", f"{HW1['seat_stay_length_3d']:.1f}"),
                         ("Fork blade tube, true 3D", "370.3")):
        assert re.search(re.escape(label) + r"\s+" + re.escape(value), text), label
    for ambiguous in ("Chainstay length", "Seat stay length", "Fork blade length"):
        assert ambiguous not in text, ambiguous


def test_title_block_chainstay_spacing_at_bb(hw1):
    """PRD 5.3, FR-20: the derived chainstay spacing at the BB is in the title block as
    "Chainstay spacing at BB", right after the chainstay tube length (HW-1 hand value
    47.992, from cs_inset_bb -2.98)."""
    _, path, _ = hw1
    text = pdf_tools.text(path, page=2)
    assert re.search(r"Chainstay spacing at BB\s+" + re.escape(f"{HW1['cs_spacing_bb']:.1f}"),
                     text)
    labels = list(title_numbers(solve(HW1["values"]).numbers))
    assert labels.index("Chainstay spacing at BB") == labels.index(
        "Chainstay tube, true 3D") + 1


def test_title_block_seat_stay_top_numbers(hw1):
    """FR-5a, FR-20, FR-21: the seat stays' spacing at the top and their overlap are in the
    title block of every page, as in the numbers panel (HW-1: 28.6 and 8.0, the defaults'
    overlap): the band grows by rows to hold them. The length to tip is dimensioned on
    page 3 only, so neither lists it."""
    numbers = solve(HW1["values"]).numbers
    assert {"ss_spacing_top", "ss_overlap", "seat_stay_tip"} <= set(numbers)
    listed = title_numbers(numbers)
    assert listed["Seat stay spacing at top"] == pytest.approx(28.6)
    assert listed["Seat stay overlap"] == pytest.approx(8.0)
    assert "seat_stay_tip" not in listed and "Seat stay length to tip" not in listed
    _, path, _ = hw1
    for page in (1, 2, 3):
        text = pdf_tools.text(path, page=page)
        assert re.search(r"Seat stay spacing at top\s+28\.6", text), page
        assert re.search(r"Seat stay overlap\s+8\.0", text), page


def test_title_block_one_down_tube_row(hw1):
    """FR-20, PRD 5.3: the down tube appears once, as "Down tube length"
    with down_tube_length (HW-1 hand value 615.402), not again as "Down tube c-c"."""
    _, path, _ = hw1
    text = pdf_tools.text(path, page=2)
    assert len(re.findall(r"Down tube length\s+615\.4", text)) == 1
    assert text.count("Down tube") == 1


# --- FR-22 scale ------------------------------------------------------------------------


def test_side_scale(hw1):
    """FR-22: the top tube center line, in PDF units, equals tube_length:top_tube."""
    frame, _, stream = hw1
    [(_, _, _, pts)] = _tagged(stream, "CenterTopTube")
    assert _length(pts) == pytest.approx(frame.numbers["tube_length:top_tube"], abs=0.01)
    assert _length(pts) == pytest.approx(550.0, abs=0.01)  # HW-1 input


@pytest.mark.parametrize("name", list(CASES))
def test_every_center_line_scale(name):
    """FR-22: every mid-plane tube and both fork blades and stays (projected to the side
    view) are drawn at their model length within 0.01 mm."""
    frame, _, stream = _render(CASES[name], "side-" + name)
    n = frame.nodes
    expected = {
        "CenterTopTube": [frame.numbers["tube_length:top_tube"]],
        "CenterDownTube": [frame.numbers["tube_length:down_tube"]],
        "CenterSeatTube": [frame.numbers["tube_length:seat_tube"]],
        "CenterHeadTube": [frame.numbers["tube_length:head_tube"]],
    }
    for tag, a, b in (("CenterChainstay", "cs_bb", "cs_dropout"),
                      ("CenterSeatStay", "ss_top", "ss_dropout"),
                      ("CenterForkBlade", "fork_crown", "fork_dropout")):
        expected[tag] = [math.dist(_side(n[f"{a}_{s}"]), _side(n[f"{b}_{s}"])) for s in "lr"]
    if CASES[name].get("ss_top_style") == "wraparound":
        # One tube round the seat tube, from dropout to dropout (FR-5a): not a straight run from
        # the top node, so its length is checked in tests/test_wrap_render.py.
        del expected["CenterSeatStay"]
    for tag, lengths in expected.items():
        [(_, width, _, pts)] = _tagged(stream, tag)
        assert width == pytest.approx(WIDTH_PT["center"], abs=1e-3), tag
        for length in lengths:
            assert _length(pts) == pytest.approx(length, abs=0.01), tag

    # Steering axis beyond the head tube: crown race -> head tube bottom (lower_stack)
    # ends at the head tube center line's bottom; head tube top -> steerer top
    # (steerer_length_above) starts at its top. Skipped when the input is zero.
    [(_, _, _, ht)] = _tagged(stream, "CenterHeadTube")
    ht_bottom, ht_top = sorted((ht[0], ht[-1]), key=lambda p: p[1])
    axis = _tagged(stream, "SteeringAxis")
    for _, width, _, _ in axis:
        assert width == pytest.approx(WIDTH_PT["center"], abs=1e-3)
    segments = [(a, b) for _, _, _, pts in axis for a, b in zip(pts, pts[1:])]
    for end, key in ((ht_bottom, "lower_stack"), (ht_top, "steerer_length_above")):
        expected_length = CASES[name][key]
        if expected_length == 0:
            continue
        touching = [s for s in segments
                    if min(math.dist(end, p) for p in s) < 0.01 and math.dist(*s) > 1e-6]
        assert len(touching) == 1, key
        assert math.dist(*touching[0]) == pytest.approx(expected_length, abs=0.01), key


def test_hellenic_side(hw2):
    """FR-18, PRD 5.4: HW-2 renders and its seat stay center line ends at the hand-worked
    Hellenic junction (on the top tube), not on the seat tube."""
    _, path, stream = hw2
    check_pdf(path, 4)
    assert "Layout: hellenic" in pdf_tools.text(path, page=2)
    bx, by = _bb_on_page(stream)
    jx, jz = HW2["seat_stay_junction"]
    [(_, _, _, pts)] = _tagged(stream, "CenterSeatStay")
    ends = [(x - bx, y - by) for x, y in (pts[0], pts[-1])]
    assert min(math.dist(e, (jx, jz)) for e in ends) < 0.01
    rx, rz = HW2["nodes"]["rear_axle"]
    assert min(math.dist(e, (rx, rz)) for e in ends) < 0.01


# --- FR-18 content ---------------------------------------------------------------------


@pytest.mark.parametrize("tapered", [False, True])
@pytest.mark.parametrize("name", ["HW-1", "HW-2"])
def test_outlines_at_od(name, tapered):
    """FR-18: each drawn tube has two outline lines parallel to its center line at
    +-OD/2 (0.01 mm); the fork blade and stays are drawn in projection at their OD. The
    default stays taper (PRD 5.2), and with them each also has two parallel lines at +-the
    end diameter/2, between the dropout node and the tube end; the HW cases are straight, so
    `tapered` puts the default stay tapers on them."""
    values = CASES[name]
    stays = {k: v for k, v in straight_defaults().items() if k.startswith(("seat_stay_taper",
                                                                  "chainstay_taper"))}
    if tapered:
        values = dict(values, **stays)
    frame, _, stream = _render(values, "side-" + name + ("-tapered" if tapered else ""))
    od = {"TopTube": values["top_tube_od"], "DownTube": values["down_tube_od"],
          "SeatTube": values["seat_tube_od"], "HeadTube": values["head_tube_od"],
          "Chainstay": values["chainstay_od"], "SeatStay": values["seat_stay_od"],
          "ForkBlade": values["fork_blade_od"]}
    end_od = {"Chainstay": values["chainstay_taper_od"], "SeatStay": values["seat_stay_taper_od"]}
    for tube, d in od.items():
        [(_, _, _, center)] = _tagged(stream, "Center" + tube)
        (x0, y0), (x1, y1) = center[0], center[-1]
        length = math.dist(center[0], center[-1])
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        offsets = []
        for _, width, _, pts in _tagged(stream, "Outline" + tube):
            assert width == pytest.approx(WIDTH_PT["outline"], abs=1e-3), tube
            (ax, ay), (bx, by) = pts[0], pts[-1]
            # parallel to the center line within the stream's rounding (1e-4 pt, 4e-5 mm a coordinate)
            if len(pts) != 2 or abs((bx - ax) * uy - (by - ay) * ux) > 2e-4:
                continue  # not parallel: an end cap
            da = (ax - x0) * -uy + (ay - y0) * ux
            db = (bx - x0) * -uy + (by - y0) * ux
            assert da == pytest.approx(db, abs=0.01), tube
            offsets.append(da)
        want = [-d / 2, d / 2]
        if tapered and tube in end_od:
            want = sorted(want + [-end_od[tube] / 2, end_od[tube] / 2])
        assert sorted(offsets) == pytest.approx(want, abs=0.01), tube


def test_axle_marks(hw1):
    """FR-18: an axle mark (r = 3 mm circle and a 10 mm cross) at each axle, at the
    hand-worked axle positions."""
    _, _, stream = hw1
    bx, by = _bb_on_page(stream)
    marks = [(c, r) for c, r in _circles(stream) if r == pytest.approx(3.0, abs=0.01)]
    assert len(marks) == 2
    lines = [pts for _, _, closed, pts in _paths(stream) if not closed and len(pts) == 2]
    for axle in ("rear_axle", "front_axle"):
        ax, az = HW1["nodes"][axle]
        center = (bx + ax, by + az)
        assert any(math.dist(c, center) < 0.01 for c, _ in marks), axle
        cross = [p for p in lines if _length(p) == pytest.approx(10.0, abs=0.01)
                 and math.dist(((p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2),
                               center) < 0.01]
        assert len(cross) == 2, axle


def test_no_wheels(hw1):
    """FR-18, FR-4: no wheels drawn: no circle on page 2 has a radius over 50 mm."""
    _, _, stream = hw1
    circles = _circles(stream)
    assert circles  # the check is not vacuous: axle marks and BB shell are circles
    assert max(r for _, r in circles) <= 50.0


def test_line_weights(hw1):
    """FR-21: outlines 0.35 mm, center lines 0.25 mm dash-dot, dimensions 0.18 mm."""
    _, _, stream = hw1
    widths = {float(w) for w in re.findall(r"([\d.]+) w\b", stream)}
    for style in ("outline", "center", "dim"):
        assert any(w == pytest.approx(WIDTH_PT[style], abs=1e-3) for w in widths), style
    for tags, width, _, _ in _paths(stream):
        if any(t.startswith("Dim") for t in tags):
            assert width == pytest.approx(WIDTH_PT["dim"], abs=1e-3), tags
        elif any(t.startswith("Center") for t in tags):
            assert width == pytest.approx(WIDTH_PT["center"], abs=1e-3), tags
        elif any(t.startswith("Outline") for t in tags):
            assert width == pytest.approx(WIDTH_PT["outline"], abs=1e-3), tags
    assert re.search(r"0\.7087 w \[[\d. ]+\] 0 d", stream)  # center lines are dashed


# --- legibility (FR-18) -----------------------------------------------------------------


_overlap = pdf_tools.overlap


def _tube_quads(frame, values, origin, k: float = 1.0):
    """Side-view body of every tube (center line +- OD/2) on the page, mm, for a drawing
    at scale k (1/N on the overview) whose BB is at `origin`."""
    n = frame.nodes
    bodies = [("st_tt", "tt_ht", "top_tube_od"), ("bb", "dt_ht", "down_tube_od"),
              ("bb", "seat_tube_top", "seat_tube_od"),
              ("head_tube_bottom", "head_tube_top", "head_tube_od"),
              ("bb", "rear_axle", "chainstay_od"), ("ss_top", "rear_axle", "seat_stay_od"),
              ("crown_race", "front_axle", "fork_blade_od"),
              ("head_tube_top", "steerer_top", "steerer_od")]
    quads = []
    for a, b, od in bodies:
        (ax, az), (bx, bz) = _side(n[a]), _side(n[b])
        length = math.dist((ax, az), (bx, bz))
        if length == 0:  # e.g. no steerer above the head tube
            continue
        nx, nz = -(bz - az) / length * values[od] / 2, (bx - ax) / length * values[od] / 2
        quads.append([(origin[0] + k * x, origin[1] + k * z) for x, z in (
            (ax + nx, az + nz), (bx + nx, bz + nz), (bx - nx, bz - nz), (ax - nx, az - nz))])
    r = values["bb_shell_od"] / 2  # BB shell as its bounding square
    quads.append([(origin[0] + k * x, origin[1] + k * z)
                  for x, z in ((-r, -r), (r, -r), (r, r), (-r, r))])
    return quads


def label_quads(stream, shrink: float = 0.2) -> list:
    """(text, box corners in mm) of every text run on the page: its box along its baseline,
    from the content stream's text position and angle, as long as its Helvetica advance
    width (primitives.text_width, which test_pdf checks against pdftotext), shrunk by
    `shrink` mm. Poppler's word boxes do not serve: it splits slanted text into pieces."""
    return [(text, pdf_tools.run_quad(origin, angle, text_width(text, size), size, shrink))
            for _, text, size, origin, angle in pdf_tools.text_runs(stream)]


DIM_WIDTH_PT = 0.18 * PT  # FR-21: dimension style


def check_breaks(stream, clear: float = 1.0) -> int:
    """FR-18: no dimension-style path (dimension, extension and tick lines, angle arcs and
    rays, axle marks: 0.18 mm wide) passes through the box of another group's label (group:
    the outermost marked-content tag; the title block has none), grown by `clear` mm on
    every side. Returns the number of dimension-style paths checked."""
    labels = [(tags[0] if tags else None, text,
               pdf_tools.run_quad(origin, angle, text_width(text, size), size, -clear))
              for tags, text, size, origin, angle in pdf_tools.text_runs(stream)]
    checked = 0
    for tags, width, closed, pts in pdf_tools.stroked_paths(stream):
        if abs(width - DIM_WIDTH_PT) > 1e-3:
            continue
        group = tags[0] if tags else None
        segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
        for label_group, text, quad in labels:
            if label_group != group:
                for seg in segs:
                    assert not pdf_tools.overlap(quad, list(seg)), (text, tags)
        checked += 1
    return checked


def test_break_dim_lines():
    """FR-18: a dimension or extension line is broken where it would pass behind another
    group's label, leaving BREAK_CLEAR (1.2 mm at 3.5 mm text, scaled with the text) clear
    around the label's box; a line of the label's own group, and outlines and center lines,
    are never broken."""
    label = Text((50, 0), "WB", anchor="middle")  # box x 46.5..53.5, y -0.875..3.5
    x0, x1 = 50 - text_width("WB") / 2 - 1.2, 50 + text_width("WB") / 2 + 1.2
    across = [Line((0, 1), (100, 1), style) for style in ("dim", "center", "outline")]
    own = Marked("DimC", [Line((0, 21), (100, 21), "dim"), Text((50, 20), "WB", anchor="middle")])
    broken = break_dim_lines([Marked("DimA", [label]), Marked("DimB", across), own])
    assert broken[0] == Marked("DimA", [label])
    assert broken[1].items == (Line((0, 1), (x0, 1), "dim"), Line((x1, 1), (100, 1), "dim"),
                               *across[1:])
    assert [ln.a[0] for ln in broken[1].items[:2]] == pytest.approx([0, x1], abs=1e-9)
    assert [ln.b[0] for ln in broken[1].items[:2]] == pytest.approx([x0, 100], abs=1e-9)
    assert broken[2] == own  # its line runs through its own label only: not broken
    big = Text((50, 0), "WB", size=7.0, anchor="middle")  # twice the text: twice the clear
    [piece, _] = break_dim_lines([Marked("DimA", [big]),
                                  Marked("DimB", [Line((0, 1), (100, 1), "dim")])])[1].items
    assert piece.b[0] == pytest.approx(50 - text_width("WB", 7.0) / 2 - 2.4, abs=1e-9)


@pytest.mark.parametrize("name", list(CASES))
def test_text_clear(name):
    """FR-18 legibility: no label or other text on page 2 overlaps another, a tube body, or
    any drawn line (the texts' rotated boxes, shrunk 0.2 mm, vs the content stream). This
    is the 3.5 mm collision guard for rotated labels."""
    values = CASES[name]
    frame, _, stream = _render(values, "side-" + name)
    words = label_quads(stream)
    for i, (wa, a) in enumerate(words):
        for wb, b in words[i + 1:]:
            assert not _overlap(a, b), (wa, wb)
    for word, box in words:
        for quad in _tube_quads(frame, values, _bb_on_page(stream)):
            assert not _overlap(box, quad), (word, "tube")
        for tags, _, closed, pts in _paths(stream):
            segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
            for seg in segs:
                assert not _overlap(box, list(seg)), (word, tags)


@pytest.mark.parametrize("name", list(CASES))
def test_side_lines_break_behind_labels(name):
    """FR-18: on page 2 no dimension or extension line passes behind another dimension's
    label: each is broken there, leaving at least 1 mm clear around the label's box."""
    _, _, stream = _render(CASES[name], "side-" + name)
    assert check_breaks(stream) > 30
