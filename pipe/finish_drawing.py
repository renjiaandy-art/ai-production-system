"""成图整理。只处理图纸空间中的注释与辅助视图，不操作下料文件。"""

import math
import numpy as np
import drawcheck
from ezdxf.enums import TextEntityAlignment

INK = {"DIM": (0, 111, 136), "LEAD": (37, 80, 171), "NODE": (196, 47, 48)}


def ink(sh):
    d = sh.doc
    for name, rgb in INK.items():
        if name in d.layers:
            ly = d.layers.get(name)
            ly.rgb = rgb
            ly.dxf.lineweight = 18 if name != "NODE" else 20
    if "SX" in d.dimstyles:
        ds = d.dimstyles.get("SX")
        ds.dxf.dimlwd = ds.dxf.dimlwe = 18
    for e in sh.m:
        key = e.dxf.layer
        if e.dxftype() == "DIMENSION":
            e.dxf.layer = "DIM"
            for g in e.get_geometry_block() or []:
                if g.dxftype() == "POINT":
                    continue
                g.dxf.layer = "DIM"
                g.rgb = INK["DIM"]
                g.dxf.lineweight = 18
        elif key in INK:
            e.rgb = INK[key]
            e.dxf.lineweight = 20 if key == "NODE" else 18


def collect(entities):
    out = dict(texts=[], segs=[], solids=[], dims=[], circles=[])
    drawcheck.collect(entities, out)
    return out


def ring(sh, center, r, boxes=None):
    # 局部放大图的边界在数字处断开，给文字双侧留白。
    x, y = center
    if boxes is None:
        boxes = collect(sh.m)["texts"]
    n = 360
    keep = np.ones(n, bool)
    a = np.arange(n) * math.pi / 180
    xx = x + r * np.cos(a)
    yy = y + r * np.sin(a)
    for box in boxes:
        l, b, u, t = box["box"] if isinstance(box, dict) else box
        if x + r < l - 1 or x - r > u + 1 or y + r < b - 1 or y - r > t + 1:
            continue
        if isinstance(box, dict):
            (cx, cy), w, h, rot = box["obb"]
            theta = math.radians(rot)
            co = math.cos(theta)
            si = math.sin(theta)
            X = (xx - cx) * co + (yy - cy) * si
            Y = (yy - cy) * co - (xx - cx) * si
            pad = 0.32 if r < 8 else 0.65
            keep &= ~((abs(X) <= w / 2 + pad) & (abs(Y) <= h / 2 + pad))
        else:
            keep &= ~((xx >= l - 0.65) & (xx <= u + 0.65) & (yy >= b - 0.65) & (yy <= t + 0.65))
    if keep.all():
        sh.circle((x, y), r, "NODE")
        return 1
    start = int(np.where(~keep)[0][0])
    keep = np.r_[np.roll(keep, -start), False]
    for lo, hi in zip(
        np.where(np.diff(keep.astype(int)) == 1)[0] + 1,
        np.where(np.diff(keep.astype(int)) == -1)[0] + 1,
    ):
        if hi - lo >= 4:
            sh.m.add_arc(
                (x, y), r, (lo + start) % 360, (hi + start - 1) % 360, dxfattribs={"layer": "NODE"}
            )
    return round(float(keep[:n].mean()), 3)


def occupancy(sh, out, extra=()):
    # 2 mm 栅格。保留图框、技术栏、数字、所有正投影内部及放大图圆内区域。
    h, w = int(sh.PH / 2), int(sh.PW / 2)
    G = np.zeros((h, w), bool)

    def block(l, b, r, t, p=2):
        G[
            max(0, int((b - p) // 2)) : int((t + p) // 2) + 1,
            max(0, int((l - p) // 2)) : int((r + p) // 2) + 1,
        ] = True

    block(0, 0, sh.PW, 63, 0)
    block(0, 0, 29, sh.PH, 0)
    block(sh.PW - 9, 0, sh.PW, sh.PH, 0)
    block(0, sh.PH - 10, sh.PW, sh.PH, 0)
    for d in out["texts"]:
        block(*d["box"], p=2.5)
    for a, b, L, dim in out["segs"]:
        if L == "FRAME":
            continue
        block(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), 1.8)
    for x, y, r, L in out["circles"]:
        if L in ("OUT", "NODE"):
            block(x - r, y - r, x + r, y + r)
    for box in extra:
        block(*box)
    # 禁止把辅助图排到封闭的主视图里面。
    from shapely.ops import polygonize

    try:
        for poly in polygonize(
            [(a, b) for a, b, L, k in out["segs"] if L == "OUT" and k is None and a != b]
        ):
            if poly.area > 240:
                block(*poly.bounds)
    except ValueError:
        pass
    return G


def space(G, w, h, goal=None):
    W, H = math.ceil(w / 2) + 1, math.ceil(h / 2) + 1
    if H >= len(G) or W >= G.shape[1]:
        return
    C = np.pad(G.astype(int).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    a = C[H:, W:] + C[:-H, :-W] - C[H:, :-W] - C[:-H, W:]
    y, x = np.where(a == 0)
    if not len(y):
        return
    # 在可放区域内留均匀的侧边距
    d = np.ones_like(a, dtype=bool)
    d[:] = a == 0
    score = d.astype(float)
    for _ in range(14):
        d = d & np.roll(d, 1, 0) & np.roll(d, -1, 0) & np.roll(d, 1, 1) & np.roll(d, -1, 1)
        score += d
    cx, cy = x * 2 + W, y * 2 + H
    gx, gy = goal or (330, 170)
    i = np.argmax(score[y, x] - np.hypot(cx - gx, cy - gy) / 95)
    return (float(cx[i]), float(cy[i]))


def iso_entities(sh):
    es = list(sh.m)
    for i, e in enumerate(es):
        if e.dxftype() != "TEXT" or e.dxf.text.strip() != "轴测图(示意)":
            continue
        j = i
        while j and es[j - 1].dxftype() == "LINE" and es[j - 1].dxf.layer == "THIN":
            j -= 1
        if j < i - 2:
            lines = es[j:i]
            xy = np.asarray([(tuple(v.dxf.start)[:2], tuple(v.dxf.end)[:2]) for v in lines])
            mn = xy.min(axis=(0, 1))
            mx = xy.max(axis=(0, 1))
            pt = e.get_placement()[1]
            if abs((mn[0] + mx[0]) / 2 - pt[0]) < 1 and abs(mx[1] + 5 - pt[1]) < 1:
                return lines, e, xy, mn, mx


def enlarge(sh, extra=()):
    iso = iso_entities(sh)
    if not iso:
        return
    lines, title, xy, mn, mx = iso
    omit = set(lines + [title])
    out = collect([e for e in sh.m if e not in omit])
    occ = occupancy(sh, out, extra)
    w, h = mx - mn
    if w + h < 10:
        return
    for k in np.arange(min(2.6, 169 / max(w, h)), 1.035, -0.04):
        q = space(occ, max(w * k, 36) + 6, h * k + 15)
        if not q:
            continue
        x, y = q
        pts = (xy - (mn + mx) / 2) * k + (x, y - 4)
        for e, (a, b) in zip(lines, pts):
            e.dxf.start = a
            e.dxf.end = b
        title.set_placement((x, y + h * k / 2 + 1.5), align=TextEntityAlignment.MIDDLE_CENTER)
        return round(float(k), 2)
