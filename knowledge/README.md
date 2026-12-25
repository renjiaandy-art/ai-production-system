# Knowledge Base

**最高优先级法则　CAD 下料图必须 1:1。** 模型空间 1 单位 = 1 mm。未逐张实测、依据不清或实测不符，禁止下发生产。见[逐图复核要求](cad-cut-1to1.md)。

**每批开始前**　按[新项目导入必读](import-reading.md)的三层读法重新读，查[产品分组](products/groups-zh.md)与[产品知识库目录](products/README.md)。空冷器必读[产品规律与导入复核](products/air-water-cooler.md)，再看本机 AG 知识库的《空冷器项目复核案例》。项目签认优先于历史示例。

This folder is the memory of the project. It records what we learned while turning real customer
drawings and BOMs into production data (hierarchical BOM, flat-pattern DXFs, 3D assemblies,
routings) — and, most importantly, **what was checked by production engineers and found right or wrong**.

**If you are an AI agent working on this repository, read the required set before you generate anything.**
[import-reading.md](import-reading.md) lists it: the core files, then the files for your product type,
then the topic files when you reach that step.

The knowledge grows one product type at a time: we collect drawings from different manufacturers,
generate the production data, have engineers verify it part by part, and write the verified rules back here.

- [chain-optimization.md](chain-optimization.md): end-to-end redesign backlog
**工艺先看[本厂默认做法](shop-defaults.md)**，里面的做法直接用，不再逐单询问。

## 每个新产品都要总结

按[新产品知识库模板](products/new-product-template.md)开工建草稿，复核后补齐。新类型建独立通用专题，每个新产品代号建本机案例，同号换版保留变更记录。按产品名和代号验证能找回内容。没有写入权限时在待审包交候选稿。案例和客户资料只在本机保存。

## Contents

| File | What it covers |
|---|---|
| [AGENT_GUIDE.md](AGENT_GUIDE.md) | The end-to-end workflow, who does what (script vs. model vs. human), golden rules |
| [bom-and-splitting.md](bom-and-splitting.md) | Reading customer PL BOMs, hierarchy, material mapping, flat-pattern ("拆图") naming |
| **[craft-reading-drawings.md](craft-reading-drawings.md)** | **老师傅怎么看图：图纸自己的规矩、省略画法、尺寸信谁、拿不准怎么办** |
| **[craft-assembly.md](craft-assembly.md)** | **总成怎么装：看到什么特征说明什么、套图步骤、假位置怎么识破** |
| **[craft-modeling.md](craft-modeling.md)** | **按加工方式建模：各类零件的做法和自查** |
| **[review/mistakes.md](review/mistakes.md)** | **犯过的错：错在哪、为什么、以后怎么避免** |
| [drawing-reading.md](drawing-reading.md) | Getting exact geometry out of customer PDF drawings (`pipe/vex.py`), pitfalls |
| [process-routing.md](process-routing.md) | Routing rules (bend, punch, tap, bevel, enclosure weld sequence) |
| [geometry-sources.md](geometry-sources.md) | Where each DXF's geometry came from (classes S/V/A/B/C/R/D) and how far to trust it |
| [assembly-3d.md](assembly-3d.md) | Building the full 3D assembly from DXFs + a human/AI-written `asm.json` (`pipe/asm3d.py`) |
| [formed-plates.md](formed-plates.md) | Verify a one-piece bend, configure a checked solid and compare it with the drawing and blank |
| [production-drawings.md](production-drawings.md) | Shop-format part drawings, tolerances, splitting plates > 2 m |
| [customer-3d-compare.md](customer-3d-compare.md) | Import a customer STEP next to our model and cross-check every part (blank, unfold, holes, standard-part counts) |
| [standards/gb-mechanical-drawing.md](standards/gb-mechanical-drawing.md) | GB drawing rules: line types/widths, dimensioning, sections, sheets (summary + where to read the standards) |
| [viewer-performance.md](viewer-performance.md) | Keeping the web viewer fast with big parts and A0 drawings |
| [products/](products/) | One file per product type: structure, dimension conventions, typical mistakes |
| [review/](review/) | How engineers report findings, and the log of verified / corrected lessons |

## Status tags

Every rule in this knowledge base carries one of these tags. Agents must respect them.

| Tag | Meaning | How an agent may use it |
|---|---|---|
| ✅ **verified** | Confirmed by a production engineer, or measured against the customer's own 3D (STEP) | Apply directly |
| 🟡 **derived** | Inferred by AI from the drawings; consistent across several products but not yet signed off | Apply, but list the result as "to be checked" |
| ⏳ **open** | Known gap or unresolved question | Do not guess; flag it in the output |
| ❌ **wrong** | A rule that was used before and turned out to be wrong (kept so nobody repeats it) | Never apply |

## How knowledge gets in

1. Generate production data for a product (see AGENT_GUIDE.md).
2. Engineers review it part by part using [review/feedback-template.md](review/feedback-template.md).
3. Each finding becomes an entry in [review/lessons-log.md](review/lessons-log.md) (date, product type, what was wrong, the fix, the rule).
4. The rule is merged into the topic or product file with the right status tag; a 🟡 rule confirmed by an engineer becomes ✅.
5. Record automation suggestions for separate review. Updating the knowledge base does not authorize script changes.

## What is NOT here

Customer drawings, BOMs, part numbers, equipment ledgers and any other customer data never go into
this repository. Rules are written in generic terms ("tube sheet", "end plate", "lifting lug"),
never with customer drawing numbers. Per-project specs (`projects/<code>/asm.json`, overrides) stay
local and are backed up privately.
