# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Side-view solver: builder dimensions to a solved frame (PRD 5.3).

Coordinates per PRD 5.1: origin at the BB centre, x forward, z up, mid-plane y = 0.
Angles in the inputs are degrees from horizontal.
"""

import math

from . import curves, tapers, wrap
from .bb_joint import spacing_for_inset
from .dropouts import plate_mid
from .layouts import LAYOUTS, along
from .model import Frame, SolveError, Tube, Vec3
from .params import BENDABLE, by_name
from .stay_tops import WRAPAROUND, TipCause, TipUndefined, length_to_tip, top_spacing


# Main tubes: name -> (start node, end node, inputs that set its length).
_MAIN_TUBES = {
    "top_tube": ("st_tt", "tt_ht", ("top_tube_length",)),
    "down_tube": ("bb", "dt_ht", ("down_tube_head_offset", "head_tube_length")),
    "seat_tube": ("bb", "seat_tube_top", ("seat_tube_length",)),
    "head_tube": ("head_tube_bottom", "head_tube_top", ("head_tube_length",)),
}


def _xz(x: float, z: float) -> Vec3:
    return (x, 0.0, z)


def solve(values: dict) -> Frame:
    """Solve the side view (PRD 5.3 steps 1-6) and compute every derived number."""
    v = values
    sa = math.radians(v["seat_angle"])
    ha = math.radians(v["head_angle"])
    drop = v["bb_drop"]

    # Step 1: rear axle.
    if drop >= v["chainstay_length"]:
        raise SolveError(("bb_drop", "chainstay_length"),
                         "BB drop must be less than the chainstay length "
                         "(bb_drop, chainstay_length).")
    rear_axle = (-math.sqrt(v["chainstay_length"] ** 2 - drop ** 2), drop)

    # Step 2: front axle height.
    front_z = drop + (v["front_wheel_radius"] - v["rear_wheel_radius"])

    # Step 3: front end relative to the front axle at x = 0. a points up and back along
    # the steering axis; n is perpendicular to it, pointing forward.
    a = (-math.cos(ha), math.sin(ha))
    n = (math.sin(ha), math.cos(ha))
    if v["fork_rake"] >= v["fork_length"]:
        raise SolveError(("fork_rake", "fork_length"),
                         "Fork rake must be less than the fork length "
                         "(fork_rake, fork_length).")
    along_axis = math.sqrt(v["fork_length"] ** 2 - v["fork_rake"] ** 2)

    def on_axis(start, dist):
        return (start[0] + dist * a[0], start[1] + dist * a[1])

    crown = on_axis((-v["fork_rake"] * n[0], front_z - v["fork_rake"] * n[1]), along_axis)
    ht_bottom = on_axis(crown, v["lower_stack"])
    ht_top = on_axis(ht_bottom, v["head_tube_length"])
    tt_ht = on_axis(ht_top, -v["top_tube_head_offset"])
    dt_ht = on_axis(ht_bottom, v["down_tube_head_offset"])

    # Step 4: seat tube/top tube intersection and seat tube top.
    seat_dir = (-math.cos(sa), math.sin(sa))
    ctc = v["seat_tube_length"] - v["seat_tube_extension"]
    if ctc <= 0:
        raise SolveError(("seat_tube_length", "seat_tube_extension"),
                         "Seat tube extension must be less than the seat tube length "
                         "(seat_tube_length, seat_tube_extension).")
    st_tt = (ctc * seat_dir[0], ctc * seat_dir[1])
    st_top = (v["seat_tube_length"] * seat_dir[0], v["seat_tube_length"] * seat_dir[1])

    # Step 5: front-end x so that |tt_ht - st_tt| = top_tube_length; root with the head
    # tube in front of the seat tube (tt_ht.x > st_tt.x).
    dz = tt_ht[1] - st_tt[1]
    disc = v["top_tube_length"] ** 2 - dz ** 2
    if disc < 0:
        raise SolveError(
            ("top_tube_length", "head_tube_length", "seat_tube_length"),
            "No front-end position gives this top tube length "
            "(top_tube_length, head_tube_length, seat_tube_length).")
    shift = st_tt[0] + math.sqrt(disc) - tt_ht[0]

    def front(p):
        return _xz(p[0] + shift, p[1])

    nodes: dict[str, Vec3] = {
        "bb": _xz(0.0, 0.0),
        "rear_axle": _xz(*rear_axle),
        "front_axle": _xz(shift, front_z),
        "crown_race": front(crown),
        "head_tube_bottom": front(ht_bottom),
        "head_tube_top": front(ht_top),
        "tt_ht": front(tt_ht),
        "dt_ht": front(dt_ht),
        "st_tt": _xz(*st_tt),
        "seat_tube_top": _xz(*st_top),
    }

    # Step 6: every tube must have positive length.
    tubes = []
    numbers: dict[str, float] = {}
    for name, (start, end, params) in _MAIN_TUBES.items():
        length = math.dist(nodes[start], nodes[end])
        if length <= 0:
            raise SolveError(params, f"The {name.replace('_', ' ')} has zero length "
                                     f"({', '.join(params)}).")
        tubes.append(Tube(name, start, end, v[f"{name}_od"], v[f"{name}_wall"]))
        numbers[f"tube_length:{name}"] = length

    top = nodes["head_tube_top"]
    fa = nodes["front_axle"]
    ra = nodes["rear_axle"]
    numbers.update({
        "stack": top[2],
        "reach": top[0],
        "effective_top_tube": top[0] + top[2] / math.tan(sa),
        "top_tube_slope": math.degrees(math.atan2(tt_ht[1] - st_tt[1],
                                                  nodes["tt_ht"][0] - st_tt[0])),
        "seat_tube_ctc": ctc,
        "down_tube_length": math.dist(nodes["bb"], nodes["dt_ht"]),
        "front_center": math.dist(nodes["bb"], fa),
        "wheelbase": fa[0] - ra[0],
        "trail": (v["front_wheel_radius"] * math.cos(ha) - v["fork_rake"]) / math.sin(ha),
        "bb_height": v["rear_wheel_radius"] - drop,
    })
    _add_3d(v, nodes, tubes, numbers)
    frame = Frame(layout=v["layout"], nodes=nodes, tubes=tuple(tubes), numbers=numbers)
    return tapers.attach(frame, v)


def _layout(v: dict):
    try:
        return LAYOUTS[v["layout"]]
    except KeyError:
        raise SolveError(("layout",), f"Unknown layout {v['layout']!r} "
                                      f"(layout).") from None


def _add_3d(v: dict, nodes: dict, tubes: list, numbers: dict) -> None:
    """Add the left/right rear triangle, fork blades and steerer (PRD 5.4). The chainstay
    spacing at the BB is the one that gives cs_inset_bb (derived number cs_spacing_bb, PRD
    5.3); a SolveError when no spacing gives it. The seat stays' spacing at the top is
    derived from their overlap on the tube they join (ss_spacing_top, FR-5a), kept as it is
    at zero or below, so the stays cross; ss_overlap is echoed, and seat_stay_tip is the
    stays' length to their tip (none for a wrap-around, whose seat stays are one tube: both
    sides' tube_length is the whole wrap's, sabcad.wrap). A bent stay or blade (PRD 5.2) has
    its bends in `Tube.bends`; its tube_length is the developed length of its centre line,
    and chord_length its node to node distance; a SolveError when its bends do not fit."""
    layout = _layout(v)
    wrapped = v["ss_top_style"] == WRAPAROUND
    if wrapped and layout.name != "diamond":
        raise SolveError(("ss_top_style", "layout"),
                         "A wrap-around seat stay top needs the diamond layout "
                         "(ss_top_style, layout).")
    nodes["ss_top"] = layout.stay_top(nodes, v)
    receiving_od = _receiving_od(v, nodes, tubes, layout)
    # A wrap's ring is at the stay's large OD, whatever its taper (FR-5a).
    stay_od = v["seat_stay_od"] if wrapped else tapers.end_od(v, "seat_stay", "top")
    numbers["ss_spacing_top"] = top_spacing(receiving_od, stay_od, v["ss_overlap"])
    numbers["ss_overlap"] = v["ss_overlap"]
    try:
        numbers["cs_spacing_bb"] = spacing_for_inset(
            v["cs_inset_bb"], bb=nodes["bb"], rear_axle=nodes["rear_axle"],
            cs_spacing_dropout=v["cs_spacing_dropout"],
            chainstay_od=tapers.end_od(v, "chainstay", "bb"),
            bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"])
    except SolveError as err:
        raise _name_taper_od(err, v) from None

    def pair(base: str, point: Vec3, spacing: float) -> None:
        x, _, z = point
        nodes[f"{base}_l"] = (x, spacing / 2, z)
        nodes[f"{base}_r"] = (x, -spacing / 2, z)

    pair("cs_bb", nodes["bb"], numbers["cs_spacing_bb"])
    pair("cs_dropout", nodes["rear_axle"], v["cs_spacing_dropout"])
    pair("ss_top", nodes["ss_top"], numbers["ss_spacing_top"])
    pair("ss_dropout", nodes["rear_axle"], v["ss_spacing_dropout"])
    pair("fork_crown", nodes["crown_race"], v["fork_blade_spacing_crown"])
    # Fork blade ends on the front plates' mid-plane (FR-11).
    pair("fork_dropout", nodes["front_axle"],
         2 * plate_mid(v["front_old"], v["dropout_thickness"]))

    # Steerer: along the steering axis from the crown race through the head tube top.
    nodes["steerer_top"] = _extend(nodes["crown_race"], nodes["head_tube_top"],
                                   v["steerer_length_above"])

    pairs = (("chainstay", "cs_bb", "cs_dropout"), ("seat_stay", "ss_top", "ss_dropout"),
             ("fork_blade", "fork_crown", "fork_dropout"))
    members = [(f"{t}_{s}", f"{a}_{s}", f"{b}_{s}", t) for t, a, b in pairs for s in "lr"]
    members.append(("steerer", "crown_race", "steerer_top", "steerer"))
    paths = {}
    wrapped_path = _wrap_path(v, nodes) if wrapped else None
    for name, start, end, size in members:
        bends = tuple(b for _, b in curves.active(v, size)) if size in BENDABLE else ()
        tube = Tube(name, start, end, v[f"{size}_od"], v[f"{size}_wall"], bends=bends,
                    wrap_radius=v["ss_wrap_radius"] if wrapped and size == "seat_stay" else 0.0)
        tubes.append(tube)
        chord = math.dist(nodes[start], nodes[end])
        numbers[f"tube_length:{name}"] = chord
        if size in BENDABLE:
            numbers[f"chord_length:{name}"] = chord
        if wrapped and size == "seat_stay":  # one tube: both sides are its whole length
            numbers[f"tube_length:{name}"] = wrapped_path.length
        elif bends:
            paths[name] = _bent_path(v, nodes, tube, size)
            numbers[f"tube_length:{name}"] = paths[name].length
    if not wrapped:  # a wrap has no tip: its top is not cut
        numbers["seat_stay_tip"] = _seat_stay_tip(v, nodes, layout, receiving_od,
                                                  paths.get("seat_stay_l"))


def _wrap_path(v: dict, nodes: dict):
    """The wrap tube's centre line (sabcad.wrap); a SolveError naming the inputs at fault
    when the ring or the join does not fit, or the seat stay's bends do not (FR-5)."""
    try:
        return wrap.wrap_path(nodes, v)
    except wrap.WrapError as err:
        raise SolveError(err.params, str(err)) from None
    except curves.BendError as err:
        raise _bend_error(v, err, "seat_stay") from None


def _bent_path(v: dict, nodes: dict, tube: Tube, base: str):
    """The centre line of a bent stay or blade; a SolveError naming the bend inputs at fault
    when its bends do not fit (FR-5)."""
    try:
        return curves.path_of(nodes, tube)
    except curves.BendError as err:
        raise _bend_error(v, err, base) from None


def _bend_error(v: dict, err: curves.BendError, base: str) -> SolveError:
    """The SolveError for bends of the tube `base` that do not fit."""
    label = by_name(f"{base}_od").label.removesuffix(" outside diameter")
    ks = [k for k, _ in curves.active(v, base)]
    if err.index is not None:
        k = ks[err.index]
        names = (curves.bend_names(base, k)[0],)
        text = f"{label} bend {k} {err}"
    else:
        names = tuple(n for k in ks for n in curves.bend_names(base, k))
        text = f"The {label.lower()} bends do not fit: {err}"
    return SolveError(names, f"{text} ({', '.join(names)}).")


def _name_taper_od(err: SolveError, v: dict) -> SolveError:
    """A chainstay joint refusal, naming `chainstay_taper_od` for `chainstay_od` when the
    chainstay tapers at the BB end, where that diameter is the one the joint uses (FR-5)."""
    if tapers.end_od(v, "chainstay", "bb") == v["chainstay_od"]:
        return err
    params = tuple("chainstay_taper_od" if n == "chainstay_od" else n for n in err.params)
    return SolveError(params, str(err).replace("chainstay_od", "chainstay_taper_od"))


def _receiving_od(v: dict, nodes: dict, tubes: list, layout) -> float:
    """The receiving tube's OD where the seat stays join it, at the top node's place on its
    centre line (FR-5a): its profile there when it tapers."""
    partial = tapers.attach(Frame(v["layout"], nodes, tuple(tubes), {}), v)
    tube = next(t for t in partial.tubes if t.name == layout.receiving_tube)
    return tapers.od_at_point(nodes, tube, nodes["ss_top"])


def _seat_stay_tip(v: dict, nodes: dict, layout, receiving_od: float, path=None) -> float:
    """The seat stays' length to their tip (FR-5a; the stays mirror, so the left one's), along
    the curve when they bend (`path` is the left stay's centre line): its developed length
    plus what the tip adds beyond the top node, found for a straight stay along the end leg.
    Geometry with no defined tip (in practice a stay within 1 degree of parallel to the tube
    it joins) is a SolveError naming the inputs of its cause (_tip_inputs). Any other error,
    such as a style or cap angle validation refuses first, propagates: it is a fault in the
    caller, not in the design."""
    start, end, _ = _MAIN_TUBES[layout.receiving_tube]
    dropout_end, top = nodes["ss_dropout_l"], nodes["ss_top_l"]
    if path is not None:  # a stay along the end leg, as long as the chord
        chord = math.dist(dropout_end, top)
        dropout_end = tuple(t - chord * d for t, d in zip(top, path.end_tangent))
    try:
        tip = length_to_tip(
            dropout_end=dropout_end, top_node=top,
            stay_od=tapers.end_od(v, "seat_stay", "top"), style=v["ss_top_style"],
            cap_angle_deg=v["ss_cap_angle"], receiving_axis=(nodes[start], nodes[end]),
            receiving_od=receiving_od)
        return tip if path is None else path.length + tip - chord
    except TipUndefined as err:
        names = _tip_inputs(err.cause, layout)
        raise SolveError(names, f"{str(err).removesuffix('.')} ({', '.join(names)}).") \
            from None


def _tip_inputs(cause: TipCause, layout) -> tuple[str, ...]:
    """The inputs to name when the seat stay's tip is not defined (FR-5a), by its cause."""
    match cause:
        case TipCause.NEAR_PARALLEL:
            return layout.stay_angle_inputs
        case TipCause.ZERO_LENGTH_AXIS:
            return layout.receiving_length_inputs
        case TipCause.ZERO_LENGTH_STAY | TipCause.VERTICAL_STAY:
            # The stay's two ends: placed in side view as for its angle, and sideways by
            # the spacing at the dropout and the derived spacing at the top, which the
            # overlap, the receiving tube's OD and the stay's OD set (FR-5a).
            return layout.stay_angle_inputs + ("ss_spacing_dropout", "ss_overlap",
                                               f"{layout.receiving_tube}_od", "seat_stay_od")
    raise AssertionError(f"no inputs for {cause}")


def _extend(start: Vec3, through: Vec3, beyond: float) -> Vec3:
    """The point `beyond` mm past `through` on the line start -> through."""
    return along(start, through, math.dist(start, through) + beyond,
                 ("head_tube_length", "lower_stack"))
