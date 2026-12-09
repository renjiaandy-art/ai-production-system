import sys, time, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
import solid3d as S3
code, path, out = sys.argv[1], sys.argv[2], sys.argv[3]
t0 = time.time(); s = S3.part_solid(code, path); print('load', round(time.time() - t0, 1))
s, nb = S3.bent_frame(s); U, holes, hv = S3.main_view(s); ph, pl, cy, rin = S3.profile(s)
print('bends', nb, 'outline pts', len(U.exterior.coords), 'interiors', len(U.interiors), 'holes', len(holes), 'planes', len(pl), 'Rin', rin, 'bounds', [round(v, 1) for v in U.bounds])
fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 10), gridspec_kw=dict(height_ratios=[1, 3]))
for p in ph['vis']: a2.plot(*zip(*p), 'k', lw=0.8)
for p in ph['smooth']: a2.plot(*zip(*p), 'g', lw=0.5)
x, y = U.exterior.xy; a1.plot(x, y, 'k', lw=1)
for r in U.interiors: x, y = r.xy; a1.plot(x, y, 'b', lw=0.6)
for p in hv['smooth']: a1.plot(*zip(*p), 'g', lw=0.5)
for hx, hy, r in holes: a1.add_patch(plt.Circle((hx, hy), r, fill=False, color='r'))
for p in ph['vis']: pass
a1.set_aspect('equal'); a2.set_aspect('equal')
# profile in top subplot? swap: a1 = profile, a2 = main
fig.savefig(out, dpi=80)
