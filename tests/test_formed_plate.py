"""Synthetic sheet metal examples. No shop data or network access required."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cadquery as cq
import ezdxf
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipe"))
import asm3d
import bend_section
import formed_brep
import geo_step
import proddraw
import section_detail


class PlateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "projects" / "demo"
        self.source = self.project / "cust3d/parts/1.brep"
        self.source.parent.mkdir(parents=True)
        # One L-section, concentric inside and outside bend surfaces.
        self.plate = (
            cq.Workplane("XY")
            .moveTo(0, 0)
            .lineTo(45, 0)
            .radiusArc((50, 5), -5)
            .lineTo(50, 20)
            .lineTo(48, 20)
            .lineTo(48, 5)
            .radiusArc((45, 2), 3)
            .lineTo(0, 2)
            .close()
            .extrude(12)
            .val()
        )
        self.plate.exportBrep(str(self.source))
        self.spec = dict(
            translation=[1, 2, 3],
            bounds=[1, 2, 3, 51, 22, 15],
            volume=self.plate.Volume(),
            sha256=hashlib.sha256(self.source.read_bytes()).hexdigest(),
        )

    def publish(self, spec):
        out = self.root / "live"
        out.mkdir(exist_ok=True)
        (out / "geo.json").write_text(json.dumps({"plate~a0": []}))
        (out / "inst.json").write_text(json.dumps(dict(inst=[["plate~a0", "1"]])))
        formed_brep.apply(self.project, "demo", out, dict(parts={"1": dict(formed_brep=spec)}))
        return out

    def test_reject_wrong_reference(self):
        self.assertTrue((self.publish(self.spec) / "mesh.bin").stat().st_size)      # 没有既有网格也能发布
        for bad in [dict(translation=[0, 0, 0]), dict(volume=0), dict(sha256="invalid")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.publish(dict(self.spec, **bad))
        compound = cq.Compound.makeCompound([self.plate, self.plate.translate((0, 0, 15))])
        compound.exportBrep(str(self.source))
        with self.assertRaises(ValueError):
            self.publish({k: v for k, v in self.spec.items() if k != "sha256"})

    def test_assembly_and_repeat_export(self):
        out = self.project / "mes/web/d/demo"
        out.mkdir(parents=True)
        part = dict(
            axes=["+X", "+Y", "+Z"],
            anchor=dict(flat=[0, 0, 0], world=[0, 0, 0]),
            fold=dict(base=0, deg=[90]),
            formed_brep=self.spec,
        )
        (self.project / "asm.json").write_text(json.dumps(dict(parts={"1": part})))
        (self.project / "work").mkdir()
        (self.project / "work/demo.json").write_text(json.dumps(dict(root=dict(path="1", H=2))))
        (out / "book.json").write_text(json.dumps(dict(tree=dict(p="1", pn="plate"))))
        for f in ["inst.json", "geo.json"]:
            (out / f).write_text("{}")
        file = self.project / "out/prod/demo/plate.dxf"
        file.parent.mkdir(parents=True)
        d = ezdxf.new()
        m = d.modelspace()
        m.add_lwpolyline([(0, 0), (66, 0), (66, 12), (0, 12)], close=True, dxfattribs={"layer": "CUT"})
        m.add_line((48, 0), (48, 12), dxfattribs={"layer": "BEND"})
        d.saveas(file)
        with patch.object(asm3d, "RKM", str(self.root)), patch.object(geo_step, "RKM", str(self.root)):
            for _ in range(2):
                asm3d.main("demo")
                geo = json.loads((out / "geo.json").read_text())
                self.assertEqual(geo["plate"], geo["plate~a0"])
                (item,) = geo["plate~a0"]
                ix = json.loads((out / "mesh.json").read_text())
                po, n, io, t = ix["parts"][item["m"]]
                self.assertEqual((po, io), (0, 0))
                self.assertEqual((out / "mesh.bin").stat().st_size, 12 * (n + t))
                web = cq.importers.importStep(str(out.parent / item["step"])).val()
                back = web.rotate((0, 0, 0), (1, 0, 0), 90).translate((-1, -2, -3))
                self.assertEqual(len(back.Solids()), 1)
                self.assertAlmostEqual(
                    back.cut(self.plate).Volume() + self.plate.cut(back).Volume(), 0, places=6
                )

    def test_cut_arc_closes_window(self):
        f = self.root / "flat.dxf"
        d = ezdxf.new()
        m = d.modelspace()
        a = {"layer": "CUT"}
        m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs=a)
        m.add_arc((20, 20), 5, 90, 270, dxfattribs=a)
        m.add_arc((40, 20), 5, 270, 90, dxfattribs=a)
        for y in (15, 25):
            m.add_line((20, y), (40, y), dxfattribs=a)
        d.saveas(f)
        poly = asm3d.read_flat(f)["poly"]
        self.assertEqual(len(poly.interiors), 1)
        self.assertAlmostEqual(poly.area, 2400 - 200 - 25 * np.pi, delta=0.06)
        self.assertEqual(len(ezdxf.readfile(f).modelspace().query("ARC")), 2)

    def test_drawing_files(self):
        sheet = proddraw.Sheet("A3")
        proddraw.bend_view(sheet, [220], 300, 2, [90], 3, (35, 100, 175, 208))
        sheet.frame(dict(name="样板", dno="DEMO-1", mat="Q235B", t=2, qty=1, kg=1, scale="1:2.5", L=300, W=220, dxf="DEMO-1.DXF"))
        sheet.save(str(self.root / "example"))
        doc = ezdxf.readfile(self.root / "example_图.dxf")
        self.assertEqual(doc.units, 4)
        self.assertGreaterEqual(len(doc.modelspace().query('CIRCLE[layer=="NODE"]')), 2)
        self.assertLess(doc.layers.get("DIM").dxf.lineweight, doc.layers.get("OUT").dxf.lineweight)
        self.assertTrue(doc.layers.get("DIM").dxf.true_color)
        self.assertTrue((self.root / "example.pdf").read_bytes().startswith(b"%PDF"))

    def test_section_projection_and_detail(self):
        for sign in (-1, 1):
            e, _ = bend_section.section([[0, 0], [45, 0], [45, sign * 25]], 2, 2, 3, [90, 50])
            self.assertLess(bend_section.verify(e), 0.055)
            self.assertEqual(
                sorted(round(np.linalg.norm(a - c), 5) for a, b, c, _ in e if c is not None), [3, 5]
            )
        sh = proddraw.Sheet("A3")
        proddraw.bend_view(sh, [220], 300, 2, [90], 3, (35, 100, 175, 208))
        items, scale, r, t, _ = sh.section_jobs[0]
        self.assertIsNotNone(section_detail.place(sh, items, scale, r, t))
        self.assertTrue(any("内 R3" in e.dxf.text for e in sh.m.query("TEXT")))
        self.assertTrue(len(sh.m.query('CIRCLE[layer=="NODE"]')) >= 2)
        with self.assertRaises(ValueError):
            bend_section.section([[0, 0], [30, 0], [30, 1]], 1, 2, 3, [30, 1])


if __name__ == "__main__":
    unittest.main()
