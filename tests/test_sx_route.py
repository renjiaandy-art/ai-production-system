import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'pipe'))


class LateWeld(unittest.TestCase):
    def test_empty_late_parts_drop_only_generated_steps(self):
        import product_rules
        import sx_route
        with TemporaryDirectory() as td, patch.object(sx_route, 'RKM', td), \
                patch.object(product_rules, 'update', lambda *a: None):
            root = Path(td)/'projects/T'
            (root/'work').mkdir(parents=True)
            pays = root/'work/T_payloads.json'
            shell = dict(part_no='T-A-1', kind='assembly', name='机壳', route=['WELD', 'GRIND', 'CLEAN', 'QC'], op_notes=dict(QC='人工备注'))
            pays.write_text(json.dumps([dict(parts=[shell])]))
            (root/'work/T.json').write_text(json.dumps(dict(root=dict(path='', kids=[]))))
            read = lambda: json.loads(pays.read_text())[0]['parts'][0]
            conf = root/'process.json'
            conf.write_text(json.dumps(dict(late_weld=dict(parts=['1.5']))))
            sx_route.main('T')
            self.assertIn('WELD2', read()['route'])
            conf.write_text(json.dumps(dict(late_weld=dict(parts=[]))))
            sx_route.main('T')
            row = read()
            self.assertFalse({'PREP', 'WELD2', 'GRIND2', 'PAINT2'} & set(row['route']))
            self.assertIn('待工程师确认', row['route_why'])
            self.assertNotIn('焊接顺序', row['route_why'])
            self.assertFalse(any('1.5' in v for v in (row.get('op_notes') or {}).values()))


if __name__ == '__main__':
    unittest.main()
