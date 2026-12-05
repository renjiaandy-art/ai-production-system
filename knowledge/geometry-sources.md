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
