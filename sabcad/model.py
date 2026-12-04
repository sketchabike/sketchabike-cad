# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Solved-frame data types shared by the solver, validation, 3D model and drawings."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sabcad.tube_shape import Bend

Vec3 = tuple[float, float, float]


class SolveError(ValueError):
    """The inputs give no valid frame; `params` names the inputs involved."""

    def __init__(self, params: tuple[str, ...], message: str = ""):
        super().__init__(message or f"No valid frame ({', '.join(params)}).")
        self.params = params


@dataclass(frozen=True)
class Tube:
    """A tube along its centre line from node `start` to node `end`, straight unless it
    tapers: from `taper_od` at its tapered end, linearly over `taper_length`, to `od`
    (sabcad.tapers). `taper_node` is the node at the tapered end, None when straight;
    `taper_offset` is the distance along the axis from that node to where the tube
    physically ends, non-zero only for a stay or blade tapering at its dropout. `tang` is
    True for a stay or blade that stops at its tang (a dropout style other than `plate`), and
    False when it ends at its node. `bends` are the bend points of a bent stay or blade
    (sabcad.curves): those with an offset, in input order, empty when straight. `wrap_radius`
    is `ss_wrap_radius` for a wrap-around seat stay (sabcad.wrap) and 0 for every other tube:
    the two seat stay tubes are then ONE tube, from the left dropout node through the ring to
    the right one, and each tube's path (`curves.path_of`) is that whole tube, from its own
    dropout node."""

    name: str
    start: str
    end: str
    od: float
    wall: float
    taper_node: str | None = None
    taper_od: float = 0.0
    taper_length: float = 0.0
    taper_offset: float = 0.0
    tang: bool = False
    bends: "tuple[Bend, ...]" = ()
    wrap_radius: float = 0.0


@dataclass(frozen=True)
class DesignWarning:
    """Not invalid, but warned (FR-5): the design still builds. `params` names the inputs
    involved; `message` is plain ASCII, so it prints in the PDF too (FR-21)."""

    params: tuple[str, ...]
    message: str


def warning_line(message: str) -> str:
    """How a warning is shown, the same everywhere: the page's problem list and the PDF (FR-5)."""
    return f"Warning: {message}"


@dataclass(frozen=True)
class Frame:
    """A solved frame: named joint points (mm, PRD 5.1 axes), tubes and derived numbers,
    and the design warnings, which `validate.check()` attaches."""

    layout: str
    nodes: dict[str, Vec3]
    tubes: tuple[Tube, ...]
    numbers: dict[str, float]
    warnings: tuple[DesignWarning, ...] = ()
