# 塔臂产品规律

适用于连杆臂和塔臂分成多个焊接子总成，靠铰点、轴套与耳板连接的臂架。先分清下连杆臂、上连杆臂、下塔臂和上塔臂。四个子总成分别有模型时，还要核总装相对位置及运动关系。顺序陈列只能用于查看。

## 塔臂导入复核

1. 核订单代号与版次，再逐层核总图、子总成明细、零件图、工厂加尺图、下料图和焊后加工图。物料表标题、文件名与图签可能不一致。保留冲突，按本批有效依据判定。
2. 以铰点轴线为原点，标管长方向、宽窄面、内外侧和朝上面。从管端和轴心分别反查孔距。主管、隔套管、机加工轴套分开判工艺。加尺只进入对应工序，不能改变设计铰距。
3. 耳板先对孔轴，再用第三特征、圆弧缺口或坡口面辨镜向。凸轮按转轴和径向边定位。检查锥孔大端、凸台、塞焊孔、导杆、油管通道和接头板。检具的反形轮廓不得作零件下料。
4. 核板厚、牌号、精确圆弧外形及切管端部。预孔、焊后镗孔、倒角和成品孔各有依据。以组焊图和工艺卡检查同轴加工、清理、涂装和防护顺序。
5. 逐件把正视、俯视、侧视和轴测投影与原图并排。子总成内查实际相交和间隙，再查各铰点是否对轴。小于软件报警阈值的穿插也要解释。无完整装配证据时列出未定位部分。

**适用边界**　已有三单具备分总成资料和部分工程复核意见。整体摆位、贯穿锥孔方向及局部相交仍有待核记录。下文保留旧版建模和复核记录，涉及板厚上限、加尺、切割方式、旧版直角折弯近似和加工余量时，按本批设备、签认工艺和真实圆角截面复查。

## 历次塔臂方法记录 · What an order looks like

The shop prepares one folder per order: `塔臂 <order no>-<rev>`. Inside:

- **Material list** (`*物料明细表.pdf`, sometimes also `*物料BOM.xlsx`). It has two levels:
  weldment number-rev → part number(-rev), qty, raw-material spec, material, cut length (tubes) or `L*W` (plates).
  - Vector PDF: `page.find_tables()` reads it cleanly. Plain text extraction splits cells (`Q460` / `C`).
  - The title can be copied from another order. Always import by the folder's order number and flag the mismatch.
- **Top drawing** `<order>_<rev>.pdf`. Its PARTS LIST names the 4 weldments: upper link, lower link, lower tower, upper tower.
  The leading `X` in the P/L column is not part of the name.
- **Weldment drawings** `<weldment>_<rev>.pdf`. Their PARTS LIST gives each part's English name, item number and qty.
- **Part drawings** (customer original `<no>_<rev>[_1_1_<ECR>].pdf`, factory copies `*工厂*`), plus:
  - **workshop laser-tube drawings** `*加尺*`: tube drawings with the shop's added length allowance. Use only once approved for this batch. Keep the design length and hinge pitch separate.
  - **post-weld machining drawings** `*焊后*`: boring of the thick-wall pivot tubes after welding. Appended to the weldment's drawing.
  - **machined bushings** in a `*机加工*` folder: round tube, sawn, then turned.
- **Plate cutting DXFs**: `<no>-<rev>--<material>--T=<t>MM.DXF`, net outline 1:1.

## Rules (pipe/tb_import.py)

| Item | Rule | Status |
|---|---|---|
| Names | From the drawings' PARTS LIST. A shared name library is kept across orders, because some weldment drawings' lists cannot be parsed and the same part number means the same part. Chinese names come from a fixed term table; unknown terms go to the issue list | ⏳ |
| Weight | Computed from section × length (ρ 7.85). Plates use the list size or the DXF extents | ⏳ |
| Plate route | Legacy estimate only. Check equipment, material and signed cut method for each thickness, tapped blocks add TAP | ⏳ |
| Tube route | Long tubes that have a laser-tube drawing → TUBE (laser tube cutter); short spacers → SAW | ⏳ |
| Bushing route | SAW → TURN | ⏳ |
| Weldment route | Shop process flow: weld (fixture tack, then weld) → grind → shot blast → post-weld boring → shot blast again → paint → QC | ✅ from the shop's process-flow sheet |

## Cross-checks that found real discrepancies (first 3 orders)

- The material-list title belongs to another order.
- Weldment revision in the list ≠ revision of the supplied drawing.
- Plate thickness or material in the list ≠ the cutting DXF file name (e.g. T=20 vs T=22).
- Plate size in the list ≠ DXF extents. The list size may be a blank with allowance; ask.
- Part with no drawing; plate with no DXF; a new part number with no name in any drawing.

## 3D from drawings (pipe/tb_model.py)

Data is kept outside git, in `projects/_cfg`:
- `tb_parts.json`: one entry per part number, with the finished geometry and a `why`. Entries are reused across orders.
- `tb_weld/<weldment>.json`: placement of each part, again with a `why`.

| Part | Built as | Source |
|---|---|---|
| Rectangular tube | Cold-formed section (outer R 2t, inner R t). Ends are cut round about the pivot, or cut as a polygon in the side plane; holes go through. | Laser-tube drawing: hole x from the end, height from datum A. Its datum face may be the bottom in the weldment, so place it flipped. |
| Bushing | OD (stock, not turned) × finished ID × finished length | The part drawing's text: the first number is the length, the `Ø..+` number is the bore. |
| Plate | Customer cutting DXF extruded (lines, arcs, circles → wires → face) | `bore`: rough DXF hole → machined diameter from the part drawing |
| Bent plate (`sheet`) | Side-profile polyline of one surface + thickness to one side, extruded across the width; slots, notches and holes cut afterwards. Legacy sharp bends were approximations. Check the inner radius and outer radius on the formed model. | Part drawing: formed view (leg heights, bend angles) + FLAT PATTERN. The DXF is only the flat blank, so never extrude it as the part. Route gets BEND after LASER. |

- **Plates are placed by their holes (`anchor`).** Match DXF holes by diameter to the hole positions on the weldment drawing. Two holes fix the rotation; a third decides the mirror. One hole plus `dir` (the way the plate body points) is enough for single-hole plates.
- **Weldment frame:** origin at the reference pivot axis, X along the main tubes, Y along the pivot axis, Z up.
- **Uncertain placements:** some small brackets are shown only in partial views. Write `【待确认】` into `why`; it is normalised into the issue list for the engineers.
- **Revisions:** a newer weldment drawing often lists the older one as REF. DWG, with the same dimensions. A scanned old drawing can reuse the newer spec, but check 3–4 key dimensions on the scan first.
- **Check every plate drawing for bends before modelling it (engineer review, 12-12).** A FLAT PATTERN view, `下35° R6`-style notes or a formed view means a bent part. In the first orders the lower-tower brace and end caps were extruded flat from their DXFs. That put the brace in the wrong place, and the end caps were moved to the wrong tube end to fill the gap.
- **Small brackets: read every view before placing them.** Tabs, tapped blocks and end caps are often dimensioned only on sheet 2/3 (partial top view, front view, section). Count instances per side from the end view and plan, and work out which side faces the viewer from hidden versus visible lines. Do not spread them symmetrically by guess.
- **Read hole heights one by one.** Two holes on the same tube can sit at different heights (50 and 35 below the pivot) and different diameters. The laser-tube sketch is not to scale, so read the dimension values, not the picture.
- **Gaps:** parts with no customer drawing get a projected three-view drawing (HLR, extents and bores taken from the solid), marked for engineer check.

## Production drawings (pipe/sxdraw.py), engineer review 12-12

- **Use the factory's own frame and habits.** Every sheet the system makes uses the factory's shop-drawing frame and title block, taken from one of their workshop PDFs and kept outside git in `projects/_cfg/sx_frame_A3.pdf`. The title block gets the drawing number with the operation, material, qty per weldment and scale. Above it goes "<order>塔臂<weldment>子件用", and a 备注 note goes at the bottom left. A second style (plain matplotlib three-view) was rejected: the frames must match.
- **Each sheet carries exactly what its operation needs.**
  - Laser blank: overall length and width (for nesting), n-Ød holes, hole positions from the left/bottom edges, n-R radii, a plate-thickness view, and the note "外形以 DXF 为准".
  - Tube blank: section (width/height/wall), cut length, hole positions, and an isometric so workers recognise the part.
  - A DXF picture without dimensions was rejected, because a laser operator cannot nest it.
- **Bent and machined parts get two pages.** Page 1 is the blank cut sheet; page 2 is the customer part drawing (bend or machining).
- **Model the finished product, not the blank.** For example, the T50 pivot plate is the DXF blank plus the bore, the 48-thick insert section, the 11×45° chamfers and the 5×3 groove.

## Placement lessons (12-12)

- **Detail and section views sit anywhere on the sheet.** Search the whole sheet (C-C, D-D, DETAIL A) before placing a small part. The bulkhead plate hangs from a hose-guide rod and is tilted 10° (C-C plus B-B 80°±2°).
- **Locate arc parts by the arc centre.** The switch cam's centre is the pivot axis; its end faces lie on the radial lines that B-B dimensions.
- **Interference self-check runs on every model build (`clash()` in tb_model).** Every pair of solids in a weldment is intersected, and overlaps over 50 mm³ go to the report and the issue list. The first run found 4 real errors that looking had missed:
  - a doubler mirrored the wrong way, with its R54 notch facing away from the bushing it should hug;
  - a cam placed for a 4 mm wall in a 6 mm-wall tube;
  - a 0.8 mm hinge-pitch shift (the shop drawing's +0.8);
  - a missing R25 tube-end round.
  Never report a model with clashes.
- **Ignore inspection-gauge DXFs** (验具/检具/工装). A wire-cut gauge for the switch cam is the negative of the part. Pin `dxf` in tb_parts.json for parts placed by DXF coordinates.
- **Bent parts carry their bend radius** (`r` = inner radius; outer = r + t, same centre). Corner dimensions still go to the intersection points.
- **Every hole on a welded plate has a job.** If the plate is welded, its holes are not for fixing it, so they are for something mounted on it (manifold bolts, hoses). Keep them clear of the tube.
- **Engineer rules from the 12-12 review:**
  - **Open dimensions (尺寸不闭合).** When the list size is bigger than the DXF outline, the list gives the recommended blank and the DXF the finished size; the blank must not be smaller. Write both on the cut sheet. This is not an issue. A list size smaller than the DXF stays an issue, because it may belong to a mating part.
  - **Approved drawings win over file names.** If the DXF file name says T22 but the reviewed drawing says T20, use T20 and annotate the difference.
  - **Small parts (tapped blocks) are cut from offcuts and have no customer DXF.** The system writes one from the part drawing, for example 25×25 with the Ø10.2 tap-drill hole.
  - **Name unnamed parts by function and material** (pivot plate, link tube).
  - **Link-tube ends follow the laser drawing.** A big arc R100/R105 passes through the tube tip, and some ends carry two R10 bumps (centre 44.24 from the pivot, ±40.54). The Ø15 through-holes on the narrow faces are measured from the tube ends (`arcends`, `zholes`).
  - **Use exact DXF extents (`fast=False`).** The fast bounding box overstates arcs by several mm; one plate read 748.2 instead of 745.5.
- **Project and compare before reporting (`pipe/tb_compare.py`, engineer rule 12-12).** Every modelled part is projected (front, top, side, iso) and placed next to the original drawing, one page per part. Missing lines show up at once. The first full pass found:
  - a missing groove and R2 edge rounds (pivot plate);
  - wrong bores and missing 2×45° end chamfers on every bushing;
  - a Ø64 plug-weld hole in a tube;
  - a 45° weld bevel on a cylinder-attach plate's hole;
  - a 5×45° hole chamfer.
- **Historical advice for the reviewed set only. Check the signed revision before reusing a factory detail. Prefer the factory drawing (`…（工厂）.pdf`) over the customer drawing.** It is the finished part the shop makes, with grooves and edge rounds that the customer drawing may lack.
- **Read the same part number per order.** Drawings with the same part number and revision can differ between orders (bushing bore Ø59 in two orders, Ø61 in a third). Bores are read from each order's own drawing (`order_params`), and differences go to the issue list.
- **Web STEP/IGES export must carry exact solids.** The viewer only needs meshes, but `gen_cad` builds the CAD export from geo.json. `tb_model.publish` now writes one exact STEP per solid (`web/d/<code>/stp/*.step`, viewer coordinates) and points geo entries at it. Before this, the export held placeholder triangles that no CAD system could edit.
- **Engineer rules from the 12-12 review of all three orders:**
  - **Fixed weldment order in every order:** lower link → upper link → lower tower → upper tower.
  - **The drawing wins over the material list, and every change is marked.** A weldment rev that differs (G vs H), a plate blank smaller than the DXF, or turned-part stock written on the part drawing ("用Ø90*15的原材料加工，下料长度86mm") overrides the list. The node carries `fix` = [field, old, new, reason]. The BOM Excel shows the changed cell in yellow with a comment, and the web BOM shows an "改" tag.
  - **Raw material is not a BOM row (corrected 12-12).** An earlier request to model raw rows as parts was withdrawn: raw material is just the stock the part is machined from, and the extra stock is cut away. `fold_raw` folds the raw row into its part row in the system BOM (web and Excel): the spec column shows the stock, the size columns show the cut size, and any fix marks move to the part. The Heihu BOM still carries the raw material lines for purchasing. Parts are modelled to the drawing's finished dimensions.
  - **Confirmed by the engineer:** the list title copied from another order (use the revision on the drawings); the omitted common-part drawing (a system drawing is added to 原图). Both are now fix marks, not issues.
  - **One project, one number on production drawings.** Factory drawings list usage for several orders ("<order A>组件…用2件 / <order B>组件…"). Production copies keep only "<order>塔臂<weldment>子件用N件" and set QTY to this weldment's quantity (`sxdraw.own_copy`). The customer original stays untouched under 原图.
- **Keep DXF coordinates (`raw_xy`) when the DXF origin means something:** an arc centre, a hole centre or the plate centre. Placement then becomes a plain rotation about that point.

## Open

- Tube end details approximated (R100/R105 end arcs, small corner radii, slots).
- Cut lengths: the list gives lengths with tolerance; the workshop drawings add 0.8–1.5 mm. Confirm which one the saw/laser uses.
