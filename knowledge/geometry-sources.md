# Geometry Sources and Trust Levels

Every generated flat-pattern DXF records where its geometry came from (`pipe/sx_dxf.py`). The review
checklist (`pipe/sx_review.py`) orders parts by risk from this class.

| Class | Source | Risk | Notes |
|---|---|---|---|
| **S** | Customer 3D (STEP), unfolded | low | Best source. Bent parts must be unfolded; check bend deductions. |
| **V** | Vector extraction from the customer PDF (`vex.py`) | low | Dimensions equal the drawing. Still check bends and hidden holes. |
| **A** | Factory history: same part number | low | Size-validated against the BOM. |
| **B** | Factory history: sibling part, same size | medium | Hole pattern may differ — check holes. |
| **C** | Factory history: sibling part, stretched to size | medium/high | Stretching moves holes; check every hole. |
| **R** | Drawing read by a vision model | medium at best | Confidence capped at "medium". Prefer V whenever the PDF is vector. |
| **D** | Outline only, from BOM raw size | high | Holes, notches, bends missing — must be completed. |

Rules:

- 🟡 History matches (A/B/C) are only accepted when the size matches the BOM raw measure.
- 🟡 When a part can be done as V, redo it as V instead of R.
- ⏳ How the factory applies bend allowance / K-factor to blanks has not been confirmed by engineers yet.

## vex.py (vector extraction) fixes, 12-12 `[applied]`
- **Holes with a leader on them were dropped** (the `--leaders` filter), so 8 holes went missing on the 0652 housing. A leader-ended circle is now kept when its diameter matches other real holes.
- **Symbols are not holes:**
  - a "⊕" position symbol inside a feature-control frame (frame lines just above and below the circle);
  - a "Ø" text glyph (a straight slash through the centre ending ≤2.1r).
- **Hole diameters are snapped** to 0.5 or 0.1 when within 0.03 (10.52 → 10.5, 27.98 → 28). Otherwise one size splits into two groups.
- **Openings:** when an opening is within 2% of its bounding rectangle, it becomes that rectangle with the original corner R. Leader arrowheads that merged into the outline caused the "spikes".
- **proddraw:**
  - a rectangle notch's four corners are concyclic, so arc detection now rejects turns over 50°;
  - a PCD needs roughly even angular spacing (a 4-hole trapezoid is concyclic too).
