import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
from cut_output import save_cut
from cut_scale import new_cut_drawing
from recheck import dimensions, recheck


class Recheck(unittest.TestCase):
    def pack(self, td, width):
        prod = Path(td)/'prod'
        prod.mkdir(exist_ok=True)
        d = new_cut_drawing()
        d.layers.add('CUT', color=7)
        d.modelspace().add_lwpolyline([(0, 0), (width, 0), (width, 50), (0, 50)], close=True, dxfattribs={'layer': 'CUT'})
        save_cut(d, prod/'A.dxf')
        with zipfile.ZipFile(Path(td)/'x.zip', 'w') as z:
            z.write(prod/'A.dxf', 'T/02_下料图DXF/件A.DXF')
        return Path(td)/'x.zip', prod

    def test_measures_packed_file_against_registered_size(self):
        row = dict(f='A', cut=True, cutName='件A.DXF', cutSize=[100, 50])
        with TemporaryDirectory() as td:
            good = recheck(*self.args(td, 100, row))
            self.assertEqual((good['cuts'], good['faults']), (1, []))
            self.assertIn('不符', recheck(*self.args(td, 100.2, row))['faults'][0])
            self.assertEqual(len(recheck(*self.args(td, 100, dict(row, f='B', cutName='B.DXF')))['faults']), 2)   # 缺一张，多一张

    def test_moved_hole_or_scaled_dimension_is_reported(self):
        from cut_output import digest
        with TemporaryDirectory() as td:
            z, prod = self.pack(td, 100)
            row = dict(f='A', cut=True, cutName='件A.DXF', cutSize=[100, 50], cutDigest=digest(prod/'A.dxf'))
            book = dict(tree=dict(prod=dict(files=[row])))
            self.assertEqual(recheck(z, book, prod)['faults'], [])
            row['cutDigest'] = '0'*64                     # 同名同外形、内容不同
            self.assertIn('指纹', recheck(z, book, prod)['faults'][0])
            d = new_cut_drawing()
            d.modelspace().add_linear_dim(base=(0, 10), p1=(0, 0), p2=(10, 0), override=dict(dimlfac=100)).render()
            f = Path(td)/'x_图.dxf'
            d.saveas(f)
            self.assertIn('倍率', dimensions(f)[1][0])
            d.header['$DIMLFAC'] = 0                      # 零倍率也不是 1
            d.saveas(f)
            self.assertIn('标注倍率不是 1', dimensions(f)[1][0])

    def args(self, td, width, row):
        z, prod = self.pack(td, width)
        return z, dict(tree=dict(prod=dict(files=[row]))), prod


if __name__ == '__main__':
    unittest.main()
