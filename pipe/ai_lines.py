"""把读出来的零件形状叠回客户原图，看每条边、每个孔是不是压在图线上。
模型之间会犯一样的错，图线不会。结果三种：yes 全部吻合；no 外形找到了、但有孔或开口不在图上画的位置；
unknown 没找到（图没按比例、扫描太差、视图被打断），不作为依据。"""
import math
import threading

import numpy as np

import ai_geom as geom
import ai_pose as pose

SCALES = (1, .5, .2, .1, .25, .4, .3, .75, .125, .1667, .15, .0667, .05, .04, 2, 1.5, 3, 4, 5, .08, .3333, .025, .6, .7, .0833, .8, .35, .6667, 1.25, 2.5, .0625, .45)
_mupdf = threading.Lock()                                   # MuPDF 不能多线程
TURNS = [(r, m) for m in (1, -1) for r in (0, 90, 270, 180)]


def curves(flat):
    """展开图 → [(名称, 点列)]，第一条是外形"""
    ring = lambda es: np.array([p for e in es for p in geom.flatten([e], 1.0)]+[es[0][1]], float)
    out = [('外形', ring(flat.outer), 0)]
    for x, y, d in flat.holes:
        a = np.linspace(0, 2*math.pi, 73)
        out.append(('Ø%g 孔 (%g, %g)' % (d, round(x, 1), round(y, 1)), np.c_[x+d/2*np.cos(a), y+d/2*np.sin(a)], d/2))
    for es in flat.inner:
        p = ring(es)
        c = (p.min(0)+p.max(0))/2
        out.append(('开口 %.0f×%.0f (%.1f, %.1f)' % (*np.ptp(p, 0), *c), p, 0))
    return out


def turned(p, r, m):
    a = math.radians(r)
    q = p*[m, 1]
    return q @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])


def find(sheet, pts, scales, need):
    """在一页上找外形：(吻合率, 比例, 转向)。pts 为 mm"""
    t, best = sheet.small(), (0, 0, (0, 1))
    size = np.ptp(pts, 0).max()
    for turn in TURNS:
        for s in scales:
            k = s*pose.INCH*t.res
            if size*k < 0.035*max(t.ink.shape) or size*k > max(t.ink.shape):
                continue
            q = pose.sample([turned(pts, *turn)], 1/k)
            v = t.locate(q, k)[0]
            if v > best[0]+0.01:
                best = (v, s, turn)
        if best[0] >= need:
            break
    return best


def check(sheet, flat, need=0.93):
    """返回 dict(state, why, score, scale)"""
    cs = curves(flat)
    outer = cs[0][1]
    v, s, turn = find(sheet, outer, SCALES, 0.96)
    if v < 0.8:
        return dict(state='unknown', why=[], score=round(v, 3), scale=s)
    k = s*pose.INCH*sheet.res
    q = pose.sample([turned(outer, *turn)], 1/k)
    v, x, y = sheet.locate(q, k)
    if v < need or len(q) < 120:
        return dict(state='unknown', why=[], score=round(v, 3), scale=s)
    bad, soft = [], int(v < 0.985)
    for name, p, r in cs[1:]:
        if r and r*k < 4:
            soft += 1                                       # 图上太小，看不准
            continue
        g = pose.sample([turned(p, *turn)], 0.5/k)
        h = float(sheet.hit(g, k, x, y).mean())
        if h >= 0.96:                                       # 实测：读对的都在 0.97 以上，偏 1 mm 就掉到 0.91
            continue
        top, dx, dy = sheet.shift(g[::max(1, len(g)//500)], k, x, y, min(4.0, 24/k))
        if top >= 0.98 and max(abs(dx), abs(dy)) > 0.5:     # 挪一点就完全压上：位置或长度读偏了
            (ux, uy), = turned(np.array([[1.0, 0]]), *turn)  # 图上方向换回零件自己的 X、Y
            (vx, vy), = turned(np.array([[0, 1.0]]), *turn)
            bad.append('%s 偏了，往 X %+.1f、Y %+.1f mm 才压在图线上' % (name, dx*ux+dy*uy, dx*vx+dy*vy))
        elif h < 0.55:
            bad.append('%s 的位置原图上没有线（只压上 %.0f%%）' % (name, 100*h))
        else:
            soft += 1
    return dict(state='no' if bad else 'unknown' if soft else 'yes', why=bad, score=round(v, 3), scale=s)


def of_page(raw, page, res=2.0):
    with _mupdf:
        return pose.Sheet(raw/page['file'], page['page'], res)


VIEWS = (((1, 0, 0), (0, 1, 0)), ((1, 0, 0), (0, 0, 1)), ((0, 1, 0), (0, 0, 1)))


def check_body(sheet, body, need=0.985):
    """折弯件、型材、回转件：成形后的三个方向，至少两个方向的线条几乎全压在图上才算 yes。对不上不下结论"""
    rows = []
    for r, u in VIEWS:
        q = pose.outlines([body], r, u)[0]
        if q:
            rows.append((sum(float(np.hypot(*np.diff(p, axis=0).T).sum()) for p in q), q))
    rows.sort(key=lambda x: -x[0])
    if not rows:
        return dict(state='unknown', why=[], score=0, scale=0)
    t, best = sheet.small(), (0, 0)
    q = rows[0][1]
    size = np.ptp(np.vstack(q), 0).max()
    good, worst, scale = 0, 0.0, 0
    for turn in TURNS:                                      # 用最大的那个视图定比例
        for s in SCALES:
            k = s*pose.INCH*t.res
            if 0.035*max(t.ink.shape) <= size*k <= max(t.ink.shape):
                v = t.locate(pose.sample([turned(p, *turn) for p in q], 1/k), k)[0]
                if v > best[0]+0.01:
                    best = (v, s)
        if best[0] >= 0.96:
            break
    if best[0] < 0.85:
        return dict(state='unknown', why=[], score=round(best[0], 3), scale=best[1])
    k = best[1]*pose.INCH*sheet.res
    for _, q in rows:
        top = 0
        for turn in TURNS:
            p = pose.sample([turned(x, *turn) for x in q], 1/k)
            if len(p) >= 60:
                top = max(top, sheet.locate(p, k)[0])
            if top >= need:
                break
        good += top >= need
        worst = max(worst, top)
    return dict(state='yes' if good >= 2 else 'unknown', why=[], score=round(worst, 3), scale=best[1])


def of_shape(sheet, s):
    """一份几何对一页图"""
    if s.get('flat') is not None:
        r = check(sheet, s['flat'])
        if r['state'] != 'unknown' or s['kind'] == 'plate':
            return r
    return check_body(sheet, s['body'])
