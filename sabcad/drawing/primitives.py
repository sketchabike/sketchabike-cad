# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""2D drawing primitives in millimeters, y up (FR-18 to FR-22).

Views are made of these; the page layout moves them and the PDF writer draws them.
"""

import math
from dataclasses import dataclass, replace
from functools import lru_cache

STYLES = ("outline", "center", "dim", "ref")
ANCHORS = ("start", "middle", "end")
TEXT_SIZE = 3.5  # mm (FR-21)

# Sagitta tolerance for curves: segments are at most 1 degree, and short enough that
# the chord never strays more than this from the true radius (FR-22 allows 0.01 mm).
CURVE_TOLERANCE = 0.001  # mm

Point = tuple[float, float]


def _check_style(style: str) -> None:
    if style not in STYLES:
        raise ValueError(f"style {style!r} is not one of {', '.join(STYLES)}")


@dataclass(frozen=True)
class Line:
    a: Point
    b: Point
    style: str

    def __post_init__(self):
        _check_style(self.style)


@dataclass(frozen=True)
class Polyline:
    points: tuple[Point, ...]
    style: str
    closed: bool = False

    def __post_init__(self):
        _check_style(self.style)
        object.__setattr__(self, "points", tuple(tuple(p) for p in self.points))
        if len(self.points) < 2:
            raise ValueError("a polyline needs at least two points")


@dataclass(frozen=True)
class Circle:
    center: Point
    r: float
    style: str

    def __post_init__(self):
        _check_style(self.style)
        if not self.r > 0:
            raise ValueError(f"circle radius must be positive, got {self.r}")


@dataclass(frozen=True)
class Arc:
    """Counter-clockwise from start_deg to end_deg (0 deg = +x)."""

    center: Point
    r: float
    start_deg: float
    end_deg: float
    style: str

    def __post_init__(self):
        _check_style(self.style)
        if not self.r > 0:
            raise ValueError(f"arc radius must be positive, got {self.r}")
        if not 0 < self.end_deg - self.start_deg <= 360:
            raise ValueError("arc needs start_deg < end_deg <= start_deg + 360")


@dataclass(frozen=True)
class Text:
    """Text on a baseline through `at`, turned `angle_deg` counter-clockwise from +x.

    `anchor` says which point of the baseline `at` is: its start, middle or end. The angle
    lies in (-90, 90] degrees, so text always reads left to right or bottom to top (FR-18).
    """

    at: Point
    text: str
    size: float = TEXT_SIZE
    anchor: str = "start"
    angle_deg: float = 0.0

    def __post_init__(self):
        if self.anchor not in ANCHORS:
            raise ValueError(f"anchor {self.anchor!r} is not one of {', '.join(ANCHORS)}")
        if not -90 < self.angle_deg <= 90:
            raise ValueError(f"text at {self.angle_deg} degrees is not upright: "
                             "the angle must lie in (-90, 90]")


@dataclass(frozen=True)
class Marked:
    """A tagged group; the PDF writer emits it as a marked-content sequence."""

    tag: str
    items: tuple

    def __post_init__(self):
        if not self.tag.isalnum():
            raise ValueError(f"tag must be alphanumeric, got {self.tag!r}")
        object.__setattr__(self, "items", tuple(self.items))


# --- text ------------------------------------------------------------------------

# Helvetica advance widths (1/1000 em) for printable ASCII under WinAnsiEncoding,
# from the Helvetica AFM metrics (checked against the URW metric-compatible clone).
_ASCII_WIDTHS = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)  # fmt: skip
# The same for Latin-1 U+00A0..U+00FF (WinAnsi uses the same code points), from the
# URW metric-compatible clone's AFM (NimbusSans-Regular.afm); the degree sign is 400.
_LATIN1_WIDTHS = (
    278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500,
)  # fmt: skip
# WinAnsiEncoding's other glyphs, at bytes 0x80..0x9F (Python's cp1252 codec), with
# their widths from the same AFM: the euro, typographic quotes and dashes, the ellipsis.
_WINANSI_EXTRA_WIDTHS = {
    "€": 556, "‚": 222, "ƒ": 556, "„": 333, "…": 1000,
    "†": 556, "‡": 556, "ˆ": 333, "‰": 1000, "Š": 667,
    "‹": 333, "Œ": 1000, "Ž": 611, "‘": 222, "’": 222,
    "“": 333, "”": 333, "•": 350, "–": 556, "—": 1000,
    "˜": 333, "™": 1000, "š": 500, "›": 333, "œ": 944,
    "ž": 500, "Ÿ": 667,
}  # fmt: skip
ELLIPSIS = "…"  # "…", marks shortened text (FR-17)


def pdf_text(text: str) -> str:
    """The text as it will be drawn: anything Helvetica/WinAnsi cannot show becomes '?'.

    Allowed: printable ASCII, Latin-1 U+00A0..U+00FF (identical code points in
    WinAnsiEncoding) and WinAnsi's other glyphs (_WINANSI_EXTRA_WIDTHS). Controls and
    U+0080..U+009F are invisible or differ, so they go.
    """
    return "".join(
        c if 0x20 <= ord(c) <= 0x7E or 0xA0 <= ord(c) <= 0xFF or c in _WINANSI_EXTRA_WIDTHS
        else "?" for c in text
    )


def _glyph_width(c: str) -> int:
    if ord(c) <= 0x7E:
        return _ASCII_WIDTHS[ord(c) - 0x20]
    if ord(c) <= 0xFF:
        return _LATIN1_WIDTHS[ord(c) - 0xA0]
    return _WINANSI_EXTRA_WIDTHS[c]


@lru_cache(maxsize=8192)
def text_width(text: str, size: float = TEXT_SIZE) -> float:
    """Advance width in mm of `text` drawn in Helvetica at `size` mm."""
    return sum(_glyph_width(c) for c in pdf_text(text)) * size / 1000


def text_direction(t: Text) -> Point:
    """Unit vector along the text's baseline, in reading order."""
    a = math.radians(t.angle_deg)
    return math.cos(a), math.sin(a)


def text_start(t: Text) -> Point:
    """Where the text's baseline starts, after applying its anchor."""
    shift = {"start": 0, "middle": 0.5, "end": 1}[t.anchor] * text_width(t.text, t.size)
    dx, dy = text_direction(t)
    return t.at[0] - shift * dx, t.at[1] - shift * dy


def text_box(t: Text) -> list[Point]:
    """The text's box, turned with it: along the baseline for its advance width, and from
    0.25 x size below the baseline to 1 x size above it (Helvetica's descender is ~0.21 em,
    its ascender ~0.72 em; rounded out)."""
    (x, y), w = text_start(t), text_width(t.text, t.size)
    dx, dy = text_direction(t)
    ux, uy = -dy, dx  # the glyphs' up
    lo, hi = -0.25 * t.size, t.size
    return [(x + lo * ux, y + lo * uy), (x + w * dx + lo * ux, y + w * dy + lo * uy),
            (x + w * dx + hi * ux, y + w * dy + hi * uy), (x + hi * ux, y + hi * uy)]


# --- geometry --------------------------------------------------------------------


def arc_points(center: Point, r: float, start_deg: float, end_deg: float) -> list[Point]:
    """Polyline on the arc: segments of at most 1 degree and CURVE_TOLERANCE sagitta."""
    sweep = end_deg - start_deg
    max_step = min(1.0, math.degrees(2 * math.acos(max(-1.0, 1 - CURVE_TOLERANCE / r))))
    n = max(1, math.ceil(sweep / max_step - 1e-9))
    cx, cy = center
    out = []
    for i in range(n + 1):
        a = math.radians(start_deg + sweep * i / n)
        out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def item_points(item) -> list[Point]:
    """Points that bound the item (text: its estimated box)."""
    match item:
        case Line():
            return [item.a, item.b]
        case Polyline():
            return list(item.points)
        case Circle():
            (x, y), r = item.center, item.r
            return [(x - r, y - r), (x + r, y + r)]
        case Arc():
            return arc_points(item.center, item.r, item.start_deg, item.end_deg)
        case Text():
            return text_box(item)
        case Marked():
            return [p for sub in item.items for p in item_points(sub)]
    raise TypeError(f"not a drawing primitive: {item!r}")


def bbox(items) -> tuple[float, float, float, float]:
    """(xmin, ymin, xmax, ymax) of the items; ValueError if there are none."""
    pts = [p for item in items for p in item_points(item)]
    if not pts:
        raise ValueError("nothing to bound: no drawing items")
    xs, ys = zip(*pts)
    return min(xs), min(ys), max(xs), max(ys)


def translate(item, dx: float, dy: float):
    """A copy of the item moved by (dx, dy)."""

    def mv(p: Point) -> Point:
        return (p[0] + dx, p[1] + dy)

    match item:
        case Line():
            return replace(item, a=mv(item.a), b=mv(item.b))
        case Polyline():
            return replace(item, points=[mv(p) for p in item.points])
        case Circle() | Arc():
            return replace(item, center=mv(item.center))
        case Text():
            return replace(item, at=mv(item.at))
        case Marked():
            return replace(item, items=[translate(i, dx, dy) for i in item.items])
    raise TypeError(f"not a drawing primitive: {item!r}")


def scale(item, k: float):
    """A copy of the item scaled by k about the origin: every coordinate, radius and text
    size times k; styles, arc angles, text anchors and text angles kept. Line weights
    belong to the style, so they do not change. k = 1/N draws at 1:N (FR-17)."""
    if not k > 0:
        raise ValueError(f"scale factor must be positive, got {k}")

    def sc(p: Point) -> Point:
        return (p[0] * k, p[1] * k)

    match item:
        case Line():
            return replace(item, a=sc(item.a), b=sc(item.b))
        case Polyline():
            return replace(item, points=[sc(p) for p in item.points])
        case Circle() | Arc():
            return replace(item, center=sc(item.center), r=item.r * k)
        case Text():
            return replace(item, at=sc(item.at), size=item.size * k)
        case Marked():
            return replace(item, items=[scale(i, k) for i in item.items])
    raise TypeError(f"not a drawing primitive: {item!r}")


@dataclass(frozen=True)
class View:
    """One named drawing (e.g. side elevation) in its own model coordinates."""

    name: str
    items: list

    def bbox(self) -> tuple[float, float, float, float]:
        return bbox(self.items)
