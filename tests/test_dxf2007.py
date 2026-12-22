"""CAD 交付格式回归，不读写项目目录。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipe'))
from dxf2007 import copy_dxf, normalize_output, fingerprint


class DrawingFormatTest(unittest.TestCase):
    def test_source_and_geometry(self):
        with TemporaryDirectory() as folder:
            src = Path(folder) / 'source.DXF'
            out = Path(folder) / 'output.dxf'
            doc = ezdxf.new('R2010', setup=True, units=4)
            m = doc.modelspace()
            m.add_circle((160, 75), 11)
            m.add_text('下料 Ø22')
            m.add_lwpolyline([(0, 0), (1872, 0), (1872, 150), (0, 150)], close=True)
            doc.saveas(src)
            original = src.read_bytes()
            copy_dxf(src, out)
            self.assertEqual(src.read_bytes(), original)
            check = ezdxf.readfile(out)
            self.assertEqual(check.dxfversion, 'AC1021')
            self.assertEqual(fingerprint(check), fingerprint(ezdxf.readfile(src)))
            old = out.read_bytes()
            normalize_output(out)
            self.assertEqual(out.read_bytes(), old)

    def test_simple_dash_from_old_dxf(self):
        with TemporaryDirectory() as folder:
            src = Path(folder) / 'dashed.dxf'
            doc = ezdxf.new('R2000', units=4)
            line = doc.linetypes.add('TEST_DASH', pattern=[5.0, 4.0, -1.0])
            tags = line.pattern_tags.tags
            tags[:] = [tag for tag in tags if tag.code != 74]
            doc.modelspace().add_line((0, 0), (100, 0), dxfattribs={'linetype': 'TEST_DASH'})
            doc.saveas(src)
            normalize_output(src)
            tags = ezdxf.readfile(src).linetypes.get('TEST_DASH').pattern_tags.tags
            self.assertEqual([t.value for t in tags if t.code == 49], [4, -1])
            for i, tag in enumerate(tags):
                if tag.code == 49:
                    self.assertEqual((tags[i+1].code, tags[i+1].value), (74, 0))
