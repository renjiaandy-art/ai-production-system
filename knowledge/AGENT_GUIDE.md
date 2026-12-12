# Agent Guide

How an AI agent should turn a customer's drawing package into production data with this system.

## The one-line principle

**Scripts do the work, the model makes the judgement calls, measurable checks are the referee,
engineers sign off, and every correction is written back into this knowledge base.**

A model must never "imagine" geometry. Every dimension must come from one of: the customer's 3D,
the vector content of the customer's PDF, a dimension printed on the drawing, the BOM, or a rule in
this knowledge base. If none of these gives the answer, mark the item ⏳ and say why.

## Inputs

- Customer PL BOM (e.g. Teamcenter `*-PL-*.xls`): item tree, find numbers, material, quantity, raw (blank) size.
- Customer drawings (PDF, usually vector exports from CAD; text is often outlined, i.e. not searchable).
- Customer 3D (STEP/SLDASM) — only sometimes available.
- Historical flat-pattern DXFs of similar products (the factory's own library), if any.
- The factory's equipment ledger (laser bed size, press-brake tonnage/length…).

## Pipeline

| # | Step | Who | Tool | Output |
|---|---|---|---|---|
| 1 | Import BOM, build the hierarchy, map materials | script | `pipe/sx_import.py` | hierarchical BOM, plate list (`plates.json`), MES import sheet |
| 2 | One flat-pattern DXF per plate | script + model | `pipe/sx_dxf.py`, `pipe/vex.py` | DXFs with a geometry class (see geometry-sources.md) |
| 2b | Part production drawings (scale, breaks, details, bend drawing, routing) | script | `pipe/proddraw.py`, `pipe/sx_route.py` | A3 DXF+PDF per part, routes with per-operation text (see production-drawings.md, process-routing.md) |
| 3 | 3D: customer STEP if present | script | `pipe/sx_mesh.py`, `pipe/sx_step.py` | assembly mesh |
| 3' | 3D: otherwise assemble from drawings | **model reads drawings** → script builds | `projects/<code>/asm.json` → `pipe/asm3d.py` | assembly mesh, per-part "why" notes |
| 3b | Assembly / weldment drawings | script | `pipe/asm_draw.py` (+ `projects/<code>/sub_asm.json` for covers not in the 3D) | 3 views with hidden lines removed, balloons, parts list with drawing numbers, weld symbols |
| 4 | Self-check | script + model | `pipe/tools/asmcheck.py`, compare with drawing views | overall dimensions match, no collisions, counts match BOM |
| 5 | Review list | script | `pipe/sx_review.py` | checklist ordered by risk (high / medium / low) |
| 6 | Engineer review | human | the web system + `review/feedback-template.md` | findings |
| 7 | Learn | model | this folder | lessons-log entry, rule update, script fix |

## Where the model is required (cannot be scripted yet)

- Choosing the right view/page/region of a drawing for each part, and the right scale.
- Deciding bend lines vs. centre lines when the drawing style is ambiguous.
- Writing `asm.json`: which way each part faces, where its reference point sits, bend directions.
- Resolving conflicts (drawing says one thing, BOM another) — always report the conflict, never silently pick.

## Golden rules

1. **Read every page.** Main drawings often have 3–4 pages: p1 assembly views, p2 developed shell + sections, p3/p4 part details. Early mistakes came from reading only page 1.
2. **Cross-check counts.** Holes in a tube sheet = number of tubes = BOM quantity. Any mismatch is a finding.
3. **Cross-check overall dimensions.** After assembly, overall length/height must equal the drawing's overall dimensions.
4. **Every part gets a "why".** Write in `asm.json` which view and which dimension placed the part. Engineers verify by reading it.
5. **Never fabricate data to make things look complete.** Unknown → unplaced + note. A missing part is better than a wrong one.
6. **Label confidence honestly.** Use the geometry classes and status tags; never promote your own inference to ✅.
7. **Keep customer data out of git.** Code and generic rules only.
8. **Every project must be complete (owner's iron rule, 12-11).**
   - A part with no 3D: build it from the customer's CAD drawings.
   - A part with no drawing: project the 3D model into an engineering drawing.
   - After every import, audit each part for 3D, production drawing, route and name. Close every gap, or list it in the issue list with the reason. "Imported but empty" is not done.
9. **CAD export must be editable solids (owner, 12-12).** Designers edit the exported STEP/IGES in SolidWorks. Every geo entry that is only a display mesh must point (`step`) to an exact B-rep solid, built by `pipe/geo_step.py` (customer STEP solids, primitives from their parameters, tube bundles rebuilt from the mesh) or written by `tb_model.publish`. Fillets are applied one face loop at a time after `unify`, and every solid is checked with `BRepCheck` and a STEP round trip. Before a release, export the whole project through `/api/cad` and confirm: no placeholder bodies, no loose shells, no invalid solids.

## Coordinate conventions

- Specs (`asm.json`) are written **Z-up**, X along the machine length, Y transverse, mm.
- The web viewer (three.js) is **Y-up**; scripts convert with (x, y, z) → (x, z, −y). Never write Y-up into specs.
- Part local frame: flat-pattern x, y (origin = lower-left of the outline's bounding box), z = thickness 0..t.
