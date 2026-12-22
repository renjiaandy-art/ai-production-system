import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
from bendflat import develop


class Develop(unittest.TestCase):
    def test_right_angle_from_outer_and_inner_dimensions(self):
        arc = math.pi/2*(3+.44*3)
        a = develop([(0, 0), (100, 0), (100, 50)], 3, 3, .44)
        self.assertAlmostEqual(a['length'], 94+44+arc)
        self.assertAlmostEqual(a['bends'][0]['line'], 94+arc/2)
        b = develop([(0, 0), (97, 0), (97, 47)], 3, 3, .44, 'inner')      # 同一零件按内侧尺寸标注，展开必须相同
        self.assertAlmostEqual(a['length'], b['length'])

    def test_z_section_mixes_sides_and_directions(self):
        r = develop([(0, 0), (60, 0), (60, 40), (120, 40)], 4, 5, .45, ['outer', 'inner'])
        self.assertEqual([b['dir'] for b in r['bends']], [1, -1])
        self.assertAlmostEqual(r['length'], (60-9)+(40-9-5)+(60-5)+math.pi*(5+.45*4))

    def test_rejects_guessing_and_impossible_geometry(self):
        for args in (([(0, 0), (9, 0), (9, 9)], 4, 6, .44), ([(0, 0), (50, 0), (90, 0)], 4, 6, .44), ([(0, 0), (50, 0), (50, 50)], 4, 6, 0)):
            with self.assertRaises(ValueError):
                develop(*args)


if __name__ == '__main__':
    unittest.main()
