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

## 2026-12-07 (round 2) · engineer / RJ answers

- ✅ Customer BOM can be wrong: a 20×8 bar listed 2696 is 2940 on the drawing and in the customer 3D. Produce to the drawing,
  record it in `projects/<code>/bom_fix.json`; the BOM row and the issue list show "customer BOM error" so the customer can be told.
- ✅ Flat plates whose short side exceeds 2 m (large tube sheets) are split too. Our choice (accepted for review): one straight
  seam **outside the tube-hole field**, full-width straight edge, route = cut blanks → bevel → splice weld → grind/flatten → punch holes.
- ✅ Drawing rules from review: dimensions must not overlap; hole positions must be dimensioned on the sheet (not only listed);
  **sloped edges are dimensioned by their two leg lengths** — the shop sets angles from leg lengths, an angle alone gives large errors.
  Implemented: ordinate (coordinate) dimensions from the lower-left origin with staggered text; local leg dimensions on each
  slope (angle shown in brackets as reference); small chamfers as "a×b" call-outs; fillets detected and labelled `n-R`.
- ✅ DXF file names keep the factory's historical `Q235B` wording for now.
- ✅ "Late weld" parts are defined **by function**, not item number: the NDE end plate plus the general lifting lugs
  (the type that includes the NDE bottom lugs welded to it). Item numbers differ per product; the function is the same.
- ✅ Bend inner radius rule confirmed: t3→R4, t4→R5, t5→R6, t6→R8.
- ✅ Customer sheets showing one part in several views: views stacked **vertically in one column are the same part**
  (section / developed / isometric). Used to rebuild the air-inlet cowl brackets (items 4/5, mirror pair mounted upside-down).
- 🟡 Height datum of the cowl brackets/feet derived from the front-view chain 2 / 75 / 1028 / (1178) / (105) / 70; it closes
  with the box height 1335 and the A-A overall depth 915 — awaiting engineer check.

## 2026-12-07 (round 3) · air-inlet cowl completed

- ✅ Every leader-numbered item on the customer drawing must end up in the 3D — internal stiffeners included. Missing them was the
  main complaint. Method: read each section that looks at a wall from inside (B-B = front-plate side, C-C = back-plate side,
  partial top view, A-A) and list every leader number with its view; then place them.
- ✅ Cross-checks that confirmed the readings: centre bar length 200 = top to ring; bottom bar 116 = bottom to ring;
  side bar 284 = wall (Y 780) to ring (Y 496); 2 × 1546 ring halves = π × 984; tube end cut 22° = plan angle of the side tubes.
- ✅ Lifting lugs on this product have no strict position — place them where the customer isometric shows them.
- 🟡 New `asm.json` primitives: `bar` (any direction), `tube` (single hollow tube), `ring` (full or partial ring band).
- 🟡 Rolled flat bars get SAW → ROLL; steel tubes get TUBE (tube cutter) with the end-cut angle in the drawing notes.

## 2026-12-07 (round 4) · engineer review 2 (all six products)

- ✅ Core requirement: production drawings must look like the customer originals — clear dimensions, rich detail, no large empty
  areas. Rebuilt `pipe/proddraw.py`: standard scales per view, break symbol for long parts (aluminium tube example),
  chain dimensions packed by level, virtual sharp corners, detail views for crowded corners, side/thickness view.
- ✅ Bent parts need a bend drawing (formed section with leg lengths and angles) in addition to the developed view.
- ✅ Flat plates > 2 m (tube sheets 1.2/1.4 and end plate 1.5): split **2 m from the bottom**, same rule for all of them.
- ✅ Dense-hole plates t ≤ 5 are blanked on the CNC turret punch (PUNCH is the first operation, also for split pieces).
- ✅ Process cards must show the full requested sequence with content per operation (weld all but late-weld items → grind →
  insert and expand tubes → paint → strip paint at late-weld edges → weld late items → grind → touch-up paint). The new trades
  had no text in the card template; now every operation has a description and part-specific text (`op_notes`).
- ✅ Bevel: K-shape, both faces, 2–3 mm root face.
- ✅ Chamfers: `n-C3` with a leader to the chamfer.
- ✅ Flange holes: dimension the bolt circle (PCD) from the axis centre, not x/y.
- ✅ Assembly drawing (1.0) needs weld positions and symbols, important tolerances and item balloons → `pipe/asm_draw.py`.
- ✅ Thick frames welded from strips must show the strips' own shapes and sizes (frame_split).
- ✅ Bent round-bar handle: route needs BEND and the drawing the bend dimensions (190×55, R5, blank 272).
- ✅ A 30×30 t20 block with a centre M10 tapped hole had been taken from a history drawing whose centre lines were read as
  bend lines → manual override. Lesson: a history-drawing match on a tiny part must be checked for "bend lines" that are really
  centre lines.
- ✅ A cover strip had x/y of its holes swapped (3 of 4 holes outside the part) — fixed; check every hand-read hole list against
  the part outline (holes must lie inside).
- ✅ Wire-mesh cover: two strip types welded into a frame, mesh welded inside → sub-assembly drawing from `sub_asm.json`.
- ✅ Cowl lifting lug position comes from section A-A: 174 from the front plate inner face, top 80 below the top; a4 all round,
  ISO 5817-C.
- 🟡 Inlet/outlet frame strips: top/bottom strips full length, side strips between them (our choice; original only shows 4 strips).

## 2026-12-07 (round 5) · RJ review of the new drawings

- ✅ Break symbol: **one break per view**, and only where the section is identical on both sides (the symbol means "the two
  sides are the same"). Never across a sloped or cut end. Implemented: every non-horizontal outline edge blocks its whole
  x-range from breaking; only the largest free interval is used.
- ✅ A split part's overall drawing is a **split overview** only: outline, bend lines, seams, each piece's number and size,
  chain of piece widths and the total. Hole/bend details live on the piece drawings (`split_overview` in `pipe/proddraw.py`).
- ✅ Sheet layout logic of the customer drawings: place the views, then fill the remaining space with an isometric view
  and detail views (sometimes with index letters). Implemented: largest empty rectangle on the sheet → isometric view of the
  part (folded for bent parts) or of the assembly.
- ✅ Dimensions stacked small inside / large outside; **symmetric features are dimensioned centre-to-centre across the centre
  line** (e.g. 1960 between a symmetric hole pair, 1750 / 600 for a symmetric outline), not chained from one edge.
- ✅ 3D: a top cover (Cover D180) was missing on the product whose 3D comes from the customer STEP. Covers are separate BOM
  drawings and are not in the enclosure STEP. Same-type products built from drawings had them. Fix: `mesh_extra.json`
  "plates" places a part from its own cutting DXF at an opening found on the STEP shell (hole Ø80 + PCD180 on the top;
  10-hole pattern 306×256 on both side walls for the purge-air covers). Check every BOM cover / lid / plate that is not
  part of the enclosure STEP.

## Round 6 (12-08) — weld callouts, sections, finished view of split shells
- Every weld that has to be made must be called out with a leader; "same weld marked once" is not enough. → one local section node
  per weld region, symbol tail `n处` only for truly identical joints of the same item pair.
- Where the three views cannot show a part, add a view; hidden areas need a (local) section. → automatic full section for hidden
  BOM items; local sections across every weld.
- The split overview must also show the finished product: side view after bending and welding, finished sizes and weld process.

## Round 7 (12-08) — interference, GB line standard, self-contained part drawings
- 3D must be interference-free: a lug floated in the air, a support tube had square ends running through both plates.
  → `pipe/interf.py` (ray-parity solid overlap, two ray directions, plus "touches nothing" check) runs on every model;
  lugs are welded against an edge, tubes between plates get mitre-cut ends (`tube.cut`).
- Lugs that pass through K-slots must be centred in the slot read from the plate outline; bottom bars sit against the
  wall, cross bars between them; middle tube-support plates sit on the bottom plate (original A-A).
- Finding kept for the engineer: in all five coolers (2D drawings and the customer STEP alike) the middle support
  plate's holes are exactly 5.0 mm higher than the tube-sheet holes — treated as customer design, to be confirmed.
- Drawings must follow GB line rules: thick outlines, thin dimensions, chain centre lines on every circle, axis and
  symmetry line (`knowledge/standards/gb-mechanical-drawing.md`).
- Dimension values may not sit in another dimension's row or be crossed by extension lines; hole groups are located
  by one hole, the rest hole-to-hole; inner openings get length × width first; counts like 8×R8 are whole-part counts.
- No "see original drawing", "to be confirmed" or customer view names on production drawings.
- Crowded parts move to A2/A1 (at most one scale step larger than A3); weldment drawings aim at ~1:10 on A2/A1 like the
  customer's sheets; weld symbols on the main views only with short leaders (the rest are in the section nodes).
- Engineer answers (12-08 afternoon):
  - Unmarked fillet welds: **leg length z = 1.2 × thinnest plate** (symbol z, not a = 0.7t).
  - Plates spliced because of length always get a **K-groove** (double bevel 45°): land 1 mm for t ≤ 5, 2–3 mm for t > 5.
  - Cooler NDE end plate 5 is mounted **inclined**: top 20 mm further out than the bottom (original sheet 1, F-17 "20");
    the gap between plates 4 and 5 is smaller at the bottom. With it the 560 strip 18 fits up to strip 17.
  - 5 mm higher holes in the middle support plate: confirmed as design.


### Round 7b (12-08 evening) — engineer follow-ups

- **Bevelled flat bar ends were drawn as a notch** (lines from the end corners inwards). A K-bevel end is a
  *cone*: the top and bottom faces stop at depth c = (t − land)/2 from the end and slope to the land at the end face;
  the front view also shows the bevel/face edge line at c from each end. The enlarged view measures each 45° between
  the end-face extension line and the bevel face (small angle, not the reflex angle; ezdxf 3-point angular dims run
  counter-clockwise from p1 to p2).
- **Flange holes around a rectangular opening (non-uniform pitch)**: start at the top-right hole and go clockwise; for
  each neighbouring pair give the horizontal and vertical pitch (skip zero); stop as soon as every distinct hole row and
  column is dimensioned (symmetric rest needs no repeat). Then one hole to the opening edges (both directions).
  Dimensions on the same side line up as one chain outside the hole ring (small inside), the opening L × W goes
  outside the chain; if one side has no room inside the plate, put the chain on the opposite side using the matching
  holes. Uniform patterns keep n × p = total.
- Only holes in a narrow band around the opening belong to its flange group; other holes nearby are a separate group.
- Centre lines must not pass through dimension numbers — move the number along the dimension line.
- Additional machining drawings (customer "add. mach." sheets with a motor-size table) are applied as extra holes on
  the flat pattern via `process.json` → `extra_holes`; holes that coincide with an existing larger hole are not added
  and go to the review list for the engineer.
- Working mode: the engineer keeps reviewing and sends findings; fix the finding **and the same kind of problem
  everywhere**, then regenerate only what is affected with `pipe/redraw.py <code|all> <parts|*> [--asm]` (part
  drawings → review list → optional 3D + weldment drawings → upload → export zip). A full import is only for BOM /
  routing changes.

### Round 7c (12-08 night) — bend view readability
- Engineer: "bend-forming view scale larger; dimensions clustered and hard to read; some need detail enlargement".
- Root cause: bend view scale was chosen to fit the whole section into a fixed 125×88 box, so long flanges forced 1:20+ and short flanges vanished.
- Fix: bigger box from free sheet space + broken long edges + scale from shortest edge; dims moved outside angle arcs. Only bend views changed; partial redraw of all parts (no re-import).

### Round 8 (12-09) — dimension readability on project 1
- Engineer flagged:
  - Dense corner dimensions on the finished side view.
  - Weld leaders hugging dimension text.
  - Leader shoulders along dimension lines.
  - Leaders drawn vertical or horizontal, or parallel to the target edge.
  - Bend views too small.
  - The cover-plate assembly card showing two plates 2180 apart "not changed at all".
- Owner's method: split dimension types into two drawings.
- Fixed generically (leader rules, 2-sheet split, detail views, bend band, occurrence per mounting place). Redrew only project 1 with `--asm`.

### Round 9 (12-09) — customer 3D models arrived for 5 projects
- The owner asked to import them as a separate "customer 3D" tab and compare them with our self-built models.
  Customer data is the reference; serious customer-side inconsistencies go to the owner, who takes them to the customer.
- Method and rules: see `knowledge/customer-3d-compare.md`.
- **Checks done:** plates, bent unfolds, bars and standard-part quantities.
- **Fixed now:** parts-list text rows that name a real part (M12 weld nuts × 12) were being skipped. That project's
  BOM was updated through the `--route` path (no full re-import).
- **Found, pending the engineer:**
  - A plate that is bent in the customer model is flat in ours: route has no BEND.
  - A Ø4.8 hole on 2 of 4 feet.
  - Additional-machining holes: confirm cut-before-weld vs drill-after.
  - Frames t30 have 20 holes each in the customer model and none on our flat pattern.

## Round 10 (12-09, second review sheet)
- A review file can carry an older sheet next to the new one. Diff it against what was already applied (git log of the same day) before re-fixing.
- "R missed" was mostly geometry: library flat patterns are polygonised, so small fillets become 1–3 short edges, and shallow R corners are invisible. Customer originals mark them, so they have to be inferred.
- Dimension values must never leave their dimension line. A leader for a number reads as a callout.
- One generic projection (segment-wise cos of the bend angle) turns the flat pattern into a formed front view, so existing plate dimensioning can be reused for bend drawings.

## One-piece bend review (12-13)

- The drawing showed a curved bend while two rectangular extrusions overlapped at the corner.
  Looking at the enlarged detail alone missed the defect. Section the exported assembly as well.
- A side-view leader and the matching pair of coaxial STEP faces established the inside radius.
  Keep the opening radius separate. Record both bend radii and the sheet thickness on the detail.
- Use the same verified solid for web and STEP. Compare the regenerated blank, formed views,
  adjacent contacts and merged sheets using the [formed plate checklist](../formed-plates.md).


## 空冷器复核补充 · 新项目逐批读库

- ✅ [每批重读知识库](../import-reading.md)，按[空冷器产品规律](../products/air-water-cooler.md)核对。先认总装与子件，再沿基准、孔群、接触面检查位置。成形件与下料分片分开计数。
- ✅ 冷拉条框逐角核接缝，明确通长、内嵌或错缝，逐根锯切，不出激光图。普通钢带按签认尺寸精切，模型长与下料长分列。核对页内模型、STEP 和整包，实例数没变也要实测最新位置。
- 🟡 本机 AG《空冷器项目复核案例》保留按件依据和待核项。历史记录只反映当时条件。

- ❌ 早期“坡口扁钢一律加 2 mm”“上下通长”“整板切框”的做法不能套作通则。该批图样与模型的 2940 mm 是设计长度，实际下料查签认明细。已取消补偿的件不得自行加回。旧记录保留供追溯。

## 多产品导入复盘 · 产品专题与项目案例分开

- ✅ 每次来新产品，都要按[模板](../products/new-product-template.md)留下独立总结。开工先读库，先查[产品目录](../products/README.md)，交接前回读新文档。
- 🟡 跨产品易错点包括同号多种长度、同一轮廓反向折弯、预孔与焊后孔混淆、标准件模型数量与供货范围不同、只有子总成模型却缺整机定位。分别用实际接口、孔型、生产阶段和物料层级复核。
- ⏳ 历史工艺、评审方案、训练资料和估算不代表其他产品已放行。未验证的经验写明适用条件和待核问题，不能升级成通则。
