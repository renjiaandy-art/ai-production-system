# Lessons Log

Append-only. Newest at the bottom. Each entry: date · product type · source (engineer / STEP / AI) ·
what happened · rule · status · commit.

## 2026-12-04 · air-water cooler · AI + customer STEP

- Chain dimensions start at the DE tube sheet inner face; shell overhang 6 (DE) / 20 beyond NDE end plate. Source: STEP calibration. ✅ → products/air-water-cooler.md
- Lug height from K-notch geometry. Source: AI, matches 3 annotated heights. 🟡
- Main drawings have 3–4 pages; reading p1 only lost detail views. ❌ old practice → drawing-reading.md
- Vision-model reading of hole positions replaced by PDF vector extraction (class V). → drawing-reading.md, geometry-sources.md
- Leader-circle filter removed real tube holes when always on → made opt-in. → drawing-reading.md
- LAN lag caused by in-browser triangulation of large perforated plates, not by the network. ✅ → viewer-performance.md


## 2026-12-07 · air-water cooler · engineer review (6 products, ~130 rows)

Source: the factory's engineers checked every BOM item of the 6 generated products. Rules extracted
(generic wording; per-product details stay in the private project folder):

**Process / routing**
- ✅ Welded enclosure sequence: weld everything **except the tube-side cover plate and its mating parts**
  → grind → insert the aluminium tubes and expand them (fix + clean) → paint the whole enclosure →
  grind the paint off the edges where the cover plate goes → weld the cover plate and its mating parts →
  grind → paint again. Welding the cover first blocks tube insertion.
- ✅ Bent parts need a bending operation in the routing.
- ✅ Plates ≤ 5 mm with dense hole patterns (tube sheets, baffles) are **CNC turret punched**, not laser cut — laser heat distorts thin perforated plates.
- ✅ Threaded holes need a tapping operation; external threads on round parts need a turning (threading) operation.
- ✅ Parts joined by bevel (groove) welds: the bevel must appear in the drawing and the routing; allow for weld shrinkage — add **2 mm** to the overall length of a bevel-welded flat bar.
- ✅ Thick plates (30 mm) that are split: bevel at the joint, weld, grind flush, **drill the holes after welding**.

**Splitting**
- ✅ Plates wider than **2 m** are split for the shop. Split **at bend lines**, starting from the middle and working outward, each piece ≤ 2 m.

**BOM / material**
- ✅ Material must be shown as on the customer BOM: **S235JR** (do not substitute a local grade in the BOM/drawing material field).
- ✅ Tubes with "AW6060"/"AW-6060" are **aluminium cooling tubes** (not steel pipe).
- ✅ BOM names must be distinguishable at a glance: "Plate t4" repeated many times is useless; show the part's role/feature first.

**Production drawings** (follow the shop's existing drawings in its archive; international standards)
- ✅ Extension lines must touch the measured edge; dimension text must be legible and never cross lines (offset or lead out when needed).
- ✅ Every part number must be ballooned on the assembly; add sections, detail or bottom views where crowded.
- ✅ The parts list must carry each part's drawing number.
- ✅ Weld symbols on every weld joint (also without crossings; use extra views).
- ✅ Hole sizes and positions must be dimensioned, with size and position tolerances.
- ✅ Slopes: dimension the angle; dimension notches and hole positions.
- ✅ Bent parts need a flat pattern: bend lines, distance from the edges, bend direction (up/down) and angle.
- ✅ Tubes and flat bars need their own production drawings.

**3D**
- ✅ Model every part 1:1 like mechanical CAD: revolve for rotational parts, extrude for prismatic parts. A tube bundle is an array of **hollow tubes**, never a box.
- ✅ Model from the product structure: tubes pass through the plate holes. The tube holes of intermediate baffles are **deliberately not in line** with the tube sheets, so the tubes are clamped and do not vibrate or rattle in service.
- ✅ After modelling, compare the 3D with the drawing at **feature points** — e.g. project one distinctive locating hole and check it lands on the drawing.
- ✅ Standard parts shown semi-transparent; keep a standard-part library and add new ones as they appear.
- ✅ Engineers locate views by the drawing's zone grid (sheet / letter / number, e.g. "sheet 3, M–G-8–13"). Use zone references in notes.
