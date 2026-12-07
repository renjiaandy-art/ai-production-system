"""网格装配核对图：python meshcheck.py <web/d/代号> <out.png> [不画的序号,…] [iso|front|top|side]  (mesh.bin 顶点投影，按 BOM 序号上色)"""
import sys, json, math, numpy as np
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
D, out = sys.argv[1], sys.argv[2]; skip = set((sys.argv[3] if len(sys.argv) > 3 else '').split(',')) - {''}; view = sys.argv[4] if len(sys.argv) > 4 else 'iso'
geo = json.load(open(D + '/geo.json')); inst = json.load(open(D + '/inst.json'))['inst']; mj = json.load(open(D + '/mesh.json'))
buf = open(D + '/mesh.bin', 'rb').read(); A = np.frombuffer(buf[:mj['posBytes']], np.float32)
def rx(a): c, s = math.cos(a), math.sin(a); return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
def ry(a): c, s = math.cos(a), math.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
V = {'iso': rx(math.radians(25)) @ ry(math.radians(-35)), 'front': np.eye(3), 'top': rx(math.radians(90)), 'side': ry(math.radians(90))}[view]
fig, ax = plt.subplots(figsize=(14, 9)); ax.set_aspect('equal'); ax.axis('off'); cols = plt.cm.tab20.colors; ci = {}; lab = {}
for k, p, occ, t, r in inst:
    if p in skip or p.split('.')[0] in skip: continue
    for s in geo.get(k, []):
        m = s.get('m')
        if not m or m not in mj['parts']: continue
        o, n = mj['parts'][m][0], mj['parts'][m][1]; P = A[o:o + n * 3].reshape(-1, 3)
        if len(P) > 40000: P = P[::max(1, len(P) // 40000)]
        W = P @ V.T; c = cols[ci.setdefault(p, len(ci)) % 20]
        ax.plot(W[:, 0], W[:, 1], ',', color=c, alpha=0.6)
        if p not in lab: mm = W.mean(0); ax.text(mm[0], mm[1], p, fontsize=8, color='k'); lab[p] = 1
fig.savefig(out, dpi=80, bbox_inches='tight'); print('ok', len(lab))
