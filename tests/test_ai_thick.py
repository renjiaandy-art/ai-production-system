import tempfile
import unittest
from pathlib import Path

import test_ai_asm as T
from test_ai_asm import M, P, bench, paper, part, plate
import ai_thick as K


class Thick(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def run_(self, t, scale=1.0, wide=60):
        """客户图上立板厚 8。读成 t，看量出来是什么"""
        parts, ids, ans = bench()
        items, _ = P.solve(parts, ids, ans['place'])
        ans['dims'] = []
        f = Path(self.dir.name)/'a.pdf'
        sheet = paper(items, str(f), scale)
        ans['scale'] = scale
        parts['2'] = part(plate(wide, 40, t, [(45, 20, 9)]), 2)
        g = M.check(parts, ids, ans, [sheet])
        return K.measure(Path(self.dir.name), [dict(file='a.pdf', page=0)], [sheet], g, {'1': 10.0, '2': float(t)})

    def test_right_thickness_is_confirmed(self):
        m = self.run_(8)
        self.assertEqual(m['1']['t'][0], 'yes')
        self.assertEqual(m['2']['t'][0], 'yes')
        self.assertAlmostEqual(m['2']['t'][1], 8, delta=.3)
        self.assertEqual((m['1']['a'][0], m['1']['b'][0]), ('yes', 'yes'))

    def test_wrong_guess_is_measured(self):
        m = self.run_(12)
        self.assertEqual(m['2']['t'][0], 'no')
        self.assertAlmostEqual(m['2']['t'][1], 8, delta=.4)

    def test_two_lines_run_together_says_nothing(self):
        self.assertEqual(self.run_(8, 0.1)['2']['t'][0], 'unknown')         # 1:10 时 8 mm 只有 0.8 mm 宽，和线宽差不多

    def test_verdict(self):
        self.assertEqual(K.verdict([19.8, 20.6, 17], 20)[0], 'yes')
        self.assertEqual(K.verdict([15.2, 15.2], 18)[0], 'no')
        self.assertEqual(K.verdict([15.2, 23.3], 18)[0], 'unknown')
        self.assertEqual(K.verdict([], 18)[0], 'unknown')

    def test_only_the_missing_label_is_forgiven(self):
        y, n = ('yes', 20.1, 2), ('no', 15.2, 2)
        good = dict(t=y, a=y, b=y, face=.99)
        v = dict(ok=False, same=True, guess=['t'], read={})
        self.assertTrue(K.proven(v, good))
        self.assertFalse(K.proven(v, dict(good, t=n)))
        self.assertFalse(K.proven(dict(v, guess=['t', 'holes']), good))              # 孔也是假设的，不放
        self.assertFalse(K.proven(dict(v, guess=['t', 'outline']), dict(good, face=0)))   # 板面看不见，外形没法核
        self.assertFalse(K.proven(dict(v, same=False), good))
        back = dict(ok=False, backed=True, guess=[], read={})
        self.assertTrue(K.proven(back, good))
        self.assertFalse(K.proven(dict(back, read=dict(holes=[[1, 1, 9]])), good))
        self.assertFalse(K.proven(back, dict(good, a=n)))
        self.assertFalse(K.proven(dict(ok=False, guess=[], read={}), good))          # 重量不符这类，线条救不了


del T
if __name__ == '__main__':
    unittest.main()
