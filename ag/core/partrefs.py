"""Reference solids for standard parts. Never infer mounting coordinates."""
import json
import os
import re
import struct
from pathlib import Path


def normal(value):
    return re.sub(r'\s+', '', str(value or '')).lower().replace('×', 'x').replace(',', '.')


def standard(o):
    return o.get('k') == 'standard' or o.get('c') == 'std'


def resolve(o, entries, lib):
    if not standard(o):
        return None
    codes = {normal(o.get(k)) for k in ('mc', 'no', 'material_code')} - {''}
    spec = normal(o.get('sp') or o.get('spec'))
    if not codes or not spec:
        return None
    hits = []
    for e in entries:
        if e.get('kind') != 'std' or e.get('status') != 'ok' or normal(e.get('partNo')) not in codes:
            continue
        if spec != normal(e.get('spec')) or not re.fullmatch(r'[\w-]+', e.get('id', '')):
            continue
        if any(o.get(k) and normal(o[k]) != normal(e.get(k)) for k in ('std', 'material')):
            continue
        folder = Path(lib) / e['id']
        if all((folder / f).is_file() for f in ('mesh.stl', 'model.step')):
            hits.append(e)
    return hits[0] if len(hits) == 1 else None


def nodes(root):
    yield root
    for child in root.get('kids') or []:
        yield from nodes(child)


def read_stl(path):
    import numpy as np
    raw = path.read_bytes()
    if len(raw) < 84:
        raise ValueError('Incomplete binary STL')
    n = struct.unpack_from('<I', raw, 80)[0]
    if not n or len(raw) != 84 + 50 * n:
        raise ValueError('Expected a binary STL with triangle data')
    xyz = np.ndarray((n, 3, 3), dtype='<f4', buffer=raw, offset=96, strides=(50, 12, 4))
    if not np.isfinite(xyz).all():
        raise ValueError('Non-finite STL coordinate')
    verts, idx = np.unique(xyz.reshape(-1, 3), axis=0, return_inverse=True)
    return verts, idx.astype('<u4').reshape(-1, 3)


def link_step(directory, lib, eid, shapes):
    """Copy one canonical, unplaced STEP per reference, preserving native solids."""
    import hashlib
    d = Path(directory)
    if not re.fullmatch(r'[\w-]+', eid):
        raise ValueError('Invalid part identifier')
    if len(shapes) != 1 or shapes[0].get('type') != 'mesh' or shapes[0].get('step'):
        return
    data = (Path(lib) / eid / 'model.step').read_bytes()
    if not data.startswith(b'ISO-10303-21;') or b'END-ISO-10303-21;' not in data:
        raise ValueError('Invalid reference STEP')
    dest = d / 'stp' / ('lib_' + eid + '_' + hashlib.sha256(data).hexdigest()[:12] + '.step')
    dest.parent.mkdir(exist_ok=True)
    if not dest.exists():
        dest.write_bytes(data)
    elif dest.read_bytes() != data:
        raise ValueError('Conflicting reference file')
    shapes[0]['step'] = '/'.join((d.name, 'stp', dest.name))
    shapes[0]['referenceOnly'] = True


def attach(directory, lib=None):
    """Run on a staged web package after CAD processing. Preserve source meshes."""
    d = Path(directory)
    lib = Path(lib) if lib else Path(os.environ.get('RK_HOME') or Path(__file__).resolve().parents[2]) / 'ag/data/stdlib'
    if not (lib / 'index.json').is_file() or not all((d / f).is_file() for f in ('book.json', 'geo.json', 'inst.json')):
        return 0
    entries = json.loads((lib / 'index.json').read_text())
    book, geo, ins = [json.loads((d / (f + '.json')).read_text()) for f in ('book', 'geo', 'inst')]
    loc = ins.setdefault('loc', {})
    present = {row[1] for rows in [ins['inst'], *loc.values()] for row in rows}
    models = {}
    matched = 0
    for o in nodes(book['tree']):
        e = resolve(o, entries, lib)
        if not e:
            continue
        eid = e['id']
        key = 'lib:' + eid
        p = o['p']
        if p not in present and not o.get('g') and not o.get('kids'):
            if key not in models:
                models[key] = read_stl(lib / eid / 'mesh.stl')
            geo[key] = [dict(type='mesh', m=key, mat='steel', pos=[0]*3, rot=[0]*3)]
            link_step(d, lib, eid, geo[key])
            loc[p] = [[key, p, p + '#0', [0]*3, [0]*3]]
            o.update(g=1, ms='标准件库参考模型，装配位置待核', localNote='标准件库单件预览，未指定安装位置')
        o['libId'] = eid
        matched += 1
    if not matched:
        return 0
    def write(name, obj):
        (d / (name + '.json')).write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')))
    if models:
        meta, raw = d/'mesh.json', d/'mesh.bin'
        if meta.exists() != raw.exists():
            raise ValueError('Incomplete mesh package')
        mesh = json.loads(meta.read_text()) if meta.exists() else dict(v=1, posBytes=0, parts={})
        data = raw.read_bytes() if raw.exists() else b''
        pb = mesh['posBytes']
        if pb > len(data) or pb % 12 or len(data) % 12:
            raise ValueError('Invalid mesh offsets')
        pos, idx = bytearray(data[:pb]), bytearray(data[pb:])
        for key, (v, t) in models.items():
            if key in mesh['parts']:
                continue
            mesh['parts'][key] = [len(pos)//4, len(v), len(idx)//4, len(t)]
            pos.extend(v.tobytes())
            idx.extend(t.tobytes())
        mesh['posBytes'] = len(pos)
        raw.write_bytes(pos + idx)
        write('mesh', mesh)
        write('geo', geo)
        write('inst', ins)
    book.setdefault('bstd', 'semi')
    write('book', book)
    return matched
