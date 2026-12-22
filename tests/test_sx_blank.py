import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import sx_blank


class Blank(unittest.TestCase):
    def test_real_geometry_wins_over_rounded_bom(self):
        size, gap = sx_blank.settle((3048, 4797.1), (4797, 3048))
        self.assertEqual(size, (3048, 4797.1))          # 保持图形自身的 X、Y 次序，不缩放
        self.assertAlmostEqual(gap, .1)

    def test_wrong_view_scale_or_revision_is_held(self):
        for real in ((400, 200), (201.5, 100), (0, 100), (float('nan'), 100)):
            self.assertIsNone(sx_blank.settle(real, (200, 100))[0])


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
