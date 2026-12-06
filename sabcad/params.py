# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Frame input definitions: the single source for the web form, design files and CLI.

Names, defaults and ranges follow PRD 5.2. Labels carry no unit; the form adds it.
Every number steps by 0.01: the form rounds the value a design receives to the decimals of
its step, so this is the stored precision (FR-15b).
"""

from dataclasses import dataclass

from .dropouts import FRONT_STYLES, REAR_STYLES
from .stay_tops import STYLES

STEP = 0.01  # FR-15b

GROUPS = ("Layout", "Geometry", "Front end", "Rear triangle", "Tubes", "Tapers", "Curves")


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    unit: str
    default: float | str
    minimum: float | None
    maximum: float | None
    step: float | None
    group: str
    choices: tuple[str, ...] | None = None
    # FR-15b: what the web form shows for each choice; the design receives
    # the choice itself.
    choice_labels: tuple[str, ...] | None = None
    hint: str | None = None  # shown after the label and unit, e.g. what a sign means

    def __post_init__(self):
        """A choice input has unique text choices (so no form option can replace another),
        its default among them, and one non-empty text label per choice; no other input has
        labels (FR-15b)."""
        if (self.choices is None) != (self.choice_labels is None):
            raise ValueError(f"{self.name}: choice labels go with choices, and only with them")
        if self.choices is None:
            return
        if not all(isinstance(c, str) for c in self.choices) \
                or len(set(self.choices)) != len(self.choices):
            raise ValueError(f"{self.name}: the choices must be unique text")
        if self.default not in self.choices:
            raise ValueError(f"{self.name}: the default {self.default!r} is not a choice")
        if len(self.choice_labels) != len(self.choices) \
                or not all(isinstance(s, str) and s for s in self.choice_labels):
            raise ValueError(f"{self.name}: needs one non-empty text label per choice")


def _mm(name, label, default, lo, hi, group, hint=None):
    return Param(name, label, "mm", float(default), lo, hi, STEP, group, hint=hint)


def _deg(name, label, default, group):
    return Param(name, label, "deg", float(default), 45, 89, STEP, group)


def _choice(name, label, default, group, choices, labels):
    """A choice input: no unit, range or step; one label per choice (FR-15b)."""
    return Param(name, label, "", default, None, None, None, group, choices=choices,
                 choice_labels=labels)


def _tube(tube, label, od, wall):
    return (
        Param(f"{tube}_od", f"{label} outside diameter", "mm", od, 10, 60, STEP, "Tubes"),
        Param(f"{tube}_wall", f"{label} wall", "mm", wall, 0, 5, STEP, "Tubes"),
    )


# Each tube: name, label, default outside diameter and wall.
_SIZES = (
    ("top_tube", "Top tube", 28.6, 0.8),
    ("down_tube", "Down tube", 31.8, 0.9),
    ("seat_tube", "Seat tube", 28.6, 0.9),
    ("chainstay", "Chainstay", 22.2, 0.8),
    ("seat_stay", "Seat stay", 16.0, 0.8),
    ("fork_blade", "Fork blade", 25.4, 0.9),
    ("steerer", "Steerer", 28.6, 2.0),
    ("head_tube", "Head tube", 36.0, 1.0),
)
_TUBES = tuple(p for size in _SIZES for p in _tube(*size))

# Each tube's two ends: (choice, label), the default end first (PRD 5.2). The choices are the
# tapered-end input's values; sabcad.tapers maps each to a node.
TAPER_ENDS: dict[str, tuple[tuple[str, str], ...]] = {
    "top_tube": (("head", "Head end"), ("seat", "Seat end")),
    "down_tube": (("bb", "BB end"), ("head", "Head end")),
    "seat_tube": (("bb", "BB end"), ("top", "Top end")),
    "chainstay": (("dropout", "Dropout end"), ("bb", "BB end")),
    "seat_stay": (("dropout", "Dropout end"), ("top", "Top end")),
    "fork_blade": (("dropout", "Dropout end"), ("crown", "Crown end")),
    "steerer": (("crown", "Crown end"), ("top", "Top end")),
    "head_tube": (("bottom", "Bottom end"), ("top", "Top end")),
}


# The stays taper by default: tube -> (diameter at the tapered end, taper length), PRD 5.2.
_DEFAULT_TAPERS = {"seat_stay": (12.5, 300.0), "chainstay": (16.0, 250.0)}


def _taper(tube, label, od):
    """A tube's three taper inputs: its tapered end, the diameter there and the taper's
    length. Straight by default (that diameter is the tube's own, the length 0), except
    the stays (PRD 5.2)."""
    ends = TAPER_ENDS[tube]
    taper_od, length = _DEFAULT_TAPERS.get(tube, (od, 0.0))
    return (
        _choice(f"{tube}_taper_end", f"{label} tapered end", ends[0][0], "Tapers",
                tuple(c for c, _ in ends), tuple(s for _, s in ends)),
        Param(f"{tube}_taper_od", f"{label} end diameter", "mm", taper_od, 10, 60, STEP, "Tapers"),
        Param(f"{tube}_taper_length", f"{label} taper length", "mm", length, 0, 2000, STEP,
              "Tapers"),
    )


_TAPERS = tuple(p for tube, label, od, _ in _SIZES for p in _taper(tube, label, od))

# The tubes that bend (PRD 5.2): tube -> (label, default position of bend 1 and 2, default
# plane). One input set drives both sides; plane 0 is plan-outward, 90 is side-view up (for a
# blade, along its rake), so a blade bends in its side plane by default.
BENDABLE: dict[str, tuple[str, tuple[float, float], float]] = {
    "chainstay": ("Chainstay", (200.0, 330.0), 0.0),
    "seat_stay": ("Seat stay", (250.0, 380.0), 0.0),
    "fork_blade": ("Fork blade", (150.0, 150.0), 90.0),
}
# The default offset and radius of bend 1 and 2 of each tube (mm): the stays bow outward to
# clear a 60 mm rear tire, the fork blade sweeps forward in its lower part (PRD 5.2).
_BEND_DEFAULTS: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {
    "chainstay": ((20.0, 300.0), (22.0, 300.0)),
    "seat_stay": ((16.0, 300.0), (10.0, 300.0)),
    "fork_blade": ((-22.0, 250.0), (0.0, 150.0)),
}


def _bends(tube, label, positions, plane):
    """A tube's two bend points, four inputs each: position along the chord from the dropout
    end, offset from the chord (0: no bend there), the plane of the offset and the radius of
    the arc at the bend."""
    defaults = _BEND_DEFAULTS[tube]
    return tuple(
        p for k, pos in enumerate(positions, 1) for p in (
            Param(f"{tube}_bend{k}_pos", f"{label} bend {k} position", "mm", pos, 20, 1000,
                  STEP, "Curves"),
            Param(f"{tube}_bend{k}_offset", f"{label} bend {k} offset", "mm",
                  defaults[k - 1][0], -80, 80, STEP, "Curves"),
            Param(f"{tube}_bend{k}_plane", f"{label} bend {k} plane", "deg", plane, 0, 180,
                  STEP, "Curves"),
            Param(f"{tube}_bend{k}_radius", f"{label} bend {k} radius", "mm",
                  defaults[k - 1][1], 20, 1000, STEP, "Curves"),
        ))


_BENDS = tuple(p for tube, (label, positions, plane) in BENDABLE.items()
               for p in _bends(tube, label, positions, plane))

PARAMS: tuple[Param, ...] = (
    Param("design_name", "Design name", "", "Untitled", None, None, None, "Layout"),
    _choice("layout", "Layout", "diamond", "Layout", ("diamond", "hellenic"),
            ("Diamond", "Hellenic")),
    _mm("seat_tube_length", "Seat tube length", 540, 1, 2000, "Geometry"),
    _mm("seat_tube_extension", "Seat tube extension", 20, 0, 300, "Geometry"),
    _mm("top_tube_length", "Top tube length", 550, 1, 2000, "Geometry"),
    _deg("seat_angle", "Seat tube angle", 73.0, "Geometry"),
    _mm("bb_drop", "Bottom bracket drop", 70, 0, 200, "Geometry"),
    _mm("rear_wheel_radius", "Rear wheel radius", 340, 100, 500, "Geometry"),
    _mm("front_wheel_radius", "Front wheel radius", 340, 100, 500, "Geometry"),
    _deg("head_angle", "Head tube angle", 72.0, "Front end"),
    _mm("head_tube_length", "Head tube length", 140, 1, 2000, "Front end"),
    _mm("top_tube_head_offset", "Top tube head offset", 20, 0, 300, "Front end"),
    _mm("down_tube_head_offset", "Down tube head offset", 30, 0, 300, "Front end"),
    _mm("fork_length", "Fork length", 370, 1, 2000, "Front end"),
    _mm("fork_rake", "Fork rake", 45, 0, 300, "Front end"),
    _mm("lower_stack", "Lower stack", 12, 0, 300, "Front end"),
    _mm("front_old", "Front O.L.D.", 100, 90, 200, "Front end"),
    # FR-11: the front dropout style.
    _choice("front_dropout", "Front dropout", "vertical", "Front end", FRONT_STYLES,
            ("Vertical fork end", "Plate (simple block)", "Not listed (cut to fit)")),
    _mm("fork_blade_spacing_crown", "Fork blade spacing at crown", 70, 30, 150,
        "Front end"),
    _mm("steerer_length_above", "Steerer length above head tube", 30, 0, 300,
        "Front end"),
    _mm("chainstay_length", "Chainstay length", 420, 1, 2000, "Rear triangle"),
    _mm("seat_stay_offset", "Diamond seat stay offset", 28, -300, 2000, "Rear triangle",
        hint="down the seat tube from the top tube joint; negative: up the extension"),
    _mm("hellenic_offset", "Hellenic seat stay offset", 120, 0, 300, "Rear triangle"),
    _mm("rear_old", "Rear O.L.D.", 135, 90, 200, "Rear triangle"),
    # FR-5, PRD 5.4: the chainstay center spacing at the BB is derived from this inset.
    _mm("cs_inset_bb", "Chainstay inset at BB shell face", 0.5, -20, 30, "Rear triangle",
        hint="positive: inside the shell face; negative: overhang"),
    _mm("cs_spacing_dropout", "Chainstay spacing at dropout", 141, 60, 200,
        "Rear triangle"),
    _mm("ss_spacing_dropout", "Seat stay spacing at dropout", 141, 60, 200,
        "Rear triangle"),
    # FR-5a: the seat stay tops. The center spacing at the top is derived from the overlap
    # (sabcad.stay_tops.top_spacing). The cap angle has its own range, not _deg's.
    _mm("ss_overlap", "Seat stay overlap", 8.0, 1, 60, "Rear triangle",
        hint="sideways overlap of each stay on the tube it joins"),
    _choice("ss_top_style", "Seat stay top", "capped", "Rear triangle", STYLES,
            ("Capped", "Butted", "Wrap-around")),
    Param("ss_cap_angle", "Seat stay cap angle", "deg", 0.0, -30, 60, STEP, "Rear triangle",
          hint="0 = square to the stay; + tilts toward level; ignored when butted"),
    _mm("ss_wrap_radius", "Seat stay wrap join radius", 30, 10, 200, "Rear triangle",
        hint="radius of the bend where each stay turns into the ring; wrap-around only"),
    _mm("dropout_thickness", "Dropout thickness", 6, 2, 20, "Rear triangle"),
    # FR-11: the rear dropout style.
    _choice("rear_dropout", "Rear dropout", "vertical_hanger", "Rear triangle", REAR_STYLES,
            ("Vertical, with derailleur hanger", "Vertical, no hanger",
             "Track end, rear-facing", "Plate (simple block)", "Not listed (cut to fit)")),
    # The rear tire is drawn only (FR-19): never refused, never in the STL.
    _mm("rear_tire_width", "Rear tire width", 60, 20, 130, "Rear triangle"),
    *_TUBES,
    _mm("bb_shell_od", "BB shell outside diameter", 38, 20, 60, "Tubes"),
    _mm("bb_shell_width", "BB shell width", 68, 60, 120, "Tubes"),
    *_TAPERS,
    *_BENDS,
)

_BY_NAME = {p.name: p for p in PARAMS}

# FR-13: what a migration fills an input with, keyed by the format that added it: the value the
# input had when that format was current, frozen here whatever its default is today, so a
# saved design keeps its shape when a default changes. Never read a default for a fill. The
# taper end diameter is not in the table: a migration copies the tube's own diameter.
_FROZEN_BENDS = {
    "chainstay": ((150.0, 250.0), 0.0),
    "seat_stay": ((250.0, 400.0), 0.0),
    "fork_blade": ((60.0, 150.0), 90.0),
}
MIGRATION_FILLS: dict[int, dict[str, float | str]] = {
    5: {
        "top_tube_taper_end": "head", "top_tube_taper_length": 0.0,
        "down_tube_taper_end": "bb", "down_tube_taper_length": 0.0,
        "seat_tube_taper_end": "bb", "seat_tube_taper_length": 0.0,
        "chainstay_taper_end": "dropout", "chainstay_taper_length": 0.0,
        "seat_stay_taper_end": "dropout", "seat_stay_taper_length": 0.0,
        "fork_blade_taper_end": "dropout", "fork_blade_taper_length": 0.0,
        "steerer_taper_end": "crown", "steerer_taper_length": 0.0,
        "head_tube_taper_end": "bottom", "head_tube_taper_length": 0.0,
    },
    6: {
        f"{tube}_bend{k}_{what}": value
        for tube, (positions, plane) in _FROZEN_BENDS.items()
        for k, pos in enumerate(positions, 1)
        for what, value in (("pos", pos), ("offset", 0.0), ("plane", plane), ("radius", 150.0))
    },
    7: {"ss_wrap_radius": 30.0},
    8: {"rear_tire_width": 25.0},
}


def defaults() -> dict[str, float | str]:
    return {p.name: p.default for p in PARAMS}


def by_name(name: str) -> Param:
    try:
        return _BY_NAME[name]
    except KeyError:
        raise KeyError(f"unknown parameter: {name}") from None
