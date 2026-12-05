# Air-to-Water Cooler (motor-mounted)

Welded sheet-metal cooler that sits on top of a large electric motor: a box/roof-shaped shell, two tube
sheets, internal baffle plates, a tube bundle, lifting lugs, covers and flanges. Customer documentation:
Teamcenter PL BOM + vector PDF drawings; customer 3D only occasionally.

Samples so far: 6 products of one family (various lengths 2.5–3.2 m, 650–1200 tubes). One had a customer
STEP, which was used to calibrate the conventions below.

## Structure (typical BOM tree)

- 1 Enclosure (welded): shell (often bent, roof slope), DE tube sheet, NDE end plate / tube sheet,
  intermediate baffle plates, stiffening bars and profiles, lifting lugs, covers.
- Tube bundle: tubes through all tube sheets and baffles.
- Attached parts: air-inlet cover ("cowl"), handles, flanges, ribs.

## Dimensioning conventions

- ✅ (calibrated on STEP) Chain dimensions along the length start at the **inner face of the DE tube sheet**
  (x = 0) and run to the **DE-facing face** of each plate.
- ✅ (calibrated on STEP, confirmed on all 6) The shell overhangs **6 mm at DE** and **20 mm beyond the outer
  face of the NDE end plate**; the shell length then equals its developed length on the drawing.
- 🟡 Lifting lugs pass through K-shaped notches in the top of the tube sheet / end plate.
  Lug bottom = plate top height at the notch (include the 3° roof slope) − notch depth. Matches the lug
  heights annotated on the drawings.
- 🟡 Tube length = distance between the outer faces of the two tube sheets + overhang at each end.
- ✅ Holes in the tube sheet = number of tubes = BOM tube quantity. Use it as a check.

## Drawing set

- Main enclosure drawing: p1 assembly views (including a view "without Pos. 1" = without the shell,
  best for checking the interior), p2 developed shell + sections, p3/p4 part details.
- Visible outline line width 1.42 or 0.71 pt (0.51 pt on an A1 cowl sheet).

## Known open items (waiting for engineer review)

- ⏳ Bend direction of some baffle plates (flange toward DE or NDE) — not determinable from the views read so far.
- ⏳ NDE bottom lugs, flange angle of one baffle plate, heights of some stiffening bars.
- ⏳ Small parts not yet placed in some products: ribs, handles, side lugs, wedges, inlet-cover rails/feet/bars.
- ⏳ One tube sheet extracted 658 holes vs. 659 expected — one hole hidden under a symbol.
- ⏳ Shell split for the laser bed (see bom-and-splitting.md).

## Production experience

(To be filled from the engineers' review — welding order, tolerances, bend allowances, what the shop
changes from the customer drawing and why.)
