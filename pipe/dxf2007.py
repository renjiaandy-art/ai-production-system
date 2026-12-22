"""将外来 DXF 的交付副本转为 AutoCAD 2007，保留原件、单位和图元。"""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import os
import re
import shutil

import ezdxf
from ezdxf.lldxf.tagwriter import TagCollector
from ezdxf.lldxf.types import DXFTag

VERSION = 'AC1021'


def _value(value):
    if isinstance(value, float):
        return str(value if value != 0 else 0.0)
    return tuple(value) if hasattr(value, 'x') else value


def _entity(entity):
    kind = entity.dxftype()
    if kind in {'LINE', 'CIRCLE', 'ARC', 'LWPOLYLINE', 'TEXT', 'ELLIPSE'}:
        attrs = entity.dxfattribs(drop={'handle', 'owner', 'paperspace'})
        # ezdxf 写出时可能省略默认的对齐方式和零线宽。
        if kind == 'TEXT':
            attrs.setdefault('valign', 0)
        if kind == 'LWPOLYLINE':
            attrs.setdefault('const_width', 0.0)
        row = (kind, tuple((k, _value(v)) for k, v in sorted(attrs.items()) if k != 'count'))
        if kind == 'LWPOLYLINE':
            row += (tuple(tuple(float(v) for v in point) for point in entity),)
        return row
    tags = TagCollector(dxfversion=VERSION, write_handles=False, optional=False)
    entity.export_dxf(tags)
    return tuple((t.code, t.value) for t in tags.tags if t.code not in (5, 105, 330, 360))


def fingerprint(doc):
    blocks, counts = {}, Counter()
    for block in doc.blocks:
        if not len(block):
            continue
        digest = hashlib.sha256(str(tuple(block.block.dxf.base_point)).encode())
        for entity in block:
            counts[entity.dxftype()] += 1
            digest.update(repr(_entity(entity)).encode('utf-8', 'surrogatepass'))
        blocks[block.name] = digest.hexdigest()
    return int(doc.units), dict(counts), blocks


def _save(source, output):
    doc = ezdxf.readfile(source)
    before = fingerprint(doc)
    # 旧版简单虚线常缺少组码 74，直接升版会被 AutoCAD 拒绝。
    for ltype in doc.linetypes:
        tags = ltype.pattern_tags.tags
        for i in range(len(tags) - 1, -1, -1):
            if tags[i].code != 49 or (i+1 < len(tags) and tags[i+1].code == 74):
                continue
            if i+1 < len(tags) and tags[i+1].code != 49:
                raise ValueError(f'{source.name} 复杂线型需复核 {ltype.dxf.name}')
            tags.insert(i+1, DXFTag(74, 0))
    if doc.dxfversion != VERSION:
        doc.dxfversion = VERSION
    doc.saveas(output, encoding='utf-8')
    del doc
    check = ezdxf.readfile(output)
    if check.dxfversion != VERSION or fingerprint(check) != before:
        raise ValueError(f'{source.name} 转为 2007 后单位或图元有变化，已停止输出')


def copy_dxf(source, dest):
    """只写交付文件。任何转换或回读错误均保留旧输出。"""
    source, dest = Path(source), Path(dest)
    with TemporaryDirectory(dir=dest.parent) as folder:
        out = Path(folder) / dest.name
        with source.open('rb') as stream:
            current = re.search(rb'\$ACADVER\s+1\s+AC1021\b', stream.read(8192))
        if current:
            shutil.copyfile(source, out)
        else:
            _save(source, out)
        shutil.copymode(source, out)
        os.replace(out, dest)


def normalize_output(path):
    """只用于本批输出目录，跳过已经是 AC1021 的文件。"""
    path = Path(path)
    with path.open('rb') as stream:
        if re.search(rb'\$ACADVER\s+1\s+AC1021\b', stream.read(8192)):
            return
    copy_dxf(path, path)
