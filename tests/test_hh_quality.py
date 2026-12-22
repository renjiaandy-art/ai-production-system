import unittest
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipe'))
import hh_quality as q
import heihu_bom
import heihu_tpl

class TestChineseProcesses(unittest.TestCase):
    def test_code(self):
        self.assertEqual(q.process_text('FLAME、PUNCH、BEVEL、MILL、BORE'),'火焰切割、数控转塔冲、开坡口、铣削、焊后镗孔')
        self.assertEqual(q.label('EXPAND→LEAK→PREP→WELD2→GRIND2→PAINT2→SEAL'),'穿管胀管→气密性试验→去漆打磨→补焊→补焊打磨→补漆→打密封胶')
    def test_never_fall_back_to_untranslated_text(self):
        for x in ('NEWPROC','焊接→UNKNOWN','NEW_PROC2'):
            with self.assertRaises(ValueError):q.label(x)
        with self.assertRaises(ValueError):heihu_bom.proc({'cls':'drawing','route':['NO_PROC']})
    def test_all_paths(self):
        x={'cls':'drawing','route':['SAW','BEVEL','WELD','GRIND','DRILL','TAP','QC']}
        self.assertIn('开坡口',heihu_tpl.proc(x))
        self.assertNotIn('激光',heihu_bom.proc(x))
        self.assertEqual(heihu_bom.proc({'route':['FLAME','QC']}),'火焰切割、质检')
    def test_preflight(self):
        for k,h in [('bom','工艺路线'),('hh','工序'),('route','工艺路线')]:
            with self.assertRaises(ValueError):q.validate_rows([['层级',h],['1','激光、PUNCH']],k)
            q.validate_rows([['层级',h,'材料'],['1','激光、数控转塔冲','Q235B DIN M10']],k)
    def test_cancel(self):
        rows=[['层级','工序','','','','数量'],['1','本批取消','','','',2]]
        with self.assertRaises(ValueError):q.validate_rows(rows,'hh')
        rows[1][-1]=0
        q.validate_rows(rows,'hh')
    def test_drift(self):
        rows=[['层级','工序','下料'],['1','激光下料','1222']]
        with patch.object(q,'current',return_value={'approved':{'hh':q.cell_digest(rows)}}):
            q.check_revision('demo',rows)
            rows[1][2]='1224'
            with self.assertRaises(ValueError):q.check_revision('demo',rows)
    def test_duplicate(self):
        with self.assertRaises(ValueError):q.validate_rows([['层级','工序'],['1','激光'],['1','锯床']],'hh')
