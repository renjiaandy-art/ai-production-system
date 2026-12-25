"""带孔异形板的独立临时样件，不依赖工厂资料。"""
from pathlib import Path
import json
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import cut_output as co
import hole_marks
import site_rules
from cut_scale import new_cut_drawing


class Plate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.cfg = self.base/'projects/_cfg'
        (self.cfg/'approved').mkdir(parents=True)
        p = patch.object(site_rules, 'CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.file = self.base/'B.dxf'
        self.xy = [[20, 25], [60, 45]]
        self.row = dict(part='3', qty=1, face='生产图钻孔面', source='B.pdf',
                        outline=[['LINE',0,0,80,0], ['LINE',80,0,80,50],
                                 ['LINE',70,60,80,50], ['LINE',0,60,70,60], ['LINE',0,0,0,60]],
                        holes=[[12,10,8], [50,30,12]], centers=self.xy)
        self.register()
        d = new_cut_drawing()
        for _,x,y,u,v in self.row['outline']:
            d.modelspace().add_line((x,y),(u,v))
        for x,y,diam in self.row['holes']:
            d.modelspace().add_circle((x,y),diam/2)
        co.save_cut(d, self.file, [80,60], marks=self.xy, project='P')
        self.doc = ezdxf.readfile(self.file)
        self.ms = self.doc.modelspace()
        self.lines = [e for e in self.ms if e.dxf.layer==hole_marks.LAYER]
        self.hole = self.ms.query('CIRCLE').first

    def register(self, enabled=True):
        options = dict(requires_manifest=True)
        row = dict(code='P', options=options, approved={}, parts={}, rules={},
                   marked_plates={'B':self.row} if enabled else {})
        f = self.cfg/'approved/P.json'
        f.write_text(json.dumps(row))
        (self.cfg/'site.json').write_text(json.dumps(dict(projects={'P':options})))
        (self.cfg.parent/'site-requirements.json').write_text(json.dumps({'P':co.digest(f)}))

    def run_check(self):
        self.doc.saveas(self.file)
        return co.inspect_cut(self.file,[80,60],marks=self.xy,project='P')

    def blocked(self):
        with self.assertRaisesRegex(ValueError,'孔标|异形板|轻划'):
            self.run_check()

    def test_valid(self):
        self.assertEqual(self.run_check(),(80,60))
        self.assertEqual([e.dxf.start.distance(e.dxf.end) for e in self.lines], [6]*4)

    def test_missing_cross(self):
        for e in self.lines[:2]:
            self.ms.delete_entity(e)
        self.blocked()

    def test_offset_half_mm(self):
        for e in self.lines[:2]:
            e.translate(.5,0,0)
        self.blocked()

    def test_extra_hole(self):
        self.ms.add_circle((70,30),2)
        self.blocked()

    def test_diameter(self):
        self.hole.dxf.radius += .1
        self.blocked()

    def test_cross_on_cut_layer(self):
        for e in self.lines[:2]:
            e.dxf.layer = '0'
            e.dxf.color = 7
        self.blocked()

    def test_unregistered(self):
        self.register(False)
        self.blocked()

    def test_incomplete_entry(self):
        for name in ['centers','holes','outline']:
            with self.subTest(name=name):
                data=self.row.pop(name)
                self.register()
                self.blocked()
                self.row[name]=data

    def test_missing_hole(self):
        self.ms.delete_entity(self.hole)
        self.blocked()

    def test_extra_cross(self):
        for a,b in hole_marks.lines([(40,15)]):
            self.ms.add_line(a,b,dxfattribs={'layer':hole_marks.LAYER,'color':1})
        self.blocked()

    def test_shift_hole(self):
        self.hole.translate(0,.5,0)
        self.blocked()

    def test_swap_outline_same_bounds(self):
        for e in self.ms.query('LINE'):
            for k in ('start','end'):
                if tuple(e.dxf.get(k))[:2]==(70,60):
                    setattr(e.dxf,k,(69,60))
        self.blocked()

    def test_no_marks_in_file_and_book(self):
        for e in self.lines:
            self.ms.delete_entity(e)
        self.doc.saveas(self.file)
        with self.assertRaises(ValueError):
            co.inspect_cut(self.file,[80,60],project='P')

    def test_wrong_project(self):
        with self.assertRaises(ValueError):
            co.inspect_cut(self.file,[80,60],marks=self.xy,project='Q')

    def test_does_not_replace_strip(self):
        with patch.object(hole_marks,'required',return_value={'centers':self.xy}):
            self.blocked()

    def test_missing_node(self):
        with self.assertRaises(ValueError):
            site_rules.verify_book('P',self.base,{'code':'P','tree':{}})

    def test_config_integrity(self):
        f=self.cfg/'approved/P.json'
        f.write_text(f.read_text()+' ')
        with self.assertRaises(site_rules.ReviewRequired):
            self.run_check()
