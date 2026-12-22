"""合成图。批次规则须独立核对几何、材料用量及命名。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import ezdxf
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipe'))
import cut_output
import recheck
import shop_cut
import site_rules
from cut_scale import new_cut_drawing


class WorkshopCut(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root/'out/prod/sample/panel.dxf'
        self.file.parent.mkdir(parents=True)
        self.source = self.root/'points.json'
        self.source.write_text(json.dumps(dict(stem='panel',entities=[
            ['L',0,0,100,0],['L',100,0,100,50],['L',100,50,0,50],['L',0,50,0,0],
            ['C',15,20,4.1]])))
        self.job = dict(source=self.source.name,basis='样板',size=[100,50],holes=1,
                        bends=[[[60,0],[60,50]]])
        self.name = dict(qty=1,basis='工序单',name='冲孔 - 样板.DXF',route='PUNCH')
        d = new_cut_drawing()
        m = d.modelspace()
        pts = [(0,0),(100,0),(100,50),(0,50),(0,0)]
        for a,b in zip(pts,pts[1:]):
            m.add_line(a,b)
        m.add_circle((15,20),4.1)
        cut_output.save_cut(d,self.root/'ref.dxf',[100,50])
        self.signed = dict(qty=1,geometry=recheck.profile_digest(self.root/'ref.dxf'))
        self.spec = dict(shop_cuts={'panel':self.job}, rules={self.source.name:cut_output.digest(self.source)},
                         cut_names={'panel':self.name},cut_profiles={'panel':self.signed})
        self.process = dict(shop_cut_diameters={'part':dict(nominal=8,cut=8.2,count=1)})
        p = patch.object(shop_cut,'CFG',self.root)
        p.start()
        self.addCleanup(p.stop)

    def render(self):
        return shop_cut.render(self.spec,'panel',self.file,1,self.process,'part')

    def test_modelspace_and_bends(self):
        self.assertEqual(self.render(),[100,50])
        self.assertEqual(len(cut_output.bend_lines(self.file)),1)
        self.assertEqual(len(ezdxf.readfile(self.file).modelspace()),5)
        self.assertNotEqual(str(self.file),shop_cut.formed(self.file))
        self.assertEqual(shop_cut.plan({},'panel',1),{})

    def test_shift_rejected_even_with_same_count_and_size(self):
        data = json.loads(self.source.read_bytes())
        data['entities'][-1][1] += 1
        self.source.write_text(json.dumps(data))
        with self.assertRaises(site_rules.ReviewRequired):
            self.render()
        self.spec['rules'][self.source.name] = cut_output.digest(self.source)
        with self.assertRaises(site_rules.ReviewRequired):
            self.render()

    def test_drill_and_orientation(self):
        g = {'circles':[((1,2),4),((8,5),3)]}
        drill = self.process['shop_cut_diameters']['part']
        self.assertEqual(shop_cut.drill_cut(g,drill)['circles'],[((1,2),4.1),((8,5),3)])
        self.assertEqual(g['circles'][0][1],4)
        drill['count'] = 2
        with self.assertRaises(site_rules.ReviewRequired):
            shop_cut.drill_cut(g,drill)
        with self.assertRaises(site_rules.ReviewRequired):
            self.render()
        drill['count'] = 1
        self.process['cut_size'] = {'part':[50,100]}
        with self.assertRaises(site_rules.ReviewRequired):
            self.render()

    def test_merged_pieces_cover_all_positions_exactly_once(self):
        self.spec['shop_cuts'] = {'a_1':dict(self.job,pieces=[1,3]),'a_2':dict(self.job,pieces=[2])}
        self.spec['cut_profiles'] = {'a_1':dict(qty=2),'a_2':dict(qty=1)}
        self.spec['cut_names'] = {'a_1':dict(self.name,qty=2),'a_2':self.name}
        self.assertEqual(len(shop_cut.plan(self.spec,'a',1)),2)
        with self.assertRaises(site_rules.ReviewRequired):
            shop_cut.plan(self.spec,'a',2)
        for bad in ([1,2],[1,4]):
            self.spec['shop_cuts']['a_1']['pieces'] = bad
            with self.assertRaises(site_rules.ReviewRequired):
                shop_cut.plan(self.spec,'a',1)

    def test_route_name_and_pending(self):
        self.assertEqual(site_rules.cut_name({},'panel','plain.dxf',2),'plain.dxf')
        f = dict(f='panel',cut=True,qty=1,cutName=self.name['name'])
        book = dict(tree=dict(rt=['PUNCH'],prod=dict(files=[f])))
        with patch.object(site_rules,'verify',return_value=self.spec):
            site_rules.verify_book('sample',self.root,book)
            book['tree']['rt'] = ['LASER']
            with self.assertRaises(site_rules.ReviewRequired):
                site_rules.verify_book('sample',self.root,book)
            book['tree']['rt'] = ['PUNCH']
            self.spec['pending_cuts'] = {'panel':'待核'}
            with self.assertRaises(site_rules.ReviewRequired):
                site_rules.verify_book('sample',self.root,book)
        self.name['name'] = '../old.dxf'
        with self.assertRaises(site_rules.ReviewRequired):
            site_rules.cut_name(self.spec,'panel','plain.dxf',1)


class StoppedRows(unittest.TestCase):
    def test_opposite_bends_measure_along_real_faces(self):
        import proddraw
        a, b, u = (20.,10.), (47.,54.), (0.6,0.8)
        self.assertAlmostEqual(proddraw.bend_endpoint(a,b,u)[0],50.84)
        self.assertAlmostEqual(proddraw.bend_endpoint(b,a,u)[1],12.88)
        self.assertEqual(proddraw.bend_endpoint(a,b,None),b)

    def test_two_sided_relief_has_an_unbroken_dimension_column(self):
        import proddraw
        xs,ys = list(range(0,91,15)),list(range(0,81,10))
        pts = [(x,y) for y in ys for x in (xs[1:-1] if y in (20,30) else xs)]
        self.assertEqual(proddraw.short_rows(pts,xs,ys),[2,3])
        self.assertIsNone(proddraw.short_rows(pts[1:],xs,ys))
        self.assertIsNone(proddraw.short_rows(pts+[(0,20)],xs,ys))
        self.assertIsNone(proddraw.short_rows(pts+[(15,30)],xs,ys))
