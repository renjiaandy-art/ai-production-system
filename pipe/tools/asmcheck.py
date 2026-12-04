"""装配核对图：python asmcheck.py <web/d/代号> <out.png> [不画的BOM序号,…] [视角 iso|front|top|side]
把 geo/inst 里每个零件的外形轮廓(不画孔)投影出来，按 BOM 序号上色标注，便于和原图轴测/三视图对照。"""
import sys, json, math, numpy as np
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
D, out = sys.argv[1], sys.argv[2]; skip = set((sys.argv[3] if len(sys.argv) > 3 else '').split(',')) - {''}; view = sys.argv[4] if len(sys.argv) > 4 else 'iso'
geo = json.load(open(D + '/geo.json')); inst = json.load(open(D + '/inst.json'))['inst']
def rx(a): c, s = math.cos(a), math.sin(a); return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
def ry(a): c, s = math.cos(a), math.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
def rz(a): c, s = math.cos(a), math.sin(a); return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
V = {'iso': rx(math.radians(25)) @ ry(math.radians(-35)), 'front': np.eye(3), 'top': rx(math.radians(90)), 'side': ry(math.radians(90))}[view]
fig, ax = plt.subplots(figsize=(14, 9)); ax.set_aspect('equal'); ax.axis('off')
cols = plt.cm.tab20.colors; ci = {}; lab = {}
for k, p, occ, t, r in inst:
    if p in skip or p.split('.')[0] in skip: continue
    c = cols[ci.setdefault(p, len(ci)) % 20]
    for s in geo.get(k, []):
        if s['type'] != 'extrude': continue
        x, y, z = [math.radians(v) for v in s['rot']]; R = rx(x) @ ry(y) @ rz(z); P0 = np.array(s['pos'])
        prof = np.array(s['profile'] + [s['profile'][0]], float)
        for zz in (0, s['depth']):
            W = (np.c_[prof, np.full(len(prof), zz)] @ R.T + P0) @ V.T
            ax.plot(W[:, 0], W[:, 1], '-', color=c, lw=0.6)
        if p not in lab:
            m = (np.c_[prof, np.zeros(len(prof))] @ R.T + P0).mean(0) @ V.T; ax.text(m[0], m[1], p, fontsize=7, color=c); lab[p] = 1
fig.savefig(out, dpi=80, bbox_inches='tight'); print('ok', len(lab))
