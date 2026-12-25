import json
import struct
import shutil
import zipfile
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipe'))
import import_check as check
import rkpipe


class ImportCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home/'projects/X'
        self.live = self.home/'web/d/X'
        self.prod = self.root/'out/prod/X'
        for folder in (self.root/'work',self.live/'stp',self.prod,self.root/'out/drawing/X'):
            folder.mkdir(parents=True)
        part = dict(n='盖板',p='1',pn='P',k='part',cat='自制件',tq=1,g=1,material='Q235B',
                    rt=['LASER','BEND'],prod={'files':[dict(f='A',cad=True,cut=True,developed=True,cutSize=[200,100])]})
        bolt = dict(n='螺栓',p='2',pn='B',k='standard',cat='标准件',tq=1,g=1,rt=['PURCH'])
        self.book = dict(code='X',tree=dict(p='',n='整机',dw='X',kids=[part,bolt],
                         prod={'files':[dict(f='Z',nodxf=True,cad=True)]}))
        for name, data in [('book',self.book),('geo',dict(P=[dict(type='mesh',m='P',step='X/stp/p.step')],B=[dict(type='box')])),
                           ('inst',dict(inst=[['P','1'],['B','2']])),('mesh',dict(posBytes=36,parts={'P':[0,3,0,1]})),('issues',[])]:
            (self.live/(name+'.json')).write_text(json.dumps(data))
        (self.root/'work/X_payloads.json').write_text(json.dumps([dict(parts=[
            dict(part_no=p['pn'],route=p['rt']) for p in [part,bolt]])]))
        for name in ('stp/p.step','mesh.bin','X_全部资料.zip','X_全部图纸.pdf','BOM_X.xlsx','X_黑湖BOM_有层级.xlsx','X_下料图DXF.zip'):
            (self.live/name).write_text('fixture')
        (self.live/'mesh.bin').write_bytes(struct.pack('<9f3I',0,0,0,1,0,0,0,1,0,0,1,2))
        from cut_scale import new_cut_drawing
        doc = new_cut_drawing()
        doc.modelspace().add_lwpolyline([(0,0),(200,0),(200,100),(0,100)],close=True)
        doc.modelspace().add_circle((30,20),5)
        doc.saveas(self.prod/'A.dxf')
        (self.root/'out/dxf').mkdir()
        shutil.copyfile(self.prod/'A.dxf',self.root/'out/dxf/A.DXF')
        # 使用可回读的微型工序表，整包与单表应完全一致。
        from openpyxl import Workbook
        for file in self.live.glob('*.xlsx'):
            wb=Workbook()
            wb.active.append(['层级','工序' if '黑湖' in file.name else '工艺路线'])
            wb.active.append(['1','激光下料、折弯'])
            wb.save(file)
        for file in self.live.glob('*.zip'):
            with zipfile.ZipFile(file,'w') as z:
                z.write(self.prod/'A.dxf',('X/02_下料图DXF/' if '全部资料' in file.name else '')+'A.DXF')
                if '全部资料' in file.name:
                    for x in self.live.glob('*.xlsx'):
                        z.write(x,'X/03_BOM/'+x.name)
        for name in ('Z_图.dxf','A_图.dxf','A_展开_图.dxf'):
            (self.prod/name).write_text('fixture')
        for file in (self.prod/'Z.pdf',self.prod/'A.pdf',self.root/'out/drawing/X/X.pdf'):
            with fitz.open() as doc:
                for _ in range(2):
                    doc.new_page(width=420*72/25.4,height=297*72/25.4)
                doc.save(file)

    def test_oversized_but_all_exports_identical(self):
        self.book['tree']['kids'][0]['prod']['files'][0]['cutSize']=[2,1]
        (self.live/'book.json').write_text(json.dumps(self.book))
        self.assertIn('外形实测',str(check.audit(self.root,'X',self.live)['missing']))

    def test_old_cut_in_package(self):
        for name in ('X_下料图DXF.zip','X_全部资料.zip'):
            f=self.live/name
            before=f.read_bytes()
            with zipfile.ZipFile(f,'w') as z:
                z.writestr(('X/02_下料图DXF/' if '全部资料' in name else '')+'A.DXF',b'old')
            self.assertIn('版本不符',str(check.audit(self.root,'X',self.live)['missing']))
            f.write_bytes(before)

    def test_complete(self):
        report=check.audit(self.root,'X',self.live)
        self.assertEqual((report['nodes'],report['missing'],report['review']),(3,[],[]))
        self.assertTrue(report['manual'])

    def test_gaps_and_recheck(self):
        for f in (self.prod/'A_展开_图.dxf',self.live/'stp/p.step',self.prod/'A.dxf'):
            f.unlink()
        (self.prod/'A.pdf').write_text('broken')
        data=check.finish(self.root,'X',self.live,lambda t:None)
        path=self.root/'work/X_导入检查.md'
        for msg in ('展开 CAD','件 1','STEP','下料 DXF','PDF 无法读取'):
            self.assertIn(msg,path.read_text())
        self.assertEqual(len(data['missing']),1)
        self.assertNotIn('件 2 ',path.read_text())

    def test_project_check_endpoint(self):
        with patch.object(rkpipe,'RKM',str(self.home)):
            self.assertEqual(rkpipe.handle('check',lambda k:'..',b'{}')[1],400)
            self.assertEqual(rkpipe.handle('check',lambda k:'X',b'')[1],400)
            body,status=rkpipe.handle('check',lambda k:'X',b'{}')
            self.assertEqual(status,200)
            self.assertEqual(body['missing'],[])

    def test_web_pipeline(self):
        job=self.home/'jobs/test'
        root=job/'build/projects/X'
        shutil.copytree(self.root,root)
        shutil.copytree(self.live,root/'mes/web/d/X')
        (job/'src').mkdir()
        cut=root/'out/prod/X/A.dxf'
        cut.unlink()
        with patch.object(rkpipe,'JOBS',str(job.parent)), patch.object(rkpipe,'RKM',str(self.home)), \
             patch.object(rkpipe.import_batch,'generate',return_value=root), patch.object(rkpipe,'install') as install:
            rkpipe.st_save('test',code='X',name='例',files=1,version=2)
            rkpipe.run('test')
            result=rkpipe.st_load('test')
            self.assertEqual(result['state'],'review',result['msg'])
            self.assertIn('下料 DXF',result['check']['missing'][0])
            self.assertTrue((root/'work/X_导入检查.md').exists())
            self.assertIn(check.NOTICE,(job/'run.log').read_text())
            self.assertEqual(rkpipe.handle('commit',lambda k:'test',b'{}')[1],409)
            shutil.copyfile(root/'out/dxf/A.DXF',cut)
            rkpipe.run('test','recheck')
            self.assertEqual(rkpipe.st_load('test')['state'],'ready')
            install.assert_not_called()

    def test_bad_mesh_and_tray(self):
        with (self.live/'mesh.bin').open('r+b') as f:
            f.seek(-4,2)
            f.write(struct.pack('<I',3))
        (self.live/'inst.json').write_text('{"mode":"tray","inst":[["P","1"],["B","2"]]}')
        r=check.audit(self.root,'X',self.live)
        self.assertIn('索引越界',str(r['missing']))
        self.assertIn('平铺',str(r['missing']))

    def test_exact_links_and_draft(self):
        f=self.book['tree']['kids'][0]['prod']['files'][0]
        del f['cad'],f['developed']
        (self.live/'book.json').write_text(json.dumps(self.book))
        src=self.root/'mes/web/d/X'
        shutil.copytree(self.live,src)
        self.assertEqual(check.link_drawings(self.root,'X'),2)
        self.assertEqual(check.link_drawings(self.root,'X'),0)
        self.assertIn('已有展开',str(check.audit(self.root,'X',self.live)['missing']))
        self.assertFalse(check.audit(self.root,'X',src)['missing'])
        (src/'dxf_index.json').write_text('[{"cls":"D","pn":"P","flag":"只有外形"}]')
        self.assertIn('只有外形',str(check.audit(self.root,'X',src)['missing']))

    def test_merged_child_and_purchase_by_weight(self):
        part,bolt=self.book['tree']['kids']
        part['kids']=[dict(p='1.1',c='raw',n='原料')]
        bolt.update(k='purchased',c='buy',uom='KG',tq=0.02,g=0,n='导电凡士林')
        (self.live/'book.json').write_text(json.dumps(self.book))
        (self.live/'inst.json').write_text('{"mode":"asm","inst":[["P","1.1"]]}')
        self.assertFalse(check.audit(self.root,'X',self.live)['missing'])
        path=self.root/'work/X_payloads.json'
        payload=json.loads(path.read_text())
        payload[0]['parts'][1]['qty']=1
        path.write_text(json.dumps(payload))
        self.assertIn('0.02 KG',str(check.audit(self.root,'X',self.live)['missing']))

    def test_publish_failure_and_preserve(self):
        import import_install as ins
        root=self.home/'jobs/j/build/projects/X'
        shutil.copytree(self.root,root)
        shutil.copytree(self.live,root/'mes/web/d/X')
        original=b'[{"code":"X","name":"x","sets":3,"custom":true}]'
        index=self.live.parent/'index.json'
        index.write_bytes(original)
        sign=ins.stamp(self.home,'X')
        with patch.object(ins,'prepare',return_value=dict(missing=[])),patch.object(ins,'transfer',side_effect=ValueError('test')) as send:
            with self.assertRaises(RuntimeError):
                ins.publish(self.home,root,'X','xyz',sign,job='j')
            self.assertEqual(index.read_bytes(),original)
            self.assertTrue((self.live/'mesh.bin').exists())
            send.side_effect=None
            ins.publish(self.home,root,'X','xyz',sign,emit=lambda t:None,job='j')
            self.assertTrue(json.loads(index.read_text())[0]['custom'])
            self.assertEqual(check.load(self.live/'import-batch.json')['job'],'j')
            self.assertTrue(list((self.home/'backup').glob('*/previous/mesh.bin')))
            with self.assertRaises(ValueError):ins.publish(self.home,root,'X','xyz',sign)
            self.assertEqual(send.call_count,2)

    def test_manual_review_and_a3(self):
        (self.live/'issues.json').write_text('[{"title":"确认紧固数量"}]')
        with fitz.open() as doc:
            doc.new_page(width=600,height=800)
            doc.save(self.prod/'A.pdf')
        report=check.audit(self.root,'X',self.live)
        self.assertIn('A3',str(report['missing']))
        self.assertIn('确认紧固数量',str(report['review']))

    def test_development_sheet_size_and_reference(self):
        path=self.live/'book.json'
        original=json.loads(path.read_text())
        def report(size,page,node=None,**top):
            book=json.loads(json.dumps(original))
            book.update(top)
            def walk(n):
                for f in (n.get('prod') or {}).get('files') or []:
                    f['size']=size
                if node:
                    n.update(node,prod={})
                for k in n.get('kids') or []:
                    walk(k)
            walk(book['tree'])
            path.write_text(json.dumps(book))
            for f in self.prod.glob('*.pdf'):
                with fitz.open() as doc:
                    doc.new_page(width=page[0]*72/25.4,height=page[1]*72/25.4)
                    doc.save(f)
            return str(check.audit(self.root,'X',self.live)['missing'])
        A1,A3=(841,594),(420,297)
        self.assertNotIn('幅面异常',report('A3',A3))
        self.assertIn('幅面异常',report('A1',A1))                               # 普通项目仍只认 A3
        self.assertNotIn('幅面异常',report('A1',A1,development=True))
        self.assertIn('幅面异常',report('A3',A1,development=True))              # 登记和实际不一致
        self.assertIn('幅面异常',report('A9',A1,development=True))
        self.assertIn('幅面异常',report('A1',A1,development=True,cutRelease='x'))
        ref=dict(noDemand=True,releaseExcluded=True,rt=['REF'])
        self.assertIn('缺生产图',report('A3',A3,ref))
        self.assertNotIn('缺生产图',report('A3',A3,ref,development=True))
        self.assertIn('缺生产图',report('A3',A3,dict(ref,noDemand=False),development=True))
        self.assertIn('缺对应原图',report('A3',A3,dict(ref,dw='没有这张图'),development=True))

    def test_missing_bom_and_damaged_data(self):
        (self.live/'book.json').unlink()
        self.assertTrue(check.audit(self.root,'X',self.live)['missing'])
        (self.live/'book.json').write_text('{"code":"X","tree":"broken"}')
        self.assertTrue(check.finish(self.root,'X',self.live,lambda t:None)['failure'])


if __name__ == '__main__':
    unittest.main()
