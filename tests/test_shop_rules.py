import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import shop_like as L
import shop_rules as S


def part(**k):
    return dict(dict(p='1.1', n='板', k='part', cat='自制件', rt=['LASER', 'QC'], rw='激光切外形', sp2='500×300×5', uw=5.9, material='S235JR'), **k)


FRAME = dict(n='方口安装框', sp2='1020×1020×30', uw=36.4)


class Rules(unittest.TestCase):
    def errs(self, *kids, **top):
        return S.check(dict(tree=dict(dict(n='总成', rt=['WELD', 'QC'], kids=list(kids)+[part(p='9')]), **top)))

    def test_thick_narrow_frame_must_be_sawn_and_welded(self):
        self.assertTrue(any('冷拉扁钢' in x for x in self.errs(part(**FRAME))))
        self.assertEqual(self.errs(part(rt=['SAW', 'BEVEL', 'WELD', 'GRIND', 'DRILL', 'TAP', 'QC'], **FRAME)), [])
        self.assertEqual(self.errs(part(n='厚板', sp2='1020×1020×30', uw=240)), [])          # 实心板不算框
        self.assertEqual(self.errs(part(n='吸声棉', sp2='974×859×50', uw=2, material='FR30-50 TH')), [])
        self.assertEqual(self.errs(part(n='盖框', sp2='785×350×4', uw=2.7)), [])              # 薄板框照常激光

    def test_locked_part_still_needs_route_and_instructions(self):
        e = self.errs(part(rt=['REVIEW', 'QC'], rw=''))
        self.assertTrue(any('工艺路线没写' in x for x in e) and any('工艺说明没写' in x for x in e))

    def test_single_plate_cover_has_no_welding(self):
        e = S.check(dict(tree=dict(n='总', rt=['ASSY'], kids=[dict(p='3', n='侧检修盖', rt=['WELD', 'QC'], kids=[part(p='3.1')])])))
        self.assertTrue(any('不需要焊接' in x for x in e))

    def test_tube_bundle_needs_expanding_and_leak_test(self):
        tube = part(n='铝换热管', sp2='Φ20×1×1616', rt=['SAW', 'QC'], tq=915, uw=.26, material='EN AW-6060')
        self.assertTrue(any('穿管胀管' in x for x in self.errs(tube)))
        full = ['WELD', 'GRIND', 'BLAST', 'PAINT', 'EXPAND', 'LEAK', 'PREP', 'WELD2', 'GRIND2', 'PAINT2', 'SEAL', 'QC']
        self.assertEqual(self.errs(tube, rt=full), [])

    def test_formed_envelope_is_not_a_blank_size(self):
        self.assertTrue(any('外包尺寸' in x for x in self.errs(part(sp2='14.991×1222×1277.981'))))
        self.assertEqual(self.errs(part(sp2='165.1×215.9×15.875')), [])                       # 5/8 英寸板

    def test_same_frame_in_an_old_project_is_found_first(self):
        a = part(**FRAME)
        old = part(n='顶部方框', sp2='冷拉扁钢 40×30', dim_l=1020, dim_w=1020, dim_h=30, uw=36.9, rt=['SAW', 'WELD', 'QC'])
        other = part(n='安装板', sp2='1000×900×30', uw=200)
        self.assertGreater(L.score(a, old)[0], L.score(a, other)[0]+3)


if __name__ == '__main__':
    unittest.main()
