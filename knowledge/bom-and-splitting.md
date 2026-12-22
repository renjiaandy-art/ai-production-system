# BOM and Flat-Pattern Splitting ("拆图")

Rules for going from a customer PL BOM to one cutting drawing per plate, the way the factory's
technicians do it by hand.

## Customer PL BOM (Teamcenter export)

- 🟡 Plate rows are recognised by a material text like `Plate EN10029-<t>A` (t = thickness).
- ✅ Material is shown **as on the customer BOM** (`S235JR`) in BOM, routing and drawings (engineer review 2026-12-07).
  ❌ Earlier rule "show S235JR as Q235B" was wrong for the BOM/drawings. The cutting-file *names* keep the factory's
  historical pattern with `Q235B` — ⏳ to be confirmed.
- ✅ Record **Raw Measure** separately from the finished size. Verify the approved cut size. Laser precision cuts use the signed value without extra stock. A welded frame’s bounding box does not give its individual bar lengths.
- 🟡 Multi-level BOMs must be matched per sub-assembly; matching flat across the whole tree gives wrong find numbers.
- ✅ The hierarchical BOM format ("有层级") is the one the MES import uses (agreed with the factory).

## Part names

- ✅ Names must be distinguishable: role first, then size (`DE tube sheet t5`, not `Plate t4` ten times). Roles come from
  `projects/<code>/roles.json` or the text before the colon in each `asm.json` "why"; fallback `Plate t4 1046×887`.
- ✅ Tubes marked `AW6060` / `AW-6060` are aluminium cooling tubes (EN AW-6060), cut to length (TUBE), not bought complete.

## DXF naming rule

```
平板型式 - <drawing no>A-<rev>-<find no> Q235B,<qty>件,t<thickness>.DXF
```

- ✅ `<rev>` comes from the **drawing PDF's revision**, not from the BOM.
- ✅ If a sub-assembly has no drawing of its own, use the drawing number in its "Represented By" field.
- ✅ A part that is a single plate gets **no** find-number suffix.
- 🟡 Measured on a real product: 22 of 25 plates matched the technicians' own split exactly. The misses were:
  - human splits of one BOM plate into several pieces (e.g. a long shell split for the laser bed);
  - strips combined into one blank;
  - a small pad that was in the BOM but never drawn.

## Open questions

- 🟡 Historical split examples only. Verify permission and seam locations for this order. Plates wider than 2 m: bent plates split at bend lines, flat plates one seam 2 m from the bottom; thick frames from 4 strips (rules in production-drawings.md, code pipe/sx_split.py, pipe/sx_dxf.py).
- ⏳ When to combine small strips into one blank (nesting/production habit) — waiting for engineer input.

- ✅ Order quantity (units per order) is the project "sets" value (project list in the web UI, stored in web/d/index.json). Re-import keeps it; MES tasks are imported per unit × sets (qty_is_total false). BOM, drawings (n件/套) and DXF names stay per unit.
