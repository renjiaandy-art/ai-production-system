import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
from cut_output import save_cut
from cut_scale import new_cut_drawing
from recheck import recheck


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

    def args(self, td, width, row):
        z, prod = self.pack(td, width)
        return z, dict(tree=dict(prod=dict(files=[row]))), prod


if __name__ == '__main__':
    unittest.main()
