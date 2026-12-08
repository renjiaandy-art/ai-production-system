# GB mechanical drawing rules (国标机械制图要点)

Status: ✅ applied in `pipe/proddraw.py` / `pipe/asm_draw.py` (engineer review 4, 2026-12-08).

This page summarises the Chinese national standards that the production drawings must follow. It is a working
summary, not the standard text. The full texts are copyrighted; read them free online (view only) at the national
standard full-text system <https://openstd.samr.gov.cn> (search by number), or buy them from the standards press.

| Topic | Standard |
|---|---|
| Line types and widths | GB/T 4457.4-2002 机械制图 图样画法 图线; GB/T 17450-1998 技术制图 图线 |
| CAD layers, colours, line widths | GB/T 14665-2012 机械工程 CAD 制图规则 |
| Sheet sizes and frames | GB/T 14689-2008 图纸幅面和格式 |
| Scales | GB/T 14690-1993 比例 |
| Lettering | GB/T 14691-1993 字体 |
| Views (first-angle projection) | GB/T 4458.1-2002 图样画法 视图 |
| Sections | GB/T 4458.6-2002 剖视图和断面图; GB/T 4457.5-2013 剖面区域的表示法 |
| Dimensions | GB/T 4458.4-2003 尺寸注法; GB/T 16675.2-2012 简化表示法 尺寸注法 |
| Item numbers and parts list | GB/T 4458.2-2003 装配图中零、部件序号及其编排方法; GB/T 10609.2-2009 明细栏 |
| Title block | GB/T 10609.1-2008 标题栏 |
| Weld symbols | GB/T 324-2008 焊缝符号表示法 (aligned with ISO 2553; the customer uses ISO 2553 System A) |
| General / geometrical tolerances | GB/T 1804-2000; GB/T 1184-1996; GB/T 1182-2018 几何公差 |

## 1. Lines (图线) — the engineer's main complaint

Thick : thin = **2 : 1**. Width groups (d, mm): 0.25/0.13, 0.35/0.18, **0.5/0.25**, **0.7/0.35**, 1.0/0.5.
GB/T 14665: A0/A1 use 0.7/0.35, A2–A4 use 0.5/0.25.

| Line | Name | Use |
|---|---|---|
| thick continuous | 粗实线 | visible outlines and edges; thread crest lines; section-plane end strokes |
| thin continuous | 细实线 | dimension and extension lines, leaders, hatching, revolved sections, thread roots, transition lines |
| thin dashed | 细虚线 | hidden outlines (only where needed) |
| thin chain (long dash–dot) | 细点画线 | **centre lines, axes, symmetry lines, pitch circles**, trajectories |
| thick chain | 粗点画线 | surfaces with special requirements (limited area) |
| thin double-dash chain | 细双点画线 | adjacent parts, extreme positions, bend lines on developed parts, initial outlines |
| wavy / zigzag | 波浪线 / 双折线 | break lines, boundary of local views |

Rules that matter for us:
- Centre lines cross at **dashes**, not gaps, and extend **2–5 mm** beyond the outline. Circles drawn smaller than
  about 8–12 mm on paper may use thin continuous centre lines.
- Every circle (hole, opening, tube end seen face-on) gets two centre lines; every cylinder or tube seen side-on
  gets its axis; symmetric views get their symmetry line.
- Dashed and chain lines start and end with a dash. Where a dashed line continues a thick line, leave a gap.
- When lines coincide, the order of priority is: visible outline > hidden outline > cutting-plane line > centre line.
- CAD colours (GB/T 14665): thick continuous white/black, thin continuous green, dashed yellow, chain red,
  double-dash chain pink. Our DXF layers follow this; the PDF prints everything black.

Our layers: `OUT` thick continuous; `THIN`, `DIM`, `TEXT` thin continuous; `CENTER` thin chain (`GB_CENTER`:
12 dash, 2 gap, 1 dot, 2 gap); `HIDDEN` thin dashed (`GB_HIDDEN`: 4 dash, 1 gap); `BEND` thin double-dash chain;
`FRAME` thick; `WELD` thick (weld cross-sections, solid fills). `$LTSCALE = 1` (patterns are in paper mm).

## 2. Dimensions (尺寸注法, GB/T 4458.4)

- Dimension lines, extension lines and leaders are thin continuous. Extension lines extend 2–3 mm past the
  dimension line and leave a small gap at the part.
- Smaller dimensions inside, larger ones outside; dimension lines must not cross each other or extension lines
  where it can be avoided. Parallel dimension lines are spaced evenly (we use 7 mm to the first row, 6 mm between rows).
- **A dimension value must never sit in another dimension's row and must not be crossed by any line.** If the
  value does not fit between its own extension lines, move it along its own dimension line, outside, to the side
  that is free (implemented in `DimSet.place_texts`).
- Holes: a group of holes is located by **one** hole (to the nearest edges); the other holes of the group are
  dimensioned hole-to-hole (pitch `n×p=L` when equal). Symmetric features: centre-to-centre across the symmetry
  line, and still one dimension to the outer edge.
- Internal rectangular openings: first the opening's length and width, then one corner to the nearest outer edges.
- Repeated features carry their count: `4×Ø12.5`, `8×R8` (the count is over the whole part, not only one view).
- Fillets: dimension the theoretical sharp corner (or the straight edge) — no enlarged detail unless the shape
  cannot be shown otherwise.

## 3. Views and sections (GB/T 4458.1 / 4458.6)

- First-angle projection: top view below the front view, left view to the right of the front view.
- If a part cannot be fully shown in three views, add a view (auxiliary, partial, bottom view); hidden areas are
  shown with full, half or local sections rather than many dashed lines.
- Cutting plane: short thick strokes at both ends (outside the outline where possible), arrows for the direction
  of view, capital letters; the section view is titled `X-X`. Hatching thin 45°; parts in contact are hatched in
  opposite directions; very thin cross-sections (≤ 2 mm on paper) may be filled solid.
- Local enlarged view (局部放大图): thin circle around the area on the main view, Roman numeral, view titled
  `I  2:1` etc.

## 4. Sheets, scales, lettering

- Sheet sizes A0 1189×841, A1 841×594, A2 594×420, A3 420×297. Choose the sheet so the views are readable; the
  customer's weldment drawings are A1/A0 at about 1:5–1:10.
- Preferred scales: 1:1, 1:2, 1:5, 1:10 (×10ⁿ); allowed 1:1.5, 1:2.5, 1:3, 1:4, 1:6; enlargements 2:1, 4:1, 5:1.
- Leaders (引出线, GB/T 4457.2 / GB/T 4458.2): thin continuous, must not cross each other or any text, may be bent once;
  item-number leaders end in a dot on the part, others in an arrow on an edge.
- Lettering heights 1.8, 2.5, 3.5, 5, 7, 10 mm; Chinese characters in long imitation Song (长仿宋), height ≥ 3.5 mm
  for titles; dimension values 2.5–3.5 mm.

## 5. Production-drawing content (shop rules from the engineer)

- A part drawing is complete on its own: never "see original drawing" / "按原图" / "待确认" on a production drawing.
  Open questions go to the review list, not onto the sheet.
- Bent parts: show the formed shape with the finished dimensions and angles (bend view), big enough to read.
- Bevel preparation: mark on the view exactly which edge gets the bevel, and show the bevel shape in a local
  enlarged view with angle, land and depth.
