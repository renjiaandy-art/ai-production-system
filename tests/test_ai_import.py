import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME/'pipe'))
import ai_geom as G
import ai_import as A
import ai_read as R


def box(w, h, r=0):
    return [dict(x=0, y=0, r=r), dict(x=w, y=0, r=r), dict(x=w, y=h, r=r), dict(x=0, y=h, r=r)]


class Geometry(unittest.TestCase):
    def test_fillets_and_holes_have_exact_area(self):
        f, _ = G.from_read(dict(kind='plate', t=10, outline=box(100, 60, 5), holes=[[20, 30, 12]], slots=[dict(x=60, y=30, len=30, w=10, ang=0)]))
        want = 6000-(4-math.pi)*25-math.pi*36-(20*10+math.pi*25)
        self.assertAlmostEqual(f.area(), want, places=6)
        self.assertAlmostEqual(G.volume(G.solid(f, 10)), want*10, places=3)

    def test_arc_tangent_to_line_and_arc(self):
        f, _ = G.from_read(dict(kind='plate', t=12, outline=[dict(x=0, y=80), dict(x=0, y=68, r=6), dict(x=55, y=68), {'arc_to': [95, 28], 'r': 40, 'cw': True},
                                                              dict(x=95, y=0, r=20), dict(x=120, y=0), dict(x=120, y=44.6), dict(x=84.6, y=80)]))
        self.assertAlmostEqual(f.area(), 2763.31, delta=0.5)

    def test_bad_data_is_refused(self):
        for j in (dict(kind='plate', t=5, outline=[]), dict(kind='plate', t=5, outline=box(10, 10), holes=[[9, 9, 8]]),
                  dict(kind='plate', t=5, outline=[dict(x=0, y=0), dict(x=10, y=10), dict(x=10, y=0), dict(x=0, y=10)]),
                  dict(kind='plate', t=5, outline=box(10, 10, 8)), dict(kind='plate', t=5, outline=[dict(x='a', y=0)]*4)):
            with self.assertRaises(G.GeomError):
                G.from_read(j)

    def test_bent_part(self):
        j = dict(kind='bent', t=6, outline=box(100, 51), holes=[[10, 40, 7]], bend=dict(legs=[50, 50], turn=[90], ri=[12], dir=['up']))
        f, b = G.from_read(j, 0.38)
        self.assertAlmostEqual(f.size[0], 86.431, places=3)
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        q = Bnd_Box()
        BRepBndLib.AddOptimal_s(G.solid(f, 6, b), q)
        x0, y0, z0, x1, y1, z1 = q.Get()
        self.assertAlmostEqual(x1-x0, 50, places=2)
        self.assertAlmostEqual(z1-z0, 50, places=2)
        with self.assertRaises(G.GeomError):                # 孔压在圆角上
            G.from_read(dict(j, holes=[[48, 20, 7]]))

    def test_flat_pattern_uses_leg_to_find_k(self):
        j = dict(kind='bent', t=12, outline=box(424, 235), bend=dict(flat=True, at=[131], legs=[146, None], turn=[90], ri=[30], dir=['down']))
        f, b = G.from_read(j)
        rad = math.pi/2
        self.assertAlmostEqual(131+42-rad*(30+b['k']*12)/2, 146, places=1)
        with self.assertRaises(G.GeomError):
            G.from_read(dict(j, bend=dict(j['bend'], legs=[180, None])))

    def test_dxf_round_trip_keeps_true_arcs(self):
        f, _ = G.from_read(dict(kind='plate', t=10, outline=box(100, 60, 5), holes=[[20, 30, 12]]))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'a.dxf'
            f.dxf().saveas(p)
            g = G.dxf_flat(p)
        self.assertAlmostEqual(g.area(), f.area(), places=4)
        self.assertEqual(sum(e[0] == 'A' for e in g.outer), 4)
        self.assertEqual([round(x, 3) for x in G.measured(f)], [100, 60])

    def test_misplaced_small_hole_on_a_big_plate_is_caught(self):
        a, _ = G.from_read(dict(kind='plate', t=10, outline=box(1829, 1581), holes=[[330, 254, 25], [1499, 1327, 25]]))
        for holes, bad in (([[330, 254, 25], [1499, 1327, 25]], ''), ([[330, 254, 25], [1499, 1300, 25]], '孔'), ([[1499, 1327, 25], [330, 254, 25]], '')):
            b, _ = G.from_read(dict(kind='plate', t=10, outline=box(1829, 1581), holes=holes))
            d = G.same_flat(a, b)
            self.assertEqual(bool(d), bool(bad), d)
            self.assertIn(bad, d)
        c, _ = G.from_read(dict(kind='plate', t=10, outline=box(1829, 1581, 40), holes=[[330, 254, 25], [1499, 1327, 25]]))
        self.assertIn('外形', G.same_flat(a, c))
        s1, s2 = ([dict(x=700, y=300, len=60, w=20, ang=0)], [dict(x=700, y=330, len=60, w=20, ang=0)])
        e, f = (G.from_read(dict(kind='plate', t=10, outline=box(1829, 1581), slots=s))[0] for s in (s1, s2))
        self.assertIn('长孔', G.same_flat(e, f))
        self.assertEqual(G.same_flat(e, e), '')

    def test_steel_sections_and_cuts(self):
        import ai_steel as S
        for T, sec in ((S.CHANNEL, 'channel'), (S.IBEAM, 'ibeam')):
            for k, v in T.items():
                kg = G.volume(S.solid(dict(sec=sec, size=[k], L=1000)))*7.85e-6
                self.assertAlmostEqual(kg/v[4], 1, delta=0.025, msg=k)
        j = dict(sec='channel', size=[200, 75, 9], L=850, cuts=[dict(dir='y', hole=[35, 280, 22], to=11), dict(dir='y', slot=dict(x=48, y=165, len=32, w=12, ang=90))])
        body = S.solid(j)
        self.assertAlmostEqual(G.volume(S.solid(dict(j, cuts=[])))-G.volume(body), 11*math.pi*121+2*11*(20*12+math.pi*36), delta=1)
        full = G.volume(S.solid(dict(j, cuts=[])))
        moved = S.solid(dict(j, cuts=[dict(dir='y', hole=[35, 300, 22], to=11), j['cuts'][1]]))
        self.assertEqual(G.same_solid(body, body, full), '')
        self.assertTrue(G.same_solid(moved, body, full))
        other = S.solid(dict(j, cuts=[dict(dir='y', hole=[35, 280, 22], **{'from': 189}), j['cuts'][1]]))
        self.assertTrue(G.same_solid(other, body, full))    # 孔开在另一条腿上，是左右手件
        for bad in (dict(j, size=['99z']), dict(j, L=0), dict(j, cuts=[dict(dir='x', hole=[900, 10, 5])]), dict(j, sec='zz')):
            with self.assertRaises(G.GeomError):
                S.solid(bad)

    def test_radii_are_not_rounded_to_common_values(self):
        f, _ = G.from_read(dict(kind='plate', t=10, outline=box(200, 160, 26.5)))
        self.assertEqual({a[2] for a in G.features(f)['arcs']}, {26.5})


class Judge(unittest.TestCase):
    def part(self, **kw):
        return dict(dict(type='part', no='P1', kind='plate', t=10, family='steel', mass_kg=0.47, outline=box(100, 60), holes=[]), **kw)

    def run_judge(self, first, others):
        got = iter(others)
        real, R.ask = R.ask, lambda *a, **k: next(got)
        try:
            return R.judge(None, {}, first, None, None)
        finally:
            R.ask = real

    def test_two_matching_reads_and_weight_pass(self):
        self.assertTrue(self.run_judge(self.part(), [self.part()])['ok'])

    def test_wrong_weight_never_passes(self):
        v = self.run_judge(self.part(mass_kg=0.9), [self.part(mass_kg=0.9)]*2)
        self.assertFalse(v['ok'])

    def test_different_hole_is_caught(self):
        a, b, c = self.part(holes=[[20, 30, 13]], mass_kg=0), self.part(holes=[[20, 30, 14]], mass_kg=0), self.part(mass_kg=0)
        self.assertFalse(self.run_judge(a, [b, c])['ok'])

    def test_third_read_settles(self):
        v = self.run_judge(self.part(), [self.part(outline=box(100, 50)), self.part()])
        self.assertTrue(v['ok'])

    def test_bend_direction_matters(self):
        def bent(d):
            return self.part(kind='bent', t=6, mass_kg=0, outline=[dict(x=0, y=0), dict(x=100, y=0), dict(x=100, y=51), dict(x=10, y=51), dict(x=0, y=41)],
                             bend=dict(legs=[50, 50], turn=[90], ri=[12], dir=[d]))
        self.assertTrue(self.run_judge(bent('up'), [bent('up')])['ok'])
        self.assertFalse(self.run_judge(bent('up'), [bent('down'), dict(type='part', kind='other')])['ok'])


class Bom(unittest.TestCase):
    def make(self, pages):
        issues = []
        docs, lists = A.collect([dict(file='f%d' % i, page=0) for i in range(len(pages))], pages, [None]*len(pages))
        return A.tree('JOB', 'n', docs, lists, lambda *a: issues.append(a)), issues

    def rows(self, *r):
        return [dict(item=str(i), no=n, qty=q, kind='make', name=n) for i, (n, q) in enumerate(r, 1)]

    def test_flat_list_is_not_added_on_top_of_drawing_bom(self):
        p = lambda n, kg: dict(type='part', no=n, mass_kg=kg, kind='plate')
        tree, issues = self.make([
            dict(type='assembly', no='TOP', name_zh='物料清单', bom=self.rows(('A-A', 2), ('B-A', 1), ('C-B', 1))),          # 清单页被认成装配图，图号还带着版次
            dict(type='assembly', no='TOP', rev='B', name_zh='总成', mass_kg=7, weld=True, bom=self.rows(('A', 2), ('SUB', 1))),
            dict(type='assembly', no='SUB', rev='A', mass_kg=5, bom=self.rows(('B', 1), ('C', 1))), p('A', 1), p('B', 2), p('C', 3)])
        self.assertEqual([(k['code'], k['qty']) for k in tree['kids']], [('A', 2), ('SUB', 1)])
        self.assertEqual(tree['zh'], '总成')
        self.assertFalse([i for i in issues if '用量不一致' in i[1] or '清单里有' in i[1] or '重量对不上' in i[1]])

    def test_weight_balance_flags_double_count(self):
        p = lambda n, kg: dict(type='part', no=n, mass_kg=kg, kind='plate')
        _, issues = self.make([dict(type='assembly', no='TOP', mass_kg=3, bom=self.rows(('A', 4), ('B', 1))), p('A', 1), p('B', 1)])
        self.assertTrue([i for i in issues if '重量对不上' in i[1]])

    def test_missing_drawing_and_loop(self):
        tree, issues = self.make([dict(type='assembly', no='TOP', bom=self.rows(('X', 1)))])
        self.assertTrue(tree['kids'][0]['lock'])
        self.assertTrue([i for i in issues if '缺图纸' in i[1]])
        # 互相引用只停这一件，写进问题清单，不停整批
        tree, issues = self.make([dict(type='assembly', no='JOB', bom=self.rows(('S', 1))), dict(type='assembly', no='S', bom=self.rows(('JOB', 1)))])
        self.assertTrue([i for i in issues if '互相引用' in i[1]])


if __name__ == '__main__':
    unittest.main()
