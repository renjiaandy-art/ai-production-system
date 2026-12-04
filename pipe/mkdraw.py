"""批量出生产图纸：python3 mkdraw.py <输出目录(含 pd/)> <book.json> [BOM序号...]  → out/draw/<pn>[_v2].dxf/.pdf/.png"""
import sys, os, json, glob, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import drawing as D
out, bookf = sys.argv[1], sys.argv[2]; only = set(sys.argv[3:])
os.makedirs(out + '/draw', exist_ok=True)
ROUTE = {'LASER': '激光', 'TUBE': '切管', 'SAW': '锯床', 'BEND': '折弯', 'DRILL': '钻', 'TAP': '攻丝', 'MILL': '铣', 'TURN': '车', 'WELD': '焊', 'QC': '检'}
book = json.load(open(bookf)); byp = {}
def walk(o): byp[o.get('pn')] = o; [walk(k) for k in o.get('kids', [])]
walk(book['tree'])
def spec(pd, n):
    if pd.get('section'):
        s = pd['section']; nm = {'tube': '方矩管', 'angle': '角钢', 'channel': '槽钢', 'pipe': '管'}.get(s['type'], '')
        return '%s %s×%s×%s L=%s' % (nm, D.fmt(s['a']), D.fmt(s['b']), D.fmt(s['t']), D.fmt(pd['variants'][0].get('L') or 0))
    if pd['kind'] in ('bar', 'pipe'): return (n.get('sp2') or n.get('sz') or '').replace('圆/方钢 ', '')
    return '钢板 t=%s' % D.fmt(pd.get('t') or 0)
for f in sorted(glob.glob(out + '/pd/*.json')):
    pd = json.load(open(f)); n = byp.get(pd['pn'], {})
    if only and pd['p'] not in only: continue
    for vi, var in enumerate(pd['variants']):
        q = var.get('qty') or n.get('tq')
        info = {'name': pd['name'] + (('  (%s)' % var['label'].split('/')[-1].strip()) if len(pd['variants']) > 1 else ''), 'no': '%s-%s' % (pd['no'], pd['item']) if pd.get('item') else pd['no'],
                'p': pd['p'], 'qty': '%s 件' % D.fmt(q or 0) if q else '', 'mat': pd.get('mat') or 'Q235B', 'spec': spec(pd, n), 'route': '→'.join(ROUTE.get(x, x) for x in (n.get('rt') or [])),
                'proj': 'CAB210', 'kg': '', 'src': pd.get('src', '')}
        base = '%s/draw/%s%s' % (out, pd['pn'], '_v%d' % (vi + 1) if len(pd['variants']) > 1 else '')
        try:
            D.make(pd, info, base, vi); D.to_pdf(base + '.dxf', base + '.pdf', base + '.png')
            print('ok', pd['p'], base, flush=True)
        except Exception:
            print('ERR', pd['p'], traceback.format_exc()[-600:], flush=True)
