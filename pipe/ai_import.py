"""没有标准物料表的客户原图：模型读图 → 脚本建 BOM、实体、下料图、生产图、工艺和问题清单（准备区）。
用法: cadenv/bin/python3 ai_import.py <资料目录> <项目代号>    由 import_batch 调用
两份独立读数一致且重量相符的零件才出下料图。对不上的零件锁住下料，原因逐条写进问题清单。总装位置见 ai_asm，定不了才平铺。"""
import concurrent.futures as cf
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_asm
import ai_geom as geom
import ai_parts
import ai_pose
import ai_read
import ai_sheet
import ai_steel
import ai_thick
import ai_weld
import import_source as source

STATUS = 'AI 读图自动生成 · 待 RJ 签审 · 禁止投产'
RAWSEC = {'ibeam': 'channel', 'square': 'bar'}              # 台账没有的截面归到相近类别，名称里写明


def key(no):
    return re.sub(r'[\s_]', '', str(no or '')).upper()


def plain(s, n=80):
    """图纸字体没有的符号换成能显示的写法"""
    for a, b in (('Ⓜ', '(M)'), ('Ⓛ', '(L)'), ('Ⓟ', '(P)'), ('⌀', 'Ø'), ('∅', 'Ø'), ('⊥', '垂直度 '), ('⏥', '平面度 '), ('⌖', '位置度 '), ('≤', '不大于 '), ('≥', '不小于 '), ('−', '-'), ('–', '-')):
        s = str(s).replace(a, b)
    return s[:n]


def safe(no):
    return re.sub(r'[^A-Za-z0-9.\-]', '-', str(no).strip()).strip('-.')[:60]


def alias(no, docs):
    """清单里常写成“图号-版次”。去掉版次能对上图纸时按图纸图号"""
    k = key(no)
    m = re.fullmatch(r'(.+?)[-_/ ]?(?:REV\.?)?([A-Z]|\d{2})', k)
    return m[1] if k not in docs and m and m[1] in docs else k


STOCK = [10, 12, 14, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40, 42, 45, 48, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 125, 130, 140, 150, 160, 170, 180, 190, 200, 210, 220, 240, 250]


def collect(pages, reads, parts):
    """同一图号的多页合并成一份图纸资料"""
    docs, lists = {}, []
    for p, j, v in zip(pages, reads, parts):
        if j.get('type') == 'bom':
            lists.append((p, j))
        no = key(j.get('no'))
        if j.get('type') not in ('assembly', 'part') or not no:
            continue
        d = docs.setdefault(no, dict(no=str(j['no']).strip(), pages=[], reads=[], sheets=[], bom=[], part=None))
        d['pages'].append(p)
        d['reads'].append(j)
        d['sheets'].append((p, j))
        if v and (d['part'] is None or (v['ok'] and not d['part']['ok'])):
            d['part'] = v
    for p, j in lists:                                      # 同图号的明细页、零件图示页：拆件时一起看，细节常画在后面几页
        if key(j.get('no')) in docs and p.get('table') is None:
            docs[key(j['no'])]['sheets'].append((p, j))
    parents = {k for k, d in docs.items() if any(j.get('bom') for j in d['reads'])}
    for own, d in docs.items():
        # 同一总成有几页明细：以能分出下级部件、带版次的那页为主。其余页如果写的是同一批件，只拿来核对，绝不相加
        rank = sorted((i for i, j in enumerate(d['reads']) if j.get('bom')), key=lambda i: (
            -sum(alias(r.get('no'), docs) in parents-{own} for r in d['reads'][i]['bom']), not d['reads'][i].get('rev'), i))
        rows, seen = [], set()
        for i in rank:
            # 明细里写自己图号的那行不是下级件（零件图常这样填）
            mine = [r for r in d['reads'][i]['bom'] if r.get('kind') != 'ref' and (not key(r.get('no')) or alias(r.get('no'), docs) != own)]
            ids = {alias(r.get('no'), docs) or str(r.get('name')) for r in mine}
            deep = {alias(r.get('no'), docs) for k in seen if k in docs for q in docs[k]['reads'] for r in q.get('bom') or []}
            if rows and ids & (seen | deep):
                lists.append((d['pages'][i], d['reads'][i]))
                continue
            rows += mine
            seen |= ids
        if rows and all(re.fullmatch(r'\d{1,3}', str(r.get('item') or '').strip()) for r in rows):
            rows.sort(key=lambda r: int(r['item']))         # 按图上件号排，明细从下往上写的也排正
        d['bom'] = rows
        d['reads'] = [d['reads'][i] for i in rank]+[j for i, j in enumerate(d['reads']) if i not in rank]
        f = lambda k: next((x[k] for x in d['reads'] if x.get(k)), '')
        d.update({k: f(k) for k in ('name', 'name_zh', 'rev', 'material', 'mass_kg', 'finish', 'weld', 'family')})
    return docs, lists


def unpack(raw, docs, store, say, iss):
    """装配图里没有单独图纸的件，从总图拆出几何，当成零件图资料放进 docs"""
    jobs = []
    for no, d in list(docs.items()):
        if d['part'] and not d['bom']:
            continue
        rows = [r for r in d['bom'] if ai_parts.wanted(r, docs, alias)]
        if rows or (not d['bom'] and any(j.get('type') == 'assembly' for j in d['reads'])):
            jobs.append((no, d, rows))
    say('从总图拆零件 0/%d' % len(jobs))
    with cf.ThreadPoolExecutor(3) as ex:                    # 各张总图互不相干，同时拆
        runs = [ex.submit(ai_parts.explode, raw, d, rows, store, print) for _, d, rows in jobs]
        for i, _ in enumerate(cf.as_completed(runs), 1):
            say('从总图拆零件 %d/%d' % (i, len(jobs)))
    for run, (own, d, rows) in zip(runs, jobs):
        try:
            got, notes = run.result()
        except ai_read.Paused:
            raise
        except Exception as exc:                            # 一张图拆不出来，其他图照常
            print('拆件失败', d['no'], repr(exc)[:300])
            iss(d['no'], '【待确认】没能从总图拆出零件：'+d['no'], str(exc)[:300])
            continue
        if not d['bom']:
            d['bom'] = [g['row'] for g in got]
        else:                                               # 同一件号孔位不同的，按 9A、9B 分行
            split = {}
            for g in got:
                if g['row'].get('of'):
                    split.setdefault(g['row']['of'], []).append(g['row'])
            d['bom'] = [x for r in d['bom'] for x in split.get(ai_parts.norm(r.get('item')), [r])]
        for t in notes:
            iss(d['no'], '【待确认】总图有疑问：%s · %s' % (d['no'], t[:24]), t[:500])
        for g in got:
            row, v = g['row'], g['v']
            item = ai_parts.norm(row.get('item')) or str(d['bom'].index(row)+1)
            if v.get('std'):
                row.update(kind='std', qty=v['qty'])
                continue
            formal = ai_parts.own_number(row)
            label = str(row['no']).strip() if formal else '%s-%s' % (d['no'], item)
            if formal:
                v.update(ok=False, why=['明细里有正式图号，但资料里没有这张图。形状是按总图读的，只供三维参考，请补零件图']+v['why'], how='')
            if not v['sure']:
                iss(label, '【待确认】数量：%s %s' % (label, row.get('name_zh') or ''), '两遍读出的件数不同，明细栏写的是 %s，先按 %d 件。请核对。' % (row.get('qty'), v['qty']))
            row.update(no=label, qty=v['qty'], kind='make')
            r = v['read']
            zh = str(row.get('name_zh') or row.get('name') or '')
            zh = r.get('name_zh') or zh if not zh or 'GB' in zh.upper() else zh
            docs[key(label)] = dict(no=label, pages=[], reads=[r], sheets=[], bom=[], part=v, name=str(row.get('name') or zh), name_zh=zh[:40], rev='',
                                    material=r.get('material') or row.get('material') or d.get('material') or '', mass_kg=0, finish='', weld=False, family=r.get('family') or 'steel', out_of=d['no'])


def quantity(v):
    try:
        q = float(v)
        return q if math.isfinite(q) and q > 0 else None
    except (TypeError, ValueError):
        return None


def tree(code, name, docs, lists, iss):
    """明细表 → BOM 树。不成环、不漏图，数量读不到时按 1 并列入问题清单"""
    child = {alias(r.get('no'), docs) for d in docs.values() for r in d['bom']}
    tops = [k for k, d in docs.items() if k not in child] or list(docs)[:1]
    main = key(code) if key(code) in docs else ''
    if not main:
        asm = [k for k in tops if docs[k]['bom']]
        main = asm[0] if len(asm) == 1 else ''
    used = set()

    def node(row, path, chain):
        no, kind = alias(row.get('no'), docs), row.get('kind') or 'make'
        d = docs.get(no)
        if d:
            kind = 'make'
        q = quantity(row.get('qty'))
        label = (d or {}).get('no') or str(row.get('no') or row.get('name') or '').strip()
        if q is None:
            iss(label, '【待确认】数量没读到：'+label, '明细行 %s 的用量没有读出来，暂按 1 件。' % path)
            q = 1
        zh = (d or {}).get('name_zh') or row.get('name_zh') or (d or {}).get('name') or row.get('name') or label or '未命名件'
        n = dict(path=path, find=path.split('.')[-1] if path else '', mcode=label or 'X'+path, code=safe(label) if kind == 'make' else label, rev=str((d or {}).get('rev') or ''),
                 qty=q, uom='ST', kids=[], name=str(row.get('name') or (d or {}).get('name') or zh), zh=zh, spec='', proc='', remark='', L=0, W=0, H=0, uw=0, tw=0)
        if kind in ('std', 'buy'):
            n.update(cls=kind, spec=' '.join(str(x) for x in (row.get('spec'), row.get('material')) if x) or n['name'])
            return n
        n['cls'] = 'drawing'
        if not d:
            n['code'] = n['code'] or 'NO-DWG-'+path.replace('.', '-')
            n['kids'] = [raw_row(path, n, str(row.get('spec') or ''), str(row.get('material') or ''))]
            iss(n['code'], '缺图纸：%s %s' % (label, zh), '明细表里有这个自制件，资料里没有它的图纸，不能建模和下料。请补图。')
            n['lock'] = '缺图纸'
            return n
        if no in chain:                                     # 只停这一件，不停整批
            n['kids'] = [raw_row(path, n, '', '')]
            n['lock'] = '明细表互相引用'
            iss(n['code'], '【待确认】明细表互相引用：'+label, '明细里绕了一圈又写回自己：%s。这一件没有往下展开，请核对图号。' % ' → '.join(chain+[no]))
            return n
        used.add(no)
        n['uw'] = float(d['mass_kg'] or 0)
        n['weld'] = bool(d['weld'])
        if d['bom']:
            for i, r in enumerate(d['bom'], 1):
                n['kids'].append(node(r, ('%s.%d' % (path, i)).lstrip('.'), chain+[no]))
            fin = str(d['finish'] or '')
            if d['part'] and len(n['kids']) == 1:           # 零件图的明细只有一行：那一行是坯料，本图是加工图
                n['machine'] = True
                iss(n['code'], '【待确认】由坯件加工：%s %s' % (label, zh), '这张是加工图，坯件是 %s。下料按坯件图，孔和加工面按本图。' % n['kids'][0]['mcode'])
            n['route'] = (['DRILL', 'TAP'] if n.get('machine') else ['WELD', 'GRIND'] if d['weld'] else ['ASSY']) + (['PAINT'] if re.search('漆|喷|paint|coat', fin, re.I) else []) + ['QC']
            n['remark'] = fin
        else:
            leaf(n, d, iss)
        return n
    if main:
        root = node(dict(no=docs[main]['no'], qty=1), '', [])
        if not docs[main]['bom']:                            # 只有一张零件图也成项目
            only = root
            root = dict(only, kids=[only], cls='drawing', code=code, mcode=code)
            only.update(path='1', find='1')
            for k in only['kids']:
                k['path'] = '1.1'
    else:
        root = dict(path='', find='', mcode=code, code=code, rev='', qty=1, uom='ST', kids=[], name=name, zh=name, spec='', proc='', remark='',
                    cls='drawing', L=0, W=0, H=0, uw=0, tw=0, route=['ASSY', 'QC'])
        for i, k in enumerate(tops, 1):
            root['kids'].append(node(dict(no=docs[k]['no'], qty=1), str(i), []))
        iss(code, '【待确认】没有总装图', '资料里没有能确定的总装图，已把 %d 张没有上级的图并列挂在项目下，用量都暂按 1。' % len(tops))
    left = [k for k in docs if k not in used]
    for k in left:
        n = node(dict(no=docs[k]['no'], qty=1), str(len(root['kids'])+1), [])
        root['kids'].append(n)
        iss(n['code'], '【待确认】图纸不在明细表里：'+docs[k]['no'], '资料里有这张图，装配图明细表没有引用。暂挂在项目下按 1 件，请确认要不要做。')
    cross(docs, lists, root, iss)
    balance(root, iss)
    root['fold_raw'] = True
    return root


def balance(n, iss):
    """下级重量之和对总成标题栏重量：漏件、重复挂件、用量读错都会在这里露出来"""
    kids = [k for k in n['kids'] if k['cls'] == 'drawing']
    for k in kids:
        balance(k, iss)
    if not kids or not n['uw'] or any(not k['uw'] for k in kids):
        return
    s = sum(k['uw']*k['qty'] for k in kids)
    if abs(s-n['uw']) > 0.08*n['uw']+0.05:
        iss(n['code'], '【待确认】重量对不上：%s %s' % (n['code'], n['zh']), '下级自制件合计 %.2f kg，图上总成重量 %g kg，差 %.0f%%。请核对有没有漏件、重复或用量读错。' % (s, n['uw'], 100*abs(s-n['uw'])/n['uw']))


def cross(docs, lists, root, iss):
    """单独给的物料清单只用来核对用量，不覆盖图纸"""
    total = Counter()

    def walk(n, m):
        q = m*n['qty']
        total[key(n['mcode'])] += q
        for k in n['kids']:
            if k['cls'] != 'raw':
                walk(k, q)
    walk(root, 1)
    for p, j in lists:
        got = Counter()
        for r in j.get('bom') or []:
            if key(r.get('no')) and quantity(r.get('qty')):
                got[alias(r['no'], docs)] += quantity(r['qty'])
        top = key(root['mcode'])
        for no, q in got.items():
            if no == top:
                continue
            if no not in total:
                iss(no, '【待确认】清单里有、图纸明细没有：'+no, '%s 写了 %g 件，装配图明细表没有这个件。' % (p['file'], q))
            elif abs(total[no]-q) > 1e-6:
                iss(no, '【待确认】用量不一致：'+no, '%s 写 %g 件，按图纸明细算每台 %g 件。先按图纸。' % (p['file'], q, total[no]))


def raw_row(path, n, spec, mat, **kw):
    r = dict(path=(path+'.1').lstrip('.'), find='1', mcode=n['code']+'-M', code='', name=spec or '待定毛坯', zh=spec or '待定毛坯', spec='%s,%s' % (spec or '待定毛坯', mat or '材料待确认'),
             qty=1, uom='ST', L=0, W=0, H=0, uw=n['uw'], tw=n['uw'], proc='', cls='raw', remark='', kids=[])
    r.update(kw)
    return r


def leaf(n, d, iss):
    """单件：毛坯、工艺路线、下料资格"""
    v = d['part'] or dict(ok=False, read=d['reads'][0], shape=None, why=['没有读到零件几何'], how='')
    j, s, no = v['read'], v['shape'], n['code']
    n['ai'] = v
    mat = str(j.get('material') or d['material'] or '').strip()
    fin = str(d['finish'] or '')
    words = ' '.join([fin]+[str(x) for x in j.get('notes') or []])
    plated = ['PLATE'] if re.search(r'镀|\bplat(ed|ing)\b|chrome|zinc', words, re.I) else []
    tail = (['DRILL', 'TAP'] if j.get('threads') else [])+plated + (['PAINT'] if re.search('漆|喷|paint|coat', fin, re.I) else []) + ['QC']
    kind = j.get('kind')
    n['uw'] = float(d['mass_kg'] or 0) or (round(s['kg'], 3) if s else 0)
    if kind in ('plate', 'bent') and s:
        a, b = sorted(s['flat'].size, reverse=True)
        t = float(j['t'])
        n['kids'] = [raw_row(n['path'], n, '钢板 t%g' % t, mat, sec='plate', L=round(a, 2), W=round(b, 2), H=t)]
        stainless = j.get('family') == 'stainless'
        from to_mes import cut_of
        n['route'] = [cut_of('', t, stainless)] + (['BEND'] if kind == 'bent' else []) + tail
    elif kind == 'turned' and s:
        big = max(max(float(r[2]), float(r[-1])) for r in j['profile'])
        d0 = float(j.get('stock_d') or 0)
        if d0 < big:                                        # 图上没给毛坯：按成品直径加 2 mm 以上余量取标准圆钢
            d0 = next((x for x in STOCK if x >= big+2), math.ceil(big+5))
            iss(no, '【待确认】毛坯直径：%s %s' % (no, n['zh']), '图上没给毛坯直径，成品最大 Ø%g，暂按圆钢 Ø%g 备料。' % (big, d0))
        L = max(float(r[1]) for r in j['profile'])
        n['kids'] = [raw_row(n['path'], n, '圆钢 Ø%g' % d0, mat, sec='bar', size='Ø%g' % d0, L=round(L, 2), W=d0, H=d0)]
        n['route'] = ['SAW', 'TURN'] + tail
    elif kind == 'profile' and s:
        name = ai_steel.label(j)
        n['kids'] = [raw_row(n['path'], n, name, mat, sec=RAWSEC.get(j['sec'], j['sec']), size=name.split(' ', 1)[-1], L=float(j['L']))]
        n['route'] = ['SAW'] + (['DRILL'] if j.get('cuts') and 'DRILL' not in tail else []) + tail
    else:
        n['kids'] = [raw_row(n['path'], n, '', mat)]
        n['route'] = ['QC']
    n['remark'] = '；'.join(str(x) for x in [fin]+list(j.get('threads') or []) if x)
    if not v['ok']:
        n['lock'] = '读图未通过核对'
        iss(no, '【待确认】读图没通过核对，已锁下料：%s %s' % (no, n['zh']), '；'.join(v['why'])[:900] or '几何没有读全')
    if v.get('client') is not None:                          # 外形取自客户 DXF：孔径要和图纸对一遍
        want = sorted(round(float(h[2] if isinstance(h, list) else h['d']), 2) for h in j.get('holes') or [])
        have = sorted(round(d, 2) for d in v['client'])
        if len(want) != len(have) or any(abs(a-b) > 0.02 for a, b in zip(want, have)):
            if len(want) == len(have) and any(a-b > 0.05 for a, b in zip(want, have)):
                pre = sorted({(b, a) for a, b in zip(want, have) if a-b > 0.05})
                n['hole_note'] = ['下料孔为预孔，成品孔按原图加工：'+'，'.join('Ø%g→Ø%g' % x for x in pre)]
                if 'DRILL' not in n['route']:
                    n['route'].insert(-len(tail), 'DRILL')
            iss(no, '【待确认】孔径：%s %s' % (no, n['zh']), '客户下料 DXF 的圆孔是 %s，图纸上读到 %s。下料按 DXF，成品孔按图纸加工，请确认是不是预孔。' % ('、'.join('Ø%g' % x for x in have) or '没有', '、'.join('Ø%g' % x for x in want) or '没有'))
    for u in (j.get('unread') or [])[:4]:
        if re.search('材料|材质|牌号', str(u)) or v['ok'] and re.search('英制|inch|换算', str(u), re.I):
            continue                                        # 材料代码另外汇总成一条
        iss(no, '【待确认】图上没读明白：%s %s · %s' % (no, n['zh'], str(u)[:24]), str(u)[:500])


def leaves(n):
    if n['cls'] == 'drawing' and len(n['kids']) == 1 and n['kids'][0]['cls'] == 'raw':
        yield n
    else:
        for k in n['kids']:
            yield from leaves(k)


def originals(root, raw, docs, dest):
    """每个图号一份原图，多页合并"""
    import fitz
    names = {}

    def walk(n):
        if n['cls'] == 'drawing':
            names.setdefault(key(n['mcode']), n['code'])
        for k in n['kids']:
            walk(k)
    walk(root)
    for no, code in names.items():
        if no not in docs or not docs[no]['pages']:         # 拆出来的件没有自己的图，用上级总图
            continue
        out = fitz.open()
        for p in docs[no]['pages']:
            f = Path(raw)/p['file']
            with fitz.open(f) as d:
                if not d.is_pdf:
                    with fitz.open('pdf', d.convert_to_pdf()) as c:
                        out.insert_pdf(c, from_page=p['page'], to_page=p['page'])
                else:
                    out.insert_pdf(d, from_page=p['page'], to_page=p['page'])
        out.save(dest/(code+'.pdf'))


def layout(root):
    """每个有实体的件平铺一份（不代表装配位置）"""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    items, x, y, row = [], 0.0, 0.0, 0.0
    for n in leaves(root):
        s = (n.get('ai') or {}).get('shape')
        if not s:
            continue
        b = Bnd_Box()
        BRepBndLib.AddOptimal_s(s['body'], b)
        x0, y0, z0, x1, y1, z1 = b.Get()
        if x and x+(x1-x0) > 3000:
            x, y, row = 0.0, y+row+100, 0.0
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(x-x0, y-y0, -z0))
        items.append((n['path']+'~0', BRepBuilderAPI_Transform(s['body'], t, True).Shape()))
        x += x1-x0+100
        row = max(row, y1-y0)
    return items


def lines_say(raw, root, docs, issues, iss):
    """定位后用原图线条核板厚：读数一致、只差标注的件放行，量出来不符的把数写进问题清单"""
    for n in ai_asm.assemblies(root):
        g, d = n.get('asm'), docs.get(key(n['mcode']))
        if not g or g['errs'] or not g['reg'] or not d:
            continue
        kids = {k['find']: k for k in n['kids'] if k['find'] in g['parts'] and (k.get('ai') or {}).get('shape') and k['ai']['read'].get('kind') == 'plate'}
        pages = ai_asm.drawings_of(d)
        got = ai_thick.measure(raw, pages, [ai_pose.Sheet(raw/p['file'], p['page']) for p in pages], g, {f: float(k['ai']['read']['t']) for f, k in kids.items()})
        freed = []
        for f, m in got.items():
            k, v = kids[f], kids[f]['ai']
            why, no, name = ai_thick.proven(v, m), k['code'], '%s %s' % (k['mcode'], k['zh'])
            if why and k.get('lock') == '读图未通过核对':
                v.update(ok=True, how='从总图拆出，'+why)
                k.pop('lock')
                issues[:] = [r for r in issues if not (r[0] == no and r[1].startswith(('【待确认】读图没通过核对，已锁下料：', '【待确认】图上没读明白：')))]
                freed.append('%s（读 %g，量 %.1f）' % (name, float(v['read']['t']), m['t'][1]))
            elif m['t'][0] == 'no':
                iss(no, '【待确认】板厚和图面线条不符：'+name, '现在按 %g mm 写，但在客户总图上量这块板的两条边，相距约 %.1f mm（%d 处，误差约 0.7 mm）。%s请确认实际板厚。' % (
                    float(v['read']['t']), m['t'][1], m['t'][2], ('图上没有单独标板厚，' if 't' in (v.get('guess') or []) else '')+('另一个模型读的是 %g mm，和量到的相符。' % v['other_t'] if abs((v.get('other_t') or 0)-m['t'][1]) <= 1 else '')))
        if freed:
            iss(n['code'], '【待确认】图上没单独标、按线条核过的板厚：'+n['mcode'], '这些板的厚度总图上没有单独标注，两个模型读数一致，又在原图线条上量过相符，已放行。签审时请过一眼：'+'；'.join(freed))


def drawings(root, R, code, nodes, iss):
    """1:1 下料 DXF 和 A3 生产图"""
    import proddraw
    from cut_output import digest, save_cut
    # 图框和技术要求只写这份图纸自己的要求，不带其他客户的通用公差和公司名
    proddraw.EXACT = True
    proddraw.STD.update(company='', hole_tol=dict(tube='', default=''), tech_plate=['去毛刺，锐边倒钝'], tech_profile=['去毛刺，锐边倒钝'])
    P, prod = R/'out/prod'/code, {}
    for n in leaves(root):
        v, o = n.get('ai') or {}, nodes[n['path']]
        s, j, pn = v.get('shape'), v.get('read') or {}, o['pn']
        if not s:
            continue
        info = dict(name=n['zh'], dno=n['mcode'], mat=str(j.get('material') or '待确认'), qty=int(o.get('q') or 1), kg=round(s['kg'], 3), find=n['find'],
                    notes_extra=[plain(x) for x in list(j.get('threads') or [])+list(j.get('tolerances') or [])][:6])
        warn = [] if v['ok'] else ['读图未通过核对，禁止下料，见问题清单']
        note = '依据客户原图 %s。%s' % (n['mcode'], v['how'] or '')
        try:
            if s['flat']:
                t, bend = float(j['t']), s['bend']
                size = geom.measured(s['flat'])
                cut = P/(pn+'.dxf')
                save_cut(s['flat'].dxf(), cut, size)
                fold = dict(deg=[a if d == 'up' else -a for a, d in zip(bend['deg'], bend['dirs'])]) if bend else None
                X = geom.features(s['flat'])
                inner = Counter(round(e[4], 2) for r in s['flat'].inner for e in r if e[0] == 'A')
                W, H = s['flat'].size
                view = (lambda c: (c[1], round(W-c[0], 2))) if H > W*1.25 else (lambda c: c)      # 出图时长边横放
                centers = [(r, view(c)) for r, c in X['centers'][:4]]
                info['notes_extra'] = n.get('hole_note', [])+(['内部开口圆角 '+'，'.join('%d-R%g' % (c, r) for r, c in sorted(inner.items()))] if inner else [])+[
                    'R%g 圆弧圆心：距外形左边 %g，距下边 %g（按本图摆放方向）' % (r, *c) for r, c in centers]+info['notes_extra']
                info.update(t=t, fold=fold, solid=None, bend_r=bend['ri'][0] if bend else None, exact=X)
                if bend:
                    proddraw.K_FACTOR = bend['k']
                proddraw.plate_drawing_checked(str(cut), str(P/pn), info)
                ai_sheet.verify(P/(pn+'_图.dxf'), info, s['flat'], X)
                f = dict(f=pn, cutSize=size, cutName=pn+'.DXF', cutDigest=digest(cut), label='展开下料图（折弯见 PDF）' if bend else '激光下料图',
                         qty=info['qty'], scale='', size='A3', cut=True, cad=True)
                kind = 'bend' if bend else 'plate'
                if bend:
                    warn.append('展开按 K=%g 计算，首件试折后核对' % bend['k'])
                if v['ok']:
                    shutil.copyfile(cut, R/'out/dxf'/(pn+'.DXF'))
                else:
                    f.update(cut=False, nodxf=True)
                    for k in ('cutSize', 'cutName', 'cutDigest'):
                        f.pop(k)
                    cut.unlink()
            elif s['kind'] == 'turned':
                info['notes_extra'] = ['毛坯 %s，下料长 %g' % (n['kids'][0]['zh'], n['kids'][0]['L']+3)]+info['notes_extra']+[plain(x, 60) for x in j.get('notes') or []][:3]
                ai_sheet.turned(str(P/pn), info, j['profile'], j.get('bore') or [])
                f, kind = dict(f=pn, label='车削图', qty=info['qty'], scale='', size='A3', cut=False, cad=True), 'bar'
                warn.append('车削细部以客户原图为准')
            else:
                q = ai_steel.full_size(j['sec'], j['size'])
                m = dict(bar=dict(kind='bar', d=q[0]), pipe=dict(kind='tube', od=q[0], wall=q[-1]), flat=dict(kind='flat', b=q[0], h=q[-1])).get(j['sec'])
                if m and not j.get('cuts'):
                    info.update(m, L=float(j['L']))
                    proddraw.profile_drawing(str(P/pn), info)
                else:
                    ai_steel.sheet(str(P/pn), info, j, s['body'])
                f, kind = dict(f=pn, label='型材下料图', qty=info['qty'], scale='', size='A3', cut=False, cad=True), 'profile'
        except Exception as exc:
            iss(n['code'], '生产图没出来：%s %s' % (n['mcode'], n['zh']), str(exc)[:300])
            print('出图失败', n['path'], repr(exc)[:300])
            for x in P.glob(pn+'*'):
                if x.is_file():
                    x.unlink()
            n['nodraw'] = True
            continue
        if not v['ok']:                                     # 锁住的件也登记图纸指纹，出包时能确认是哪一版
            f['cadDigest'] = digest(P/(pn+'_图.dxf'))
        prod[pn] = dict(files=[f], kind=kind, notes=[note], warn=warn, src='AI 读图', v=1)
    import drawing_pair
    drawing_pair.bind(P, prod)                              # 大件自动分出的展开图、孔位图登记到主图名下
    return prod


def assembly_drawings(root, R, code, nodes, iss):
    """每个定位通过的总成出一份组对定位图；没通过核对的不出，免得按错的位置组对"""
    prod = {}
    for n in ai_asm.assemblies(root):
        g, o = n.get('asm'), nodes[n['path']]
        if not g or g['errs']:
            continue
        o['mnote'] = ('AI 定位：'+g['how']+'，无干涉。签审前禁止投产。') if g['ok'] else 'AI 定位未通过核对，组对以客户装配图为准，见问题清单。'
        if not g['ok']:
            continue
        pn = (o.get('pn') or '%s-%s' % (code, n['code']))+'_装配'
        try:
            _, touch = ai_asm.pose.clashes(g['items'])
            _, amount = ai_weld.draw(str(R/'out/prod'/code/pn), dict(name=n['zh'], dno=n['mcode'], qty=o.get('tq') or 1, kg=n['uw'] or None, weld=n.get('weld')),
                                     g['items'], g['parts'], g, touch)
        except Exception as exc:
            iss(n['code'], '组对定位图没出来：%s %s' % (n['mcode'], n['zh']), str(exc)[:300])
            print('组对图失败', n['path'], repr(exc)[:300])
            for x in (R/'out/prod'/code).glob(pn+'*'):
                x.unlink()
            continue
        if ai_weld.drift(g):
            iss(n['code'], '【待确认】装配标注和零件对不齐：%s %s' % (n['mcode'], n['zh']), '按零件图做出来再装配，这些尺寸和装配图标注差零点几毫米：'+'，'.join('标 %s 实测 %s' % x for x in ai_weld.drift(g))+'。请确认以哪个为准，预孔是否焊后再加工到位。')
        o['prod'] = prod[o.get('pn') or pn] = dict(files=[dict(f=pn+x, label=lab, qty=o.get('tq') or 1, scale='', size='A3', cut=False, cad=True)
                                                          for x, lab in (('', '组对定位图'), ('2', '轴测和焊缝要求'))], kind='assembly',
                                                   notes=['定位尺寸 %d 个，依据客户装配图 %s' % (amount, n['mcode'])], warn=[], src='AI 读图', v=1)
    return prod


def main(src, code, name=''):
    raw, R = Path(src).resolve(), Path(os.environ['RK_ROOT'])
    if os.environ.get('RK_STAGE_ONLY') != '1':
        raise SystemExit('只能从导入批次运行，不直接写正式项目')
    D = R/'mes/web/d'/code
    for p in ('work/ai', 'out/drawing/'+code, 'out/prod/'+code, 'out/dxf', 'mes/web/d/'+code, 'issues', 'asm', 'src'):
        (R/p).mkdir(parents=True, exist_ok=True)

    def say(msg):
        (R/'work/import-phase.txt').write_text(msg)
    issues, have = [], set()

    def iss(no, title, text):
        if (no, title) not in have:
            have.add((no, title))
            issues.append([no, title, text])
    store = Path(os.environ.get('RK_AI_STORE') or R/'work/ai')
    try:
        ps, reads, parts = ai_read.run(raw, store, say)
    except ai_read.Paused as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(3)
    say('核对明细表和零件')
    docs, lists = collect(ps, reads, parts)
    if not docs:
        raise ValueError('没有读到带图号的装配图或零件图，请核对资料')
    unpack(raw, docs, store, say, iss)
    root = tree(code, name or code, docs, lists, iss)
    mats = defaultdict(list)
    for n in leaves(root):
        m = str(((n.get('ai') or {}).get('read') or {}).get('material') or '')
        if re.fullmatch(r'[\d\s\-]*', m):
            mats[m].append(n['mcode'])
    unseen = [n['mcode'] for n in leaves(root) if (n.get('ai') or {}).get('ok') and n['ai'].get('client') is None and n['ai'].get('lines', 'unknown') != 'yes' and n['ai']['shape'].get('flat') and n['ai']['shape']['flat'].holes]
    if unseen:
        iss(code, '【待确认】孔位没能和原图线条核对的件', '这些件两个模型读数一致，但原图没按比例画、只画了成形视图或视图被打断，没法把形状叠回图线上复核，请重点看孔位：'+'、'.join(dict.fromkeys(unseen)))
    for m, nos in mats.items():
        iss(code, '【待确认】材料牌号：'+(m or '图上没写'), '%s 件图上材料栏%s，没有写牌号。请确认对应什么材质：%s' % (len(nos), '只有代码 '+m if m else '是空的', '、'.join(nos)))
    title = name if name and name != code else '%s %s' % (code, root['zh'])
    originals(root, raw, docs, R/'out/drawing'/code)

    def lean(n):
        return {**{k: v for k, v in n.items() if k not in ('ai', 'asm', 'lock', 'weld', 'kids')}, 'kids': [lean(k) for k in n['kids']]}
    plain = lean(root)
    (R/'work'/(code+'.json')).write_text(json.dumps(dict(project=code, name=title, root=plain), ensure_ascii=False))
    (R/'issues/seed.json').write_text(json.dumps({code: issues}, ensure_ascii=False))
    (R/'work'/(code+'_prod.json')).write_text('{}')
    env = dict(os.environ, MPLBACKEND='Agg')

    def script(tool, *args, must=True):
        r = subprocess.run([sys.executable, '-W', 'ignore', tool, *map(str, args)], cwd=HERE, env=env, capture_output=True, text=True)
        print('$', tool, (r.stdout+r.stderr).strip()[-400:])
        if r.returncode and must:
            raise RuntimeError('%s 失败，%s' % (tool, (r.stderr or r.stdout).strip().splitlines()[-1][:250]))
    try:
        whole = root['mcode'] != code or key(code) in docs
        posed = ai_asm.assemble(raw, root, docs, store, say, iss) if whole else ai_asm.units(raw, root, docs, store, say, iss)
    except ai_read.Paused as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(3)
    if posed:
        lines_say(raw, root, docs, issues, iss)
    if posed is None:
        iss(code, '总装位置待建', '三维目前是零件平铺，没有按总装图定位。组对以客户总装图为准。')
    elif not whole:
        iss(code, '【待确认】没有整机总图', '资料里各部件是独立的，三维按部件并排摆放：每个部件内部已按它自己的装配图定位，部件之间的位置不代表真实安装。')
    loose = sorted({k['mcode'] or k['zh'] for n in ai_asm.assemblies(root) for k in n['kids'] if k['cls'] in ('std', 'buy')})
    if posed and loose:
        iss(code, '三维没放标准件和外购件', '这些件只在 BOM 里，三维没有实体：'+'、'.join(loose)[:600])
    say('生成工艺和 BOM')
    script('to_mes.py', code)
    script('gen_book.py', code)
    say('建实体')
    if posed:
        seq, items, occ = Counter(), [], {}
        for path, up, s in posed:
            nm = '%s~%d' % (path, seq[path])
            seq[path] += 1
            items.append((nm, s))
            occ[nm] = up
    else:
        items, occ = layout(root), {}
    import tb_model
    if items:
        tb_model.publish(code, items, live=False)
        inst = json.loads((D/'inst.json').read_text())
        inst['mode'] = 'asm' if posed and whole else 'tray'
        for row in inst['inst']:                            # 一台装几套时，同一部件的零件要归到各自那一套
            row[2] = occ.get(row[0], row[2])
        (D/'inst.json').write_text(json.dumps(inst, separators=(',', ':')))
    book = json.loads((D/'book.json').read_text())
    nodes = {}

    def walk(o):
        nodes[o['p']] = o
        for k in o.get('kids', []):
            walk(k)
    walk(book['tree'])
    attach = {}
    say('出下料图和生产图')
    prod = drawings(root, R, code, nodes, iss)
    for n in leaves(root):
        o, v = nodes[n['path']], n.get('ai') or {}
        if o.get('pn') in prod:
            o['prod'] = prod[o['pn']]
        how = v.get('how')
        o['mnote'] = ('AI 读图：'+how+'。签审前禁止投产。') if v.get('ok') else 'AI 读图未通过核对，暂停下料，见问题清单。'
        if not v.get('ok') or n.get('nodraw'):
            o['blockCut'] = True
    if posed:
        say('出组对定位图')
        prod.update(assembly_drawings(root, R, code, nodes, iss))
    for o in nodes.values():                                # 没有总装位置已单独写了一条，不再按部件重复报
        o.pop('tray', None)
    for p in {q for q in raw.rglob('*.pdf')}:
        attach.setdefault(p.name, []).append(p)
    from cut_output import digest
    book['sourceAttachments'] = [dict(name=k, owner=code, sha256=digest(v[0])) for k, v in sorted(attach.items()) if len(v) == 1]
    book.update(training=True, status=STATUS, sets=1, ai=dict(pages=len(ps), usd=ai_read.spent(store)))
    (D/'book.json').write_text(json.dumps(book, ensure_ascii=False, separators=(',', ':')))
    (R/'work'/(code+'_prod.json')).write_text(json.dumps(prod, ensure_ascii=False))
    (R/'issues/seed.json').write_text(json.dumps({code: issues}, ensure_ascii=False))
    say('生成表格和整包')
    script('gen_issues.py', code)
    script('gen_bomxls.py', code, must=False)
    import heihu_bom
    heihu_bom.write(plain, str(D/(code+'_黑湖BOM_有层级.xlsx')))
    script('export_all.py', code, must=False)
    ok = [n for n in leaves(root) if (n.get('ai') or {}).get('ok')]
    print('读图 %d 页，单件 %d 种，通过核对 %d 种，锁下料 %d 种，约 %.2f 美元' % (len(ps), len(list(leaves(root))), len(ok), len(list(leaves(root)))-len(ok), ai_read.spent(store)))


if __name__ == '__main__':
    main(*sys.argv[1:])
