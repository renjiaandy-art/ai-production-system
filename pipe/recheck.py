"""成品包独立回读：从“全部资料.zip”解压后重新实测，不使用生成过程中的任何中间量。只读，不改项目。

用法：cadenv/bin/python3 pipe/recheck.py 项目代号 [更多代号]
"""
import json
import re
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from cut_output import _files, digest, inspect_cut, require

HOME = Path(__file__).resolve().parents[1]


_NUM = r'(?:\d+(?:\.\d*)?|\.\d+)'
_TOL = rf'(?:±\s*{_NUM}|[+-]\s*{_NUM}(?:\s*/?\s*(?:[+-]\s*{_NUM}|0))?|0\s*/?\s*-\s*{_NUM})'


def nominal(label):
    """仅取可唯一识别的名义值。不拿孔数、公差或多个候选值凑数。"""
    text = re.sub(r'%%[cC]', 'Ø', label.strip()).replace('−','-').replace('＋','+').replace('+/-','±')
    text = re.sub(r'^\s*\d+\s*(?:[xX×*]|-(?=\s*[Ø⌀Φφ]))\s*','',text)
    text = re.sub(r'(?<=\d)\s*[HhGgFfJjKkMmPp]\d{1,2}\b','',text)
    text = re.sub(r'\s*(?:mm|毫米)\b','',text,flags=re.I)
    text = re.sub(rf'\(\s*({_TOL})\s*\)',r' \1',text)
    # 堆叠公差在不同 CAD 中可能是分行文字。
    match = re.fullmatch(rf'[^\d.+±-]*({_NUM})\s*(?:{_TOL})?[^\d.+±-]*', text)
    return match[1] if match else None


_PITCH = re.compile(rf'\s*([1-9]\d*)\s*[×xX*]\s*({_NUM})\s*=\s*({_NUM})\s*(?:mm|毫米)?\s*')


def _array_ok(model, q, count, pitch, span):
    """用尺寸界线定位实际孔心。错排时用正交尺寸限定同一孔阵，逐排检查。"""
    from collections import defaultdict
    if q.dimtype not in (0,1) or pitch <= 0 or abs(count*pitch-span)>1e-6:
        return False
    p, end = q.dxf.defpoint2, q.dxf.defpoint3
    if q.dimtype == 1:
        if p.isclose(end): return False
        u = (end-p).normalize()
    else:
        u = type(p).from_deg_angle(q.dxf.get('angle',0))
    v = u.orthogonal()
    lo,hi = sorted((p.dot(u),end.dot(u)))
    eps = 1e-5
    if abs(hi-lo-span)>eps: return False
    groups = defaultdict(list)
    for h in model.query('CIRCLE'):
        if h.dxf.layer in ('NODE','DIM','FRAME','CENTER','LEAD'): continue
        a,b = h.dxf.center.dot(u), h.dxf.center.dot(v)
        if lo-eps<=a<=hi+eps:
            groups[round(h.dxf.radius,6)].append((a,b))
    def series(values,n,step):
        return len(values)==n+1 and all(abs(b-a-step)<eps for a,b in zip(values,values[1:]))
    edge = p.dot(v)
    # 找共角的另一道孔距标注，不拿远处无关的孔排凑数。
    for other in model.query('DIMENSION'):
        if other is q or other.dimtype not in (0,1): continue
        expr = _PITCH.fullmatch(other.dxf.get('text',''))
        if not expr: continue
        a,b = other.dxf.defpoint2, other.dxf.defpoint3
        if (abs((b-a).dot(u))>eps or min(abs(a.dot(u)-k) for k in (lo,hi))>eps
                or min(abs(c.dot(v)-edge) for c in (a,b))>eps): continue
        low,high = sorted((a.dot(v),b.dot(v)))
        n2,s2 = int(expr[1]),float(expr[2])
        for pts in groups.values():
            field = [(x,y) for x,y in pts if low-eps<=y<=high+eps]
            if not field: continue
            def rows_ok(points,nx,px,ny,py):
                rows = defaultdict(list)
                for x,y in points: rows[round(y,6)].append(x)
                ys = sorted(rows)
                if not series(ys,ny,py):return False
                # 齐排均为 nx+1 孔。交错排的相邻排可少一孔，隔排同列。
                patterns = [sorted(rows[y]) for y in ys]
                full = next((row for row in patterns if len(row)==nx+1),None)
                if full is None:return False
                for i,row in enumerate(patterns):
                    if len(row) not in (nx,nx+1) or not series(row,len(row)-1,px): return False
                    # 少一孔的交错排必须内缩，不能把齐排端部漏孔判作错排。
                    if len(row)==nx and not (row[0]>full[0]+eps and row[-1]<full[-1]-eps): return False
                    if i>=2 and (len(row)!=len(patterns[i-2]) or abs(row[0]-patterns[i-2][0])>eps):return False
                return True
            if (abs(min(x for x,y in field)-lo)<eps and abs(max(x for x,y in field)-hi)<eps
                    and abs(min(y for x,y in field)-low)<eps and abs(max(y for x,y in field)-high)<eps
                    and (rows_ok(field,count,pitch,n2,s2) or
                         rows_ok([(y,x) for x,y in field],n2,s2,count,pitch))):
                return True
        return False
    for pts in groups.values():
        xs = sorted(x for x,y in pts if abs(y-edge)<eps)
        if series(xs,count,pitch) and abs(xs[0]-lo)<eps and abs(xs[-1]-hi)<eps:
            return True
    return False


def dimensions(path, unreadable=None):
    """按实测几何核对制图尺寸。无法明确解释的文字或尺寸类型单列。"""
    import ezdxf
    done, bad = 0, []
    doc = ezdxf.readfile(path)
    if doc.dxfversion != 'AC1021' or doc.units != 4:
        bad.append(path.name+' 非 2007 毫米制图')
    if any(v is not None and abs(v-1) > 1e-9 for v in [doc.header.get('$DIMLFAC', 1), *(s.dxf.dimlfac for s in doc.dimstyles)]):
        bad.append(path.name+' 标注倍率不是 1')
    for q in doc.modelspace().query('DIMENSION'):
        own = q.override().get('dimlfac', 1)
        if own is not None and abs(own-1) > 1e-9:
            bad.append(path.name+' 有标注单独改了倍率')
            continue
        texts = [e for e in q.virtual_entities() if e.dxftype() in ('MTEXT', 'TEXT')]
        raw = ' '.join(e.plain_text() for e in texts)
        expr = _PITCH.fullmatch(raw)
        if expr:
            done += 1
            if not _array_ok(doc.modelspace(),q,int(expr[1]),float(expr[2]),float(expr[3])):
                bad.append(path.name+' 孔距、间隔数或实测总长不符 '+raw)
            continue
        label = nominal(raw) if q.dimtype in (0,1,2,3,4,5) else None
        if not label:
            msg = path.name+' 无法解析标注 '+(raw[:80] or '无文字')
            (unreadable if unreadable is not None else bad).append(msg)
            continue
        shown = float(label)
        real = abs(q.get_measurement())                 # 直接比模型距离，不乘标注倍率
        places = len(label.split('.')[1]) if '.' in label else 0
        done += 1
        if abs(real-shown) > .5*10**-places+1e-6:
            bad.append('%s 标注 %s，实测 %.4f' % (path.name, label, real))
    return done, bad


def profile_digest(path):
    """比对签审图元，跳过保存时间、句柄等非几何文件信息。"""
    import ezdxf
    from dxf2007 import fingerprint
    data = fingerprint(ezdxf.readfile(path))
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def recheck(archive, book, prod, registered=None):
    """指纹优先：有登记指纹的必须是同一个文件，换孔、换版都会报出。先按登记的文件名对应，早期项目没有登记名称时按文件内容对应。没有登记尺寸的只能查单位、比例和轮廓闭合，单独计数。"""
    r = dict(cuts=0, unsized=0, unsigned=0, dims=0, unreadable=0, unknown=[], faults=[])
    import site_rules
    profiles = dict(site_rules.verify(book.get('code','')).get('cut_profiles',{}))
    with TemporaryDirectory() as td, zipfile.ZipFile(archive) as z:
        require(z.testzip() is None, '压缩包损坏')
        names = [i.filename.casefold() for i in z.infolist() if not i.is_dir()]
        require(len(names)==len(set(names)), '压缩包文件名重复')
        if registered is not None:
            for folder, files in zip(('01_生产图纸','06_制图CAD'), registered):
                prefix = book['code']+'/'+folder+'/'
                actual = {i.filename for i in z.infolist() if not i.is_dir() and i.filename.startswith(prefix)}
                require(actual=={prefix+n for n in files}, folder+' 归属或文件清单不符')
                for name, file in files.items():
                    require(hashlib.sha256(z.read(prefix+name)).hexdigest()==digest(file), name+' 入包后指纹不符')
        for i in z.infolist():
            require(not i.filename.startswith('/') and '\\\\' not in i.filename and '..' not in Path(i.filename).parts,
                    '压缩包路径异常')
            if i.filename.lower().endswith('.dxf') and ('/02_下料图DXF/' in i.filename or '/06_制图CAD/' in i.filename):
                z.extract(i, td)
        found = list(Path(td).glob('*/02_下料图DXF/*'))
        if not found and any(_files(book['tree'])):
            return None                                 # 早期包没有标准下料目录
        names, hashes, used = {p.name.casefold(): p for p in found}, {digest(p): p for p in found}, set()
        for node, f in _files(book['tree']):
            if node.get('blockCut') or node.get('releaseExcluded'):
                continue
            require(Path(f['f']).name==f['f'] and '\\' not in f['f'], '下料文件名异常')
            own = Path(prod)/(f['f']+'.dxf')
            name = f.get('releaseName') or f.get('cutName')
            p = names.get(name.casefold()) if name else (hashes.get(digest(own) if own.is_file() else None) or names.get(own.name.casefold()))
            if p is None:
                r['faults'].append('包内找不到对应下料图 '+f['f'])
                continue
            require(p not in used, '下料图重复关联')
            used.add(p)
            signed = f.get('cutHash') or f.get('cutDigest')
            if signed and digest(p) != signed:
                r['faults'].append(p.name+' 与登记的文件指纹不符')
                continue
            r['unsigned'] += not signed
            try:
                same = Path(td)/(f['f']+'.dxf')          # 孔标按原编号登记，核对时用原编号
                shutil.copyfile(p, same)
                inspect_cut(same, f.get('cutSize'), marks=f.get('marks'), project=book.get('code'))
                approved = profiles.pop(f['f'],None)
                if approved:
                    require(f.get('qty')==approved['qty'] and profile_digest(same)==approved['geometry'],
                            '与本批签审图的轮廓、孔位或数量不符')
                r['cuts' if f.get('cutSize') else 'unsized'] += 1
            except Exception as exc:
                r['faults'].append('%s %s' % (p.name, exc))
        r['faults'] += ['包内有未登记的下料图 '+p.name for p in found if p not in used]
        r['faults'] += ['缺本批签审下料图 '+stem for stem in sorted(profiles)]
        for p in Path(td).glob('*/06_制图CAD/*'):
            try:
                n, bad = dimensions(p, r['unknown'])
            except Exception as exc:
                r['faults'].append(p.name+' 回读失败 '+str(exc))
                continue
            r['dims'] += n
            r['faults'] += bad
    r['unreadable'] = len(r['unknown'])
    return r


def validate(archive, book, prod, registered):
    r = recheck(archive, book, prod, registered)
    require(r is not None, '未能回读下料包')
    require(not (r['faults'] or r['unsized'] or r['unsigned'] or r['unreadable']),
            '出包复核未通过，缺尺寸 %d，缺指纹 %d，无法解析 %d，错误 %d。%s' %
            (r['unsized'],r['unsigned'],r['unreadable'],len(r['faults']),
             '、'.join((r['faults']+r['unknown'])[:5])))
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
        failed += bool(r['faults'] or r['unsized'] or r['unsigned'] or r['unreadable'])          # 缺尺寸或指纹的不能算通过
        print('%s 下料图 %d 张与登记尺寸一致，未核：%d 张没有登记尺寸、%d 张没有登记指纹，制图标注 %d 处已核对，问题 %d 项' % (code, r['cuts'], r['unsized'], r['unsigned'], r['dims'], len(r['faults'])))
        print('  无法解析 %d 处，未计入已核' % r['unreadable'])
        for x in (r['faults']+r['unknown'])[:20]:
            print('  ', x)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
