import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import sx_blank


class Blank(unittest.TestCase):
    def test_rounded_integer_blank_accepts_real_geometry(self):
        size, gap = sx_blank.settle((3048, 4797.1), (4797, 3048))
        self.assertEqual(size, (3048, 4797.1))          # 保持图形自身的 X、Y 次序，不缩放
        self.assertAlmostEqual(gap, .1)
        self.assertTrue(sx_blank.settle((70, 58.5), (70, 58))[0])

    def test_unexplained_difference_is_held(self):
        for real in ((100.8, 50), (101, 50), (100.51, 50), (200, 100), (0, 50), (float('nan'), 50)):
            self.assertIsNone(sx_blank.settle(real, (100, 50))[0])
        self.assertIsNone(sx_blank.settle((100.4, 50), (100.2, 50))[0])          # 毛坯带小数，不是取整造成

    def test_signed_side_must_match_exactly(self):
        both, length = (True, True), (True, False)
        self.assertIsNone(sx_blank.settle((100.04, 50), (100, 50), both)[0])
        self.assertTrue(sx_blank.settle((180, 59.05071), (180, 59.0507), both)[0])
        self.assertTrue(sx_blank.settle((50.3, 100), (100, 50), length)[0])       # 只批准了长，宽仍按取整核对
        self.assertIsNone(sx_blank.settle((50, 100.3), (100, 50), length)[0])

    def test_incomplete_record_is_held(self):
        for bad in ([50], [], None, [900, None], [900, 50, 1], [900, -50], '900x50'):
            self.assertIsNone(sx_blank.settle((900, 50), bad)[0])
            self.assertIn('不完整', sx_blank.text(bad))


class SplitPiece(unittest.TestCase):
    def test_piece_reference_is_its_own_outline_not_the_parent(self):
        # L 形板拆成两块，第二块比母板窄，依据不能沿用母板宽度
        from tempfile import TemporaryDirectory
        from shapely.geometry import Polygon
        import sx_split
        from cut_output import inspect_cut
        flat = dict(poly=Polygon([(0, 0), (900, 0), (900, 300), (400, 300), (400, 500), (0, 500)]), circles=[(50, 50, 5)], bends=[])
        with TemporaryDirectory() as td:
            outs = [str(Path(td)/n) for n in ('a.dxf', 'b.dxf')]
            sx_split.split_dxf(flat, [500], 'v', outs)
            self.assertEqual([sorted(inspect_cut(f)) for f in outs], [[500, 500], [300, 400]])
            self.assertEqual(sorted(inspect_cut(outs[1], [400, 300])), [300, 400])


if __name__ == '__main__':
    unittest.main()
