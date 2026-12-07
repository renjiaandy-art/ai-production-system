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

New operation codes added for these rules: PUNCH, BEVEL, EXPAND, PREP, WELD2, GRIND2, PAINT2 (see `schema.sql`).

The "late" parts are the NDE end plate and the parts that must go on with it (lifting lugs through its notch).
⏳ Which mating parts count as "related" was confirmed by the engineer for one product only; for the others it was derived.
