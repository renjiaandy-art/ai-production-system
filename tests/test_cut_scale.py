"""模拟切割文件和标注样式问题，不读写真实项目。"""
from pathlib import Path
import sys
import tempfile
import unittest

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipe'))
from cut_scale import check_cut_scale, new_cut_drawing


class CutScaleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'test.dxf'
        self.doc = new_cut_drawing()
        m = self.doc.modelspace()
        m.add_lwpolyline([(0, 0), (1056, 0), (1056, 520), (0, 520)], close=True)
        m.add_circle((65, 40), 5.1)
        self.row = dict(n=2, w=1056, l=520)

    def check(self):
        self.doc.saveas(self.path)
        check_cut_scale(self.path, self.row)

    def test_mm_model(self):
        self.check()
        doc = ezdxf.readfile(self.path)
        self.assertEqual(doc.header['$DIMSTYLE'], 'Standard')
        self.assertEqual(len(doc.dimstyles), 1)
        self.assertEqual(2 * doc.modelspace()[1].dxf.radius, 10.2)
        dim = doc.modelspace().add_linear_dim(base=(0, -25), p1=(0, 0), p2=(1056, 0),
                                             dimstyle=doc.header['$DIMSTYLE'])
        dim.render()
        self.assertEqual(dim.dimension.get_measurement(), 1056)

    def test_multiplier_in_style(self):
        self.doc.dimstyles.get('Standard').dxf.dimlfac = 100
        with self.assertRaisesRegex(ValueError, 'DIMLFAC'):
            self.check()

    def test_multiplier_in_header(self):
        self.doc.header['$DIMLFAC'] = 100
        with self.assertRaisesRegex(ValueError, 'DIMLFAC'):
            self.check()

    def test_alternative_style(self):
        self.doc.dimstyles.new('backup', dxfattribs={'dimlfac': 2})
        with self.assertRaisesRegex(ValueError, 'DIMLFAC'):
            self.check()

    def test_dangling_style(self):
        self.doc.header['$DIMSTYLE'] = 'Missing'
        with self.assertRaisesRegex(ValueError, '找不到'):
            self.check()

    def test_wrong_model_units(self):
        self.doc.units = 1
        with self.assertRaisesRegex(ValueError, '毫米'):
            self.check()

    def test_wrong_geometry(self):
        self.row['w'] = 105.6
        with self.assertRaisesRegex(ValueError, 'X 外形'):
            self.check()

    def test_guide_and_bend_lines(self):
        self.doc.layers.add('BEND', color=1)
        self.doc.modelspace().add_line((10, 5), (10, 500), dxfattribs={'layer': 'BEND'})
        self.row['n'] = 3
        with self.assertRaisesRegex(ValueError, '非切割'):
            self.check()
