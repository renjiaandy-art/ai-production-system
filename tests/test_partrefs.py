"""Isolated fixtures. Do not depend on the live parts library."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ag.core.partrefs import attach, resolve


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.d = root / 'demo'
        self.d.mkdir()
        self.lib = root / 'library'
        part = self.lib / 'fixture'
        part.mkdir(parents=True)
        (part / 'model.step').write_bytes(b'ISO-10303-21;\nEND-ISO-10303-21;')
        (part / 'mesh.stl').write_bytes(bytes(80) + struct.pack('<I12fH', 1, 0,0,1, 0,0,0, 1,0,0, 0,1,0, 0))
        self.entry = dict(id='fixture', partNo='TEST', status='ok', kind='std', spec='M6x20', material='A', std='EXAMPLE')
        (self.lib / 'index.json').write_text(json.dumps([self.entry]))
        self.o = dict(p='1', k='standard', mc='TEST', sp='M6 × 20', material='A', std='EXAMPLE')
        self.write('book', dict(tree=dict(p='', kids=[self.o, dict(self.o, p='2')])))
        self.write('inst', dict(inst=[['native','2','2#0',[1,2,3],[0,0,0]]]))
        self.write('geo', dict(native=[dict(type='mesh', m='native')]))
        self.write('mesh', dict(v=1,posBytes=36,parts=dict(native=[0,3,0,1])))
        (self.d / 'mesh.bin').write_bytes(bytes(36)+struct.pack('<III',0,1,2))

    def write(self, name, value):
        (self.d / (name+'.json')).write_text(json.dumps(value))

    def test_does_not_guess(self):
        self.assertEqual(resolve(self.o, [self.entry], self.lib), self.entry)
        for diff in [dict(sp='M6x25'), dict(material='B'), dict(std='ALT'), dict(mc=''), dict(k='purchased')]:
            self.assertIsNone(resolve(dict(self.o,**diff), [self.entry], self.lib))
        self.assertIsNone(resolve(self.o, [self.entry]*2, self.lib))
        (self.lib / 'fixture/model.step').unlink()
        self.assertIsNone(resolve(self.o, [self.entry], self.lib))

    def test_preserves_assembly_and_reuses_reference(self):
        for _ in range(2):
            self.assertEqual(attach(self.d,self.lib),2)
            ins = json.loads((self.d/'inst.json').read_text())
            self.assertEqual(list(ins['loc']),['1'])
            self.assertEqual(ins['inst'],[['native','2','2#0',[1,2,3],[0,0,0]]])
            mesh = json.loads((self.d/'mesh.json').read_text())
            self.assertEqual(mesh['parts']['lib:fixture'],[9,3,3,1])
            self.assertEqual(len((self.d/'mesh.bin').read_bytes()),96)
            geo = json.loads((self.d/'geo.json').read_text())
            self.assertTrue((self.d.parent/geo['lib:fixture'][0]['step']).is_file())
            self.assertNotIn('step',geo['native'][0])

    def test_bad_mesh_cannot_replace_existing_data(self):
        old = (self.d/'mesh.bin').read_bytes()
        (self.lib / 'fixture/mesh.stl').write_bytes(b'broken')
        with self.assertRaises(ValueError):
            attach(self.d,self.lib)
        self.assertEqual((self.d/'mesh.bin').read_bytes(),old)
