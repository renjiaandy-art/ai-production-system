"""Colour is a drawing convention. It must never be applied to a cutting file."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipe'))
import ezdxf
from proddraw import Sheet
import drawing_colors as dc
import finish_drawing
import asm_draw


class DrawingInk(unittest.TestCase):
    def test_cut_untouched(self):
        d = ezdxf.new('R2007')
        d.layers.add('CUT')
        d.modelspace().add_circle((0,0), 13, dxfattribs={'layer':'CUT'})
        with self.assertRaises(ValueError):
            dc.apply(d)
        self.assertIsNone(d.layers.get('CUT').rgb)
        self.assertEqual(len(d.modelspace()), 1)

    def test_semantics_and_bylayer(self):
        s = Sheet('A3')
        self.assertTrue(s.balloon((180, 155), 8))
        s.line((10, 20), (50, 20), 'BEND')
        s.line((10, 25), (50, 25), 'HIDDEN')
        dim = s.m.add_linear_dim(base=(0,70), p1=(20,30), p2=(60,30),
                                   dimstyle='SX', dxfattribs={'layer':'DIM'})
        dim.render()
        finish_drawing.ink(s)
        dc.apply(s.doc)
        self.assertEqual(len(s.m.query('HATCH[layer=="BALLOON_BG"]')),1)
        text, = s.m.query('TEXT[layer=="BALLOON"]')
        self.assertEqual(text.dxf.style,'BALLOON_BOLD')
        for name,val in [('BALLOON','C2410C'),('DIM','0B4FB3'),('BALLOON_BG','FFF1E6'),
                         ('BEND','BE185D'),('INSPECT','0F7A3D'),('SYMBOL','7A1FA2'),
                         ('CENTER','C81E1E'),('HIDDEN','6B7280'),('FRAME','111111')]:
            self.assertEqual(tuple(s.doc.layers.get(name).rgb), tuple(bytes.fromhex(val)))
        for e in s.m:
            self.assertIsNone(e.rgb)
            self.assertEqual(e.dxf.color,256)
        self.assertEqual(dim.dimension.get_measurement(),40)
        self.assertEqual(dim.dimension.override().get('dimlfac',1),1)
        self.assertFalse(s.doc.audit().errors)

    def test_weld(self):
        s = Sheet('A3')
        asm_draw.weld_sym(s,(130,145),'a6')
        finish_drawing.ink(s)
        self.assertTrue(len(s.m.query('TEXT[layer=="SYMBOL"]')))
