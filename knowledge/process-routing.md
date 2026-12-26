# Process Routing Rules

每批重新读[新项目导入必读](import-reading.md)和[产品分组](products/groups-zh.md)。空冷器逐项核对[产品规律](products/air-water-cooler.md)。普通钢带按本批确认尺寸激光精切，厚窄边框默认用冷拉扁钢锯切、拼焊，焊后按图钻攻，见[本厂默认做法](shop-defaults.md)。做法跨单沿用，牌号和尺寸按本单原图。

以下密孔数量阈值、拼缝、先冲后焊或先焊后冲为不同阶段样本。按本批材料、孔型、变形要求、设备能力和工艺签认决定，不能任选一个阈值。

Routing = ordered list of shop operations per part (`pipe/to_mes.py` base rules, refined by `pipe/sx_route.py`
after the cutting DXFs exist). Project-specific rules live in `projects/<code>/process.json`.

| Rule | Status | Where |
|---|---|---|
| Bent plate → add BEND after cutting | ✅ | `sx_route.py` (BEND lines in the working DXF only, excluded from the [1:1 cutting file](cad-cut-1to1.md)) |
| Plate ≤ 5 mm with a dense hole field (≥ 200 holes) → CNC turret punch (PUNCH) instead of laser — laser heat distorts it | ✅ | `sx_route.py` |
| Threaded holes → TAP; external threads → TURN | ✅ | `process.json` "tap" |
| Bevel (groove) weld → BEVEL when specified. Apply +2 mm only with explicit job approval | ✅ | `process.json` "bevel" |
| Split thick frame (30 mm): cut → bevel → weld → grind flush → drill after welding | ✅ | `process.json` "route" |
| Aluminium tubes → TUBE (cut to length); insertion/expansion is an enclosure operation | ✅ | `sx_route.py` |
| 空冷器机壳五单样本，按本批签认复核各步。WELD → GRIND → BLAST → PAINT → EXPAND → LEAK → PREP → WELD2 → GRIND2 → PAINT2 → SEAL → QC | ✅ | `process.json` "late_weld" |
| Split flat plate (> 2 m both sides): cut blanks → BEVEL → WELD (splice) → GRIND (flush, flatten) → PUNCH holes | ✅ | `sx_route.py` |

New operation codes added for these rules: PUNCH, BEVEL, EXPAND, PREP, WELD2, GRIND2, PAINT2 (see `schema.sql`).

✅ 按功能和胀管通道确定后焊件，核对非驱动端端板及相连零件。吊耳有先焊实例，须逐单核工序。历史 `late_weld` 自动识别结果需人工复核，不能跨单照抄件号。

## Process card content (engineer review 2)

- ✅ Every routing code used in a route must have a card text (`OPS` in `web/rk2/docs.js`); a code without text showed up as a
  bare code and was rejected. Added: PUNCH, BEVEL, EXPAND, PREP, WELD2, GRIND2, PAINT2.
- ✅ Part-specific operation text: `sx_route.py` writes `op_notes` per part (e.g. which items are left out of the first welding
  step, which tubes are expanded); `process.json` → `"op_notes": {"1.18": {"TAP": "..."}}` adds or overrides by hand.
- ✅ Dense-hole plates t ≤ 5 (≥ 40 holes): PUNCH replaces LASER as the **cutting** operation; split plates are punched per piece
  (seam outside the holes) and then spliced: PUNCH → BEVEL → WELD → GRIND → QC.
- ✅ 冷拉扁钢拼焊框按锯切、按图制备坡口、组焊、磨平校平、钻攻、检验处理。旧记录中用激光切条的路线仅限明确批准板材切条的项目。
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

## 推送报工系统前核工序

- **焊后的工序只写在总成上。** 焊后镗孔、配钻、配攻是对整个焊件做的，单件再写一遍，车间就要报两次工。单件写到它离开单件状态为止，备注一句“焊后随总成加工”。
- **单件路线里不写焊接。** 单件里出现焊接，多半是把总成的工序抄了下来。
- **图上写“这里不要喷漆”，说明整件要喷漆。** 总成路线里没有喷漆就是漏了。
- **公差百分之几毫米的孔不写普通钻孔**，写铣或铰，激光也不切这个孔。
- **折弯件上的扩孔，先查工厂以前怎么排。** 大平面上的孔通常在平板时扩好再折。靠近折弯线的孔另外核，怕被拉变形。
- 原始资料夹里的工厂物料清单常写着简要工艺，比自己推的可靠，先找它。
- 改已经推上去的工序前，先查有没有开过任务。没开过可以直接改，开过的要先和车间说。
