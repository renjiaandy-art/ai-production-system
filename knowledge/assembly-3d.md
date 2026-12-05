# Building the 3D Assembly from Drawings

When there is no customer 3D, the assembly is built by `pipe/asm3d.py` from:

1. **the flat-pattern DXFs themselves** (layer `CUT` = outline, holes, openings; layer `BEND` = bend lines), and
2. **`projects/<code>/asm.json`**, written by a model (or a person) after reading the drawings: where each part sits, which way it faces, how it is bent.

Because the 3D is built from the cutting DXFs, the 3D, the DXFs and the drawing check each other:
a wrong DXF shows up as a collision or a gap in the assembly.

## asm.json

```json
{
  "src": "which views/pages were used",
  "frame": "coordinate convention for this machine (Z-up)",
  "note": "open items for the whole machine",
  "order": ["1.1", "1.2", "..."],
  "parts": {
    "1.1": {"why": "placed by section A-A, dim 1381", "axes": ["-Y","+X","+Z"],
            "fold": {"base": 3, "deg": [-45,-42,-3,-3,-42,-45]},
            "anchor": {"flat": [1984.2, 0, 0], "world": [-11, 0, 1381]}},
    "1.9":  {"inst": [ {"axes": ["..."], "anchor": {"...": "..."}}, {"...": "..."} ]},
    "1.11": {"box": [[0,0,0],[100,50,8]]},
    "1.10": {"tubes": {"ref": "1.2", "hole_d": 25.25, "axis": "+X", "start": -12.5, "len": 1687, "od": 25}},
    "2.1":  {"axes": ["+X","+Y","+Z"], "on": {"part": "1.5", "flat": [671, 645], "x": "s", "side": "out"}}
  }
}
```

| Field | Meaning |
|---|---|
| `axes` | Machine direction of the part's local x, y (flat-pattern plane) and z (thickness). `±X/±Y/±Z` or any vector (sloped plates). A left-handed set mirrors the part in local y automatically. |
| `anchor` | A point on the part (flat coordinates, origin = outline bbox lower-left; for bent parts on the base segment) → the machine point it goes to. |
| `fold` | `base` = index of the segment that stays fixed (segments ordered by bend-line position), `deg` = angle per bend line, positive = toward local +z. Hinges are at mid-thickness. Only parallel bends supported. |
| `inst` | One placement per piece when quantity > 1. |
| `box` | Profiles / flat bars as boxes (min corner, max corner). |
| `tubes` | Tubes generated at every hole of diameter `hole_d` in the reference plate, along `axis`; merged into one mesh so the browser stays fast. |
| `on` | Attach to the surface of another (possibly bent) part at a flat-pattern point of that part. `x` = `s/-s/l/-l` sets orientation; `side: "in"` attaches to the inner face. Holes of the host are ignored for the attach point. |
| `why` | The placement evidence. Shown in the system's modelling notes so engineers can verify part by part. |

Parts with no geometry or no spec are left **unplaced** and listed in `note` — never guessed.

## Workflow that worked

1. Read the BOM tree and every drawing page; list each part's view, section and governing dimensions.
2. Fix the frame: origin, X direction, which end is DE/NDE. Write it into `frame`.
3. Place the big reference parts first (tube sheets / end plates), then the shell, then everything that attaches to them.
4. Generate tubes from the tube-sheet holes; check count = BOM.
5. Run `pipe/tools/asmcheck.py web/d/<code> out.png "<skip list>" iso` (draws a wireframe without the shell) and compare with the drawing's "without shell" view.
6. Check overall length/height against the drawing.
7. Re-import (`pipe/sx_import.py` runs asm3d automatically when `asm.json` exists).

## Pitfalls met

- 🟡 Sub-assembly nodes without a part number: DXF found by glob `*-<path>.dxf`.
- 🟡 Round plates whose outline is a single circle: the largest circle is the outline.
- 🟡 Frame parts: the inner hole can be bigger than the frame bars' area — sort loops by exterior area, not by filled area.
- 🟡 An attach point that falls in an opening: use the host's exterior only.
- ❌ Writing Y-up coordinates into specs — specs are Z-up, the conversion happens at output.
