# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Validation and error reporting (PRD FR-5, FR-15c): one safe entry point, `check()`."""

import math
import re
from dataclasses import dataclass, replace

from sabcad.bb_joint import INSET_PARAMS
from sabcad.convex import point_segment_distance, segment_polygon_distance
from sabcad.dropouts import (
    DROPOUT_STYLES,
    has_tang,
    TANG_DISTANCE,
    plate_faces,
    slot_segment,
    band_pieces,
    tang_circle,
    tube_band,
)
from sabcad.crown import CROWN_CLEARANCE, crown_ods
from sabcad.curves import ARC_STEP, BendError, active, arc_middles, bend_names, leg_direction, path_of, polyline
from sabcad.layouts import LAYOUTS
from sabcad.model import DesignWarning, Frame, SolveError, Vec3
from sabcad.params import BENDABLE, PARAMS, by_name
from sabcad.search import golden_argmax
from sabcad.solve import solve
from sabcad.stay_tops import WRAPAROUND, built_cap_angle, cap_normal, cap_offset, stay_top_warnings
from sabcad.tapers import (
    developed_length,
    end_od,
    is_straight,
    od_along,
    od_at_point,
    physical_length,
)
from sabcad.wrap import length_inputs as wrap_length_inputs, wrap_geometry

_EPS = 1e-9  # mm: float slack on limits (inputs carry two decimals)
_TUBES = tuple(p.name[:-5] for p in PARAMS if p.name.endswith("_wall"))
F1_SPARE = 1.0  # mm: a tube must be longer than its tang by more than this
SLOT_CLEARANCE = 1.5  # mm: the slot's edge clears a stay or blade by at least this
BEND_CLEARANCE = 1.0  # mm: left and right bent tubes clear each other by at least this
# A wrap-around clears the down tube by at least this (surface to surface); it may touch the
# top tube, and is refused there only when it cuts in (a clearance of 0).
WRAP_CLEARANCE = {"top_tube": 0.0, "down_tube": 1.0}  # mm
JOIN_CLEARANCE = 1.0  # mm: a seat stay's solid clears the seat tube's top end and the BB shell by this
# An arc of radius R cut into steps of at most ARC_STEP of turn is off its chords by at most
# its sagitta, R (1 - cos(ARC_STEP / 2)) (0.0076 mm at R = 200, 0.038 mm at R = 1000): the
# slack of a check made on the polyline is this factor times the largest radius it covers.
SAGITTA = 1 - math.cos(ARC_STEP / 2)
SHARP_RADIUS = 3.0  # a bend radius below this many outside diameters is warned
TANGENT_WARN_DEG = 15.0  # an end tangent further than this off its chord is warned
# Per tube with a tang: its end, its dropout input, and its words in the texts.
_DROPOUT_TUBES = {
    "chainstay": ("rear", "rear_dropout", "chainstays", "chainstay"),
    "seat_stay": ("rear", "rear_dropout", "seat stays", "seat stay"),
    "fork_blade": ("front", "front_dropout", "fork blades", "fork blade"),
}


@dataclass(frozen=True)
class Problem:
    """One reason the input is invalid; `params` names the inputs involved."""

    params: tuple[str, ...]
    message: str


def safe_name(design_name: str) -> str:
    """The file-name form of a design name (FR-15c)."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", design_name)


def _fmt(x: float) -> str:
    return f"{x:g}"


def _not_finite(x) -> bool:
    try:
        return not math.isfinite(x)
    except OverflowError:  # an int too large for a float
        return True


def _check_param(param, values: dict) -> list[Problem]:
    name = param.name
    if name not in values:
        return [Problem((name,), f"{param.label} is missing ({name}).")]
    x = values[name]
    if param.choices is not None:
        if not isinstance(x, str) or x not in param.choices:
            options = ", ".join(param.choices)
            return [Problem((name,), f"{param.label} must be one of {options} ({name}).")]
        return []
    if isinstance(param.default, str):  # free text (design_name)
        if not isinstance(x, str):
            return [Problem((name,), f"{param.label} must be text ({name}).")]
        if not set(safe_name(x)) - {"_"}:
            return [Problem((name,), f"{param.label} must contain ASCII letters or digits "
                                     f"(or '-'); every other character becomes '_' in "
                                     f"file names ({name}).")]
        return []
    if isinstance(x, bool) or not isinstance(x, (int, float)) or _not_finite(x):
        return [Problem((name,), f"{param.label} must be a finite number ({name}).")]
    if x < param.minimum or x > param.maximum:
        return [Problem((name,), f"{param.label} must be between {_fmt(param.minimum)} "
                                 f"and {_fmt(param.maximum)} {param.unit} ({name}).")]
    return []


def validate(values: dict) -> list[Problem]:
    """Input-only checks (FR-5). Collects every problem; never raises on bad values."""
    problems: list[Problem] = []
    for param in PARAMS:
        problems += _check_param(param, values)
    bad = {n for p in problems for n in p.params}

    for tube in _TUBES:
        od, wall = f"{tube}_od", f"{tube}_wall"
        if not bad.intersection((od, wall)) and values[wall] >= values[od] / 2:
            problems.append(Problem(
                (wall, od), f"{by_name(wall).label} must be less than half the outside "
                            f"diameter ({wall}, {od})."))
        problems += _bore_closed(values, tube, bad)
    problems += _head_tube_joints(values, bad)
    problems += _stay_ends(values, bad)
    problems += _stay_tops_far_side(values, bad)
    problems += _bend_order(values, bad)
    problems += _wrap_inputs(values, bad)
    return problems


def _wrap_inputs(values: dict, bad: set) -> list[Problem]:
    """A wrap-around seat stay top (FR-5, FR-5a) needs the diamond layout, a join radius of at
    least the seat stay's outside diameter, and a seat stay that does not taper at its top end
    (the ring is at the large diameter). Each names the style input first."""
    if "ss_top_style" in bad or values["ss_top_style"] != WRAPAROUND:
        return []
    problems: list[Problem] = []
    if "layout" not in bad and values["layout"] != "diamond":
        problems.append(Problem(
            ("ss_top_style", "layout"),
            "A wrap-around seat stay top needs the diamond layout, as the stays wrap round "
            "the seat tube (ss_top_style, layout)."))
    names = ("ss_top_style", "ss_wrap_radius", "seat_stay_od")
    if not bad.intersection(names[1:]) \
            and values["ss_wrap_radius"] < values["seat_stay_od"] - _EPS:
        problems.append(Problem(
            names, f"Seat stay wrap join radius must be at least the seat stay outside "
                   f"diameter, {_fmt(values['seat_stay_od'])} mm ({', '.join(names)})."))
    taper = _taper_names(values, "seat_stay")
    if taper and not bad.intersection(taper) and values["seat_stay_taper_end"] == "top":
        names = ("ss_top_style", *taper)
        problems.append(Problem(
            names, f"A wrap-around seat stay has its ring at the large outside diameter, so it "
                   f"cannot taper at its top end ({', '.join(names)})."))
    return problems


def _plural(base: str) -> str:
    """'chainstay' -> 'chainstays', for the texts of a pair of tubes."""
    return by_name(f"{base}_od").label.removesuffix(" outside diameter").lower() + "s"


def _bend_order(values: dict, bad: set) -> list[Problem]:
    """Bend point 2 is farther from the dropout end than point 1 (FR-5), when both bend (a
    point with offset 0 is absent)."""
    problems: list[Problem] = []
    for base, (label, _, _) in BENDABLE.items():
        pos1, off1, _, _ = bend_names(base, 1)
        pos2, off2, _, _ = bend_names(base, 2)
        if bad.intersection((pos1, pos2, off1, off2)) or 0 in (values[off1], values[off2]):
            continue
        if values[pos2] <= values[pos1]:
            problems.append(Problem(
                (pos1, pos2), f"{label} bend 2 position must be farther from the dropout "
                              f"end than bend 1 ({pos1}, {pos2})."))
    return problems


def _bore_closed(values: dict, tube: str, bad: set) -> list[Problem]:
    """A tapered tube's wall is less than half its end diameter (FR-5), so its bore stays
    open. A straight tube has only its outside diameter's check."""
    wall, od, end_od, length = (f"{tube}_{n}" for n in ("wall", "od", "taper_od",
                                                       "taper_length"))
    if bad.intersection((wall, od, end_od, length)) or values[length] <= 0 \
            or values[end_od] == values[od] or values[wall] < values[end_od] / 2:
        return []
    return [Problem((wall, end_od), f"{by_name(wall).label} must be less than half the end "
                                    f"diameter ({wall}, {end_od}).")]


def _head_tube_joints(values: dict, bad: set) -> list[Problem]:
    """Each joint on the head tube, and the top tube's above the down tube's (FR-5)."""
    problems: list[Problem] = []
    offsets = ("top_tube_head_offset", "down_tube_head_offset")
    if "head_tube_length" in bad:
        return problems
    for offset in offsets:
        if offset not in bad and values[offset] > values["head_tube_length"]:
            problems.append(Problem(
                (offset, "head_tube_length"),
                f"{by_name(offset).label} must not exceed the head tube length "
                f"({offset}, head_tube_length)."))
    if not bad.intersection(offsets) and \
            sum(values[o] for o in offsets) >= values["head_tube_length"]:
        problems.append(Problem(
            (*offsets, "head_tube_length"),
            "Top tube head offset plus down tube head offset must be less than the head "
            "tube length, so the top tube joins the head tube above the down tube "
            "(top_tube_head_offset, down_tube_head_offset, head_tube_length)."))
    return problems


def _stay_ends(values: dict, bad: set) -> list[Problem]:
    """Each rear stay's dropout end (spacing / 2) lands within its plate (FR-5, FR-11)."""
    plate = ("rear_old", "dropout_thickness")
    if bad.intersection(plate):
        return []
    old, thickness = (values[n] for n in plate)
    inner, outer = plate_faces(old, thickness)
    problems: list[Problem] = []
    for spacing in ("cs_spacing_dropout", "ss_spacing_dropout"):
        if spacing in bad:
            continue
        if not inner - _EPS <= values[spacing] / 2 <= outer + _EPS:
            problems.append(Problem(
                (spacing, *plate),
                f"{by_name(spacing).label} must be between {_fmt(2 * inner)} and "
                f"{_fmt(2 * outer)} mm, so the stay ends land on the dropout plates, whose "
                f"inner faces are rear_old apart and which are dropout_thickness thick "
                f"({spacing}, rear_old, dropout_thickness)."))
    return problems


def _taper_names(values: dict, tube: str) -> tuple[str, ...]:
    """The taper inputs of `tube`, when it is not straight; none when it is."""
    if is_straight(values, tube):
        return ()
    return tuple(f"{tube}_taper_{k}" for k in ("end", "od", "length"))


def _far_side(values: dict, receiving_od: float, stay_od: float,
              names: tuple[str, ...]) -> list[Problem]:
    """A seat stay overlaps the tube it joins by at least 1 mm (FR-5), on the tube's far
    side too: there its overlap is the tube's OD + the stay's OD - ss_overlap, each at the
    joint (the stay's at its top end, the tube's where the stays join it). The near side is
    the ss_overlap input's lower bound, the same 1 mm."""
    tube = LAYOUTS[values["layout"]].receiving_tube
    least = by_name("ss_overlap").minimum
    limit = receiving_od + stay_od - least
    if values["ss_overlap"] <= limit + _EPS:
        return []
    return [Problem(names, f"Seat stay overlap must be at most {_fmt(limit)} mm, so each seat "
                           f"stay overlaps the {tube.replace('_', ' ')} it joins by at least "
                           f"{_fmt(least)} mm on the tube's far side ({', '.join(names)}).")]


def _far_side_names(values: dict, tube: str) -> tuple[str, ...]:
    return ("ss_overlap", f"{tube}_od", "seat_stay_od", *_taper_names(values, "seat_stay"),
            *_taper_names(values, tube))


def _stay_tops_far_side(values: dict, bad: set) -> list[Problem]:
    """The far-side overlap check (FR-5) from the inputs alone, for a straight receiving
    tube; one that tapers is checked after the solve, where the stays join it
    (_far_side_after_solve)."""
    if "layout" in bad:
        return []
    tube = LAYOUTS[values["layout"]].receiving_tube
    stay_taper = [f"seat_stay_taper_{k}" for k in ("end", "od", "length")]
    receiver_taper = [f"{tube}_taper_{k}" for k in ("end", "od", "length")]
    if bad.intersection(("ss_overlap", f"{tube}_od", "seat_stay_od", *stay_taper,
                         *receiver_taper)):
        return []
    if not is_straight(values, tube):
        return []
    return _far_side(values, values[f"{tube}_od"], end_od(values, "seat_stay", "top"),
                     _far_side_names(values, tube))


def _receiving_od(values: dict, frame: Frame) -> float:
    """The receiving tube's OD where the seat stays join it: its profile at the stay top
    node's place on its center line."""
    tube = next(t for t in frame.tubes
                if t.name == LAYOUTS[values["layout"]].receiving_tube)
    return od_at_point(frame.nodes, tube, frame.nodes["ss_top"])


def _far_side_after_solve(values: dict, frame: Frame) -> list[Problem]:
    """The far-side overlap check for a receiving tube that tapers (FR-5): its OD at the
    joint needs the solved frame. A straight one was checked from the inputs."""
    tube = LAYOUTS[values["layout"]].receiving_tube
    if is_straight(values, tube):
        return []
    return _far_side(values, _receiving_od(values, frame), end_od(values, "seat_stay", "top"),
                     _far_side_names(values, tube))


def _post_solve(values: dict, frame: Frame) -> list[Problem]:
    problems: list[Problem] = []

    ahead = frame.nodes["front_axle"][0] - frame.nodes["bb"][0]
    if ahead <= values["front_wheel_radius"]:
        names = ("top_tube_length", "head_tube_length", "head_angle", "fork_length",
                 "fork_rake", "front_wheel_radius")
        problems.append(Problem(
            names,
            f"The front axle is only {ahead:.0f} mm ahead of the bottom bracket; it must "
            f"be more than the front wheel radius, {_fmt(values['front_wheel_radius'])} "
            f"mm ({', '.join(names)})."))

    if frame.layout == "diamond":
        if values["seat_stay_offset"] > frame.numbers["seat_tube_ctc"]:
            problems.append(Problem(
                ("seat_stay_offset", "seat_tube_length", "seat_tube_extension"),
                "Seat stay offset must not exceed the seat tube length from the BB to the "
                "top tube (seat_stay_offset, seat_tube_length, seat_tube_extension)."))
    else:
        if values["hellenic_offset"] > frame.numbers["tube_length:top_tube"]:
            problems.append(Problem(
                ("hellenic_offset", "top_tube_length"),
                "Hellenic seat stay offset must not exceed the top tube length "
                "(hellenic_offset, top_tube_length)."))
        problems += _stays_clear_seat_tube(values, frame)
    problems += dropout_problems(values, frame)
    problems += _tapers_too_long(values, frame)
    problems += _far_side_after_solve(values, frame)
    problems += _bend_problems(values, frame)
    problems += _blades_overlap_steerer(values, frame)
    if values["ss_top_style"] == WRAPAROUND:
        problems += _wrap_problems(values, frame)
    if frame.layout == "diamond" and values["seat_stay_offset"] <= frame.numbers["seat_tube_ctc"]:
        problems += _stay_join_problems(values, frame)
    return problems


def _blades_overlap_steerer(values: dict, frame: Frame) -> list[Problem]:
    """The fork blades' sockets must not break into the steerer's bore (FR-5, FR-10): the
    blades' center spacing at the crown less the blade OD at its crown end must be at least the
    steerer's OD at its crown end plus CROWN_CLEARANCE. Both ODs are the tapered profile's at
    the crown (`crown_ods`). A socket can be wider than that OD (`_crown_warnings`)."""
    blade_od, _, steerer_od = crown_ods(frame)
    spacing = values["fork_blade_spacing_crown"]
    need = blade_od + steerer_od + CROWN_CLEARANCE
    if spacing >= need - _EPS:
        return []
    names = _crown_names(values)
    return [Problem(names, (
        f"Fork blades overlap the steerer at the crown: their centers are {_fmt(spacing)} mm "
        f"apart, less than the blade OD at the crown ({_fmt(blade_od)} mm) plus the steerer OD "
        f"at the crown ({_fmt(steerer_od)} mm) plus {_fmt(CROWN_CLEARANCE)} mm, "
        f"{_fmt(round(need, 2))} mm ({', '.join(names)})."))]


def _crown_names(values: dict) -> tuple[str, ...]:
    """The inputs that set the crown's spacing rules: the spacing, both ODs and their tapers."""
    return ("fork_blade_spacing_crown", "fork_blade_od", *_taper_names(values, "fork_blade"),
            "steerer_od", *_taper_names(values, "steerer"))


def _crown_warnings(values: dict, frame: Frame) -> list[DesignWarning]:
    """A design that passes the refusal above, but whose sockets come within CROWN_CLEARANCE of
    the steerer's bore (FR-5, FR-10): the spacing is under W + the steerer's OD +
    CROWN_CLEARANCE, W the sockets' width, the blade's widest OD between the socket floor and the
    crown's bottom face. That is more than the blade's OD at the crown end for a blade that
    tapers smaller at the crown. Under W + the steerer's OD the socket breaks into the bore. The
    design still builds."""
    _, socket, steerer_od = crown_ods(frame)
    spacing = values["fork_blade_spacing_crown"]
    need = socket + steerer_od + CROWN_CLEARANCE
    if spacing >= need - _EPS:
        return []
    names = _crown_names(values)
    return [DesignWarning(names, (
        f"Fork blade sockets come within {_fmt(CROWN_CLEARANCE)} mm of the steerer at the "
        f"crown: their centers are {_fmt(spacing)} mm apart, less than the blade's widest OD "
        f"in its socket ({_fmt(round(socket, 2))} mm) plus the steerer OD at the crown "
        f"({_fmt(steerer_od)} mm) plus {_fmt(CROWN_CLEARANCE)} mm, {_fmt(round(need, 2))} mm "
        f"({', '.join(names)})."))]


def _unit(v: Vec3) -> Vec3:
    length = math.sqrt(sum(x * x for x in v))
    return tuple(x / length for x in v)


def _stay_top_height(values: dict, frame: Frame) -> float:
    """How far up the seat tube's axis (mm from the BB) the highest point of the diamond seat
    stay's solid reaches near the seat tube (FR-5). The end of a capped or butted stay is a
    plane through its top node L (a butted one square to the end leg, a capped one turned by the
    cap angle: stay_tops.cap_normal), a disc of the stay's top radius r: the highest point of
    that disc is on its rim, u.L + r sqrt(1 - (u.n)^2) for the axis u and the plane's normal n,
    which counts the cap's full extent. A wrap-around's top is its ring's tube: the ring lies
    square to the axis through L, so r above L."""
    n = frame.nodes
    axis = _unit(tuple(t - b for t, b in zip(n["seat_tube_top"], n["bb"])))
    height = sum((p - b) * a for p, b, a in zip(n["ss_top_l"], n["bb"], axis))
    r = end_od(values, "seat_stay", "top") / 2
    if values["ss_top_style"] == WRAPAROUND:
        return height + r
    left = next(t for t in frame.tubes if t.name == "seat_stay_l")
    angle = built_cap_angle(values["ss_top_style"], values["ss_cap_angle"]) or 0.0
    normal = cap_normal(leg_direction(n, left, at_dropout=False), angle)
    across = sum(a * b for a, b in zip(axis, normal))
    return height + r * math.sqrt(max(0.0, 1 - across * across))


def _stay_segments(values: dict, frame: Frame):
    """The left diamond seat stay's solid as (p0, p1, od): straight segments of its center line
    from its top end to its dropout end, `od(t)` the outside diameter at the fraction t of
    one. A capped stay's top reaches past its node by cap_offset: that stretch is a segment
    of its own. A wrap-around is the whole wrap path (the right stay mirrors the left)."""
    n = frame.nodes
    left = next(t for t in frame.tubes if t.name == "seat_stay_l")
    if values["ss_top_style"] == WRAPAROUND:
        path = wrap_geometry(n, values).path
        total = path.length
        points = polyline(path)

        def mirrored(a, b):
            return lambda t: od_along(left, min(a + t * (b - a), total - a - t * (b - a)), total)

        return [(p0, p1, mirrored(a, b)) for (a, p0), (b, p1) in zip(points, points[1:])]
    segments = [(p0, p1, lambda t, f=f, p0=p0, p1=p1: f(t, tuple(a + t * (b - a)
                                                                 for a, b in zip(p0, p1))))
                for p0, p1, f in _stay_pieces(frame, left, "l")]
    angle = built_cap_angle(values["ss_top_style"], values["ss_cap_angle"])
    if angle:
        past = abs(cap_offset(end_od(values, "seat_stay", "top"), angle))
        leg = leg_direction(n, left, at_dropout=False)
        top = n["ss_top_l"]
        start = tuple(t - past * d for t, d in zip(top, leg))
        segments.insert(0, (start, top, lambda t: end_od(values, "seat_stay", "top")))
    return segments


def _shell_distance(point: Vec3, bb: Vec3, radius: float, half_width: float) -> float:
    """The distance from `point` to the BB shell: a solid cylinder along y centered on the BB."""
    x, y, z = (p - b for p, b in zip(point, bb))
    return math.hypot(max(0.0, math.hypot(x, z) - radius), max(0.0, abs(y) - half_width))


def _stay_shell_gap(values: dict, frame: Frame) -> float:
    """The least gap (mm) between the left diamond seat stay's solid and the BB shell's outer
    surface: per segment the distance of its center line to the shell (a convex function of the
    point, so golden-section search finds its least) less the stay's radius there. A segment
    that cannot come within 5 mm (the distance is 1-Lipschitz) is skipped."""
    bb = frame.nodes["bb"]
    radius, half = values["bb_shell_od"] / 2, values["bb_shell_width"] / 2
    best = math.inf
    for p0, p1, od in _stay_segments(values, frame):
        def gap(t, p0=p0, p1=p1, diameter=od):
            point = tuple(a + t * (b - a) for a, b in zip(p0, p1))
            return _shell_distance(point, bb, radius, half) - diameter(t) / 2
        reach = math.dist(p0, p1) / 2
        if (gap(0.0) + gap(1.0)) / 2 - reach - 5 > best:
            continue
        best = min(best, gap(0.0), gap(1.0), gap(golden_argmax(lambda t: -gap(t), 0.0, 1.0, 1e-9)))
    return best


def _stay_join_problems(values: dict, frame: Frame) -> list[Problem]:
    """The diamond seat stays may join anywhere on the seat tube (FR-5): the highest point of
    the stay's solid must be at least JOIN_CLEARANCE below the seat tube's top end, measured
    along its axis, and the stay's solid at least JOIN_CLEARANCE from the BB shell's outer
    surface. For a bend that does not fit, _bend_problems has the word."""
    n = frame.nodes
    cap = ("ss_cap_angle",) if values["ss_top_style"] == "capped" else ()
    names = ("seat_stay_offset", "seat_tube_length", "seat_tube_extension", "ss_top_style", *cap,
             *LAYOUTS["diamond"].stay_angle_inputs, "seat_stay_od", "ss_overlap", "seat_tube_od",
             *_taper_names(values, "seat_stay"), *_bend_labels(values, "seat_stay"))
    names = tuple(dict.fromkeys(names))
    problems: list[Problem] = []
    try:
        clear = values["seat_tube_length"] - _stay_top_height(values, frame)
        if clear < JOIN_CLEARANCE - _EPS:
            where = f"{clear:.1f} mm below" if clear >= 0 else f"{-clear:.1f} mm above"
            problems.append(Problem(
                names, f"The seat stay's solid reaches {where} the seat tube's top end; it must "
                       f"be at least {_fmt(JOIN_CLEARANCE)} mm below it, along the seat tube "
                       f"({', '.join(names)})."))
        gap = _stay_shell_gap(values, frame)
        if gap < JOIN_CLEARANCE - _EPS:
            shell = (*names, "bb_shell_od", "bb_shell_width")
            where = f"{gap:.1f} mm from" if gap >= 0 else f"{-gap:.1f} mm into"
            problems.append(Problem(
                shell, f"The seat stay's solid is {where} the BB shell's outer surface; it must "
                       f"be at least {_fmt(JOIN_CLEARANCE)} mm clear of it ({', '.join(shell)})."))
    except BendError:
        pass  # _bend_problems reports it
    return problems



def _axis_distance(frame: Frame, point: Vec3) -> float:
    """How far `point` is from the seat tube's axis (the line from the BB to the tube's top)."""
    a, b = frame.nodes["bb"], frame.nodes["seat_tube_top"]
    axis = [(q - p) / math.dist(a, b) for p, q in zip(a, b)]
    rel = [x - p for x, p in zip(point, a)]
    along = sum(r * u for r, u in zip(rel, axis))
    return math.dist(rel, [along * u for u in axis])


# What else, besides the wrap's own inputs, places each tube a wrap-around must clear.
_FRONT_END = ("head_angle", "head_tube_length", "top_tube_head_offset", "lower_stack",
              "fork_length", "fork_rake", "front_wheel_radius", "rear_wheel_radius")
_WRAP_NEIGHBORS = {
    # tube: (its node pair, the inputs that place it)
    "top_tube": (("st_tt", "tt_ht"), ("top_tube_od", "top_tube_length", "seat_angle",
                                      "seat_tube_length", "seat_tube_extension", *_FRONT_END)),
    "down_tube": (("bb", "dt_ht"), ("down_tube_od", "down_tube_head_offset", "top_tube_length",
                                    "seat_angle", "seat_tube_length", "seat_tube_extension",
                                    *_FRONT_END)),
}


def _wrap_problems(values: dict, frame: Frame) -> list[Problem]:
    """The refusals of a wrap-around the solve could not give (FR-5, FR-5a), the style input
    named first, in this order: the join's start is too near the dropout tang (with no seat
    stay bend, the join is the stay's first arc: F3, FR-11); the join's corner V is closer to
    the seat tube's axis than the stay's overlap allows; the wrap's surface within
    WRAP_CLEARANCE of the down tube, or cutting into the top tube; the join or a leg of the
    stay inside the seat tube by more than the designed overlap. Center-line distances are taken on the
    polyline of the path (curves.polyline), less each tube's radius at the closest points: a
    surface clearance."""
    geo = wrap_geometry(frame.nodes, values)
    n = frame.nodes
    problems: list[Problem] = []
    fit = wrap_length_inputs(values)

    tang = TANG_DISTANCE["seat_stay"]
    if has_tang(values["rear_dropout"]) and not active(values, "seat_stay"):
        start = geo.path.pieces[0].length  # the join is the first arc
        if too_short_for_tang(start, tang):
            names = ("rear_dropout", *fit)
            problems.append(Problem(
                names, f"The seat stays' wrap join starts {start:.1f} mm from the dropout along "
                       f"the tube; the rear dropout's {_fmt(tang)} mm tang needs more than "
                       f"{_fmt(tang + F1_SPARE)} mm ({', '.join(names)})."))

    seat = next(t for t in frame.tubes if t.name == "seat_tube")
    stay_r = values["seat_stay_od"] / 2
    needed = od_at_point(n, seat, n["ss_top"]) / 2 + stay_r - values["ss_overlap"]
    center = _axis_distance(frame, geo.corner)
    if center < needed - _EPS:
        names = ("ss_top_style", "ss_wrap_radius", "ss_overlap", "seat_tube_od", "seat_stay_od")
        problems.append(Problem(
            names, f"The wrap's join corner is {center:.1f} mm from the seat tube's axis; it "
                   f"needs at least {needed:.1f} mm (half the seat tube plus seat stay outside "
                   f"diameters, less the overlap) ({', '.join(names)})."))

    left = next(t for t in frame.tubes if t.name == "seat_stay_l")
    path = geo.path
    points = polyline(path)
    ring = (geo.left_length - _EPS, geo.left_length + geo.ring.length + _EPS)

    def stay_od(s: float) -> float:
        """The wrap tube's outside diameter at the distance `s` along it (it mirrors)."""
        return od_along(left, min(s, path.length - s), path.length)

    def closest(tube_nodes, od_of, *, skip_ring: bool):
        """(gap - need) is least here: the distance between center lines, less the radii, as
        (center distance, radii sum) for the worst pair of segments."""
        worst = None
        for (s0, p0), (s1, p1) in zip(points, points[1:]):
            if skip_ring and ring[0] <= s0 and s1 <= ring[1]:
                continue
            s, t, gap = segment_closest(p0, p1, *tube_nodes)
            on_tube = tuple(a + t * (b - a) for a, b in zip(*tube_nodes))
            radii = (od_of(on_tube) + stay_od(s0 + s * (s1 - s0))) / 2
            if worst is None or gap - radii < worst[0] - worst[1]:
                worst = gap, radii
        return worst

    for name, (pair, places) in _WRAP_NEIGHBORS.items():
        tube = next(t for t in frame.tubes if t.name == name)
        gap, radii = closest((n[pair[0]], n[pair[1]]), lambda p, t=tube: od_at_point(n, t, p),
                             skip_ring=False)
        need = WRAP_CLEARANCE[name]
        if gap - radii < need - _EPS:
            names = ("ss_top_style", "seat_stay_offset", "ss_wrap_radius", "ss_overlap",
                     "seat_stay_od", *places, *_bend_labels(values, "seat_stay"))
            names = tuple(dict.fromkeys(names))
            tube_name = name.replace("_", " ")
            if need == 0.0:
                message = (f"The wrap-around seat stay cuts into the {tube_name} by "
                           f"{radii - gap:.1f} mm; it may touch it but not cut in")
            else:
                what = f"overlaps the {tube_name} by {radii - gap:.1f} mm" if gap < radii \
                    else f"clears the {tube_name} by only {gap - radii:.1f} mm"
                message = (f"The wrap-around seat stay {what}; it needs at least "
                           f"{_fmt(need)} mm")
            problems.append(Problem(names, f"{message} ({', '.join(names)})."))

    gap, radii = closest((n["bb"], n["seat_tube_top"]),
                         lambda p: od_at_point(n, seat, p), skip_ring=True)
    slack = SAGITTA * max((p.radius for p in path.pieces
                           if hasattr(p, "radius") and p is not geo.ring), default=0.0)
    if gap - radii < -values["ss_overlap"] - _EPS - slack:
        names = ("ss_top_style", "ss_overlap", "seat_tube_od", "seat_stay_od", "ss_wrap_radius",
                 "seat_stay_offset", *_bend_labels(values, "seat_stay"))
        problems.append(Problem(
            names, f"The wrap-around seat stay's join or legs reach {-(gap - radii):.1f} mm into "
                   f"the seat tube; the overlap is {_fmt(values['ss_overlap'])} mm "
                   f"({', '.join(names)})."))
    return problems


def _bend_labels(values: dict, base: str) -> tuple[str, ...]:
    """The inputs of every bend of the tube `base` that exists."""
    return tuple(n for k, _ in active(values, base) for n in bend_names(base, k))


def _bend_problems(values: dict, frame: Frame) -> list[Problem]:
    """The refusals of bent tubes the solve could not give (FR-5), for the left tube of each
    pair, the right mirroring it: a radius below the tube's outside diameter at its arc, and
    left and right tubes closer than their outside diameters plus BEND_CLEARANCE."""
    problems: list[Problem] = []
    for base, (label, _, _) in BENDABLE.items():
        left = next(t for t in frame.tubes if t.name == f"{base}_l")
        if not left.bends:
            continue
        path = _left_path(values, frame, left, base)
        od_names = (f"{base}_od", *_taper_names(values, base))
        for (k, bend), s_mid in zip(active(values, base), arc_middles(path)):
            od = od_along(left, s_mid, path.length)
            if bend.radius < od - _EPS:
                names = (bend_names(base, k)[3], *od_names)
                problems.append(Problem(
                    names, f"{label} bend {k} radius {_fmt(bend.radius)} mm must be at least "
                           f"the tube's outside diameter there, {od:.1f} mm "
                           f"({', '.join(names)})."))
        if not _is_wrapped(values, base):  # a wrap's two stays are one tube, joined on purpose
            problems += _bent_pair_apart(values, frame, base, od_names)
    return problems


def _is_wrapped(values: dict, base: str) -> bool:
    return base == "seat_stay" and values["ss_top_style"] == WRAPAROUND


def _left_path(values: dict, frame: Frame, left, base: str):
    """The center line of the left tube `left` of the pair `base`: from its dropout node to its
    far node, a wrap-around stay's to the corner of its join, where its last leg ends."""
    if _is_wrapped(values, base):
        return wrap_geometry(frame.nodes, values).stay
    return path_of(frame.nodes, left)


def _bent_pair_apart(values: dict, frame: Frame, base: str, od_names) -> list[Problem]:
    """The left and right tubes of a bent pair clear each other: the least distance between
    their center lines is at least the mean of their outside diameters there + BEND_CLEARANCE.
    Straight tubes are not checked: the stays may meet or cross at the top by design
    (FR-5a)."""
    tubes = [next(t for t in frame.tubes if t.name == f"{base}_{s}") for s in "lr"]
    paths = [path_of(frame.nodes, t) for t in tubes]
    points = [polyline(p) for p in paths]
    worst = None
    for (a0, p0), (a1, p1) in zip(points[0], points[0][1:]):
        for (b0, q0), (b1, q1) in zip(points[1], points[1][1:]):
            s, t, gap = segment_closest(p0, p1, q0, q1)
            need = (od_along(tubes[0], a0 + s * (a1 - a0), paths[0].length)
                    + od_along(tubes[1], b0 + t * (b1 - b0), paths[1].length)) / 2 \
                + BEND_CLEARANCE
            if worst is None or gap - need < worst[0] - worst[1]:
                worst = gap, need
    gap, need = worst
    if gap >= need - _EPS:
        return []
    names = (*(n for n in _bend_labels(values, base)), *od_names)
    return [Problem(names, f"The {_plural(base)} pass {gap:.1f} mm apart (center lines); they "
                           f"need at least {need:.1f} mm (outside diameter plus "
                           f"{_fmt(BEND_CLEARANCE)} mm) ({', '.join(names)}).")]


def _tapers_too_long(values: dict, frame: Frame) -> list[Problem]:
    """Each taper is no longer than its tube between its physical ends (FR-5); the left of a
    pair stands for both. A straight tube is never refused."""
    problems: list[Problem] = []
    seen = set()
    for tube in frame.tubes:
        base = tube.name[:-2] if tube.name.endswith(("_l", "_r")) else tube.name
        length = values[f"{base}_taper_length"]
        if base in seen or tube.taper_node is None:  # straight: no taper to refuse
            continue
        seen.add(base)
        physical = physical_length(frame, tube)
        if _is_wrapped(values, base):  # one tube, a tang at each end: the taper must end
            # before the ring, at node L
            tang = (developed_length(frame, tube) - physical) / 2
            physical = wrap_geometry(frame.nodes, values).left_length - tang
        if length > physical + _EPS:
            label = by_name(f"{base}_od").label.removesuffix(" outside diameter").lower()
            name = f"{base}_taper_length"
            problems.append(Problem(
                (name,), f"The {label} taper is {length:.1f} mm long, longer than the {label} "
                         f"itself ({physical:.1f} mm) ({name})."))
    return problems


def length_inputs(tube: str, layout: str) -> tuple[str, ...]:
    """The inputs that set a "chainstay", "seat_stay" or "fork_blade" 3D length, after its
    dropout style input (FR-5): its chord's, and the offsets of its bends, any of which
    lengthens it (a bend's position, plane and radius do too, once its offset is not 0)."""
    offsets = tuple(bend_names(tube, k)[1] for k in (1, 2))
    if tube == "chainstay":
        return ("chainstay_length", *INSET_PARAMS, *offsets)
    if tube == "fork_blade":
        return ("fork_length", "fork_blade_spacing_crown", "front_old", "dropout_thickness",
                *offsets)
    if tube != "seat_stay":
        raise ValueError(f"No tang on tube {tube!r}.")
    lay = LAYOUTS[layout]
    return (*lay.stay_angle_inputs, *lay.receiving_length_inputs,
            *lay.receiving_place_inputs, "ss_spacing_dropout", "ss_overlap",
            f"{lay.receiving_tube}_od", "seat_stay_od", *offsets)


def _bent_length_inputs(values: dict, tube: str, layout: str) -> tuple[str, ...]:
    """`length_inputs` for these values: the bends that do not exist are not named; those
    that do are named in full."""
    bends = {n for k in (1, 2) for n in bend_names(tube, k)}
    return (*(n for n in length_inputs(tube, layout) if n not in bends),
            *_bend_labels(values, tube))


def _direction_inputs(tube: str, layout: str) -> tuple[str, ...]:
    """The inputs that set a tube's direction in the side view, after its style input."""
    if tube == "chainstay":
        return ("chainstay_length", "bb_drop")
    if tube == "fork_blade":
        return ("fork_length", "fork_rake", "head_angle")
    lay = LAYOUTS[layout]
    return (*lay.stay_angle_inputs, *lay.receiving_length_inputs, *lay.receiving_place_inputs)


def _names(style_input: str, inputs: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((style_input, *inputs)))


def too_short_for_tang(length: float, tang: float) -> bool:
    """F1's comparison (FR-5): a tube is refused unless longer than its tang by more than
    F1_SPARE."""
    return length <= tang + F1_SPARE + _EPS


def _tang_too_long(values: dict, frame: Frame, tube: str) -> Problem | None:
    """F1 (FR-5): the tube is not longer than its tang by more than F1_SPARE."""
    end, style_input, plural, _ = _DROPOUT_TUBES[tube]
    t = next(t for t in frame.tubes if t.name == f"{tube}_l")
    length = developed_length(frame, t)
    if _is_wrapped(values, tube):  # one tube: the stay is its part up to the ring
        length = wrap_geometry(frame.nodes, values).left_length
    tang = TANG_DISTANCE[tube]
    if not too_short_for_tang(length, tang):
        return None
    names = _names(style_input, _bent_length_inputs(values, tube, frame.layout))
    return Problem(names, f"The {plural} are {length:.2f} mm long; the {end} dropout's "
                          f"{_fmt(tang)} mm tang needs more than {_fmt(tang + F1_SPARE)} mm "
                          f"({', '.join(names)}).")


def slot_clearance(values: dict, frame: Frame, tube: str) -> float:
    """How far the dropout's slot center line is from the tube's tang disc and its band from
    the tang on, in the side plane (mm); `tube` is "chainstay", "seat_stay" or "fork_blade",
    and the end's style has a tang (`dropouts.has_tang`)."""
    end, style_input, _, _ = _DROPOUT_TUBES[tube]
    a, b = slot_segment(end, values[style_input], frame)
    disc = tang_circle(frame, f"{tube}_l", old=values[f"{end}_old"],
                       thickness=values["dropout_thickness"])
    band = tube_band(frame, f"{tube}_l", start="tang")
    # A flared stay's band is concave: the distance to a convex piece at a time, the least.
    return min(point_segment_distance(disc.center, a, b) - disc.r,
               *(segment_polygon_distance(a, b, piece) for piece in band_pieces(band)))


def _slot_runs_into(values: dict, frame: Frame, tube: str) -> Problem | None:
    """F2 (FR-5): the dropout's axle slot comes within SLOT_CLEARANCE of the tube's tang
    disc, or of its band from the tang on."""
    end, style_input, _, singular = _DROPOUT_TUBES[tube]
    style = DROPOUT_STYLES[(end, values[style_input])]
    if slot_clearance(values, frame, tube) >= style.slot_width / 2 + SLOT_CLEARANCE - _EPS:
        return None
    names = _names(style_input, _direction_inputs(tube, frame.layout))
    return Problem(names, f"The {end} dropout's axle slot runs into the {singular}: it must "
                          f"clear it by {_fmt(SLOT_CLEARANCE)} mm ({', '.join(names)}).")


def first_arc_start(frame: Frame, tube: str) -> float | None:
    """How far (mm, along the center line) the left `tube`'s first arc starts from its dropout
    node; None when it has no arc."""
    t = next(t for t in frame.tubes if t.name == f"{tube}_l")
    if not t.bends:
        return None
    pieces = path_of(frame.nodes, t).pieces
    if hasattr(pieces[0], "angle"):
        return 0.0
    return pieces[0].length if len(pieces) > 1 else None


def _tang_on_an_arc(values: dict, frame: Frame, tube: str) -> Problem | None:
    """F3 (FR-5, FR-11): a bent stay or blade's first arc starts more than the tang distance +
    F1_SPARE from the dropout node, so the tang lies on the first straight leg."""
    start = first_arc_start(frame, tube)
    tang = TANG_DISTANCE[tube]
    if start is None or not too_short_for_tang(start, tang):
        return None
    end, style_input, plural, _ = _DROPOUT_TUBES[tube]
    k, _ = min(active(values, tube), key=lambda kb: kb[1].pos)
    pos, offset, _, radius = bend_names(tube, k)
    names = (style_input, pos, radius, offset)
    return Problem(names, f"The {plural}' first bend starts {start:.1f} mm from the dropout "
                          f"along the tube; the {end} dropout's {_fmt(tang)} mm tang needs more "
                          f"than {_fmt(tang + F1_SPARE)} mm ({', '.join(names)}).")


def dropout_problems(values: dict, frame: Frame) -> list[Problem]:
    """The dropout refusals (FR-5), for the left side (the right mirrors it) and the ends
    whose style has a tang (`dropouts.has_tang`: not `plate`, not `cut_to_fit`): F1 for each
    tube too short for its tang, then F2, in the same order, for each tube F1 did not refuse,
    then F3 (a bend that puts the tang on an arc) for each tube neither refused. One problem per
    tube pair."""
    tubes = [t for t, (_, style_input, _, _) in _DROPOUT_TUBES.items()
             if has_tang(values[style_input])]
    f1 = {t: _tang_too_long(values, frame, t) for t in tubes}
    f2 = {t: _slot_runs_into(values, frame, t) for t in tubes if not f1[t]}
    f3 = {t: _tang_on_an_arc(values, frame, t) for t in tubes if not (f1[t] or f2.get(t))}
    return [p for p in (*f1.values(), *f2.values(), *f3.values()) if p]


def _stay_pieces(frame: Frame, stay, side: str):
    """A seat stay's center line as segments (p0, p1, od), `od(s, point)` the stay's outside
    diameter at the fraction s of the segment, `point` on it: the one segment from the top
    node to the dropout node when straight; when bent, the polyline of its curve."""
    n = frame.nodes
    if not stay.bends:
        return [(n[f"ss_top_{side}"], n[f"ss_dropout_{side}"],
                 lambda s, point: od_at_point(n, stay, point))]
    path = path_of(n, stay)
    points = polyline(path)
    return [(p0, p1, lambda s, point, a=a, b=b: od_along(stay, a + s * (b - a), path.length))
            for (a, p0), (b, p1) in zip(points, points[1:])]


def _stays_clear_seat_tube(values: dict, frame: Frame) -> list[Problem]:
    """Hellenic seat stays pass the seat tube without touching it (FR-5): the shortest
    3D distance between each stay's center line and the seat tube's center line (segments,
    node to node) is at least half the sum of the two tubes' ODs at the points where they
    are closest (the stay's with its taper, the seat tube's with its own). A bent stay's
    center line is its curve."""
    n = frame.nodes
    seat_tube = next(t for t in frame.tubes if t.name == "seat_tube")
    worst = None
    for side in "lr":
        stay = next(t for t in frame.tubes if t.name == f"seat_stay_{side}")
        for p0, p1, stay_od in _stay_pieces(frame, stay, side):
            s, t, gap = segment_closest(p0, p1, n["bb"], n["seat_tube_top"])
            on_stay = tuple(a + s * (b - a) for a, b in zip(p0, p1))
            on_tube = tuple(a + t * (b - a) for a, b in zip(n["bb"], n["seat_tube_top"]))
            need = (od_at_point(n, seat_tube, on_tube) + stay_od(s, on_stay)) / 2
            if worst is None or gap - need < worst[0] - worst[1]:
                worst = gap, need
    gap, need = worst
    if gap >= need - _EPS:
        return []
    # The overlap and the top tube's OD set the stays' spacing at the top (FR-5a).
    names = ("ss_overlap", "top_tube_od", "ss_spacing_dropout", "hellenic_offset",
             "seat_tube_od", "seat_stay_od")
    return [Problem(names, f"The seat stays pass {gap:.1f} mm from the seat tube's center "
                           f"line; they need at least {_fmt(need)} mm (half the seat tube "
                           f"plus seat stay outside diameters) to clear it "
                           f"({', '.join(names)}).")]


def segment_distance(p0: Vec3, p1: Vec3, q0: Vec3, q1: Vec3) -> float:
    """Shortest distance between the segments p0-p1 and q0-q1."""
    return segment_closest(p0, p1, q0, q1)[2]


def segment_closest(p0: Vec3, p1: Vec3, q0: Vec3, q1: Vec3) -> tuple[float, float, float]:
    """(s, t, distance) of the closest points p0 + s(p1 - p0) and q0 + t(q1 - q0) of two
    segments, s and t in [0, 1] (closest points by clamping; Ericson, Real-Time Collision
    Detection, 5.1.9)."""
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def sub(a, b):
        return tuple(x - y for x, y in zip(a, b))

    def clamp(x):
        return min(1.0, max(0.0, x))

    d1, d2, r = sub(p1, p0), sub(q1, q0), sub(p0, q0)
    a, e, f = dot(d1, d1), dot(d2, d2), dot(d2, r)
    eps = 1e-12
    if a <= eps and e <= eps:  # both segments are points
        return 0.0, 0.0, math.dist(p0, q0)
    if a <= eps:  # p is a point: closest point on q
        s, t = 0.0, clamp(f / e)
    else:
        c = dot(d1, r)
        if e <= eps:  # q is a point: closest point on p
            s, t = clamp(-c / a), 0.0
        else:
            b = dot(d1, d2)
            denom = a * e - b * b
            s = clamp((b * f - c * e) / denom) if denom > 0 else 0.0  # parallel: any s
            t = (b * s + f) / e
            if t < 0 or t > 1:  # clamp t and recompute s for that end of q
                t = clamp(t)
                s = clamp((b * t - c) / a)
    return s, t, math.dist([x + s * y for x, y in zip(p0, d1)],
                           [x + t * y for x, y in zip(q0, d2)])


def _design_warnings(values: dict, frame: Frame) -> tuple[DesignWarning, ...]:
    """What is not invalid, but warned (FR-5, FR-5a), for valid values, in this order:
    chainstays that overhang the BB shell faces, by -cs_inset_bb (the solved spacing gives
    exactly that inset, PRD 5.4; exactly flush, inset 0, is no overhang); then the seat
    stay tops' warnings, butted stays with partial overlap and stays that meet at the top
    (sabcad.stay_tops); then the bend warnings; then the crown's: sockets within 2 mm of the
    steerer."""
    warnings = []
    inset = values["cs_inset_bb"]
    if inset < 0:
        warnings.append(DesignWarning(("cs_inset_bb",), f"Chainstays overhang the BB shell "
                                                        f"faces by {-inset:.2f} mm "
                                                        f"(cs_inset_bb)."))
    tube = LAYOUTS[values["layout"]].receiving_tube
    warnings += stay_top_warnings(
        style=values["ss_top_style"], overlap=values["ss_overlap"],
        stay_od=end_od(values, "seat_stay", "top"),
        receiving_od=_receiving_od(values, frame), receiving_tube=tube)
    warnings += _bend_warnings(values, frame)
    warnings += _crown_warnings(values, frame)
    return tuple(warnings)


def _bend_warnings(values: dict, frame: Frame) -> list[DesignWarning]:
    """Bent tubes' warnings (FR-5), for the left tube of each pair: a bend radius below
    SHARP_RADIUS outside diameters (at least 1, or it is refused), then an end tangent more
    than TANGENT_WARN_DEG off the chord, the dropout end's first."""
    warnings = []
    for base, (label, _, _) in BENDABLE.items():
        left = next(t for t in frame.tubes if t.name == f"{base}_l")
        if not left.bends:
            continue
        path = _left_path(values, frame, left, base)
        bends = active(values, base)
        od_names = (f"{base}_od", *_taper_names(values, base))
        for (k, bend), s_mid in zip(bends, arc_middles(path)):
            od = od_along(left, s_mid, path.length)
            if bend.radius < SHARP_RADIUS * od - _EPS:
                warnings.append(DesignWarning(
                    (bend_names(base, k)[3], *od_names),
                    f"{label} bend {k} radius {_fmt(bend.radius)} mm is less than "
                    f"{_fmt(SHARP_RADIUS)} times the outside diameter there, {od:.1f} mm "
                    f"({bend_names(base, k)[3]})."))
        a, b = frame.nodes[left.end], frame.nodes[left.start]
        chord = tuple((q - p) / math.dist(a, b) for p, q in zip(a, b))
        names = tuple(n for k, _ in bends for n in (bend_names(base, k)[i] for i in (1, 0, 2)))
        for end, tangent in (("dropout", path.start_tangent), ("far", path.end_tangent)):
            cosine = max(-1.0, min(1.0, sum(c * t for c, t in zip(chord, tangent))))
            degrees = math.degrees(math.acos(cosine))
            if degrees > TANGENT_WARN_DEG + _EPS:
                warnings.append(DesignWarning(
                    names, f"The {label.lower()} tangent at its {end} end is {degrees:.1f} "
                           f"degrees off its chord, more than {_fmt(TANGENT_WARN_DEG)} "
                           f"({', '.join(names)})."))
    return warnings


def check(values: dict) -> tuple[Frame | None, list[Problem]]:
    """Validate, solve and run post-solve checks; Frame is None if any problem exists.
    A valid frame carries its design warnings (FR-5)."""
    problems = validate(values)
    if problems:
        return None, problems
    try:
        frame = solve(values)
    except SolveError as err:
        return None, [Problem(tuple(err.params), str(err))]
    problems = _post_solve(values, frame)
    if problems:
        return None, problems
    return replace(frame, warnings=_design_warnings(values, frame)), []
