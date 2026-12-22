"""用合成零件检查制图模型、打印视图和独立出包复核。"""
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import finish_drawing
import fullscale
import proddraw
import recheck
from cut_scale import new_metric_sheet


class DrawingViews(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)/'sample_图.dxf'

    def test_view_transform_includes_holes_dimensions_and_title(self):
        sh = proddraw.Sheet()
        sh.line((40,150),(140,150))
        for k,x in [(2,200),(20,300)]:
            pos = len(sh.m)
            sh.circle((x,150), 2)
            sh.circle((x+12,150), 2)
            sh.dim((x,150),(x+12,150),(x,160),text=str(k*12))
            sh.text('M 1:%d'%k,x,180)
            sh.view(pos,k,(x,150))
        sh.frame(dict(name='示例',S=10))
        sh.doc.saveas(self.path)
        fullscale.convert(self.path,10,views=finish_drawing.model_views(sh))
        doc = ezdxf.readfile(self.path)
        self.assertEqual((doc.units,doc.header['$DIMLFAC']),(4,1))
        circles = doc.modelspace().query('CIRCLE')
        self.assertEqual(len(circles),4)
        for i,k in [(0,2),(2,20)]:
            self.assertAlmostEqual(circles[i].dxf.radius,2*k)
            self.assertAlmostEqual(circles[i].dxf.center.distance(circles[i+1].dxf.center),12*k)
        self.assertGreater(circles[2].dxf.center.x,4200)
        self.assertEqual(recheck.dimensions(self.path),(2,[]))
        paper = fullscale.read_sheet(self.path).modelspace()
        self.assertEqual([t.dxf.text for t in paper.query('TEXT')][:2],['M 1:2','M 1:20'])
        for q in paper.query('DIMENSION'):
            self.assertAlmostEqual(q.get_measurement(),12)
        self.assertAlmostEqual(paper.query('CIRCLE')[2].dxf.center.x,300)

    def test_bend_and_its_detail_keep_inner_and_outer_radii(self):
        sh = proddraw.Sheet()
        result = proddraw.bend_view(sh,[220],300,2,[90],3,(35,100,175,208))
        self.assertNotEqual(result['S'],10)
        sh.frame(dict(name='示例',S=10))
        sh.save(str(self.path).removesuffix('_图.dxf'))
        model = ezdxf.readfile(self.path).modelspace()
        self.assertEqual(sorted(round(e.dxf.radius,6) for e in model.query('ARC[layer=="OUT"]')),
                         [3,3,5,5])
        self.assertEqual(recheck.dimensions(self.path),(3,[]))
        self.assertEqual(sorted(round(q.get_measurement(),6) for q in model.query('DIMENSION')
                                if q.dimtype==0),sorted(round(x,6) for x in result['outer']))

    def test_dense_grid_uses_same_precision_for_whole_axis(self):
        from unittest.mock import patch
        from shapely.geometry import box
        coord = [(10.06 + i*27.7, 10 + j*20, 2) for j in range(10) for i in range(11)]
        flat = dict(poly=box(0,0,300,210),circles=coord,bends=[])
        with patch('asm3d.read_flat',return_value=flat):
            circles = proddraw.prep_plate('example.dxf',{})[1]
        self.assertEqual(len(circles),len(coord))
        xs = sorted({x for x,y,r in circles})
        self.assertEqual({round(b-a,6) for a,b in zip(xs,xs[1:])},{27.7})
        self.assertEqual({y for x,y,r in circles},{10+20*j for j in range(10)})

    def test_profile_breaks_on_paper_only(self):
        base = str(self.path)[:-len('_图.dxf')]
        proddraw.profile_drawing(base,dict(kind='tube',od=30,wall=3,L=1840,name='管材',qty=1))
        doc = ezdxf.readfile(self.path)
        dims = [abs(q.get_measurement()) for q in doc.modelspace().query('DIMENSION')]
        self.assertIn(1840, [round(x,6) for x in dims])
        self.assertIn(30, [round(x,6) for x in dims])
        self.assertTrue(Path(base+'.pdf').is_file())
        self.assertEqual(recheck.dimensions(self.path),(len(dims),[]))

    def check_pitch(self, text, centers, span=120):
        d = new_metric_sheet()
        m = d.modelspace()
        for x in centers:
            m.add_circle((x,0),1)
        m.add_linear_dim(base=(0,10), p1=(0,0),p2=(span,0),text=text).render()
        d.saveas(self.path)
        return recheck.dimensions(self.path)

    def test_actual_pitch_not_just_product(self):
        centers = [0,30,60,90,120]
        self.assertEqual(self.check_pitch('4 × 30 = 120',centers),(1,[]))
        for text,pts in [('3×40=120',centers),('4×30=121',centers),
                         ('4×30=120',[0,30,59.9,90,120]),('4×30=120',centers[1:]),
                         ('4×30=120',[]),('4×30=120',[0,30,60,60,90,120])]:
            self.assertTrue(self.check_pitch(text,pts)[1])
        self.assertTrue(self.check_pitch('4×30=120',centers,121)[1])

    def test_missing_corner_is_not_a_staggered_row(self):
        d = new_metric_sheet()
        m = d.modelspace()
        for pt in ((0,0),(10,0),(20,0),(0,8),(10,8)):
            m.add_circle(pt,1)
        m.add_linear_dim(base=(0,14),p1=(0,8),p2=(20,8),text='2×10=20').render()
        m.add_linear_dim(base=(25,0),p1=(20,0),p2=(20,8),angle=90,text='1×8=8').render()
        d.saveas(self.path)
        self.assertEqual(len(recheck.dimensions(self.path)[1]),2)
        m.add_circle((20,8),1)
        d.saveas(self.path)
        self.assertEqual(recheck.dimensions(self.path),(2,[]))

    def test_staggered_holes_check_both_directions(self):
        d = new_metric_sheet()
        m = d.modelspace()
        for y,xs in [(0,[0,10,20]),(8,[5,15]),(16,[0,10,20])]:
            for x in xs:
                m.add_circle((x,y),1)
        m.add_linear_dim(base=(0,25),p1=(0,16),p2=(20,16),text='2×10=20').render()
        m.add_linear_dim(base=(25,0),p1=(20,0),p2=(20,16),angle=90,text='2×8=16').render()
        d.saveas(self.path)
        self.assertEqual(recheck.dimensions(self.path),(2,[]))
        m.query('CIRCLE')[4].translate(.5,0,0)
        d.saveas(self.path)
        self.assertTrue(recheck.dimensions(self.path)[1])


if __name__=='__main__':
    unittest.main()
