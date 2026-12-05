# BOM and Flat-Pattern Splitting ("拆图")

Rules for going from a customer PL BOM to one cutting drawing per plate, the way the factory's
technicians do it by hand.

## Customer PL BOM (Teamcenter export)

- 🟡 Plate rows are recognised by a material text like `Plate EN10029-<t>A` (t = thickness).
- ✅ Material `S235JR` is produced as `Q235B` (equivalent Chinese grade used by the factory).
- ✅ The blank size to cut is the BOM **Raw Measure**, not the finished size.
- 🟡 Multi-level BOMs must be matched per sub-assembly; matching flat across the whole tree gives wrong find numbers.
- ✅ The hierarchical BOM format ("有层级") is the one the MES import uses (agreed with the factory).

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

- ⏳ Long shells are split by technicians into 2–3 pieces because of the laser bed size. The split rule
  (where to cut, overlap/weld prep) is not encoded yet. Needs the factory's rule + equipment ledger.
- ⏳ When to combine small strips into one blank (nesting/production habit) — waiting for engineer input.
