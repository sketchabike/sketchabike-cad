# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Designs whose outputs are recorded in seat_stay_offset_baseline.json, and how each output
is fingerprinted. The recorded values were made before the seat stay offset's range grew
(PRD 5.2): every design here is inside the old range and must keep its outputs."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from sabcad.drawing.primitives import View
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import view_svg
from sabcad.numbers import numbers_text
from sabcad.validate import check

sys.path.insert(0, str(Path(__file__).parents[1]))  # tests/: straight (run as a script too)
from straight import straight_defaults  # noqa: E402

TODAY = "2026-12-04"
BENT = dict(seat_stay_bend1_offset=9.0, seat_stay_bend2_offset=-6.0)
# The recorded values were made at a seat stay offset of 25, then the default; the two cases
# that did not set it pin it, so the baseline still shows nothing else moved.
CASES = {
    "diamond-default": dict(seat_stay_offset=25.0),
    "diamond-offset-0-ext-60": dict(seat_stay_offset=0.0, seat_tube_extension=60.0),
    "diamond-offset-100": dict(seat_stay_offset=100.0),
    "diamond-offset-300": dict(seat_stay_offset=300.0),
    "diamond-capped-12.5-bent": dict(ss_cap_angle=12.5, seat_stay_offset=25.0, **BENT),
    "diamond-butted": dict(ss_top_style="butted", seat_stay_offset=60.0),
    "hellenic-default": dict(layout="hellenic"),
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(name: str, stl_dir: Path | None) -> dict:
    """sha256 of the numbers text, the PDF's page content streams, the Side SVG and (when
    `stl_dir` is given) the STL of the design called `name`."""
    v = dict(straight_defaults(), design_name="baseline", **CASES[name])
    frame, problems = check(v)
    assert not problems, problems
    pdf = make_pdf(frame, v, TODAY)
    streams = b"".join(re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S))
    side = side_view(frame, bb_shell_od=v["bb_shell_od"])
    # The flat crown (FR-18) added the side view's OutlineCrown group; "side" is without it.
    side = View(side.name, [i for i in side.items if getattr(i, "tag", "") != "OutlineCrown"])
    out = {
        "numbers": digest(numbers_text(frame, []).encode()),
        "pdf": digest(streams),
        "side": digest(view_svg(side, margin=25.0).encode()),
    }
    if stl_dir is not None:
        from sabcad_3d.solids import export_stl
        path = stl_dir / "m.stl"
        export_stl(frame, v, path)
        out["stl"] = digest(path.read_bytes())
    return out


def fingerprint_fresh(name: str, work: Path) -> dict:
    """`fingerprint(name, work)` made in a new process: the 3D engine's STL depends on what it
    built before in the same process, so a recorded STL is of a design built first."""
    run = subprocess.run([sys.executable, __file__, name, str(work)], check=True,
                         capture_output=True, text=True)
    return json.loads(run.stdout)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parents[2]))
    print(json.dumps(fingerprint(sys.argv[1], Path(sys.argv[2]))))
