"""v3 结果并入系统数据：python3 publish.py <项目> <v3输出目录>
1) 新三维放回老零件坐标系 → /root/rk/out/p3d/<项目>/<pn>.json（frame=abs，老文件备份到 work/p3d_bak_v3/）
2) 生产图纸 PDF/DXF → /root/rk/out/prod/<项目>/，清单 work/<项目>_prod.json（book.json 里挂到零件上）
3) 工艺路线 routes.json → work/<项目>_payloads.json（备份 .bak_v3）"""
import sys, os, json, glob, shutil, re, collections
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import place as PL, build3d as B3
RK = RKR + ''

def main(code, v3out):
    bk = '%s/work/p3d_bak_v3/%s' % (RK, code); os.makedirs(bk, exist_ok=True)
    rep = json.load(open(v3out + '/report.json')); byp = {r['pn']: r for r in rep}
    bom_nodes = {}
    def _w(o):
        if o.get('pn'): bom_nodes[o['pn']] = o
        [_w(k) for k in o.get('kids', [])]
    _w(json.load(open('%s/mes/web/d/%s/book.json' % (RK, code)))['tree'])
    stats = collections.Counter(); log = []
    prod = {}
    for f in sorted(glob.glob(v3out + '/pd/*.json')):
        pd = json.load(open(f)); pn = pd['pn']
        # ---- 生产图纸 ----
        ds = sorted(glob.glob('%s/draw/%s.pdf' % (v3out, pn)) + glob.glob('%s/draw/%s_v*.pdf' % (v3out, pn)))
        if ds:
            od = '%s/out/prod/%s' % (RK, code); os.makedirs(od, exist_ok=True); items = []
            for d in ds:
                base = os.path.basename(d)[:-4]; vi = int(base.split('_v')[-1]) - 1 if '_v' in base else 0
                for ext in ('.pdf', '.dxf'):
                    if os.path.exists(d[:-4] + ext):
                        from dxf2007 import copy_dxf
                        copy_file = copy_dxf if ext == '.dxf' else shutil.copy
                        copy_file(d[:-4] + ext, '%s/%s%s' % (od, base, '_图.dxf' if ext=='.dxf' else ext))
                var = pd['variants'][vi] if vi < len(pd['variants']) else {}
                item = dict(f=base, label=(var.get('label') or '').split('/')[-1].strip() if len(pd['variants']) > 1 else '', qty=var.get('qty'), cut=False, nodxf=True, cad=os.path.isfile(od+'/'+base+'_图.dxf'))
                if pd['kind'] in ('plate','bent') and var.get('views') and not var.get('copy'):
                    from cut_output import export_variant, digest
                    target = od+'/'+base+'.dxf'
                    try:
                        row = bom_nodes.get(pn,{})
                        dims = export_variant(var['views'][0],target,var.get('src_path') or pd.get('src_path'),
                                              [row.get('blank_l'),row.get('blank_w')])
                        item.update(cut=True, nodxf=False, cutSize=dims, cutName=base+'.DXF',cutDigest=digest(target))
                    except Exception as exc:
                        pd.setdefault('warn',[]).insert(0,'下料 DXF 待核 '+str(exc)[:160])
                items.append(item)
            prod[pn] = {'files': items, 'kind': pd['kind'], 'notes': pd.get('notes', [])[:8], 'warn': pd.get('warn', [])[:8], 'src': pd.get('src')}
            stats['drawings'] += len(items)
        # ---- 三维 ----
        shapes = None
        if pd['variants']:
            qs = [(v.get('qty') or 0) for v in pd['variants']]; vi = max(range(len(qs)), key=lambda i: qs[i]) if any(qs) else 0
            try: shapes = B3.build(pd, vi)
            except Exception as e: log.append((pn, '三维生成失败 %s' % e)); shapes = None
        if not shapes: stats['keep_old_3d'] += 1; continue
        pf = '%s/out/p3d/%s/%s.json' % (RK, code, pn)
        old = json.load(open(pf)) if os.path.exists(pf) else None
        if old and not os.path.exists('%s/%s.json' % (bk, pn)): shutil.copy(pf, bk)
        if old and old.get('object', {}).get('frame') == 'abs' and os.path.exists('%s/%s.json' % (bk, pn)): old = json.load(open('%s/%s.json' % (bk, pn)))
        if old:
            oshapes = old['object']['shapes']
            M, T, info = PL.align(shapes, oshapes)
            if not info['fit'] and pd['kind'] not in ('bent', 'pipe', 'bar'):
                omin, omax = PL.bbox(oshapes); od = omax - omin; nmin, nmax = PL.bbox(PL.apply(shapes, M, T)); nd = nmax - nmin
                import numpy as _np
                node = bom_nodes.get(pn, {})
                exp = sorted(x for x in (node.get('dim_l'), node.get('dim_w'), pd.get('t') or node.get('thickness')) if x)
                matches_bom = len(exp) == 3 and all(abs(a - b) <= max(3, 0.03 * b) for a, b in zip(sorted(nd), exp))
                degenerate_old = min(od) < 0.5
                if not matches_bom and not degenerate_old and any(abs(a - b) > max(20, 0.25 * b) for a, b in zip(sorted(nd), sorted(od))):
                    shutil.copy('%s/%s.json' % (bk, pn), pf); log.append((pn, '新外形和原模型差太多(%s→%s)，三维保留原模型，生产图按新识别【待确认】' % (_np.round(od).tolist(), _np.round(nd).tolist())))
                    stats['keep_old_misfit'] += 1; continue
            shapes = PL.apply(shapes, M, T)
            if info['note']: log.append((pn, info['note']))
            stats['aligned_fit' if info['fit'] else 'aligned_misfit'] += 1
        kg = B3.weight(shapes)
        ob = {'id': 'P3D', 'name': pd['name'], 'no': pd.get('no') or '', 'qty': pd.get('qty'), 'material': pd.get('mat') or '', 'weight': '%.2fkg' % kg,
              'note': 'v3 按客户人工拆图(%s)%s。%s' % (pd.get('src'), {'plate': '下料外形+孔+位置线', 'bent': '展开图+折弯线折成', 'tube': '各面视图(孔/端口)', 'angle': '各面视图(孔/端口)', 'channel': '各面视图', 'bar': '回转', 'pipe': '回转'}.get(pd['kind'], ''), '；'.join(pd.get('notes', [])[:3])),
              'explode': [0, 0, 0], 'shapes': shapes, 'frame': 'abs', 'v3': {'kind': pd['kind'], 'warn': pd.get('warn', [])}}
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        json.dump({'object': ob, 'check': {'kg': kg, 'draw_kg': (byp.get(pn) or {}).get('uw'), 'source': 'v3'}}, open(pf, 'w'), ensure_ascii=False)
        stats['3d'] += 1
    json.dump(prod, open('%s/work/%s_prod.json' % (RK, code), 'w'), ensure_ascii=False)
    # 激光/排版用的展开下料图（含位置线）
    flat = {}
    for f in sorted(glob.glob(v3out + '/pd/*.json')):
        pd = json.load(open(f))
        if pd['kind'] not in ('plate', 'bent') or not pd['variants'] or not pd['variants'][0]['views']: continue
        v = pd['variants'][0]['views'][0]
        hs = [{'c': h['c'], 'r': round((h.get('drill') or h['d']) / 2, 3)} if h['kind'] == 'circle' else {'pts': h['pts']} for h in v['holes']]
        flat[pd['pn']] = {'outer': v['outer'], 'holes': hs, 'marks': v.get('marks', []), 'bends': [[b['p'], b['q'], b['label']] for b in v.get('bends', [])]}
    json.dump(flat, open('%s/mes/web/d/%s/flat.json' % (RK, code), 'w'), ensure_ascii=False, separators=(',', ':')); stats['flat'] = len(flat)
    # ---- 工艺路线 ----
    rf = v3out + '/routes.json'
    if os.path.exists(rf):
        R = json.load(open(rf)); pf = '%s/work/%s_payloads.json' % (RK, code)
        if not os.path.exists(pf + '.bak_v3'): shutil.copy(pf, pf + '.bak_v3')
        P = json.load(open(pf)); n = 0
        for p in P:
            for r in p['parts']:
                x = R.get(r['part_no'])
                if x is None: continue
                if x['new'] != r.get('route'):
                    r['route'] = x['new']; n += 1
                r['route_why'] = x.get('why', '')
                if not x['new']: r['excluded'] = True
        json.dump(P, open(pf, 'w'), ensure_ascii=False, indent=0); stats['routes_changed'] = n
    json.dump(log, open(v3out + '/publish_log.json', 'w'), ensure_ascii=False, indent=0)
    print(dict(stats)); print('需复核：', len(log))

if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
