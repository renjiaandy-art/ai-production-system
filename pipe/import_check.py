"""项目导入提醒。复查用 cadenv/bin/python3 pipe/import_check.py 项目代号。"""
import argparse
import json
import os
import re
import tempfile
import math
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
NOTICE = '导入提醒：逐页读原图，逐件对明细。缺三维按图建实体，缺图从实体投影。补齐各标签页，列出缺项和待确认项后再交接。'
REVIEW = [
    '对客户原图、修改通知和 BOM 逐页核版次、件号、材料、数量。缺图缺尺寸列明原因，不猜数。',
    '核对三维实体和装配方向，顶部朝上。检查干涉、孔轴和标准件数量，区分运输固定和正式安装。',
    '折弯件按工艺建连续带圆角的截面，再拉伸、开孔。核折向、内外圆角、展开尺寸和折弯系数。',
    '用实体投影核生产图。沿用客户图框，统一 A3，细蓝尺寸线，圈出放大节点，R 角标在节点内，标注有数值且不重叠。',
    '孔位图用红线标定位边和零点，写清 X 从左往右量、Y 从下往上量到孔中心，缺口和斜边另说明。',
    '用已知尺寸实测 CAD 模型空间和下料 DXF 为毫米 1:1，核孔径、孔位、封闭轮廓。定位线、划线和折线不得作切割线。',
    '按项目确认材料代用、钢带下料、余量和拼焊方案。核工艺卡、加工分类、设备能力和材料请购。',
    '逐一打开 BOM、三维、原图、生产图、下料、工艺、问题和进度等适用页面，试下载合并图、STEP 和整包。未排产不虚填进度。',
    '补齐后重查。把无法确认的件号、原因和处理建议写入问题清单。文件检查不代替工艺签审，不自动下发生产。'
]


def start():
    print(NOTICE, flush=True)


def load(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def has(path):
    return path.is_file() and path.stat().st_size > 0


def valid_code(code):
    return bool(re.fullmatch(r'[A-Za-z0-9_-]{1,80}', code or ''))


def locate(home, code):
    home = Path(home)
    if not valid_code(code):
        raise ValueError('无效的项目代号')
    live = home/'web/d'/code
    candidates = [home/'projects'/code]
    for file in (home/'jobs').glob('*/status.json'):
        s = load(file, {})
        if s.get('code') == code and s.get('state') == 'done':
            root = file.parent/'build/projects'/code if s.get('version') == 2 else file.parent
            candidates.append(root)
    marker = load(live/'import-batch.json',{})
    if marker.get('job'):
        job = marker['job']
        if not re.fullmatch('[A-Za-z0-9_-]{1,150}',job):
            raise ValueError('批次标识异常，请核对目录')
        candidates = [home/'jobs'/job/'build/projects'/code]
    if has(live/'book.json'):
        data = (live/'book.json').read_bytes()
        for root in candidates:
            src = root/'mes/web/d'/code/'book.json'
            if has(src) and src.read_bytes() == data:
                return root, live
    # Never combine a new live BOM with unrelated drawings from an old import.
    if (not marker and len(candidates)==1 and candidates[0].is_dir()
            and not (candidates[0]/'mes/web/d'/code/'book.json').exists()):
        return candidates[0], live
    raise ValueError('无法确定对应的导入批次，请在命令行指定 --root')


# PyMuPDF must not be used concurrently by the HTTP service's worker threads.
_audit_lock = threading.Lock()


def nodes(tree):
    yield tree
    for child in tree.get('kids',[]):
        yield from nodes(child)


def link_drawings(root, code):
    """只在准备区中关联同一生产图的配套文件。下料资格不由文件名决定。"""
    root = Path(root)
    prod = root/'out/prod'/code
    path = root/'mes/web/d'/code/'book.json'
    book = load(path,{})
    if book.get('code') != code or not isinstance(book.get('tree'),dict):
        return 0
    if book.get('cutRelease') or (path.parent/'cut-release.json').exists():
        return 0
    changes = 0
    for node in nodes(book['tree']):
        if node.get('blockCut') or node.get('releaseExcluded'):
            continue                                    # 停发件不自动登记，避免带出旧图
        for f in (node.get('prod') or {}).get('files',[]):
            stem = f.get('f','')
            if not stem or Path(stem).name != stem or not has(prod/(stem+'.pdf')):
                continue
            for label,ext in [('cad','_图.dxf'),('developed','_展开_图.dxf')]:
                if label not in f and has(prod/(stem+ext)):
                    f[label] = True
                    changes += 1
    if changes:
        with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,delete=False) as out:
            json.dump(book,out,ensure_ascii=False,separators=(',',':'))
        os.replace(out.name,path)
    return changes


def mesh_faults(live, data):
    """mesh.bin 前段为 float32 坐标，后段为局部 uint32 三角形索引。"""
    parts = data.get('parts') or {}
    if not parts:
        return set()
    import numpy as np
    f, size = live/'mesh.bin',data.get('posBytes')
    if not has(f) or not isinstance(size,int) or size<12 or size%12 or f.stat().st_size<=size or f.stat().st_size%4:
        return set(parts)
    buf = np.memmap(f,mode='r',dtype='<u4')
    pos,idx = buf[:size//4].view('<f4'),buf[size//4:]
    bad=set()
    for key,bounds in parts.items():
        if not isinstance(bounds,list) or len(bounds)!=4 or not all(type(k)==int and k>=0 for k in bounds):
            bad.add(key)
            continue
        p,n,i,t = bounds
        if (not n or not t or p%3 or i%3 or p+3*n>len(pos) or i+3*t>len(idx)
                or not np.isfinite(pos[p:p+3*n]).all() or idx[i:i+3*t].max()>=n):
            bad.add(key)
    return bad


def groups(rows):
    rules = [
        ('数量或单位',r'数量|用量|计量|公斤','按原表单位核对单台用量和订单套数。'),
        ('三维装配',r'未装入|平铺|实例为空|装配关联','已有模型先核对件号和装配位置，平铺预览需补总装。'),
        ('实体和网格',r'三维|STEP|网格','按件号核对几何、可编辑实体和显示网格。'),
        ('客户原图',r'原图 PDF','补该图号原图，核对版次或代表图。'),
        ('生产图和 CAD',r'生产图|制图 CAD|幅面|生产 PDF','先查实体，再核对图框、A3 投影和同名 CAD。'),
        ('展开和下料',r'下料|展开|外形|折弯','核实展开、轮廓和孔位。仅有外形不能用于下料。'),
        ('工艺和 BOM',r'工艺|加工|清单|BOM|序号','核对层级、重复件号、路线及加工分类。')]
    out=[]
    for name,pattern,action in rules:
        hits=[r for r in rows if re.search(pattern,r)]
        if hits:
            out.append(dict(name=name,count=len(hits),action=action,example=hits[0][:108]))
    return sorted(out,key=lambda g:-g['count'])


SHEETS = {'A3': [297, 420], 'A2': [420, 594], 'A1': [594, 841], 'A0': [841, 1189]}


def sheet_size(book, spec):
    """生产项目统一 A3。工装开发评审项目可用更大的标准幅面，但必须登记，图纸要和登记一致。"""
    size = spec.get('size')
    return size if book.get('development') is True and not book.get('cutRelease') and size in SHEETS else 'A3'


def reference_only(book, node):
    """工装开发项目里的试装对照件不另出生产图，客户原图仍然必须有（在别处检查）。"""
    return bool(book.get('development') is True and not book.get('cutRelease') and node.get('noDemand') is True
                and node.get('releaseExcluded') is True and node.get('rt') == ['REF'])


def audit(root, code, live):
    with _audit_lock:
        r = _scan(root, code, live)
        r['groups'] = groups(r['missing'])
        return r


def _scan(root, code, live):
    if not valid_code(code):
        raise ValueError('无效的项目代号')
    root, live = Path(root), Path(live)
    prod, originals = root/'out/prod'/code, root/'out/drawing'/code
    missing, review = [], []
    report = dict(code=code, checked=datetime.now().isoformat(timespec='seconds'),
                  missing=missing, review=review, manual=REVIEW, nodes=0)
    book = load(live/'book.json') or {}
    if book.get('code') != code or not book.get('tree'):
        missing.append('项目 BOM 目录缺失、损坏或代号不符，请先重建 book.json')
        return report
    if '签审' in str(book.get('status')) or not (live/'cut-release.json').exists() and '_src' in str(root):
        import shop_rules                                   # 本厂默认做法，见 knowledge/shop-defaults.md
        missing.extend('本厂做法 · '+x for x in shop_rules.check(book))
        if (live/'stp').is_dir():                             # 每件的位置要和客户总图叠得上
            import asm_check
            missing.extend('总装位置 · '+x for x in asm_check.verdict(live))
    release = None
    if book.get('cutRelease') or (live/'cut-release.json').exists():
        from cut_release import checked_release
        try:
            release = checked_release(root, code, live, book)
        except Exception as err:
            missing.append('生产下发校验未通过 ' + str(err))
    geo = load(live/'geo.json') or {}
    mesh_data = load(live/'mesh.json') or {}
    mesh = mesh_data.get('parts', {})
    invalid = mesh_faults(live,mesh_data)
    if invalid:
        missing.append('三维网格有 %d 处索引越界、坐标异常或数据缺失，请重新生成本批 mesh.json 和 mesh.bin：%s' %
                       (len(invalid),'、'.join(sorted(invalid)[:4])))
    scene = load(live/'inst.json') or {}
    inst = scene.get('inst', [])
    if scene.get('mode')=='tray':
        missing.append('当前是零件平铺预览，尚未建立真实总装')
    for x in load(live/'dxf_index.json',[]) or []:
        if x.get('cls') in ('D','B','C'):
            row = '%s 下料图 %s 级 · %s' % (x.get('pn',''),x['cls'],x.get('flag') or '核实来源及孔位')
            (missing if x['cls']=='D' else review).append(row)
    origin = (load(root/'work'/(code+'.json')) or {}).get('root',{})
    source_by_path = {n.get('path'):n for n in nodes(origin) if n.get('path')}
    independent = defaultdict(list)
    for row in scene.get('transport') or []:
        if isinstance(row, list) and len(row) >= 2 and isinstance(row[0], str):
            independent[str(row[1])].append(row[0])
        else:
            missing.append('运输件关联数据不完整')
    for parent, rows in (scene.get('loc') or {}).items():
        for row in rows:
            if isinstance(row, list) and len(row) >= 2 and isinstance(row[0], str):
                path = str(row[1])
                if path.startswith(parent + '.'):
                    independent[path].append(row[0])
    placed = defaultdict(list)
    for item in inst:
        if not isinstance(item,list) or len(item)<2 or not isinstance(item[0],str):
            missing.append('装配关联数据不完整，请检查 inst.json')
            continue
        placed[str(item[1])].append(item[0])
        if not geo.get(item[0]):
            missing.append('装配实例 %s 指向不存在的三维几何 %s' % (item[1],item[0]))
    if not geo or not inst:
        missing.append('整机三维几何或装配实例为空')
    issues = load(live/'issues.json')
    if not isinstance(issues, list):
        missing.append('问题清单缺失或格式异常，已核无问题可用空列表')
    else:
        for item in issues:
            if isinstance(item, dict) and item.get('title'):
                review.append('问题清单 · '+str(item['title']))
    for reason in load(root/'source-review.json',[]) or []:
        (missing if '下料 DXF 待核' in reason else review).append(reason)
    if book.get('draft'):
        review.append('工艺路线含草稿，核对加工分类和进度页是否可用')
    for file in ['BOM_'+code+'.xlsx', code+'_黑湖BOM_有层级.xlsx', code+'_全部图纸.pdf', code+'_全部资料.zip']:
        if not has(live/file):
            missing.append('项目资料缺少 '+file)
    try:
        from hh_quality import check_export
        check_export(live,code,archive=True)
    except Exception as exc:
        missing.append('黑湖和工序表未通过核对 '+str(exc)[:180])
    payload = load(root/'work'/(code+'_payloads.json')) or []
    all_rows = [r['part_no'] for a in payload for r in a.get('parts',[]) if r.get('part_no')]
    if len(all_rows)!=len(set(all_rows)):
        missing.append('加工清单零件编号重复，无法唯一关联')
    parts = {r['part_no']:r for a in payload for r in a.get('parts', []) if r.get('part_no')}
    if not parts:
        missing.append('加工分类和工艺清单为空，请核对零件导入数据')
    pending_routes = []
    refs = set()
    seen = set()
    need_cut = False
    try:
        import fitz
    except ImportError:
        fitz = None
        review.append('未安装 PDF 检查模块，需人工核对 A3 幅面和展开页')

    def file_ok(folder, file):
        return bool(file and Path(file).name == file and has(folder/file))

    def model(keys, errors):
        for key in set(keys):
            if not geo.get(key):
                errors.append('缺三维几何')
                continue
            for body in geo[key]:
                if body.get('type') != 'mesh':
                    continue
                if body.get('m') not in mesh or not has(live/'mesh.bin'):
                    errors.append('三维显示网格缺失')
                elif body.get('m') in invalid:
                    errors.append('三维显示网格损坏')
                step = body.get('step')
                if not step or Path(step).parts[:2] != (code, 'stp') or '..' in Path(step).parts or not has(live.parent/step):
                    errors.append('缺可编辑 STEP 实体，不能只留网格')

    def walk(o, parent_dw=None):
        nonlocal need_cut
        p, kids = str(o.get('p', '')), o.get('kids') or []
        raw = o.get('c') == 'raw' and not o.get('k') and not o.get('pn') and bool(p)
        if o.get('c')=='skip' and not kids:
            review.append('件 %s 为说明行，核对是否包含采购或加工实物' % p)
            return
        if raw and not kids:
            return  # 原料行不重复要求零件图和三维
        report['nodes'] += 1
        tag = '件 '+p if p else '总装'
        tag += ' '+str(o.get('n') or '')+' · '
        errors = []
        if not o.get('n'):
            errors.append('缺名称')
        if p in seen:
            errors.append('BOM 序号重复')
        seen.add(p)
        buy = o.get('k') in ('standard','purchased') or o.get('c') in ('std','buy')
        leaf = not any(x.get('k') or x.get('pn') or x.get('c') != 'raw' for x in kids)
        if p:
            pn = o.get('pn')
            if not pn or not o.get('k') or not o.get('cat'):
                errors.append('缺零件编号或加工分类')
            if not o.get('rt'):
                errors.append('缺工艺路线或采购方式')
            if pn:
                refs.add(pn)
                row = parts.get(pn)
                if not row:
                    errors.append('未关联加工清单')
                elif row.get('excluded') or not row.get('route'):
                    pending_routes.append(p)
            try:
                qty = float(o.get('tq',o.get('q',0)))
            except (TypeError, ValueError):
                qty = 0
            src = source_by_path.get(p,{})
            unit = str(o.get('uom') or src.get('uom') or '').upper()
            weight = buy and unit == 'KG' and bool(re.search('凡士林|vaseline',str(o.get('n'))+' '+str(src.get('name')),re.I))
            if not math.isfinite(qty) or qty<=0:
                errors.append('缺有效数量')
            elif pn and parts.get(pn,{}).get('qty') is not None:
                value = parts[pn]['qty']
                if not math.isclose(float(value),qty,rel_tol=1e-8,abs_tol=1e-9):
                    errors.append('BOM 用量 %g %s，加工清单 %s，请核对计量单位' % (qty,unit,value))
            if leaf:
                keys = placed.get(p,[])
                if independent.get(p):
                    model(independent[p], errors)
                    if not keys:
                        keys = independent[p]
                        review.append(tag+'独立装配或运输件，未计入运行总装，请核对用途')
                    else:
                        review.append(tag+'同时出现在运行和独立装配中，请核对是否重复')
                # 唯一毛坯与上级零件合并展示时，装配实例可能挂在毛坯路径。
                if not keys and o.get('g') and len(kids)==1 and kids[0].get('c')=='raw' and not kids[0].get('pn'):
                    keys = placed.get(str(kids[0].get('p')),[])
                if not weight and not keys:
                    local = (scene.get('loc') or {}).get(p, [])
                    if local:
                        model([row[0] for row in local if isinstance(row, list) and row], errors)
                        errors.append('仅有单件预览，未装入总装，需核实安装位置')
                    elif pn and geo.get(pn):
                        errors.append('已有零件三维，未装入总装')
                        model([pn], errors)
                    elif o.get('g'):
                        errors.append('三维标记存在，未找到装配关联')
                    else:
                        errors.append('缺三维模型')
                elif keys and not o.get('g'):
                    errors.append('装配关联存在，但 BOM 未标记三维')
                model(keys, errors)
                if keys and not weight and qty != len(keys):
                    review.append(tag+'BOM 数量 %g，三维实例 %d，请核对拆件或漏装' % (qty,len(keys)))
                if not buy and not (o.get('material') or o.get('stock') or o.get('sp')):
                    errors.append('缺材料规格，请核对请购')
        elif not kids:
            errors.append('未展开 BOM 明细')
        dw = o.get('dw') or o.get('dwr') or parent_dw
        if not buy:
            if not dw or not file_ok(originals, str(dw)+'.pdf'):
                errors.append('缺对应原图 PDF 或图号关联')
            spec = o.get('prod') or {}
            files = spec.get('files') or []
            if not files and not reference_only(book, o):
                errors.append('缺生产图，按实体投影补图')
            routes = set(o.get('rt') or [])
            bend = 'BEND' in routes or spec.get('kind') in ('bend','bent')
            cutting = bool(routes & {'LASER','TUBE','PLASMA','FLAME','PUNCH'}) or bend
            has_cut = developed = False
            for f in files:
                stem = f.get('f') or ''
                pdf = stem+'.pdf'
                if not file_ok(prod, pdf):
                    errors.append('缺生产图 '+pdf)
                elif fitz:
                    try:
                        with fitz.open(prod/pdf) as doc:
                            size = sheet_size(book, f)
                            if not len(doc) or any(max(abs(a*25.4/72-b) for a,b in zip(sorted((page.rect.width, page.rect.height)),SHEETS[size]))>1 for page in doc):
                                errors.append('幅面异常，核 '+size+' '+pdf)
                            # CAD previews may silently lose CJK text on clients without the matching CMap.
                            if any(ft[1] in ('n/a','') and ft[2]=='Type0' and re.search(r'Uni(?:GB|CNS|JIS|KS)|GBK|GB-EUC|B5pc|ETen',ft[5] or '') for pg in doc for ft in pg.get_fonts()):
                                review.append(tag+'未嵌入东亚字体，需嵌入字形并在网页核对中文、图框和符号 '+pdf)
                            if f.get('developed') and len(doc)<2:
                                review.append(tag+'核对单页是否包含展开图 '+pdf)
                    except Exception:
                        errors.append('生产 PDF 无法读取 '+pdf)
                if (not release or book.get('cadSet')) and not file_ok(prod, stem+'_图.dxf'):
                    errors.append('缺制图 CAD '+stem+'_图.dxf')
                elif (not release or book.get('cadSet')) and not f.get('cad'):
                    review.append(tag+'核对制图 CAD 下载入口 '+stem)
                if f.get('developed') or '展开' in str(f.get('label','')):
                    developed = True
                    if f.get('developed') and not file_ok(prod, stem+'_展开_图.dxf'):
                        errors.append('缺展开 CAD '+stem)
                if f.get('cut',cutting) and not f.get('nodxf'):
                    need_cut = True
                    if file_ok(prod, stem+'.dxf'):
                        has_cut = True
                    else:
                        errors.append('缺下料 DXF '+stem)
            if cutting and not has_cut and not (release and o.get('releaseExcluded')):
                errors.append('无可用下料图')
            if bend and release and has_cut and not developed:
                review.append(tag+'核对生产 PDF 的折弯方向、定位和展开尺寸')
            elif bend and not developed:
                available = any(file_ok(prod,(f.get('f') or '')+'_展开_图.dxf') for f in files)
                errors.append('已有展开 CAD，未关联' if available else '缺折弯展开图')
            for warning in spec.get('warn') or []:
                review.append(tag+str(warning))
        if errors:
            missing.append(tag+'、'.join(dict.fromkeys(errors)))
        for child in kids:
            walk(child, dw)

    walk(book['tree'])
    if pending_routes:
        review.append('清单中仅有草稿、无正式路线或被排除，请核对分类和进度页。件号 '+'、'.join(pending_routes))
    for pn in sorted(set(parts)-refs):
        review.append('加工清单未在 BOM 匹配到 '+pn)
    if need_cut and not has(live/(code+'_下料图DXF.zip')):
        missing.append('缺下料 DXF 合集')
    if not release and not book.get('cutRelease') and not (live/'cut-release.json').exists():
        from cut_output import verify_exports
        try:
            verify_exports(root,code,live,book)
        except Exception as error:
            if not any('缺下料 DXF' in message for message in missing):
                missing.append('下料 DXF 1:1 或导出包校验未通过 '+str(error))
    report['review'] = list(dict.fromkeys(review))
    return report


def summary(r):
    if r.get('failure'):
        return '资料检查未完成，请重查，不能按齐套交接'
    return '已查 %d 个节点，%d 条缺项，%d 条待核。仍需逐项人工复核。' % (r['nodes'],len(r['missing']),len(r['review']))


def render(r):
    lines = [r['code']+'  导入检查  '+r['checked'],summary(r)]
    if r.get('groups'):
        lines += ['', '按问题类型排查（同一件可有多项）']+['- %s %d 条。%s' % (g['name'],g['count'],g['action']) for g in r['groups']]
    for title,key in [('需补齐','missing'),('需确认','review'),('逐项人工复核','manual')]:
        lines += ['',title]+['- [ ] '+x for x in r[key]]
    return '\n'.join(lines)+'\n'


def finish(root, code, live, emit=print, extra=None):
    try:
        report = audit(root, code, live)
        if extra:
            report['missing'].extend(extra)
            report['groups']=groups(report['missing'])
        path = Path(root)/'work'/(code+'_导入检查.md')
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,delete=False) as out:
            out.write(render(report))
        os.replace(out.name,path)
        emit(render(report)+'\n检查单 '+str(path))
    except Exception as exc:
        report = dict(code=code, failure=True, nodes=0, missing=['检查失败，请重新运行资料检查'],review=[],manual=REVIEW)
        emit(summary(report)+' '+repr(exc))
    report['summary'] = summary(report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=NOTICE)
    parser.add_argument('code')
    parser.add_argument('--root', type=Path, help='指定导入批次工作目录')
    args = parser.parse_args()
    if not valid_code(args.code):
        parser.error('无效代号')
    root, live = (args.root, args.root/'mes/web/d'/args.code) if args.root else locate(HOME,args.code)
    result = finish(root,args.code,live)
    raise SystemExit(2 if result.get('failure') else int(bool(result['missing'])))
