"""Load a checked, one-piece formed plate in the customer's Z-up coordinates."""

import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


def load(root, path, spec):
    import cadquery as cq

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", path):
        raise ValueError("Expected a numeric BOM path")
    src = Path(root) / "cust3d" / "parts" / (path + ".brep")
    if "sha256" in spec and hashlib.sha256(src.read_bytes()).hexdigest() != spec["sha256"]:
        raise ValueError(f"{path}: source revision changed")
    shift = np.asarray(spec["translation"], dtype=float)
    target = np.asarray(spec["bounds"], dtype=float)
    if shift.shape != (3,) or not np.isfinite(shift).all() or target.shape != (6,):
        raise ValueError(f"{path}: invalid assembly placement")
    shape = cq.Shape.importBrep(str(src)).translate(tuple(shift))
    solids = shape.Solids()
    if len(solids) != 1 or not shape.isValid() or len(shape.Faces()) != len(solids[0].Faces()):
        raise ValueError(f"{path}: expected one valid solid")
    solid = solids[0]
    b = solid.BoundingBox()
    bounds = [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax]
    if (
        not np.allclose(bounds, target, atol=0.001, rtol=0)
        or not abs(solid.Volume() - spec["volume"]) < 0.001
    ):
        raise ValueError(f"{path}: check formed part size, orientation and placement")
    return solid


def export(solid, directory, code, path):
    """Write the Y-up export source and return a mesh in the same frame."""
    import cadquery as cq

    web = solid.rotate((0, 0, 0), (1, 0, 0), -90)
    vertices, faces = web.tessellate(0.008, 0.075)
    points = np.asarray([v.toTuple() for v in vertices], dtype=np.float32)
    triangles = np.asarray(faces, dtype=np.uint32)
    folder = Path(directory) / "stp"
    folder.mkdir(exist_ok=True)
    filename = f"formed-{path}.step"
    with TemporaryDirectory(dir=folder) as tmp:
        step = Path(tmp) / filename
        web.exportStep(str(step))
        check = cq.importers.importStep(str(step)).val()
        if (
            not check.isValid()
            or len(check.Solids()) != 1
            or abs(check.Volume() - solid.Volume()) > 0.001
        ):
            raise ValueError(f"{path}: STEP round trip failed")
        step.replace(folder / filename)
    key = "formed:" + path
    item = dict(
        type="mesh", m=key, step=f"{code}/stp/{filename}", mat="steel", pos=[0, 0, 0], rot=[0, 0, 0]
    )
    return item, (points, triangles)
