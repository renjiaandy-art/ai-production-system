import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import asm_check as A


class Verdict(unittest.TestCase):
    """总装位置没核过、核完又改了三维、有件摆偏，都不能上线"""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d/'mesh.bin').write_bytes(b'abc')
        (self.d/'inst.json').write_text('{"inst": []}')

    def save(self, **top):
        top = dict(dict(ok=8, miss=[], bad=[]), **top)
        (self.d/'asm-check.json').write_text(json.dumps(dict(signature=A.signature(self.d), tops={'1': top})))

    def test_not_checked_or_outdated(self):
        self.assertTrue(any('还没有' in x for x in A.verdict(self.d)))
        self.save()
        self.assertEqual(A.verdict(self.d), [])
        (self.d/'inst.json').write_text('{"inst": [1]}')
        self.assertTrue(any('改过' in x for x in A.verdict(self.d)))

    def test_shifted_part_blocks_until_reason_given(self):
        self.save(bad=[dict(k='1.9~0', n='吊耳', move=[dict(view='前视', now=.4, best=1, xyz=[-6, 0, -18])])])
        self.assertTrue(any('1.9~0' in x and 'Z-18' in x for x in A.verdict(self.d)))
        (self.d/'asm-ok.json').write_text(json.dumps({'1.9~0': '  '}))
        self.assertEqual(len(A.verdict(self.d)), 1)
        (self.d/'asm-ok.json').write_text(json.dumps({'1.9~0': '剖面 V 没画这件，侧视图已核对'}))
        self.assertEqual(A.verdict(self.d), [])

    def test_mostly_unmatched_needs_a_human(self):
        self.save(ok=2, miss=['1.1~0', '1.2~0', '1.3~0'])
        self.assertTrue(any('人工' in x for x in A.verdict(self.d)))
        (self.d/'asm-ok.json').write_text(json.dumps({'总成 1': '原图是断裂画法，逐件量过定位尺寸'}))
        self.assertEqual(A.verdict(self.d), [])

    def hang(self, name, ways):
        import struct
        tri = [(0, 0, 0), (4, 0, 0), (0, 0, 4), (4, 0, 4), (0, 10, 0)]                      # 下边四点、上边一点：重心偏下
        raw, parts, inst = b"", {}, []
        for i, w in enumerate(ways):
            parts["1.7~%d" % i] = [len(raw)//4, len(tri)]
            raw += b"".join(struct.pack("<3f", x, y*w, z) for x, y, z in tri)
            inst.append(["1.7~%d" % i, "1.7", 0, [0]*3, None])
        (self.d/"mesh.bin").write_bytes(raw)
        (self.d/"mesh.json").write_text(json.dumps(dict(parts=parts)))
        (self.d/"inst.json").write_text(json.dumps(dict(inst=inst)))
        (self.d/"book.json").write_text(json.dumps(dict(tree=dict(p="0", n="门", kids=[dict(p="1.7", n=name)]))))
        self.save()
        return A.verdict(self.d)

    def test_hook_turned_upside_down_on_the_other_side(self):
        self.assertTrue(any("1.7" in x and "装反" in x for x in self.hang("压条槽板", (1, 1, -1))))
        (self.d/"asm-ok.json").write_text(json.dumps({"1.7": "原图 C-C 上下两块相对安装"}))
        self.assertEqual(A.verdict(self.d), [])
        (self.d/"asm-ok.json").unlink()
        self.assertEqual(self.hang("压条槽板", (1, 1)), [])
        self.assertEqual(self.hang("法兰角钢", (1, -1)), [])                                # 上下法兰本来就一正一反


if __name__ == '__main__':
    unittest.main()
