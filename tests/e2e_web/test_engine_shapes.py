# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The page's engine builds plates from extruded polygons (PRD FR-11, FR-29, FR-32).

A dropout plate is made of 2D polygons: each one extruded, then joined and cut, stood upright
and moved into place. Before the 3D model relies on that, this test proves that the pinned
browser engine builds such a solid. A probe made with those calls runs in the page's engine
in place of the STL request (the bridge is served changed through Playwright's routing, a
test double at the network level, not a page hook), then here with the pythonscad module, and
the two STL files must agree.
"""

import math
import textwrap
import time
import traceback
from pathlib import Path

import pytest
from conftest import STL_TIMEOUT_MS, open_ready, serve_bridge
from test_files import bounding_box, triangles, volume

from sabcad.tube_shape import Bend, centre_line
from sabcad_3d.stl import check_stl

pytestmark = [pytest.mark.web, pytest.mark.pythonscad]

# A rear dropout plate with a derailleur hanger, 6 mm thick, made of circles and their convex
# hulls. The polygons' (x, y) is the model's (x, z), with the axle at the origin. Run with `out`
# (a Path) defined, it writes out / "probe.stl". It needs only math and pythonscad.
PROBE = '''\
import math

from pythonscad import export, polygon

FN = 48  # facets per round, as the tubes have
THICKNESS = 6.0  # the plate, along its axle
OVERRUN = 1.0  # a cut-out runs past both faces, for clean cuts


def along(phi, distance):
    # The point `distance` from the origin at the side-view angle phi in degrees, from
    # straight down, + forward.
    return (distance * math.sin(math.radians(phi)), -distance * math.cos(math.radians(phi)))


def disc(centre, r):
    # The FN points of a disc of radius r around `centre`.
    x, y = centre
    return [(x + r * math.cos(2 * math.pi * i / FN), y + r * math.sin(2 * math.pi * i / FN))
            for i in range(FN)]


def hull(points):
    # The convex hull, counter-clockwise, without collinear points (monotone chain).
    points = sorted(set(points))

    def half(ordered):
        chain = []
        for p in ordered:
            while len(chain) >= 2 and ((chain[-1][0] - chain[-2][0]) * (p[1] - chain[-2][1])
                                       - (chain[-1][1] - chain[-2][1]) * (p[0] - chain[-2][0])
                                       <= 0):
                chain.pop()
            chain.append(p)
        return chain[:-1]

    return half(points) + half(reversed(points))


def prism(points, height=THICKNESS):
    return polygon([[x, y] for x, y in points]).linear_extrude(height=height)


def cut(points):
    return prism(points, THICKNESS + 2 * OVERRUN).translate([0, 0, -OVERRUN])


AXLE = (0.0, 0.0)
EYE = (-12.5, -21.65)
body = disc(AXLE, 12)
lobe = hull(body + disc((34.26, -5.79), 7.77))
hanger = hull(body + disc(EYE, 8))
slot = hull(disc(AXLE, 5) + disc(along(15, 100), 5))
plate = (prism(body) | prism(lobe) | prism(hanger)) - cut(slot) - cut(disc(EYE, 5))
probe = plate.rotate([90, 0, 0]).translate([0, THICKNESS / 2, 0])
export(probe, str(out / "probe.stl"))
'''


# A hollow tapered tube, 500 mm long: 12.5 mm outside at one end, widening to 16 mm over
# 300 mm, then straight; wall 0.8 mm. The outer cone and cylinder joined, less the bore (the
# same shape 1.6 mm narrower, running 1 mm past each end), turned off the z axis and moved.
# It needs only pythonscad; run with `out` (a Path) defined, it writes out / "probe.stl".
TAPER_PROBE = '''\
from pythonscad import cylinder, export

FN = 48
WALL = 0.8
RUN = 300.0  # the cone's length
LENGTH = 500.0


def shape(small, big, past):
    # The cone from `small` to `big` over RUN, the cylinder of `big` to LENGTH, and a
    # cylinder of each end's diameter running `past` beyond.
    solid = (cylinder(h=RUN, d1=small, d2=big, fn=FN)
             | cylinder(d=big, h=LENGTH - RUN + past, fn=FN).translate([0, 0, RUN]))
    if past:
        solid |= cylinder(d=small, h=past, fn=FN).translate([0, 0, -past])
    return solid


outer = shape(12.5, 16.0, 0.0)
bore = shape(12.5 - 2 * WALL, 16.0 - 2 * WALL, 1.0)
probe = (outer - bore).rotate([0, 20, 35]).translate([5, -3, 10])
export(probe, str(out / "probe.stl"))
'''


# A hollow bent tube as the 3D model builds it: 16 mm OD, wall 0.8, 600 mm along, tapering to
# 12.5 mm at its dropout end over 250 mm, bent twice (an S: one bend in the plan plane, one in
# the side plane). A polyhedron ring sweep of the outer surface less one of the bore
# (sabcad_3d.solids.tube_solid with a path), turned off the axes and moved. It runs the
# project's own sabcad and sabcad_3d, which the page's engine has; run with `out` (a Path)
# defined, it writes out / "probe.stl".
BENT_PROBE = '''\
from pythonscad import export

from sabcad.tube_shape import Bend, centre_line
from sabcad_3d.solids import tube_solid

path = centre_line((0.0, 0.0, 0.0), (600.0, 0.0, 0.0),
                   [Bend(200.0, 40.0, 0.0, 300.0), Bend(420.0, 30.0, 90.0, 250.0)],
                   (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
tube = tube_solid((600.0, 0.0, 0.0), (0.0, 0.0, 0.0), 16.0, 0.8, taper=(False, 12.5, 250.0, 0.0),
                  path=path)
export(tube.rotate([0, 20, 35]).translate([5, -3, 10]), str(out / "probe.stl"))
'''


def engine_stl(page) -> Path:
    """Click STL and wait for whichever comes first: the download, or the page's "Internal
    error". On the error, fail with "engine error: " and the engine's own traceback, from
    under Details."""
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    page.get_by_role("button", name="STL", exact=True).click()
    error = page.locator("#internal-error")
    deadline = time.monotonic() + STL_TIMEOUT_MS / 1000
    while not downloads and error.is_hidden():
        if time.monotonic() > deadline:
            pytest.fail(f"neither the STL nor an error came from the engine in "
                        f"{STL_TIMEOUT_MS} ms")
        page.wait_for_timeout(100)
    if error.is_visible():
        pytest.fail(f"engine error: {page.locator('#internal-error-detail').text_content()}")
    return Path(downloads[0].path())


def test_engine_builds_extruded_polygons(page, site, tmp_path):
    """FR-29, FR-11, FR-32: the browser engine builds a plate from extruded polygons, joined
    and cut, stood upright and moved, and exports it. The probe runs in the engine first: an
    error there fails as "engine error", with the engine's traceback. Only then does it run
    here, where an error fails as "local Python error", so the two are never confused. The
    downloaded STL passes `check_stl` and equals the native one geometrically: volume within
    0.5 mm³ and bounding box within 0.001 mm (PRD section 7, "Web"). The volume is positive,
    and the y extent is the plate's thickness, so the extrusion was turned into x-z."""
    serve_bridge(page, textwrap.indent(PROBE, "    ")
                 + '    return {"ok": True, "file": "probe.stl"}\n', functions=("_stl",))
    open_ready(page, site)
    web = engine_stl(page)
    check_stl(web)

    native = tmp_path / "probe.stl"
    try:
        exec(PROBE, {"out": tmp_path})
        check_stl(native)
    except Exception:
        pytest.fail(f"local Python error: {traceback.format_exc()}")

    downloaded = triangles(web.read_bytes())
    expected = triangles(native.read_bytes())
    assert volume(downloaded) == pytest.approx(volume(expected), abs=0.5)
    assert volume(downloaded) > 0
    box = bounding_box(downloaded)
    assert box == pytest.approx(bounding_box(expected), abs=0.001)
    assert box[4] - box[1] == pytest.approx(6, abs=0.001)  # the plate's thickness, along y


def test_engine_builds_hollow_tapered_tube(page, site, tmp_path):
    """PRD 3D conventions (tapers): the browser engine builds a hollow tapered tube, an outer
    cone and cylinder joined, less the bore cone and cylinder, as the native module does. The
    probe runs in the engine first (an error there fails as "engine error"), then here. The
    two STL files agree: volume within 0.5 mm³, bounding box within 0.001 mm; and the volume
    is the frustum-plus-cylinder shell's, within the 48-facet tolerance."""
    serve_bridge(page, textwrap.indent(TAPER_PROBE, "    ")
                 + '    return {"ok": True, "file": "probe.stl"}\n', functions=("_stl",))
    open_ready(page, site)
    web = engine_stl(page)
    check_stl(web)

    native = tmp_path / "probe.stl"
    try:
        exec(TAPER_PROBE, {"out": tmp_path})
        check_stl(native)
    except Exception:
        pytest.fail(f"local Python error: {traceback.format_exc()}")

    downloaded = triangles(web.read_bytes())
    expected = triangles(native.read_bytes())
    assert volume(downloaded) == pytest.approx(volume(expected), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(expected), abs=0.001)

    def frustum(h, d1, d2):
        return math.pi * h / 12 * (d1 * d1 + d1 * d2 + d2 * d2)

    shell = (frustum(300, 12.5, 16.0) - frustum(300, 10.9, 14.4)
             + 200 * math.pi / 4 * (16.0**2 - 14.4**2))
    facet = math.sin(2 * math.pi / 48) * 48 / (2 * math.pi)
    assert volume(downloaded) == pytest.approx(shell * facet, rel=1e-3)


def test_engine_builds_hollow_bent_tube(page, site, tmp_path):
    """PRD 3D conventions (bent tubes): the browser engine builds a hollow tube swept along
    a centre line, a polyhedron of rings (faces wound outward) less the bore's, as the native
    module does. The probe runs in the engine first (an error there fails as "engine error"),
    then here. The two STL files agree: volume within 0.5 mm³, bounding box within 0.001 mm;
    and the volume is the shell area times the developed length (Pappus, taper included),
    within 0.5 %, so no face is inside out."""
    serve_bridge(page, textwrap.indent(BENT_PROBE, "    ")
                 + '    return {"ok": True, "file": "probe.stl"}\n', functions=("_stl",))
    open_ready(page, site)
    web = engine_stl(page)
    check_stl(web)

    native = tmp_path / "probe.stl"
    try:
        exec(BENT_PROBE, {"out": tmp_path})
        check_stl(native)
    except Exception:
        pytest.fail(f"local Python error: {traceback.format_exc()}")

    downloaded = triangles(web.read_bytes())
    expected = triangles(native.read_bytes())
    assert volume(downloaded) == pytest.approx(volume(expected), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(expected), abs=0.001)

    path = centre_line((0.0, 0.0, 0.0), (600.0, 0.0, 0.0),
                       [Bend(200.0, 40.0, 0.0, 300.0), Bend(420.0, 30.0, 90.0, 250.0)],
                       (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    steps = 20000
    shell = 0.0
    for i in range(steps):
        s = (i + 0.5) * path.length / steps
        d = 12.5 + 3.5 * min(s, 250.0) / 250.0
        shell += math.pi / 4 * (d * d - (d - 1.6) ** 2) * path.length / steps
    assert volume(downloaded) == pytest.approx(shell, rel=0.005)


# The whole wrap-around seat stay as the 3D model builds it (sabcad_3d.solids): ONE polyhedron
# ring sweep from the left dropout end, through a join, the ring round the seat tube, and the
# other join, to the right one, tapered from each end, hollow. The defaults with the Wrap-around
# top style. It runs the project's own sabcad and sabcad_3d; run with `out` (a Path) defined, it
# writes out / "probe.stl".
WRAP_PROBE = '''\
from pythonscad import export

from sabcad.params import defaults
from sabcad.solve import solve
from sabcad_3d.solids import part_solids

values = dict(defaults(), ss_top_style="wraparound")
export(part_solids(solve(values), values)["seat_stay_l"], str(out / "probe.stl"))
'''


def test_engine_builds_the_wrap_around_seat_stay(page, site, tmp_path):
    """PRD 3D conventions (wrap-around): the browser engine builds the whole wrap tube, one
    polyhedron sweep through the joins and the ring, as the native module does. The probe runs
    in the engine first (an error there fails as "engine error"), then here. The two STL files
    agree: the same number of facets, volume within 0.5 mm³, bounding box within 0.001 mm; and
    the volume is the shell area times the developed length less the tangs, the tapers by their
    frusta, within 0.2 % (Pappus), so no face is inside out."""
    serve_bridge(page, textwrap.indent(WRAP_PROBE, "    ")
                 + '    return {"ok": True, "file": "probe.stl"}\n', functions=("_stl",))
    open_ready(page, site)
    started = time.monotonic()
    web = engine_stl(page)
    print(f"wrap tube built in the page's engine: {time.monotonic() - started:.2f} s")
    check_stl(web)

    native = tmp_path / "probe.stl"
    try:
        exec(WRAP_PROBE, {"out": tmp_path})
        check_stl(native)
    except Exception:
        pytest.fail(f"local Python error: {traceback.format_exc()}")

    downloaded = triangles(web.read_bytes())
    expected = triangles(native.read_bytes())
    assert len(downloaded) == len(expected)
    assert volume(downloaded) == pytest.approx(volume(expected), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(expected), abs=0.001)

    from sabcad.params import defaults
    from sabcad.solve import solve
    values = dict(defaults(), ss_top_style="wraparound")
    length = solve(values).numbers["tube_length:seat_stay_l"]
    facet = math.sin(2 * math.pi / 48) * 48 / (2 * math.pi)

    def frustum(h, d1, d2):
        return math.pi * h / 12 * (d1 * d1 + d1 * d2 + d2 * d2)

    cone = frustum(300, 12.5, 16.0) - frustum(300, 10.9, 14.4)
    straight = math.pi / 4 * (16.0**2 - 14.4**2) * (length - 60.0 - 600.0)
    assert volume(downloaded) == pytest.approx((2 * cone + straight) * facet, rel=0.002)
