# AI Production System

An AI production-management system for sheet-metal and welding shops. Starting from a customer's
drawings and BOM, it generates a hierarchical BOM, part list and routings, one flat-pattern cutting DXF
per plate, a 3D assembly, material requisitions and shop-floor progress — and checks every part against
the factory's own equipment capabilities.

> This repository contains code and generic knowledge only. Customer drawings, BOMs and equipment
> ledgers are never committed (see `.gitignore`).
>
> 中文说明见 [README.zh-CN.md](README.zh-CN.md).

## For AI agents: read the knowledge base first

[`knowledge/`](knowledge/README.md) holds everything learned so far — the workflow, drawing-reading
rules, assembly conventions per product type, and the log of what production engineers verified or
corrected. An agent that reads it before working produces far better results. Start with
[`knowledge/AGENT_GUIDE.md`](knowledge/AGENT_GUIDE.md).

## Feedback wanted

Does your shop do it differently, or is something wrong? Open an issue: what is wrong, how you do it, and why.
Please do not post customer drawings, part numbers or company names. Start with
[mistakes we made](knowledge/review/mistakes.md) and [shop defaults](knowledge/shop-defaults.md) (Chinese).

## Features

- **Assembly · BOM**: customer BOM tree → assemblies / sub-assemblies / parts; original drawings, production drawings and routing cards linked by BOM item
- **3D**: full-machine and sub-assembly viewer (explode, layers, export STEP/IGES). Uses the customer's STEP when available, otherwise assembles the cutting DXFs from a drawing-derived spec (`pipe/asm3d.py`)
- **Exact geometry from vector PDFs** (`pipe/vex.py`)
- **Process classification / material requisition / inventory**
- **Equipment**: import the equipment ledger and capabilities (laser power and bed size, press-brake tonnage and length…); flags parts beyond the shop's capability
- **Issue list / production progress / shop-floor display / mobile work reporting**
- **Transport**: pick projects → automatic truck loading plan (equipment upright, floor packing with rotation, payload and 4 m height limit), cheapest truck type or mixed fleet, freight estimate from distance (rates editable), 3D loading / departure animation (`web/rk2/ship.js`)
- **AG assistant**: works with Chinese and international LLMs (API keys stored encrypted locally)
- **Import without a parts list**: vision models read the drawings and scripts check every number against the drawing lines (`pipe/ai_import.py`)
- **3D checked against the drawing**: every part is projected onto the customer's general drawing; shifted parts, and hooks or clamps turned upside down, block the release until fixed or explained (`pipe/asm_check.py`)
- **Shop defaults enforced** at import (`pipe/shop_rules.py`)
- **Answer issues in place** by typing or speaking; AI asks until the answer is clear, changes are made in one nightly batch, every answer is logged
- **Find projects by product family; sign in by mailbox code** (optional, Cloudflare Access: settings `access_team`, `access_aud`, `site_url`)
- **MES integration (in progress)**: export the hierarchical BOM import sheet for 黑湖 (Blacklake) MES

## Importing a Teamcenter PL BOM project

`pipe/sx_import.py <data dir>` reads `*-PL-*.xls` and follows the shop's manual splitting rules:

- hierarchical BOM (plate S235JR → Q235B, blank size from Raw Measure)
- one cutting DXF per plate, named `平板型式 - <drawing no>A-<rev>-<find no> Q235B,<qty>件,t<thickness>.DXF`
  (rev from the drawing PDF; sub-assemblies without a drawing use their "Represented By" drawing; single-plate parts have no find number)
- MES BOM import sheet `<drawing no>_黑湖BOM_有层级.xlsx`, plate list `plates.json`
- 3D assembly (STEP, or `projects/<code>/asm.json` → `asm3d.py`), drawing previews, pre-meshed large plates

## Run (macOS / Linux)

```bash
# Node 20 + wrangler 4 (Cloudflare Pages local mode; database is local D1/SQLite)
npm i wrangler@4.86.0
# Python 3.9+: cadquery 2.4, ezdxf, PyMuPDF, xlrd, openpyxl, shapely, numpy<2, mapbox_earcut
# Chinese font: put a SimHei-compatible font at pipe/simhei.ttf (not distributed with the code)
./start.sh            # open http://127.0.0.1:8789/ (use account sign-in unless a local launcher credential has been configured)
```

Services: 8789 web + API, 8791 CAD export service (`cad_srv.py`), 8792 AG assistant (`ag/agsrv.py`).

## Layout

- `knowledge/` knowledge base (read first)
- `web/` front end (plain JS) and `_worker.js` back end (Pages Functions + D1)
- `pipe/` import, BOM parsing, routing, 3D, drawings
- `ag/` AG assistant service
- `docs/` design notes (Chinese)
- `docs/本厂专用规则.md` how shop-specific rules stay outside the public code (`projects/_cfg`, `web/d/site-ui.js`)
- `tests/` run `python -m unittest` inside `tests/` with `PYTHONPATH=../pipe:.`, and `node tests/*.mjs` (Node 22+)
- `schema.sql` database schema

## License

The code in this repository is MIT (see `LICENSE`). Bundled third-party files keep their own licenses. The DWG viewer in `web/rk2/viewer/` includes LibreDWG components under GPL-3.0, so a distribution that contains them must follow the GPL. See `web/rk2/viewer/THIRD-PARTY.txt`.
