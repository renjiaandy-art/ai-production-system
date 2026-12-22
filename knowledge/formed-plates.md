# Checking a one-piece bent plate

A rounded detail on a drawing can coexist with a square, overlapping corner in the assembly.
Check the cross-section of the exported solid before accepting the drawing.

## Establish the bend

1. Match the BOM item, drawing revision and 3D occurrence. Look for a continuous sheet in the
   section, a bend line in the flat pattern and any explicit weld callouts. Record the evidence.
2. Zoom into **all** side views and leader endpoints in the vector original. A radius can be
   dimensioned outside the enlarged detail. On a matching STEP, section normal to the bend axis.
   Check the coaxial cylindrical faces, tangent flats and thickness. A through-hole or an opening
   fillet has a different location and may have a different axis.
3. For a constant-thickness bend, check that the outer radius equals the inner radius plus the
   thickness. Record the inside value as `bend_r` with the source revision. If it is missing or
   conflicts with the model, mark the part ⏳ for engineering review. Automatic table values and
   thickness-based defaults in drawing code are provisional.
4. Identify the fixed face, flange side, bend direction and outside dimensions. Derive the blank
   and bend line from the agreed shop bend allowance. Check both distances to the bend line.
   Keep the 1:1 blank in millimetres. Use `BEND` only in the working drawing. Send bend marks in the PDF and only the actual cut paths in the [1:1 cutting CAD](cad-cut-1to1.md).
   A scaled drawing sheet, even one with millimetre units, is unsuitable as cutter input.

## Select an exact solid in the assembly

The usual DXF segments provide placement references. Their folded preview can overlap at a corner.
For a verified single occurrence, put an oriented solid in the private project directory at
`cust3d/parts/<numeric BOM path>.brep`. Add `formed_brep` to the existing part in `asm.json`.
Keep the normal axes, anchor and fold configuration. For the synthetic fixture in the tests,
the entry under `parts` looks like this.

```json
{
  "1": {
    "axes": ["+X", "+Y", "+Z"],
    "anchor": {"flat": [0, 0, 0], "world": [0, 0, 0]},
    "fold": {"base": 0, "deg": [90]},
    "formed_brep": {
      "translation": [1, 2, 3],
      "bounds": [1, 2, 3, 51, 22, 15],
      "volume": 1590.796447
    }
  }
}
```

The translation is in assembly XYZ, Z up, in mm. Bounds are the translated minimum XYZ followed
by the maximum XYZ. Volume is in mm³. Record the expected values from an independently reviewed
reference. Include a `sha256` string for the approved BREP to detect file changes. Equal volume
and bounds alone cannot detect a displaced opening.

`pipe/formed_brep.py` checks placement, volume and solid validity. It generates the web mesh and
STEP from the same solid in web coordinates (X, Z, −Y) and reads the STEP back. Inspect exported
CAD in engineering coordinates after converting back. Recheck neighbouring parts because anchors
still use the flat geometry. The option does not adjust the blank, move neighbours or approve a job.

## Compare before release

- Slice through the actual bend and a straight portion. Check one valid solid, constant thickness,
  tangency and flange direction. Compare the exported solid with the approved reference in the
  same coordinate frame. Measure both Boolean differences and each neighbour intersection.
  Touching faces are acceptable where intended. Any unexplained common volume needs review.
- Check the opening, holes and their edge offsets independently against the 1:1 DXF. Inspect
  closed loops and duplicate cuts. The preview samples DXF arcs without changing the cutting file.
- Check the formed projection and the circled detail for inner radius, outer radius, thickness,
  labels and clearance. The section check in `pipe/bend_section.py` reprojects an extrusion of
  the constructed profile. It checks drawing consistency only. Compare with the original 3D as well.
- Rebuild the affected sheets and merged PDF. Record revision, affected pages, results and pending
  engineering decisions in the private job folder. Keep original files and customer data private.

Run `python -m unittest discover -s tests -v` from the repository root in the CAD environment.
The synthetic fixture exercises both bend directions, invalid references, arc closure, repeated
assembly exports and drawing output without production files.
