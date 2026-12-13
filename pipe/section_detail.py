"""截取已校核的正投影，按比例画带索引的折弯节点。"""

import math
import numpy as np
import finish_drawing as F
from ezdxf.path import make_path
from shapely.geometry import LineString, Point
from drawcheck import seg_box


def fit(v):
    a, b = v[0], v[-1]
    if len(v) < 3 or math.dist(a, b) < 1e-8:
        return
    p = v[len(v) // 2]
    A = np.vstack([p - a, b - a])
    y = np.sum(A * A, axis=1)
    if abs(np.linalg.det(A)) < 1.0e-10:
        return
    c = a + np.linalg.solve(2 * A, y)
    rn = np.linalg.norm(v - c, axis=1)
    if np.ptp(rn) < 1e-5:
        return c, rn[0]


def place(sh, items, S, R, t, extra=()):
    if S < 1.5:
        return
    out = F.collect(sh.m)
    rects = [d["box"] for d in out["texts"]]
    occ = F.occupancy(sh, out, extra)
    used = [d["s"] for d in out["texts"] if d["layer"] == "NODE"]
    tag = next((k for k in "DEFGHJKLMNPQ" if k not in used), None)
    if tag is None:
        return
    arcs = []
    pl = []
    for e in items:
        if not e.is_alive:
            continue
        pts = np.array([tuple(p)[:2] for p in make_path(e).flattening(0.002, segments=12)])
        if len(pts) < 2:
            continue
        pl.append(pts)
        if e.dxftype() == "ARC":
            rr = e.dxf.radius * S
            if abs(rr - R) < 0.02:
                mid = pts[len(pts) // 2]
                a = math.dist(pts[0], pts[-1]) * S
                arcs.append((a, mid))
    if not arcs:
        return
    spots = []
    for radius in (33, 30, 27, 24, 21):
        target = F.space(occ, 2 * radius + 9, 2 * radius + 24, (336, 234))
        if target:
            spots.append((radius, target))
    if not spots:
        return
    for chord, mid in sorted(arcs, key=lambda q: -q[0]):
        for radius, target in spots:
            Sd = next(
                (
                    s
                    for s in (0.5, 1, 1.5, 2, 2.5, 3, 4, 5)
                    if radius * s >= (R + t) * 1.65 and radius * s / S >= 3.2
                ),
                None,
            )
            if not Sd or S / Sd < 1.6:
                continue
            sr = radius * Sd / S
            if sr > 12:
                continue
            x, y = mid
            if any(
                math.dist(mid, (a, b)) < sr + r + 2 for a, b, r, L in out["circles"] if L == "NODE"
            ):
                continue
            if min(x - 28, sh.PW - 9 - x, y - 66, sh.PH - 10 - y) < sr:
                continue
            cand = None
            for reach in (9, 13, 18, 23, 28, 34):
                for ang in (
                    35,
                    -35,
                    145,
                    -145,
                    55,
                    -55,
                    125,
                    -125,
                    75,
                    -75,
                    105,
                    -105,
                    22,
                    -22,
                    158,
                    -158,
                ):
                    u = np.array([math.cos(math.radians(ang)), math.sin(math.radians(ang))])
                    loc = mid + u * (sr + reach)
                    a, b = loc
                    if not (33 < a < sh.PW - 13 and 71 < b < sh.PH - 14):
                        continue
                    if abs(target[0] - a) < radius + 7 and abs(target[1] - b) < radius + 17:
                        continue
                    box = (a - 4, b - 4, a + 4, b + 4)
                    start = mid + u * sr
                    end = loc - u * 3.2
                    if any(F.drawcheck.ov(box, z) > 0 or seg_box(start, end, z) for z in rects):
                        continue
                    if any(seg_box(p, q, box) for p, q, L, _ in out["segs"] if L != "FRAME"):
                        continue
                    cand = (loc, start, end)
                    break
                if cand:
                    break
            if not cand:
                continue
            origin = np.array(target) - [0, 1]
            circle = Point(*origin).buffer(radius - 0.25, 128)
            parts = []
            for path in pl:
                a = LineString((path - mid) * S / Sd + origin).intersection(circle)
                for g in getattr(a, "geoms", [a]):
                    if g.geom_type == "LineString" and g.length > 0.01:
                        parts.append(np.asarray(g.coords))
            if len(parts) < 2:
                continue
            loc, start, end = cand
            F.ring(sh, mid, sr, out["texts"])
            sh.line(start, end, "NODE")
            sh.circle(loc, 3.2, "NODE")
            sh.text(tag, *loc, 3.5, layer="NODE")
            sh.circle(origin, radius, "NODE")
            from proddraw import sc_txt, fmt

            for a in parts:
                sol = fit(a)
                if sol and len(a) > 4:
                    from bend_section import arc

                    arc(sh, a[0], a[-1], sol[0])
                else:
                    sh.pl(a.tolist())
            sh.node_title(tag, "折弯  " + sc_txt(Sd), origin[0], origin[1] + radius + 6)
            sh.text(
                "内 R%s   外 R%s   t = %s" % (fmt(R), fmt(R + t), fmt(t)),
                origin[0],
                origin[1] - radius - 5,
                3,
                layer="DIM",
            )
            return dict(
                letter=tag, center=origin.tolist(), radius=radius, scale=Sd, source=mid.tolist(), sr=sr
            )


def snap_radius(sh, items, scale, R):
    """把半径引线端点从虚尖角移到对应内圆弧中点，保留尾端排布。"""
    from bend_section import mid_arc

    arcs = []
    for e in items:
        if e.is_alive and e.dxftype() == "ARC" and abs(e.dxf.radius * scale - R) < 0.015:
            c = np.array(tuple(e.dxf.center)[:2])
            a = np.array(tuple(e.start_point)[:2])
            b = np.array(tuple(e.end_point)[:2])
            arcs.append(mid_arc(a, b, c))
    if not arcs:
        return
    es = list(sh.m)
    for i, e in enumerate(es):
        if e.dxftype() != "TEXT" or e.dxf.layer != "DIM" or e.dxf.text != "R%g" % R:
            continue
        if i < 2:
            continue
        line, head = es[i - 2 : i]
        if line.dxftype() != "LINE" or head.dxftype() != "SOLID":
            continue
        p = np.array(tuple(line.dxf.start)[:2])
        b = np.array(tuple(line.dxf.end)[:2])
        if math.dist(tuple(head.dxf.vtx0)[:2], p) > 0.05:
            continue
        tip = min(arcs, key=lambda a: math.dist(a, p))
        shift = tip - p
        if np.linalg.norm(shift) > max(4.0, R / scale * 0.9):
            continue
        if np.linalg.norm(shift) > 0.02:
            head.translate(*shift, 0)
            line.dxf.start = tip
            line.dxf.end = b + shift
            e.translate(*shift, 0)
            others = F.collect([g for g in sh.m if g != e])

            def free():
                v = F.collect([e])["texts"][0]
                return not any(
                    seg_box(a, b, v["box"]) and F.drawcheck.seg_obb(a, b, v["obb"], 0.15)
                    for a, b, L, k in others["segs"]
                ) and not any(F.drawcheck.ov(t["box"], v["box"]) > 0.15 for t in others["texts"])

            if not free():
                a = math.radians(e.dxf.rotation)
                vec = np.array([-math.sin(a), math.cos(a)])
                for dist in (-3.7, -4.2, -4.7, -5.1, -5.6, 1.0, 1.5):
                    e.translate(*(vec * dist), 0)
                    if free():
                        break
                    e.translate(*(-vec * dist), 0)


def blank_iso(sh, src, t, extra=()):
    """由展开下料几何拉伸后投影。与成形件轴测明确区分。"""
    import proddraw as P
    from hlr import project, make_view

    out = F.collect(sh.m)
    G = F.occupancy(sh, out, extra)
    if not F.space(G, 75, 38):
        return
    meshes = P.part_meshes(src, t, None)
    if not meshes:
        return
    xyz = np.vstack([m["V"] for m in meshes])
    cands = []
    for fwd in [(-0.68, 1, -0.68), (-1, 0.68, -0.68), (-0.48, 1, -0.48), (-1, 0.48, -0.48)]:
        vw = make_view(fwd, (0, 0, 1))
        w, h = [np.ptp(xyz @ v) for v in vw[:2]]
        for width in range(148, 63, -6):
            ht = width * h / w
            if ht > 107:
                continue
            spot = F.space(G, width + 10, ht + 22, (336, 190))
            if spot:
                cands.append((width * ht, spot, width, ht, vw, max(w, h) / 900))
                break
    if not cands:
        return
    _, spot, width, ht, vw, pix = max(cands, key=lambda q: q[0])
    pr = project(meshes, vw, pix)
    k = min(width / pr["w"], ht / pr["h"])
    a, b = spot
    ox = a - pr["w"] * k / 2
    oy = b - pr["h"] * k / 2 - 4

    def point(p):
        return (ox + p[0] * pr["pix"] * k, oy + p[1] * pr["pix"] * k)

    for segs in pr["segs"].values():
        for p, q in segs:
            sh.line(point(p), point(q), "THIN")
    sh.text("展开坯料轴测图（示意）", a, oy + pr["h"] * k + 6, h=3)
    return round(width, 1)
