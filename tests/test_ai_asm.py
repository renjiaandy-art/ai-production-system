import copy
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME/'pipe'))
import ai_asm as M
import ai_geom as G
import ai_pose as P


def plate(w, h, t, holes=()):
    f, _ = G.from_read(dict(kind='plate', t=t, outline=[dict(x=0, y=0), dict(x=w, y=0), dict(x=w, y=h), dict(x=0, y=h)], holes=[list(q) for q in holes]))
    return G.solid(f, t)


def part(shape, qty=1, name='件'):
    return dict(no='N', name=name, qty=qty, shape=shape, F=P.features(shape), kg=1, mat='Q235')


def fix(x, y, z):
    return [dict(axis=a, my=m, to=t, off=o) for a, (m, t, o) in zip('XYZ', (x, y, z))]


# 底板 200×100×10，两块立板 60×40×8 分立两侧，一根 Ø20 销插在底板 Ø20.4 孔里
def bench():
    base, wall = plate(200, 100, 10, [(100, 50, 20.4)]), plate(60, 40, 8, [(45, 20, 9)])
    pin = G.turned([[0, 50, 20]], [])
    parts = {'1': part(base), '2': part(wall, 2), '3': part(pin)}
    hole = next(k for k, f in parts['1']['F'].items() if f['kind'] == 'cyl')
    axis = next(k for k, f in parts['3']['F'].items() if f['kind'] == 'cyl')
    ans = dict(scale=1, projection='third', place=[
        dict(id='1#1', x='+X', y='+Y', spin=[], fix=fix(('min', 0, 0), ('min', 0, 0), ('min', 0, 0))),
        dict(id='2#1', x='+Z', y='+Y', spin=[], fix=fix(('min', '1#1.min', 0), ('min', '1#1.min', 30), ('min', '1#1.max', 0))),
        dict(id='2#2', x='+Z', y='-Y', spin=[], fix=fix(('max', '1#1.max', 0), ('min', '1#1.min', 30), ('min', '1#1.max', 0))),
        dict(id='3#1', x='+Z', y='+X', spin=[], fix=fix((axis, '1#1.'+hole, 0), (axis, '1#1.'+hole, 0), ('min', '1#1.min', 0)))],
        dims=[dict(text='200', value=200, tol='±1', axis='X', **{'from': '2#1.min', 'to': '2#2.max'}), dict(text='30', value=30, tol=0, axis='Y', **{'from': '1#1.min', 'to': '2#1.min'})])
    return parts, ['1#1', '2#1', '2#2', '3#1'], ans


def paper(items, dest, scale=1.0, skip=(), leave=()):
    """按三视图画一张矢量图当客户原图"""
    import fitz
    d = fitz.open()
    pg = d.new_page(width=1600, height=1100)
    k = scale*P.INCH
    for v, (x, y) in {'主视': (200, 900), '俯视': (200, 500), '右视': (1000, 900)}.items():
        if v in skip:
            continue
        s = [i.shape() for i in (leave[v] if v in leave else items).values()]
        for q in [q for L in P.outlines(s, *M.VIEWS[v]) for q in L]:
            pg.draw_polyline([(x+a*k, y-b*k) for a, b in q], color=(0, 0, 0), width=1)
    d.save(dest)
    return P.Sheet(dest, 0)


class Pose(unittest.TestCase):
    def setUp(self):
        self.parts, self.ids, self.ans = bench()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        items, errs = P.solve(self.parts, self.ids, self.ans['place'])
        self.assertEqual(errs, [])
        self.sheet = paper(items, str(Path(self.dir.name)/'a.pdf'))

    def run_with(self, change=lambda a: None, sheets=None):
        a = copy.deepcopy(self.ans)
        change(a)
        return M.check(self.parts, self.ids, a, [self.sheet] if sheets is None else sheets)

    def test_right_answer_passes(self):
        g = self.run_with()
        self.assertTrue(g['ok'], g['why'])
        self.assertTrue(all(d['ok'] for d in g['dims']))
        self.assertGreater(min(g['score'].values()), 0.95)
        lo, _ = P.bounds(g['items']['3#1'].shape())
        self.assertAlmostEqual(lo[0], 90, places=3)

    def test_flipped_part_is_caught_by_the_drawing(self):
        # 右边立板上下颠倒：不碰撞、尺寸也对，只有原图线条（孔位）能看出来
        g = self.run_with(lambda a: a['place'][2].update(x='-Z', y='+Y'))
        self.assertFalse(g['ok'])
        self.assertTrue(any('2#2' in w for w in g['why']), g['why'])

    def test_projection_is_worked_out_when_not_given(self):
        g = self.run_with(lambda a: a.pop('projection'))
        self.assertEqual({h['view'] for h in g['reg']}, {'主视', '俯视', '右视'})

    def test_hidden_orientation_is_reported(self):
        # 左边立板被挡住，颠倒了图上也看不出来，必须提出来让人确认；看得见的那块不用问
        g = self.run_with()
        self.assertEqual([d[0] for d in g['doubt']], ['2#1'])

    def test_small_shift_and_wrong_dimension(self):
        def shift(a):
            a['place'][2]['fix'][1]['off'] = 33
        g = self.run_with(shift)
        self.assertFalse(g['ok'])
        self.assertIn('偏了约', ' '.join(g['why']))

    def test_part_left_out_of_a_section_view(self):
        # 剖视图里略去一件不画，另外两个方向吻合就不算错；两个方向都没有就不能放过
        items, _ = P.solve(self.parts, self.ids, self.ans['place'])
        full = {k: v for k, v in items.items()}
        few = {k: v for k, v in items.items() if k[0] != '2'}
        s = paper(full, str(Path(self.dir.name)/'c.pdf'), leave={'右视': few})
        g = self.run_with(sheets=[s])
        self.assertTrue(g['ok'], g['why'])
        self.assertIn('2#2', [k for k, *_ in g['hidden']+g['doubt']])     # 放行，但看不见的地方要提出来
        s = paper(full, str(Path(self.dir.name)/'d.pdf'), leave={'右视': few, '俯视': few})
        self.assertFalse(self.run_with(sheets=[s])['ok'])

    def test_clash_and_loose_part(self):
        def sink(a):
            a['place'][1]['fix'][2]['off'] = -4
        self.assertTrue(self.run_with(sink)['clash'])

        def lift(a):
            a['place'][1]['fix'][2]['off'] = 4
        self.assertIn('2#1', self.run_with(lift)['loose'])

    def test_no_drawing_evidence_is_not_a_pass(self):
        g = self.run_with(sheets=[])
        self.assertEqual(g['why'], [])
        self.assertFalse(g['ok'])

    def test_undimensioned_offset_is_settled_from_the_lines(self):
        a = copy.deepcopy(self.ans)
        a['place'][2]['fix'][1]['off'] = 34                 # 2#2 的 Y 向图上没标，读错 4 mm
        g = M.check(self.parts, self.ids, a, [self.sheet])
        self.assertFalse(g['ok'])
        g = M.settle(self.parts, self.ids, a, [self.sheet], g)
        self.assertTrue(g['ok'])
        self.assertEqual(list(g['moved']), ['2#2'])
        self.assertAlmostEqual(P.bounds(g['items']['2#2'].shape())[0][1], 30, delta=0.4)

    def test_settling_never_overrides_a_labelled_dimension(self):
        a = copy.deepcopy(self.ans)
        a['place'][1]['fix'][1]['off'] = a['dims'][1]['value'] = 34       # 标注就是 34，图面画的是 30：不能按图面改
        g = M.check(self.parts, self.ids, a, [self.sheet])
        self.assertFalse(M.settle(self.parts, self.ids, a, [self.sheet], g)['ok'])

    def test_axis_without_any_evidence_is_reported(self):
        a = copy.deepcopy(self.ans)
        a['dims'] = a['dims'][:1]
        g = M.check(self.parts, self.ids, a, [self.sheet])
        self.assertEqual(g['blind'], {})
        items, _ = P.solve(self.parts, self.ids, self.ans['place'])
        few = {k: v for k, v in items.items() if k != '3#1'}
        s = paper(items, str(Path(self.dir.name)/'e.pdf'), leave={'俯视': few, '右视': items})
        for h in g['reg']:                                  # 销只在主视图看得见
            if h['view'] != '主视':
                h['part'].pop('3#1', None)
        real, M.register = M.register, lambda *a: g['reg']
        self.addCleanup(setattr, M, 'register', real)
        self.assertEqual(M.check(self.parts, self.ids, a, [s])['blind'], {'3#1': ['Y']})

    def test_one_view_is_not_enough(self):
        items, _ = P.solve(self.parts, self.ids, self.ans['place'])
        one = paper(items, str(Path(self.dir.name)/'b.pdf'), skip=('俯视', '右视'))
        self.assertFalse(self.run_with(sheets=[one])['ok'])

    def test_bad_relations_are_reported(self):
        for change in (lambda a: a['place'][0]['fix'][0].update(to='2#1.min'), lambda a: a['place'].pop(), lambda a: a['place'][1]['fix'].pop(),
                       lambda a: a['place'][1]['fix'][0].update(my='P99'), lambda a: a['place'][1].update(x='+Y')):
            g = self.run_with(change)
            self.assertTrue(g['errs'])
            self.assertFalse(g['ok'])

    def test_angle_check(self):
        F = self.parts['1']['F']
        a, b = next(k for k, f in F.items() if f['kind'] == 'plane' and abs(f['n'][0]) > .9), next(k for k, f in F.items() if f['kind'] == 'plane' and abs(f['n'][1]) > .9)
        items, _ = P.solve(self.parts, self.ids, self.ans['place'])
        ok, bad = M.angles(items, [dict(value=90, a='1#1.'+a, b='1#1.'+b), dict(value=80, a='1#1.'+a, b='1#1.'+b)])
        self.assertTrue(ok['ok'])
        self.assertFalse(bad['ok'])

    def test_swapped_twins_count_as_same(self):
        a = self.run_with()
        c = copy.deepcopy(self.ans)
        c['place'][1]['id'], c['place'][2]['id'] = '2#2', '2#1'
        self.assertTrue(M.same(a, M.check(self.parts, self.ids, c, [])))


class Fit(unittest.TestCase):
    def test_sheet_scale_is_found_when_the_title_block_differs(self):
        parts, ids, ans = bench()
        items, _ = P.solve(parts, ids, ans['place'])
        with tempfile.TemporaryDirectory() as d:
            s = paper(items, d+'/a.pdf', scale=0.4)
            g = M.check(parts, ids, dict(ans, scale=1), [s])
        self.assertTrue(g['ok'], g['why'])

    def test_copies_are_placed_by_shift(self):
        parts, ids, ans = bench()
        parts['2']['qty'] = 3
        place = [dict(id='2#3', like='2#1', shift=[50, 0, 0])]+ans['place']
        items, errs = P.solve(parts, ids+['2#3'], place)
        self.assertEqual(errs, [])
        np.testing.assert_allclose(items['2#3'].T-items['2#1'].T, [50, 0, 0])
        for bad in (dict(id='2#3', like='1#1', shift=[0, 0, 0]), dict(id='2#3', like='2#3', shift=[0, 0, 0]), dict(id='2#3', like='2#1', shift=[1])):
            self.assertTrue(P.solve(parts, ids+['2#3'], [bad]+ans['place'])[1])

    def test_extra_standard_parts_are_ignored(self):
        parts, ids, ans = bench()
        items, errs = P.solve(parts, ids, ans['place']+[dict(id='9#1', x='+X', y='+Y', fix=[])])
        self.assertEqual((errs, sorted(items)), ([], sorted(ids)))

    def test_skew_hole_is_located_by_its_end_centre(self):
        s = P.moved(plate(100, 60, 10, [(30, 20, 12)]), np.array([[.8, 0, .6], [0, 1, 0], [-.6, 0, .8]]), (0, 0, 0))
        F = P.features(s)
        k = next(k for k, f in F.items() if f['kind'] == 'cyl')
        it = P.Item('1#1', dict(shape=s, F=F))
        it.turn(np.eye(3))
        ends = [[it.ref(k+e, i) for i in range(3)] for e in 'ab']
        want = [[.8*30+.6*z, 20, -.6*30+.8*z] for z in (0, 10)]
        np.testing.assert_allclose(ends, want, atol=1e-3)
        with self.assertRaises(G.GeomError):
            it.ref(k, 0)


class Whole(unittest.TestCase):
    def test_nested_units_get_own_sets(self):
        parts, ids, ans = bench()
        leaf = lambda k, path, q: dict(cls='drawing', path=path, find=k, code='C'+path, mcode='C'+path, zh='件', qty=q, uw=1, kids=[dict(cls='raw', spec='t,Q235', kids=[])],
                                       ai=dict(shape=dict(body=parts[k]['shape'])))
        sub = dict(cls='drawing', path='1', find='1', code='S', mcode='S', zh='部件', qty=2, uw=1, kids=[leaf('1', '1.1', 1), leaf('2', '1.2', 2), leaf('3', '1.3', 1)])
        root = dict(cls='drawing', path='', find='', code='R', mcode='R', zh='总成', qty=1, uw=1, kids=[sub])
        def place(raw, name, pages, ps, store, log=print):
            if name.startswith('S'):
                a = ans
            else:
                a = dict(place=[dict(id='1#1', x='+X', y='+Y', fix=fix(('min', 0, 0), ('min', 0, 0), ('min', 0, 0))),
                                dict(id='1#2', x='+X', y='+Y', fix=fix(('min', '1#1.max', 0), ('min', 0, 0), ('min', 0, 0)))])
            g = M.check(ps, ['%s#%d' % (k, i+1) for k, p in ps.items() for i in range(p['qty'])], a, [])
            return dict(g, ok=True, how='')
        old, M.place = M.place, place
        self.addCleanup(setattr, M, 'place', old)
        page = dict(file='a', page=0, key='k')
        docs = {k: dict(sheets=[(page, dict(type='assembly'))], reads=[]) for k in 'SR'}
        got = M.assemble('.', root, docs, Path('.'), lambda s: None, lambda *a: self.fail(a))
        self.assertEqual(sorted((p, o) for p, o, _ in got), sorted([('1.1', '1#0|1.1#0'), ('1.2', '1#0|1.2#0'), ('1.2', '1#0|1.2#1'), ('1.3', '1#0|1.3#0'),
                                                                     ('1.1', '1#1|1.1#1'), ('1.2', '1#1|1.2#2'), ('1.2', '1#1|1.2#3'), ('1.3', '1#1|1.3#1')]))
        self.assertAlmostEqual(max(P.bounds(s)[1][0] for _, _, s in got), 400, places=3)

    def test_sheet_choice_keeps_other_sheets_of_the_same_revision(self):
        a, b, c = [dict(type='assembly', sheet=s, rev=r, bom=[1]) for s, r in ((1, 'B'), (1, ''), (2, 'B'))]
        d = dict(sheets=[(dict(file='list'), b), (dict(file='p1'), a), (dict(file='p2'), c)], reads=[a, b, c])
        self.assertEqual([p['file'] for p in M.drawings_of(d)], ['p1', 'p2'])


class Drawing(unittest.TestCase):
    def test_every_locating_dimension_is_drawn(self):
        import ai_weld
        import ezdxf
        parts, ids, ans = bench()
        g = M.check(parts, ids, dict(ans, welds=[dict(a='1', b='2', text='6 mm 角焊')]), [])
        _, touch = P.clashes(g['items'])
        with tempfile.TemporaryDirectory() as d:
            ai_weld.draw(d+'/x', dict(name='台架', dno='B1', qty=1, kg=1, weld=True), g['items'], parts, g, touch)
            texts = [e.dxf.text for e in ezdxf.readfile(d+'/x_图.dxf').modelspace().query('DIMENSION')]
            two = ' '.join(e.dxf.text for e in ezdxf.readfile(d+'/x2_图.dxf').modelspace().query('TEXT'))
            self.assertTrue(Path(d+'/x.pdf').stat().st_size)
        for t in ('200', '30', '(100)', '(70)'):
            self.assertTrue(any(t in x for x in texts), (t, texts))
        self.assertIn('6 mm 角焊', two)

    def test_label_that_differs_from_the_solid_shows_the_measured_value(self):
        import ai_weld
        parts, ids, ans = bench()
        ans['dims'][1]['value'] = 30.3
        g = M.check(parts, ids, ans, [])
        self.assertEqual(ai_weld.drift(g), [('30.3', '30')])
        self.assertIn('(30)', [d[3] for d in ai_weld.spots(g['items'], g)[0]])
        ans['dims'][1]['value'] = 30.018                    # 差得很小：照样标实测值，但不用提问
        g = M.check(parts, ids, ans, [])
        self.assertEqual(ai_weld.drift(g), [])
        self.assertIn('(30)', [d[3] for d in ai_weld.spots(g['items'], g)[0]])

    def test_weld_marks(self):
        import ai_weld
        parts, ids, ans = bench()
        g = M.check(parts, ids, dict(ans, welds=[dict(a='1', b='2', text='x')]), [])
        _, touch = P.clashes(g['items'])
        self.assertTrue(ai_weld.joints(g['items'], touch, g['read']['welds'], (2**-.5, 2**-.5, 0), (-6**-.5, 6**-.5, 2*6**-.5))[0]['at'])


class Delta(unittest.TestCase):
    def test_only_changes_are_written_and_the_rest_is_kept(self):
        old = dict(scale=.1, place=[dict(id='1#1', x='+X'), dict(id='2#1', x='+X')], dims=[dict(text='100', value=100), dict(text='7', value=7), dict(text='9', value=9)],
                   angles=[], welds=[dict(a='1', b='2')], notes=['去毛刺'], unread=['问'], _usd=.3, _by='x')
        new = M.merge(old, dict(place=[dict(id='2#1', x='-X'), dict(id='3#1', x='+Y')], dims=[dict(n='d1', text='100', value=101), dict(text='55', value=55)], drop=['d2'], unread=[], _usd=.1, _by='y'))
        self.assertEqual([(r['id'], r['x']) for r in new['place']], [('1#1', '+X'), ('2#1', '-X'), ('3#1', '+Y')])
        self.assertEqual([d['value'] for d in new['dims']], [101, 9, 55])
        self.assertEqual((new['welds'], new['notes'], new['unread'], new['scale'], new['_usd']), (old['welds'], ['去毛刺'], [], .1, .1))
        self.assertEqual([d['value'] for d in old['dims']], [100, 7, 9])            # 原来那份不动
        self.assertNotIn('n', new['dims'][0])


if __name__ == '__main__':
    unittest.main()
