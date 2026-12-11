# Tower Boom (aerial work platform boom weldments)

Status: ⏳ 3 orders imported (BOM, drawings, cutting DXFs, routes). Not yet reviewed by engineers; no 3D yet.

## What an order looks like

The shop prepares one folder per order: `塔臂 <order no>-<rev>`. Inside:

- **Material list** (`*物料明细表.pdf`, sometimes also `*物料BOM.xlsx`). It has two levels:
  weldment number-rev → part number(-rev), qty, raw-material spec, material, cut length (tubes) or `L*W` (plates).
  - Vector PDF: `page.find_tables()` reads it cleanly. Plain text extraction splits cells (`Q460` / `C`).
  - The title can be copied from another order. Always import by the folder's order number and flag the mismatch.
- **Top drawing** `<order>_<rev>.pdf`. Its PARTS LIST names the 4 weldments: upper link, lower link, lower tower, upper tower.
  The leading `X` in the P/L column is not part of the name.
- **Weldment drawings** `<weldment>_<rev>.pdf`. Their PARTS LIST gives each part's English name, item number and qty.
- **Part drawings** (customer original `<no>_<rev>[_1_1_<ECR>].pdf`, factory copies `*工厂*`), plus:
  - **workshop laser-tube drawings** `*加尺*`: tube drawings with the shop's added length allowance. Use them for cutting, not as the design drawing.
  - **post-weld machining drawings** `*焊后*`: boring of the thick-wall pivot tubes after welding. Appended to the weldment's drawing.
  - **machined bushings** in a `*机加工*` folder: round tube, sawn, then turned.
- **Plate cutting DXFs**: `<no>-<rev>--<material>--T=<t>MM.DXF`, net outline 1:1.

## Rules (pipe/tb_import.py)

| Item | Rule | Status |
|---|---|---|
| Names | From the drawings' PARTS LIST. A shared name library is kept across orders, because some weldment drawings' lists cannot be parsed and the same part number means the same part. Chinese names come from a fixed term table; unknown terms go to the issue list | ⏳ |
| Weight | Computed from section × length (ρ 7.85). Plates use the list size or the DXF extents | ⏳ |
| Plate route | Laser up to t35, flame above; tapped blocks add TAP | ⏳ |
| Tube route | Long tubes that have a laser-tube drawing → TUBE (laser tube cutter); short spacers → SAW | ⏳ |
| Bushing route | SAW → TURN | ⏳ |
| Weldment route | Shop process flow: weld (fixture tack, then weld) → grind → shot blast → post-weld boring → shot blast again → paint → QC | ✅ from the shop's process-flow sheet |

## Cross-checks that found real discrepancies (first 3 orders)

- The material-list title belongs to another order.
- Weldment revision in the list ≠ revision of the supplied drawing.
- Plate thickness or material in the list ≠ the cutting DXF file name (e.g. T=20 vs T=22).
- Plate size in the list ≠ DXF extents. The list size may be a blank with allowance; ask.
- Part with no drawing; plate with no DXF; a new part number with no name in any drawing.

## Open

- 3D from drawings (straight rectangular tubes + bushings + plates: a good candidate for drawing-driven assembly).
- Cut lengths: the list gives lengths with tolerance; the workshop drawings add 0.8–1.5 mm. Confirm which one the saw/laser uses.
