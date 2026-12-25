import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME/'pipe'))
import ai_import as A
import ai_parts as X
import ai_read as R


def rect(w, h):
    return [dict(x=0, y=0), dict(x=w, y=0), dict(x=w, y=h), dict(x=0, y=h)]


def plate(item, w=100, h=60, t=10, qty=2, **kw):
    return dict(item=item, kind='plate', t=t, family='steel', outline=rect(w, h), holes=[[20, 20, 11]], qty=qty, unread=[], **kw)


ROWS = [dict(item='1', no='', name='底板', qty=1, spec='t=10', kind='make'), dict(item='2', no='N/A', name='立板', qty=2, spec='', kind='make')]


class Decide(unittest.TestCase):
    def verdict(self, *reads, row=None):
        return X.decide(dict(row=row or ROWS[0], reads=list(reads)))

    def test_two_equal_reads_pass(self):
        v = self.verdict(plate('1'), plate('1'))
        self.assertTrue(v['ok'])
        self.assertEqual(v['qty'], 2)

    def test_different_reads_are_locked_and_third_settles(self):
        self.assertFalse(self.verdict(plate('1'), plate('1', w=110))['ok'])
        self.assertTrue(self.verdict(plate('1'), plate('1', w=110), plate('1', w=110))['ok'])
        self.assertFalse(self.verdict(plate('1'), None)['ok'])

    def test_weight_in_the_list_must_agree(self):
        kg = 100*60*10*7.85e-6
        self.assertTrue(self.verdict(plate('1'), plate('1'), row=dict(ROWS[0], spec='重量：%.2f kg' % (2*kg)))['ok'])      # 本行合计
        self.assertFalse(self.verdict(plate('1'), plate('1'), row=dict(ROWS[0], spec='重量：9.9 kg'))['ok'])

    def test_broken_geometry_only_affects_that_part(self):
        self.assertIn('第一遍', ' '.join(self.verdict(dict(plate('1'), outline=[]), plate('1'))['why']))

    def test_assumed_dimension_keeps_a_shape_but_locks_cutting(self):
        a = dict(plate('1'), guess=['t'], unread=['板厚没标，暂按 10'])
        v = self.verdict(a, plate('1'))
        self.assertFalse(v['ok'])
        self.assertIsNotNone(v['shape'])
        self.assertIn('暂按 10', ' '.join(v['why']))
        self.assertTrue(v['same'])
        self.assertEqual(v['guess'], ['t'])

    def test_cross_check_counts_only_when_it_backs_the_other_model(self):
        a, b = plate('1', w=110), plate('1')
        self.assertTrue(self.verdict(a, b, plate('1'))['ok'])           # 核对后认可另一个模型的推导
        self.assertFalse(self.verdict(a, b, plate('1', w=110))['ok'])   # 只是坚持自己
        self.assertTrue(self.verdict(dict(a, guess=['outline'], outline=b['outline']), b, plate('1'))['ok'])

    def test_same_number_with_different_holes_is_split(self):
        row = dict(ROWS[0], item='9', qty=6)
        v = lambda n, x: dict(plate('9'+n, qty=2), holes=[[x, 30, 11]])
        A_ = {'9A': v('A', 20), '9B': v('B', 50), '10': plate('10')}
        B_ = {'9A': v('A', 50), '9B': v('B', 20)}
        got = X.pair(row, A_, B_)
        self.assertEqual([g['row']['item'] for g in got], ['9A', '9B'])
        self.assertTrue(all(X.decide(g)['ok'] and X.decide(g)['qty'] == 2 for g in got))
        self.assertEqual(len(X.pair(dict(row, item='1'), {'1': plate('1'), '10': plate('10')}, {})), 1)

    def test_edge_turning_inside_the_bend_gives_a_shape_but_no_cutting(self):
        j = dict(item='1', kind='bent', t=10, outline=[dict(x=x, y=y) for x, y in ((0, 100), (300, 100), (500, 0), (500, 400), (300, 300), (0, 300))], holes=[[50, 200, 12]],
                 bend=dict(legs=[300, 200], turn=[90], ri=[10], dir=['down']))
        s, bad = X.pose(j)
        self.assertEqual(bad, '')
        self.assertIn('过渡边图上没标', s['bend']['rough'])
        self.assertAlmostEqual(s['flat'].size[0], 500-40+1.5707963*(10+.44*10), places=2)
        v = X.decide(dict(row=dict(ROWS[0], item='1', qty=1), reads=[j, dict(j)]))
        self.assertFalse(v['ok'])
        self.assertIsNotNone(v['shape'])
        square = dict(j, outline=[dict(x=x, y=y) for x, y in ((0, 0), (500, 0), (500, 400), (0, 400))])
        self.assertNotIn('rough', X.pose(square)[0]['bend'])

    def test_only_the_thickness_differs_is_left_to_the_drawing_lines(self):
        import ai_thick
        a, b = plate('1'), dict(plate('1'), t=30)
        v = self.verdict(a, b, dict(a))
        self.assertFalse(v['ok'])
        self.assertEqual(v['other_t'], 30)
        t = float(a['t'])
        self.assertTrue(ai_thick.proven(v, dict(t=('yes', t, 1), a=('unknown', None, 0), b=('unknown', None, 0), face=0)))
        self.assertFalse(ai_thick.proven(v, dict(t=('no', 30, 1), a=('unknown', None, 0), b=('unknown', None, 0), face=0)))
        self.assertNotIn('other_t', self.verdict(a, dict(plate('1', w=110), t=30), dict(a)))      # 外形也不同的不算

    def test_which_rows_need_taking_apart(self):
        docs = {'P100200': {}}
        w = lambda **k: X.wanted(k, docs, A.alias)
        self.assertFalse(w(no='P100200', kind='make'))
        self.assertTrue(w(no='', kind='make', name='筋板'))
        self.assertTrue(w(no='GB/T 706 200x75x9.0 - 1650', kind='buy', name='热轧槽钢'))
        self.assertFalse(w(no='', kind='buy', name='轴承'))
        self.assertFalse(w(no='', kind='std', name='钢板螺钉'))
        self.assertTrue(X.own_number(dict(no='EMC-M011811045')))
        self.assertFalse(X.own_number(dict(no='Q235圆钢 Ø20×75')))
        self.assertFalse(X.own_number(dict(no='N/A')))


class Tree(unittest.TestCase):
    """一张总图带三种件：没图号的板、写长度的型材、缺图的正式图号；零件图里写了自己的图号"""
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        asm = dict(type='assembly', no='ASM1000', name_zh='支架', weld=True, mass_kg=0, material='Q235B', family='steel', bom=[
            dict(item='3', no='GB/T 706 200x75x9.0 - 650 Q235', name='热轧槽钢', qty=650, spec='重量：16.75 kg', kind='buy'),
            dict(item='2', no='EMC-M0118110', name='筋板', qty=1, kind='make'), dict(item='1', no='', name='底板', qty=1, kind='make'), dict(item='4', no='PART2000', name='盖板', qty=1, kind='make')])
        part = dict(plate('1'), type='part', no='PART2000', name_zh='盖板', mass_kg=0, material='Q235', bom=[dict(item='1', no='PART2000', qty=1, kind='make')])
        ps = [dict(file='a.pdf', page=0, key='a', same=[]), dict(file='b.pdf', page=0, key='b', same=[])]
        self.docs, self.lists = A.collect(ps, [asm, part], [None, dict(ok=True, read=part, shape=R.shape(part), why=[], how='x')])
        steel = dict(item='3', kind='profile', sec='channel', size=[200, 75, 9], L=650, qty=2, cuts=[], unread=[])
        one = dict(parts=[plate('1', qty=1), plate('2', qty=1), steel], unread=['件 2 厚度两处不同'])

        def ask(store, key, msg, pics, tier, tag):
            for p in copy.deepcopy(one)['parts']:
                pass
            return copy.deepcopy(one)
        for mod, name, new in ((X, 'ask', ask), (X.ai_read, 'images', lambda *a: ([b''], ''))):
            old = getattr(mod, name)
            setattr(mod, name, new)
            self.addCleanup(setattr, mod, name, old)
        self.issues = []

    def test_parts_without_drawings_come_from_the_assembly(self):
        iss = lambda *a: self.issues.append(a)
        A.unpack(Path(self.dir.name), self.docs, Path(self.dir.name), lambda s: None, iss)
        root = A.tree('P', 'n', self.docs, self.lists, iss)
        self.assertEqual([k['mcode'] for k in root['kids']], ['ASM1000-1', 'EMC-M0118110', 'ASM1000-3', 'PART2000'])
        base, rib, steel, cover = root['kids']
        self.assertEqual(steel['qty'], 2)                   # 650 是长度，不是件数
        self.assertEqual((steel['kids'][0]['sec'], steel['kids'][0]['L'], steel['route'][0]), ('channel', 650, 'SAW'))
        self.assertNotIn('lock', base)
        self.assertIn('lock', rib)                          # 有正式图号却没给图，不能按总图下料
        self.assertNotIn('lock', cover)
        self.assertEqual(cover['kids'][0]['cls'], 'raw')    # 明细写自己图号的零件图不当成总成
        self.assertTrue(any('没有这张图' in t for _, _, t in self.issues))
        self.assertEqual(base['kids'][0]['H'], 10)

    def test_loop_does_not_stop_the_batch(self):
        mk = lambda no, sub: dict(type='assembly', no=no, name_zh=no, weld=False, bom=[dict(item='1', no=sub, qty=1, kind='make')])
        ps = [dict(file=x, page=0, key=x, same=[]) for x in 'abc']
        docs, lists = A.collect(ps, [mk('TOP111', 'AAA222'), mk('AAA222', 'BBB333'), mk('BBB333', 'AAA222')], [None]*3)
        root = A.tree('P', 'n', docs, lists, lambda *a: self.issues.append(a))
        self.assertTrue(root['kids'])
        self.assertTrue(any('互相引用' in t for _, t, _ in self.issues))


class SelfCheck(unittest.TestCase):
    def test_model_is_told_its_own_contradiction_once(self):
        good = dict(type='part', no='P1', kind='plate', t=10, family='steel', mass_kg=0.46, outline=rect(100, 60), holes=[[20, 20, 11]])
        wrong = dict(good, outline=rect(100, 90))
        calls = []

        def ask(raw, page, store, tag, prefer, extra='', imgs=None):
            calls.append((tag, prefer, extra))
            return copy.deepcopy(good)
        old, R.ask = R.ask, ask
        self.addCleanup(setattr, R, 'ask', old)
        v = R._judge(None, {}, wrong, None, None)
        self.assertTrue(v['ok'], v)
        self.assertIn('标题栏写 0.46 kg', calls[0][2])
        self.assertEqual([c[0] for c in calls], ['first', 'second'])

    def test_same_shape_twice_with_wrong_title_weight_needs_no_third_read(self):
        j = dict(type='part', no='P1', kind='plate', t=45, family='steel', mass_kg=8.98, outline=rect(600, 300), holes=[])
        calls = []

        def ask(raw, page, store, tag, prefer, extra='', imgs=None):
            calls.append(tag)
            return copy.deepcopy(j)
        old, R.ask = R.ask, ask
        self.addCleanup(setattr, R, 'ask', old)
        v = R._judge(None, {}, copy.deepcopy(j), None, None)
        self.assertFalse(v['ok'])
        self.assertIn('重量标错', v['why'][0])
        self.assertNotIn('third', calls)


class Busy(unittest.TestCase):
    """平台忙时补读；一直不行只锁那一件"""
    def run_with(self, fail):
        good = dict(type='part', kind='plate', t=10, family='steel', mass_kg=0, outline=rect(100, 60), holes=[], bom=[])
        seen = {}

        def ask(raw, page, store, tag, prefer, extra='', imgs=None):
            k = (page['file'], tag)
            seen[k] = seen.get(k, 0)+1
            if fail(page['file'], tag, seen[k]):
                raise RuntimeError('HTTP 502 busy')
            return dict(copy.deepcopy(good), no=page['file'])
        ps = [dict(file=f, page=0, key=f, same=[]) for f in ('A1000', 'B2000')]
        for name, new in dict(ask=ask, pages=lambda raw: copy.deepcopy(ps), images=lambda *a: ([], ''), WAITS=(0, 0, 0)).items():
            self.addCleanup(setattr, R, name, getattr(R, name))
            setattr(R, name, new)
        self.addCleanup(setattr, R.source, 'files', R.source.files)
        R.source.files = lambda raw: []
        with tempfile.TemporaryDirectory() as d:
            return R.run(Path(d), Path(d)/'ai')

    def test_short_outage_is_made_up(self):
        _, reads, parts = self.run_with(lambda f, tag, n: n == 1)
        self.assertTrue(all(p['ok'] for p in parts))

    def test_dead_reviewer_locks_only_that_part(self):
        _, reads, parts = self.run_with(lambda f, tag, n: f == 'A1000' and tag != 'first')
        self.assertFalse(parts[0]['ok'])
        self.assertIn('复核没有完成', parts[0]['why'][0])
        self.assertTrue(parts[1]['ok'])

    def test_page_that_never_reads_pauses_with_a_clear_reason(self):
        with self.assertRaises(R.Paused) as e:
            self.run_with(lambda f, tag, n: f == 'B2000' and tag == 'first')
        self.assertIn('重查', str(e.exception))


class InkCheck(unittest.TestCase):
    """形状叠回原图线条：两个模型犯一样的错也要拦住"""
    def setUp(self):
        import fitz
        import ai_lines
        import ai_pose
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.good = dict(type='part', no='P1', kind='plate', t=10, family='steel', mass_kg=1.79, outline=rect(230, 100)[:3]+[dict(x=60, y=100), dict(x=0, y=70)], holes=[[40, 30, 18], [180, 60, 26]],
                         slots=[dict(x=110, y=50, len=50, w=16, ang=0)])
        s = R.shape(self.good)
        self.good['mass_kg'] = round(s['kg'], 2)
        d = fitz.open()
        pg = d.new_page(width=1190, height=842)
        k = 0.5*ai_pose.INCH
        for _, p, _ in ai_lines.curves(s['flat']):
            pg.draw_polyline([(300+x*k, 500-y*k) for x, y in p], color=(0, 0, 0), width=.8)
        pg.insert_text((900, 780), 'QX-1  1:2')
        d.save(self.dir.name+'/a.pdf')
        self.page = dict(file='a.pdf', page=0, key='k')
        self.sheet = ai_lines.of_page(Path(self.dir.name), self.page)
        self.L = ai_lines

    def test_right_shape_matches_and_wrong_hole_is_named(self):
        r = self.L.of_shape(self.sheet, R.shape(self.good))
        self.assertEqual((r['state'], r['scale']), ('yes', .5))
        r = self.L.of_shape(self.sheet, R.shape(dict(self.good, holes=[[40, 30, 18], [180, 45, 26]])))
        self.assertEqual(r['state'], 'no')
        self.assertIn('Ø26', r['why'][0])
        self.assertEqual(len(r['why']), 1)
        r = self.L.of_shape(self.sheet, R.shape(dict(self.good, slots=[dict(x=110, y=51.5, len=50, w=16, ang=0)])))
        self.assertEqual(r['state'], 'no')                  # 长孔只偏 1.5 mm 也要指出来，并说出往哪挪
        self.assertRegex(r['why'][0], r'Y -1\.[0-9]')
        self.assertEqual(self.L.of_shape(self.sheet, R.shape(dict(self.good, outline=rect(300, 80), holes=[], slots=[])))['state'], 'unknown')

    def judge(self, first, later):
        seq = iter(later)
        calls = []

        def ask(raw, page, store, tag, prefer, extra='', imgs=None):
            calls.append((tag, extra))
            return copy.deepcopy(next(seq))
        old, R.ask = R.ask, ask
        self.addCleanup(setattr, R, 'ask', old)
        return R._judge(Path(self.dir.name), self.page, copy.deepcopy(first), None, None), calls

    def test_two_models_with_the_same_mistake_do_not_pass(self):
        bad = dict(self.good, holes=[[40, 30, 18], [180, 45, 26]])
        v, calls = self.judge(bad, [bad]*4)
        self.assertFalse(v['ok'])
        self.assertIn('原图上没有线', calls[0][1])           # 先告诉它哪个孔对不上，让它自己改
        self.assertIn('对不上', ' '.join(v['why']))

    def test_read_that_fits_the_lines_beats_one_that_does_not(self):
        bad = dict(self.good, holes=[[40, 30, 18], [180, 45, 26]])
        v, calls = self.judge(bad, [bad, self.good])
        self.assertTrue(v['ok'], v['why'])
        self.assertEqual(v['read']['holes'], self.good['holes'])
        self.assertNotIn('third', [c[0] for c in calls])


if __name__ == '__main__':
    unittest.main()
