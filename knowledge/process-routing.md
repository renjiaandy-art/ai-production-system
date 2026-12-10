# Process Routing Rules

Routing = ordered list of shop operations per part (`pipe/to_mes.py` base rules, refined by `pipe/sx_route.py`
after the cutting DXFs exist). Project-specific rules live in `projects/<code>/process.json`.

| Rule | Status | Where |
|---|---|---|
| Bent plate → add BEND after cutting | ✅ | `sx_route.py` (BEND lines in the DXF) |
| Plate ≤ 5 mm with a dense hole field (≥ 200 holes) → CNC turret punch (PUNCH) instead of laser — laser heat distorts it | ✅ | `sx_route.py` |
| Threaded holes → TAP; external threads → TURN | ✅ | `process.json` "tap" |
| Bevel (groove) weld → BEVEL operation, cutting length +2 mm | ✅ | `process.json` "bevel" |
| Split thick frame (30 mm): cut → bevel → weld → grind flush → drill after welding | ✅ | `process.json` "route" |
| Aluminium tubes → TUBE (cut to length); insertion/expansion is an enclosure operation | ✅ | `sx_route.py` |
| Tube-cooler enclosure: WELD (all but the late parts) → GRIND → EXPAND (insert + expand tubes, clean) → PAINT → PREP (grind paint off the late-weld edges) → WELD2 (late parts) → GRIND2 → PAINT2 → QC | ✅ | `process.json` "late_weld" |
| Split flat plate (> 2 m both sides): cut blanks → BEVEL → WELD (splice) → GRIND (flush, flatten) → PUNCH holes | ✅ | `sx_route.py` |

New operation codes added for these rules: PUNCH, BEVEL, EXPAND, PREP, WELD2, GRIND2, PAINT2 (see `schema.sql`).

✅ The "late" parts are chosen **by function**: the NDE end plate + the general lifting lugs (incl. the NDE bottom lugs
welded to it). Item numbers differ between products of the same type; set `"late_weld": {"auto": true}` in `process.json`.

## Process card content (engineer review 2)

- ✅ Every routing code used in a route must have a card text (`OPS` in `web/rk2/docs.js`); a code without text showed up as a
  bare code and was rejected. Added: PUNCH, BEVEL, EXPAND, PREP, WELD2, GRIND2, PAINT2.
- ✅ Part-specific operation text: `sx_route.py` writes `op_notes` per part (e.g. which items are left out of the first welding
  step, which tubes are expanded); `process.json` → `"op_notes": {"1.18": {"TAP": "..."}}` adds or overrides by hand.
- ✅ Dense-hole plates t ≤ 5 (≥ 40 holes): PUNCH replaces LASER as the **cutting** operation; split plates are punched per piece
  (seam outside the holes) and then spliced: PUNCH → BEVEL → WELD → GRIND → QC.
- ✅ Thick frames from strips: LASER → BEVEL → WELD → GRIND → DRILL → TAP → QC (tap drill after welding).
- ✅ Bent round bars: SAW → BEND → QC.

## Import into Heihu 小工单 (WPS plugin) `[applied 12-10]`
- **Plugin template:** 基础数据 → **BOM组合导入（工序列表）**.
- **Columns:**
  - 产品定义: 层级编号, 产品编号, 产品名称, 产品规格, 产品属性, 单位, …
  - 物料清单: 投料工序, 父项基数, 单位用量, 损耗率, 备注, …
  - 工艺路线: 工艺路线名称, 工序列表. Steps are joined with "，" (Chinese comma), e.g. "激光下料", "焊接，打磨，喷漆，质检".
- **Generator:** `pipe/hh_tsv.py <bom.json> <out.tsv>` writes paste-ready rows starting at A3.
  - 产品编号 / 工艺路线名称 follow the factory convention `图号-层级` (图号 = top code + level without the leading "1.").
  - The customer part number goes in 备注 as text (keeps leading zeros).
  - Purchased parts get no route.
- **Order matters:** 创建工艺路线 → 创建产品 → 创建物料清单.
  - If products go first, every self-made row fails with "工艺路线…不存在".
  - Failures land in a new "导入失败列表" sheet with the reason in column A.
- **Units:** the unit must already exist in the tenant (件 works; kg and 千克 did not exist on 12-10). Add units in Heihu before importing kg items.
- **"填报" doesnt upload:** it opens a new blank fill workbook from the template.
## Import into Heihu 小工单 (WPS plugin) `[applied 12-10]`
- **Plugin template:** 基础数据 → **BOM组合导入（工序列表）**.
- **Columns:**
  - 产品定义: 层级编号, 产品编号, 产品名称, 产品规格, 产品属性, 单位, …
  - 物料清单: 投料工序, 父项基数, 单位用量, 损耗率, 备注, …
  - 工艺路线: 工艺路线名称, 工序列表. Steps are joined with "，" (Chinese comma), e.g. "激光下料", "焊接，打磨，喷漆，质检".
- **Generator:** `pipe/hh_tsv.py <bom.json> <out.tsv>` writes paste-ready rows starting at A3.
  - 产品编号 / 工艺路线名称 follow the factory convention `图号-层级` (图号 = top code + level without the leading "1.").
  - The customer part number goes in 备注 as text (keeps leading zeros).
  - Purchased parts get no route.
- **Order matters:** 创建工艺路线 → 创建产品 → 创建物料清单.
  - If products go first, every self-made row fails with "工艺路线…不存在".
  - Failures land in a new "导入失败列表" sheet with the reason in column A.
- **Units:** the unit must already exist in the tenant (件 works; kg and 千克 did not exist on 12-10). Add units in Heihu before importing kg items.
- **"填报" does not upload:** it opens a new blank fill workbook from the template.
