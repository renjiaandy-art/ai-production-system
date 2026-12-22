"""批量：项目 BOM(book.json) × 人工拆图 → PartDef + 三维 + 自检报告
python3 run.py DEMO1 <book.json> <拆图根目录> <输出目录>"""
import sys, os, re, json, glob, collections, traceback, math
import site_rules
RENAME = site_rules.data('routes_design.json', {}).get('RENAME', {})
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gytread as G, model as M, build3d as B3

def nodes_of(book):
    out = []
    def walk(o, par=None):
        o['_par'] = par; out.append(o); [walk(k, o) for k in o.get('kids', [])]
    walk(book['tree']); return out

def gyt_index(root):
    idx = collections.defaultdict(list)
    for f in glob.glob(root + '/**/*.dxf', recursive=True):
        if '激光' in f: continue
        nm = G.parse_name(os.path.basename(f)[:-4])
        if not nm: continue
        nm['no'] = next((new for old, new in RENAME.items() if nm['no'].startswith(old)), nm['no'])          # 文件名人工笔误
        idx[nm['no']].append((f, nm))
    return idx

def find_gyt(node, idx):
    no = node.get('dwr') or node.get('no'); item = node.get('item')
    if not no: return []
    fs = idx.get(no, [])
    if item:
        hit = [f for f, nm in fs if int(item) in nm['items']]
        if hit: return hit
        # 只有一个自制件的图：工人拆图文件名不带件号（如 3-10006-12mm-2件）
        par = node.get('_par') or {}
        sibs = [k for k in par.get('kids', []) if k.get('k') == 'part' and k.get('c') != 'std']
        if len(sibs) == 1: return [f for f, nm in fs if not nm['items']]
        return []
    if node.get('k') == 'part': return [f for f, nm in fs if not nm['items']]
    return []

def main(code, bookf, root, out):
    os.makedirs(out + '/pd', exist_ok=True)
    book = json.load(open(bookf)); idx = gyt_index(root); rep = []
    for n in nodes_of(book):
        if n.get('k') != 'part' or not n.get('pn'): continue
        fs = find_gyt(n, idx); r = {'p': n['p'], 'pn': n['pn'], 'name': n['n'], 'no': n.get('dwr') or n.get('no'), 'item': n.get('item'), 'sec': n.get('sec'), 'pr': n.get('pr'), 'uw': n.get('uw'), 'files': [os.path.basename(f) for f in fs]}
        if not fs: r['status'] = '无拆图'; rep.append(r); continue
        try:
            fs = sorted(fs, key=len); gy = G.read(fs[0]); pd = M.build(n, gy)
            nms = [G.parse_name(os.path.basename(f)[:-4]) for f in fs]
            if len(fs) > 1 and any(nm and nm.get('sub') for nm in nms):
                # 一件拆成几段拼接（文件名 …-1号-2-…）：每段按拆图原样出一张图
                pd['variants'] = [{'label': '第%s段' % (nm.get('sub') or (i + 1)), 'qty': nm.get('qty'), 'views': [], 'copy': True, 'src_path': f} for i, (f, nm) in enumerate(zip(fs, nms))]
                pd['notes'].append('该件由 %d 段拼接（人工拆图分段），每段按拆图原样出图；三维沿用原模型' % len(fs)); pd['warn'] = [w for w in pd['warn'] if '对不上' not in w]
            pd['shapes'] = [B3.build(pd, i) for i in range(len(pd['variants']))]
            kg = [B3.weight(s) for s in pd['shapes']]
            qs = [v.get('qty') or 0 for v in pd['variants']]
            kgm = sum(k * q for k, q in zip(kg, qs)) / sum(qs) if sum(qs) else (kg[0] if kg else 0)
            pd['kg'] = round(kgm, 3); r.update(kind=pd['kind'], nvar=len(pd['variants']), kg=pd['kg'], warn=pd['warn'], notes=pd['notes'])
            r['err'] = None
            if pd['variants'] and pd['variants'][0]['views']:
                v = pd['variants'][0]['views'][0]
                if pd['kind'] in ('plate', 'bent') and pd.get('t'):
                    blank = v['w'] * v['h'] * pd['t'] * 7.85e-6; r['blank_kg'] = round(blank, 3)
                    if n.get('uw'): r['err'] = round(blank / n['uw'] - 1, 3)
                    A, B = n.get('dim_l'), n.get('dim_w')
                    if A and B: r['dim_err'] = round(min(abs(v['w'] - max(A, B)) + abs(v['h'] - min(A, B)), 99), 1)
                elif pd.get('section'):
                    Lr = pd['variants'][0].get('L'); r['L'] = Lr
                    if n.get('dim_l') and Lr: r['dim_err'] = round(abs(Lr - n['dim_l']), 1)
            v0 = pd['variants'][0]['views'] if pd['variants'] else []
            if pd.get('revolve'): r['revolve'] = len(pd['revolve']); r['L'] = pd['variants'][0].get('L'); r['D'] = pd['variants'][0].get('D')
            r['holes'] = [(h.get('thread') and 'M%d' % h['thread']) or round(h.get('d') or 0, 2) if h['kind'] == 'circle' else ('slot' if (h.get('slot') or {}).get('type') == 'slot' else 'poly') for v in v0 for h in v['holes']]
            r['marks'] = sum(len(v['marks']) for v in v0); r['size'] = [(v['w'], v['h'], v['role']) for v in v0]
            json.dump(pd, open('%s/pd/%s.json' % (out, n['pn']), 'w'), ensure_ascii=False)
            r['status'] = 'ok' if pd['variants'] and not pd['warn'] else 'warn'
        except Exception as e:
            r['status'] = 'err'; r['err_msg'] = traceback.format_exc()[-400:]
        rep.append(r); print(r['p'], r['status'], r.get('kind'), r.get('err'), flush=True)
    json.dump(rep, open(out + '/report.json', 'w'), ensure_ascii=False, indent=0)
    print(collections.Counter(r['status'] for r in rep))

if __name__ == '__main__': main(*sys.argv[1:5])
