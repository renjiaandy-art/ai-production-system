"""原图明细栏(cad_bom 块属性) vs 客户 BOM：件数、长、宽逐项比对（以图纸为准）。python3 bomcheck.py <原图DXF目录> <book.json> out.json"""
import sys, os, glob, json, re
import ezdxf
src, bookf, outf = sys.argv[1:4]
book = json.load(open(bookf)); bydraw = {}
def walk(o):
    if o.get('no') and o.get('kids'): bydraw.setdefault(o['no'], []).append(o)
    [walk(k) for k in o.get('kids', [])]
walk(book['tree'])
res = []
for f in sorted(glob.glob(src + '/*.dxf')):
    no = os.path.basename(f).split(' ')[0]
    if no not in bydraw: continue
    try: d = ezdxf.readfile(f)
    except Exception: continue
    rows = {}
    for e in d.modelspace().query('INSERT'):
        if e.dxf.name.lower() != 'cad_bom': continue
        a = {x.dxf.tag: x.dxf.text for x in e.attribs}
        if not re.fullmatch(r'\d+', a.get('NO', '')): continue
        rows[a['NO']] = a
    for asm in bydraw[no]:
        kids = {k['p'].split('.')[-1]: k for k in asm.get('kids', [])}
        for n, a in rows.items():
            k = kids.get(n)
            cnum = float(a.get('CNUM') or 0) if re.fullmatch(r'\d+(\.\d+)?', a.get('CNUM') or '') else None
            if not k:
                if 'ä¸éè´­' not in a.get('NAZWA1', '') and '不采购' not in a.get('NAZWA1', ''): res.append({'draw': no, 'p': asm['p'] + '.' + n, 'type': '图上有、BOM 没有', 'name': a.get('NAZWA1', '')[:30], 'draw_qty': cnum})
                continue
            if cnum is not None and abs((k.get('q') or 0) - cnum) > 1e-6: res.append({'draw': no, 'p': k['p'], 'type': '件数不同', 'name': k['n'], 'draw_qty': cnum, 'bom_qty': k.get('q')})
            for tag, key in (('LENGTH', 'L'), ('WIDTH', 'W')):
                v = a.get(tag) or ''
                if re.fullmatch(r'\d+(\.\d+)?', v) and k.get(key) and abs(float(v) - k[key]) > 0.5: res.append({'draw': no, 'p': k['p'], 'type': '尺寸不同(%s)' % tag, 'name': k['n'], 'draw': float(v), 'bom': k[key]})
        for n, k in kids.items():
            if n not in rows and k.get('c') not in ('skip',) and rows: res.append({'draw': no, 'p': k['p'], 'type': 'BOM 有、图上明细栏没有', 'name': k['n']})
json.dump(res, open(outf, 'w'), ensure_ascii=False, indent=0)
for r in res: print(r)
print(len(res))
