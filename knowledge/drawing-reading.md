# Reading Customer Drawings

## Facts about the drawings

- ✅ Customer PDFs are usually **vector** exports from CAD. Lines, circles and arcs are exact; only the
  text is outlined (converted to curves), so it cannot be searched or copied.
- 🟡 Therefore hole centres and outlines can be **measured exactly from the PDF vectors** — far more
  accurate than having a vision model read the picture. Use vision only to decide *which* view to measure.
- 🟡 Visible outlines use the thickest line width on the sheet (seen: 1.42 pt or 0.71 pt; 0.51 pt on one A1 sheet).
  Centre lines and bend lines are thin dash-dot lines.
- ✅ Main enclosure drawings have 3–4 pages (assembly / developed shell + sections / part details). Read all of them.

## Vector extraction: `pipe/vex.py`

```
cadenv/bin/python3 pipe/vex.py drawing.pdf <page> x0 y0 x1 y1 --L <length> --W <width> \
    --png check.png --out projects/<code>/overrides/<part>.json --src "<which view>"
```

- The box is in page fractions (0..1, origin top-left).
- With BOM length/width given, the scale is chosen from the standard list (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10,
  12.5, 15, 20, 25, 30, 40, 50) and the size is checked. If no standard scale fits within 3 %, it falls back to
  the BOM ratio — then check the result by eye.
- Outline = thickest line width that forms closed loops, merged, then a 1.5 pt morphological opening to remove
  arrow spikes. Holes = circles inside the outline. Slots = inner loops.
- Output goes to `projects/<code>/overrides/`, and the DXF is classed **V** (see geometry-sources.md).

### Options and when you need them

| Problem seen | Option |
|---|---|
| Dimension-leader end circles detected as holes | `--leaders` (opt-in! it removed real tube holes when on by default) |
| Only some hole sizes are real, the rest are symbols | `--keep-d 25.25,14` |
| Overlapping symbols make measured diameters too big | `--snap-d 26.1:25.25` |
| Dimension text frames detected as slots | `--min-slot <mm>` or `--drop-slots` |
| Centre lines mistaken for bend lines / bends missed | give them manually: `--bends-x`, `--bends-y` (manual overrides auto) |
| Outline drawn with an unusual line width | `--width <pt>` |
| Holes hidden under other geometry | `--add-holes x:y:d;…` |

### Filters built in (and why)

- Concentric symbols (≥ 3 rings on one centre) are dropped — they are weld/thread symbols, not holes.
- Text strokes, thin slivers and small boxed text frames are not slots.
- A line counts as a bend only if it **ends exactly on the outline without overshooting**. Centre lines usually overshoot.

## Lessons

- ❌ Letting a vision model "read" hole positions from a rendered image: positions drift and two models disagree.
- ❌ Reading only page 1 of a multi-page drawing: detail views on p3 were missed, so parts got outline-only geometry.
- 🟡 Inner cut-outs of frame-like parts are sometimes not closed loops in the PDF; add them manually and note it.
