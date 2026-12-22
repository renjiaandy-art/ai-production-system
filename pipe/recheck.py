"""成品包独立回读：从“全部资料.zip”解压后重新实测，不使用生成过程中的任何中间量。只读，不改项目。

用法：cadenv/bin/python3 pipe/recheck.py 项目代号 [更多代号]
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from cut_output import _files, digest, inspect_cut, require

HOME = Path(__file__).resolve().parents[1]


def dimensions(path):
    """制图 CAD 的线性标注：图上数字必须等于实测几何。返回 (核对数, 不符清单)。"""
    import ezdxf
    done, bad = 0, []
    doc = ezdxf.readfile(path)
    if any(v is not None and abs(v-1) > 1e-9 for v in [doc.header.get('$DIMLFAC', 1), *(s.dxf.dimlfac for s in doc.dimstyles)]):
        bad.append(path.name+' 标注倍率不是 1')
    for q in doc.modelspace().query('DIMENSION'):
        own = q.override().get('dimlfac', 1)
        if own is not None and abs(own-1) > 1e-9:
            bad.append(path.name+' 有标注单独改了倍率')
            continue
        if q.dimtype not in (0, 1):
            continue
        texts = [e for e in q.virtual_entities() if e.dxftype() in ('MTEXT', 'TEXT')]
        if len(texts) != 1:
            continue
        label = texts[0].plain_text() if texts[0].dxftype() == 'MTEXT' else texts[0].dxf.text
        try:
            shown = float(label)
        except ValueError:
            continue                                    # 带前后缀或公差的文字由人工核图
        real = abs(q.get_measurement())                 # 直接比模型距离，不乘标注倍率
        places = len(label.split('.')[1]) if '.' in label else 0
        done += 1
        if abs(real-shown) > .5*10**-places+1e-6:
            bad.append('%s 标注 %s，实测 %.4f' % (path.name, label, real))
    return done, bad


def recheck(archive, book, prod):
    """指纹优先：有登记指纹的必须是同一个文件，换孔、换版都会报出。先按登记的文件名对应，早期项目没有登记名称时按文件内容对应。没有登记尺寸的只能查单位、比例和轮廓闭合，单独计数。"""
    r = dict(cuts=0, unsized=0, unsigned=0, dims=0, faults=[])
    with TemporaryDirectory() as td, zipfile.ZipFile(archive) as z:
        require(z.testzip() is None, '压缩包损坏')
        for i in z.infolist():
            if i.filename.lower().endswith('.dxf') and ('/02_下料图DXF/' in i.filename or '/06_制图CAD/' in i.filename):
                z.extract(i, td)
        found = list(Path(td).glob('*/02_下料图DXF/*'))
        if not found and any(_files(book['tree'])):
            return None                                 # 早期包没有标准下料目录
        names, hashes, used = {p.name.casefold(): p for p in found}, {digest(p): p for p in found}, set()
        for node, f in _files(book['tree']):
            if node.get('blockCut') or node.get('releaseExcluded'):
                continue
            own = Path(prod)/(f['f']+'.dxf')
            p = names.get(str(f.get('cutName') or '').casefold()) or hashes.get(digest(own) if own.is_file() else None) or names.get(own.name.casefold())
            if p is None:
                r['faults'].append('包内找不到对应下料图 '+f['f'])
                continue
            used.add(p)
            signed = f.get('cutHash') or f.get('cutDigest')
            if signed and digest(p) != signed:
                r['faults'].append(p.name+' 与登记的文件指纹不符')
                continue
            r['unsigned'] += not signed
            try:
                same = Path(td)/(f['f']+'.dxf')          # 孔标按原编号登记，核对时用原编号
                shutil.copyfile(p, same)
                inspect_cut(same, f.get('cutSize'), marks=f.get('marks'))
                r['cuts' if f.get('cutSize') else 'unsized'] += 1
            except Exception as exc:
                r['faults'].append('%s %s' % (p.name, exc))
        r['faults'] += ['包内有未登记的下料图 '+p.name for p in found if p not in used]
        for p in Path(td).glob('*/06_制图CAD/*'):
            n, bad = dimensions(p)
            r['dims'] += n
            r['faults'] += bad
    return r


def main(codes):
    failed = 0
    for code in codes:
        live = HOME/'web/d'/code
        archive = live/(code+'_全部资料.zip')
        if not archive.is_file():
            print(code, '未核：没有一键导出包')
            failed += 1
            continue
        r = recheck(archive, json.loads((live/'book.json').read_text(encoding='utf8')), HOME/'projects'/code/'out/prod'/code)
        if r is None:
            print(code, '未核：早期包格式，没有标准下料目录')
            failed += 1
            continue
        failed += bool(r['faults'] or r['unsized'] or r['unsigned'])          # 缺尺寸或指纹的不能算通过
        print('%s 下料图 %d 张与登记尺寸一致，未核：%d 张没有登记尺寸、%d 张没有登记指纹，制图标注 %d 处已核对，问题 %d 项' % (code, r['cuts'], r['unsized'], r['unsigned'], r['dims'], len(r['faults'])))
        for x in r['faults'][:20]:
            print('  ', x)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
