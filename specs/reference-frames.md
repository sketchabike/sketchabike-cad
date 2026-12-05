# Reference frames

Frames with known numbers from outside the code, used by geometry tests (PRD section 7).
Each entry: source, values as given, mapping to PRD 5.2 names, and what is missing. Values
are copied exactly as the source states them; conversions are marked.

## Published geometry charts

### RF-1: Rivendell Bicycle Works catalogue page 14 (All-Rounder, Road Standard, LongLow)

- Source: a scanned page of Rivendell's printed catalogue. Undated. Transcribed from the
  image; numbers below are exactly as printed.
- Units as printed: angles in degrees; RAKE, TT and CS in **centimeters** (4.25 = 42.5 mm).
  Size row is the model size; what it measures (seat tube, center to top or center to
  center) is not stated on the page. TT measuring convention (actual or effective) not stated.
- Not given: head tube length, BB drop, fork length, stack, reach, wheelbase, trail.
  **Consequence:** these charts cannot be solved or checked end to end on their own; they
  are useful for angle/TT/CS/rake combinations and for later BikeCAD work.

All-Rounder. Wheel 26" through size 59, 700c for larger. Seat post 27.2. BB English 68 mm.
Headset English, 30.2 x 26.4 crown race. Rear spacing 135 mm. Cantilever brakes. Horizontal
forged dropouts.

| Size | 51 | 53 | 55 | 57 | 59 | 61 | 63 | 65 |
|---|---|---|---|---|---|---|---|---|
| ST angle | 72.5 | 72.5 | 72 | 72 | 72 | 72 | 72 | 72 |
| HT angle | 72 | 72 | 72 | 72.5 | 72.5 | 72.5 | 72.5 | 72.5 |
| RAKE | 42.5 | 4.25 | 4 | 4 | 4 | 4.25 | 4.25 | 42.5 |
| TT | 52.5 | 53.5 | 56 | 57.5 | 58.5 | 59.5 | 60.5 | 62 |
| CS | 43.5 | 43.5 | 43.5 | 44 | 44 | 45.5 | 45.5 | 45.5 |

Note: RAKE "42.5" for sizes 51 and 65 is printed that way; it is almost certainly 4.25 cm
written in millimeters. Tests must not use those two values without confirmation.

Road Standard. Wheel 700c. Seat post 27.2. BB English 68 mm. Headset English, 30.2 x 26.4.
Rear spacing 130 mm. Brakes Allen style, 48 mm reach. Horizontal forged dropouts.

| Size | 52 | 53 | 54 | 55 | 56 | 57 | 58 | 59 | 60 | 61 | 62 | 63 | 64 | 65 | 66 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ST angle | 73 | 73 | 73 | 72.5 | 72.5 | 72.5 | 72 | 72 | 72 | 72 | 72 | 72 | 72 | 72 | 72 |
| HT angle | 72 | 72 | 72.5 | 73 | 73.5 | 73.5 | 73.5 | 73.5 | 73.5 | 73.5 | 73.5 | 73.5 | 73 | 73 | 73 |
| RAKE | 5 | 5 | 4.75 | 4.5 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 | 4.5 |
| TT | 54 | 54.5 | 55 | 55.5 | 56.5 | 57.25 | 58 | 58.5 | 59 | 59.5 | 60 | 60.5 | 62 | 63 | 63 |
| CS | 42.5 | 42.5 | 42.5 | 42.5 | 43 | 43 | 43 | 43 | 43.5 | 43.5 | 43.5 | 44 | 44.5 | 44.5 | 45 |

LongLow. Wheel 700c. Seat post 27.2. BB English 68 mm. Headset English, 30.2 x 26.4.
Rear spacing 130 mm. Brakes Allen style, 48 mm reach. Horizontal forged dropouts, 2 eyelets.

| Size | 52 | 53 | 54 | 55 | 56 | 57 | 58 | 59 | 60 | 61 | 62 | 63 | 64 | 65 | 66 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ST angle | 73 | 73 | 72.5 | 72.5 | 72.5 | 72 | 72 | 72 | 72 | 72 | 72 | 72 | 72 | 72 | 72 |
| HT angle | 72 | 72 | 72 | 72.5 | 72.5 | 73 | 73 | 73 | 73 | 73 | 73 | 73 | 73 | 73 | 73 |
| RAKE | 5 | 5 | 4.75 | 4.75 | 4.75 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 | 4.5 |
| TT | 54 | 54.5 | 55 | 55.5 | 56.5 | 57 | 58 | 58.5 | 59 | 59.5 | 60 | 60.5 | 61.5 | 62 | 63 |
| CS | 43 | 43.5 | 43.5 | 44 | 44 | 44 | 44.5 | 44.5 | 44.5 | 44.5 | 45 | 45 | 45 | 45 | 45 |

### RF-2: Wilde Mean Jean

Source: the maker's published geometry chart. Geometry presented at tire size 700x33.
Lengths mm, angles degrees. "Seat tube ctc" is center to center. "Headtube extension" is
printed as given; it most likely corresponds to the head tube above the top tube junction
(`top_tube_head_offset`), but that mapping is unconfirmed: treat 34 as unconfirmed; it only
feeds the derivation of the actual top tube length.

| Size | S | M | L | XL |
|---|---|---|---|---|
| Rider height | 5'3"–5'6" | 5'5"–5'8" | 5'9"–5'11" | 5'11"–6'2" |
| Head tube angle | 71 | 71.5 | 72 | 72 |
| Seat tube angle | 74.5 | 74 | 73.5 | 73.5 |
| Head tube length | 130 | 140 | 160 | 180 |
| Seat tube length ctc | 460 | 480 | 510 | 530 |
| Top tube effective | 527.5 | 538 | 559 | 579 |
| Stack | 558 | 569 | 590 | 609 |
| Reach | 373 | 375 | 384 | 398 |
| Chainstay | 415 | 415 | 415 | 415 |
| Fork ATC | 398 | 398 | 398 | 398 |
| Rake | 49 | 49 | 49 | 49 |
| Trail | 66 | 63 | 60 | 60 |
| Standover | 775 | 790 | 815 | 834 |
| Headtube extension | 34 | 34 | 34 | 34 |
| BB drop | 66 | 66 | 66 | 66 |

### Complete frames from published manufacturer charts (RF-3 to RF-6)

Four frames whose published manufacturer geometry charts give the builder numbers plus
head tube length, BB drop, fork length and offset, stack and reach. Values are from the
maker's chart unless marked "separate source" (fork or tire data taken from another
published source).

#### RF-3: Eddy Merckx AMX-1 2010, size 54 (road)

| Item | Value | Source |
|---|---|---|
| Top tube effective | 583.0 | maker chart |
| Seat tube angle | 72.2 | maker chart |
| Head tube angle | 73.1 | maker chart |
| Head tube length | 216.0 | maker chart |
| Chainstay | 414.0 | maker chart |
| BB drop | 67.0 | maker chart |
| Fork length (axle to crown) | 365.0 | separate source |
| Fork offset (`fork_rake`) | 43.0 | maker chart |
| Trail | 57.4 | maker chart |
| Reach | 388.0 | maker chart |
| Stack | 610.0 | maker chart |
| Front center | 602.0 | maker chart |
| Wheelbase | 1006.0 | maker chart |
| Wheel size | 700c | maker chart |
| Wheel BSD | 622.0 | maker chart |
| Tire width | 23.0 | separate source |

Implied lower stack (hand calculation, PRD 5.2 definitions): 2.1 mm

#### RF-4: Time Alpe d'Huez 2025, size S (road)

| Item | Value | Source |
|---|---|---|
| Seat tube, center to top | 470.0 | separate source |
| Seat tube, center to center | 470.0 | maker chart |
| Top tube actual | 531.0 | separate source |
| Top tube effective | 531.0 | maker chart |
| Seat tube angle | 74.0 | maker chart |
| Head tube angle | 72.5 | maker chart |
| Head tube length | 142.0 | maker chart |
| Chainstay | 410.0 | maker chart |
| BB drop | 65.0 | maker chart |
| Fork length (axle to crown) | 368.0 | separate source |
| Fork offset (`fork_rake`) | 43.0 | maker chart |
| Trail | 61.0 | maker chart |
| Reach | 377.0 | maker chart |
| Stack | 538.0 | maker chart |
| Front center | 575.0 | maker chart |
| Wheelbase | 976.0 | maker chart |
| Standover | 763.0 | maker chart |
| Wheel BSD | 622.0 | separate source |
| Tire width | 28.0 | separate source |

Implied lower stack (hand calculation, PRD 5.2 definitions): 2.0 mm

#### RF-5: Trek X-Caliber 8 2016, size 18.5" (mountain)

| Item | Value | Source |
|---|---|---|
| Seat tube, center to top | 444.0 | maker chart |
| Top tube effective | 620.0 | maker chart |
| Seat tube angle | 72.3 | maker chart |
| Head tube angle | 69.6 | maker chart |
| Head tube length | 100.0 | maker chart |
| Chainstay | 445.0 | maker chart |
| BB drop | 53.0 | maker chart |
| BB height | 316.0 | maker chart |
| Fork length (axle to crown) | 505.0 | separate source (the fork maker's figure) |
| Fork offset (`fork_rake`) | 51.0 | maker chart |
| Trail | 83.0 | maker chart |
| Reach | 428.0 | maker chart |
| Stack | 601.0 | maker chart |
| Front center | 688.2 | derived, not a published chart value |
| Wheelbase | 1128.0 | maker chart |
| Standover | 777.0 | maker chart |
| Wheel size | 29" | maker chart |
| Wheel BSD | 622.0 | maker chart |

The front center is not a published chart value (it was derived from other numbers), so it
is not used as a check.

Implied lower stack (hand calculation, PRD 5.2 definitions): 1.2 mm

#### RF-6: Specialized Hellga 2016, size M (mountain)

| Item | Value | Source |
|---|---|---|
| Seat tube, center to top | 430.0 | maker chart |
| Top tube effective | 575.0 | maker chart |
| Seat tube angle | 73.5 | maker chart |
| Head tube angle | 70.5 | maker chart |
| Head tube length | 110.0 | maker chart |
| Chainstay | 455.0 | maker chart |
| BB drop | 60.0 | maker chart |
| BB height | 316.0 | maker chart |
| Fork length (axle to crown) | 467.0 | separate source |
| Fork offset (`fork_rake`) | 47.0 | maker chart |
| Trail | 83.0 | maker chart |
| Reach | 400.0 | maker chart |
| Stack | 590.0 | maker chart |
| Front center | 640.0 | maker chart |
| Wheelbase | 1088.0 | maker chart |
| Standover | 702.8 | maker chart |
| Wheel size | 26in | maker chart |
| Wheel BSD | 559.0 | maker chart |
| Tire width | 116.8 | separate source |

Implied lower stack (hand calculation, PRD 5.2 definitions): 4.3 mm

### Cross-checks (hand calculation; not code under test)

PRD 5.2 definitions, equal wheel radii. Wheel radius = BSD/2 + tire width (tire height
taken as its width) where width is known; for the Trek and Specialized rows, radius =
published BB height + BB drop. Lower stack is the only unknown and is solved from stack.

| Frame | Implied lower stack | Trail calc / published | ETT calc / published |
|---|---|---|---|
| Wilde Mean Jean S | 12.2 | 66.6 / 66 | 527.7 / 527.5 |
| Wilde Mean Jean M | 11.8 | 63.4 / 63 | 538.2 / 538 |
| Wilde Mean Jean L | 11.9 | 60.3 / 60 | 558.8 / 559 |
| Wilde Mean Jean XL | 11.9 | 60.3 / 60 | 578.4 / 579 |
| Eddy Merckx AMX-1 54 | 2.1 | 56.5 / 57.4 | 583.8 / 583 |
| Time Alpe d'Huez S | 2.0 | 61.8 / 61 | 531.3 / 531 |
| Trek X-Caliber 8 18.5" | 1.2 | 82.8 / 83 | 619.8 / 620 |
| Specialized Hellga M | 4.3 | 83.3 / 83 | 574.8 / 575 |

Every frame gives a plausible lower stack (internal cups 1–4 mm; Wilde about 12 mm and the
same across all four sizes, consistent with one external lower cup), and trail and
effective top tube agree within about 1 mm. This supports PRD 5.2's definitions (straight-
line A-C, offset perpendicular to the axis, ETT horizontal from the seat tube line).

### Test use

- Inputs per frame: angles, head tube length, BB drop, chainstay, A-C, offset, wheel
  radius, and the implied lower stack above.
- Builder mode needs `top_tube_length` (actual), which the charts do not give. The test
  computes it once from the published reach and stack (and the chart's seat tube length
  and a stated `seat_tube_extension`), then feeds it in. Reach and stack are then
  reproduced by construction and are not evidence; the independent checks are trail,
  effective top tube, front center and wheelbase, each against the published value within
  the chart's rounding (0.5 mm, 0.5° unless stated).
- Wheelbase and front center are independent of stack and are the strongest checks.

## Hellenic coverage

No Hellenic frame with published numbers is available, and published charts for Hellenic
frames are not expected. Hellenic geometry is therefore checked by worked examples in this
file, computed by hand (not by the code under test), plus cross-checks that hold for any
layout: a Hellenic frame with the same inputs as a diamond frame must give identical
main-triangle and front-end numbers; only the seat stays differ. This is weaker than an
outside source; recorded as a known limit.

## Hand-worked examples (HW-1 diamond, HW-2 Hellenic)

Computed with a standalone script, independent of the product code, that follows PRD 5.3
and 5.4 step by step. Inputs are the PRD 5.2 defaults:

seat_angle 73, seat_tube_length 540, seat_tube_extension 20, top_tube_length 550,
head_angle 72, head_tube_length 140, top_tube_head_offset 20, down_tube_head_offset 30,
bb_drop 70, chainstay_length 420, fork_length 370, fork_rake 45, lower_stack 12, wheel
radii 340/340, seat_stay_offset 25, hellenic_offset 120, cs_inset_bb −2.98,
cs_spacing_dropout 129, ss_spacing_dropout 129, ss_overlap 8 (a derived center spacing at
the top of 28.6 with the default tube sizes; FR-5a).

Side-view nodes (x, z) in mm, shared by HW-1 and HW-2:

| Node | x | z |
|---|---|---|
| rear_axle | −414.126 | 70.000 |
| front_axle | 594.013 | 70.000 |
| crown_race | 437.728 | 405.373 |
| head_tube_bottom | 434.019 | 416.786 |
| head_tube_top | 390.757 | 549.933 |
| top_tube/head_tube | 396.937 | 530.912 |
| down_tube/head_tube | 424.749 | 445.317 |
| seat_tube/top_tube | −152.033 | 497.278 |
| diamond seat stay junction (HW-1) | −144.724 | 473.371 |
| Hellenic seat stay junction (HW-2) | −32.258 | 504.617 |

Derived numbers: stack 549.933, reach 390.757, effective_top_tube 558.889, top_tube_slope
3.506°, seat_tube_ctc 520.000, down_tube_length 615.402, front_center 598.123, wheelbase
1008.138, trail 63.157, bb_height 270.000.

Chainstay spacing at the BB (`cs_spacing_bb`, derived from `cs_inset_bb`, PRD 5.4):
47.992 (47.992376), shared by HW-1 and HW-2. Before the inset replaced it, the spacing was
an input, 48; the inset −2.98 keeps it just under 48 (at exactly 48 the inset is −2.9836),
so these frames overhang the shell faces by 2.98 mm. Computed by a second standalone
script, independent of the product code and of its method: for each angle around the
shell's outer cylinder, the outermost point of that cylinder's surface line at the
chainstay's radius from the chainstay's center line (ternary search for the closest point,
then bisection), keeping only the joint behind the BB; the furthest |y| over the angle by
dense sampling, then zoomed sampling; the spacing for the inset by bisection. Its
cross-checks agree with the product code's tests to 1e-4 mm: with the PRD 5.2 defaults
(`cs_spacing_dropout` 141) the spacing for inset 0.5 is 40.0747, and the insets at spacings
48, 41.13 and 40 are −3.2714, −0.0021 and 0.5355.
Checkable by hand: for chainstays that spread toward the dropouts the inset has the closed
form W/2 − s/2 − r·√(1+k²) − R·k with k = (d − s)/(2L). Here W is the shell width, r the
chainstay radius, R the shell radius, d the dropout spacing and L the chainstay length in
the side view. For HW, 34 − s/2 − 11.1·√(1+k²) − 19·k = −2.98 with k = (129 − s)/840,
which gives s = 47.9924.

Left chainstay, from (0, 23.996, 0) to (−414.126, 64.5, 70.000): plan length 416.102, rise
in its own vertical plane 9.549°.

True 3D lengths: chainstay 421.949 (421.948526; 421.948 with the old input spacing 48); seat
stay 487.653 (HW-1 diamond), 580.719 (HW-2 Hellenic). The seat stay lengths are for
a center spacing at the top of 28.6 (`ss_overlap` 8, the PRD 5.2 default). No other hand value depends on it: the
junctions are mid-plane points. No hand value other than the chainstay's depends on
`cs_inset_bb`.

Tolerance for tests: 0.01 mm / 0.01° (same definitions, exact arithmetic).

Note on O.L.D. (PRD FR-11: O.L.D. is the spacing between the plates' inner faces):
HW-1/HW-2 keep every input above and additionally set `rear_old` = 123 and `front_old` = 94,
so the hand values stay valid: rear stay ends at y = ±64.5 lie on the plate mid-plane
(inner face 61.5 + 6/2), and fork blade ends at y = ±(94/2 + 3) = ±50.0. These two inputs,
and the stay dropout spacings of 129, therefore differ from the PRD defaults (135 / 100,
stay dropout spacings 141), and so does `cs_inset_bb` −2.98 (default 0.5).

## Rejected as a test oracle

### RX-1: 1995 GT Karakoram Base, 46 cm / 18"

- Source: https://bikeinsights.com/bike-geometries/6ad49a0c219cda001b80480b-1995-gt-bicycles-karakoram-base-46cm-18inch
  ("Source: own bike", user-measured; the page does not say which values are calculated).
- As published: stack 475, reach 440, seat tube C-C 460, top tube effective 588.5, top tube
  actual C-C 580, top tube slope 3°, HTA 70, STA 73, head tube 100, BB drop 32, BB height
  297.5, chainstay 420 (horizontal 418.8), front center 642 (horizontal 640), wheelbase 1060,
  fork offset 36.4, A-C 395, trail 81.2, mechanical trail 76.3, wheel flop 26.1, wheel 26"
  (559 BSD) x 50 mm tire, tire outer diameter 659.
- Hand cross-check (PRD 5.2 definitions, wheel radius 329.5):
  - Implied lower stack −8.6 mm: impossible, so stack, head tube length, A-C and offset
    cannot all be right together.
  - Effective top tube from reach/stack/STA: 585.2 vs published 588.5 (3.3 mm off).
  - Seat tube C-C point to head tube top: 575.6, while actual top tube is 580 and must be
    shorter than that distance for a top tube that meets the head tube below its top.
  - Trail 81.2, BB height 297.5, horizontal front center 640.0 and horizontal chainstay
    418.8 match exactly, which suggests the site calculated them with the same formulas,
    so they are not independent evidence.
- Decision: not used as a test oracle. It shows the kind of inconsistent data the
  future fit-first mode and BikeCAD import should detect and report.
