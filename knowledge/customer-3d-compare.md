# Customer 3D (STEP) cross-check

Status: **in use** (since round 9, 12-09)

When the customer sends a 3D model of a weldment, import it **next to** our self-built model. Use it as the
reference for checking: it does not regenerate anything. The customer's data wins. Differences are listed for the
engineer, who decides what to change.

```
python3 pipe/cust3d.py <project> <customer.stp>
```

- Writes `projects/<code>/cust3d/compare.json` (per-part comparison) and `web/d/<code>/cust3d.json|bin` (mesh).
  The web UI then shows a **客户三维模型** tab in the document area: the customer model with the selected BOM part
  highlighted, plus the comparison tables.
- It only reads. No flat pattern, drawing or BOM is touched.

## Identify the file first
- STEP files are named after the **weldment drawing number**, and the order number is added in brackets. The drawing
  number can differ from the BOM item number: one generic enclosure drawing can serve several item numbers. Check the
  `Documentation` column of the parts list. When the STEP top level equals that drawing and its revision, it is the
  right file.
- Customer part names in the STEP are design item numbers, not the raw-material codes on the parts list. So match by
  **geometry**, never by number.

## Matching rules (what worked)
- **Multi-body parts:** split them into solids first, and count identical solids together.
- **Ignore these bodies:**
  - Unnamed `SOLID` / `COMPOUND` bodies that are envelopes (thickness estimate 2V/A > 40 mm).
  - Exact duplicates of a named part (same bounding box). They are modelling artefacts.
- **Flat plates:** thickness must be exact, and the outline is compared against the BOM blank. Try several frames and
  take the closest:
  - the OBB;
  - the world AABB;
  - the minimum-area rectangle of the main face;
  - the main face's own axes.

  The OBB is not tight for odd shapes. The minimum-area rectangle can be rotated on trapezoids.
- **Bent plates:** one dimension must equal the straight (unbent) blank side. Compute the unfolded width two
  independent ways and keep the closer one:
  1. Sum of flat face widths (outer wire, measured across the straight direction) plus bend arc lengths, all divided
     by 2. This is exact for perforated plates.
  2. Cross-section perimeter / 2 − t, cut along a **world axis** (an oblique OBB cut reads long), including cuts 3 mm
     and 8 mm from the ends. This is exact for shells with openings.

  Both are at K = 0.5. Allow about 1 mm per bend.
- **Flat bars rolled into rings or bent:** match when the cross-section matches and the volume equals L × b × t
  within 3 %.
- **Representative tubes:** the customer may model only one tube of the bundle. Scale its weight by the BOM quantity,
  and use aluminium density for aluminium tubes.
- **Standard parts inside the weldment:**
  - Identify weld nuts by DIN 929 geometry: across-corners e and height h for M6, M8, M10, M12, M16 and M20.
  - Match the remaining standard parts by quantity.
- **Holes:** a hole is a set of coaxial, equal-radius cylinder faces adding up to 360°. Bend faces and concave corner
  fillets are not holes. Compare diameter lists with our flat pattern, rounded to whole mm.

## What the first run found (5 projects)
- **Weights:** the customer weight matched the BOM within about 1 % on 4 projects. On the 5th, the extra weight was a
  fan unit modelled into the weldment that is not on the parts list.
- **Our errors:**
  - A parts-list "Text Position" row carried a real part: "Weld nut DIN929-M12 × 12". The importer had skipped it.
    Text rows that name a part are now imported as that part.
  - One plate's blank matched exactly (2 bends, 5° + 95°, R = t), but our drawing and routing treated it as flat.
    Always check that every customer part with bends has BEND in our route.
  - A Ø4.8 hole on 2 of 4 identical feet was shown only in an assembly view. The customer models these as 2 different
    parts. Look for variants whenever the customer splits one BOM row into several part numbers.
- **Expected differences (ask the engineer, don't "fix"):**
  - Holes from the customer "additional machining" sheet are not in the weldment model, because they are machined
    after welding. We add them to the laser blank via `extra_holes`. Confirm per project whether these holes are cut
    before welding or drilled after.
