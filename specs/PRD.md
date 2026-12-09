# PRD: Sketch-A-Bike CAD, a bicycle frame designer

Status: v2. This document is the project's governing specification: the code and tests
follow it, and it is meant to be complete enough to rebuild the software from.

Marking: **[U]** = a user requirement, decided by the author. **[P]** = a proposed design
detail, open to revision. **[B]** = left to the builder. **[A]** = an assumed value: a
guess, visualization-grade, not checked on the bench.

## 1. Purpose

A parametric frame designer that runs in a web page, with a command line for the same
outputs. Its engine is PythonSCAD (an OpenSCAD fork with Python), built for WebAssembly
for the page. Its intended user is a framebuilder who designs and builds steel frames. The tool turns a set of builder dimensions
into a 3D model and a full-size PDF layout drawing for the bench. **[U]**

It serves the author's own needs first. It is open source under GPL-2.0-or-later and
available for other framebuilders to try or use. It is not a product and has no support
promise. **[U]**

The desktop app was retired on 2026-12-03 **[U]**; the web page and the command line are the
product.

## 2. Goals, non-goals, anti-goals

### Goals (first release)

- G1. Design diamond and Hellenic frames from builder dimensions in the web page's form. **[U]**
- G2. Show every derived number (including stack and reach) live while editing. **[U]**
- G3. Produce a 3D model of the frame and fork. **[U]**
- G4. Produce a 1:1 PDF layout drawing. **[U]**
- G5. Model a frame as a general tube graph so cargo and other layouts are additions, not rewrites. **[U]**
- G6. Produce the same PDF and STL from a command line, without the page. **[P]** (makes outputs testable and serves later tools)

### Non-goals (first release)

- Fit-first input (stack/reach as inputs). First release takes builder dimensions only;
  stack and reach are derived and shown. Fit-first is a **firm** future feature, so the
  first release must not make it hard (section 8). **[U]**
- Miter templates: use a separate miter template generator, such as
  https://miter.sketchabike.com/ (source: https://github.com/sketchabike/miter-template);
  the README links to it. **[U]**
- Tiling or plotting the PDF: the user's job. **[U]**
- A cut list beyond page 4 of the PDF and the CSV (FR-35): later, may be a companion tool. **[U]**
- BikeCAD export: later, but a **firm** future requirement (jigs need it); a separate tool
  is acceptable. **[U]**
- Curved fork blades, bent stays: later. **[U]** / **[P]**
- Tube catalog: later; tube sizes are typed. **[U]**
- Drawing wheels and tires: never; axle positions only. **[U]**
- Cargo, recumbent and other layouts: later. **[U]**
- 3MF export, structural analysis, weight, rider fit, components. **[P]**
- Running in stock OpenSCAD. **[P]** The web version is section 6.7.

### Anti-goals (it has failed even if it "works")

- A drawing that is not exactly 1:1 when printed at 100 %.
- Numbers in the form, the drawing and the 3D model that disagree with each other.
- Geometry logic that can only be run or tested inside PythonSCAD.
- Silent failure: an impossible frame or a failed write must be reported, never produce a
  quietly wrong or missing output. (Project rule.)

## 3. Constraints

- Engine: PythonSCAD 1.2.2 or later: the WebAssembly build the page runs, and the
  `pythonscad` pip module that the tests and the command line use for the STL. The core and
  command line must run on Python 3.12, 3.13 and 3.14. **[P]**
- PythonSCAD has no plugin API; the tool is a Python package, a command line and a web
  page. **[U]**
- The web version (6.7) runs Python only through the engine's embedding API.
- Verified fact about PythonSCAD 1.2.2 that constrains the build: the pip wheel runs
  headless and exports STL; it has no PDF export, and a failed export prints to stderr and
  raises nothing.
- No third-party Python dependencies in the core, because importing pip packages in the
  web engine's Python is unverified. **[P]**
- Units: millimeters and degrees. **[P]**
- Text uses US spelling. **[U]**
- License: everything in the repository is open source under GPL-2.0-or-later: the core,
  the command line, the web page, and the build and deployment files. These
  are the same terms as PythonSCAD and OpenSCAD, on which it is built. GPL is chosen over a
  permissive license so that no licenses are mixed and upstream's goals are honored
  **[U]**. Third-party files keep their own licenses: three.js is MIT, vendored with its
  license in `web/vendor/three/`; the PythonSCAD engine that the web page serves is GPL,
  and the page's footer links its exact source (FR-33) **[U]**. Every source file written
  for this project starts with two lines, in that file type's comment form:
  `Copyright (C) 2026 Reagen Ward`, then `SPDX-License-Identifier: GPL-2.0-or-later`. This
  covers Python, JS, HTML, CSS, build and deployment files, and tests. Vendored third-party
  files keep their own notices **[U]**.

## 4. Approach

Chosen: **C, PythonSCAD with a pure-Python core**. **[U]**

| | Approach | Why not chosen |
|---|---|---|
| A | `.scad` library + stock Customizer | No live numbers, awkward general tube model, no real test framework; the PDF would need a companion anyway |
| B | A + companion web front end | Two front ends to build and test for one user |
| C | **PythonSCAD, pure-Python core** | Chosen: testable core, live numbers proven, PDF and later exports are plain Python |
| D | Fork BentSim | Recumbent-only single-tube frame, dormant since 2022, pinned to OpenSCAD 2021.01 |

### Architecture **[P]**

```
sabcad/                 pure Python, never imports pythonscad
  params     parameter definitions: name, label, unit, default, range, group (single source
             for the web form, the JSON file and the command line)
  model      tube graph: named nodes (3D points) and tubes (node pair, OD, wall)
  solve      builder dimensions -> solved tube graph, derived numbers, validation
  layouts    diamond, hellenic: which nodes and tubes exist and how they are placed
  drawing    side view, along-the-stay views, dropout and true-length stay views -> 2D primitives
  pdf        dependency-free PDF writer for those primitives
  design_io  read/write a design as JSON
  cli        python -m sabcad design.json  -> PDF (+ STL if the pythonscad module is present)
sabcad_3d/              needs the pythonscad module (the web engine or the pip wheel)
  solids     solved tube graph -> PythonSCAD solids; STL export with checks
sabcad_web/             the web page's bridge to the core (runs in the engine)
web/                      the page: HTML, JS, CSS, vendored three.js
```

## 5. Geometry definitions **[P]**

Every number below has exactly one meaning. Tests and the drawing use these definitions.
They are checked against BikeCAD's conventions when the BikeCAD format is examined (R4).

### 5.1 Coordinates

- Origin at the BB center. x forward, z up, y to the rider's left. Frame mid-plane is y = 0.
- Angles are measured from horizontal, where horizontal is parallel to the line through
  both axle centers when both wheel radii are equal. With unequal radii, horizontal is the
  ground line; axle heights are the wheel radii.

### 5.2 Inputs (builder dimensions)

| Name | Meaning | Default |
|---|---|---|
| `seat_angle` | Seat tube center line angle | 73.0° |
| `seat_tube_length` | BB center to top of seat tube, along its center line | 540 |
| `seat_tube_extension` | Top of seat tube above the seat tube/top tube center-line intersection | 20 |
| `top_tube_length` | Actual center-to-center: seat tube/top tube intersection to top tube/head tube intersection | 550 |
| `head_angle` | Steering axis angle | 72.0° |
| `head_tube_length` | Head tube top face to bottom face, along the axis | 140 |
| `top_tube_head_offset` | Head tube top face to top tube/head tube intersection, along the axis | 20 |
| `down_tube_head_offset` | Head tube bottom face to down tube/head tube intersection, along the axis | 30 |
| `bb_drop` | Rear axle center height minus BB center height | 70 |
| `chainstay_length` | BB center to rear axle center, straight line | 420 |
| `fork_length` | Front axle center to crown race seat, straight line | 370 |
| `fork_rake` | Perpendicular distance from front axle center to the steering axis | 45 |
| `lower_stack` | Crown race seat to head tube bottom face, along the axis | 12 |
| `rear_wheel_radius`, `front_wheel_radius` | Outside radius of wheel plus tire; used for BB height and trail only | 340, 340 |
| `layout` | `diamond` or `hellenic` | diamond |
| `seat_stay_offset` (diamond) | Seat stay/seat tube intersection, along the seat tube, from the seat tube/top tube intersection: down toward the BB when positive, up the seat tube extension when negative | 28 |
| `hellenic_offset` (Hellenic) | Seat stay/top tube intersection forward of the seat tube/top tube intersection, along the top tube | 120 |

Tube sizes, typed per tube **[U]**: outside diameter and optional wall for top tube, down
tube, seat tube, chainstays, seat stays, fork blades, steerer; head tube OD and wall;
BB shell OD and width. Defaults: common steel sizes **[B]**.

Rear-triangle and fork inputs **[P]**: rear O.L.D. (default 135), front O.L.D. (100) — the
spacing between the dropout plates' inner faces (FR-11);
chainstay inset at the BB shell face (FR-5; the center spacing at the BB is derived from
it, 5.4), chainstay center spacing at the dropout, seat
stay center spacing at the dropout, seat stay overlap, top style and cap angle (FR-5a), fork
blade center spacing at the crown, steerer length above the head tube, dropout plate
thickness. Defaults **[B]**. The rear and front dropout styles (FR-11).

Defaults and ranges of the tube and rear-triangle inputs (implemented in
`sabcad/params.py`, the single source). Lengths in mm. A wall of 0 means a solid tube.
Other lengths in the table above: range 1-2000, except `bb_drop` 0-200; `fork_rake`,
`lower_stack`, `seat_tube_extension`, `top_tube_head_offset`, `down_tube_head_offset`,
`hellenic_offset` 0-300; `seat_stay_offset` −300 to 2000 (the real limits are FR-5's: the
stays clear the seat tube's top end and the BB shell); wheel radii 100-500. Angles 45-89.
Every number input in this section, lengths and angles alike, has step 0.01 (FR-15b).

| Input | Default | Range |
|---|---|---|
| `top_tube_od` / `_wall` | 28.6 / 0.8 | OD 10-60, wall 0-5 |
| `down_tube_od` / `_wall` | 31.8 / 0.9 | same |
| `seat_tube_od` / `_wall` | 28.6 / 0.9 | same |
| `chainstay_od` / `_wall` | 22.2 / 0.8 | same |
| `seat_stay_od` / `_wall` | 16.0 / 0.8 | same |
| `fork_blade_od` / `_wall` | 25.4 / 0.9 | same |
| `steerer_od` / `_wall` | 28.6 / 2.0 | same |
| `head_tube_od` / `_wall` | 36.0 / 1.0 | same |
| `bb_shell_od`, `bb_shell_width` | 38.0, 68.0 | 20-60, 60-120 |
| `rear_old`, `front_old` | 135, 100 | 90-200 |
| `cs_inset_bb` | 0.5 (positive: inside the shell face; negative: overhang, FR-5) | −20 to 30 |
| `cs_spacing_dropout`, `ss_spacing_dropout` | 141, 141 (= rear O.L.D. + plate thickness: stay ends on the plate mid-plane, FR-11) | 60-200 |
| `ss_overlap` | 8.0 (each stay's sideways overlap on the tube it joins; equals the earlier default spacing of 28.6 with the defaults; FR-5a) | 1-60 |
| `ss_top_style` | capped (choices: capped, butted, wraparound; labels "Capped", "Butted", "Wrap-around"; wraparound is diamond only; FR-5a) | - |
| `ss_cap_angle` | 0 (degrees from square to the stay; + tilts toward level; ignored when butted or wrap-around; FR-5a) | −30 to 60 |
| `ss_wrap_radius` | 30 (label "Seat stay wrap join radius"; the radius of the bend where each stay turns into the ring; used only by a wrap-around; group Rear triangle; FR-5a) | 10-200 |
| `rear_tire_width` | 60 (label "Rear tire width"; the rear tire's width, drawn only: its two circles in the side view and its section in the stays' along views (FR-19, FR-19a); never dimensioned, never in the STL or 3D, never refused or warned; group Rear triangle, after the rear dropout style) | 20-130 |
| `fork_blade_spacing_crown` | 70 | 30-150 |
| `steerer_length_above` | 30 | 0-300 |
| `dropout_thickness` | 6 | 2-20 |
| `rear_dropout` | `vertical_hanger` (FR-11; group Rear triangle; choices and their labels: `vertical_hanger` "Vertical, with derailleur hanger", `vertical` "Vertical, no hanger", `track` "Track end, rear-facing", `plate` "Plate (simple block)", `cut_to_fit` "Not listed (cut to fit)"; the choices and default **[U]**, the labels **[P]**) | - |
| `front_dropout` | `vertical` (FR-11; group Front end; choices and their labels: `vertical` "Vertical fork end", `plate` "Plate (simple block)", `cut_to_fit` "Not listed (cut to fit)"; the choices and default **[U]**, the labels **[P]**) | - |

Tube tapers **[P]** (`sabcad/tapers.py`; group Tapers). Each of the eight tubes (top tube,
down tube, seat tube, chainstay, seat stay, fork blade, steerer, head tube) can taper at one
end, with three inputs, `<t>_taper_end`, `<t>_taper_od` and `<t>_taper_length`:

| Input | Label | Range | Default |
|---|---|---|---|
| `<t>_taper_end` | "<Tube> tapered end" | a choice of the tube's two ends, below | the first |
| `<t>_taper_od` | "<Tube> end diameter" | 10-60 mm | the tube's `<t>_od`; the chainstay's 16.0, the seat stay's 12.5 |
| `<t>_taper_length` | "<Tube> taper length" | 0-2000 mm | 0; the chainstay's 250, the seat stay's 300 |

The ends, as choice "label" (the default first): `top_tube` head "Head end", seat "Seat end";
`down_tube` bb "BB end", head "Head end"; `seat_tube` bb "BB end", top "Top end";
`chainstay` dropout "Dropout end", bb "BB end"; `seat_stay` dropout "Dropout end", top "Top
end"; `fork_blade` dropout "Dropout end", crown "Crown end"; `steerer` crown "Crown end", top
"Top end"; `head_tube` bottom "Bottom end", top "Top end". Each choice is the node at that end of the tube (`Tube.taper_node`).
The profile: s is the distance along the tube from its tapered end, where the tube physically
ends: for a stay or blade tapering at its dropout end, its tang end (`dropouts.tube_end`,
`Tube.taper_offset` from the node), unless its dropout style has no tang (`plate`, `cut_to_fit`), when it ends at its node;
otherwise the end node. The outside diameter is
`taper_od + (od - taper_od) s / taper_length` for 0 <= s <= `taper_length`, and `od` beyond;
the bore is that less twice the wall. A tube is straight when `taper_length` is 0 or
`taper_od` equals `od`; a straight tube has no `taper_node`. `taper_od` above `od` is a
flare. The defaults taper the stays and nothing else: each stay tapers at its dropout end, the
chainstay from 16.0 mm over 250 mm and the seat stay from 12.5 mm over 300 mm, to the
`chainstay_od` and `seat_stay_od` beyond; every other tube is straight (`taper_od` = `od`, length
0). A design file of version 4 is migrated straight, not to these defaults (6.4, FR-13): its own
`<t>_od` and length 0. A design with every taper length 0 is as before tapers.

The chainstay, seat stay and fork blade can bend at up to two bend points **[P]**. One input
set per tube drives both sides, mirrored (group "Curves", after "Tapers"). For each tube `<t>`
and point k = 1, 2, four inputs, 24 in all:

| Input | Label | Range | Default |
|---|---|---|---|
| `<t>_bend<k>_pos` | "<Tube> bend <k> position" | 20-1000 mm | chainstay 200 / 330; seat stay 250 / 380; fork blade 150 / 150 |
| `<t>_bend<k>_offset` | "<Tube> bend <k> offset" | -80-80 mm | chainstay 20 / 22; seat stay 16 / 10; fork blade -22 / 0 |
| `<t>_bend<k>_plane` | "<Tube> bend <k> plane" | 0-180 deg | chainstay and seat stay 0; fork blade 90 |
| `<t>_bend<k>_radius` | "<Tube> bend <k> radius" | 20-1000 mm | chainstay and seat stay 300; fork blade 250 / 150 |

The defaults show the curves off: the stays bow outward in plan, enough to clear a 60 mm rear
tire, and the fork blade sweeps forward in its lower part. They move no node, so the frame's
numbers (stack, reach, wheelbase, bottom bracket height, trail, top tube) are those of straight
tubes, and the defaults give no refusal and no design warning (also with a wrap-around top;
a butted top keeps its real overlap warning). A bend input's default is not what a migration
fills (FR-13).

The tube's chord runs from its dropout node (`Tube.end`) to its far node (`Tube.start`). Point
k is the point at `pos` mm from the dropout node along the chord, moved by `offset` mm along
the unit vector at `plane` degrees about the chord: `cos(plane)` `out` + `sin(plane)` `up`, both
perpendicular to the chord (`sabcad.curves.bend_axes`). For a stay, `out` is horizontal,
perpendicular to the chord and away from the center plane (the left stay's points left), and
`up` is chord x `out`, turned to have a positive z; plane 0 is plan-outward and 90 side-view
up. For a fork blade, `up` is the part of the rake direction (perpendicular to the steering
axis, forward) that is perpendicular to the chord, so it points away from the steering axis in
the fork's plane, and `out` is perpendicular to the chord and `up`, away from the center plane;
plane 90, the default, bends a blade in its side plane (rake and fork length do not change). A
point with offset 0 is absent, whatever its other inputs. The center line (`sabcad.tube_shape`)
is the polyline dropout node, the points that bend in `pos` order, far node, each interior
vertex rounded by a tangent arc of its radius (tangent length R tan(turn / 2)). With every
offset 0 a tube is its chord, and nothing differs from a design before curves. The tube
diameter profile (above) is measured along the developed length of the center line, from the
tube's physical end: a tang's end for a stay or blade at its dropout, as above, otherwise its
node; the physical length of a bent tube is its developed length less the tang. The node
positions (5.3) never depend on the bends.

### 5.3 Solving (side view) **[P]**

1. Rear axle R = (−√(chainstay_length² − bb_drop²), bb_drop).
2. Front axle height z_F = bb_drop + (front_wheel_radius − rear_wheel_radius).
3. Steering axis direction a = (−cos head_angle, sin head_angle) pointing up and back.
   The crown race seat C lies on the axis; the front axle lies `fork_rake` in front of the
   axis, perpendicular to it, and `fork_length` from C. Head tube bottom = C + lower_stack·a;
   head tube top = bottom + head_tube_length·a.
4. Seat tube/top tube intersection S lies on the seat tube line at
   (seat_tube_length − seat_tube_extension) from the BB.
5. The front end's x position is the one unknown. It is set so that the distance from S to
   the top tube/head tube intersection equals `top_tube_length` (one equation, one unknown;
   the root with the head tube in front of S).
6. If there is no real solution, or any tube has zero or negative length, the frame is invalid (FR-5).

Derived numbers and their definitions:

| Number | Definition |
|---|---|
| `stack`, `reach` | Vertical and horizontal distance from BB center to head tube top center |
| `effective_top_tube` | Horizontal distance from the seat tube line (at head-tube-top height) to the head tube top center = reach + stack / tan(seat_angle) |
| `top_tube_slope` | Angle of the top tube center line above horizontal, degrees (positive rising to the front) |
| `seat_tube_ctc` | BB center to the seat tube/top tube intersection = seat_tube_length − seat_tube_extension |
| `down_tube_length` | BB center to the down tube/head tube intersection |
| `front_center` | Straight-line distance BB center to front axle center |
| `wheelbase` | Horizontal distance between the axle centers |
| `trail` | Ground trail: (front_wheel_radius·cos(head_angle) − fork_rake) / sin(head_angle) |
| `bb_height` | rear_wheel_radius − bb_drop |
| `tube_length:<tube>` | Center-line length of each tube between its end nodes (true 3D for stays and blades); for a bent stay or blade, the developed length along its curve (5.2); for a wrap-around (FR-5a), both seat stays' value is the developed length of the whole wrap tube, from one dropout end to the other, ring included |
| `chord_length:<tube>` | Each stay's and blade's node-to-node distance (true 3D), equal to its `tube_length` when straight; not listed in the numbers table or the title block |
| `cs_spacing_bb` | Chainstay center spacing at the BB, derived from `cs_inset_bb` (5.4); shown as "Chainstay spacing at BB" in the numbers table and the title block |
| `ss_spacing_top` | Seat stay center spacing at the top: receiving tube OD + `seat_stay_od` − 2·`ss_overlap` (FR-5a); shown as "Seat stay spacing at top" |
| `ss_overlap` | The `ss_overlap` input, echoed as "Seat stay overlap" beside the spacing |
| `seat_stay_tip` | The seat stay's length to its tip, from the dropout end to the farthest point of its top end (FR-5a); drawn on page 3 only, not listed. For a bent stay it is measured along the curve: the developed length plus what the tip adds beyond the top node for a straight stay along the stay's end leg (its last straight piece). Not defined for a wrap-around, whose top is not cut: absent |

These definitions were checked by hand against the published charts in
`specs/reference-frames.md` (front center, wheelbase, trail and effective top tube agree
within 1.5 mm on every frame).

### 5.4 Rear triangle and fork in 3D **[P]**

- Chainstays and seat stays are straight along their center lines (their diameter may taper,
  5.2), one each side, mirrored
  about y = 0, running between their center spacings. At the BB the spacing is derived:
  it is the spacing at which each chainstay's joint on the shell lies `cs_inset_bb` inside
  the shell face. The joint is the curve where the chainstay's outer surface leaves the
  shell's outer cylinder, and the inset is measured at its furthest point along the shell
  axis. The spacing is derived on the chord, so a bent chainstay (5.2) moves no node, and
  its tube is mitered to the shell along its end leg there (3D conventions), not along the
  chord; the inset the joint gives then differs a little from `cs_inset_bb` **[P]**.
  Found numerically to 1e-6 mm. These are FR-5 problems, each naming the inputs
  involved **[P]**:
  - an inset that no spacing reaches, including one that would need the chainstays to
    touch each other at the BB;
  - chainstays too short for the inset to be defined;
  - a chainstay at least as wide as the BB shell, which has no defined joint on it.
- Diamond seat stays end on the seat tube at `seat_stay_offset`, anywhere between its top end
  and the BB (FR-5), in every top style. Hellenic seat stays pass
  either side of the seat tube and end on the top tube at `hellenic_offset`.
- Fork blades are raked at the crown **[U]**: each blade is a straight line from the crown
  (at the crown race seat height, blade spacing apart) to its front dropout.

## 6. Functional requirements

IDs are stable; every test names the requirement it covers.

### 6.1 Inputs and validation

- FR-1. All inputs in 5.2 are editable in the web page's form, grouped (Geometry, Front end,
  Rear triangle, Tubes, Tapers, Curves, Layout) with units in the labels. Builder dimensions only. **[U]**
- FR-2. Layout is chosen in the form: diamond or Hellenic. **[U]**
- FR-3. Wall thickness is optional per tube; given, the 3D tube is hollow. **[U]**
- FR-4. Wheel radii are inputs for BB height and trail only. **[U]** (no wheels drawn)
- FR-5. Invalid input is reported in the page's problem list (and by the command line)
  with the parameter names involved, and no PDF or STL is written. Invalid includes at least: non-positive
  lengths or diameters; wall ≥ OD/2; angles outside 45°–89°; no solution in 5.3 step 5;
  `bb_drop` ≥ `chainstay_length`; offsets that place an intersection outside its tube;
  Hellenic seat stays that cannot clear the seat tube: invalid **[U]** when the shortest 3D
  distance between a seat stay's center line (`ss_top` to `ss_dropout`) and the seat tube's
  center line (`bb` to `seat_tube_top`, extension included) is less than
  (`seat_tube_od` + `seat_stay_od`)/2, i.e. the tubes touch or cross where the stays pass
  the seat tube (for tubes that taper, each tube's OD is taken where the two center lines
  are closest, and the worse side is reported); reported against `ss_overlap`, `top_tube_od`, `ss_spacing_dropout`,
  `hellenic_offset`, `seat_tube_od` and `seat_stay_od`; a chainstay inset the geometry
  cannot reach, or chainstays too short or too wide for a defined joint (5.4), the
  chainstay OD there being its OD at the BB end (`chainstay_taper_od` when it tapers at
  `bb`); when it tapers there, each of these problems names `chainstay_taper_od` in place of
  `chainstay_od`, in its inputs and its text. **[P]**
  Also invalid **[U]**: the front axle's horizontal distance ahead of
  the BB center is not greater than `front_wheel_radius` (the front wheel would hit the BB
  and down tube); reported against `top_tube_length` and the front-end inputs. This catches
  top tubes that only just reach the head tube and solve into a nonsense frame.
  Also invalid **[U]**: `top_tube_head_offset` + `down_tube_head_offset`
  ≥ `head_tube_length` (the top tube would join the head tube at or below the down tube);
  reported against all three. And **[U]**: a rear stay dropout end (center spacing/2)
  outside its plate, i.e. not within [rear_old/2, rear_old/2 + dropout_thickness];
  reported against the stay spacing, `rear_old` and `dropout_thickness`.
  And **[U]**: seat stay tops that do not reach the tube they join (the seat tube on a
  diamond, the top tube on a Hellenic): every stay overlaps its tube by at least 1 mm, so
  the miter (3D conventions) has something to cut. Below 1 mm is the `ss_overlap` input's
  lower bound (FR-5a), refused by its range check. A stay can also pass the tube's far side:
  its overlap is then receiving tube OD + `seat_stay_od` − `ss_overlap`, so an `ss_overlap`
  above that tube's OD + `seat_stay_od` − 1 is refused, naming `ss_overlap`, that tube's OD
  and `seat_stay_od` (43.6 mm at the defaults) **[U]**. The stay's OD there is its OD at
  its top end (`seat_stay_taper_od` when it tapers at `top`), and the tube's is its OD where
  the stays join it, its profile at the stay top node's place on its center line; for a tube
  that tapers that needs the solved frame, so the check runs after the solve, with the same
  text and the taper inputs also named **[P]**.
  And **[P]**, for a diamond seat stay (any top style) wherever `seat_stay_offset` puts it
  (negative: up the seat tube extension; the 300 mm cap is gone), each naming `seat_stay_offset`,
  `seat_tube_length`, `seat_tube_extension`, `ss_top_style` (and `ss_cap_angle` when capped), the
  inputs that place and size the stay and its bends, and for the second the BB shell's:
  - the highest point of the stay's solid near the seat tube within 1 mm of the seat tube's top
    end (or above it), measured along the seat tube's axis: "The seat stay's solid reaches G mm
    below the seat tube's top end; it must be at least 1 mm below it, along the seat tube
    (...)." The solid's top is the rim of its end plane through the top node: a capped stay's
    cap at its full extent (`ss_cap_angle`), a butted stay's square end, or a wrap-around's
    ring tube (its radius above the ring's plane). The check counts the end's full rim,
    including any part that the miter to the seat tube later removes: it is conservative, and
    may refuse a few extreme designs whose mitered top is actually lower;
  - the stay's solid within 1 mm of the BB shell's outer surface (a cylinder of
    `bb_shell_od` and `bb_shell_width`, centered on the BB): "The seat stay's solid is G mm from
    the BB shell's outer surface; it must be at least 1 mm clear of it (...).";
  the offset beyond the seat tube (above) and the near-parallel refusal (FR-5a) apply to a
  negative offset as they do to a positive one. A wrap-around above the top tube is also
  refused when it cuts into the top tube, below.
  And **[P]**, for a wrap-around seat stay top (FR-5a), the style input named first in each,
  in the same words:
  - the Hellenic layout: "A wrap-around seat stay top needs the diamond layout, as the stays
    wrap round the seat tube (ss_top_style, layout).";
  - `ss_wrap_radius` below `seat_stay_od` (the stay's large outside diameter; equal is
    allowed): "Seat stay wrap join radius must be at least the seat stay outside diameter, D
    mm (ss_top_style, ss_wrap_radius, seat_stay_od).";
  - a seat stay that tapers at its top end (the ring is at the large outside diameter): "A
    wrap-around seat stay has its ring at the large outside diameter, so it cannot taper at its
    top end (ss_top_style, and the taper inputs)." (a straight stay is never refused);
  - a ring with no radius: a derived `ss_spacing_top` of 0 or below, "The wrap's ring has no
    radius: the seat stay spacing at the top is S mm, and must be above 0 (ss_top_style,
    ss_overlap, seat_tube_od, seat_stay_od).";
  - a join that does not fit: its tangent length t longer than the straight leg before it
    (from the stay's last bend, or the dropout node), "The wrap's join does not fit: ...
    (ss_top_style, ss_wrap_radius, the inputs that place the stay and its bends)." (equal
    is allowed); and, with no bend, a join that starts within the dropout's tang distance + 1
    mm of the dropout node, as for a bent stay's first arc (FR-11), naming `rear_dropout`
    first; a `plate` or `cut_to_fit` dropout has no tang;
  - a stay that meets the ring head on: the turn from the stay's direction into the ring's
    tangent within 1e-6 rad of 180°, "The wrap's join does not fit: the stay meets the ring head
    on (...)". An internal guard, never reached by a frame with its dropouts behind the seat
    tube, where the turn is well under 180° **[P]**;
  - the join's corner V (FR-5a) closer to the seat tube's axis than R_st + r_ss −
    `ss_overlap`, the half of the tube's OD plus the half of the stay's, less the overlap (a
    guard: with a round ring V's center is √((s/2)² + t²), never less than s/2, which is that
    distance);
  - the wrap's surface (the ring, the joins and the stay's legs, each at its outside diameter
    there) cutting into the top tube, or within 1 mm of the down tube, the least distance
    between center lines less the two radii. The wrap may touch the top tube, or be brazed to
    it: it is refused there only at a surface distance below 0, "The wrap-around seat stay cuts
    into the top tube by G mm; it may touch it but not cut in (...)". The down tube keeps its
    1 mm: "The wrap-around seat stay overlaps the down tube by G mm; it needs at least 1 mm
    (...)" or "... clears the down tube by only G mm ...". Each names the offset, the join
    radius, the overlap, the stay's and that tube's ODs and what places that tube;
  - the join or a leg of the stay (not the ring, which is at the designed overlap by
    construction) inside the seat tube by more than `ss_overlap`;
  - a taper longer than the stay up to the ring (the taper must end before the ring): the
    taper-length rule above, measured on the wrap's developed length to the ring's start
    less the tang.
  A wrap-around's seat stay bends are checked as any bent stay's (a radius below the outside
  diameter, positions, fit), on the stay to the join's corner V, and the left and right stays
  are not checked against each other: they are one tube.
  And **[P]**, for a tube that tapers (5.2): a `<t>_wall` of at least half `<t>_taper_od`
  (the bore would close at the taper's end), "{Wall label} must be less than half the end
  diameter (<t>_wall, <t>_taper_od)."; and a `<t>_taper_length` longer than the tube's
  physical length from its tapered end to its far node, "The {tube} taper is L mm long, longer
  than the {tube} itself (P mm) (<t>_taper_length)." (a taper as long as the tube is allowed;
  a straight tube, one with a taper length of 0 or `<t>_taper_od` equal to `<t>_od`, is never
  refused; a stay or blade stops at its tang, or at its node when its dropout is a `plate` or `cut_to_fit`).
  And **[P]**, for a bent chainstay, seat stay or fork blade (5.2), each problem naming the
  inputs of the bends at fault (a point with offset 0 is absent and never refused), the tube's
  texts in the same words for each:
  - a point `pos` farther than the chord less 20 mm (20 mm from the dropout end is the input's
    lower bound): "{Tube} bend k position P mm is less than 20 mm short of the far end of the
    C mm chord ({<t>_bend<k>_pos})." (exactly 20 mm short is allowed);
  - point 2 not farther from the dropout than point 1: "{Tube} bend 2 position must be farther
    from the dropout end than bend 1 ({<t>_bend1_pos}, {<t>_bend2_pos})." (checked on the
    inputs, before the solve);
  - arcs that do not fit their legs: a tangent length R tan(turn / 2) longer than the leg it
    lies on, or two arcs whose tangent lengths sum to more than the leg between them: "The
    {tube} bends do not fit: ... (the bends' inputs)." (equal lengths are allowed, the arcs
    touching);
  - a radius below the tube's outside diameter at its arc, the profile (5.2) taken at the arc's
    middle along the developed length: "{Tube} bend k radius R mm must be at least the tube's
    outside diameter there, D mm (<t>_bend<k>_radius, <t>_od, and the taper inputs when it
    tapers)." (equal is allowed);
  - left and right bent tubes closer than their outside diameters plus 1 mm, the least
    distance between the two center lines against the mean of their diameters where they are
    closest, plus 1 mm: "The {tubes} pass G mm apart (center lines); they need at least N mm
    (outside diameter plus 1 mm) (the bends' inputs, <t>_od)." Straight tubes are never refused
    by this (the seat stays may meet or cross at the top by design, FR-5a);
  - the rules that measure a tube's length use its developed length: a taper no longer than the
    tube's physical length (above), and a stay or blade longer than its tang by more than 1 mm
    (below). The Hellenic seat stays clear the seat tube by the distance of their curve.
  Warned, not invalid **[P]**, in the order: a bend radius of at least 1 but below 3 x the
  tube's outside diameter there: "{Tube} bend k radius R mm is less than 3 times the outside
  diameter there, D mm (<t>_bend<k>_radius)."; then an end tangent more than 15 degrees off the
  chord (the dropout end's first): "The {tube} tangent at its {dropout|far} end is A degrees
  off its chord, more than 15 (the bends' offsets, positions and planes)."; then, for the fork crown, a socket near the steerer: "Fork blade sockets come within 2 mm of the
  steerer at the crown: their centers are S mm apart, less than the blade's widest OD in its
  socket (W mm) plus the steerer OD at the crown (T mm) plus 2 mm, N mm (the refusal's inputs)."
  It is given for a design the refusal below passes, whose spacing is under W + steerer OD +
  2 mm (equality is allowed); under W + steerer OD the socket breaks into the bore. The design
  still builds, with its drawings and STL. W is the blade's widest OD in its socket (FR-10), its
  OD at the crown end when the blade does not taper there, so the defaults, and any design with
  no taper at the crown, give no such warning. Each shows as every
  warning does (below).
  And **[P]**, for the fork crown (FR-10): blades whose sockets would break into the steerer's
  bore. The two blades' center spacing at the crown, less the blade's OD at its crown end,
  must be at least the steerer's OD at its crown end plus 2 mm, i.e.
  `fork_blade_spacing_crown` >= blade OD + steerer OD + 2 mm, both ODs taken with the tapers
  applied (the profile's value at the crown end); equality is allowed. The problem reads "Fork
  blades overlap the steerer at the crown: their centers are S mm apart, less than the blade OD
  at the crown (B mm) plus the steerer OD at the crown (T mm) plus 2 mm, N mm
  (`fork_blade_spacing_crown`, `fork_blade_od`, `steerer_od`, and the taper inputs of a tube
  that tapers)." At the defaults, 70 mm against 25.4 + 28.6 + 2 = 56 mm, it does not refuse.
  A refused design has no drawings and no STL, as with every refusal. A blade that tapers
  smaller at the crown has sockets wider than its end (W, FR-10), which the refusal does not
  see; the warning below does.
  And, with a dropout style that has a tang (not `plate`, not `cut_to_fit`; FR-11), these rules (the bend rule only for a bent tube), each problem naming the
  style input first and worded in one place **[P]**:
  - A rear stay or fork blade whose center-line length is at most its tang distance + 1 mm
    (absurd frames only), naming the inputs that set that length, as the seat stay rules do:
    "The {chainstays|seat stays|fork blades} are L mm long; the {rear|front} dropout's D mm
    tang needs more than D+1 mm ({inputs})."
  - A bent stay or blade whose first arc starts no more than its tang distance + 1 mm from its
    dropout node, measured along its center line (the same margin as the rule above), so that
    the tang always lies on the first straight leg: "The {chainstays|seat stays|fork
    blades}' first bend starts A mm from the dropout along the tube; the {rear|front}
    dropout's D mm tang needs more than D+1 mm ({rear|front}_dropout,
    {t}_bend{k}_pos, {t}_bend{k}_radius, {t}_bend{k}_offset)." k is the bend nearest the
    dropout. Checked only for a tube neither of the two other rules refused: one problem per
    tube pair, in the order F1, F2, this one. A `plate` or `cut_to_fit` dropout has no tang, so no such rule (nor F1 or F2) **[P]**.
  - An axle slot that runs into a stay or blade: in the side plane, the slot's center segment
    comes within half the slot width + 1.5 mm of a tang circle or of a tube's band (OD wide,
    from its tube end to its far node): "The {rear|front} dropout's axle slot runs into the
    {chainstay|seat stay|fork blade}: it must clear it by 1.5 mm ({style input}, {inputs
    setting its direction})." At the defaults the chainstay is 65.4° from the 15° vertical slot
    (`vertical_hanger`, `vertical`), and the slot refuses it below about 28°, i.e. a
    `bb_drop`/`chainstay_length` above about 0.73 for that slot. The `track` slot is level and
    rearward, so these figures do not apply to it.
  - The band the slot is measured against follows the tube's profile (FR-11) **[P]**.
  - Not rules: the slot against the hanger (both are constants), and a stay over the hanger
    eye (the hole is cut last). FR-5's rule that a stay end lies within its plate is
    unchanged and applies to every style, `cut_to_fit` too (`dropout_thickness` still describes the
    builder's dropout, and O.L.D. its inside spacing). **[P]** The dropouts add no warning: a plate too thick for its stay to hide shows in
    3D, unwarned, as the shapes are visualization-grade (FR-11).
  Not invalid, but warned **[U]**: a chainstay that overhangs the BB shell. Some designs
  want the overhang, so the design still builds. This holds even when a chainstay's whole
  joint lies past the face and the stay does not touch the shell. Such a design is allowed
  with the same warning, not refused **[U]**.
  - The user sets it directly with a chainstay inset at the shell face, which replaces the
    center spacing as an input: positive sits inside the face, negative overhangs it. The
    center spacing at the BB becomes a derived number **[U]**.
  - The overhang is measured as the furthest point of the chainstay's joint on the shell,
    along the shell's axis, past the face plane **[P]**.
  - The warning names the overhang in mm and the inputs involved. It shows on the web page,
    under the page's drawing and in the PDF title block, but not on the command line
    **[U]**. In the title block each warning takes its own full-width rows below the
    numbers, wrapped at word boundaries to the block's width, never widening it. The band
    grows by those rows (FR-21) **[P]**.
  - In 3D an overhanging chainstay is shown as mitered, not trimmed: its end follows the
    shell's round past the face, as brazed **[U]**. A flush trim was ruled out (2026-12-02).
    Because the stays splay outward, they pass the face plane behind the joint even with
    no overhang. And at a real overhang a flush cut opens the stay's bore.
  - The default design sits just inside the faces, the equivalent of about 40 mm center
    spacing with the other defaults **[U]**. The old default, 48 mm, overhung by 3.3 mm.
  - The default inset is 0.5 mm **[U]**.
  - The design file format moves to version 2 with the new input. A version-1 file is
    refused with the message naming the version. Nothing converts it, because no saved
    designs need keeping **[P]**.
- Product rule: the default design shown to a new user has no warnings **[U]**. The parameter
  defaults on a fresh page, with nothing autosaved, give a design with no refusal and no
  design warning (FR-5, FR-5a), on the page, in the PDF and in the numbers. The rule is met by
  the defaults themselves, never by hiding or muting a warning: a default that would warn is
  changed. Two tests hold it: the core's, on the defaults (and the defaults with
  Wrap-around), and the browser's, on a fresh first load in Chromium and Firefox, which also
  shows that a design known to warn (Butted) does show its warning through the same elements **[P]**.

- FR-5a. Seat stay tops, piece 1 of 3 **[U]** / **[P]**:
  - Every OD here is read where it applies **[P]**: the stay's at its top end (its
    `seat_stay_taper_od` when `seat_stay_taper_end` is `top`, else `seat_stay_od`), for the
    spacing, the cap reach, the tip and both warnings; the receiving tube's at the joint,
    its profile (5.2) at the stay top node's place on its center line. Straight tubes have
    one OD, so nothing changes for them.
  - The stays' overlap on the tube they join becomes a direct input, replacing
    `ss_spacing_top`; the center spacing at the top becomes a derived number **[U]**. Overlap
    is measured sideways at the stay top: (receiving tube OD + `seat_stay_od`)/2 − spacing/2.
    The default, 8.0 mm, reproduces the earlier default spacing of 28.6 mm, with each stay's
    center line on the tube's surface **[P]**.
  - The top style is chosen per design: a flat cap or butted (no cap) **[U]**, or, on the
    diamond layout only, a wrap-around **[U]**. Fastback follows as piece 2 **[U]**.
  - Wrap-around (`wraparound`) **[P]**: the two seat stays are one continuous tube. Each stay
    runs up from its dropout end (through any seat stay bends, 5.2), turns by a tangent join
    arc of radius `ss_wrap_radius`, and the tube goes on as a ring, a semicircle of radius
    s/2 about the seat tube's axis (s = `ss_spacing_top`), in the plane square to the axis
    through the stays' top nodes L, from the left node through the front of the seat tube to
    the right one. The overlap on the seat tube is `ss_overlap`, as for the other styles, and
    the node L and `seat_stay_offset` keep their meaning. The ring is at the stay's large
    outside diameter (a stay does not taper at its top end), `ss_spacing_top` is computed
    with it, and a taper from the dropout end has finished before the ring.
    A join is a planar arc that ends at L tangent to the ring's forward direction there (the
    direction in the side plane square to the axis, toward the front). Its corner V is the
    point t before L along that direction, with t = ρ·tan(θ/2) for the join radius ρ and θ the
    turn from the stay's last straight leg into it. That leg runs to V, not to L, so its
    direction (and θ) depends on t: the corner is the fixed point, found by iteration to 1e-12
    mm (at the defaults θ is 40.6°, t 11.1 mm, V's center 18.1 mm from the axis; with the stay
    aimed at L, as a first estimate, 39.7°, 10.8 and 17.9). The path is G1 from the left
    dropout end to the right one, and its developed length is the two legs plus ρθ for each
    join plus πs/2.
    Numbers: `tube_length:seat_stay_l` and `_r` are the whole tube's developed length;
    `seat_stay_tip` is absent. `ss_cap_angle` is ignored. The refusals are in FR-5. At the
    default `seat_stay_offset` of 28 mm the wrap clears the top tube; it is refused only when
    it cuts in, which at the other defaults is below an offset of about 26.4 mm **[P]**.
  - The cap angle is measured from square to the stay **[U]**. A positive angle tilts the cap
    toward level, in the stay's side-view plane **[P]**. For a bent stay (5.2) "the stay" is
    its end leg at the top node: the cap plane, and the plane of a butted top, pass through
    the top node and are square to that leg (turned by the cap angle in the vertical plane
    holding the leg), not to the chord, which differs from it by about atan(offset / leg
    length). The length to its tip is that of a straight stay along the end leg, as long as the
    chord, added to the developed length less the chord **[P]**.
  - Warned, not refused **[U]**:
    - butted stays with less than full overlap (part of the end hangs past the tube, open).
      The overlap counted is the stay's width inside the tube's width, on either side:
      min(`ss_overlap`, tube OD + `seat_stay_od` − `ss_overlap`, tube OD); full overlap is
      that equal to `seat_stay_od`. The warning quotes that overlap **[P]**;
    - stays that meet or cross each other at the top, including a derived spacing of zero or
      below (the stays drawn crossed, the spacing shown as it is). They cross when the
      overlap exceeds half the receiving tube's OD: the crossing is 2·`ss_overlap` − that OD,
      whatever the stays' own diameter. The warning names `ss_overlap` and that tube's OD **[P]**.
  - The stays' position is unchanged: `seat_stay_offset` (diamond), `hellenic_offset`
    (Hellenic) **[U]**.
  - The PDF adds the cap angle and the stay's length to its tip (dropout end to the farthest
    point of the top end), on page 3's true-length seat stay view, and the overlap and the
    derived spacing among the numbers **[U]**.
  - With several warning rules, the title block holds a row per warning, on every page. Its
    band grows as needed (FR-21), and page 1 stays A4 **[U]**.
  - `ss_overlap` ranges 1-60 mm; below 1 mm is refused, and so is an overlap that passes the
    tube's far side by more than the 1 mm rule allows (FR-5) **[P]**.
  - A seat stay within 1° of parallel to the tube it joins has no defined miter or tip and
    is refused, naming the inputs that set the angles. Only absurd frames reach it, e.g.
    the stays' sideways spread closed with the largest tubes. For instance seat angle 45°,
    `chainstay_length` 99, `bb_drop` 70, `cs_inset_bb` −10, `seat_tube_od` 60,
    `seat_stay_od` 30, `ss_overlap` 1, `rear_old` 90, `cs_spacing_dropout` 90 and
    `ss_spacing_dropout` 96 give 0.58° **[P]**.

### 6.2 Numbers

- FR-6. Every derived number in 5.3 is shown on the web page (the numbers table, FR-28),
  each labeled with its unit, updated on every change. **[U]** Stack and reach always
  shown. **[U]** Long lines, such as warnings, wrap at word boundaries and are always shown
  whole **[P]**.
- FR-7. Retired with the desktop app (the numbers dock); the ID is kept so that the others
  stay stable.

### 6.3 3D model

- FR-8. Round tubes at outside diameter on the solved center lines; hollow when wall is given. **[U]**
- FR-9. BB shell at its real width and OD; head tube at its real OD and length. **[U]**
- FR-10. Straight-blade fork, blades raked at the crown, with steerer and a simple flat crown
  (below). **[U]**
- FR-11. Simple plate dropouts at both axle positions at the set spacings. **[U]**
  Plate definition **[U]** (a builder expects O.L.D. to be the inside spacing): one plate per side at each axle, `dropout_thickness` thick along y, 40 mm along
  x and 30 mm along z, centered on the axle in x and z. The plates' INNER faces sit at
  y = ±O.L.D./2 (`rear_old` at the rear, `front_old` at the front), so the gap between the
  plates equals O.L.D.; each plate extends outward by `dropout_thickness`. Stays end on the
  plate mid-plane: the rear chainstay and seat stay dropout ends use their own spacing
  inputs and must land within the plate (FR-5); the fork blade dropout ends are at
  y = ±(front_old/2 + dropout_thickness/2). The chainstay view of page 2 (FR-19a) dimensions O.L.D.
  between the inner faces (between the ticks for `cut_to_fit`, which has no plate there). Page 3 and the 3D model use the same plate constants from one module.

  Dropout styles **[U]** / **[P]**:
  - Styles **[U]**: at the rear `vertical_hanger` (the default), `vertical`, or `track`, a
    rear-facing slot with the solved axle at mid-travel; at the front `vertical` (the
    default); `plate`, the plate above, unchanged, at both ends; and `cut_to_fit`, "Not listed
    (cut to fit)", at both ends, for a dropout the library does not hold **[U]**: the stays (rear) or
    fork blades (front) run to the axle as `plate`'s do, with no tang, and no dropout is
    drawn or built at that end; pages 2 and 3 carry a note (FR-20) **[P]**. Each end's style is a
    choice input (5.2). Thru-axle, UDH, the horizontal road dropout and a rear-facing front
    end are a later piece (section 8).
  - A bent stay or blade (5.2) stops at its dropout node + the tang distance (chainstay 35 mm,
    seat stay 30 mm, fork blade 30 mm **[A]**) along its end leg at the dropout, the first
    straight piece of its center line, not along the chord; the tube ends square to that
    leg, and the tang radius and its hidden limit use that leg's inclination to the plate. The
    slot belongs to the plate and the axle, so it does not change. A fork blade bent in the
    side plane moves no node, so the rake and the fork's axle-to-crown length are unchanged
    **[P]**.
  - Where a stay or blade tapers (5.2), its OD at the tang is its OD at its dropout end,
    where it stops (`taper_od` when it tapers at the dropout end): the tang radius is
    min(0.35 x that OD, the hidden limit), and the hidden limit uses it too **[P]**. The tube's
    side-plane band, which hides the dropout's lines (FR-19), is its profile polygon, not a
    rectangle: 4 points, or 6 when the taper ends along the tube **[P]**.
  - The joint is a tang that the stay or blade slides over **[U]**. Stays and blades are cut
    back in 3D (3D conventions) and end at their tangs in every drawing (FR-18, FR-19, FR-19a);
    no node moves, so no number changes with the style **[U]**, and neither does any warning
    (FR-5) **[P]**. The drawings do show the style: the side view draws each dropout (FR-18).
  - Our own shapes: circles and slots only, nothing traced **[U]**. Reference drawings, and
    any copies or traced outlines of them, never enter the repository; the 3D model may be
    derived from references **[U]**.
  - The constants marked **[A]** are guesses, visualization-grade and not checked on the
    bench, and stay so marked until they are checked **[U]**. Side-view angles are measured
    from straight down, + forward (model x); lengths in mm.

  | Constant | rear `vertical_hanger` | rear `vertical` | rear `track` | front `vertical` |
  |---|---|---|---|---|
  | Slot width | 10.0 | 10.0 | 10.0 | 9.0 |
  | Slot direction | 15° | 15° | −90° (rearward, level) | 30° **[A]** |
  | Slot closed end | at the axle | at the axle | 10 ahead; travel 20, axle at mid-travel **[A]** | at the axle |
  | Slot run | 100 from its closed end, past all material **[P]** | same | same | same |
  | Boss | r 12 at the axle **[A]** | same | r 12 at each travel end **[A]** | r 11 **[A]** |
  | Hanger, right plate only | eye 25 from the axle, 30° behind straight down **[A]**; boss r 8; hole Ø 10.0 (M10 × 1.0, plain) | none | none | none |
  | Tang distance (along the tube from its dropout node) | chainstay 35, seat stay 30 **[A]** | same | same | blade 30 **[A]** |
  | Tang radius | min(0.35 × OD **[A]**, the hidden limit), at least 2.0 **[A]** | same | same | same |
  | Thickness, faces | `dropout_thickness`; inner faces ±O.L.D./2, as `plate` | same | same | same (`front_old`) |

  - Definitions **[P]**:
    - Tube end: the dropout node + d·u, where d is the tang distance and u the unit axis
      toward the tube's other node. The tang circle is centered on its side projection.
    - Pieces: the body is the convex hull of the boss circles. Each tube's lobe is the hull of
      the boss circles and its tang circle. The hanger lobe is the hull of the boss and the
      eye boss.
    - Cut-outs: the slot, a stadium from its closed-end center along its run, and the eye
      hole. The material is the union of the pieces minus the cut-outs, the eye hole cut last.
    - Hidden limit: the largest tang radius whose plate section stays 0.2 mm inside the
      stay's outer surface along the whole tang (the 0.2 mm covers the 48-facet mesh). To
      first order it is √(R² − a²/(1 − k²)), with R = OD/2 − 0.2, a = e + t/2 and
      k = |u_y|, where e is the stay axis's distance from the plate mid-plane at the tube end
      and t the plate thickness. A 3D test of the built plate is the arbiter. At the defaults
      the seat stay's tang is limited (about 4.32 mm diamond, 5.07 mm Hellenic), the
      chainstay's (7.77) and the blade's (8.89) are not. Where the limit is below 2 mm the
      plate shows through the stay, unwarned (FR-5).
  - The hanger lobe and its eye are on the right plate only (−y, the drive side) **[P]**.
  - One module (`sabcad.dropouts`) defines the shape, as convex pieces, for page 3 and the
    3D model; the same pieces build both, with no `hull()` **[P]**. The chainstay view of page 2
    keeps its 40 mm plate as a symbol for every style (FR-19a) **[U]** but `cut_to_fit`, which has no plate there: a thin axle
    center line crosses the view, with short ticks at ±O.L.D./2, and the O.L.D. dimension measures between the
    ticks **[U]** (ticks 10 mm long, the line 10 mm past each tick **[B]**).
- 3D conventions **[P]**: tubes are cylinders on their center lines; a tapered tube (5.2) is
  a cone from its `taper_od` at its tapered end over its `taper_length`, then a cylinder of
  its `od`, joined, and its bore is the same shape at 2 wall less (a bore running 1 mm past
  each open end). The taper starts where the tube physically ends: a stay or blade stopping
  at its tang tapers from the tang. A taper as long as the tube is a single cone. A tube
  with `taper_od` equal to `od`, or a length of 0, builds as the plain cylinder, so a
  design with every tube straight gives the same STL as before tapers **[P]**. **[U]** Every
  tube end that joins another part is mitered to it: the tube is cut by that part's outer
  solid (the part's own shape on its axis, a cylinder, or the cone and cylinder of a tapered
  receiver, with the end diameters kept past its ends, long enough to clear the joint;
  fork blades are not mitered: they end at the crown's socket floor, below). A flared head tube, say, is cut into by the down tube along
  the cone's surface. Seat tube, down tube and chainstays are cut by the BB shell; top tube
  and down tube by the head tube; the top tube's rear end by the seat tube; seat stay tops
  by the seat tube (diamond) or the top tube (Hellenic). The cut changes no center line or
  derived number. Head tube, steerer and stay ends at the dropouts are not cut (stay ends
  lie on the plate, FR-5). Bores stay open, so a cut tube shows its bore at the joint and
  the receiving tube's wall is not breached. **[U]** Seat stay tops follow `ss_top_style`
  (FR-5a).
  - Capped (the default): the stay is cut by the cap plane, through its top node, square to
    the stay (its end leg at the top node, for a bent stay) at `ss_cap_angle` 0 and tilted
    toward level for a positive angle. Its bore
    stops one wall thickness short of that plane, measured normal to it, so the end that is
    not mitered into the receiving tube is a closed flat cap. A solid stay has no bore to
    stop.
  - Butted: the stay ends square at its top node (to its end leg there, for a bent stay) with
    the bore open, and the cap angle is ignored.
  - The 3D mesh (48 facets round) puts a stay's tip within about 0.35 mm of the exact length
    to tip when its whole end lies inside the tube (measured: 0.07 mm short to 0.32 mm
    past). The PDF's length to tip is exact **[P]**.
  - Stay and blade ends at the dropouts: with a style that has a tang (FR-11), each rear stay and fork blade runs from
    its other node to its tube end, where it ends square with its bore open, over the tang
    **[U]** / **[P]**. With `plate` or `cut_to_fit` it runs to its node, square, as today; and a `cut_to_fit` end has no
    dropout part (no `dropout_<end>_l` or `_r`) **[U]**. Its other end (miter, cap,
    crown) is unchanged, and no center line or number changes **[U]**. For a bent stay or
    blade (5.2) the end features follow the end leg at each end: the tube end at the tang, the
    cap or butt plane, and the half of the tube a miter cuts (the BB shell); a blade's top end is cut by the socket floor plane, square to the steering axis, whatever its end leg **[P]**.
  - A bent tube's body (5.2) is swept along its center line, not a rod along its chord
    **[P]**. The outer surface is a polyhedron of 48-sided rings (the facets of a straight
    tube), each ring square to the center line, its diameter the taper profile's at the
    developed distance there (a tube's taper is measured along the curve); rings go at both
    ends of each leg, wherever the profile bends (a taper's start and end) and at most 3
    degrees of turn apart round each arc, so the chords of an arc lie under 0.06 mm inside
    the true arc for the tightest, largest case. The bore is the same sweep at the profile
    less 2 wall. The sweep runs a little past each end (the same overruns as a straight
    tube) and the end planes above cut it, so each end is a full round square to its end
    leg. The tang always lies on the first straight leg (FR-5 refuses a bend that would put it
    on an arc), so the developed distance to it is the straight distance from the dropout node. Faces are wound outward (the sweep's volume is positive), and a ring does not twist
    along the tube. A bent tube's volume is its shell area times its developed length,
    within 0.5 %. A tube with no bend keeps the cylinder and cone build, so its STL does not
    change, byte for byte. A tube's two sides are built from their own nodes and bends, the
    right the mirror of the left. The page's engine builds the same sweep as the native one
    (volume within 0.5 mm³, bounding box within 0.001 mm).
  - A wrap-around seat stay (FR-5a) is ONE swept tube **[P]**: the same ring sweep along the
    whole wrap, from the left dropout end through the left join, the ring and the right join
    to the right dropout end, hollow, built once (the part is the left stay's, and there is no
    right one). Each end is a dropout end as any stay's: the tube ends square to its end leg at
    its tang, bore open, or at its node with `plate` or `cut_to_fit`; there is no top, so no cap, butt cut or
    miter. Each side tapers from its own dropout end, the profile measured along the developed
    length from the nearer end, so the ring is at the large diameter. The volume is the shell
    area times the developed length less the two tangs (the tapers by their frusta), within
    0.2 %, and the extents are the drawings'. The page's engine builds it with the same
    facets as the native one. A design without a wrap is unchanged, byte for byte.

  The
  BB shell is solid (no wall input); a capped seat stay's cap reach is that of its OD at its top
  end.
  - The crown (FR-10) is flat, with no inputs **[P]**. It is 20 mm along the steering axis, its
    top face at the crown race. In plan (square to the axis) it is a bar with semicircular ends,
    a stadium: the ends are centered on the two blades, `fork_blade_spacing_crown` apart, with
    radius W/2 + 4 mm, W the sockets' width (below). A round boss about the steering
    axis joins the stadium, radius T/2 + 4 mm, T the steerer's OD at its crown end
    (`steerer_od`, or `steerer_taper_od` when it tapers at the crown), so that there are at
    least 4 mm of crown all round the steerer's bore, however wide the steerer is; no design is
    refused for it. A bore of T runs through the crown along the axis. Each blade enters a
    socket: a bore along the blade's end leg at the crown (its chord for a straight blade),
    from the crown's bottom face up to the socket floor, 15 mm above that face along the axis
    (5 mm under the top face), the plane square to the axis. A socket is W wide, W being the
    blade's largest OD inside it: the larger of its ODs at the socket floor and where it leaves
    the crown's bottom face, measured down the blade's end leg (5 mm and 20 mm along the axis,
    each over the cosine of the leg's tilt; above the floor the crown is solid, so the OD there
    does not count, and the profile is linear along a taper). Both blades have the same W. So a
    blade that tapers smaller at the crown still fits, and one that tapers larger at the crown
    gets no wider a socket than it needs. The blade is not mitered
    into the crown: its top end is cut by the socket floor's plane, so its top ring lies in that
    plane. The blades' spacing is refused where the sockets would break into the steerer's bore
    (FR-5). The crown is one solid. Its volume is the plan's area (the stadium and the boss) times
    20, less the bore, and less each socket's section square to the axis times 15 mm, divided by
    the cosine of the angle between the blade's end leg and the axis (a prism between two
    parallel planes), within the mesh. A blade leaning far enough from the axis (more than about
    11 degrees at the default dimensions) lets its socket reach the stadium's side wall at the
    bottom face; the model does not refuse that.
- FR-12. STL written by the command line and by the web page's STL download, then checked:
  file exists, size > 0, valid STL header and triangle count (ASCII or binary). A failed
  check is an error. **[P]**
  - FR-12a, FR-12b. Retired with the desktop app (render-mode detection); the IDs are kept.

### 6.4 Design files and command line

- FR-13. A design is a JSON file: format version (8; a version-4, -5, -6 or -7 file is migrated,
  below; other versions are refused, FR-5;
  version 2 added `cs_inset_bb` with the chainstay spacing at the BB derived; version 3
  replaced `ss_spacing_top` with `ss_overlap` and added `ss_top_style` and `ss_cap_angle`,
  FR-5a). Until the first public release a format bump refuses older files, as there are no
  users; from the first public release every format bump ships a migration in the core, and a
  file that cannot be migrated exactly loads with a warning **[U]**. Version 4 (FR-11)
  adds `rear_dropout` and `front_dropout`; a version-3 file is refused,
  "format_version: expected 4, got 3", and nothing converts it, as allowed before the first
  public release. If that release comes first, the migration adds `plate` at both ends,
  which reproduces version 3 exactly **[P]**. Version 5 adds the 24 taper inputs (5.2). A
  version-4 file is migrated by the core (and so in the browser): for each tube it gains
  `<t>_taper_end` = the end the tube had when format 5 was current (`MIGRATION_FILLS[5]`), `<t>_taper_od` = the file's `<t>_od` as stored, a number or not (a value that is not a number is then reported by the checks, naming `<t>_taper_od` too), and
  `<t>_taper_length` = 0, so it solves, draws and builds as before, and saves as version 5 (then, below, 6).
  **Every migration fills an added input with the value it had when that format was current,
  never with today's default**, so changing a default never reshapes a saved design. The
  fills are one frozen table (`sabcad.params.MIGRATION_FILLS`, keyed by the format that
  added the input), which the core's migrations and the page's upgrade of an old autosave
  both read (the page gets it in `params.json`).
  Version 6 adds the 24 bend inputs (5.2). A
  version-5 file is migrated by the core (and so in the browser): it gains every bend key at
  its format-6 value (offsets 0, so every tube is straight; positions chainstay 150 / 250,
  seat stay 250 / 400, fork blade 60 / 150; planes 0, 0, 90; every radius 150), solves, draws
  and builds as before, and saves as version 6. A version-4 file migrates 4 to 5 to 6, in that order. A version-5 file
  that already carries a bend key, and a version-4 file that carries a taper or a bend key,
  report each as an unknown key.
  Version 7 adds `ss_wrap_radius` (5.2). A version-6 file is migrated by the core (and so in
  the browser): it gains `ss_wrap_radius` = 30, solves, draws and builds as before (the radius
  is used only by a wrap-around top), and saves as version 7; a version-4 or version-5 file
  migrates on through 6 to 7, in order. A version-6 file that already carries
  `ss_wrap_radius`, a version-5 one that carries it or a bend key, and a version-4 one that
  carries a taper, bend or wrap key, report each as an unknown key. A file below version 4 is
  refused, "format_version: expected 8, got 3", and nothing converts it **[P]**.
  Version 8 adds `rear_tire_width` (5.2). A version-7 file is migrated by the core (and so in
  the browser): it gains `rear_tire_width` = 25 (`MIGRATION_FILLS[8]`, whatever the default is
  today), so it solves and builds as before and draws a 25 mm tire besides, and saves as
  version 8; older files migrate on through each version in order. A version-7 file that
  carries `rear_tire_width` reports it as an unknown key, and a version-8 file without it as
  missing **[P]**.
  Its other fields:
  `design_name` (text, FR-15c/FR-20),
  layout, every input in 5.2. Neutral
  key names from 5.2, not BikeCAD's, until the BikeCAD format is examined. **[P]**
  - Number format in `<name>.sabcad.json`: JSON numbers rounded to two decimals (the
    precision of FR-15b). Two designs are equal when every value is equal after that
    rounding; text and choices compare as strings.
  - A design file is named `<name>.sabcad.json`; the extension is a convention. The loader
    checks the content and the format version, never the file name, and a file named
    `.json` loads the same. The format version stays 6. **[P]**
- FR-14. `python -m sabcad design.json` writes the PDF next to the JSON, the cut list
  `<stem>-cutlist.csv` (FR-35) beside it, and the STL
  when the pythonscad module is importable. Exit code non-zero and a message on any error. **[P]** The command line has no
  other command or form: `python -m sabcad DESIGN.json [--no-stl] [--no-cutlist]`;
  `--no-cutlist` skips the CSV, as `--no-stl` skips the STL. The CSV is built in memory with the
  PDF and STL (FR-16) and is written as UTF-8.
- FR-15. Saving and reopening designs: the web page saves and loads a design file (FR-30)
  and the command line reads one (FR-14). Requirements: explicit save, never a silent
  overwrite by our code, and an exact round trip between the page and the JSON. **[U]**
  FR-15b and FR-15c apply; FR-15a, FR-15d, FR-15e and FR-15f belonged to the desktop app
  and are retired (the IDs are kept).
  - FR-15b. Every number input has step 0.01 (two decimals for mm and degrees; this step
    is the precision a design carries), its 5.2 range and a group from FR-1. Number
    inputs show their unit in the label. A parameter may carry a short hint (for
    `cs_inset_bb`: "positive: inside the shell face; negative: overhang"); the web form
    shows it in the input's tooltip **[P]**. Ranges are enforced by FR-5 validation, not
    by the form. `layout` is a choice input with the labels "Diamond" and "Hellenic" (the
    design receives the key `diamond` or `hellenic`). Every choice input shows a label per
    choice, and the design receives the key: `layout` "Diamond", "Hellenic"; `ss_top_style`
    "Capped", "Butted", "Wrap-around"; the dropout styles' labels of 5.2 (FR-11). The labels live beside
    the choices in `sabcad.params`, the one source, and only where choices are shown
    **[P]**. `design_name` is a text input. The web form's Curves group (5.2) is the last
    group and its Tapers group the one before it; both are closed on load (every other group
    is open). The Tapers fields are a grid, one row
    per tube in the order top tube, down tube, seat tube, chainstay, seat stay, fork blade,
    steerer, head tube: the tube's name, then its tapered end (a list), end diameter and taper
    length, under the column headers "Tapered end", "End Ø (mm)" and "Taper length (mm)".
    Each input keeps `id="param-<name>"`, its range tooltip and its accessible name, the
    parameter's full label ("Seat stay end diameter") **[P]**. The Curves fields are a grid
    too, one row per tube and bend point in the order chainstay bend 1, chainstay bend 2, seat
    stay bend 1 ... fork blade bend 2: the row's name ("Chainstay bend 1"), then position,
    offset, plane and radius (four number inputs) under the column headers "Position (mm)",
    "Offset (mm)", "Plane (deg)" and "Radius (mm)". Its inputs keep the same ids, range
    tooltips and full-label accessible names **[P]**.
  - FR-15c. The design name: `<name>` in a file name is `design_name` with every character
    other than letters, digits, `-` and `_` replaced by `_` (`safe_name`); a name that is
    empty or only `_` after this is invalid (FR-5). The web page names its downloads
    `<name>.pdf`, `<name>.stl`, `<name>-cutlist.csv` and `<name>.sabcad.json` (FR-30). The command line names
    its outputs after the design file instead (FR-14): the file name minus
    `.sabcad.json`, else minus `.json`.
- FR-16. All outputs of one run are built in memory first; if any cannot be built (e.g. page
  too large, FR-21) nothing is written — the command line exits 1 when the design itself
  cannot be drawn (e.g. page too large) and 2 when the STL cannot be built or a write fails;
  the web page shows it as a problem with the design in plain words, as the command line
  words it, not as an internal error **[P]**. The command line refuses values with more than
  two decimals, judged from the JSON text (FR-15b). Outputs never silently overwrite: each
  write replaces the previous file of the same name only after the new one passes its
  checks. **[P]**

### 6.5 PDF layout drawing

- FR-17. One PDF file, four pages **[U]** (overview added 2026-12-02 from a builder's print the
  author supplied):
  - Page 1, overview, NOT 1:1: the side elevation of FR-18, with its dimensions and
    angles and the rear tire's two arcs (FR-18a), scaled to fit one landscape A4 page (297 × 210 mm; it prints on Letter with the
    printer's fit-to-page, since it is not to scale anyway) **[P]**. Text is 3 mm tall and
    lines keep the FR-21 weights on the paper **[P]**. The page says "Overview - not to scale
    (1:N)", where N is the scale, rounded up to a whole number so the drawing fits **[P]**.
    It has the title block of FR-20, with a 100 mm scale bar drawn at the overview's scale and
    labeled "100 mm at 1:N" in place of the 1:1 ruler, and the heading in place of the print
    note, inside the title block **[P]**. Labels are laid out for the overview's own text size
    (3 × N mm in model units), not scaled up from the 1:1 layout; label gaps, dimension ticks
    and extension-line gaps grow in proportion to the text size so they read on paper, and the
    dimensions beside the tubes sit at least the tube radius plus the label's depth plus a
    clearance away (never closer than at 1:1), so labels stay clear of the tubes at any N; at
    3.5 mm text all of these equal the 1:1 values **[P]**. The page is always
    297 × 210 mm: a design name too long for its title block slot is shortened with "…" on
    this page only; the 1:1 pages show it in full **[P]**.
  - Page 2: the side elevation (FR-18) with the rear tire's two arcs (FR-19), with the stays
    drawn along themselves beside it, each with the tire's section (FR-19a). Page 3: the rear triangle's details (FR-19): the dropout view, the
    stays' true-length views and the bend table. Each sized to fit its content at exactly 1:1.
    No tiling. **[U]**
  - Page 4: the cut list (FR-35), landscape A4. **[P]**
- FR-18. Page 2, side elevation (1:1): tube center lines, tube outlines at outside diameter
  (a tapered tube's edges follow its profile, a polyline with a bend where the taper ends,
  and a joint is trimmed on the receiving tube's profile edge; see 5.2; a bent tube's center
  line and both edges are its projection, the edges the center line offset by the radius
  there, parallel to the legs and concentric round the arcs, the profile measured along the
  developed length; a projected arc is a sampled polyline, since it is not a circle unless its
  plane faces the view; a dimension's clearance counts how far a bent tube reaches from its
  chord) **[P]**, fork, the fork crown's outline (below), axle position marks (no wheels), and dimensions and angles for: seat and head
  angles, seat tube length, top tube length, head tube length, chainstay length, BB drop,
  fork length and rake, stack, reach, wheelbase. **[U]** (list **[P]**)
  Drawing conventions **[P]**: side view maps model x→x, z→y; one chainstay, seat
  stay and fork blade are drawn in projection; the steering axis is drawn in segments
  (rake foot → crown race → head tube bottom, head tube top → steerer top) so it never
  overprints the head tube center line; STA is measured at the BB and HTA at the rake foot
  point on the axis, both from the rear horizontal; dimensions are placed to clear tubes
  and each other. The fork crown (FR-10) is drawn as a closed outline, a rectangle 20 mm along
  the steering axis down from the crown race and max(W, T) + 8 mm across it (W the sockets'
  width and T the steerer's OD at its crown end: 36.6 mm at the defaults), centered on the
  axis, in the `outline` style (group `OutlineCrown`); it is a
  line like the tubes' outlines, so labels keep their clearances from it and it is never
  broken **[P]**. The dropouts and the stays' and blade's ends **[U]** (a finished bike diagram
  with dropouts does not run its stay outlines to the axle, which is not accurate for length;
  they taper to where they join the dropout) **[P]**: the Side view (page 2, the overview and the Side tab) draws the
  drive-side (right) plate of each dropout, as page 3's dropout view does, as outlines
  (`OutlineDropoutRear`, `OutlineDropoutFront`, in the `outline` style, drawn before the tire):
  the rear's the style's shape with the hanger's eye as a circle when it has one, the front's the
  `vertical` shape, with the constants of FR-11; each hides its lines under the band of the
  stays (the blade) that is nearer the viewer, exactly as FR-19's dropout view does, so the
  rear's lines are page 3's, the same lines in the same place. `plate` draws its 40 x 30 mm
  rectangle centered on the axle, hidden the same way, the bands starting at the node. Every
  stay's and blade's outline ends square at its tang (`dropouts.tube_end`: the dropout node plus
  the tang distance along the end leg) with a closing line across it, as wide as the tube is
  there, its edges tapering into it as the profile says (a bent tube's edges, parallel to its
  legs and concentric round its arcs, as before); for `plate` it ends square at the node, the
  plate's own definition, and the same for `cut_to_fit`, which draws no dropout at all (no
  `OutlineDropoutRear` or `OutlineDropoutFront` group for that end, absent, not empty) **[U]**. A
  wrap-around's two tangs are the same, at each end of the one tube.
  The far ends are as before (the crown's outline is the blade's far end). The center lines
  still run node to node, to the axle, as geometry; the axle marks, every dimension's value and
  the cut list (whose cut length already runs to the tang) are unchanged. The dropouts and the
  shortened outlines are lines like the tubes': labels keep their clearances from them, they
  are never broken, and a dimension line is placed clear of them as of every outline
  **[P]**. A dimension or extension line is broken where it would pass behind another
  label, leaving 1 mm clear around the label; tube outlines and center lines are never broken.
  This holds on every page and on screen **[P]**. A center-to-center dimension's extension
  lines start on the center line; a dimension to a physical point starts at that point as
  drawn. The seat stay's length to tip (FR-5a) starts on the stay's edge on the side of the
  corner that reaches farther, at the tip's place along the axis. That is the corner itself
  unless the tip lies on the miter into the receiving tube, which the true-length view does not
  draw. For a square end it starts on the dimension's side **[P]**.
  A wrap-around seat stay (FR-5a) is drawn as one tube **[P]**: its first half from the axle,
  the stay, the join and half the ring, to the ring's front, where a half circle of the tube's
  radius closes the outline (the tube seen end-on; the other half lies exactly over this
  one). It is nearer the viewer than the seat tube, so the seat tube's outline lines are
  hidden where the wrap covers them; its center line is the projected center line. The stay is
  not trimmed to the seat tube, and no tip is shown. The top tube's dimension clears it.
  Dimension text **[U]** (from the builder drawings the author supplied, 2026-12-02): every
  linear dimension's text runs parallel to its dimension line, centered along it and just
  outside it, turned so it reads left to right or bottom to top (never upside down); a
  vertical dimension has vertical text. Angle labels stay horizontal beside their arcs.
  Placement **[P]**: the text sits on the side of the line its top faces ("above" the line as
  read), as on the sample drawings; a label longer than its dimension's span moves to the
  outer side (away from the part it measures), still centered; one already on the outer
  side stays. The chainstay dimension sits at least 40 mm below the stay, further when its
  label would otherwise cross the BB-drop extension line. Stacked parallel dimensions (the seat stay's center-to-center length and its TIP length) are
  24 mm apart, so their enlarged on-screen labels (FR-28) do not overlap at the whole-drawing
  view (Reset view) in a 1280 × 720 window: 22 mm is the smallest that clears every tested
  case, plus 2 mm of margin **[U]**.
  This applies to every page and to the on-screen drawings (FR-28).
  In a stay's along view (FR-19a) and true-length views (a straight stay's, a bent or wrapped
  stay's developed strip and their bend-plane and wrap views) every label's box keeps clear of every line and arc of
  its view, its own dimension's lines and extension lines included, by at least 4 screen px at
  the whole-drawing view (Reset view) of a 1280 × 720 window (the browser's glyphs may differ
  from the core's estimate), and by at least 0.5 mm on paper
  **[P]**. For that: the label's gap from its dimension line is 8 mm (not 3 mm); the stacked
  offset and position dimensions of a bend-plane view are 40 mm apart, and the extension lines of
  its offset dimensions are broken around each offset label as enlarged on screen; a dimension
  whose label would grow toward the stay (below a falling stay) is 30 mm from its outline;
  the seat stay's two lengths are 30 mm apart (not 24 mm); a strip's dimensions and its cap
  angle are above it, the cap angle's label on its left, just above the strip; a tilted stay's
  cap angle label 30 mm under its lines; the angle to horizontal's
  label below a rising stay is 30 mm from its ray. The 30 mm is the 9 px label's height at the
  smallest scale of those views (0.49 px per mm: 18.4 mm), its baseline's rise above the line
  (6.9 mm) and 2 px (4.1 mm).
  Label text **[U]**: a length is its value to 0.1 followed by "mm" with no space (e.g.
  "550.0mm"), with no name wherever the dimension's position says what it is: tube lengths
  (seat, top, head tube, chainstay, fork), the along views' spacings, the true-length stays,
  rake and BB drop. A short prefix only where a bare number would be ambiguous **[U]**:
  "Stack 549.9mm", "Reach 390.8mm", "WB 1008.1mm" and "O.L.D. 135.0mm", and on page 3 the
  seat stay's length to its tip, "TIP 488.3mm", stacked beside its center-to-center length.
  A prefix has no descenders, so a label enlarged on screen about its anchor (FR-28) grows away
  from its line, or, for a label set in line with its dimension line beyond one end (FR-19a), along
  the line away from that end **[P]**. Angles are the value
  with "°" (e.g. "73.0°"). An angle label is anchored at its box's edge facing the arc (its
  end if it lies left of the arc, its start if right, its middle if straight above or below),
  on its baseline, so that the screen's enlargement (FR-28) grows away from the arc and never
  touches it when the label lies above the arc (its mid angle between 0 and 180 degrees), as
  every angle of the drawings does (a label below its arc would grow up toward it); the box,
  so the PDF's position, is unchanged **[P]**. The title
  block lists the derived numbers; 3D stay and blade lengths are labeled "Chainstay tube,
  true 3D", "Seat stay tube, true 3D", "Fork blade tube, true 3D" so they cannot be
  confused with the mid-plane CS and Fork dimensions on the drawing.
- FR-18a. The rear tire in the side view (the overview, page 2 and the Side tab) **[P]**: the
  tire is a torus about the rear axle (axis along y), tube radius w/2, its center circle of
  radius R - w/2 in the center plane, R = `rear_wheel_radius`, w = `rear_tire_width`. The side
  view draws its two circles, radius R and R - w, as two `ref` arcs about the rear axle, only in
  the sector ahead of the axle between the chainstay's chord direction (axle to its BB end node)
  and the seat stay's (axle to its top end node), the sector that holds the seat tube and the BB;
  nothing is drawn outside the rear triangle's sector. The overview (FR-17) draws the same arcs at 1:N and breaks them behind its labels at the size it lays them out for (3 x N mm), with no screen enlargement. Like a dimension line, an arc is broken where it would pass behind a dimension's label, leaving the label's box BREAK_CLEAR clear (FR-18), and on the Side tab the label is taken as the screen enlarges it (FR-28): 9 px tall at the tab's own whole-drawing scale (its box and screen margin fitted into the drawing pane; `sabcad.drawing.compose.tab_views` lays the tab out without the arcs, which lie inside the rear triangle and so change neither its box nor its margin, finds that scale, and breaks the arcs against every label of the tab at max(its size, 9 px / scale)). Page 2 and the overview take the labels as printed, so their gaps are the label's box plus BREAK_CLEAR. At the Side tab's whole-drawing view no label is nearer than 2 screen px to a line of the tire, the arcs and the along views' section circles alike, for tall designs too (a 600 mm fork on a 300 mm head tube scales the tab to 0.30 px/mm) **[P]**; the arcs are added after the dimensions are placed, so they move none of them. A tire wider than
  the wheel radius has no inner arc. The tire is never dimensioned, has no dashed outline or
  legend, is not in the STL or the 3D view, and never refuses or warns.
- FR-19. Page 3, rear triangle details (1:1): the dropout side view, a true-length view of one
  chainstay and one seat stay, each in its own plane, with true length and angles dimensioned,
  and the bend table. The stays' spacings, the O.L.D. and the BB shell are in the along views
  of page 2 (FR-19a); there is no top-down plan. **[U]**
  Tube outlines in the true-length views and the dropout side view's stubs follow
  the tapered profile (FR-21); in the true-length seat stay the cap is drawn at the top end's
  diameter. In the dropout side view a stay hides the plate's outline under its profile
  band, which is concave for a flared stay, so it hides in two convex parts **[P]**. The true-length views' stays begin square at their tangs
  (at the node for `plate` and `cut_to_fit`), as in every drawing (FR-18) **[P]**.
  The dropout side view **[U]** / **[P]**:
  - The first view on page 3, left of the true-length views: the drive-side rear dropout at 1:1,
    in true shape. Model (x, z) maps to drawing (x, y) as on page 2: front to the right, seen
    from the drive side **[U]**.
  - It draws the right plate's outline (material, slot and the hanger eye's hole), the axle
    mark, each stay's projected center line from the axle to 80 mm out **[P]**, and each
    stay's edges from its tube end (square) to that reach (open). The plate's outline is
    hidden inside a stay's band, as the stay is nearer the viewer. `plate` shows its
    rectangle, with the stays from the node **[U]**; `cut_to_fit` shows no outline (no
    `OutlineDropoutSide` group), with the stays from the node **[U]**.
  - One dimension, θ: the angle between the chainstay and seat stay center lines at the axle,
    in the side plane, its arc at about 60 mm **[P]**, its label horizontal with no prefix
    ("65.9°" at the defaults, "58.3°" Hellenic). It is the angle a builder matches when
    choosing a real dropout. No constant of FR-11 is dimensioned **[U]**.
  - The true-length views draw their stay from its tang (the node for `plate` and `cut_to_fit`) with a closing
    line across, the center line, the axle mark, the dimensions and the length of the stay
    unchanged: the length is center to center, to the node. A bent stay's developed strip begins
    at its tang too; a wrap-around's, from one dropout to the other, ends at the other's tang as
    well. The bend-plane views below it begin at the tang too (their dimensions still measure from
    the node); the wrap's join and ring views show an arc of the tube, not an end **[P]**.
  - The page grows by the view and its gap. The title block is unchanged on every page,
    with no style line, so pages 1 and 2 do not change with the style; the wider block may
    wrap a warning onto fewer rows on page 3 **[U]**.
  - The front dropout is drawn in the side view (FR-18); this page details the rear **[U]**.
  - The Chainstays tab (FR-28) shows the view first, with the PDF's items **[P]**.
  A bent stay (curves, 5.2) changes pages 2 and 3 so **[P]**: the along views (FR-19a) draw each
  stay's projected center line and edges; on page 3 the dropout view's stub follows the end leg and then the bend, its
  band for hiding the plate's lines made of convex pieces along it, and the stay angle is
  between the end legs; the stay's true-length view is its developed strip (the stay
  straightened, a tick at the start and end of each arc, the developed length, and for the seat
  stay the length to tip and cap angle, all above the strip, so that a label enlarged on
  screen (FR-28) grows away from the strip and its ticks; FR-18 gives the clearances)
  with a bend-plane view below it for each plane its
  bends are in (x along the chord from the dropout node, y across it; each bend's position and
  offset dimensioned, and its radius and turn stated in one label beside the bend point, on
  the side away from the chord: "R<ρ>mm, turn <θ>°", or "R<ρ>mm, straight on" for a bend
  with no arc; one label for each bend, never a stacked list, so that no two labels collide
  once enlarged on screen (FR-28)); a stay that does not bend keeps its view
  exactly. A bend table is added, a row for each bend point of each bent chainstay, seat stay
  and fork blade: tube, point, position (mm along the chord), arc start and end (mm along
  the tube from the dropout node), offset, plane, radius, turn, and the tube's developed and
  chord lengths. The chord lengths are shown there and not in the title block (FR-21), whose
  tube lengths are the developed lengths. A design with no bends has no table.
  A wrap-around seat stay (FR-5a) changes pages 2 and 3 so **[P]**:
  - the seat stay view of page 2 (FR-19a) draws the whole wrap tube as one center line and
    outline, from one dropout end to the other, ring included, and the dropout view's stub
    follows its first half;
  - the stay's true-length view is the developed strip of the whole tube (its developed
    length, "Seat stay tube, true 3D", dimensioned once; a tick at the start and end of each
    arc: the join, the ring and the other join, and any seat stay bend; the profile of a
    taper at both ends), with no angle to horizontal, no length to tip and no cap angle;
  - below the strip, a view for each plane the seat stay's bends are in, as above, along the
    chord to the join's corner V, and then the wrap's own views, each true shape in the plane
    of its arc and stating its radius and turn ("Join: R<ρ>mm, turn <θ>°", "Ring: R<s/2>mm,
    turn 180.0°"): the join (x along the stay's last leg, y toward the ring, with the leg, the
    arc and the ring's tangent going on) and the ring (looking down the seat tube, front to
    the right, the rider's left up, its diameter, the stays' spacing at the top,
    dimensioned);
  - the bend table lists, after any seat stay bends, "Join 1", "Ring" and "Join 2" (the join,
    the ring, the other join): their arc start and end (mm along the whole tube from the left
    dropout node), radius (ρ, s/2, ρ) and turn (θ, 180, θ), and the tube's developed length;
    position, offset, plane and chord are "-", as the chord of every row of that tube;
  - the strip (and the table, on the page) go in a second row under the other views, since
    the whole wrap is a meter or more long; the Seat stays tab does the same. No other design's
    layout changes.
- FR-19a. The stays along themselves: each stay pair drawn square onto its own plane, beside the
  side view, so that the stays' lengths and spacings are true. **[P]**
  - **Plane.** A pair mirrors itself across the center plane, so its two chords are coplanar.
    The plane holds the pair's side-view stay line (the dropout node to the far node) and the y
    axis. The far node is `ss_top_l` / `ss_top_r` for the seat stays, `cs_bb_l` / `cs_bb_r` for
    the chainstays; for a wrap-around seat stay (FR-5a) it is the join's corner V
    (`sabcad.wrap`) and its mirror.
  - **Projection.** With A the left dropout node and d = (dx, 0, dz) the unit side-view
    direction of the stay line (to V for a wrap-around), a model point P is drawn at
    `A_side + ((P - A) . d) d2 + (D + (Y0 - P_y)) n`: its distance along the stay line is
    `(P - A) . d`, its distance across is P_y, at true scale. d2 = (dx, dz) is d in the side
    view, n the unit normal to it on the view's side, Y0 the left dropout node's y, and D the
    offset below. The view's axis is parallel to the side-view stay line, and a stay's chord,
    its length and the spacings between the stays at each end are drawn true.
  - **Orientation.** The seat stay view is above and behind the side view's seat stay line
    (n up and back, away from the rear wheel); the chainstay view is below the chainstay line
    (n down). The rider's left stay (+y) is drawn nearer the side view (first-angle
    projection).
  - **Content.** Both stays' center lines and edges at the outside diameter, following the taper
    profile (FR-21). A bent stay is its projection: its center line and edges as the curve
    seen in the plane. A wrap-around seat stay is drawn whole, ring included. Each stay's outline ends
    square at its tang, or at the node for `plate` and `cut_to_fit`, with a closing line across (FR-18); a
    wrap-around's, from one dropout to the other, ends at both. There is no seat tube, top tube
    or cap detail. The chainstay view also draws
    the BB shell (a rectangle, `bb_shell_width` along y by `bb_shell_od` across the stays) and
    the two dropout plates (a 40 mm symbol, its thickness `dropout_thickness`, centered at the
    plate's mid-plane; not for `cut_to_fit`, which has a thin axle center line through the
    axle node, with a tick square to it at y = ±`rear_old`/2, each 10 mm long, the line
    10 mm past each tick **[B]**, and the O.L.D. dimension and the dropout spacing's
    extension lines start behind the ticks and the node by half a tick, not half a plate
    **[B]**), and no seat stay; the seat stay view draws the seat stays only.
  - **Dimensions.** On the far side of the stays from the side view, so that they never reach
    toward it **[P]**:
    - the length, from the dropout node to the far node (V for a wrap-around), along the far
      stay's chord, at least 30 mm (`ALONG_STEP`, no less than the stacked rows' step of FR-18)
      beyond everything the view draws;
    - the spacing at the dropouts and the spacing at the far end, each square to the view's axis
      and between the two stays' nodes, behind the dropouts and beyond the far end; the chainstay
      view stacks the "O.L.D." dimension with the dropout spacing, the smaller span nearer;
    - a station for each bend point with offset other than 0: from the dropout node along the
      chord to the chord's point at the bend's `pos`, with `pos` as its value, stacked
      `ALONG_STEP` apart beyond the far stay, the shorter nearer, the length outermost;
    - on the screen tabs (FR-28) a row whose label, at the size the tab shows it, would come
      within 2 screen px of an earlier row's label moves out in whole `ALONG_STEP` steps, and the
      rows after it start from its level; two labels closer than 2 screen px count as touching
      **[U]**; on the screen tabs a row whose in-line label, centered at the size the tab shows it,
      would come within 2 screen px of another row's line also moves out in whole `ALONG_STEP` steps
      **[U]**, and keeps its place if no step clears it. Page 2 and the PDF lay the rows out at `ALONG_LABEL_SIZE` (9 px at 0.55 px/mm, about 16.4 mm),
      where rows `ALONG_STEP` (30 mm) apart always clear, so no row moves there; where the labels
      already clear each other, nothing moves.
    The values come from the frame (node distances, the bend inputs, `rear_old`), never from
    the drawing. Label text: a straight stay's length is bare, "487.5mm"; a bent stay's reads
    "Chord 480.2mm", since the title block's tube length is the developed length; spacings and
    stations are bare, the O.L.D. "O.L.D. 135.0mm". The length's and the stations' labels stand
    in line with their dimension line, before its dropout end, and the far spacing's past its
    far end, so that a label enlarged on screen (FR-28) grows away from the line and no extension
    line crosses it; an in-line label's middle is on its line, at `ALONG_LABEL_SIZE` on page 2 and the PDF and, on
    the screen tabs, at the size the tab shows it (within 0.1 px); the other labels are beside their lines, 8 mm clear; the screen tabs hold 60 mm between their
    views.
  - **Where.** Both views are on page 2, drawn with the side view (FR-17). On screen (FR-28) the
    Side tab holds the seat stay view with the side view, and the Chainstays tab holds the
    chainstay view with the dropout view and the chainstays' true-length view.
  - **Tire section.** Each along view's plane holds the rear axle line and d, and meets the
    tire's torus in two circles of radius w/2 whose centers are R - w/2 either side of the axle
    along d, in the center plane (y = 0). The one ahead of the axle, towards the stays' far end,
    is drawn, as one `ref` circle at the mapped center with radius w/2 (the map is a rigid
    motion of the plane, so the circle is exact); the one behind meets no stay. It is a view
    item, so the offset below keeps it 30 mm from the side view, but it is added after the
    dimensions are placed and moves none of them.
  - **Offset.** D is the smallest offset that keeps every item of the view, its dimensions and
    their labels included, at least 30 mm from every item of the side view (segment to segment;
    texts as their boxes), found exactly: each pair of segments forbids one interval of D, and
    D is the first value at or beyond 0 outside their union.
- FR-20. Every 1:1 page (pages 2 and 3; the overview per FR-17, the cut list per FR-35) carries a 100 mm scale-check ruler, the note "Print at 100 % / actual
  size", and a title block: design name, date, layout, the product name and tool version, and the derived numbers. **[P]**
  The title block's fourth line reads `Sketch-A-Bike CAD <version>` (for example
  `Sketch-A-Bike CAD 0.1.0`) on every page, on one row; the block has the same number of rows
  and the same height as before. The PDF document info carries `Sketch-A-Bike CAD` as Creator
  and Producer. **[P]**
  There is no note row unless a dropout style is `cut_to_fit` (FR-11), when pages 2 and 3, and
  only they, carry a note row for each such end under the warnings, plain text wrapped like a
  warning, the rear's first **[P]**: for the rear "Stays are drawn center to center to the axle;
  cut them to fit the dropout.", for the front "Fork blades are drawn to the axle; cut them to
  fit the dropout." The title block gets the rows only then (`sabcad.dropouts.cut_notes`), so
  every other design's pages are as they were. **[P]**
- FR-21. Page layout is deterministic **[P]**:
  - tube outlines on every page follow each tube's taper (5.2): each edge is a polyline through the profile's bends (none where the diameter is constant, and no zero-length segment when the taper ends at the tube's end or its end diameter equals its diameter) **[P]**;
  - margin 15 mm on all sides; title block band 50 mm high along the bottom, full width; its frame is 45 mm high, leaving the band's top 5 mm empty so drawings never touch the frame **[P]**. 50 mm is the minimum: the band grows by one row for each extra number row (the number columns grow downward, never adding a column) for each warning row (FR-5), and on page 1 (fixed A4) the drawing area shrinks to match, which can change the overview scale **[U]**. With the PRD defaults page 1 is at 1:8 (derived) **[P]**; the page widens if a narrow drawing would leave the title block too little room **[P]**;
  - page width and height = content bounding box + margins + title block, rounded up to whole mm;
  - maximum 5000 mm per side; larger is an error;
  - line weights: outlines 0.35 mm, center lines 0.25 mm dash-dot, dimensions 0.18 mm, and the rear tire's reference lines (style `ref`) 0.18 mm continuous;
  - text: Helvetica (a standard PDF font), 3.5 mm; encoded as WinAnsi (Windows-1252), so
    every character of that set prints (including "…", "–", "’", "€" and "°"); any other
    character prints as "?" **[P]**.
  A bent tube's chord length (`chord_length:*`) is not a title block number; the bend table of page 3 lists it (FR-19) **[P]**.

- FR-22. Scale accuracy: in the PDF's own coordinates, every drawn length equals its model
  length within 0.01 mm (1 mm = 72/25.4 pt). **[P]**
- FR-23. Written by our own dependency-free PDF writer; PythonSCAD's PDF export is not used. **[U]**
- FR-35. Page 4, the cut list **[P]**: landscape A4 (297 × 210 mm), with page 1's title block
  (without the scale section: no ruler, no scale bar), the table above it, and under the table the
  note "Lengths along the tube's center line; no cutting allowance. Long point: the farthest
  point of a mitered end." All its text is 3 mm, the title block's size on that page; it is never
  smaller, and a cell too long for its column wraps at its spaces within the cell. The table
  has one row for each of the seat tube, top tube, down tube, head tube, chainstay (Qty 2),
  seat stay (Qty 2), fork blade (Qty 2) and steerer, the left and right sharing a row (a
  wrap-around seat stay, FR-5a, is one tube: ONE row "Seat stay wrap", Qty 1, in place of the
  seat stays' row, its C-C the whole wrap's developed length, its cut length that less a tang
  at each end, End A and End B both `square at tang` (`square` with `plate` or `cut_to_fit`), no twist, and
  its Bends the join, the ring and the other join, after any seat stay bend, as the bend
  table's; a taper reads `<end> over <length> mm (both ends)`), and these
  columns, in order:
  - Tube; Qty; Size, `Ø<od>×<wall>`, or `Ø<od>→<taper od>×<wall>` for a tapered tube (the PDF's
    font has no arrow, so it draws "->" there); Taper, `<end> over <length> mm` or `—`;
  - C-C (mm), the center-to-center length (developed for a bent tube); Cut length (mm), the
    distance between the two ends' long points along the center line (developed for a bent tube);
  - End A, the end nearer the BB or the dropout, and End B: `miter <angle>° to Ø<receiver od>`,
    `cap <angle>°`, `square at tang` or `square`;
  - Twist (deg), the angle about the tube's axis between its two miters, for a tube mitered at
    both ends (it is 0 or 180 when both miters lie in one plane, and not limited to those: a
    down tube's is 90), else `—`; Bends, `start–end; start–end`, the arcs' developed mm from the
    dropout end, or `—`.
  The long point of a mitered end is the point of the cut nearest the node along the tube's end
  leg, the deepest material: the smallest distance from the node to where the tube's outer
  surface meets the receiver's. For a cap it is the cap plane's farthest point, for a tang end
  the tube's physical end, and for a free end the tube's end. A miter that is undefined,
  because the tube lies within 1 degree of parallel to its receiver, reads `miter undefined
  (nearly parallel to Ø<od>)`, its row's Cut length and Twist are `—`, and the PDF is made all
  the same. Numbers have one decimal. Pages 1 to 3 are unchanged by the cut list.
  The cut list is also an output of its own, a CSV (UTF-8, `,` separated, `\n` line ends,
  fields quoted only when they need it) with the same rows and cells as the table, and a header
  line of the column names above; the table's "->" is the CSV's "→". The command line writes it
  as `<stem>-cutlist.csv` (FR-14) and the web page downloads it as
  `<safe_name(design_name)>-cutlist.csv` (FR-30) **[P]**.

### 6.6 Documentation **[U]**

- FR-24. The README is a user guide that stands alone. It covers, in this order:
  - what the tool is, and what it does and does not do (for miter templates it links the
    generator named in section 2). It leads with a link to the live site,
    https://cad.sketchabike.com, then points to running the page from source or hosting it
    yourself, and to the command line. It never links a site that is not up;
  - web screenshots (FR-25);
  - use in the browser: the inputs, the warnings, saving and loading designs, and the PDF and
    STL downloads;
  - printing at 1:1;
  - a pointer to the parameters (5.2);
  - the command line as a secondary path: requirements, installation and use (the PythonSCAD
    pip module is needed only for the STL);
  - development: running the tests, the engine's provenance, and how to build and serve the
    web version yourself (6.7);
  - limits and plans (FR-11: the dropouts are simple, visualization-grade shapes
    from guessed constants, not a specification; more styles come later);
  - the license.

  Every command it documents has been run.
- FR-25. The README shows what the tool produces:
  - web page screenshots in `docs/img/`: the editor with the side view, the Chainstays tab, the Seat stays tab with a
    warning, the 3D tab, and page 1 of a downloaded PDF. They are taken at a fixed viewport by
    `tools/readme_shots.py`, from the deployed page or a local build of the same files (the
    production CSP refuses the script's page checks), with the beta banner (FR-33) closed
    **[U]**;
  - the example layout sheet: page images (1 to 4, page 4 the cut list) of the default diamond, with the default tapered
    stays (5.2), 1600 px wide, made from the PDF with `pdftoppm`.

  Under `docs/example/` it links the example PDFs, their cut list CSVs (FR-35) and the design files they were made
  from (named `*.sabcad.json`): the defaults, design names "Example diamond" and "Example
  Hellenic", in the current format. They are regenerated whenever the drawing or the defaults
  change (with the tapered default stays, 5.2, since the version-5 format), and a test
  checks that each example design file loads and passes validation, and a test keeps the
  examples current: the committed PDF's page count and text (not the date) and the committed CSV
  equal what the command line makes from the design now. A test checks that the
  screenshots exist; their pixels are not compared.

### 6.7 Web version

A page that runs the unchanged Python core in the browser, so a builder can try Sketch-A-Bike CAD
from a link with nothing to install.

- FR-26. Purpose and engine **[U]** / **[P]**:
  - A builder enters the dimensions of 5.2, watches the drawing and the frame
    numbers as they type, and downloads the 1:1 PDF layout sheet, the STL or the design
    file. No Python is shown and no code is edited.
  - The page runs the unchanged core (`sabcad`, `sabcad_3d`) in the upstream PythonSCAD
    WebAssembly engine (CPython 3.14, Manifold backend) in a Web Worker, called only through
    the engine's embedding API. No trust or authorization prompt ever appears.
  - Geometry, validation and drawing are not re-implemented in JavaScript.
  - The page never loads the engine, or anything else, from a third-party host at run time.
  - The only Python the page calls is a bridge package, `sabcad_web`, whose functions are
    plain Python and testable natively. Calls pass JSON in and out.
- FR-27. Inputs **[P]**: the form is generated from `sabcad.params.PARAMS` (one source). It
  has every input of 5.2, in the same groups, with the same labels, units, ranges
  and 0.01 step, and shows two decimals. A choice shows its label (FR-15b; the dropout
  styles' labels, FR-11) **[P]**. Each change triggers an update, debounced so typing
  does not stutter. Range and two-decimal faults are reported by the core's validation, with
  the core's messages; the page does not re-implement them.
- FR-28. Live drawing and numbers **[P]**:
  - Four tabs, in order: Side, Chainstays, Seat stays, 3D. Each drawing tab shows whole views,
    rendered to SVG (in mm) by `sabcad/drawing/svg.py` from the same `View` items as pages 2 and
    3 of the PDF (`sabcad.drawing.compose`); the tabs no longer copy a page each. Title blocks
    and the bend table of FR-19 are left out. **[U]**

    | Tab | Shows |
    |---|---|
    | Side | The side view with the tire's two arcs (FR-19) and the seat stay view with the tire's section (FR-19a), laid out as on page 2 |
    | Chainstays | The dropout view, the chainstay view with the tire's section (FR-19a) and the chainstays' true-length view, left to right, 60 mm apart |
    | Seat stays | The seat stays' true-length view: strip, bend-plane views and wrap views; the wrap's second row below it |

    Each opens by a click or the arrow keys; "Reset view" restores the open tab's whole view. The views zoom and pan; the
    tab bar's hint reads "Wheel or pinch to zoom, drag to pan". One "Reset view" button
    beside it, titled "Show the whole drawing", restores the open tab's whole-drawing
    view, or on the 3D tab the model framed as it first appeared. Its label stays on one
    line; the hint wraps instead. It is not called "Fit": in
    bike CAD that means rider fit. **[U]**
    On screen, lines keep the PDF's relative weights at a fixed screen width (4 px per mm of
    the PDF line width, dashes scaled alike), so they stay visible at any zoom; the SVG
    itself keeps the PDF's mm widths. **[P]**
  - On screen, every drawing label is shown at least 9 px tall, so the dimensions read at
    the whole-drawing view; once zoomed in far enough that the label's true size (3.5 mm,
    FR-21) is larger, it is shown at that size. Each label is scaled about its own anchor
    point. The PDF and the SVG text sizes are unchanged. **[U]**
    The on-screen margin around each tab's drawing is computed from its labels
    (`sabcad.drawing.compose.screen_margin`): at least 25 mm, and the smallest that holds every
    label enlarged to 9 px about its own anchor at the whole-drawing view of a drawing pane of
    854 × 410 px (a 1280 × 720 window gives 411.6 in Chromium, 410.4 in Firefox). The scale depends on the margin, so it
    is found by iteration. A larger window gives a larger scale and so smaller labels in mm,
    which still fit; in smaller windows labels may be clipped until zoomed in. The PDF margins
    are unchanged. The drawing pane's size does not depend on what shows below it (the note,
    warnings, problems, the internal-error box or the numbers): its height follows the window
    alone, and the drawing column scrolls to show them, the warnings right under the drawing
    (after the note) and the numbers after them. **[P]** On each drawing tab, at that size, no two labels overlap, every label is
    inside the view's box, and every label of a stay's views is at least 2 px from every line of its
    view. **[P]** The along views' station and length rows stagger to that end (FR-19a): the tab's
    scale depends on the rows, and the labels' size on the scale, so the Side and Chainstays tabs
    are laid out again at each new label size until the labels are laid out within 0.02 px of
    the size the screen shows them at, at most 6 passes **[U]**; a tab that has not settled by
    then, or repeats a laying, shows the laying whose labels were laid out no smaller than shown
    (its in-line labels then may sit a little off center), else the last: never an error on
    screen **[U]**. The tire arcs are broken at the
    scale of the tab as finally laid out.
    An angle label is anchored at its box's edge facing the arc (FR-18), so at the whole-drawing
    view a label above its arc (as every angle label is) grows away from it and is at least 2 px
    from every line outside its own dimension, for seat and head angles of 60 to 85 degrees too
    **[P]**; the rear stay angle's label, on the Chainstays tab, never touches its arc, and on
    page 3 lies beside it **[P]**.
    Every label is to be at least 2 screen px from every line of its tab, its own dimension line or arc included, and no line is to cross a label **[U]**. On the Side tab a label that is not clear of another line slides along its own dimension line to the nearest clear place; if none is clear it goes just past an end of its line, outside, its near edge a label gap (scaled with the shown size) beyond the end's tick, with the line extended under it, trying the end away from the frame's center first; an end is used only if the line extended under the label is at least 2 px from every other line of the tab, crossing none **[U]**; if neither is clear the whole dimension steps away from the frame, 2 px at a time (at most 40 steps), its extension lines lengthened, and the same places are tried again until one is clear **[U]**. Labels are at least one label height (their shown size) from each other **[U]**. A stepped dimension's label may also sit on the far side of its line, away from the frame, but never on the frame's side if it was not there **[U]**; the lines a dimension gains by stepping out keep 2 px from every other label **[P]**. Only labels that are not clear move **[U]**. If no place is clear, the label keeps its place **[P]**; on frames whose tubes are over about 1.5 m the BB drop label does, crossed by a line of the seat stay view drawn on the Side tab, and on frames whose tubes are over about 1.7 m the wheelbase label does, closer than 2 px to the Stack line: a known limit **[U]**. These placements are made for the tab's scale (`sabcad.drawing.clearance.clear_labels`, from `compose.tab_views`) and are not used on the printed pages, where no label is crossed **[P]**. A label on the tab is first moved away from its own line or arc until its shown box is 2 px from it, never toward it **[P]**. The tire's arcs are not an obstacle to a label: they are broken behind it (FR-18a) **[P]**.
  - The newest values always win: every request carries an increasing id, and a reply older
    than the last one applied for its kind, or one the worker marks superseded, is dropped,
    so a stale drawing, number list or file never replaces a newer one. **[P]**
  - The frame numbers (FR-6) are the labels and values of `sabcad.numbers.numbers_text`,
    in its order, under the drawing.
  - While the input is invalid, the last valid drawing stays, grayed, and the problems show
    in red above the numbers, with the core's text.
- FR-29. 3D tab **[P]**: shows the solid STL (three.js, vendored at a pinned version, with
  orbit controls and a spinner while it renders). It is re-rendered shortly after typing
  stops, only while the 3D tab is open or an STL download is pending.
  - Before asking for any STL, the 3D tab checks that the browser provides WebGL 2. If not,
    the 3D pane shows one plain line, "The 3D view needs WebGL 2, which this browser does
    not provide. The drawings and downloads still work.", asks for no STL for the view,
    and remembers the result for the page's life. "Internal error" stays for STL
    tracebacks and unreadable STLs. **[P]**
  - A lost WebGL context is redrawn when the browser restores it. **[P]**
- FR-30. Downloads, Load and Save **[U]** / **[P]**:
  - Downloads are named by the FR-15c rule: `<safe_name(design_name)>.pdf`,
    `<safe_name(design_name)>.stl`, `<safe_name(design_name)>-cutlist.csv` and
    `<safe_name(design_name)>.sabcad.json`.
  - PDF is byte-identical to the command line's for the same values and date. This holds because the
    PDF writer is deterministic (FR-23: no creation dates or IDs), so the same values and
    the same date string give the same bytes. The page passes the browser's local date as
    `YYYY-MM-DD`.
  - Cut list is the CSV of FR-35, byte-identical to the command line's for the same values
    (UTF-8). Its "Cut list" button sits after STL in the top bar, which stays on one line at
    1280 px and wraps its buttons onto two rows at 390 px (the existing wrap, FR-33), never overflowing.
  - STL passes `check_stl` and is geometrically equal to the command line's (volume within 0.5 mm³,
    bounding box within 0.001 mm); the triangulation may differ.
  - Save writes the design JSON, byte-identical to the command line's, because both use
    `design_io.to_json` (FR-13).
  - Load reads a design JSON written by Save or the command line, with the checks of
    FR-15b and FR-16, including the two-decimal rule taken from the JSON text. On failure the
    problems are shown and the form is unchanged. Only design files load.
  - Every download button (PDF, STL, Cut list and Save JSON) is disabled while the input is invalid or the engine is not ready.
    Load JSON is enabled whenever the engine is ready, valid form or not.
  - Each download acts on the bridge's reply for the current values, not on the button's
    state: if the bridge returns problems, they are shown and nothing downloads. Files are
    saved as `application/octet-stream`, so no browser opens them in a viewer. While a file
    is being made its button shows busy, and a second click is ignored.
  - One STL is kept, with the update it was made for; the STL download reuses it only when
    that update is the current form's, otherwise a new STL is made first.
  - Messages about files **[P]**:
    - A refused load or download shows in its own red box above the frame's problems:
      "Could not load <file name>:" or "Could not make the PDF:" / "the STL:" / "the cut list:" / "the design
      file:", then one "- <problem>" line per problem.
    - A traceback, a malformed reply or a page error during a load or download shows in the
      "Internal error" box, with the cause under Details.
    - Neither changes the frame's state: validity, graying, buttons and the frame's own
      problems stay as they were. Both clear at the next load or download, and on any change
      to the form.
    - An update's internal error still grays the frame and disables the downloads until the
      next good update.
    - If the engine stops during a file request, the engine's "stopped unexpectedly" view
      with Retry is the message, and the button returns to idle.
  - Design warnings (FR-5) **[P]**:
    - The bridge's update reply carries `warnings` (message strings; empty without a frame).
    - The page shows them in an amber note under the drawing (`role="status"`), one
      `Warning: <message>` line each.
    - The drawings and downloads stay live.
    - The note clears on the next reply without warnings, and on an internal error.
    - A reply carrying both problems and warnings breaks the contract and shows as an
      internal error.
    - So does a failed update reply (`ok: false`) that is anything but exactly
      `{id, ok, error}`.
    - An input's tooltip shows its range, then its hint (FR-15b) on its own line.
- FR-31. Autosave **[P]**:
  - After every change the form's values are kept in the browser's `localStorage` under the
    key `sabcad.values`, valid or not. Nothing is sent to a server.
  - They are put back at page load, before the engine is ready, if their keys match the
    inputs and each value has the right type (number, text, or one of the choices). That is
    a format check, not validation: problems, if any, show once the engine is ready. Values
    that fail the format check are dropped, with a note, and the defaults are used.
  - Values autosaved by an older format are upgraded on restore, the same way as a design
    file of that format (FR-13), through a chain of upgrades, each taking exactly the inputs
    of its format. Format 4 (every input but the Tapers and Curves groups') gets the tapers
    (each tube straight, its end diameter its stored outside diameter), then the curves.
    Format 5 (every input but the Curves group's) gets the curves: every bend input at its
    format-6 value, offsets 0, so every tube is straight. Format 6 (every input but
    `ss_wrap_radius`) gets `ss_wrap_radius` = 30. Format 7 (every input but `rear_tire_width`)
    gets `rear_tire_width` = 25. The key names come from the input groups
    of `params.json` and the values from its `migration_fills` (the core's frozen table,
    FR-13), never from the defaults, not from a list in the page. Each upgrade equals the
    core's migration (`sabcad.design_io`) of the same values **[P]**. Any other set that fails
    the format check is dropped with the note, as above.
  - Values typed while the engine loads are never replaced by the restore, because the
    restore happens at page load, before any typing is possible.
  - "Reset to defaults" is the one item of the top bar's "Menu ▾" (after "? Guide"). The menu
    closes on choosing the item, on a click outside it, and on Escape. Reset overwrites the
    stored values with the defaults; before the engine is ready, its update is sent once the
    engine is ready.
  - A restored number is shown to two decimals unless that would change its value, in which
    case it is shown in full, so the core still reports a value with more than two decimals.
  - Notes show one line each in a status strip under the top bar, hidden until they apply:
    - "Autosave is off in this browser": shown when any storage call throws, with the error
      as its tooltip; hidden again after a later successful write. The page writes once at
      every load, so a storage failure shows at load.
    - "Saved values were unreadable; defaults restored": shown at load when stored values fail
      the format check; hidden on Reset and after a design file loads.
  - If storage is unavailable or full, the page keeps working.
- FR-32. Engine pin and loading **[P]**:
  - The engine files are pinned by sha256 in `web/engine.lock.json`, together with the
    upstream URLs they come from. The build verifies each file against the lock; an
    unpinned engine is never used. The engine is never committed to the repository. The
    engine is served from the same origin as the page, so the page does no runtime
    verification.
  - The form is usable at once. The drawing pane shows a progress bar (bytes received of
    total) when the total is known, and is indeterminate otherwise, until the engine is ready.
  - If the engine fails to load, the pane says so plainly ("could not load"), with a Retry
    button; it never hangs. Failures are: a worker crash, an out-of-memory error, a non-2xx
    fetch of any engine or package file, a device that cannot run the engine, and a load
    that has not reached ready within a timeout (default 180 s).
  - A traceback from the bridge is shown as "Internal error" with a details toggle, never
    swallowed.
- FR-33. Guide, footer, layout and browsers **[U]** / **[P]**:
  - Breakpoints (viewport width in CSS px): desktop above 1000; narrow desktop above 700 up
    to 1000; phone 700 and below.
  - A beta banner is the first thing on the page, above the top bar, full width, in yellow
    (`#ffb020`, text `#241a05`). It reads "Sketch-A-Bike CAD is in early beta - expect errors,
    weird rendering defects, and hair loss. Please report any errors you encounter!" and, on a
    phone, "Early beta - please report any errors." **[U]**. In both, "report any errors"
    links to a new issue on the repository
    (`https://github.com/sketchabike/sketchabike-cad/issues/new`) and opens in a new tab
    **[U]**. A × button ("Dismiss beta notice") hides the banner until the next page load:
    nothing is stored, and the focus moves to the top bar's first enabled button **[P]**. The
    banner shows while the engine loads and when it fails to load **[P]**. It takes no height
    from the drawing pane (FR-28) **[P]**. A "Beta" badge, shown in capitals, follows the top
    bar's title **[P]**.
  - The Tapers and Curves groups (FR-15b) are closed on load and shown as grids: Tapers one
    row per tube, Curves one row per tube and bend point (six rows, four numbers each). On a
    phone each row's fields stack under its name, each with its column's name beside it, and
    the column headers are hidden. No input overflows the panel at 390 px, and every number
    input of an opened Curves section shows its widest value in full at every width down to
    320 px **[P]**.
  - The Rear triangle group lists `rear_tire_width` ("Rear tire width") after the rear dropout
    style, and changing it redraws the Side and Chainstays tabs **[P]**.
  - The Rear triangle group lists `ss_wrap_radius` ("Seat stay wrap join radius") right after
    the seat stay top style and cap angle, as the inputs' order in `sabcad.params` gives, and
    shows it for every top style, as it does the cap angle (the input is ignored unless the
    top is wrap-around, as its tooltip says) **[P]**.
  - A choice input's list is as wide as its longest label. When the row is too narrow for the
    name and the list, the list drops under its name. Every option's full label is visible at
    every width down to 320 px **[P]**.
  - A "? Guide" button in the top bar opens and closes a guide panel ("Guide", with a close
    button). Its text lives in one HTML file (`guide.html`); until it loads the panel reads
    "Loading the guide…", and if it cannot load the panel says so, with the cause, in red.
    The guide opens with one line ("Six steps from the first input to a printed drawing.
    Lengths are in mm and angles in degrees.") and six numbered steps, each with a "Show me"
    button whose target is a CSS selector in the guide file:
    1. Layout and name: the Layout group.
    2. Geometry: the Geometry group.
    3. Front end: the Front end group.
    4. Rear triangle and Tubes: both groups.
    5. Check the numbers and drawing: the drawing pane and the numbers.
    6. Download and print the PDF: the PDF button. Page 1 is an overview, not to scale; print
       pages 2 and 3 at 100 % and check the 100 mm ruler.
  - "Show me" clears any earlier highlight, opens each target group, highlights every target
    for 3 s (an amber outline with a soft halo), scrolls the first into view and focuses it.
    On a narrow desktop or a phone it first closes the guide; on a desktop the guide stays
    open. One step is highlighted at a time. A target that is invalid or matches nothing
    leaves no highlight and shows "Internal error" with the cause (FR-30).
  - Opening the guide focuses it. Escape closes it when the focus is inside it (on a phone,
    where it is a dialog, Escape always closes it); an Escape that closes the open Menu
    closes only the menu. Closing by Escape or the close button returns the focus to
    "? Guide".
  - The footer shows "Sketch-A-Bike CAD <version>"; "Engine: PythonSCAD <x.y.z>, Python <x.y.z>" once
    the engine is ready; and "engine files of <date>, sha256 <first 12 hex digits of the
    engine's .wasm>" (the full hash on hover), all from `version.json` except the running
    engine's versions. It links, each in a new tab, the repository ("Source"), the license
    ("License: GPL-2.0-or-later"), the PythonSCAD source of the exact engine served, at its
    release tag ("PythonSCAD source (GPL-2.0)", from `version.json`) and the miter-template
    generator of section 2 ("Miter templates"). If
    `version.json` is missing or incomplete the footer says "The versions could not load:"
    with the cause, in red.
  - Desktop layout: the beta banner until it is closed, the top bar (Load JSON, Save JSON, PDF, STL, "? Guide", "Menu ▾"), the
    notes strip when it has a note, inputs on the left in collapsible groups, the drawing
    pane (tabs, drawing, problems, numbers) on the right, the footer below. The open guide is
    a column at the far right and the drawing pane narrows for it.
  - Narrow desktop: as desktop, but the open guide lies over the right of the drawing pane
    at its full height, so the drawing keeps its width.
  - Phone: one column with no sideways scrolling, in the order beta banner (until closed), top bar, notes, drawing pane
    (drawing, problems, numbers), form, footer. The open guide fills the screen as a modal
    dialog, and Tab stays inside it.
  - Chromium and Firefox on desktop are supported and tested. Phones are best effort; if the
    engine cannot run on a device, the page says so. A WebKit smoke test runs where WebKit
    can run and is skipped, with the reason, where it cannot.
- FR-34. Build and self-hosting **[P]**:
  - The engine is an upstream PythonSCAD release: `web/engine.lock.json` records its release
    tag and commit (v1.2.2, b83ea38696778eac4768783e3f97bf143df3a03a), the URL and sha256 of
    that release's published WebAssembly zip, and the sha256 of each of the three engine
    files (`pythonscad.js`, `pythonscad.wasm`, `pythonscad.data`) inside it **[P]**.
  - `tools/build_web.py` takes the engine files from a local folder named by an environment
    variable (`SABCAD_ENGINE_DIR`), or downloads the release zip, verifies it, and takes
    the three files from it. It verifies each file's sha256 against the lock and, on any
    mismatch, refuses and writes nothing. `version.json` carries the tag and commit.
  - It writes `dist/web/` (git-ignored), which holds: the page's HTML, JS and CSS; the
    vendored three.js; `params.json`; `version.json`; the package manifest and copies of the
    `.py` files of `sabcad`, `sabcad_3d` and `sabcad_web`; the verified engine files;
    and `.gz` siblings of the large files, every output file of 100 KB or more (`.br` too when
    available).
  - The page is a static site served by any HTTPS static server with the right MIME types
    (including `application/wasm`) and pre-compressed files; a generic container is provided
    (`deploy/`). The container runs as a non-root user. Host-specific deployment files are
    not part of the repository.
  - Caching: every file, the engine included, is served `Cache-Control: no-cache`, so a
    browser revalidates on each visit (a small "not modified" reply unless the file
    changed) and a rebuild or a new engine shows at once **[U]**.

## 7. Testing **[U]** (method agreed) / **[P]** (detail)

- **Temporary files** **[U]**: tests write their temporary files under the repository's
  git-ignored `tmp/` (pytest's `--basetemp=tmp/pytest`, run from the repository root),
  never under the system's `/tmp`.
- **Reference frames** **[U]**: published manufacturer geometry charts that give both
  builder numbers and stack/reach, plus hand-worked examples for a diamond and a Hellenic
  frame (no published Hellenic chart is available). Stored with their sources in
  `specs/reference-frames.md`.
- **Core**: pytest on Python 3.12, 3.13 and 3.14. Solved numbers match the reference frames within
  their published precision. Every FR-5 invalid case has a test.
- **Web** **[P]**: end-to-end tests in real browsers against the built page.
  - Chromium and Firefox on desktop are required; WebKit and phone viewports are best effort.
  - The tests type real keys in the built page.
  - Any browser dialog fails a test (there must be no trust prompt).
  - Downloads are compared with the command line's outputs: the PDF and JSON byte for byte; the STL
    by `check_stl` plus a volume within 0.5 mm³ and a bounding box matching the native STL
    to 0.001 mm, because the triangulation may differ.
  - The engine-failure path (FR-32) is exercised.
  - The same suite can run against a deployed copy.
- **PDF**: parse the file: page sizes per FR-21, ruler length per FR-22, required dimension
  labels present. Render to PNG and inspect visually, zooming on dimensions and the title block.
- **STL**: header and triangle checks; bounding box matches the solved frame.
- **Command line**: end-to-end runs on the reference designs, including invalid ones.

## 8. Later phases (recorded, not in first release)

1. BikeCAD export (firm requirement, separate tool acceptable). **[U]**
2. Cut list (may be a companion). **[U]**
3. Curved fork blades. **[U]**
4. Cargo and other layouts. **[U]**
5. Tube catalog. **[U]**
6. Fit-first input mode: a **firm** future feature. **[U]** Known design points for it:
   - In fit mode head tube length (or fork length) is derived, not input, because stack
     plus the front-end inputs would otherwise over-constrain the frame (builder check).
   - Carrying a frame across when switching modes needs a route, such as the saved design
     file.
   - Preparation in the first release **[P]**: the solver is one function from a complete
     set of named inputs to the solved tube graph, and the derived numbers already include
     every fit-mode input, so a fit-mode solver is an addition beside it.
7. Bent stays, front view. **[P]**
8. More dropout styles (FR-11): thru-axle, UDH, the horizontal road dropout and a
   rear-facing front end **[U]**; eyelets, replaceable hangers, track min/max lengths and
   tapered stay ends **[P]**.

## 9. Risks

- R1. PythonSCAD is a smaller fork; a breaking change could strand the web engine and the
  STL. Mitigation: pure core, command line, a pinned engine (`web/engine.lock.json`) and
  minimum version.
- R2. Retired with the desktop app (render-mode detection); the ID is kept.
- R3. Windows and macOS untested.
- R4. BikeCAD conventions not yet examined; 5.2 definitions may need adjusting, and the
  BikeCAD tool will need a mapping.
- R5. Browser end-to-end tests driven by real events may be slow or flaky; keep the core and
  command line carrying most of the proof.
