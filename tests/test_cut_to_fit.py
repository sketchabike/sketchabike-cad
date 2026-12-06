# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Not listed (cut to fit): a dropout style for a dropout the library does not hold (PRD FR-11,
FR-18, FR-19, FR-19a, FR-20).

At a `cut_to_fit` end the stays (rear) or fork blades (front) are drawn and cut to the axle, as
`plate` does, but no dropout is drawn or built, there is no tang, and pages 2 and 3 carry a note
that the stays or blades are cut to fit. The oracle for every drawing, cut and tube is the
`plate` style at the same end, which already runs the tubes to the node; the dropouts' absence is
read off the drawing's group names and the 3D model's part names.
"""

import hashlib
import json
import math
import re
from collections import defaultdict

import pdf_tools
import pytest
from straight import straight_defaults

from sabcad import design_io
from sabcad.cutlist import cut_list, cut_list_csv
from sabcad.drawing import compose
from sabcad.drawing.along import (AXLE_OVERHANG, OLD_TICK, chainstay_along,
                                  seat_stay_along)
from sabcad.drawing.primitives import Line, Marked, Polyline
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.dropouts import CUT_TO_FIT, PLATE_LENGTH, TANG_DISTANCE, cut_notes, has_tang
from sabcad.params import by_name, defaults
from sabcad.solve import solve
from sabcad.validate import check, dropout_problems, first_arc_start

REAR_NOTE = "Stays are drawn center to center to the axle; cut them to fit the dropout."
FRONT_NOTE = "Fork blades are drawn to the axle; cut them to fit the dropout."
REAR_CTF = {"rear_dropout": "cut_to_fit"}
FRONT_CTF = {"front_dropout": "cut_to_fit"}
BOTH_CTF = {**REAR_CTF, **FRONT_CTF}
BOTH_PLATE = {"rear_dropout": "plate", "front_dropout": "plate"}
STRAIGHT_STAYS = {"seat_stay_taper_length": 0.0, "chainstay_taper_length": 0.0}
HELLENIC = {"layout": "hellenic"}
# The groups that are the dropout drawn: the Side view's and page 3's, and the chainstay along
# view's plate symbols, for which a `cut_to_fit` rear draws an axle line and ticks (FR-19a).
PLATE_SYMBOLS = {"OutlineChainstayAlongDropoutL", "OutlineChainstayAlongDropoutR"}
DROPOUT_GROUPS = {"OutlineDropoutRear", "OutlineDropoutFront", "OutlineDropoutSide"} | PLATE_SYMBOLS
AXLE_MARKS = {"CenterChainstayAlongAxle", "OutlineChainstayAlongOldTicks"}
# The chainstay along view's dimensions that start behind the dropout node, so differ from the
# `plate` view's: O.L.D. between the ticks, and the dropout spacing's extension lines.
BEHIND_DIMS = {"DimChainstayAlongOld", "DimChainstayAlongSpacingDropout"}
NUMBER = re.compile(r"-?\d+\.?\d*(?:e-?\d+)?")
WRAP = {"ss_top_style": "wraparound"}
DESIGNS = {"diamond": {}, "hellenic": HELLENIC, "wrap-around": WRAP}


def solved(**overrides):
    values = dict(defaults(), **overrides)
    frame, problems = check(values)
    assert problems == [], problems
    return values, frame


def groups(items, into=None):
    """Tag -> every leaf item (as text) of the groups so tagged, nested groups included."""
    into = defaultdict(list) if into is None else into
    for item in items:
        if isinstance(item, Marked):
            into[item.tag] += [repr(i) for i in item.items if not isinstance(i, Marked)]
            groups(item.items, into)
    return into


def same(mine, theirs, tag=""):
    """`mine` and `theirs`, lists of items as text, are the same items: the same text round the
    numbers, which agree to 1e-9 mm (a view placed clear of a side view with other dropouts
    in it differs in the last bits)."""
    assert len(mine) == len(theirs), tag
    for a, b in zip(mine, theirs):
        assert NUMBER.sub("#", a) == NUMBER.sub("#", b), tag
        assert [float(x) for x in NUMBER.findall(a)] == pytest.approx(
            [float(x) for x in NUMBER.findall(b)], abs=1e-9), tag


def views_of(values, frame):
    """Every drawing the change touches, by name: the Side view, page 2's, page 3's and the
    tabs' views."""
    named = {"side": side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values),
             "page2": compose.page2_view(frame, values),
             "tab_chainstays": chainstay_along(
                 frame, side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values),
                 **compose._sizes(values), tire=values, dropouts=values)}
    named.update({f"page3_{v.name}": v for v in compose.page3_views(frame, values)})
    return named


# --- the input ------------------------------------------------------------------------


def test_choices():
    """FR-11, 5.2: each end's list ends with the new style and its label; the defaults stand."""
    for name, default in (("rear_dropout", "vertical_hanger"), ("front_dropout", "vertical")):
        p = by_name(name)
        assert (p.choices[-1], p.choice_labels[-1]) == ("cut_to_fit", "Not listed (cut to fit)")
        assert p.choices[-2] == "plate"
        assert p.default == default


def test_has_tang():
    """FR-11: every library style has a tang; `plate` and `cut_to_fit` have none."""
    assert [has_tang(s) for s in ("vertical_hanger", "vertical", "track", "plate",
                                  CUT_TO_FIT)] == [True, True, True, False, False]


@pytest.mark.parametrize("ends", [REAR_CTF, FRONT_CTF, BOTH_CTF])
def test_valid_with_no_warning(ends):
    """FR-5, FR-11: at the defaults, the style adds no refusal and no warning."""
    frame, problems = check(dict(defaults(), **ends))
    assert problems == [] and frame is not None
    assert frame.warnings == ()


def test_stay_ends_still_within_the_plate():
    """FR-5: each rear stay end (spacing / 2) lies within its plate's band; the rule applies to
    `cut_to_fit` as to `plate`, as `dropout_thickness` still describes the builder's dropout."""
    for stay in ("cs_spacing_dropout", "ss_spacing_dropout"):
        problems = {}
        for style in ("plate", "cut_to_fit"):
            values = dict(straight_defaults(), rear_dropout=style, **{stay: 147.01})
            frame, found = check(values)
            assert frame is None
            problems[style] = [(p.params, p.message) for p in found]
        assert problems["cut_to_fit"] == problems["plate"] != []
        assert problems["plate"][0][0] == (stay, "rear_old", "dropout_thickness")
        ok = check(dict(straight_defaults(), rear_dropout="cut_to_fit", **{stay: 147.0}))
        assert ok[1] == []


# --- the tang rules (FR-5) ------------------------------------------------------------------


def _messages(values):
    return [p.message for p in dropout_problems(values, solve(values))]


def test_tang_rules_skipped():
    """FR-5, FR-11: F1 (a blade or stay shorter than its tang) and F2 (the slot runs into the
    stay) refuse a library style and not `cut_to_fit`, as `plate`."""
    blade = dict(straight_defaults(), fork_length=25.23, fork_rake=10)
    assert len(_messages(blade)) == 1 and "mm long" in _messages(blade)[0]
    assert _messages(dict(blade, front_dropout="plate")) == []
    assert _messages(dict(blade, front_dropout="cut_to_fit")) == []

    stay = dict(straight_defaults(), chainstay_length=35.6, bb_drop=0, bb_shell_width=60,
                cs_inset_bb=-20, chainstay_od=10, bb_shell_od=20, rear_old=90,
                cs_spacing_dropout=96, ss_spacing_dropout=96, **STRAIGHT_STAYS)
    assert len(_messages(stay)) == 1 and "mm long" in _messages(stay)[0]
    assert _messages(dict(stay, rear_dropout="cut_to_fit")) == []

    slot = dict(straight_defaults(), chainstay_length=250, bb_drop=182, **STRAIGHT_STAYS)
    assert len(_messages(slot)) == 1 and "axle slot" in _messages(slot)[0]
    assert _messages(dict(slot, rear_dropout="cut_to_fit")) == []


def _bend_near_the_dropout(base):
    """The defaults with the first bend of `base` (radius 150, offset 20) moved, by bisection,
    to where its arc starts 0.5 mm inside the F3 limit: the tang distance + 1 mm (FR-5). The
    second bend stays as the defaults have it."""
    def design(pos):
        return dict(defaults(), **{f"{base}_bend1_pos": pos, f"{base}_bend1_radius": 150.0,
                                   f"{base}_bend1_offset": 20.0})

    lo, hi = 45.0, 120.0  # an arc that starts at `lo` is too near, one at `hi` is clear
    for _ in range(60):
        mid = (lo + hi) / 2
        if first_arc_start(solve(design(mid)), base) < TANG_DISTANCE[base] + 0.5:
            lo = mid
        else:
            hi = mid
    return design(lo)


@pytest.mark.parametrize("base, end", [("chainstay", "rear"), ("fork_blade", "front")])
def test_f3_skipped_with_the_defaults_bends(base, end):
    """FR-5 (Review Focus 4): the defaults' stays and blades have two bends each. With the first
    bend placed so the tang would lie on its arc, a library style refuses and `cut_to_fit` (like
    `plate`) does not."""
    values = _bend_near_the_dropout(base)
    assert any("first bend starts" in m for m in _messages(values))
    for style in ("plate", "cut_to_fit"):
        frame, problems = check(dict(values, **{f"{end}_dropout": style}))
        assert problems == [] and frame is not None, style


# The wrap-around's join starts 24.1 mm from the dropout (a seat tube 300 mm, a chainstay 150 mm,
# a 68 degree seat angle, a join radius at the edge of fitting): F3's rule for a stay with no
# bend, whose first arc is the join (validate._wrap_problems).
WRAP_NEAR = dict(straight_defaults(), ss_top_style="wraparound", seat_tube_length=300,
                 chainstay_length=150, seat_angle=68, ss_wrap_radius=103.819, **STRAIGHT_STAYS)


def test_wrap_around_tang_rule_skipped():
    """FR-5 (Review Focus 3): a wrap-around whose join starts within the tang's reach of the
    dropout is refused with a library style; `plate` and `cut_to_fit` pass the same design."""
    _, problems = check(dict(WRAP_NEAR, rear_dropout="vertical_hanger"))
    assert [p.message for p in problems if "wrap join starts" in p.message] != []
    for style in ("plate", "cut_to_fit"):
        frame, problems = check(dict(WRAP_NEAR, rear_dropout=style))
        assert problems == [] and frame is not None, style


# --- the cut list --------------------------------------------------------------------------


@pytest.mark.parametrize("layout", DESIGNS)
@pytest.mark.parametrize("end, tubes", [(REAR_CTF, ("Chainstay", "Seat stay")),
                                        (FRONT_CTF, ("Fork blade",))])
def test_cut_list_runs_to_the_node(layout, end, tubes):
    """FR-35, FR-11: a `cut_to_fit` end's tubes are cut to the node: every row equals the
    `plate` row, and its Cut length exceeds the library dropout's by the tang. The other end's
    rows are those of the default dropouts."""
    ctf, frame_ctf = solved(**DESIGNS[layout], **end)
    plate, frame_plate = solved(**DESIGNS[layout], **{k: "plate" for k in end})
    lib, frame_lib = solved(**DESIGNS[layout])
    if layout == "wrap-around":  # one tube for both stays, one row (FR-5a, FR-35)
        tubes = tuple("Seat stay wrap" if t == "Seat stay" else t for t in tubes)
    rows = {k: {r.tube: r for r in cut_list(f, v)} for k, (v, f) in
            {"ctf": (ctf, frame_ctf), "plate": (plate, frame_plate),
             "lib": (lib, frame_lib)}.items()}
    for tube in tubes:
        assert rows["ctf"][tube] == rows["plate"][tube]
        assert rows["ctf"][tube].cut > rows["lib"][tube].cut
        assert rows["ctf"][tube].end_a == "square"
    for tube in set(rows["lib"]) - set(tubes):
        assert rows["ctf"][tube] == rows["lib"][tube], tube


# --- the drawings --------------------------------------------------------------------------


@pytest.mark.parametrize("layout", DESIGNS)
def test_drawings_end_at_the_node(layout):
    """FR-18, FR-19, FR-19a (Review Focus 5): with both ends `cut_to_fit`, every drawing of
    the Side view, both along views and page 3 is the `plate` design's but for the dropouts: the
    same stay and blade outlines, center lines, axle marks and dimensions, and no dropout group
    at either end (absent, not empty)."""
    ctf, frame_ctf = solved(**DESIGNS[layout], **BOTH_CTF)
    plate, frame_plate = solved(**DESIGNS[layout], **BOTH_PLATE)
    for name, view in views_of(ctf, frame_ctf).items():
        mine, theirs = groups(view.items), groups(views_of(plate, frame_plate)[name].items)
        assert not DROPOUT_GROUPS & set(mine), name
        # The `plate` drawing has each `cut_to_fit` end's dropout group, and only those are gone.
        # The chainstay along view (page 2, the Chainstays tab) draws an axle line and ticks in
        # place of the plate symbols (FR-19a); its O.L.D. and dropout spacing dimensions start
        # behind the dropout node, so they alone differ.
        along = name in ("page2", "tab_chainstays")
        gone = {"side": {"OutlineDropoutRear", "OutlineDropoutFront"},
                "page2": {"OutlineDropoutRear", "OutlineDropoutFront"} | PLATE_SYMBOLS,
                "tab_chainstays": PLATE_SYMBOLS,
                "page3_dropout_side": {"OutlineDropoutSide"}}.get(name, set())
        assert gone <= set(theirs), name
        assert set(theirs) - set(mine) == gone, name
        assert set(mine) - set(theirs) == (AXLE_MARKS if along else set()), name
        for tag in set(mine) - AXLE_MARKS - (BEHIND_DIMS if along else set()):
            same(mine[tag], theirs[tag], (name, tag))
    assert {"OutlineChainstay", "OutlineSeatStay", "OutlineForkBlade"} <= set(
        groups(side_view(frame_ctf, bb_shell_od=ctf["bb_shell_od"], dropouts=ctf).items))


@pytest.mark.parametrize("end, kept, gone", [
    (REAR_CTF, "OutlineDropoutFront", "OutlineDropoutRear"),
    (FRONT_CTF, "OutlineDropoutRear", "OutlineDropoutFront")])
def test_the_other_end_is_unchanged(end, kept, gone):
    """FR-18: with one end `cut_to_fit` the other end's dropout group is the default's."""
    ctf, frame_ctf = solved(**end)
    lib, frame_lib = solved()
    mine = groups(side_view(frame_ctf, bb_shell_od=ctf["bb_shell_od"], dropouts=ctf).items)
    base = groups(side_view(frame_lib, bb_shell_od=lib["bb_shell_od"], dropouts=lib).items)
    assert gone not in mine and mine[kept] == base[kept] and kept in base and gone in base


def test_page_3_has_no_dropout_view_group_for_a_cut_to_fit_rear():
    """FR-19: page 3's dropout view has no plate for `cut_to_fit` (the group is absent), and its
    stubs run from the node as `plate`'s do; the true-length views are those of `plate`."""
    ctf, frame_ctf = solved(**REAR_CTF)
    plate, frame_plate = solved(rear_dropout="plate")
    mine = {v.name: groups(v.items) for v in compose.page3_views(frame_ctf, ctf)}
    theirs = {v.name: groups(v.items) for v in compose.page3_views(frame_plate, plate)}
    assert "OutlineDropoutSide" not in mine["dropout_side"]
    assert "OutlineDropoutSide" in theirs["dropout_side"]
    for view in mine:
        for tag in mine[view]:
            assert mine[view][tag] == theirs[view][tag], (view, tag)


def test_along_views_end_at_the_node():
    """FR-19a: both along views' stay outlines are `plate`'s (the node), not the library
    dropout's (the tang)."""
    ctf, frame_ctf = solved(**REAR_CTF)
    plate, frame_plate = solved(rear_dropout="plate")
    lib, frame_lib = solved()

    def along(values, frame):
        side = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
        sizes = {k: values[k] for k in ("rear_old", "dropout_thickness", "bb_shell_od",
                                        "bb_shell_width")}
        return (groups(chainstay_along(frame, side, **sizes, dropouts=values).items),
                groups(seat_stay_along(frame, side, dropouts=values).items))

    for mine, theirs, other in zip(along(ctf, frame_ctf), along(plate, frame_plate),
                                   along(lib, frame_lib)):
        for tag in (t for t in mine if t.startswith("Outline") and "Along" in t
                    and "Dropout" not in t and "Bb" not in t and "OldTicks" not in t):
            same(mine[tag], theirs[tag], tag)
            assert mine[tag] != other[tag], tag


def _leaves(view, tag):
    """The leaf items of the one group tagged `tag` in `view` (nested groups included)."""
    found = []

    def walk(items):
        for item in items:
            if isinstance(item, Marked):
                if item.tag == tag:
                    found.append([i for i in item.items if not isinstance(i, Marked)])
                walk(item.items)

    walk(view.items)
    assert len(found) == 1, (tag, len(found))
    return found[0]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _unit_of(a, b):
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


@pytest.mark.parametrize("view_name", ["page2", "tab_chainstays"])
@pytest.mark.parametrize("ends", [REAR_CTF, BOTH_CTF])
def test_chainstay_view_has_an_axle_line_and_ticks(ends, view_name):
    """FR-19a: a `cut_to_fit` rear draws no plate symbols in the chainstay view: a center line
    through the axle, `rear_old` + 2 AXLE_OVERHANG long, with a tick OLD_TICK long square to it
    at each of y = +-rear_old/2, and the O.L.D. dimension measuring between the ticks (its
    extension lines start OLD_TICK/2 behind the axle, the dropout spacing's the same behind its
    node, where `plate` starts them PLATE_LENGTH/2 behind)."""
    ctf, frame_ctf = solved(**ends)
    plate, frame_plate = solved(**{k: "plate" for k in ends})
    mine = views_of(ctf, frame_ctf)[view_name]
    theirs = views_of(plate, frame_plate)[view_name]
    old = ctf["rear_old"]
    assert not PLATE_SYMBOLS & set(groups(mine.items))

    [axle] = _leaves(mine, "CenterChainstayAlongAxle")
    assert isinstance(axle, Polyline) and axle.style == "center" and len(axle.points) == 2
    assert math.dist(*axle.points) == pytest.approx(old + 2 * AXLE_OVERHANG)
    # The axle in the view: the middle of the `plate` view's two plates, in the same place.
    plates = [_leaves(theirs, f"OutlineChainstayAlongDropout{s}")[0].points for s in "LR"]
    centers = [(sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4) for pts in plates]
    axle_node = ((centers[0][0] + centers[1][0]) / 2, (centers[0][1] + centers[1][1]) / 2)
    assert ((axle.points[0][0] + axle.points[1][0]) / 2,
            (axle.points[0][1] + axle.points[1][1]) / 2) == pytest.approx(axle_node)
    along = _unit_of(*axle.points)

    ticks = _leaves(mine, "OutlineChainstayAlongOldTicks")
    assert len(ticks) == 2 and all(isinstance(t, Line) and t.style == "outline" for t in ticks)
    spots = []
    for tick in ticks:
        assert math.dist(tick.a, tick.b) == pytest.approx(OLD_TICK)
        mid = ((tick.a[0] + tick.b[0]) / 2, (tick.a[1] + tick.b[1]) / 2)
        spots.append(mid)
        v = _unit_of(tick.a, tick.b)
        assert v[0] * along[0] + v[1] * along[1] == pytest.approx(0, abs=1e-9)  # square to it
        off = _sub(mid, axle_node)  # centered on the axle line, at y = +-rear_old/2 from the axle
        assert abs(off[0] * along[0] + off[1] * along[1]) == pytest.approx(old / 2)
        assert abs(off[0] * v[0] + off[1] * v[1]) == pytest.approx(0, abs=1e-9)
    assert math.dist(*spots) == pytest.approx(old)

    # The dimensions, behind the axle. d2: the ticks' direction, pointing from them to the axle.
    d2 = _unit_of(ticks[0].a, ticks[0].b)
    dim = {tag: [i for i in _leaves(mine, tag) if isinstance(i, Line)]
           for tag in ("DimChainstayAlongOld", "DimChainstayAlongSpacingDropout")}
    base = {tag: [i for i in _leaves(theirs, tag) if isinstance(i, Line)] for tag in dim}
    line = max(dim["DimChainstayAlongOld"], key=lambda ln: math.dist(ln.a, ln.b)).a
    if d2[0] * (axle_node[0] - line[0]) + d2[1] * (axle_node[1] - line[1]) < 0:
        d2 = (-d2[0], -d2[1])  # forward: from the dimension lines toward the axle
    for tag, lines in dim.items():
        parallel = [ln for ln in lines if abs(_cross(_unit_of(ln.a, ln.b), d2)) < 1e-9
                    and math.dist(ln.a, ln.b) > 1e-9]
        longest = max(lines, key=lambda ln: math.dist(ln.a, ln.b))
        if tag.endswith("Old"):
            assert math.dist(longest.a, longest.b) == pytest.approx(old)  # between the ticks
        # Extension lines run along d2, and the near end of each is OLD_TICK/2 - PLATE_LENGTH/2
        # nearer the node than the `plate` view's. Their near end: the one larger along d2.
        base_parallel = [ln for ln in base[tag] if abs(_cross(_unit_of(ln.a, ln.b), d2)) < 1e-9
                         and math.dist(ln.a, ln.b) > 1e-9]
        assert len(parallel) == len(base_parallel) == 2
        near = lambda ln: max((ln.a, ln.b), key=lambda p: p[0] * d2[0] + p[1] * d2[1])  # noqa: E731
        got = sorted((near(ln) for ln in parallel), key=lambda p: p[0] * along[0] + p[1] * along[1])
        was = sorted((near(ln) for ln in base_parallel),
                     key=lambda p: p[0] * along[0] + p[1] * along[1])
        for p, q in zip(got, was):
            shift = _sub(p, q)
            assert shift[0] * d2[0] + shift[1] * d2[1] == pytest.approx(
                PLATE_LENGTH / 2 - OLD_TICK / 2)
            assert abs(_cross(shift, d2)) == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize("rear", ["cut_to_fit", "plate", "vertical_hanger"])
def test_the_chainstays_tab_has_the_marks_by_style(rear):
    """FR-19a: the Chainstays tab (where its chainstay view sits beside the dropout view)
    has the plate symbols for every rear style but `cut_to_fit`, which has the axle line and
    ticks in their place."""
    values, frame = solved(rear_dropout=rear)
    tags = set(groups(compose.tab_views(frame, values)["chainstays"].items))
    ctf = rear == "cut_to_fit"
    assert (PLATE_SYMBOLS <= tags) is not ctf and not (PLATE_SYMBOLS & tags and ctf)
    assert (AXLE_MARKS <= tags) is ctf and not (AXLE_MARKS & tags and not ctf)


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


# --- the notes -------------------------------------------------------------------------------


def test_notes():
    """FR-20: the notes name the end, rear then front, and only for `cut_to_fit` ends."""
    assert cut_notes(defaults()) == ()
    assert cut_notes(dict(defaults(), **REAR_CTF)) == (REAR_NOTE,)
    assert cut_notes(dict(defaults(), **FRONT_CTF)) == (FRONT_NOTE,)
    assert cut_notes(dict(defaults(), **BOTH_CTF)) == (REAR_NOTE, FRONT_NOTE)
    assert cut_notes(dict(defaults(), **BOTH_PLATE)) == ()


def _page_texts(tmp_path, values):
    frame, problems = check(values)
    assert problems == []
    path = tmp_path / "sheet.pdf"
    path.write_bytes(make_pdf(frame, values, "2026-12-06"))
    return [" ".join(pdf_tools.text(path, page).split()) for page in (1, 2, 3, 4)]


@pytest.mark.parametrize("ends", [{}, REAR_CTF, FRONT_CTF, BOTH_CTF])
def test_the_pdf_carries_the_notes_on_pages_2_and_3_only(tmp_path, ends):
    """FR-20: each note is in pages 2 and 3's title block, in the order rear then front, and
    in no other page; with no `cut_to_fit` end, no note appears."""
    texts = _page_texts(tmp_path, dict(defaults(), **ends))
    notes = cut_notes(dict(defaults(), **ends))
    for page in (1, 4):
        assert not any(n in texts[page - 1] for n in (REAR_NOTE, FRONT_NOTE)), page
    for page in (2, 3):
        text = texts[page - 1]
        assert [n in text for n in (REAR_NOTE, FRONT_NOTE)] == [
            n in notes for n in (REAR_NOTE, FRONT_NOTE)], page
        positions = [text.index(n) for n in notes]
        assert positions == sorted(positions)


# --- the 3D model ----------------------------------------------------------------------------


def _digest(solid) -> str:
    """The solid's mesh as a sorted set of triangles (vertices to 5 decimals, each from its
    least vertex), hashed: the same shape gives the same digest in any order."""
    vertices, faces = solid.mesh()
    triangles = []
    for face in faces:
        for i in range(1, len(face) - 1):
            t = [tuple(round(vertices[k][c], 5) + 0.0 for c in range(3))
                 for k in (face[0], face[i], face[i + 1])]
            j = t.index(min(t))
            triangles.append(tuple(t[j:] + t[:j]))
    return hashlib.sha256(repr(sorted(triangles)).encode()).hexdigest()[:16]


REAR_TUBES = ("chainstay_l", "chainstay_r", "seat_stay_l", "seat_stay_r")
FRONT_TUBES = ("fork_blade_l", "fork_blade_r")
# (design, end, the parts that are that end's stays or blades, the parts that are not built,
# the other end's dropouts). A wrap-around seat stay is one part, `seat_stay_l`.
CASES_3D = [
    pytest.param({}, "rear", REAR_TUBES, (), ("dropout_front_l", "dropout_front_r"),
                 id="diamond-rear"),
    pytest.param({}, "front", FRONT_TUBES, (), ("dropout_rear_l", "dropout_rear_r"),
                 id="diamond-front"),
    pytest.param(WRAP, "rear", ("chainstay_l", "chainstay_r", "seat_stay_l"), ("seat_stay_r",),
                 ("dropout_front_l", "dropout_front_r"), id="wrap-around-rear"),
    pytest.param(WRAP, "front", FRONT_TUBES, ("seat_stay_r",),
                 ("dropout_rear_l", "dropout_rear_r"), id="wrap-around-front"),
]


@pytest.mark.pythonscad
@pytest.mark.parametrize("design, end, tubes, absent, others", CASES_3D)
def test_3d_has_no_dropout_at_that_end(design, end, tubes, absent, others):
    """FR-9, FR-11: no dropout part at a `cut_to_fit` end; its stays or blades are `plate`'s
    solids (to the node, square), and every other part is the library design's. Every named
    part must be built in all three designs, and `absent` ones in none."""
    from sabcad_3d.solids import part_solids
    key = {f"{end}_dropout": "cut_to_fit"}
    ctf, frame_ctf = solved(**design, **key)
    plate, frame_plate = solved(**design, **{f"{end}_dropout": "plate"})
    lib, frame_lib = solved(**design)
    mine, theirs, base = (part_solids(f, v) for f, v in
                          ((frame_ctf, ctf), (frame_plate, plate), (frame_lib, lib)))
    assert not {f"dropout_{end}_l", f"dropout_{end}_r"} & set(mine)
    assert set(mine) == set(base) - {f"dropout_{end}_l", f"dropout_{end}_r"}
    for built in (mine, theirs, base):
        assert set(tubes) <= set(built) and not set(absent) & set(built)
    for name in tubes:
        assert _digest(mine[name]) == _digest(theirs[name]) != _digest(base[name]), name
    for name in set(mine) - set(tubes):
        assert _digest(mine[name]) == _digest(base[name]), name
    assert set(others) <= set(mine)


@pytest.mark.pythonscad
def test_3d_both_ends_build_a_solid():
    """FR-12: with no dropout at either end the frame is still one solid."""
    from sabcad_3d.solids import frame_solid, part_solids
    values, frame = solved(**BOTH_CTF)
    assert not [n for n in part_solids(frame, values) if n.startswith("dropout_")]
    assert frame_solid(frame, values) is not None


# --- a saved design ----------------------------------------------------------------------------


def test_save_and_load():
    """FR-13 (Review Focus 1): a design with `cut_to_fit` at both ends, saved to JSON and
    loaded, has the same values and draws the same; no format change."""
    values, frame = solved(**BOTH_CTF)
    text = design_io.to_json(values)
    doc = json.loads(text)
    assert doc["values"]["rear_dropout"] == doc["values"]["front_dropout"] == "cut_to_fit"
    loaded = design_io.from_json(text)
    assert loaded == values
    again, frame2 = solved(**loaded)
    assert cut_list_csv(cut_list(frame2, again)) == cut_list_csv(cut_list(frame, values))
    for name, view in views_of(values, frame).items():
        assert groups(views_of(again, frame2)[name].items) == groups(view.items), name
