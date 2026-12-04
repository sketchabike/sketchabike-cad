# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDF page 3, rear triangle: FR-17, FR-19, FR-20, FR-21, FR-22.

Page 3 holds a top-down plan (model x -> x, y -> y) and true-length views of the left
chainstay and left seat stay, each drawn in the vertical plane through the stay. Lengths
and angles are read back from page 3's own content stream (pt -> mm with 72/25.4) and text
with Poppler (tests/pdf_tools.py). Expected values come from the hand-worked examples in
tests/data/reference_frames.py and the design inputs, not from the drawing code.
"""

import math
import re
from pathlib import Path

import pdf_tools
import pytest
from dropout_frames import STRAIGHT_STAYS

from data.reference_frames import HW1, HW2
from sabcad import __version__
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.primitives import Circle, Line, text_width
from sabcad.drawing.rear import rear_views
from sabcad.outputs import check_pdf
from sabcad.params import defaults
from sabcad.solve import solve
from sabcad.validate import check
from test_side_page import CASES as SIDE_CASES
from test_side_page import (check_breaks, check_dimension_text, dim_labels, dimension_of,
                            label_quads)
from test_stay_tops import RECEIVER, _oracle_tip

PT = 72 / 25.4
TODAY = "2026-12-01"
OUT = Path(__file__).resolve().parent.parent / "tmp" / "test-output"
WIDTH_PT = {"outline": 0.35 * PT, "centre": 0.25 * PT, "dim": 0.18 * PT}  # FR-21

# Page-1 cases plus range ends (PRD 5.2) that change the rear page's shape: narrow and
# wide spacings, the narrowest and widest O.L.D., the thickest dropout, the widest shell, a seat stay
# junction close to the BB (diamond) and at both ends of the top tube (Hellenic).
CASES = dict(SIDE_CASES)
for _name, _base, _changes in (
        # FR-5a: the spacing at the top is derived, 28.6 + 16 - 2 x overlap: overlap 17.3
        # gives the narrow spacing 10 (the stays cross, warned), overlap 1 with both ODs at
        # their range end the widest, 60 + 60 - 2 = 118.
        ("ss_overlap=17.3", "HW-1", {"ss_overlap": 17.3}),
        ("ss_overlap=1", "HW-1", {"ss_overlap": 1.0, "seat_tube_od": 60.0,
                                  "seat_stay_od": 60.0}),
        # PRD 5.4: the largest reachable inset (9.29 with HW-1's stays, which touch at
        # 9.295), so the narrowest chainstay spacing at the BB, about 22.2.
        ("cs_inset_bb=9.29", "HW-1", {"cs_inset_bb": 9.29}),
        # FR-5/FR-11: the narrowest O.L.D. with the stay ends on the plates' inner faces,
        # and the widest O.L.D. with the stay spacings at their range end.
        ("rear_old=90", "HW-1", {"cs_spacing_dropout": 90.0, "ss_spacing_dropout": 90.0,
                                 "rear_old": 90.0}),
        ("rear_old=200", "HW-1", {"rear_old": 200.0, "cs_spacing_dropout": 200.0,
                                  "ss_spacing_dropout": 200.0}),
        ("dropout_thickness=20", "HW-1", {"dropout_thickness": 20.0}),
        # The widest, largest shell with the largest overhang (range ends): the derived
        # spacing at the BB, about 138.5, is wider than the shell and than the stays'
        # spacing at the dropout.
        ("bb_shell_width=120", "HW-1", {"bb_shell_width": 120.0, "cs_inset_bb": -20.0,
                                        "bb_shell_od": 60.0}),
        ("seat_stay_offset=300", "HW-1", {"seat_stay_offset": 300.0}),
        # FR-5: offset 0 puts the stay tops on the seat tube axis, so they clear it only
        # when spacing / 2 >= (28.6 + 16) / 2, and still overlap the top tube: spacing 45
        # with a 31.8 top tube, overlap (31.8 + 16 - 45) / 2 = 1.4 (FR-5a).
        ("hellenic_offset=0", "HW-2", {"hellenic_offset": 0.0, "ss_overlap": 1.4,
                                       "top_tube_od": 31.8}),
        ("hellenic_offset=300", "HW-2", {"hellenic_offset": 300.0})):
    CASES[f"{_base} {_name}"] = dict(SIDE_CASES[_base], **_changes)
# FR-5a: the seat stay tops page 3 is drawn for, on both layouts, the PRD defaults otherwise:
# the defaults (capped, square, overlap 8), the cap tilted +30 degrees with overlap 2 (the
# lower edge's tip clear of the tube), tilted -30 degrees, and butted with overlap 12.
STAY_TOPS = {"defaults": {},
             "capped +30 ss_overlap=2": {"ss_overlap": 2.0, "ss_cap_angle": 30.0},
             "capped -30": {"ss_cap_angle": -30.0},
             "butted ss_overlap=12": {"ss_top_style": "butted", "ss_overlap": 12.0}}
STAY_TOP_CASES = {f"{layout} {name}": dict(defaults(), layout=layout,
                                           design_name=f"{layout} {name}", **changes)
                  for layout in ("diamond", "hellenic") for name, changes in STAY_TOPS.items()}
CASES.update(STAY_TOP_CASES)
# FR-5a, FR-18: a tip on the mitre. At overlap 12 the -30 degree cap's far corner is inside
# the seat tube, so the mitre cuts the tip back short of it (tests/test_solids.py,
# ORACLE_TIP_12_MINUS_30).
MITRE_TIP = "diamond capped -30 ss_overlap=12"
CASES[MITRE_TIP] = dict(defaults(), design_name=MITRE_TIP, ss_overlap=12.0, ss_cap_angle=-30.0)
STYLES = ("vertical_hanger", "vertical", "track", "plate")
# FR-19: the dropout view is drawn for each rear style, and for a narrow stay angle.
for _name, _changes in (
        ("diamond hanger", {}),
        ("diamond vertical", {"rear_dropout": "vertical"}),
        ("diamond track", {"rear_dropout": "track"}),
        ("diamond plate", {"rear_dropout": "plate"}),
        ("hellenic track", {"layout": "hellenic", "rear_dropout": "track"}),
        # chainstay 520 long, 30 OD; seat stay 25 OD, offset 200: theta 36.971 degrees
        ("narrow theta", {"chainstay_length": 520.0, "seat_stay_offset": 200.0,
                          "chainstay_od": 30.0, "seat_stay_od": 25.0})):
    CASES[_name] = dict(defaults(), design_name=_name, **_changes)
NARROW = CASES["narrow theta"]
DROPOUT_CASES = {name: CASES[name] for name in (
    "diamond hanger", "diamond vertical", "diamond track", "diamond plate",
    "hellenic track", "narrow theta")}


def _render(values, name):
    """Solve, write the sheet to tmp/test-output/<name>.pdf; return (frame, path,
    page 3's content stream)."""
    frame = solve(values)
    data = make_pdf(frame, values, TODAY)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / (re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".pdf")
    path.write_bytes(data)
    return frame, path, pdf_tools.content_streams(data)[2]


@pytest.fixture(scope="module")
def hw1():
    return _render(CASES["HW-1"], "rear-HW-1")


@pytest.fixture(scope="module")
def hw2():
    return _render(CASES["HW-2"], "rear-HW-2")


def _tagged(stream, tag):
    """Paths in the marked-content group named exactly `tag`."""
    return [p for p in pdf_tools.stroked_paths(stream) if tag in p[0]]


def _centre(stream, tag):
    [(_, width, _, pts)] = _tagged(stream, tag)
    assert width == pytest.approx(WIDTH_PT["centre"], abs=1e-3), tag
    return pts[0], pts[-1]


def _length(ends):
    return math.dist(ends[0], ends[-1])


def _rise_deg(ends):
    """Angle of a drawn line to the page horizontal, 0..90 degrees."""
    (x0, y0), (x1, y1) = ends
    return math.degrees(math.atan2(abs(y1 - y0), abs(x1 - x0)))


def _top_spacing(v):
    """The seat stays' centre spacing at the top, by FR-5a's definition: the receiving
    tube's OD (seat tube on a diamond, top tube on a Hellenic) + seat_stay_od - 2
    ss_overlap."""
    tube = "seat_tube_od" if v["layout"] == "diamond" else "top_tube_od"
    return v[tube] + v["seat_stay_od"] - 2 * v["ss_overlap"]


def _hand_stays(hw):
    """Left chainstay and seat stay ends (x, y, z) from the hand-worked nodes and the
    design's spacings, the hand-worked one at the BB (PRD 5.4: mid-plane point with
    y = spacing / 2)."""
    v = hw["values"]
    rx, rz = hw["nodes"]["rear_axle"]
    jx, jz = hw["seat_stay_junction"]
    cs = ((0.0, hw["cs_spacing_bb"] / 2, 0.0), (rx, v["cs_spacing_dropout"] / 2, rz))
    ss = ((jx, _top_spacing(v) / 2, jz), (rx, v["ss_spacing_dropout"] / 2, rz))
    return cs, ss


def _hand_angle(stay):
    (x0, y0, z0), (x1, y1, z1) = stay
    return math.degrees(math.atan2(abs(z1 - z0), math.hypot(x1 - x0, y1 - y0)))


# --- FR-17 -------------------------------------------------------------------------------


def test_three_pages(hw1):
    """FR-17: the sheet is one PDF of four pages (pdfinfo and the structural check)."""
    _, path, _ = hw1
    check_pdf(path, 4)
    assert len(pdf_tools.page_sizes_pt(path)) == 4


# --- FR-19 true-length views ---------------------------------------------------------------


@pytest.mark.parametrize("hw, fixture", [(HW1, "hw1"), (HW2, "hw2")], ids=["HW-1", "HW-2"])
def test_true_lengths(hw, fixture, request):
    """FR-19, FR-22: each true-length view draws its stay at the hand-worked 3D length
    (0.01 mm, measured in pt), and rising by the stay's full height difference, so the
    view lies in the stay's own vertical plane (not foreshortened)."""
    _, _, stream = request.getfixturevalue(fixture)
    for tag, length, rise in (
            ("CentreChainstayTrue", hw["chainstay_length_3d"], hw["nodes"]["rear_axle"][1]),
            ("CentreSeatStayTrue", hw["seat_stay_length_3d"],
             hw["seat_stay_junction"][1] - hw["nodes"]["rear_axle"][1])):
        ends = _centre(stream, tag)
        assert _length(ends) == pytest.approx(length, abs=0.01), tag
        assert abs(ends[1][1] - ends[0][1]) == pytest.approx(rise, abs=0.01), tag


@pytest.mark.parametrize("hw, fixture", [(HW1, "hw1"), (HW2, "hw2")], ids=["HW-1", "HW-2"])
def test_true_length_angles(hw, fixture, request):
    """FR-19, FR-18 label text: each true-length view's labels are the stay's true length
    ("<value>mm") and its angle to horizontal ("<value>°"), equal to the hand values from
    its nodes (0.1); the drawn stay makes that angle with the page horizontal (0.01°)."""
    _, path, stream = request.getfixturevalue(fixture)
    text = pdf_tools.text(path, page=3)
    labels = dim_labels(stream)
    cs, ss = _hand_stays(hw)
    for name, tag, stay, length in (("Chainstay", "CentreChainstayTrue", cs,
                                     hw["chainstay_length_3d"]),
                                    ("SeatStay", "CentreSeatStayTrue", ss,
                                     hw["seat_stay_length_3d"])):
        angle = _hand_angle(stay)
        assert labels[f"Dim{name}True"] == f"{length:.1f}mm", name
        assert labels[f"Dim{name}Angle"] == f"{angle:.1f}°", name
        assert f"{angle:.1f}°" in text, name  # horizontal: a reader reads it whole
        assert _rise_deg(_centre(stream, tag)) == pytest.approx(angle, abs=0.01), tag
    assert labels["DimChainstayAngle"] == "9.5°"  # HW-1/2: atan(70 / hypot(414.126, 40.5))


# --- FR-5a seat stay top on its true-length view --------------------------------------------


def _oracle(values, frame):
    """The seat stay's length to tip by the independent sampling of its end in
    tests/test_stay_tops.py (no code shared with sabcad.stay_tops), on the solved nodes."""
    n = frame.nodes
    tube = next(t for t in frame.tubes if t.name == RECEIVER[frame.layout])
    return _oracle_tip(dropout_end=n["ss_dropout_l"], top_node=n["ss_top_l"],
                       stay_od=values["seat_stay_od"], style=values["ss_top_style"],
                       cap_angle_deg=values["ss_cap_angle"],
                       receiving_axis=(n[tube.start], n[tube.end]), receiving_od=tube.od)


def _seat_stay_axis(stream):
    """The seat stay's drawn true-length centre line: its dropout end, its top end (the
    higher: seat stays rise to their top), its unit direction u and its left normal n, which
    points up."""
    dropout, top = sorted(_centre(stream, "CentreSeatStayTrue"), key=lambda p: p[1])
    length = math.dist(dropout, top)
    u = ((top[0] - dropout[0]) / length, (top[1] - dropout[1]) / length)
    return dropout, top, u, (-u[1], u[0])


def _local(p, origin, u, n):
    """The point p as (along u, along n) from origin."""
    d = (p[0] - origin[0], p[1] - origin[1])
    return d[0] * u[0] + d[1] * u[1], d[0] * n[0] + d[1] * n[1]


@pytest.mark.parametrize("name", list(STAY_TOP_CASES) + ["HW-1 ss_overlap=17.3"])
def test_seat_stay_tip_dimensioned(name):
    """FR-5a, FR-18, FR-19: the seat stay's true-length view dimensions its length to tip,
    from the dropout end to the farthest point of its top end, in every style. The label is
    "TIP <value>mm" for the tip from an independent sampling of the stay's end (the oracle
    in tests/test_stay_tops.py, on the solved nodes), while the centre-to-centre length
    beside it stays bare, "<value>mm" (FR-18 label text); the dimension line, parallel to
    the stay, runs from square to the dropout end to square to the tip's place along the
    stay: the oracle's length, within 0.01 mm. It is stacked on the centre-to-centre length's side, at
    least 20 mm from it, the shorter one innermost, so that neither's extension line crosses
    the other's dimension line (FR-18: dimensions clear of each other). At overlap 17.3 the
    mitre cuts the tip back, short of the stay's length; at a square end clear of the tube
    the two are equal."""
    values = CASES[name]
    frame, _, stream = _render(values, "rear-" + name)
    tip = _oracle(values, frame)
    assert dim_labels(stream)["DimSeatStayTip"] == f"TIP {tip:.1f}mm"
    dropout, top, u, n = _seat_stay_axis(stream)
    length = math.dist(dropout, top)
    assert dim_labels(stream)["DimSeatStayTrue"] == f"{length:.1f}mm"
    lines = {}
    for tag in ("DimSeatStayTrue", "DimSeatStayTip"):
        A, B, along, _ = dimension_of([pts for _, _, _, pts in _tagged(stream, tag)])
        assert along[0] * u[1] - along[1] * u[0] == pytest.approx(0, abs=1e-6), tag
        (a, offset), (b, _) = sorted(_local(p, dropout, u, n) for p in (A, B))
        lines[tag] = (a, b, offset)
    assert lines["DimSeatStayTip"][:2] == pytest.approx((0, tip), abs=0.01)
    assert lines["DimSeatStayTrue"][:2] == pytest.approx((0, length), abs=0.01)
    tip_offset, length_offset = lines["DimSeatStayTip"][2], lines["DimSeatStayTrue"][2]
    assert tip_offset * length_offset > 0  # the same side
    assert abs(tip_offset - length_offset) >= 20.0 - 1e-3
    if abs(tip - length) > 0.01:
        shorter, longer = ((tip_offset, length_offset) if tip < length
                           else (length_offset, tip_offset))
        assert abs(shorter) < abs(longer), name
    if name == "HW-1 ss_overlap=17.3":
        assert tip < length - 1


def test_tip_label_at_the_defaults():
    """FR-18 label text, FR-5a: with the PRD defaults (capped, square, clear of the seat
    tube) the seat stay's length to tip equals its centre-to-centre length, 486.4266 mm
    (tests/test_stay_tops.py), so page 3 shows both, stacked: "TIP 486.4mm" and the bare
    "486.4mm", each one text run in page 3's content stream."""
    _, _, stream = _render(STAY_TOP_CASES["diamond defaults"], "rear-diamond defaults")
    labels = dim_labels(stream)
    assert (labels["DimSeatStayTip"], labels["DimSeatStayTrue"]) == ("TIP 486.4mm", "486.4mm")


@pytest.mark.parametrize("name", list(STAY_TOP_CASES))
def test_seat_stay_top_end(name):
    """FR-5a, FR-19: the seat stay's true-length view draws its top end as built. Capped,
    the outline ends on the cap line through the top node, turned the cap angle a from
    square toward level (PRD 6.3, 3D conventions): from square at the dropout end, its upper
    edge is (OD/2) tan a shorter than the centre line and its lower edge as much longer,
    the cap drawn between their ends (0.01 mm). Butted, both edges end square at the node.
    Capped, the angle is labelled "<a>°" and measured from square: for a non-zero angle, an
    arc centred on the top node sweeps |a| (0.01°) from a line square to the stay to one
    along the cap; at 0° there is no arc. Butted, no cap angle is shown. The default stay
    tapers (PRD 5.2), so this is the straight twin; the tapered one is below."""
    values = dict(CASES[name], **STRAIGHT_STAYS)
    _, _, stream = _render(values, "rear-straight-" + name)
    dropout, top, u, n = _seat_stay_axis(stream)
    length = math.dist(dropout, top)
    capped = values["ss_top_style"] == "capped"
    a = values["ss_cap_angle"] if capped else 0.0
    r = values["seat_stay_od"] / 2
    k = r * math.tan(math.radians(a))
    paths = [[_local(p, dropout, u, n) for p in pts]
             for _, _, _, pts in _tagged(stream, "OutlineSeatStayTrue")]
    assert len(paths) == 3
    upper, lower = ([p for p in paths if all(q[1] == pytest.approx(edge, abs=0.01) for q in p)]
                    for edge in (r, -r))
    assert sorted(q[0] for q in upper[0]) == pytest.approx([0, length - k], abs=0.01)
    assert sorted(q[0] for q in lower[0]) == pytest.approx([0, length + k], abs=0.01)
    [end] = [p for p in paths if p not in upper + lower]
    lower_end, upper_end = sorted(end, key=lambda q: q[1])
    assert [*upper_end, *lower_end] == pytest.approx([length - k, r, length + k, -r], abs=0.01)

    labels = dim_labels(stream)
    if not capped:
        assert "DimSeatStayCapAngle" not in labels
        return
    assert labels["DimSeatStayCapAngle"] == f"{a:.1f}°"
    arcs = [pts for _, _, _, pts in _tagged(stream, "DimSeatStayCapAngle") if len(pts) > 2]
    if a == 0:
        assert arcs == []
        return
    [arc] = arcs
    radius = math.dist(arc[0], top)
    assert all(math.dist(p, top) == pytest.approx(radius, abs=0.01) for p in arc)
    rays = [((x - top[0]) / radius, (y - top[1]) / radius) for x, y in (arc[0], arc[-1])]
    cap = (2 * k * u[0] - 2 * r * n[0], 2 * k * u[1] - 2 * r * n[1])  # upper end to lower
    square = [d for d in rays if abs(d[0] * u[0] + d[1] * u[1]) < 1e-3]
    along_cap = [d for d in rays if abs(d[0] * cap[1] - d[1] * cap[0]) / math.hypot(*cap) < 1e-3]
    assert len(square) == 1 and len(along_cap) == 1, rays
    sweep = math.degrees(math.acos(rays[0][0] * rays[1][0] + rays[0][1] * rays[1][1]))
    assert sweep == pytest.approx(abs(a), abs=0.01)


@pytest.mark.parametrize("name", list(STAY_TOP_CASES))
def test_seat_stay_top_end_tapered(name):
    """FR-19, PRD 5.2: the default seat stay's true-length view. The edges follow the
    profile: the end diameter from the dropout node to the tube end (the tang distance
    along), then linearly to the stay's own diameter over the taper length, then that. The
    top end is as for a straight stay: the upper edge ends (OD/2) tan a short of the
    centre line's length and the lower edge as much past it (capped; butted, a = 0)."""
    from sabcad.dropouts import TANG_DISTANCE
    values = CASES[name]
    _, _, stream = _render(values, "rear-" + name)
    dropout, top, u, n = _seat_stay_axis(stream)
    length = math.dist(dropout, top)
    a = values["ss_cap_angle"] if values["ss_top_style"] == "capped" else 0.0
    od, end_od = values["seat_stay_od"], values["seat_stay_taper_od"]
    taper = values["seat_stay_taper_length"]
    tang = TANG_DISTANCE["seat_stay"]
    k = od / 2 * math.tan(math.radians(a))

    def half_width(x):
        s = min(max(x - tang, 0.0), taper)
        return (end_od + (od - end_od) * s / taper) / 2

    paths = [[_local(p, dropout, u, n) for p in pts]
             for _, _, _, pts in _tagged(stream, "OutlineSeatStayTrue")]
    edges = [p for p in paths if p[0][1] * p[1][1] > 0]  # along one side of the stay
    assert len(edges) >= 6  # each edge: dropout end, taper, rest (a cap may be split)
    for path in edges:
        for x, y in path:
            assert abs(y) == pytest.approx(half_width(x), abs=0.01), (x, y)
    # the kinks, on both edges: at the tube end and where the taper ends
    xs = sorted(x for path in edges for x, _ in path)
    for kink in (tang, tang + taper):
        assert sum(abs(x - kink) < 0.01 for x in xs) == 4  # two edges, two segments each
    corners = [(x, y) for path in paths for x, y in path if abs(abs(y) - od / 2) < 0.01]
    for want in ((length - k, od / 2), (length + k, -od / 2)):  # the cap's two ends
        assert any(math.dist(want, c) < 0.01 for c in corners), want


# FR-18: where the length to tip's extension line starts, by case, and on which edge (+1 the
# upper, -1 the lower: the seat stays rise, so the view's normal points up, and their length
# dimensions are above them): at the corner that reaches farther (+30: the lower one; -30:
# the upper one), on the dimension's side for a square end (capped at 0, butted), and on the
# farther corner's edge, short of it, when the tip is on the mitre.
TIP_STARTS = {"diamond capped +30 ss_overlap=2": ("far corner", -1),
              "hellenic capped +30 ss_overlap=2": ("far corner", -1),
              "diamond capped -30": ("far corner", 1), "hellenic capped -30": ("far corner", 1),
              "diamond defaults": ("dimension's side", 1),
              "hellenic defaults": ("dimension's side", 1),
              "diamond butted ss_overlap=12": ("dimension's side", 1),
              "hellenic butted ss_overlap=12": ("dimension's side", 1),
              MITRE_TIP: ("mitre", 1)}
EXT_GAP = 1.5  # an extension line starts this far from the point it measures (dims.EXT_GAP)


def _extension_starts(stream, tag, u, n, dropout, offset):
    """{along: across} of the start (the end away from the dimension line) of each of the
    group's extension lines: the segments longer than a tick, square to the stay. A line
    broken behind a label starts where its piece farthest from the dimension line does."""
    starts = {}
    for _, _, _, pts in _tagged(stream, tag):
        if len(pts) != 2 or math.dist(*pts) < 3.5:
            continue
        (a0, c0), (a1, c1) = (_local(p, dropout, u, n) for p in pts)
        if abs(a1 - a0) < 1e-3:  # square to the stay (PDF: 0.0001 pt)
            key = round(a0, 2)
            starts[key] = max((c0, c1, starts.get(key, offset)), key=lambda c: abs(c - offset))
    return starts


@pytest.mark.parametrize("name", list(TIP_STARTS))
def test_seat_stay_tip_extension_line(name):
    """FR-18, FR-5a: the length to tip's extension line at the top end starts at the tip as
    drawn: on the stay's edge on the side of the corner that reaches farther, at the tip's
    place along the axis. With the cap at +30 that is the lower corner, at -30 the upper one
    (each read from the drawn outline); for a square end, capped at 0 or butted, the edge on
    the dimension's side at the node; at overlap 12 and -30, where the tip is on the mitre
    (the independent oracle), the upper edge more than 0.1 mm short of its corner. Each
    starts 1.5 mm (EXT_GAP) from that point, square to the stay, toward the dimension. The
    extension lines at the dropout end, and both of the centre-to-centre length's, start on
    the centre line."""
    values = CASES[name]
    frame, _, stream = _render(values, "rear-" + name)
    dropout, top, u, n = _seat_stay_axis(stream)
    length = math.dist(dropout, top)
    r = values["seat_stay_od"] / 2
    paths = [[_local(p, dropout, u, n) for p in pts]
             for _, _, _, pts in _tagged(stream, "OutlineSeatStayTrue")]
    reach = {edge: max(a for p in paths if all(c == pytest.approx(edge * r, abs=0.01)
                                                 for _, c in p) for a, _ in p)
             for edge in (1, -1)}  # how far each drawn edge reaches along the stay
    offsets = {}
    for tag in ("DimSeatStayTrue", "DimSeatStayTip"):
        A, _, _, _ = dimension_of([pts for _, _, _, pts in _tagged(stream, tag)])
        offsets[tag] = _local(A, dropout, u, n)[1]
    toward = 1 if offsets["DimSeatStayTip"] > 0 else -1  # the dimensions' side
    where, edge = TIP_STARTS[name]
    if where == "dimension's side":
        assert reach[1] == pytest.approx(reach[-1], abs=0.01)  # a square end
        assert edge == toward
        along = reach[edge]
    else:
        assert reach[edge] > reach[-edge] + 0.1  # the corner reaching farther
        along = reach[edge]
        if where == "mitre":
            along = _oracle(values, frame)
            assert along < reach[edge] - 0.1
    tip = _extension_starts(stream, "DimSeatStayTip", u, n, dropout, offsets["DimSeatStayTip"])
    assert sorted(tip) == pytest.approx([0, along], abs=0.01)
    assert [tip[k] for k in sorted(tip)] == pytest.approx(
        [toward * EXT_GAP, edge * r + toward * EXT_GAP], abs=0.01)
    centre = _extension_starts(stream, "DimSeatStayTrue", u, n, dropout,
                               offsets["DimSeatStayTrue"])
    assert sorted(centre) == pytest.approx([0, length], abs=0.01)
    assert list(centre.values()) == pytest.approx([toward * EXT_GAP] * 2, abs=0.01)


def test_butted_ignores_cap_angle():
    """FR-5a: a butted top ignores the cap angle. Page 3 for butted stays at overlap 12 with
    the cap angle at 30° shows no cap angle and is the same, byte for byte, as with it at 0
    (both end square at the node: test_seat_stay_top_end); the length to tip is still
    dimensioned."""
    butted = STAY_TOP_CASES["diamond butted ss_overlap=12"]
    _, _, square = _render(butted, "rear-butted-cap-0")
    _, path, tilted = _render(dict(butted, ss_cap_angle=30.0), "rear-butted-cap-30")
    labels = dim_labels(tilted)
    assert "DimSeatStayCapAngle" not in labels and "DimSeatStayTip" in labels
    assert "30.0°" not in pdf_tools.text(path, page=3)
    assert tilted == square


def test_unknown_top_style_refused():
    """FR-5a; errors never pass silently: the rear views refuse a seat stay top style other
    than capped or butted, naming ss_top_style."""
    v = CASES["HW-1"]
    with pytest.raises(ValueError, match="ss_top_style"):
        rear_views(solve(v), rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
                   bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"],
                   ss_top_style="fastback", ss_cap_angle=0.0,
                   rear_dropout=v["rear_dropout"])


# --- FR-19 plan --------------------------------------------------------------------------


PLAN_LABELS_HW1 = {"DimOld": "O.L.D. 123.0mm", "DimCsBb": "48.0mm",
                   "DimCsDropout": "129.0mm", "DimSsDropout": "129.0mm", "DimSsTop": "28.6mm"}


def test_plan_labels(hw1):
    """FR-19, FR-18 label text: the plan dimensions O.L.D. and the four stay centre
    spacings, labelled "O.L.D. <value>mm" and "<value>mm", with HW-1's values (rear_old 123,
    the HW note in specs/reference-frames.md); all vertical, so a reader reads them whole."""
    _, path, stream = hw1
    labels = dim_labels(stream)
    assert {k: v for k, v in labels.items() if k in PLAN_LABELS_HW1} == PLAN_LABELS_HW1
    # and the true views' six: both lengths and angles, the length to tip and the cap angle;
    # and the dropout view's stay angle (FR-19), HW-1's 65.9 degrees
    assert len(labels) == len(PLAN_LABELS_HW1) + 7
    assert labels["DimStayAngle"] == "65.9°"
    text = pdf_tools.text(path, page=3)
    for label in PLAN_LABELS_HW1.values():
        assert label in text, label


def _bb_in_plan(stream):
    """The BB centre in the plan: the centre of the drawn BB shell rectangle."""
    [(_, width, closed, pts)] = _tagged(stream, "OutlineBbShell")
    assert closed and len(pts) == 4 and width == pytest.approx(WIDTH_PT["outline"], abs=1e-3)
    xs, ys = zip(*pts)
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)


def _dim_line(stream, tag, length):
    """The one line of a Dim group that has the given length (the dimension line)."""
    lines = [pts for _, _, _, pts in _tagged(stream, tag)
             if len(pts) == 2 and _length(pts) == pytest.approx(length, abs=0.01)]
    assert len(lines) == 1, (tag, length)
    return lines[0]


@pytest.mark.parametrize("hw, fixture", [(HW1, "hw1"), (HW2, "hw2")], ids=["HW-1", "HW-2"])
def test_plan_geometry(hw, fixture, request):
    """FR-19, FR-22: in the plan (x -> x, y -> y, rider's left up), both stays of each
    pair run between the hand-worked ends at their centre spacings; the BB shell is a
    width x OD rectangle; each dropout plate is dropout_thickness thick and 40 mm long in x
    (FR-11), centred on the axle in x, its inner face at y = +-rear_old/2 and its outer face
    dropout_thickness further out; O.L.D. and the spacings are dimensioned across y at
    their true sizes, the O.L.D. dimension ending on the plates' inner faces."""
    _, _, stream = request.getfixturevalue(fixture)
    v = hw["values"]
    bx, by, sx, sy = _bb_in_plan(stream)
    assert (sx, sy) == pytest.approx((v["bb_shell_od"], v["bb_shell_width"]), abs=0.01)
    cs, ss = _hand_stays(hw)
    for tag, stay in (("Chainstay", cs), ("SeatStay", ss)):
        for side, sign in (("L", 1), ("R", -1)):
            ends = sorted((x - bx, y - by) for x, y in _centre(stream, f"Centre{tag}{side}"))
            want = sorted((p[0], sign * p[1]) for p in stay)
            for got, exp in zip(ends, want):
                assert got == pytest.approx(exp, abs=0.01), (tag, side)
    rx = hw["nodes"]["rear_axle"][0]
    for side, sign in (("L", 1), ("R", -1)):
        [(_, _, closed, pts)] = _tagged(stream, f"OutlineDropout{side}")
        xs, ys = zip(*pts)
        assert closed
        assert max(ys) - min(ys) == pytest.approx(v["dropout_thickness"], abs=0.01)
        assert max(xs) - min(xs) == pytest.approx(40.0, abs=0.01)
        assert (max(xs) + min(xs)) / 2 - bx == pytest.approx(rx, abs=0.01)
        inner, outer = sorted(abs(y - by) for y in (min(ys), max(ys)))
        assert (inner, outer) == pytest.approx(
            (v["rear_old"] / 2, v["rear_old"] / 2 + v["dropout_thickness"]), abs=0.01)
        assert (max(ys) + min(ys)) / 2 - by == pytest.approx(
            sign * (inner + outer) / 2, abs=0.01)  # left plate up, right plate down
    (_, y0), (_, y1) = _dim_line(stream, "DimOld", v["rear_old"])
    assert sorted(abs(y - by) for y in (y0, y1)) == pytest.approx(
        [v["rear_old"] / 2] * 2, abs=0.01)  # O.L.D. ends on the inner faces
    for tag, size in (("DimOld", v["rear_old"]), ("DimCsBb", hw["cs_spacing_bb"]),
                      ("DimCsDropout", v["cs_spacing_dropout"]),
                      ("DimSsDropout", v["ss_spacing_dropout"]),
                      ("DimSsTop", _top_spacing(v))):
        (x0, y0), (x1, y1) = _dim_line(stream, tag, size)
        assert x0 == pytest.approx(x1, abs=1e-6), tag  # measured across y
        assert (y0 + y1) / 2 == pytest.approx(by, abs=0.01), tag  # symmetric about y = 0


def test_plates_follow_old_not_stays():
    """FR-11, FR-19: the plates are placed by rear_old and dropout_thickness alone. With
    rear_old 130, thickness 10 and the stay ends at different points within the plate
    (CS 132, SS 146), the plates' inner faces are at y = +-65 and outer faces at +-75 (by
    hand), and the O.L.D. dimension reads 130.0."""
    v = dict(CASES["HW-1"], rear_old=130.0, dropout_thickness=10.0,
             cs_spacing_dropout=132.0, ss_spacing_dropout=146.0)
    _, path, stream = _render(v, "rear-plates-off-mid-plane")
    _, by, _, _ = _bb_in_plan(stream)
    for side in "LR":
        [(_, _, _, pts)] = _tagged(stream, f"OutlineDropout{side}")
        ys = sorted(abs(y - by) for _, y in pts)
        assert (ys[0], ys[-1]) == pytest.approx((65.0, 75.0), abs=0.01), side
    assert "O.L.D. 130.0mm" in pdf_tools.text(path, page=3)


# --- FR-22 scale over every case ---------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_rear_scale(name):
    """FR-22: every stay centre line on page 3 is drawn at its model length within
    0.01 mm: the plan at its top-down (x, y) projection, the true-length views at the
    3D length (tube_length:chainstay_l, tube_length:seat_stay_l)."""
    frame, _, stream = _render(CASES[name], "rear-" + name)
    n = frame.nodes
    for tag, a, b in (("Chainstay", "cs_bb", "cs_dropout"), ("SeatStay", "ss_top", "ss_dropout")):
        for side in "lr":
            pa, pb = n[f"{a}_{side}"], n[f"{b}_{side}"]
            plan = _centre(stream, f"Centre{tag}{side.upper()}")
            assert _length(plan) == pytest.approx(
                math.hypot(pa[0] - pb[0], pa[1] - pb[1]), abs=0.01), (tag, side)
    for tag, key in (("CentreChainstayTrue", "tube_length:chainstay_l"),
                     ("CentreSeatStayTrue", "tube_length:seat_stay_l")):
        assert _length(_centre(stream, tag)) == pytest.approx(frame.numbers[key], abs=0.01), tag


def test_cases_valid():
    """FR-5 / PRD 5.2: every range-end case used for page 3 is a valid design."""
    for name, values in CASES.items():
        frame, problems = check(values)
        assert frame is not None and not problems, (name, problems)


# --- FR-20 every page ------------------------------------------------------------------------


def test_ruler_and_title_every_page(hw1):
    """FR-20: both 1:1 pages (2 and 3) carry the 100 mm (283.46 pt) ruler, the note "Print
    at 100 % / actual size" and the title block (name, date, layout, version, derived
    numbers). The overview (page 1, FR-17) has neither the ruler nor the note."""
    _, path, _ = hw1
    streams = pdf_tools.content_streams(path.read_bytes())
    assert len(streams) == 4
    assert "ScaleRuler" not in streams[0]
    assert "Print at 100 %" not in pdf_tools.text(path, page=1)
    for page, stream in enumerate(streams[1:3], start=2):
        ruler = [pts for tags, _, _, pts in pdf_tools.stroked_paths(stream) if "ScaleRuler" in tags]
        assert _length(ruler[0]) * PT == pytest.approx(283.46, abs=0.03), page
        text = pdf_tools.text(path, page=page)
        for s in ("Print at 100 % / actual size", "HW-1", f"Date: {TODAY}",
                  "Layout: diamond", f"Sketch-A-Bike CAD {__version__}", "Wheelbase", "1008.1",
                  "Chainstay tube, true 3D", "421.9"):
            assert s in text, (page, s)


# --- FR-21 line weights ------------------------------------------------------------------


def test_rear_line_weights(hw1):
    """FR-21: on page 3, outlines 0.35 mm, centre lines 0.25 mm, dimensions 0.18 mm."""
    _, _, stream = hw1
    groups = {"Dim": "dim", "Axle": "dim", "Centre": "centre", "Outline": "outline"}
    seen = set()
    for tags, width, _, _ in pdf_tools.stroked_paths(stream):
        for prefix, style in groups.items():
            if any(t.startswith(prefix) for t in tags):
                assert width == pytest.approx(WIDTH_PT[style], abs=1e-3), tags
                seen.add(prefix)
    assert seen == set(groups)


# --- legibility (FR-19) -------------------------------------------------------------------


def _bodies(stream, values):
    """Page-2 tube bodies (drawn centre line +- OD/2), BB shell and dropout plates."""
    od = {"Chainstay": values["chainstay_od"], "SeatStay": values["seat_stay_od"]}
    quads = []
    for tags, _, _, pts in pdf_tools.stroked_paths(stream):
        tag = next((t for t in tags if t.startswith("Centre")), None)
        if tag:
            (ax, ay), (bx, by) = pts[0], pts[-1]
            d = math.dist(pts[0], pts[-1])
            r = next(r for k, r in od.items() if tag.startswith("Centre" + k)) / 2
            nx, ny = -(by - ay) / d * r, (bx - ax) / d * r
            quads.append([(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny),
                          (ax - nx, ay - ny)])
        elif any(t in ("OutlineBbShell", "OutlineDropoutL", "OutlineDropoutR",
                       "OutlineDropoutSide") for t in tags):
            quads.append(list(pts))
    return quads


@pytest.mark.parametrize("name", list(CASES))
def test_rear_text_clear(name):
    """FR-19 legibility: no label or other text on page 3 overlaps another, a stay body, the
    BB shell, a dropout plate or any drawn line (the texts' rotated boxes, shrunk 0.2 mm,
    vs page 3's content stream). This is the 3.5 mm collision guard for the rear plan's
    stacked labels."""
    values = CASES[name]
    _, _, stream = _render(values, "rear-" + name)
    words = label_quads(stream)
    assert any(w.startswith("O.L.D.") for w, _ in words)  # not vacuous: the rear page
    for i, (wa, a) in enumerate(words):
        for wb, b in words[i + 1:]:
            assert not pdf_tools.overlap(a, b), (wa, wb)
    bodies = _bodies(stream, values)
    for word, box in words:
        for quad in bodies:
            assert not pdf_tools.overlap(box, quad), (word, "body")
        for tags, _, closed, pts in pdf_tools.stroked_paths(stream):
            for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                assert not pdf_tools.overlap(box, list(seg)), (word, tags)


# --- FR-18 dimension text and stacking on page 3 ----------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_rear_dimension_text_along_line(name):
    """FR-18 dimension text and placement on page 3, for every case
    (test_side_page.check_dimension_text): the plan's five dimensions and the true-length
    views' three (both stays' lengths and the seat stay's length to tip, FR-5a) are
    checked."""
    _, _, stream = _render(CASES[name], "rear-" + name)
    assert check_dimension_text(stream) == 8


@pytest.mark.parametrize("name", list(CASES))
def test_stacked_dimensions_apart(name):
    """FR-18 placement: the stacked parallel dimensions behind the dropouts (O.L.D. and the
    two dropout spacings) have their dimension lines at least 20 mm apart; so do the two
    in the middle of the plan, the chainstay spacing at the BB and the seat stay spacing at
    the top (FR-5a), wherever the latter is placed."""
    frame, _, stream = _render(CASES[name], "rear-" + name)
    v = CASES[name]
    xs = sorted(_dim_line(stream, tag, size)[0][0] for tag, size in (
        ("DimOld", v["rear_old"]), ("DimCsDropout", v["cs_spacing_dropout"]),
        ("DimSsDropout", v["ss_spacing_dropout"])))
    assert all(b - a >= 20.0 - 1e-3 for a, b in zip(xs, xs[1:])), xs  # PDF: 0.0001 pt
    middle = [_dim_line(stream, tag, size)[0][0] for tag, size in (
        ("DimCsBb", frame.numbers["cs_spacing_bb"]), ("DimSsTop", abs(_top_spacing(v))))]
    assert abs(middle[1] - middle[0]) >= 20.0 - 1e-3, middle


# FR-18 placement of the seat stay spacing at the top, by case: 15 mm in front of (+1) or
# behind (-1) the seat stay junction, or the fallback in front of the BB shell. The
# diamond's junction is far behind the shell, so the dimension goes in front of it; the
# Hellenic one's is next to the shell, so behind it; with the Hellenic stays 20.6 mm apart
# at the top (overlap 12) there is no room for the label between them there either.
TOP_SPACING_PLACES = {"diamond defaults": 1, "hellenic defaults": -1,
                      "diamond capped +30 ss_overlap=2": 1,
                      "hellenic capped +30 ss_overlap=2": -1,
                      "hellenic butted ss_overlap=12": "in front of the BB shell"}


@pytest.mark.parametrize("name", list(TOP_SPACING_PLACES))
def test_top_spacing_placement(name):
    """FR-18 placement (dimensions placed to clear tubes and each other), FR-19: the plan's
    seat stay spacing at the top is next to the seat stay junction, 15 mm in front of it or
    behind it, where that is clear; else, as for Hellenic stays 20.6 mm apart (overlap 12),
    it is stacked 24 mm in front of the chainstay spacing at the BB, itself in front of the
    BB shell. Positions are read from page 3 (the dimension lines, the drawn BB shell) and
    compared with the junction from the solved frame. Either way its label, with 1 mm
    around it, is clear of both seat stays' bodies (drawn centre lines +- OD/2)."""
    values = CASES[name]
    frame, _, stream = _render(values, "rear-" + name)
    bx, by, shell_od, _ = _bb_in_plan(stream)
    (line_x, _), _ = _dim_line(stream, "DimSsTop", abs(_top_spacing(values)))
    junction = frame.nodes["ss_top_l"][0] - frame.nodes["bb"][0]
    place = TOP_SPACING_PLACES[name]
    if place == "in front of the BB shell":
        (cs_bb_x, _), _ = _dim_line(stream, "DimCsBb", frame.numbers["cs_spacing_bb"])
        assert cs_bb_x - bx > shell_od / 2
        assert line_x - cs_bb_x == pytest.approx(24.0, abs=0.01)
    else:
        assert line_x - bx == pytest.approx(junction + place * 15.0, abs=0.01)
    [label] = [pdf_tools.run_quad(origin, angle, text_width(text, size), size, -1.0)
               for tags, text, size, origin, angle in pdf_tools.text_runs(stream)
               if "DimSsTop" in tags]
    r = values["seat_stay_od"] / 2
    for side in "LR":
        (ax, ay), (cx, cy) = _centre(stream, f"CentreSeatStay{side}")
        d = math.dist((ax, ay), (cx, cy))
        nx, ny = -(cy - ay) / d * r, (cx - ax) / d * r
        body = [(ax + nx, ay + ny), (cx + nx, cy + ny), (cx - nx, cy - ny), (ax - nx, ay - ny)]
        assert not pdf_tools.overlap(label, body), side


@pytest.mark.parametrize("name", list(CASES))
def test_text_inside_page(name):
    """FR-21: on every page every text's rotated box lies inside the page, within the
    15 mm margin (the page size counts rotated text)."""
    _, path, _ = _render(CASES[name], "rear-" + name)
    streams = pdf_tools.content_streams(path.read_bytes())
    for page, (stream, (w_pt, h_pt)) in enumerate(zip(streams, pdf_tools.page_sizes_pt(path)), 1):
        w, h = w_pt / PT, h_pt / PT
        quads = label_quads(stream, shrink=0)
        assert quads, page  # not vacuous: every page has its labels and title block
        for text, quad in quads:
            for x, y in quad:
                assert 15.0 - 1e-3 <= x <= w - 15.0 + 1e-3, (page, text)  # 0.0001 pt
                assert 15.0 - 1e-3 <= y <= h - 15.0 + 1e-3, (page, text)


@pytest.mark.parametrize("name", list(CASES))
def test_rear_lines_break_behind_labels(name):
    """FR-18: on page 3 no dimension or extension line passes behind another dimension's
    label (such as a stacked spacing's extension line past an inner label): each is broken
    there, leaving at least 1 mm clear around the label's box."""
    _, _, stream = _render(CASES[name], "rear-" + name)
    assert check_breaks(stream) > 20


# --- FR-19 the dropout view ----------------------------------------------------------------

DROPOUT_TAGS = ["OutlineDropoutSide", "CentreChainstaySide", "CentreSeatStaySide",
                "OutlineChainstaySide", "OutlineSeatStaySide", "AxleDropoutSide", "DimStayAngle"]
STAY_REACH = 80.0  # FR-19: the stays are drawn 80 mm out


def views_of(frame, v, **changes):
    """rear_views for the frame, from the design's values (and `changes` to them)."""
    v = {**v, **changes}
    return rear_views(frame, rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
                      bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"],
                      ss_top_style=v["ss_top_style"], ss_cap_angle=v["ss_cap_angle"],
                      rear_dropout=v["rear_dropout"])


def _group(view, tag):
    [group] = [i for i in view.items if i.tag == tag]
    return group.items


def _by_style(**changes):
    return {s: dict(defaults(), rear_dropout=s, **changes) for s in STYLES}


def test_rear_views_order():
    """FR-19: the rear views are the dropout view first, then the plan and the two
    true-length views."""
    v = defaults()
    assert [view.name for view in views_of(solve(v), v)] == [
        "dropout_side", "plan", "chainstay_true", "seat_stay_true"]


@pytest.mark.parametrize("style", STYLES)
def test_dropout_view_groups(style):
    """FR-19: the dropout view's seven groups, in this order, for every rear style."""
    v = _by_style()[style]
    view = views_of(solve(v), v)[0]
    assert [i.tag for i in view.items] == DROPOUT_TAGS


def test_unknown_rear_dropout_refused():
    """FR-11; errors never pass silently: the rear views refuse a style they do not
    know, naming rear_dropout."""
    v = defaults()
    with pytest.raises(ValueError, match="rear_dropout"):
        views_of(solve(v), v, rear_dropout="horizontal")


def _theta(v):
    """FR-19: the angle between the chainstay and seat stay directions at the axle, from
    the hand-worked 5.3 literals: the chainstay from the axle to the BB, the diamond seat
    stay to the top of the seat tube, the seat tube length less its extension and the stay
    offset (492 at the defaults) up it at 73 degrees, the axle 414.126 behind the BB and 70
    above it."""
    assert v["layout"] == "diamond"
    chainstay = math.degrees(math.atan2(-70, 414.126))
    up = v["seat_tube_length"] - v["seat_tube_extension"] - v["seat_stay_offset"]
    top = (-up * math.cos(math.radians(73)), up * math.sin(math.radians(73)))
    stay = math.degrees(math.atan2(top[1] - 70, top[0] + 414.126))
    return stay - chainstay


def test_stay_angle_literals():
    """FR-19: the stay angle at the defaults, from 5.3's literals, is 65.6 degrees."""
    from sabcad.drawing.rear import stay_angle
    assert _theta(defaults()) == pytest.approx(65.6, abs=0.05)
    assert stay_angle(solve(defaults())) == pytest.approx(_theta(defaults()), abs=0.01)


@pytest.mark.parametrize("name, label", [("diamond defaults", "65.6°"),
                                         ("hellenic defaults", "58.3°"),
                                         ("narrow theta", "37.0°")])
@pytest.mark.parametrize("style", STYLES)
def test_stay_angle_label(name, label, style):
    """FR-19, FR-18: the stay angle's label is "65.6°" at the defaults, "58.3°" Hellenic
    and "37.0°" for the narrow case, the same for every rear style: no prefix, horizontal,
    read from page 3's content stream."""
    base = {"diamond defaults": defaults(),
            "hellenic defaults": dict(defaults(), layout="hellenic"),
            "narrow theta": NARROW}[name]
    values = dict(base, rear_dropout=style, design_name=f"{name} {style}")
    _, _, stream = _render(values, f"rear-theta-{name}-{style}")
    assert dim_labels(stream)["DimStayAngle"] == label
    [(_, text, _, _, angle)] = [r for r in pdf_tools.text_runs(stream)
                                if "DimStayAngle" in r[0]]
    assert (text, angle) == (label, 0)
    if name == "diamond defaults":
        assert label == f"{_theta(values):.1f}°"


def _dist(p, a, b):
    from sabcad.convex import point_segment_distance
    return point_segment_distance(p, a, b)


def test_dropout_view_true_shape():
    """FR-19, FR-22: with the right plate of `vertical_hanger` at the defaults, every
    drawn outline point lies within 0.005 mm of an edge of the shape's polygons at the
    drawing's facets: the drawing is the shape, 1:1, in place. The eye hole is one circle, of
    radius 5.0, at the axle + (-12.5, -21.65)."""
    from sabcad.convex import edges
    from sabcad.dropouts import drawing_facets, dropout_shape, shape_polygons
    v = defaults()
    frame = solve(v)
    shape = dropout_shape("rear", "vertical_hanger", "r", frame, old=v["rear_old"],
                          thickness=v["dropout_thickness"])
    facets = drawing_facets(max(d.r for h in shape.pieces + shape.cutouts for d in h))
    pieces, cutouts = shape_polygons(shape, facets)
    rim = [e for poly in pieces + cutouts for e in edges(poly)]
    items = _group(views_of(frame, v)[0], "OutlineDropoutSide")
    lines = [i for i in items if isinstance(i, Line)]
    circles = [i for i in items if isinstance(i, Circle)]
    assert len(lines) > 100
    assert len(lines) + len(circles) == len(items)
    for line in lines:
        mid = ((line.a[0] + line.b[0]) / 2, (line.a[1] + line.b[1]) / 2)
        for p in (line.a, mid, line.b):
            assert min(_dist(p, a, b) for a, b in rim) <= 0.005, p
    ax, _, az = frame.nodes["rear_axle"]
    [eye] = circles
    assert eye.r == pytest.approx(5.0, abs=0.005)
    assert eye.centre == pytest.approx((ax - 12.5, az - 21.65), abs=0.005)


def _stub_facts(frame, tube, plate):
    """(axle, unit direction, begin, reach, r) of a right stay's stub in (x, z), from the
    solved nodes and the core's tube end."""
    from sabcad.dropouts import tube_end
    t = next(t for t in frame.tubes if t.name == tube)
    a, far = frame.nodes[t.end], frame.nodes[t.start]
    run = math.hypot(far[0] - a[0], far[2] - a[2])
    u = ((far[0] - a[0]) / run, (far[2] - a[2]) / run)
    end = tube_end(frame, tube)
    begin = 0.0 if plate else math.hypot(end[0] - a[0], end[2] - a[2])
    return (a[0], a[2]), u, begin, min(STAY_REACH, run), t.od / 2


def _band(axle, u, begin, reach, r, r_reach=None):
    """The stub's quad: half-width r at `begin`, r_reach (default r) at `reach`."""
    n = (-u[1], u[0])
    r_reach = r if r_reach is None else r_reach
    return [(axle[0] + k * u[0] + s * w * n[0], axle[1] + k * u[1] + s * w * n[1])
            for k, s, w in ((begin, 1, r), (reach, 1, r_reach), (reach, -1, r_reach),
                            (begin, -1, r))]


def _stub_half_widths(frame, v, tube, plate):
    """A right stay's stub half-widths at its begin and its reach, from the profile in the
    inputs (PRD 5.2): the end diameter at the tube end, linear to the stay's own over the
    taper length. The stay is foreshortened in the side plane, so the taper's length there
    is the taper length times run / 3D length. The stub must end inside the taper."""
    axle, u, begin, reach, r = _stub_facts(frame, tube, plate)
    t = next(t for t in frame.tubes if t.name == tube)
    far = frame.nodes[t.start]
    a = frame.nodes[t.end]
    shrink = math.hypot(far[0] - a[0], far[2] - a[2]) / math.dist(far, a)
    name = tube.rsplit("_", 1)[0]
    od, end_od, taper = v[f"{name}_od"], v[f"{name}_taper_od"], v[f"{name}_taper_length"]
    assert taper * shrink > reach - begin  # no kink inside the stub

    def half(k):
        return (end_od + (od - end_od) * (k - begin) / shrink / taper) / 2

    return half(begin), half(reach)


def _strictly_inside(p, quad, eps=1e-6):
    """Whether p is inside the convex quad, more than eps from its boundary."""
    sides = []
    for a, b in zip(quad, quad[1:] + quad[:1]):
        length = math.dist(a, b)
        sides.append(((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / length)
    return all(s > eps for s in sides) or all(s < -eps for s in sides)


def _mid(a, b):
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


@pytest.mark.parametrize("stays", ["tapered", "straight"])
@pytest.mark.parametrize("style", STYLES)
def test_plate_hidden_under_stays(style, stays):
    """FR-19: the plate's outline is hidden inside a stay's band, as the stay is nearer
    the viewer, from the tube end (with `plate`, the axle) to the reach: no outline
    segment's midpoint is strictly inside a band. Not vacuous: the whole outline, without
    the bands, has segments inside them."""
    from sabcad import dropouts
    v = _by_style(**({} if stays == "tapered" else STRAIGHT_STAYS))[style]
    frame = solve(v)
    bands = []
    for n in ("chainstay", "seat_stay"):  # the default stays taper: the band narrows
        *facts, r = _stub_facts(frame, f"{n}_r", style == "plate")
        if stays == "tapered":
            begin_w, reach_w = _stub_half_widths(frame, v, f"{n}_r", style == "plate")
            bands.append(_band(*facts, begin_w, reach_w))
        else:
            bands.append(_band(*facts, r))
    lines = [i for i in _group(views_of(frame, v)[0], "OutlineDropoutSide")
             if isinstance(i, Line)]
    assert lines
    for line in lines:
        for band in bands:
            assert not _strictly_inside(_mid(line.a, line.b), band), (style, line)
    if style == "plate":
        w, h = dropouts.PLATE_LENGTH / 2, dropouts.PLATE_HEIGHT / 2
        ax, _, az = frame.nodes["rear_axle"]
        c = [(ax - w, az - h), (ax + w, az - h), (ax + w, az + h), (ax - w, az + h)]
        whole = list(zip(c, c[1:] + c[:1]))
    else:
        shape = dropouts.dropout_shape("rear", style, "r", frame, old=v["rear_old"],
                                       thickness=v["dropout_thickness"])
        pieces, cutouts = dropouts.shape_polygons(shape, dropouts.drawing_facets(12.0))
        whole = dropouts.outline_segments(pieces, cutouts[:1])
    assert any(_strictly_inside(_mid(*s), b) for s in whole for b in bands), style


def _pt(p):
    return (round(p[0], 6), round(p[1], 6))


@pytest.mark.parametrize("stays", ["tapered", "straight"])
@pytest.mark.parametrize("style", STYLES)
def test_stay_stubs(style, stays):
    """FR-19: each stay's centre line runs 80 mm from the axle along its projected
    direction (the right stays', on the drive side); its edges start at the projected tube
    end (with `plate`, the axle) with a square line across, and run to the same reach. Their
    spacing is the stay's diameter there: the OD straight, and for the default (tapered)
    stays the profile's (PRD 5.2), derived from the inputs."""
    v = _by_style(**({} if stays == "tapered" else STRAIGHT_STAYS))[style]
    frame = solve(v)
    view = views_of(frame, v)[0]
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        axle, u, begin, reach, r = _stub_facts(frame, f"{name}_r", style == "plate")
        assert reach == STAY_REACH
        [centre] = _group(view, f"Centre{tag}Side")
        assert centre.style == "centre"
        assert centre.a == pytest.approx(axle, abs=1e-9)
        assert centre.b == pytest.approx((axle[0] + 80 * u[0], axle[1] + 80 * u[1]), abs=1e-9)
        n = (-u[1], u[0])
        if stays == "tapered":
            half = dict(zip((begin, reach), _stub_half_widths(frame, v, f"{name}_r",
                                                               style == "plate")))
        else:
            half = {begin: r, reach: r}

        def at(k, s):
            return (axle[0] + k * u[0] + s * half[k] * n[0],
                    axle[1] + k * u[1] + s * half[k] * n[1])

        want = {frozenset([_pt(at(begin, s)), _pt(at(reach, s))]) for s in (1, -1)}
        want.add(frozenset([_pt(at(begin, 1)), _pt(at(begin, -1))]))
        edges = _group(view, f"Outline{tag}Side")
        # A zero-length line (a profile breakpoint at the tang, a float tie with the stub's
        # begin) is no edge: the recorded PDFs of other designs hold such lines.
        assert {frozenset([_pt(i.a), _pt(i.b)]) for i in edges
                if _pt(i.a) != _pt(i.b)} == want, tag
        assert all(i.style == "outline" for i in edges)


@pytest.mark.parametrize("style", STYLES)
def test_short_stay_stub_stops_at_its_node(style):
    """FR-19 (a stay shorter than the 80 mm stub, but long enough for FR-5): the
    chainstay's centre line and edges end at its far node's projection, never past it, and
    every edge has positive length."""
    import dropout_frames
    # straight: the default chainstay taper (250 mm) is longer than this 36 mm chainstay
    v = dropout_frames.values(rear_dropout=style, **dropout_frames.BASE, chainstay_length=36.0,
                              **STRAIGHT_STAYS)
    frame, problems = check(v)
    assert not problems, problems
    view = views_of(frame, v)[0]
    t = next(t for t in frame.tubes if t.name == "chainstay_r")
    axle, far = frame.nodes[t.end], frame.nodes[t.start]
    run = math.hypot(far[0] - axle[0], far[2] - axle[2])
    assert run < STAY_REACH
    [centre] = _group(view, "CentreChainstaySide")
    assert centre.b == pytest.approx((far[0], far[2]), abs=1e-9)
    edges = _group(view, "OutlineChainstaySide")
    assert all(math.dist(e.a, e.b) > 0 for e in edges)
    along = ((far[0] - axle[0]) / run, (far[2] - axle[2]) / run)
    long_edges = [e for e in edges if abs((e.b[0] - e.a[0]) * along[1]
                                          - (e.b[1] - e.a[1]) * along[0]) < 1e-9]
    assert len(long_edges) == 2  # the two along the stay; the third is the square end
    for e in long_edges:
        # the end is the one nearer the far node, and it is level with that node
        end = max((e.a, e.b), key=lambda p: p[0] * along[0] + p[1] * along[1])
        assert ((end[0] - far[0]) * along[0] + (end[1] - far[2]) * along[1]
                == pytest.approx(0, abs=1e-9))


def test_page3_grows_by_the_view():
    """FR-19, FR-21: page 3's height is that of the plan and true-length views (521 mm
    diamond, 559 mm Hellenic: the stacked stay lengths are STACK_STEP apart) plus the stay
    note's row (FR-20, 6 mm: 527 and 565 mm), and its width is
    their width plus the dropout view's and its 15 mm gap, rounded up (within 1 mm)."""
    for layout, h in (("diamond", 527), ("hellenic", 565)):
        v = dict(defaults(), layout=layout, design_name=layout)
        frame, path, _ = _render(v, f"rear-grows-{layout}")
        widths = [b[2] - b[0] for b in (view.bbox() for view in views_of(frame, v))]
        w_pt, h_pt = pdf_tools.page_sizes_pt(path)[2]
        assert h_pt / PT == pytest.approx(h, abs=0.01), layout
        without = sum(widths[1:]) + 2 * 15.0 + 2 * 15.0  # three views, two gaps, two margins
        # within 1 mm, and the 0.01 pt of the page size's rounding
        assert abs(w_pt / PT - math.ceil(without + widths[0] + 15.0)) <= 1.01, layout


def test_dropout_view_extremes_never_crash():
    """FR-19, FR-21 (range ends, every rear style): the rear views over the valid sweep of
    the dropout inputs have only finite coordinates and a non-empty dropout outline; page 3
    laid out from them is within 5000 mm a side; and the eye hole's circle clears both
    stays' bands."""
    import dropout_frames
    from sabcad.convex import inside, point_segment_distance
    from sabcad.drawing.primitives import item_points
    from sabcad.dropouts import tube_band
    from sabcad.pdf.page import TitleBlock, layout_page
    seen = set()
    for v, frame in dropout_frames.valid_sweep():
        if v["front_dropout"] != "vertical":
            continue  # the front style is not drawn
        seen.add(v["rear_dropout"])
        views = views_of(frame, v)
        for view in views:
            assert all(math.isfinite(c) for i in view.items for p in item_points(i)
                       for c in p), v["rear_dropout"]
        outline = _group(views[0], "OutlineDropoutSide")
        assert outline
        title = TitleBlock("x", TODAY, frame.layout, __version__, {}, ())
        page = layout_page(views, title)
        assert page.width_mm <= 5000 and page.height_mm <= 5000
        start = "node" if v["rear_dropout"] == "plate" else "tang"
        for circle in (i for i in outline if isinstance(i, Circle)):
            for name in ("chainstay_r", "seat_stay_r"):
                band = tube_band(frame, name, start=start)
                assert not inside(circle.centre, band), (v["rear_dropout"], name)
                assert min(point_segment_distance(circle.centre, a, b)
                           for a, b in zip(band, band[1:] + band[:1])) > circle.r, name
    assert seen == set(STYLES)


@pytest.mark.parametrize("name, changes", [
    ("diamond defaults", {}), ("hellenic defaults", {"layout": "hellenic"}),
    ("diamond track", {"rear_dropout": "track"})])
def test_dropout_outline_is_complete(name, changes):
    """FR-19, FR-11: nothing of the plate's outline is lost in hiding it under the stays:
    every segment of the core's outline of the drive-side rear plate whose midpoint is
    outside both stay bands appears in the drawn view (its midpoint is on a drawn line,
    within 0.005 mm)."""
    from sabcad import dropouts
    v = dict(defaults(), **changes)
    frame = solve(v)
    style = v["rear_dropout"]
    shape = dropouts.dropout_shape("rear", style, "r", frame, old=v["rear_old"],
                                   thickness=v["dropout_thickness"])
    facets = dropouts.drawing_facets(max(d.r for h in shape.pieces + shape.cutouts for d in h))
    pieces, cutouts = dropouts.shape_polygons(shape, facets)
    core = dropouts.outline_segments(pieces, cutouts[:1])  # the eye hole is a circle
    bands = [_band(*_stub_facts(frame, f"{n}_r", False)) for n in ("chainstay", "seat_stay")]
    drawn = [(i.a, i.b) for i in _group(views_of(frame, v)[0], "OutlineDropoutSide")
             if isinstance(i, Line)]
    kept = [s for s in core
            if not any(_strictly_inside(_mid(*s), b, eps=-1e-6) for b in bands)]
    assert len(kept) > 50 and len(drawn) >= len(kept) * 0.5  # not vacuous
    for s in kept:
        mid = _mid(*s)
        assert min(_dist(mid, a, b) for a, b in drawn) <= 0.005, (name, s)
