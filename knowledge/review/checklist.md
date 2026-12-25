# Production drawing review checklist

**最高优先级法则　CAD 下料图必须 1:1。** 模型空间 1 单位 = 1 mm。未逐张实测、依据不清或实测不符，禁止下发生产。按[下料图最高法则](../cad-cut-1to1.md)检查实际交付文件。

- [ ] 核实本批下料依据，直接量外形、孔径、孔距和局部特征，逐件记录件号、版次、应有值与实测值。
- [ ] 只留实切轮廓和实切孔，核对单张、分组包与一键导出包的版本，待核图不得进入生产包。

每批先按[新项目导入必读](../import-reading.md)重新读库。空冷器对照[七项必查](../products/air-water-cooler.md)，在交接单列明版本、适用和排除规则、图页与实测结果。交接前按[产品知识库模板](../products/new-product-template.md)回读本单专题和案例，核对归档路径、版本变化与未核项。以下为制图检查，另须复核生产下料文件。

Every item below came from a real engineer review comment (rounds 1–10).
- **[S]** items are enforced by `pipe/drawcheck.py`, the script gate.
- **[V]** items need judgement. The visual review agent checks them on the rendered sheet.
- A drawing goes to the engineer only after all [S] items pass and the [V] review has no open finding.

## A. Legibility
- A1 [S] No text overlaps other text (T1).
- A2 [S] No line runs through a number or label: dimension, extension, outline, hole, leader or centre line (T2).
- A3 [S] Nothing outside the frame or over the title block (T3).
- A4 [S] Leaders are slanted. Only the shoulder under the text is horizontal (L1).
- A5 [S] A dimension number sits on its own dimension line. If it was moved outside the extension lines, the line is extended under it (D1). Numbers are never pulled out on a leader.
- A6 [S] The same dimension is not given twice (D2).
- A7 [V] Each number can be read without guessing which dimension it belongs to. Short dims sit next to their arrows, not far away.
- A8 [V] Dimension rows are not crammed. Small numbers do not sit between two other rows' extension lines.
- A9 [V] Text height is uniform. Nothing is too small to read on A3 print.

## B. Completeness (a worker must be able to make the part from this sheet alone)
- B1 [S] Every hole is covered by a size label (n-Ød tol, n-Mx), and the counts add up (C1).
- B2 [S] Every R corner is labelled (n-Rx), and the count matches the geometry (C2). Corners are dimensioned to the virtual sharp corner.
- B3 [S] Every bend line has direction, angle and inner R (C3).
- B4 [S] Overall length and width are present (C4).
- B5 [V] Every hole has a position. Hole groups use one reference hole to the edges plus the pitch inside the group (no coordinate tables for arrays).
- B6 [V] Every opening has its size and a position to the nearest edges.
- B7 [V] Chamfers and corner R that appear in the customer original are present. Check the customer original page.
- B8 [V] The technical notes have material, thickness, tolerance standard, hole tolerance, deburr, plus bend R/K, split seams, weld process and thread depth when relevant.
- B9 [V] On weldments: weld symbols with size and process at every seam, and assembly dimensions across seams.

## C. Correctness against the customer data (customer data wins)
- C1 [V] Hole count, sizes and positions match the customer original and the customer 3D tab. Differences must be confirmed.
- C2 [V] Bend directions and angles match the customer section views.
- C3 [V] Part count and material in the title block match the BOM.

## D. Views and layout
- D1 [S] Bent parts: sheet 1 is the bend drawing (formed front view with holes plus section side view); sheet 2 is the flat pattern (outline and bend lines only). The flat-pattern scale is ≤ the bend-drawing scale (S1).
- D2 [V] The main view is the largest. Side, section and detail views do not crowd it, and dimensions do not cross into another view.
- D3 [V] The isometric is small and sits in a corner. It is never directly right of the main view, and the shape is correct (bent when the part is bent).
- D4 [V] Detail views: no boundary circle, clearly separated, with the name and scale above.
- D5 [V] No artefacts: stray long lines, diagonal lines across the sheet, slivers or misread notches.

## E. Leaders and callouts
- E1 [S] Callout leaders (hole size, R, C, weld, part number) are blue, thin and slanted, with a horizontal shoulder under the text.
- E2 [V] A leader points at the right feature, and its text is close to that feature.

## 通用装配与工艺复核

- [ ] **前后左右核对表**　每个装配做双向叠图并列表。逐个非对称件记录原图视图、观察方向、实线与虚线、剖切箭头及模型在父件和整机中的安装面。无箭头写实际判据，转向写坐标变换，独立预览与装入实例分列。
- [ ] **装配复查**　双方一起装反仍可能同轴。先核安装面，再核配合孔、净空、干涉和焊缝引线。核对表与逐件记录绑定原图、模型、装配关系和图纸指纹。改件后逐级重查上装，缺记录、方向矛盾或未复查时停审。
- [ ] **公差分栏**　单注优先。图签分列时，焊接尺寸、折后尺寸和折角按 ISO 13920，孔径、孔距和展开下料按 ISO 2768。按图签指定等级查表，把数值填入检验表。
- [ ] **焊接螺母**　先按规格和标准版次查定位凸台外径及推荐安装孔，再核板孔极限尺寸与装入间隙。装不进时保留原孔，列出建议孔径。
- [ ] **孔距算式**　算式不闭合时，核配对件的孔排、孔数、端距和总长。能唯一确定就采用并写明推算依据，列为说明，不提问。
- [ ] **工程师问题**　先查厂图备注、原件和知识库，再试装并算好建议尺寸。每条只问一句能当场答“行”或“不行”的话，附原图圈证和未答复前暂停的工序。

## How to report (visual agent)
For each sheet: PASS, or a list of findings. Each finding has: item id, what is wrong (one sentence), where (view, nearby numbers or grid zone like "C4"), and a suggested generic rule if one is obvious. Do not report items that the [S] gate already lists.
