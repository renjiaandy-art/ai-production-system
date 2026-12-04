import json, os, re, glob, collections, sys
sys.path.insert(0, 'aips'); import sxbom
dx = json.load(open('sx_dxf.json'))
# DXF by (pn without trailing A, item)
dxi = collections.defaultdict(list)
for d in dx:
    if d.get('pn'): dxi[(d['pn'][:-1] if d['pn'].endswith('A') else d['pn'], str(d.get('item') or ''))].append(d['path'])
hist = []   # (t, L, W, parent_dno, find, folder, dxf paths)
for p in glob.glob('plset/**/*-PL-*.xls', recursive=True):
    try: root = sxbom.read(p, 'h', '/nonexist')
    except Exception: continue
    folder = p.split('/')[1]
    for par, k, q, nm in sxbom.plate_list(root):
        dno = par.get('dno') or par['code']; paths = dxi.get((dno, k['find'])) or (dxi.get((dno, '')) if True else [])
        hist.append(dict(t=k['H'], L=k['L'], W=k['W'], par=dno, find=k['find'], folder=folder, dxf=paths))
print('hist plates', len(hist), 'with dxf', sum(1 for h in hist if h['dxf']))
res = {}
for f in sorted(glob.glob('aips/L1D*.json')):
    code = os.path.basename(f)[:-5]
    if code in ('L1D30697268',): pass
    root = json.load(open(f))['root']; rows = []
    for par, k, q, nm in sxbom.plate_list(root):
        dno = par.get('dno') or par['code']
        same_part = [h for h in hist if h['par'] == dno and h['find'] == k['find'] and h['dxf']]
        same_size = [h for h in hist if h['dxf'] and h['t'] == k['H'] and sorted([h['L'], h['W']]) == sorted([k['L'], k['W']])]
        rows.append(dict(dxf=nm, par=dno, find=k['find'], t=k['H'], L=k['L'], W=k['W'], same_part=[h['dxf'][0] for h in same_part][:3], same_size=[(h['par'], h['find'], h['dxf'][0]) for h in same_size][:5]))
    res[code] = rows
    a = sum(1 for r in rows if r['same_part']); b = sum(1 for r in rows if not r['same_part'] and r['same_size'])
    print(code, 'plates', len(rows), 'same part+find', a, 'same size only', b, 'none', len(rows) - a - b)
json.dump(res, open('histmatch.json', 'w'), ensure_ascii=False, indent=1)
# ---- 第二轮：同序号同厚度、一个边长相同（只差长度）→ 可拉伸
print('--- with stretch candidates')
for code, rows in res.items():
    root = json.load(open('aips/%s.json' % code))['root']
    for r in rows:
        if r['same_part'] or r['same_size']: r['cls'] = 'A' if r['same_part'] else 'B'; continue
        dims = {round(r['L']), round(r['W'])}
        c = [h for h in hist if h['dxf'] and h['find'] == r['find'] and h['t'] == r['t'] and ({round(h['L']), round(h['W'])} & dims)]
        r['stretch'] = [(h['par'], h['find'], h['L'], h['W'], h['dxf']) for h in c][:4]
        r['cls'] = 'C' if c else 'D'
    cnt = collections.Counter(r['cls'] for r in rows)
    print(code, dict(cnt), 'D:', [(r['find'], 't%g' % r['t'], int(r['L']), int(r['W'])) for r in rows if r['cls'] == 'D'])
json.dump(res, open('histmatch.json', 'w'), ensure_ascii=False, indent=1)
