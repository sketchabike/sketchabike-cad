# Sketch-A-Bike CAD

A bicycle frame designer that runs in your browser, with nothing to install: type builder
dimensions (angles, tube lengths, BB drop, stay spacings, tube sizes) and it derives stack,
reach, trail, wheelbase and the other numbers as you go. It handles diamond and Hellenic
layouts, and gives you a four-page PDF layout sheet (1:1 drawings and a cut list), a 3D model (STL) and a
design file you can load again.

**Use it at [cad.sketchabike.com](https://cad.sketchabike.com).** To run it on your own
machine or host it yourself, see [Hosting it yourself](#hosting-it-yourself). The command line
needs no web server: see [Command line](#command-line).

For tube miter templates, use the Sketchabike miter template generator:
[miter.sketchabike.com](https://miter.sketchabike.com/)
([source](https://github.com/sketchabike/miter-template)). Tiling or plotting the full-size
PDF is up to you.

The same Python core also runs from a command line; see [Command line](#command-line).

## What it looks like

The default frame: inputs on the left, the side view on the right and the frame numbers under
it.

![The Side tab with the default diamond frame](docs/img/web-side.png)

The Chainstays tab shows the rear dropout, the chainstays drawn along themselves (their true
lengths and the spacings between them, with the O.L.D.) and the chainstay at its true length:

![The Chainstays tab with the default diamond frame](docs/img/web-chainstays.png)

The Seat stays tab shows the seat stay at its true length. Here the seat stays are butted with
a 12 mm overlap, so the design carries a warning under the drawing:

![The Seat stays tab with butted seat stays and a warning under the drawing](docs/img/web-seatstays-warning.png)

The 3D tab shows the solid model that the STL button downloads:

![The 3D tab with the default diamond frame](docs/img/web-3d.png)

Page 1 of the PDF is the overview: the whole side elevation on one A4 page, drawn at 1:8 and
marked "not to scale", with a title block of derived numbers and a scale bar.

![PDF page 1: overview of the side elevation](docs/img/web-pdf-page-1.png)

Pages 2 and 3 print at 1:1: the side elevation, with the seat stays and the chainstays drawn
along themselves beside it ([image](docs/example/example-diamond-page-2.png)), and the rear
triangle's details ([image](docs/example/example-diamond-page-3.png)). Page 2 has each pair of
stays at its true length, with the spacings between them at both ends and the O.L.D., and the
rear tire ("Rear tire width", in the Rear triangle group): its two circles in the side view and
its section in each along view, as thin reference lines, to show the stays clear it. The tire is
only drawn: it is never dimensioned, never in the STL, and never refuses a design. Page 3 has
the chainstay and seat stay at their true lengths, the seat stay's length to its tip, for a
capped top its cap angle, and the rear dropout seen from the drive side (see
[Dropouts](#dropouts)). Page 4 is the cut list
([image](docs/example/example-diamond-page-4.png)): a table of each tube's size, lengths, end
cuts, twist and bends. The full-size example PDFs, their cut lists as CSV and the design files
they came from:

- Diamond: [example-diamond.pdf](docs/example/example-diamond.pdf),
  [example-diamond-cutlist.csv](docs/example/example-diamond-cutlist.csv),
  [example-diamond.sabcad.json](docs/example/example-diamond.sabcad.json)
- Hellenic: [example-hellenic.pdf](docs/example/example-hellenic.pdf),
  [example-hellenic-cutlist.csv](docs/example/example-hellenic-cutlist.csv),
  [example-hellenic.sabcad.json](docs/example/example-hellenic.sabcad.json)

## Using it in the browser

Open the page and start typing. The form works at once; the drawing appears when the engine
has loaded. The first visit downloads about 12 MB, and later visits only check that the
browser's copy is still current. The "? Guide" button walks through six steps, from the first
input to a printed drawing.

**Inputs.** They are in five groups (Layout, Geometry, Front end, Rear triangle, Tubes), each
with its unit. Hover over an input for its range. The drawing and the numbers follow as you
type.

**Views.** The Side, Chainstays and Seat stays tabs show the same drawings as pages 2 and 3 of
the PDF, without the title blocks: the side view with the seat stay view; the dropout view, the
chainstay view and the chainstays at their true length; the seat stays at their true length.
Wheel or pinch to zoom, drag to pan, and "Reset view" shows the whole drawing again. The 3D tab shows
the model; it needs a browser with WebGL 2, and without it the drawings and downloads still
work.

**Numbers and problems.** Stack, reach, trail and the other derived numbers are under the
drawing. If a value does not work, the reason shows in red, the last good drawing stays,
grayed, and the downloads wait until it is fixed.

**Warnings.** A design can be valid and still carry a warning. It shows in an amber note under
the drawing and in the PDF's title block; the design still builds and every file downloads.
There are three:

- A negative chainstay inset gives "Warning: Chainstays overhang the BB shell faces by ... mm
  (cs_inset_bb)."
- Butted seat stays not wholly inside the tube's width, on either side, give "Warning: Butted
  seat stays overlap the seat tube by only ... mm of their ... mm diameter: their ends are
  open past it (ss_overlap, ss_top_style, seat_stay_od)." The overlap quoted is the stay's
  width inside the tube's width. A Hellenic reads "top tube" in place of "seat tube".
- Seat stays that touch or cross at the top give "Warning: The seat stays touch at the top
  (ss_overlap, seat_tube_od)." or "Warning: The seat stays cross by ... mm at the top
  (ss_overlap, seat_tube_od)." A Hellenic names `top_tube_od`.

**Your work is kept.** After every change the values are saved in your browser, on your
device; nothing is sent to a server. They come back the next time you open the page.
"Menu > Reset to defaults" starts again.

**Files.** The buttons in the top bar:

- **Save JSON** downloads the design file, `<name>.sabcad.json`.
- **Load JSON** reads a design file back. A file with problems is refused, with the reasons,
  and the form stays as it was.
- **PDF** downloads the four-page layout sheet, `<name>.pdf`; page 4 is the cut list.
- **STL** downloads the 3D model, `<name>.stl`.

`<name>` is the design name with anything other than ASCII letters, digits, `-` and `_`
replaced by `_`.

Chromium and Firefox on a desktop are supported and tested. Phones are best effort.

## Printing the PDF

Page 1, the overview, is landscape A4 and not to scale: it says so, with its scale (for
example 1:8), and has a 100 mm scale bar drawn at that scale. Print it on any A4 or Letter
printer with fit-to-page; do not measure from it.

Pages 2 and 3: print at 100 % / actual size (the sheet says so). Each is sized to fit its
drawing at 1:1, so a large page needs a plotter or tiling. Check the scale against the 100 mm
ruler on the sheet before you use the drawing.

## Parameters

All lengths are in mm and all angles in degrees, with two-decimal precision. The full list of
inputs with their meaning, defaults and ranges is in `specs/PRD.md`, section 5.2; the derived
numbers are defined in section 5.3. Three sets of inputs need a word:

- **Chainstay inset at BB shell face** (`cs_inset_bb`, default 0.5 mm): how far each
  chainstay's joint on the shell lies inside the shell's end face, at its outermost point.
  Negative means the chainstay overhangs the face by that much. The chainstays' center spacing
  at the BB follows from it and is shown as "Chainstay spacing at BB".
- **The seat stays' tops**, three inputs:
  - "Seat stay overlap" (`ss_overlap`, default 8 mm) is how far each stay overlaps the tube it
    joins sideways: the seat tube on a diamond, the top tube on a Hellenic.
  - "Seat stay top" (`ss_top_style`) is "capped" (the default: the end is cut square or
    tilted, closed) or "butted" (the end is left open, cut to the tube).
  - "Seat stay cap angle" (`ss_cap_angle`, default 0, from -30 to 60) tilts the cap: 0 is
    square to the stay, and a positive angle tilts it toward level. It is ignored when the top
    is butted.

  The stays' center spacing at the top follows from these and is shown as "Seat stay spacing
  at top". Page 3 of the PDF also dimensions the seat stay's length to its tip, labeled "TIP"
  (e.g. "TIP 486.4mm"), beside the bare center-to-center length, and, for a capped top, the
  cap angle.

  Each stay must overlap its tube by at least 1 mm on both sides. An overlap so large that a
  stay passes the tube's far side by more than that (above the tube's OD + `seat_stay_od` - 1,
  43.6 mm with the defaults) is refused: "Seat stay overlap must be at most 43.6 mm, so each
  seat stay overlaps the seat tube it joins by at least 1 mm on the tube's far side
  (ss_overlap, seat_tube_od, seat_stay_od)." A Hellenic names the top tube and `top_tube_od`.
  On the default design the seat stays bow outward, so a large overlap brings them too close
  together between the bends: from about 13.9 mm up it is refused with "The seat stays pass G
  mm apart ... they need at least N mm" (set the seat stay bend offsets to 0 to go further).
- **The dropout styles**, two choices, described next.

### Dropouts

"Rear dropout" (`rear_dropout`, in the Rear triangle group) is one of "Vertical, with
derailleur hanger" (the default), "Vertical, no hanger", "Track end, rear-facing", "Plate
(simple block)" or "Not listed (cut to fit)". "Front dropout" (`front_dropout`, in the Front end
group) is "Vertical fork end" (the default), "Plate (simple block)" or "Not listed (cut to
fit)". The web form shows these labels; the design file holds the keys `vertical_hanger`,
`vertical`, `track`, `plate` and `cut_to_fit`.

"Not listed (cut to fit)" is for a dropout the tool does not have: the stays (rear) or fork
blades (front) run long, to the axle, and no dropout is drawn or built at that end, so you cut
them to fit your own dropout. Pages 2 and 3 of the PDF carry a note saying so, and the
chainstays' along view draws the axle line with ticks at the O.L.D. in place of the dropout
plates.

In the 3D model each of the other styles is a flat plate with an axle slot, a hanger on the hanger style
(drive side only), and a tang that the stay or blade slides over. The stays and blades are cut
back to their tangs; no node or number moves, so every derived number and every other drawing
is the same for every style. "Plate (simple block)" is the plain block the earlier versions
drew.

Page 3 of the PDF and the web page's Chainstays tab show the rear dropout at 1:1 from the drive
side, with its axle slot, the chainstay and seat stay ends and one dimension: the stay angle
θ, between the chainstay and seat stay center lines at the axle. The shapes are
visualization-grade: simple outlines built from circles and slots, from constants that are
guesses, not a specification. Check them against your own dropout before you cut metal.

Unless the style is "Plate", two designs are refused, each listing the style input first:

- "The {chainstays|seat stays|fork blades} are L mm long; the {rear|front} dropout's D mm
  tang needs more than D+1 mm ({inputs})." (a stay or blade too short for its tang; only
  absurd frames)
- "The {rear|front} dropout's axle slot runs into the {chainstay|seat stay|fork blade}: it
  must clear it by 1.5 mm ({inputs})." (the slot's direction is too close to that stay or
  blade, as with a chainstay that is steep against the slot)

More styles may come later.

## Command line

The same core runs from a command line, on the same design files as the web page.

Requirements:

- Python 3.12 or later (tested with 3.12, 3.13 and 3.14). The core uses only the standard
  library; the STL needs the `pythonscad` pip module.
- Tested on Linux only. Windows and macOS are untested.

```
git clone https://github.com/sketchabike/sketchabike-cad
cd sketchabike-cad
python -m sabcad --help       # run it from the repository folder, or:
pip install .                 # a `sabcad` command, PDF only
pip install . pythonscad      # PDF and STL
```

With uv: `uv run python -m sabcad ...` from the repository folder.

```
python -m sabcad DESIGN.sabcad.json [--no-stl] [--no-cutlist]
```

It writes the PDF, the cut list and the STL **beside the design file, named after the file**
(minus `.sabcad.json`, else minus `.json`): `my_frame.pdf`, `my_frame-cutlist.csv` and
`my_frame.stl`. `--no-stl` skips the STL and `--no-cutlist` skips the cut list CSV.
Without the `pythonscad` module the PDF is still written and the command prints
"STL skipped: pythonscad module not available" (exit 0).

It refuses a design that fails validation or has a value with more than two decimals, listing
every problem in one run. Warnings do not show on the command line.

Exit codes:

- 0: success.
- 1: invalid design, a PDF that cannot be built (for example a page over 5000 mm), or wrong
  usage. Each problem is printed to stderr as "- message"; nothing is written.
- 2: write failure, including an STL that cannot be rendered.

A design file is JSON: `{"format_version": 6, "values": {...}}`, with every input named in
`values` (no more, no fewer). Files of version 4 and 5 are read and upgraded (tapers, then straight
bends are added); any other version is refused. The easiest way to get one is
"Save JSON" on the web page. To start from the defaults instead:

```
python -c "from pathlib import Path; from sabcad import design_io, params; design_io.save(Path('my_frame.sabcad.json'), params.defaults())"
python -m sabcad my_frame.sabcad.json
```

## Development

### Tests

```
uv run --python 3.13 --extra dev pytest -q
```

The suite runs on Python 3.12, 3.13 and 3.14. The default run leaves out the `web` tests
below. The `dev` extra installs pytest, the `pythonscad` pip module, `python-xlib` and
`playwright`. The PDF tests read the output back with Poppler (`pdfinfo`, `pdftotext`,
`pdftoppm`), which must be on `PATH`. Test files go to `tmp/test-output/`. Expected values
come from hand-worked examples and published geometry charts (`specs/reference-frames.md`),
not from the code under test.

The web suite (marked `web`, in `tests/e2e_web/`) builds the page, serves it locally and
drives it in Chromium and Firefox. It needs the Playwright browsers, the engine files (see
below) and Xvfb, which gives Firefox WebGL for the 3D tests:

```
uv run --extra dev playwright install chromium firefox webkit
uv run python tools/build_web.py
SABCAD_ENGINE_DIR=~/.cache/sabcad/engine/9541e3a6e73dec813646671a36b54c2a14c3da448323e6d39bb294b824246cb8 \
    uv run --extra dev pytest -m web tests/e2e_web
```

With `SABCAD_WEB_URL` set, the suite tests the page at that URL instead, such as a deployed
copy, and also checks how its server answers: the file types, compression, `no-cache` and
"not modified" replies.

### The engine

The web page runs the unchanged Python core in PythonSCAD built for WebAssembly. Geometry,
validation and drawing are not re-implemented in JavaScript, and the page loads nothing from a
third-party host.

The engine is not in this repository. `tools/build_web.py` downloads it from PythonSCAD's
v1.2.2 release on GitHub (`pythonscad-v1.2.2-wasm.zip`), checks the zip and the three engine
files in it (`pythonscad.js`, `pythonscad.wasm`, `pythonscad.data`) against the sha256 values
in `web/engine.lock.json`, and keeps them in `~/.cache/sabcad/engine/`, in a folder named for
the sha256 of the `.wasm`. To use engine files you already have, name their folder in
`SABCAD_ENGINE_DIR`; they are checked the same way. Any mismatch stops the build, and nothing
is written. The page's footer shows the engine's version and hash and links its exact source.

### Hosting it yourself

Build the site into `dist/web/`:

```
uv run python tools/build_web.py
```

Serve `dist/web/` with the container in `deploy/` (see [deploy/README.md](deploy/README.md)),
or with any static web server that sends the right types (`.wasm` as `application/wasm`, `.js`
as `text/javascript`) and `Cache-Control: no-cache` on every file. A server that sends the
pre-compressed files the build writes, as the container does, sends about 12 MB on the first
visit; a plain static server sends about 36 MB.

### The README's screenshots

`tools/readme_shots.py` takes the five images in `docs/img/` with Chromium at 1280 x 800. Point
it at a page with `--url` or `SABCAD_WEB_URL`, or give it `SABCAD_ENGINE_DIR` and it builds and
serves the page itself:

```
SABCAD_ENGINE_DIR=~/.cache/sabcad/engine/9541e3a6e73dec813646671a36b54c2a14c3da448323e6d39bb294b824246cb8 \
    uv run --extra dev python tools/readme_shots.py
```

The example PDFs and cut list CSVs in `docs/example/` are made with `python -m sabcad
--no-stl docs/example/example-diamond.sabcad.json` and the same for `example-hellenic`, and the
diamond's four page images from its PDF with `pdftoppm -scale-to-x 1600 -scale-to-y -1 -png
docs/example/example-diamond.pdf docs/example/example-diamond-page`. A test fails when they
are out of date.

## Status and limitations

This is the first release.

- Builder dimensions in only; stack and reach are derived, not inputs.
- Fork blades are raked at the crown; the default design curves its stays and fork blades
  (each tube takes up to two bends, or none), and its stays taper at the dropout end (every
  tube's taper can be set).
- Dropouts are simple, visualization-grade shapes from guessed constants, not a specification:
  four rear and two front styles, with more to come.
- Tubes in the 3D model run on their center lines. Where a tube joins another (the stays, seat
  tube and down tube at the BB shell; the top and down tubes at the head tube; the top tube
  and seat stays at the seat tube, or the seat stays at the top tube on a Hellenic; the fork
  blades at the crown) its end is mitered to the outside of that part. Seat stay tops are
  capped (cut square or at the cap angle) or butted, as set; the head tube and steerer are not
  cut. The stays and fork blades stop at the dropouts' tangs, or run to the axle with "Not
  listed (cut to fit)". The drawings do not include
  miter templates.
- No tube catalog: tube sizes are typed in.

Planned: a fit-first mode that takes stack and reach as inputs, and BikeCAD export.

## License

GPL-2.0-or-later, the same terms as PythonSCAD and OpenSCAD, on which it is built, so that no
licenses are mixed. This program is free software; you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the Free Software
Foundation; either version 2 of the License, or (at your option) any later version. See
`LICENSE`.

The web page's 3D view uses three.js, which is MIT-licensed. Its files, with their license,
are in `web/vendor/three/`.
