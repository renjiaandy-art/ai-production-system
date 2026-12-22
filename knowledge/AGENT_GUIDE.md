# Agent Guide

**最高优先级法则　CAD 下料图必须 1:1。** 模型空间 1 单位 = 1 mm。未逐张实测、依据不清或实测不符，禁止下发生产。见[逐图复核要求](cad-cut-1to1.md)。

**每单必交产品总结**　开工核对[产品目录](products/README.md)和本机 AG《产品知识库索引》。按[新产品模板](products/new-product-template.md)建新类型专题和每个代号的独立案例。换版追加差异，复核后回读并报告路径、证据、待核项。只读 Agent 交候选文档。

每批重新读[新项目导入必读](import-reading.md)和[产品分组](products/groups-zh.md)。空冷器逐项核对[产品规律](products/air-water-cooler.md)。普通钢带按本批确认尺寸激光精切，已定冷拉条拼焊框按原图拆条、锯切，焊后按图钻攻。旧案例的牌号、拼法与余量不能跨单套用。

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
| 7 | Learn | model | this folder | product case, reusable rules, version history and pending questions |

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

## Import reminders

Run a new package in a separate local batch first. From the system root, run
`cadenv/bin/python3 pipe/rkpipe.py "资料目录" PROJECT`. PL-list and boom CLI entry points
also use this flow. Use `--family 空冷器` or `--family 冷却器` for ambiguous Cooling unit
orders, or `--rev G` if a tower order lacks its revision in the folder name.
Check the actual source revision and any customer amendments before choosing.

The command prints the batch ID and its project directory under
`jobs/<batch>/build/projects/<code>`. Status 0 is ready for review, 1 means gaps,
and 2 signals an input or build failure. No project or shop records are written during preview.
Read `work/<code>_导入检查.md` there. Work on this batch only. Its matching build scripts
are in `jobs/<batch>/build/pipe`. After repairing generated deliverables, regenerate
affected exports, then choose 新建项目 → 最近批次 → 重查本批. If the customer source changes,
create a new batch. Resolve any warnings before confirming the local import.
Existing orders and their manual corrections must be reconciled before replacement.
An HTTP error during confirmation can leave part of the shop data written. Verify the log
and reconcile it before retrying. The website directory and index have separate backups.

For custom imports and after repairs run `cadenv/bin/python3 pipe/import_check.py PROJECT`
with the actual project code. Use `--root` to check the staged project directory printed by the command.
Read the generated checklist in the batch work directory. Exit 1 indicates missing items,
2 indicates an incomplete check. Exit 0 still requires reviewing flagged items, checking
every applicable tab, inspecting solids, drawings and exports and recording unresolved
questions by part number. The check never approves or issues production data.


### JT4205 字体复核

中文图纸导出时嵌入可用的中文字体子集，保留可检索的文字和矢量线条。PyMuPDF 直接引用 china-s 时，部分浏览器预览会只剩数字和线条。可使用 fitz.Font("china-s").buffer 注册自定义字体，确认字形覆盖后用 doc.subset_fonts() 嵌入。系统 PDF.js 使用本地 /lib/pdfjs/cmaps/。导入后通过实际生产图纸页复核中文引线、技术要求、图框、尺寸数字和符号，再核对合并图及下载包。

黑湖上传或复核须执行产品分组文档中的“黑湖同步和导出复核”。新项目和变更均须对照本批下发清单，核对原件号、工序编号（中文工序名＋三位流水号）和中文名称、取消件用量、工序顺序及整包。上传后回读，不沿用旧回执。
