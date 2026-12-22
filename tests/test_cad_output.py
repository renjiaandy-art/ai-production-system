"""只用临时合成件复现标注、真实几何和导出包三条不同的失真路径。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import tempfile
import hashlib
import json
import shutil
import sys
import unittest
from unittest.mock import patch
import zipfile

import ezdxf
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))
import cut_output as co
from cut_scale import new_cut_drawing
import fullscale
import drawing
import proddraw
import sx_dxf
import sx_split
import export_all


class DrawingGuard(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.root = self.top/'projects/TRIAL'
        self.src = self.root/'out/prod/TRIAL/A.dxf'
        self.copy = self.root/'out/dxf/a.DXF'
        self.live = self.root/'mes/web/d/TRIAL'
        for p in (self.src.parent,self.copy.parent,self.live):
            p.mkdir(parents=True)
        self.d = new_cut_drawing()
        self.m = self.d.modelspace()
        self.m.add_lwpolyline([(0,0),(200,0),(200,100),(0,100)],close=True)
        self.m.add_circle((20,30),5.1)
        self.m.add_circle((180,30),5.1)

    def test_new_dimension_in_each_template(self):
        for doc in [proddraw.Sheet().doc,drawing.new_doc(),new_cut_drawing()]:
            doc.saveas(self.src)
            d = ezdxf.readfile(self.src)
            self.assertEqual((d.units,d.modelspace().block_record.dxf.units),(4,4))
            self.assertTrue(all(ds.dxf.dimlfac==1 and ds.dxf.dimalt==0 for ds in d.dimstyles))
            style = d.header['$DIMSTYLE']
            dim = d.modelspace().add_linear_dim(base=(0,-10),p1=(0,0),p2=(200,0),dimstyle=style)
            dim.render()
            self.assertEqual(dim.dimension.get_measurement(),200)
            labels = [e.text for e in dim.dimension.get_geometry_block() if e.dxftype()=='MTEXT']
            self.assertEqual(labels,['200'])

    def test_sheet_transform_is_guarded_and_idempotent(self):
        sh = proddraw.Sheet()
        sh.line((80,76),(82,76),'OUT')
        sh.frame(dict(name='测试',S=100))
        f = self.src.with_name('A_图.dxf')
        sh.doc.saveas(f)
        with self.assertRaises(ValueError):
            fullscale.convert(f)
        with self.assertRaises(ValueError):
            fullscale.convert(f,S=10)
        fullscale.convert(f,S=100)
        first = co.digest(f)
        fullscale.convert(f,S=100)
        self.assertEqual(first,co.digest(f))
        def length(doc):
            e = doc.modelspace().query('LINE[layer=="OUT"]')[0]
            return e.dxf.start.distance(e.dxf.end)
        self.assertAlmostEqual(length(ezdxf.readfile(f)),200)
        self.assertAlmostEqual(length(fullscale.read_sheet(f)),2)
        for a,b in [(self.src,None),(f,self.src)]:
            self.d.saveas(self.src)
            old = co.digest(self.src)
            with self.assertRaises(ValueError):
                fullscale.convert(a,S=100,out=b)
            self.assertEqual(old,co.digest(self.src))

    def test_100x_geometry_or_input_units_leave_previous_cut_intact(self):
        co.save_cut(self.d,self.src,[200,100])
        old = self.src.read_bytes()
        for unit in [0,1,6]:
            self.d.units=unit
            with self.assertRaisesRegex(ValueError,'单位'):
                co.save_cut(self.d,self.src,[200,100],external=True)
        self.d.units=4
        for e in self.m:
            e.scale_uniform(100)
        with self.assertRaisesRegex(ValueError,'外形实测'):
            co.save_cut(self.d,self.src,[200,100])
        self.assertEqual(old,self.src.read_bytes())

    def test_cut_no_inserts_or_guides_or_open_paths(self):
        for e in [self.m.add_blockref('REF',(10,10),dxfattribs={'xscale':100}),
                  self.m.add_text('1:1'),self.m.add_line((40,0),(40,100)),
                  self.m.add_circle((20,30),5.1)]:
            # Remove the other test entities by using a new drawing for each subcase.
            d = new_cut_drawing()
            d.modelspace().add_lwpolyline([(0,0),(200,0),(200,100),(0,100)],close=True)
            d.modelspace().add_circle((20,30),5.1)
            d.modelspace().add_entity(e.copy())
            with self.subTest(t=e.dxftype()),self.assertRaises(ValueError):
                co.save_cut(d,self.src,[200,100])

    def test_import_2007_is_not_an_automatic_pass(self):
        self.d.dimstyles.new('old',dxfattribs={'dimlfac':100})
        self.d.saveas(self.src)
        with self.assertRaisesRegex(ValueError,'DIMLFAC'):
            co.inspect_cut(self.src,[200,100])
        co.save_cut(ezdxf.readfile(self.src),self.copy,[200,100],external=True)
        self.assertEqual(co.inspect_cut(self.copy),(200,100))
        m = ezdxf.readfile(self.copy).modelspace()
        self.assertAlmostEqual(m[1].dxf.radius*2,10.2)
        self.assertAlmostEqual(m[1].dxf.center.distance(m[2].dxf.center),160)
        self.assertEqual(ezdxf.readfile(self.src).dimstyles.get('old').dxf.dimlfac,100)

    def test_history_does_not_fit_within_six_percent_or_twenty_mm(self):
        self.assertFalse(sx_dxf.fits(sx_dxf.rect_geo(201,100),200,100))
        self.assertTrue(sx_dxf.fits(sx_dxf.rect_geo(100,200),200,100))

    def test_bends_are_bound_to_the_correct_file(self):
        from asm3d import read_flat
        g = sx_dxf.rect_geo(200,100)
        g['bends']=[((60,0),(60,100))]
        g['circles']=[((20,30),5.1)]
        sx_dxf.write_dxf(g,str(self.src),['1:100'],[200,100])
        self.assertEqual(co.inspect_cut(self.src),(200,100))
        self.assertEqual(read_flat(str(self.src))['bends'],[('v',60)])
        self.assertEqual(len(ezdxf.readfile(self.src).modelspace()),5)
        self.d.saveas(self.src)
        self.assertFalse(co.bend_lines(self.src))

    def test_split_keeps_size_and_holes_and_refuses_seam_through_hole(self):
        flat = dict(poly=box(0,0,2800,600),circles=[(2300,200,5)],bends=[('v',2200)])
        paths = [self.src,self.src.with_name('B.dxf')]
        with self.assertRaises(co.CutError):
            sx_split.split_dxf(flat,[2302],'v',paths)
        sx_split.split_dxf(flat,[1800],'v',paths)
        self.assertEqual([co.inspect_cut(p) for p in paths],[(1800,600),(1000,600)])
        hole=ezdxf.readfile(paths[1]).modelspace().query('CIRCLE')[0]
        self.assertEqual((hole.dxf.center.x,hole.dxf.center.y,hole.dxf.radius),(500,200,5))
        self.assertEqual(len(co.bend_lines(paths[1])),1)

    def test_pack_holds_for_swapped_holes_unlisted_or_missing_cuts(self):
        co.save_cut(self.d,self.src,[200,100])
        shutil.copyfile(self.src,self.copy)
        old = co.digest(self.src)
        row = dict(f='A',cut=True,cutDigest=old,cutName='a.DXF',cutSize=[200,100])
        book=dict(code='TRIAL',tree=dict(prod=dict(files=[row])))
        (self.live/'book.json').write_text(json.dumps(book))
        self.src.with_name('A_图.dxf').write_bytes(b'not a cutting file')
        self.src.with_suffix('.pdf').write_bytes(b'pdf')
        with patch.object(export_all,'RKM',str(self.top)):
            out=export_all.build('TRIAL')
            with zipfile.ZipFile(out) as z:
                dxf=[k for k in z.namelist() if k.lower().endswith('.dxf')]
                # 制图 CAD 只能待在自己的目录，下料目录只能有登记过的切割图。
                self.assertEqual(sorted(dxf),['TRIAL/02_下料图DXF/a.DXF','TRIAL/06_制图CAD/A_图.dxf'])
                self.assertEqual(hashlib.sha256(z.read('TRIAL/02_下料图DXF/a.DXF')).hexdigest(),old)
            previous = co.digest(out)
            extra=self.copy.with_name('old.dxf')
            shutil.copyfile(self.src,extra)
            with self.assertRaises(co.CutError):
                export_all.build('TRIAL')
            extra.unlink()
            self.m[1].dxf.radius=7
            co.save_cut(self.d,self.src,[200,100])
            shutil.copyfile(self.src,self.copy)
            with self.assertRaisesRegex(co.CutError,'重新实测'):
                export_all.build('TRIAL')
            self.assertEqual(previous,co.digest(out))

    def test_erp_does_not_export_labelled_views_or_guess_holes(self):
        self.d.saveas(self.src)
        view=dict(role='flat',outer=[(0,0),(200,0),(200,100),(0,100)],w=200,h=100,
                  holes=[dict(kind='circle',c=(20,30),d=10.2)])
        self.assertEqual(co.export_variant(view,self.copy,self.src,[200,100]),[200,100])
        with self.assertRaises(co.CutError):
            co.export_variant(view,self.copy,self.src,[2,1])
        view['holes'][0]['thread']=12
        with self.assertRaises(co.CutError):
            co.export_variant(view,self.copy,self.src,[200,100])

    def test_drawing_pairs_accept_listed_hole_sheet_and_name_every_missing_one(self):
        from drawing_pair import linked_files
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'out/prod/T';d.mkdir(parents=True)
            for n in ('A.pdf','A_图.dxf','A_孔位.pdf','A_孔位_图.dxf','B.pdf','C.pdf'):(d/n).write_bytes(b'x')
            book=lambda *rows:dict(tree=dict(prod=dict(files=[dict(f=r,cad=True) for r in rows])))
            self.assertEqual(sorted(linked_files(td,'T',book('A','A_孔位'))),['A_图.dxf','A_孔位_图.dxf'])
            with self.assertRaisesRegex(ValueError,'2 张.*B、C'):linked_files(td,'T',book('A','B','C'))
            with self.assertRaisesRegex(ValueError,'重名'):linked_files(td,'T',book('A','A'))

    def test_held_part_never_registers_stale_drawing(self):
        from import_check import link_drawings
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'out/prod/T';d.mkdir(parents=True);b=Path(td)/'mes/web/d/T/book.json';b.parent.mkdir(parents=True)
            for n in ('A.pdf','A_图.dxf','A_展开_图.dxf','B.pdf','B_图.dxf','C.pdf','C_图.dxf'):(d/n).write_bytes(b'x')
            node=lambda f,**k:dict(k,p=f,prod=dict(files=[dict(f=f)]))
            tree=dict(p='',kids=[node('A'),node('B',blockCut=True),dict(p='C',prod=dict(files=[dict(f='C',cad=False,developed=False)]))])
            b.write_text(json.dumps(dict(code='T',tree=tree)))
            link_drawings(td,'T')
            files=[k['prod']['files'][0] for k in json.loads(b.read_text())['tree']['kids']]
            self.assertEqual([f.get('cad') for f in files],[True,None,False])

    def test_held_part_needs_registered_fingerprint(self):
        from drawing_pair import linked_files
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'out/prod/T';d.mkdir(parents=True)
            for n in ('A.pdf','A_图.dxf'):(d/n).write_bytes(b'x')
            row=dict(f='A',cad=True);book=dict(tree=dict(blockCut=True,prod=dict(files=[row])))
            with self.assertRaisesRegex(ValueError,'指纹'):linked_files(td,'T',book)
            row['cadDigest']=co.digest(d/'A_图.dxf')
            for n in ('A_展开_图.dxf','A_孔位_图.dxf'):(d/n).write_bytes(b'old')
            self.assertEqual(list(linked_files(td,'T',book)),['A_图.dxf'])

    def test_no_unlinked_or_held_cut_upload(self):
        row = dict(f='A',cut=True)
        book = dict(tree=dict(prod=dict(files=[row])))
        self.assertTrue(co.uploadable(book,'A.dxf'))
        self.assertFalse(co.uploadable(book,'old.dxf'))
        row['cut']=False
        self.assertFalse(co.uploadable(book,'A.dxf'))
        self.assertTrue(co.uploadable(book,'A_图.dxf'))
        self.assertTrue(co.uploadable(book,'A.pdf'))

    def test_step_missing_stops_before_transfer(self):
        import sx_step
        with self.assertRaisesRegex(ValueError,'缺少 STEP'):
            sx_step.solids(str(self.top/'missing.step'))
