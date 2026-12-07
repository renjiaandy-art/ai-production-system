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
