"""型材件：标准截面、定长实体、型材上的孔、长孔和切角，以及型材加工图。
截面坐标：长度沿 z（0～L），截面在 x-y 平面，包络左下角为原点。
tube [宽x,高y,壁厚]；pipe [外径,壁厚]；bar [直径]；square [边长]；flat [宽x,厚y]；angle [x边,y边,厚]，两边贴着 x=0 和 y=0；
channel [高y,腿宽x,腰厚,腿厚]，腰板贴着 x=0，腿朝 +x；ibeam [高y,腿宽x,腰厚,腿厚]，腰板居中。
cuts 是从型材上去掉的材料，每条沿 dir（x 或 y）方向看过去画，平面坐标 u=另一根截面轴，z=长度方向：
  {"dir":"x","hole":[u,z,直径]} | {"dir":"y","slot":{"x":u,"y":z,"len":总长,"w":宽,"ang":长向与 u 轴夹角}} | {"dir":"x","ring":[顶点表，同 outline 格式，x 写 u、y 写 z]}
  from、to 可选：只切 dir 方向这一段厚度，不写就切通。"""
import math
import re

import ai_geom as geom
from ai_geom import GeomError, need, num

# GB/T 706 热轧槽钢、工字钢：高,腿宽,腰厚,平均腿厚,每米重
CHANNEL = {'5': (50, 37, 4.5, 7, 5.438), '6.3': (63, 40, 4.8, 7.5, 6.634), '8': (80, 43, 5, 8, 8.045), '10': (100, 48, 5.3, 8.5, 10.007),
           '12': (120, 53, 5.5, 9, 12.059), '12.6': (126, 53, 5.5, 9, 12.318), '14a': (140, 58, 6, 9.5, 14.535), '14b': (140, 60, 8, 9.5, 16.733), '16a': (160, 63, 6.5, 10, 17.24),
           '16b': (160, 65, 8.5, 10, 19.752), '18a': (180, 68, 7, 10.5, 20.174), '18b': (180, 70, 9, 10.5, 23.0), '20a': (200, 73, 7, 11, 22.637), '20b': (200, 75, 9, 11, 25.777),
           '22a': (220, 77, 7, 11.5, 24.999), '22b': (220, 79, 9, 11.5, 28.453), '25a': (250, 78, 7, 12, 27.41), '25b': (250, 80, 9, 12, 31.335), '25c': (250, 82, 11, 12, 35.26),
           '28a': (280, 82, 7.5, 12.5, 31.427), '28b': (280, 84, 9.5, 12.5, 35.823), '28c': (280, 86, 11.5, 12.5, 40.219), '30a': (300, 85, 7.5, 13.5, 34.463), '30b': (300, 87, 9.5, 13.5, 39.173),
           '32a': (320, 88, 8, 14, 38.083), '32b': (320, 90, 10, 14, 43.107), '36a': (360, 96, 9, 16, 47.814), '36b': (360, 98, 11, 16, 53.466), '40a': (400, 100, 10.5, 18, 58.928), '40b': (400, 102, 12.5, 18, 65.208)}
IBEAM = {'10': (100, 68, 4.5, 7.6, 11.261), '12': (120, 74, 5, 8.4, 13.987), '14': (140, 80, 5.5, 9.1, 16.89), '16': (160, 88, 6, 9.9, 20.513), '18': (180, 94, 6.5, 10.7, 24.143),
         '20a': (200, 100, 7, 11.4, 27.929), '20b': (200, 102, 9, 11.4, 31.069), '22a': (220, 110, 7.5, 12.3, 33.07), '22b': (220, 112, 9.5, 12.3, 36.524), '25a': (250, 116, 8, 13, 38.105),
         '25b': (250, 118, 10, 13, 42.03), '28a': (280, 122, 8.5, 13.7, 43.492), '32a': (320, 130, 9.5, 15, 52.717)}
CN = {'tube': '矩形管', 'pipe': '圆管', 'angle': '角钢', 'channel': '槽钢', 'ibeam': '工字钢', 'flat': '扁钢', 'bar': '圆钢', 'square': '方钢'}
COUNT = dict(tube=3, pipe=2, angle=3, flat=2, bar=1, square=1, channel=4, ibeam=4)


def full_size(sec, size):
    """规格补全：槽钢、工字钢只写型号，或只写 高×腿宽×腰厚 时，按国标补腿厚"""
    size = [x for x in size or [] if x not in (None, '', 0)]
    if sec not in ('channel', 'ibeam'):
        return [num(x, '型材规格') for x in size or []]
    T = CHANNEL if sec == 'channel' else IBEAM
    if len(size or []) == 1:
        k = str(size[0]).lower().strip('#[ ')
        hit = T.get(k) or T.get(k+'a') or next((v for v in T.values() if v[0] == float(k) and float(k) >= 45), None) if re.fullmatch(r'[\d.]+[abc]?', k) else None
        need(hit, '查不到型号 %s' % size[0])
        return list(hit[:4])
    s = [num(x, '型材规格') for x in size or []]
    if len(s) == 3:
        hit = next((v for v in T.values() if abs(v[0]-s[0]) < .6 and abs(v[1]-s[1]) < 1.1 and abs(v[2]-s[2]) < .6), None)
        need(hit, '缺腿厚，国标里没有 %s' % '×'.join('%g' % x for x in s))
        s.append(hit[3])
    return s


def outline(sec, s):
    """截面外轮廓和内孔的点表"""
    if sec == 'tube':
        w, h, t = s
        need(2*t < min(w, h), '管壁厚不对')
        return [(0, 0), (w, 0), (w, h), (0, h)], [[(t, t), (w-t, t), (w-t, h-t), (t, h-t)]]
    if sec == 'flat':
        return [(0, 0), (s[0], 0), (s[0], s[1]), (0, s[1])], []
    if sec == 'square':
        return [(0, 0), (s[0], 0), (s[0], s[0]), (0, s[0])], []
    if sec == 'angle':
        a, b, t = s
        need(t < min(a, b), '角钢厚度不对')
        return [(0, 0), (a, 0), (a, t), (t, t), (t, b), (0, b)], []
    h, b, d, t = s
    need(2*t < h and d < b, '腰厚或腿厚不对')
    if sec == 'channel':
        return [(0, 0), (b, 0), (b, t), (d, t), (d, h-t), (b, h-t), (b, h), (0, h)], []
    m = (b-d)/2
    return [(0, 0), (b, 0), (b, t), (m+d, t), (m+d, h-t), (b, h-t), (b, h), (0, h), (0, h-t), (m, h-t), (m, t), (0, t)], []


def solid(j):
    """型材件 → 实体"""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    sec, L = j.get('sec'), num(j.get('L'), '长度')
    need(sec in COUNT, '型材类型没写：%s' % sec)
    s = full_size(sec, j.get('size'))
    need(len(s) == COUNT[sec] and min(s) > 0 and L > 0, '型材规格不全：%s %s' % (sec, j.get('size')))
    q = lambda pts: geom.ring([dict(x=x, y=y) for x, y in pts])
    if sec in ('bar', 'pipe'):
        r = s[0]/2
        need(sec == 'bar' or 2*s[1] < s[0], '管壁厚不对')
        flat = geom.Flat(circle(r, r, r), [circle(r, r, r-s[1])] if sec == 'pipe' else [])
        W = H = s[0]
    else:
        out, inner = outline(sec, s)
        flat = geom.Flat(q(out), [q(i) for i in inner])
        W, H = max(p[0] for p in out), max(p[1] for p in out)
    body = geom.solid(flat, L)
    full = geom.volume(body)
    for c in j.get('cuts') or []:
        body = BRepAlgoAPI_Cut(body, tool(c, W, H, L)).Shape()
    v = geom.volume(body)
    need(0.05*full < v <= full*(1+1e-9), '切掉的部分不对')
    need(not (j.get('cuts') and v > full*(1-1e-7)), '孔或切角没有切到型材上，位置不对')
    return body


def circle(x, y, r):
    """整圆拆成两段半圆弧"""
    a, b = (x-r, y), (x+r, y)
    return [('A', a, b, (x, y), r, False), ('A', b, a, (x, y), r, False)]


def profile2d(c):
    """一条 cut 的平面轮廓（u, z）"""
    if c.get('hole'):
        u, z, d = (num(v) for v in c['hole'])
        need(d > 0, '孔径须为正数')
        return circle(u, z, d/2)
    if c.get('slot'):
        return geom.slot_ring(c['slot'])
    need(c.get('ring'), '切口没有写形状')
    return geom.ring(c['ring'])


def tool(c, W, H, L):
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    d = str(c.get('dir') or '').lower()
    need(d in ('x', 'y'), '切口没写方向')
    e = profile2d(c)
    a = num(c['from']) if c.get('from') is not None else -1.0
    b = num(c['to']) if c.get('to') is not None else (W if d == 'x' else H)+1.0
    a, b = min(a, b), max(a, b)
    need(b-a > 1e-6, '切口深度是零')
    f = BRepPrimAPI_MakePrism(geom.face(e, [], []), gp_Vec(0, 0, b-a)).Shape()
    t = gp_Trsf()                                           # 平面 (u,z,深) → 实体坐标
    if d == 'x':
        t.SetValues(0, 0, 1, a, 1, 0, 0, 0, 0, 1, 0, 0)     # 深→x，u→y，z→z
    else:
        t.SetValues(1, 0, 0, 0, 0, 0, -1, b, 0, 1, 0, 0)    # u→x，z→z，深→-y（保持右手系）
    return BRepBuilderAPI_Transform(f, t, True).Shape()


def label(j):
    try:
        s = full_size(j['sec'], j['size'])
    except GeomError:
        s = j.get('size') or []
    return '%s %s' % (CN.get(j.get('sec'), '型材'), '×'.join('%g' % x if isinstance(x, (int, float)) else str(x) for x in s))


# ---------- 加工图 ----------
def sheet(base, info, j, body):
    """主视（腰板或大面）、俯视、端面三个视图，总长、截面和每个孔槽切角的定位尺寸"""
    import numpy as np
    import ai_pose as pose
    import proddraw as pd
    lo, hi = pose.bounds(body)
    W, H, L = (float(v) for v in hi-lo)
    views = dict(主视图=((0, 0, 1), (0, 1, 0)), 俯视图=((0, 0, 1), (1, 0, 0)), 端面=((1, 0, 0), (0, 1, 0)))      # (图上右, 图上上)
    cuts = j.get('cuts') or []
    side = dict(主视图=[c for c in cuts if c['dir'].lower() == 'x'], 俯视图=[c for c in cuts if c['dir'].lower() == 'y'])
    sh = pd.Sheet()
    lanes = {v: max(1, len(cs))+1 for v, cs in side.items()}
    S = next((s for s in pd.SCALES if L/s <= 270 and H/s <= 70 and W/s <= 60 and (H+W)/s+7.5*sum(lanes.values()) <= 160), pd.SCALES[-1])
    x0, y1 = 52.0, sh.PH-16-7.5*lanes['主视图']-6
    org = dict(主视图=(x0, y1-H/S))
    org['俯视图'] = (x0, org['主视图'][1]-28-7.5*lanes['俯视图']-W/S)
    org['端面'] = (x0+L/S+42, org['主视图'][1])
    for v, (r, u) in views.items():
        rows = pose.outlines([body], r, u, True)[0]
        p = np.vstack(rows).min(0)
        ox, oy = org[v]
        start = len(sh.m)
        for q in rows:
            sh.pl([(ox+(a-p[0])/S, oy+(b-p[1])/S) for a, b in q])
        w, h = ((W, H) if v == '端面' else (L, H if v == '主视图' else W))
        sh.occ.add(ox, oy, ox+w/S, oy+h/S)
        sh.view(start, S, (ox, oy))
        n = lanes.get(v, 1)
        sh.text('%s  %s' % (v, pd.sc_txt(S)), ox+w/S/2, oy+h/S+(7.5*n+5 if v != '端面' else 8), h=3.5)
        if v == '端面':
            sh.dim((ox, oy), (ox+W/S, oy), (ox, oy-9), 0, pd.fmt(round(W, 2)))
            sh.dim((ox+W/S, oy), (ox+W/S, oy+H/S), (ox+W/S+9, oy), 90, pd.fmt(round(H, 2)))
            continue
        sh.dim((ox, oy), (ox+L/S, oy), (ox, oy-9), 0, pd.fmt(round(L, 2)))
        sh.dim((ox, oy), (ox, oy+h/S), (ox-9, oy), 90, pd.fmt(round(h, 2)))
        for i, c in enumerate(side[v]):
            P = lambda a, z: (ox+z/S, oy+a/S)               # u 向上，z 向右
            pts = [q for e in profile2d(c) for q in geom.flatten([e], 2.0)]
            deep = W if v == '主视图' else H                  # 只开在背面那一侧的，画虚线并注明
            back = (num(c['from']) > deep/2 if c.get('from') is not None else False) if v == '主视图' else (num(c['to']) < deep/2 if c.get('to') is not None else False)
            if back:
                sh.pl([(P(*q)) for q in pts+pts[:1]], layer='HIDDEN')
            tail = '（背面一侧）' if back else '（正面一侧）' if c.get('from') is not None or c.get('to') is not None else ''
            us, zs = [max(0, min(h, q[0])) for q in pts], [max(0, min(L, q[1])) for q in pts]
            y = oy+h/S+7.5*(i+1)
            if c.get('hole') or c.get('slot'):
                cu, cz = (float(c['hole'][0]), float(c['hole'][1])) if c.get('hole') else (float(c['slot']['x']), float(c['slot']['y']))
                sh.line((P(cu, cz)[0]-3, P(cu, cz)[1]), (P(cu, cz)[0]+3, P(cu, cz)[1]), 'CENTER')
                sh.line((P(cu, cz)[0], P(cu, cz)[1]-3), (P(cu, cz)[0], P(cu, cz)[1]+3), 'CENTER')
                end = 0 if cz <= L/2 else L
                a, b = sorted((cz, end))
                sh.dim(P(cu, a) if a == cz else P(h, a), P(cu, b) if b == cz else P(h, b), (ox, y), 0, pd.fmt(round(b-a, 2)))
                if c.get('hole'):
                    lab = 'Ø%s' % pd.fmt(float(c['hole'][2]))
                else:
                    s = c['slot']
                    lab = '长孔 %s×%s' % (pd.fmt(float(s['len'])), pd.fmt(float(s['w'])))
                sh.leader(P(cu, cz), '%s，中心距下边 %s%s' % (lab, pd.fmt(round(cu, 2)), tail), pref=[-40, -60, -140, -120])
            else:
                a, b = min(zs), max(zs)
                sh.dim(P(max(us), a), P(max(us), b), (ox, y), 0, pd.fmt(round(b-a, 2)))
                m = (sum(us)/len(us), sum(zs)/len(zs))
                sh.leader(P(*m), '切除 %s×%s，从左端 %s 起%s' % (pd.fmt(round(b-a, 2)), pd.fmt(round(max(us)-min(us), 2)), pd.fmt(round(a, 2)), tail), pref=[-40, -60, -140, -120])
    notes = ['型材 %s，下料长 %s' % (label(j), pd.fmt(round(L, 2)))]+list(pd.STD['tech_profile'])
    if j['sec'] in ('channel', 'ibeam'):
        notes.append('腿部斜度和圆角按国标轧制，图中按平均腿厚画')
    if any(c.get('from') is not None or c.get('to') is not None for c in cuts):
        notes.append('单侧孔、槽只开一面，朝向见视图')
    sh.frame(dict(info, S=S, notes=notes+list(info.get('notes_extra') or [])))
    sh.save(base)
    return S
