"""在临时目录合成资料，不依赖本厂文件或现场数据库。"""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import secrets
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import ezdxf
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipe'))
import cut_output as co
import drawing_pair
import export_all
import hole_marks
import launcher
import recheck
import site_rules
import sx_blank


def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value))


class Guards(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name)
        self.root = self.home/'projects/T'
        self.cfg = self.home/'projects/_cfg'
        self.prod = self.root/'out/prod/T'
        self.live = self.root/'mes/web/d/T'
        for d in (self.prod,self.live,self.root/'out/dxf',self.cfg):
            d.mkdir(parents=True)
        for obj,key,value in [(export_all,'RKM',str(self.home)),(site_rules,'CFG',self.cfg)]:
            ctx = patch.object(obj,key,value)
            ctx.start()
            self.addCleanup(ctx.stop)
        self.row = dict(f='A',cad=True)
        self.book = dict(code='T',tree=dict(prod=dict(files=[self.row])))
        self.file = self.prod/'A_图.dxf'
        self.pdf = self.prod/'A.pdf'
        self.pdf.write_bytes(b'pdf')
        co.new_cut_drawing().saveas(self.file)
        write(self.live/'book.json',self.book)

    def test_registered_cross_redrawn_and_missing_or_mirrored_rejected(self):
        plan = dict(face='生产图钻孔面',source='A.pdf',rect=[-4,-30,50,100],centers=[[7,-10],[8,45]])
        write(self.cfg/'hole_marks.json',{'A':plan})
        row = dict(name='piece.DXF',qty=2,pdf=co.digest(self.pdf),cad=co.digest(self.file),
                   file=dict(f='A',qty=2,cut=True),group={},index={},size=[50,100])
        prod,ix = {},[]
        hole_marks.rebuild(self.root,'T','A',2,row,prod,ix)
        f, = prod['A']['files']
        self.assertEqual(f['marks'],plan['centers'])
        self.assertEqual(f['cutDigest'],co.digest(self.root/'out/dxf/piece.DXF'))
        dxf = self.prod/'A.dxf'
        co.inspect_cut(dxf,row['size'],marks=f['marks'])
        with self.assertRaises(ValueError):
            co.inspect_cut(dxf,row['size'])
        doc = ezdxf.readfile(dxf)
        m = doc.modelspace()
        lines = [e for e in m if e.dxf.layer==hole_marks.LAYER]
        self.assertEqual(len(lines),4)
        m.delete_entity(lines[0])
        doc.saveas(dxf)
        with self.assertRaises(ValueError):
            co.inspect_cut(dxf,row['size'],marks=f['marks'])
        with self.assertRaises(ValueError):
            hole_marks.marked_strip(dxf,[100,50])
        write(self.cfg/'hole_marks.json',{})
        with self.assertRaises(ValueError):
            hole_marks.rebuild(self.root,'T','A',2,row,prod,ix)

    def test_approved_splits_and_single_size(self):
        process = dict(cut_size={'a_1':[11,22],'a_3':[21,22]},cut_qty={'a_1':1,'a_3':2})
        a = dict(f='P_1',cut=True,qty=1,cutSize=[11,22])
        b = dict(f='P_3',cut=True,qty=2,cutSize=[21,22])
        sx_blank.check_split(process,'a','P',[a,b])
        for files in [[a],[a,b,b],[a,dict(b,qty=1)],[b,dict(a,cutSize=[22,11])],[a,b,dict(a,f='P_2')]]:
            with self.assertRaises(ValueError):
                sx_blank.check_split(process,'a','P',files)
        self.book['tree'].update(p='a',prod=dict(files=[a,b]))
        sx_blank.check_book(process,self.book)
        self.book['tree']['prod']['files'] = [dict(a,f='P',cutSize=[11.004,22])]
        with self.assertRaises(ValueError):
            sx_blank.check_book(dict(cut_size={'a':[11,22]}),self.book)

    def register(self):
        options = dict(requires_manifest=True)
        write(self.cfg/'site.json',dict(projects={'T':options}))
        rule = self.cfg/'rules.json'
        write(rule,{'name':'test'})
        sign = self.root/'approval.json'
        write(sign,dict(rev='A'))
        part = dict(path='x',drev='A',qty=1)
        write(self.root/'work/T.json',dict(root=part))
        m = self.cfg/'approved/T.json'
        write(m,dict(code='T',options=options,parts={'x':part},
                     rules={rule.name:co.digest(rule)},approved={sign.name:co.digest(sign)}))
        write(self.cfg.parent/'site-requirements.json',{'T':co.digest(m)})
        return rule,sign,m

    def test_missing_rules_changed_material_revision_and_ordinary_project(self):
        rule,sign,m = self.register()
        self.assertEqual(site_rules.verify('T',self.root)['code'],'T')
        with self.assertRaises(site_rules.ReviewRequired):
            site_rules.verify('T',self.root,dict(path='x',drev='B',qty=1))
        for p in [rule,sign,m,self.cfg/'site.json',self.cfg.parent/'site-requirements.json']:
            data = p.read_bytes()
            for damaged in (True,False):
                if damaged:
                    p.write_bytes(b'{}')
                else:
                    p.rename(p.with_suffix('.hold'))
                with self.assertRaises(site_rules.ReviewRequired):
                    site_rules.verify('T',self.root)
                self.assertEqual(site_rules.verify('ordinary',self.home),{})
                p.write_bytes(data)
        self.cfg.rename(self.cfg.with_name('_absent'))
        with self.assertRaises(site_rules.ReviewRequired):
            export_all.build('T')
        self.assertEqual(site_rules.verify('ordinary'),{})

    def test_mismatch_stops_in_review_before_commit(self):
        import rkpipe
        rule,_,_ = self.register()
        rule.write_text('[]')
        with patch.object(rkpipe,'jdir',return_value=str(self.home)), \
             patch.object(rkpipe,'st_load',return_value=dict(code='T')), \
             patch.object(rkpipe,'st_save') as save, patch.object(rkpipe,'log'), \
             patch.object(rkpipe,'install') as publish:
            rkpipe.run('trial','commit')
            self.assertEqual(save.call_args.kwargs['state'],'review')
            publish.assert_not_called()

    def test_signed_copy_conversion_and_ownership(self):
        import dxf2007
        group = self.book['tree']['prod']
        extra = self.prod/'A_展开_图.dxf'
        doc = ezdxf.new('R2010',units=4)
        doc.header['$DIMLFAC'] = 100
        doc.dimstyles.get('Standard').dxf.dimlfac = 100
        doc.modelspace().add_circle((10,5),3)
        doc.saveas(extra)
        before = dxf2007.fingerprint(ezdxf.readfile(extra))
        h = co.digest(extra)
        with self.assertRaisesRegex(ValueError,'指纹'):
            drawing_pair.signed_copies(self.prod,group,{extra.name:'bad'})
        with self.assertRaisesRegex(ValueError,'归属'):
            drawing_pair.signed_copies(self.prod,{'files':[]},{extra.name:h})
        drawing_pair.signed_copies(self.prod,group,{extra.name:h,self.file.name:co.digest(self.file)})
        self.assertEqual(before,dxf2007.fingerprint(ezdxf.readfile(extra)))
        self.assertEqual((0,[]),recheck.dimensions(extra))
        self.assertEqual(self.row['attachments'][0]['sourceDigest'],h)
        self.assertEqual(self.row['attachments'][0]['sha256'],co.digest(extra))
        write(self.live/'book.json',self.book)
        with zipfile.ZipFile(export_all.build('T')) as z:
            self.assertEqual(z.read('T/06_制图CAD/'+extra.name),extra.read_bytes())

    def test_active_scale_in_signed_copy_is_rejected(self):
        self.dim('10',100)
        doc = ezdxf.readfile(self.file)
        doc.header['$DIMLFAC'] = 100
        doc.saveas(self.file)
        with self.assertRaisesRegex(ValueError,'标注'):
            drawing_pair.signed_copies(self.prod,self.book['tree']['prod'],{self.file.name:co.digest(self.file)})

    def test_plain_rectangle_is_not_a_missing_hole_plan(self):
        row = dict(name='sheet.DXF',qty=2,pdf=co.digest(self.pdf),cad=co.digest(self.file),
                   file=dict(f='A',qty=2,cut=True),group={},index={},size=[50,100],rect=[-5,0,50,100])
        prod,ix = {},[]
        hole_marks.rebuild(self.root,'T','A',2,row,prod,ix)
        self.assertNotIn('marks',prod['A']['files'][0])
        co.inspect_cut(self.prod/'A.dxf',row['size'])
        for bad in [dict(row,qty=3),dict(row,size=[50,101]),dict(row,cad='bad')]:
            with self.assertRaises(ValueError):
                hole_marks.rebuild(self.root,'T','A',2,bad,prod,ix)
        with patch.object(hole_marks,'required',return_value={'centers':[[10,10]]}):
            with self.assertRaises(ValueError):
                hole_marks.rebuild(self.root,'T','A',2,row,prod,ix)

    def test_preview_reads_layer_zero_only_for_pinned_cut(self):
        import asm3d
        path = self.prod/'A.dxf'
        doc = co.new_cut_drawing()
        doc.modelspace().add_lwpolyline([(0,0),(15,0),(15,10),(0,10)],close=True)
        doc.modelspace().add_circle((4,6),1)
        doc.saveas(path)
        h = co.digest(path)
        spec = dict(plates={'A':dict(cut=h,size=[15,10])})
        with patch.object(site_rules,'verify',return_value=spec):
            view = asm3d.read_flat(str(path))
            self.assertEqual(view['poly'].bounds,(0,0,15,10))
            self.assertEqual(view['circles'],[(4,6,1)])
            self.assertEqual(co.digest(path),h)
            spec['plates']['A']['cut']='wrong'
            with self.assertRaises(ValueError):
                asm3d.read_flat(str(path))

    def test_approved_sheet_exact_geometry_is_required(self):
        path = self.prod/'A.dxf'
        doc = co.new_cut_drawing()
        doc.modelspace().add_lwpolyline([(0,0),(50,0),(50,20),(0,20)],close=True)
        hole = doc.modelspace().add_circle((20,10),1)
        doc.saveas(path)
        row = dict(cut=co.digest(path),size=[50,20],qty=1,pdf=co.digest(self.pdf),cad=co.digest(self.file))
        self.row.update(cut=True,cutSize=[50,20],qty=1)
        with patch.object(site_rules,'verify',return_value={'plates':{'A':row}}):
            site_rules.verify_book('T',self.root,self.book)
            hole.dxf.center = (25,10)
            doc.saveas(path)
            with self.assertRaisesRegex(site_rules.ReviewRequired,'孔位'):
                site_rules.verify_book('T',self.root,self.book)

    def test_rotary_check_does_not_treat_mesh_as_extruded_stock(self):
        import os,subprocess
        write(self.root/'issues/seed.json',{})
        write(self.live/'book.json',dict(tree=dict(k='part',p='1',pn='A',g=True,n='圆钢')))
        script = Path(__file__).resolve().parents[1]/'pipe/gen_issues.py'
        for shape,expected in [(dict(type='mesh',m='A'),0),
                                (dict(type='extrude',profile=[[0,0],[1,0],[1,1],[0,1]],depth=3),1)]:
            write(self.live/'geo.json',{'A':[shape]})
            subprocess.run([sys.executable,str(script),'T'],check=True,capture_output=True,
                           env=dict(os.environ,RK_ROOT=str(self.root)))
            issues = json.loads((self.live/'issues.json').read_bytes())
            self.assertEqual(len(issues),expected)

    def test_recheck_compares_regenerated_pair_to_independent_profile(self):
        path = self.prod/'A.dxf'
        doc = co.new_cut_drawing()
        doc.modelspace().add_lwpolyline([(0,0),(50,0),(50,20),(0,20)],close=True)
        hole = doc.modelspace().add_circle((20,10),1)
        doc.saveas(path)
        row = dict(geometry=recheck.profile_digest(path),qty=1)
        self.row.update(cut=True,cutSize=[50,20],qty=1,cutName=path.name)
        def check():
            self.row['cutDigest'] = co.digest(path)
            with zipfile.ZipFile(self.home/'check.zip','w') as z:
                z.write(path,'T/02_下料图DXF/'+path.name)
            return recheck.recheck(self.home/'check.zip',self.book,self.prod)['faults']
        with patch.object(site_rules,'verify',return_value={'cut_profiles':{'A':row}}):
            self.assertEqual(check(),[])
            self.row['qty']=2
            self.assertIn('签审图',check()[0])
            self.row['qty']=1
            hole.dxf.center = (22,10)
            doc.saveas(path)
            self.assertIn('签审图',check()[0])
            self.row['cut']=False
            self.assertTrue(any('缺本批签审' in problem for problem in check()))

    def test_machining_drawing_does_not_authorize_laser_cut(self):
        record = dict(noCut=True,qty=4,pdf=co.digest(self.pdf),cad=co.digest(self.file))
        self.row.update(cut=False,nodxf=True,qty=4)
        with patch.object(site_rules,'verify',return_value={'plates':{'A':record}}):
            site_rules.verify_book('T',self.root,self.book)
            self.row.update(cut=True,nodxf=False)
            with self.assertRaisesRegex(site_rules.ReviewRequired,'不下料件'):
                site_rules.verify_book('T',self.root,self.book)

    def test_raw_and_signed_pdf_must_both_match(self):
        from import_batch import stage_drawings
        raw = self.home/'raw'
        raw.mkdir()
        src = raw/'A-B.pdf'
        src.write_bytes(b'source')
        rel = 'out/drawing/T/A.pdf'
        approved = self.root/rel
        approved.parent.mkdir(parents=True)
        approved.write_bytes(b'signed')
        spec = dict(approved={rel:co.digest(approved)},source_drawings={
            rel:dict(source=src.name,sha256=co.digest(src),rev='B')})
        def stage(rev='B'):
            stage_drawings(self.home,self.root,raw,'T',rev,spec)
        stage()
        self.assertEqual((self.root/'work/signed/A.pdf').read_bytes(),b'signed')
        with self.assertRaises(site_rules.ReviewRequired):
            stage('C')
        for file in (approved,src):
            old = file.read_bytes()
            file.write_bytes(b'drift')
            with self.assertRaises(site_rules.ReviewRequired):
                stage()
            file.write_bytes(old)

    def test_orphans_do_not_enter_export_or_upload(self):
        import openpyxl
        write(self.live/'issues.json',[dict(id='manual',title='保留')])
        extra = self.prod/'A_展开_图.dxf'
        shutil.copyfile(self.file,extra)
        orphan = self.prod/'orphan.pdf'
        orphan.write_bytes(b'old')
        output = io.StringIO()
        with redirect_stdout(output):
            out = export_all.build('T')
        with zipfile.ZipFile(out) as z:
            readme = z.read('T/说明.txt').decode()
            wb = openpyxl.load_workbook(io.BytesIO(z.read('T/05_核对问题清单.xlsx')))
            report = str(list(wb.active.values))
            for p in (extra,orphan):
                self.assertIn(p.name,readme)
                self.assertIn(p.name,report)
                self.assertIn(p.name,output.getvalue())
                self.assertFalse(any(n.endswith(p.name) for n in z.namelist()))
                self.assertTrue(p.exists())
                self.assertFalse(co.uploadable(self.book,p))
        drawing_pair.generated(extra)
        drawing_pair.bind(self.prod,dict(A=self.book['tree']['prod']))
        write(self.live/'book.json',self.book)
        out = export_all.build('T')
        issues = json.loads((self.live/'issues.json').read_bytes())
        self.assertEqual(len(issues),2)
        self.assertEqual(issues[0]['id'],'manual')
        self.assertIn(orphan.name,issues[1]['text'])
        self.assertIn(orphan.name,issues[1]['title'])
        self.assertNotIn(extra.name,str(issues))
        with zipfile.ZipFile(out) as z:
            self.assertIn('T/06_制图CAD/'+extra.name,z.namelist())
        entry, = self.row['attachments']
        for k,v in [('owner','B'),('name','B_展开_图.dxf'),('sha256','bad')]:
            old = entry[k]
            entry[k] = v
            with self.assertRaisesRegex(ValueError,'附图'):
                drawing_pair.linked_files(self.root,'T',self.book)
            entry[k] = old
        extra.write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError,'指纹'):
            export_all.build('T')

    def test_original_pdf_requires_current_project_and_digest(self):
        raw = self.home/'projects/_src/T 原图'
        raw.mkdir(parents=True)
        folder = self.root/'out/drawing/T'
        folder.mkdir(parents=True)
        (folder/'A.pdf').write_bytes(b'current')
        (raw/'A old.pdf').write_bytes(b'old')
        (raw/'A current.pdf').write_bytes(b'current')
        (raw/'notes.pdf').write_bytes(b'approved')
        self.book['tree']['dw'] = 'A'
        self.book['sourceAttachments'] = [dict(owner='T',name='notes.pdf',sha256=co.digest(raw/'notes.pdf'))]
        write(self.live/'book.json',self.book)
        with zipfile.ZipFile(export_all.build('T')) as archive:
            originals = [Path(n).name for n in archive.namelist() if '/00_' in n]
            self.assertEqual(originals,['A current.pdf','notes.pdf'])
            self.assertIn('A old.pdf',archive.read('T/说明.txt').decode())
        self.assertTrue((raw/'A old.pdf').exists())
        (raw/'notes.pdf').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'指纹'):
            export_all.build('T')

    def dim(self,label,scale=1):
        doc = co.new_cut_drawing()
        doc.modelspace().add_linear_dim(base=(0,12),p1=(0,0),p2=(10,0),
            text=label,override=dict(dimlfac=scale)).render()
        doc.saveas(self.file)

    def test_nominal_tolerance_prefix_and_unknown(self):
        self.assertEqual(recheck.nominal('620  (0 / -2)'),'620')
        self.assertEqual(recheck.nominal('Φ10 (+0.2 / 0)'),'10')
        for raw in ['Ø10.0±0.1','2×Φ10.0 +0.2/-0.1','10.0 mm','长度 10.0','10.0H7','(10.0)','4-Ø10.0']:
            self.assertEqual(recheck.nominal(raw),'10.0',raw)
        for label in ['未标','数值待定','10 或 12','±0.1']:
            self.assertIsNone(recheck.nominal(label))
        self.dim('Φ10.00±0.2')
        self.assertEqual(recheck.dimensions(self.file),(1,[]))
        self.dim('Φ11.00±0.2')
        self.assertIn('实测',recheck.dimensions(self.file)[1][0])
        self.dim('另见附图')
        with zipfile.ZipFile(self.home/'test.zip','w') as z:
            z.write(self.file,'T/06_制图CAD/A_图.dxf')
        r = recheck.recheck(self.home/'test.zip',self.book,self.prod)
        self.assertEqual((r['dims'],r['unreadable']),(0,1))

    def test_recheck_before_any_package_becomes_available(self):
        d = co.new_cut_drawing()
        d.modelspace().add_lwpolyline([(0,0),(40,0),(40,20),(0,20)],close=True)
        co.save_cut(d,self.prod/'A.dxf',[40,20])
        shutil.copyfile(self.prod/'A.dxf',self.root/'out/dxf/A.dxf')
        self.row.update(cut=True,cutName='A.dxf',cutSize=[40,20],cutDigest=co.digest(self.prod/'A.dxf'))
        write(self.live/'book.json',self.book)
        self.file.write_bytes(b'not a drawing')
        with self.assertRaisesRegex(ValueError,'回读失败'):
            export_all.build('T')
        self.assertFalse(list(self.live.glob('*.zip')))
        self.dim('10.0 mm')
        export_all.build('T')
        before = {f:co.digest(f) for f in self.live.glob('*.zip')}
        self.assertEqual(len(before),3)
        for text,scale,reason in [('另见附图',1,'无法解析 1'),('10',100,'倍率'),('Ø20±0.1',1,'实测')]:
            self.dim(text,scale)
            with self.assertRaisesRegex(ValueError,reason):
                export_all.build('T')
            self.assertEqual({f:co.digest(f) for f in self.live.glob('*.zip')},before)

    def test_diameter_and_radius_are_measured(self):
        doc = co.new_cut_drawing()
        m = doc.modelspace()
        m.add_radius_dim(center=(0,0),mpoint=(5,0)).render()
        m.add_diameter_dim(center=(0,0),mpoint=(5,0),text='Ø11±0.2').render()
        doc.saveas(self.file)
        count,bad = recheck.dimensions(self.file)
        self.assertEqual(count,2)
        self.assertEqual(len(bad),1)
        self.assertIn('实测 10',bad[0])

    def test_launcher_uses_only_loopback_and_no_redirect(self):
        fake = ('node',secrets.token_hex(32),2)
        output = io.StringIO()
        with patch.object(launcher,'config',return_value=fake), patch.object(launcher,'HTTPConnection') as conn, redirect_stdout(output):
            client = conn.return_value
            client.getresponse.return_value.status = 302
            launcher.main('code')
            conn.assert_called_once_with('127.0.0.1',8789,timeout=8)
            self.assertEqual(client.request.call_count,1)
            self.assertEqual(client.request.call_args.args[3]['X-Launcher-Secret'],fake[1])
            self.assertFalse(output.getvalue())
            launcher.main('binding')
        self.assertEqual(output.getvalue().strip(),launcher.sha(launcher.sha(fake[0])+':'+fake[1]+':2')+' 2')

    def test_no_implicit_launcher_grant(self):
        write(self.home/'loader.json',dict(node_token=secrets.token_hex()))
        with self.assertRaises(FileNotFoundError):
            launcher.config(self.home)
        p = self.home/'launcher.cred'
        write(p,dict(admin_id=2,secret=secrets.token_hex(32)))
        p.chmod(0o644)
        with self.assertRaises(ValueError):
            launcher.config(self.home)
        p.chmod(0o600)
        self.assertEqual(launcher.config(self.home)[2],2)
        write(p,dict(admin_id=0,secret=''))
        with self.assertRaises(ValueError):
            launcher.config(self.home)

