# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The cut list: for each tube, the size, taper, center-to-center length, finished
cut length, the cut at each end, the twist between the miters and the bends. Pure geometry
from the solved frame: no engine.

Rows (CutRow), in build order: seat tube, top tube, down tube, head tube, chainstay,
seat stay, fork blade, steerer; the left and right of a pair share one row (Qty 2). A tube's
End A is the end at the BB (the lower end of a main tube) or the dropout (a stay or blade, so
a bent tube's bends, measured from the dropout, run from End A).

Cut length: the distance between the two ends' long points along the center line, developed
for a bent tube. It is the tube's longest extent (a cut tube is as long as its farthest
point):
- a mitered end: where the tube reaches farthest toward its receiver (`miter`), the wings of
  a fishmouth; the crown, where it stops farthest from it, is the short point;
- a cap: the cap plane's farthest point, in practice the stay's tip (stay_tops.length_to_tip,
  already in `frame.numbers["seat_stay_tip"]`, which includes the stay's offset from the
  receiver's axis); a butted top is square at its node, its tip the same;
- a tang end: the tube's physical end, `tapers.physical_length`; a plate or cut-to-fit dropout is the node;
- a free end: the node.

A miter's end uses the tube's radius at that end and the receiver's radius where the joint
is (tapers.od_at_node, od_at_point), and the tube's end leg (curves.leg_direction), not its
chord, when it is bent. The joint is on the receiver's axis, except the seat stays', which
sit beside it and so are taken from the tip.

A wrap-around seat stay (sabcad.wrap) is ONE tube: one row, `WRAP_LABEL`, Qty 1, in place of
the seat stays' row. Its C-C is the whole tube's developed length, its cut length that less its
tang at each end, End A the left dropout end and End B the right one (both square at the tang,
or square for a plate or a cut-to-fit dropout), no twist (it has no miter), and its bends the join, the ring and the
other join, after any stay bend.

The twist is the angle about the tube's axis, in degrees to 0.1, from End A's miter to End
B's (right-handed about the axis from A to B). A miter is symmetric about the plane of its
tube's axis and its receiver's; its direction is the line in that plane across the tube,
pointing to the side where the long points are (the toe of the fishmouth: the acute side). So
two miters in one plane have a twist of 0 (toes on one side) or 180, and a miter square to the
receiver, with toes on neither side, gives the line only: the twist is then in (-90, 90],
the angle between the lines. The twist of a down tube, square to the BB shell and oblique to
the head tube, is 90 even in a planar frame.
"""

import csv
import io
import math
from dataclasses import dataclass

from sabcad.curves import base_of, leg_direction
from sabcad.drawing.bends import bend_rows
from sabcad.joints import MITERS
from sabcad.layouts import LAYOUTS
from sabcad.model import Frame, Tube, Vec3
from sabcad.search import golden_argmax
from sabcad.stay_tops import built_cap_angle
from sabcad.tapers import developed_length, od_at_node, od_at_point, physical_length

HEADER = ("Tube", "Qty", "Size", "Taper", "C-C (mm)", "Cut length (mm)", "End A", "End B",
          "Twist (deg)", "Bends")
NONE = "—"
PARALLEL_DEG = 1.0  # a tube closer than this to parallel to its receiver has no miter
SAMPLES = 720  # lines sampled round the tube (every half degree) before refining the extremes
DEFINITE = 1e-3  # |cos theta| at most this: square to the receiver, toes on neither side

# The rows: (name in the list, the tube whose geometry it gives, quantity).
ROWS = (("Seat tube", "seat_tube", 1), ("Top tube", "top_tube", 1),
        ("Down tube", "down_tube", 1), ("Head tube", "head_tube", 1),
        ("Chainstay", "chainstay_l", 2), ("Seat stay", "seat_stay_l", 2),
        ("Fork blade", "fork_blade_l", 2), ("Steerer", "steerer", 1))
DROPOUT_TUBES = ("chainstay", "seat_stay", "fork_blade")  # End A is their dropout end
WRAP_LABEL = "Seat stay wrap"  # the one row of a wrap-around seat stay, Qty 1
BB_SHELL_AXIS = (0.0, 1.0, 0.0)  # the shell runs along y through the BB


@dataclass(frozen=True)
class CutRow:
    """One row of the cut list, a field for each column. Lengths are mm and the twist is
    degrees, as floats; `end_a` and `end_b` are the labels (`miter 70.2° to Ø28.6`,
    `cap 20.0°`, `square at tang`, `square`); `twist` is None unless the tube is mitered at
    both ends; `cut` is None when an end's miter is undefined; `bends` are each arc's (start,
    end), developed mm from the dropout end."""

    tube: str
    qty: int
    size: str
    taper: str
    cc: float
    cut: float | None
    end_a: str
    end_b: str
    twist: float | None
    bends: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Miter:
    """A tube end cut to a receiver. `angle` is between the two axes, as lines (0 to 90
    degrees); `long` and `short` the distances along the tube from its node to the long and
    short points (the least and the greatest where the tube leaves the receiver);
    `orientation` the unit direction across the tube, in the plane of the two axes, toward the
    long points; `definite` False when the tube is square to its receiver, and the direction
    is only a line; `wider` is True when the tube is wider than its receiver."""

    angle: float
    long: float
    short: float
    orientation: Vec3
    definite: bool
    wider: bool


def _n(x: float) -> str:
    """`x` to one decimal, never as -0.0."""
    s = f"{x:.1f}"
    return "0.0" if s == "-0.0" else s


def _dot(a: Vec3, b: Vec3) -> float:
    return sum(p * q for p, q in zip(a, b))


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return tuple(p - q for p, q in zip(a, b))


def _scale(a: Vec3, k: float) -> Vec3:
    return tuple(p * k for p in a)


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec3) -> Vec3:
    return _scale(a, 1 / math.sqrt(_dot(a, a)))


def _peak(g) -> float:
    """The greatest value of the periodic function `g` of an angle: sampled every
    2 pi / SAMPLES, and each local peak refined."""
    step = 2 * math.pi / SAMPLES
    values = [g(k * step) for k in range(SAMPLES)]
    best = max(values)
    for k, v in enumerate(values):
        before, after = values[k - 1], values[(k + 1) % SAMPLES]
        if v >= before and v >= after and (v > before or v > after):
            best = max(best, g(golden_argmax(g, k * step - step, k * step + step)))
    return best


def miter(u: Vec3, w: Vec3, r: float, R: float) -> Miter:
    """The miter of a tube of radius `r` into a receiver of radius `R`, the tube's node on
    the receiver's axis. `u` is the tube's unit axis from the node into the tube and `w` the
    receiver's. Raises ValueError for a tube within PARALLEL_DEG of parallel to it (cut_list
    catches it and marks the end).

    Round the tube, the line at angle phi (0 toward the receiver axis's side, in the plane
    of both axes) is `r` out from the axis, and leaves the receiver at
        d(phi) = (sqrt(R^2 - (r sin phi)^2) + r cos phi cos theta) / sin theta
    from the node (theta between the axes). The tube has material beyond that. A tube wider
    than its receiver (`Miter.wider`) has lines that miss the receiver: the long and short
    points are found over the lines that meet it (|r sin phi| < R) only."""
    cos_t = _dot(u, w)
    sin_t = math.sqrt(max(0.0, 1 - cos_t * cos_t))
    if sin_t < math.sin(math.radians(PARALLEL_DEG)):
        raise ValueError(f"The tube is within {PARALLEL_DEG:g} degree of parallel to the "
                         f"tube it joins, so its miter is not defined.")
    e1 = _unit(_sub(w, _scale(u, cos_t)))

    def leaves(phi: float) -> float | None:
        """d(phi), None for a line that does not meet the receiver."""
        room = R * R - (r * math.sin(phi)) ** 2
        if room <= 0:
            return None
        return (r * math.cos(phi) * cos_t + math.sqrt(room)) / sin_t

    def least(phi: float) -> float:
        d = leaves(phi)
        return -math.inf if d is None else -d

    def greatest(phi: float) -> float:
        d = leaves(phi)
        return -math.inf if d is None else d

    toe = -1.0 if cos_t > 0 else 1.0  # the acute side reaches farthest
    definite = abs(cos_t) > DEFINITE
    return Miter(math.degrees(math.acos(min(1.0, abs(cos_t)))), -_peak(least), _peak(greatest),
                 _scale(e1, toe if definite else 1.0), definite, r > R)


def twist(a: Miter, b: Miter, axis: Vec3) -> float:
    """The twist from End A's miter to End B's about `axis`, the unit direction from A to B
    (see the module docstring), in degrees to 0.1."""
    cross = _cross(a.orientation, b.orientation)
    angle = math.degrees(math.atan2(_dot(axis, cross), _dot(a.orientation, b.orientation)))
    line_only = not (a.definite and b.definite)
    if line_only:  # no direction to compare, only the lines: turn by half a turn at most
        angle = (angle + 90.0) % 180.0 - 90.0
    angle = round(angle, 1) + 0.0  # + 0.0: never -0.0
    return -angle if angle == (-90.0 if line_only else -180.0) else angle


@dataclass(frozen=True)
class _End:
    """One end of a tube: its label, `reach` (mm along the center line from its node into
    the tube to its long point, negative beyond the node) and its miter, if it has one."""

    label: str
    reach: float | None = 0.0  # None: the miter is undefined, so there is no long point
    miter: Miter | None = None


def _receiver(frame: Frame, values: dict, name: str, point: Vec3) -> tuple[Vec3, float]:
    """The receiver's unit axis, and its diameter at `point` on that axis."""
    if name == "bb_shell":
        return BB_SHELL_AXIS, values["bb_shell_od"]
    if name == "stay receiver":
        name = LAYOUTS[frame.layout].receiving_tube
    tube = next(t for t in frame.tubes if t.name == name)
    nodes = frame.nodes
    return _unit(_sub(nodes[tube.end], nodes[tube.start])), od_at_point(nodes, tube, point)


def _end(frame: Frame, values: dict, tube: Tube, node: str) -> _End:
    nodes = frame.nodes
    if (node == tube.end or tube.wrap_radius) and base_of(tube.name) in DROPOUT_TUBES:
        return _End("square at tang" if tube.tang else "square")  # physical_length has it
    receiver = dict(MITERS.get(tube.name, ())).get(node)
    if receiver is None:
        return _End("square")
    stay_top = receiver == "stay receiver"
    w, receiver_od = _receiver(frame, values, receiver, nodes["ss_top"] if stay_top
                               else nodes[node])
    u = leg_direction(nodes, tube, at_dropout=node == tube.end)
    try:
        cut = miter(u, w, od_at_node(frame, tube, node) / 2, receiver_od / 2)
    except ValueError:  # nearly parallel to the receiver
        if stay_top:  # the stay's top is a cap or butt cut: its tip does not need the miter
            cut = None
        else:
            return _End(f"miter undefined (nearly parallel to Ø{_n(receiver_od)})", None)
    if not stay_top:
        label = f"miter {_n(cut.angle)}° to Ø{_n(receiver_od)}"
        if cut.wider:
            label += " (tube wider than receiver)"
        return _End(label, cut.long, cut)
    # A seat stay top: its tip, measured from the dropout node, as the drawings have it. A
    # butted top is square at its node (FR-5a); the receiver takes the miter out of it.
    cap = built_cap_angle(values["ss_top_style"], values["ss_cap_angle"])
    reach = developed_length(frame, tube) - frame.numbers["seat_stay_tip"]
    return _End("square" if cap is None else f"cap {_n(cap)}°", reach, cut)


def _size(tube: Tube) -> str:
    if tube.taper_node is None:
        return f"Ø{_n(tube.od)}×{_n(tube.wall)}"
    return f"Ø{_n(tube.od)}→{_n(tube.taper_od)}×{_n(tube.wall)}"


def _taper(tube: Tube, values: dict) -> str:
    if tube.taper_node is None:
        return NONE
    text = f"{values[f'{base_of(tube.name)}_taper_end']} over {_n(tube.taper_length)} mm"
    return text + " (both ends)" if tube.wrap_radius else text


def cut_list(frame: Frame, values: dict) -> list[CutRow]:
    """The cut list of the solved `frame` of the design `values`: a CutRow per ROWS, in
    order. A miter that is undefined (a tube within PARALLEL_DEG of parallel to its receiver)
    does not raise: the End reads `miter undefined (nearly parallel to Ø<od>)`, the row's cut
    length and twist are None, and the rest is as usual. Only a frame that is not a solved
    frame (a missing tube, node or receiver, a zero-length tube) raises, as a programming
    error."""
    arcs: dict[str, list[tuple[float, float]]] = {}
    for bend in bend_rows(frame):
        if bend.arc_start is not None:
            arcs.setdefault(bend.tube, []).append((bend.arc_start, bend.arc_end))
    rows = []
    for label, name, qty in ROWS:
        tube = next(t for t in frame.tubes if t.name == name)
        if tube.wrap_radius:  # one tube, one row, in place of the pair's
            label, qty = WRAP_LABEL, 1
        near, far = (tube.end, tube.start) if base_of(name) in DROPOUT_TUBES \
            else (tube.start, tube.end)
        a, b = _end(frame, values, tube, near), _end(frame, values, tube, far)
        cut = None if a.reach is None or b.reach is None \
            else physical_length(frame, tube) - a.reach - b.reach
        turn = None
        if a.miter is not None and b.miter is not None \
                and a.label.startswith("miter") and b.label.startswith("miter"):
            axis = _unit(_sub(frame.nodes[far], frame.nodes[near]))
            turn = twist(a.miter, b.miter, axis)
        rows.append(CutRow(label, qty, _size(tube), _taper(tube, values),
                           developed_length(frame, tube), cut, a.label, b.label, turn,
                           tuple(arcs.get(name, ()))))
    return rows


def cells(row: CutRow) -> list[str]:
    return [row.tube, str(row.qty), row.size, row.taper, _n(row.cc), NONE if row.cut is None else _n(row.cut), row.end_a,
            row.end_b, NONE if row.twist is None else _n(row.twist),
            "; ".join(f"{_n(s)}–{_n(e)}" for s, e in row.bends) or NONE]


def cut_list_csv(rows: list[CutRow]) -> str:
    """The cut list as CSV text: the header, then a line for each row (UTF-8 when written;
    lengths and angles to one decimal)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(cells(row) for row in rows)
    return out.getvalue()
