import sys
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import openpyxl
import fitz

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipe'))
import import_source as source
import import_batch as batch
import rkpipe
import bom
import sxbom
import to_mes


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.src=self.home/'incoming'
        self.src.mkdir()
        self.erp=self.src/'parts.XLSX'

    def sheet(self,rows,dest=None):
        w=openpyxl.Workbook()
        w.active.append(['说明'])
        s=w.create_sheet('清单')
        for r in rows:s.append(r)
        w.save(dest or self.erp)
        w.close()

    def erp_rows(self,items):
        return [['DOTHE.1-12345','设备']]+[[]]*19+[['层次','物料代码','物料名称','件数']]+items

    def test_xlsx_shift_and_child_first(self):
        self.sheet(self.erp_rows([['1.2','S.28.74.A','垫圈',3],['1','DOTHE.2-12345','结构',2]]))
        self.assertEqual(source.erp_boms(self.src)[0][1],20)
        self.assertEqual(batch.detect(self.src,'X')[0],'erp')
        root=bom.read('X',self.erp,'样机')[1]
        self.assertEqual(root['kids'][0]['kids'][0]['qty'],3)

    def test_reject_silent_defaults(self):
        for rows in [[['2.4','a','b',2]],[['1','a','b',2],['1','a','c',2]],[['1','a','b',0]],[['1','a','b',None]],[[1.2,'a','b',3]]]:
            self.sheet(self.erp_rows(rows))
            with self.assertRaises(ValueError):bom.read('X',self.erp,'test')
        (self.src/'old.xlsx').write_bytes(self.erp.read_bytes())
        with self.assertRaisesRegex(ValueError,'多套'):batch.detect(self.src,'X')

    def test_pl_bom_line_and_kg(self):
        f=self.src/'M1234-PL-AA.xlsx'
        self.sheet([['Level','Find No.','Item Id','Quantity','Unit Of Measure','BOM Line'],
                    [0,'','M1234',1,'','Cooling unit'],[1,9,'ABC123',0.02,'KG','Vaseline']],f)
        with self.assertRaises(ValueError):source.choose_pl(self.src,'X')
        with self.assertRaisesRegex(ValueError,'产品'):sxbom.read(f,'M1234')
        root=sxbom.read(f,'M1234',family='冷却器')
        self.assertEqual(root['zh'],'冷却器')
        work=self.home/'work'
        work.mkdir()
        (work/'M1234.json').write_text(json.dumps(dict(name='项目',root=root)))
        with patch.object(to_mes,'RKR',str(self.home)):
            row=to_mes.build('M1234')[0]['parts'][0]
        self.assertEqual((row['qty'],row['uom']),(0.02,'KG'))

    def test_drawings_and_step(self):
        for name in ['A1A_001_AA.PDF','A1A_002_AB.tif','old.stp','new.step']:
            (self.src/name).write_text(name)
        with self.assertRaisesRegex(ValueError,'图号'):source.select_drawings(self.src)
        with self.assertRaisesRegex(ValueError,'STEP'):source.choose_step(self.src,'X')
        (self.src/'X.stp').write_text('main')
        self.assertEqual(source.choose_step(self.src,'X').name,'X.stp')

    def test_archive_safe_and_repeatable(self):
        file=self.src/'drawing.ZIP'
        with zipfile.ZipFile(file,'w') as z:z.writestr('A.pdf',b'123')
        self.assertEqual(source.unzip(self.src),1)
        self.assertEqual(source.unzip(self.src),1)
        self.assertTrue(file.is_file())
        (self.src/'drawing/A.pdf').write_bytes(b'changed')
        with self.assertRaises(ValueError):source.unzip(self.src)
        with zipfile.ZipFile(file,'w') as z:z.writestr('../escape',b'123')
        with self.assertRaises(ValueError):source.unzip(self.src)
        self.assertFalse((self.src/'escape').exists())

    def test_job_separation_and_protection(self):
        with patch.object(rkpipe,'JOBS',str(self.home/'jobs')),patch.object(rkpipe,'RKM',str(self.home)):
            def call(op,body=b'{}',**kw):return rkpipe.handle(op,lambda k:kw.get(k,''),body)
            self.assertEqual(call('new',b'',code='a')[1],400)
            self.assertEqual(call('new',code='A/A')[1],400)
            a,b=[call('new',code='ABCDEF_01234567891011')[0]['job'] for _ in range(2)]
            self.assertNotEqual(a,b)
            self.assertEqual(call('upload',job=a,path='../x')[1],400)
            self.assertEqual(call('upload',job=a,path='a.xls')[1],200)
            self.assertEqual(call('upload',job=a,path='a.xls')[1],400)
            self.assertEqual(rkpipe.st_load(b)['files'],0)
            rkpipe.st_save(a,state='review')
            self.assertEqual(call('upload',job=a,path='b.xls')[1],400)
            self.assertEqual(call('start',job=a)[1],409)
            self.assertEqual(call('commit',job=a)[1],409)

    def test_tower_revision(self):
        folder=self.src/'塔臂 1000000063-G'
        folder.mkdir()
        (folder/'1000000063物料BOM.PDF').touch()
        self.assertEqual(batch.detect(self.src,'1000000063')[2],'G')
        with self.assertRaises(ValueError):batch.detect(self.src,'1000000063','F')
        with self.assertRaises(ValueError):batch.detect(self.src,'1000000064')

    def test_erp_real_offline(self):
        self.sheet(self.erp_rows([['1','S.28.74.A','标准件',3]]))
        with fitz.open() as pdf:
            pg=pdf.new_page()
            pg.insert_text((50,50),'X')
            pdf.save(self.src/'1-12345.PDF')
        with patch.object(rkpipe,'JOBS',str(self.home/'jobs')),patch.object(rkpipe,'RKM',str(self.home)),patch.object(rkpipe,'install') as install:
            result=rkpipe.preview(self.src,'SAMPLE')
            self.assertEqual(result['state'],'review',result['msg'])
            work=Path(result['work'])
            self.assertTrue((work/'out/drawing/SAMPLE/1-12345.pdf').exists())
            self.assertTrue((work/'mes/web/d/SAMPLE/SAMPLE_全部资料.zip').exists())
            self.assertFalse((self.home/'web').exists())
            install.assert_not_called()

    def test_version_guard_for_prior_fixes(self):
        code='P1'
        base=self.home/'projects'
        old=base/'_src'/'P1 原图'
        prev=base/code
        target=self.home/'copy'
        for p in (old,prev,target):p.mkdir(parents=True)
        (prev/'bom_fix.json').write_text('{"1.14":{"L":2940}}')
        for p in (old,self.src):
            (p/'P1-PL-AA.xls').write_bytes(b'original')
            (p/'P1A_002_AA.pdf').write_bytes(b'v1')
        (self.src/'P1A_002_AA.pdf').write_bytes(b'v2')
        self.assertTrue(batch.matching_rules(self.home,code,self.src,target))
        self.assertFalse((target/'bom_fix.json').exists())
        (self.src/'P1A_002_AA.pdf').write_bytes(b'v1')
        self.assertFalse(batch.matching_rules(self.home,code,self.src,target))
        self.assertEqual((target/'bom_fix.json').read_bytes(),(prev/'bom_fix.json').read_bytes())

    def test_tower_distinct_drawings(self):
        import tb_import
        for name in ['1000000063_G.pdf','1000000063_F.pdf']:
            (self.src/name).write_text(name)
        with self.assertRaisesRegex(ValueError,'核版'):tb_import.drawing_index(str(self.src),[])

    def test_damaged_export_not_publishable(self):
        import import_install
        (self.src/'X_全部资料.zip').write_bytes(b'not zip')
        with zipfile.ZipFile(self.src/'X_下料图DXF.zip','w'):pass
        self.assertEqual(len(import_install.check_packages(self.src,'X')),2)

    def test_conflicting_dwgs_listed_together(self):
        self.sheet(self.erp_rows([['1','S.28.74.A','标准件',3]]))
        for path in ['客户','车间']:
            d=self.src/path
            d.mkdir()
            for fn in ['4-12345.DWG','4-12346.dwg']:
                (d/fn).write_text(path)
        with patch.object(rkpipe,'JOBS',str(self.home/'jobs')),patch.object(rkpipe,'RKM',str(self.home)):
            s=rkpipe.preview(self.src,'TEST')
            self.assertEqual(s['state'],'error')
            self.assertIn('2 处图纸冲突',s['msg'])
            self.assertIn('4-12346',s['msg'])

    def test_missing_converter_stops_early(self):
        self.sheet(self.erp_rows([['1','S.28.74.A','标准件',3]]))
        (self.src/'1-12345.DWG').write_bytes(b'DWG')
        with patch.object(rkpipe,'JOBS',str(self.home/'jobs')),patch.object(rkpipe,'RKM',str(self.home)),patch.object(rkpipe,'ODA',None),patch.object(rkpipe,'sh') as sh:
            s=rkpipe.preview(self.src,'TEST')
            self.assertIn('ODA',s['msg'])
            self.assertIn('1-12345',s['msg'])
            sh.assert_not_called()
