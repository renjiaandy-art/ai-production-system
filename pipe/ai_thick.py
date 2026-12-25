"""板厚旁证。总图里很多板没有单独标板厚，模型只能按常理假设。总装定位后，把板的两个面叠回客户原图，
局部放大量两条线之间的实际距离：相符才放行，不符就把量到的数写进问题清单。尺寸仍以图上标注为准，这里只做核对"""
import numpy as np

import ai_pose as pose

REACH, FINE = 12.0, 0.1                                     # 在板面两侧各找多远、量到多细（mm）


def runs(prof, off, low):
    """覆盖率够高的连续段 → [(中心, 宽)]"""
    out, a = [], None
    for i, v in enumerate(list(prof >= low)+[False]):
        if v and a is None:
            a = i
        elif not v and a is not None:
            out.append((float((off[a]+off[i-1])/2), abs(float(off[i-1]-off[a]))))
            a = None
    return out


def faces(page, res, h, p, n2, t, low):
    """在一个视图里量一件。page 是打开的图页，p 是这件的线（mm），n2 是板厚方向在图面上的单位向量。量不了返回 None"""
    import fitz
    i = int(np.argmax(np.abs(n2)))                          # 0 左右向，1 上下向；斜放的不量
    if abs(n2[i]) < .999 or len(p) < 12:
        return None
    s = p[:, i]
    lo, hi = float(s.min()), float(s.max())
    if abs(hi-lo-t) > 0.15:
        return None
    k, got = h['k']/res, []                                 # 图面点/mm
    for f in (lo, hi):
        q = np.unique(np.round(p[np.abs(s-f) < .05][:, 1-i], 1))
        if len(q) < 6 or np.ptp(q) < 15:
            return None
        q = q[np.linspace(0, len(q)-1, min(len(q), 400)).astype(int)]
        a = np.array([[f-REACH, q.min()], [f+REACH, q.max()]])
        if i:
            a = a[:, ::-1]
        x, y = (h['x']+a[:, 0]*h['k'])/res, (h['y']-a[:, 1]*h['k'])/res
        box = fitz.Rect(min(x)-i, min(y)-1+i, max(x)+i, max(y)+1-i)
        m = fitz.Matrix(3, 1/(FINE*k)) if i else fitz.Matrix(1/(FINE*k), 3)
        px = page.get_pixmap(matrix=m, clip=box, colorspace=fitz.csGRAY)
        im = np.frombuffer(px.samples, np.uint8).reshape(px.height, px.stride)[:, :px.width] < 150
        if i:                                               # 统一成：行沿板边，列沿板厚
            im = im.T
            row = (h['x']+q*h['k'])/res*m.a-px.x
            pos = (h['y']/res-(px.y+np.arange(px.height)+.5)/m.d)/k
        else:
            row = (h['y']-q*h['k'])/res*m.d-px.y
            pos = ((px.x+np.arange(px.width)+.5)/m.a-h['x']/res)/k
        row = row.round().astype(int)
        row = row[(row >= 0) & (row < im.shape[0])]
        if len(row) < 5:
            return None
        got.append(runs(im[row].mean(0), pos-f, low))
    pairs = [(a[0], b[0], max(a[1], b[1])) for a in got[0] for b in got[1]]
    if not pairs:
        return None
    a, b, w = min(pairs, key=lambda r: abs(r[0])+abs(r[1])+3*abs(r[0]-r[1]))
    if min(t, t+b-a) < 2.2*w:                               # 板太薄，两条线几乎连在一起，量不准
        return None
    return dict(t=t+b-a, off=a)


def verdict(ts, t):
    """几处量到的板厚 → ('yes'|'no'|'unknown', 代表值)"""
    if not ts:
        return 'unknown', None
    tol = min(1.0, max(0.75, 0.02*t))
    near = [x for x in ts if abs(x-t) <= tol]
    if len(near)*2 >= len(ts):
        return 'yes', float(np.median(near))
    m = float(np.median(ts))
    return ('no', m) if abs(m-t) > 1.5*tol and np.ptp(ts) <= 1.5 else ('unknown', m)


def measure(raw, pages, sheets, g, flats):
    """flats = {件号: 展开几何和板厚 dict(flat, t)}。每块平板量板厚和长宽三个方向。
    返回 {件号: dict(t=(结论, 量到, 处数), a=…, b=…, face=板面视图里露出来的线吻合多少)}"""
    import fitz
    from ai_asm import VIEWS
    out, books = {}, {}
    try:
        for f, t in flats.items():
            mine = {i: it for i, it in g['items'].items() if i.split('#')[0] == f}
            if not mine:
                continue
            lo, hi = pose.bounds(next(iter(mine.values())).part['shape'])
            size = hi-lo
            z = int(np.argmin(np.abs(size-t)))
            out[f] = dict(face=0.0)
            for name, ax in zip('tab', [z]+[x for x in range(3) if x != z]):
                seen, hid = [], []
                for i, it in mine.items():
                    n = it.R[:, ax]
                    for h in g['reg']:
                        r, u = (np.array(v, float) for v in VIEWS[h['view']])
                        n2 = np.array([n @ r, n @ u])
                        got = h['part'].get(i)
                        if name == 't' and got and np.hypot(*n2) < .05:         # 正对板面的视图
                            own = pose.sample(pose.outlines([it.shape()], r, u)[0], 1/h['k'])
                            if len(got[2]) >= .8*len(own):
                                out[f]['face'] = max(out[f]['face'], got[0])
                        if h['score'] < .85 or np.hypot(*n2) < .99:
                            continue
                        if h['sheet'] not in books:
                            books[h['sheet']] = fitz.open(raw/pages[h['sheet']]['file'])
                        page, res = books[h['sheet']][pages[h['sheet']]['page']], sheets[h['sheet']].res
                        m = faces(page, res, h, got[2], n2, size[ax], .75) if got and got[0] >= .85 else None
                        if m:
                            seen.append(m['t'])
                        elif not seen:                      # 被别的件挡住，图上是虚线
                            m = faces(page, res, h, pose.sample(pose.outlines([it.shape()], r, u)[0], 2), n2, size[ax], .42)
                            if m:
                                hid.append(m['t'])
                ts = seen or hid
                out[f][name] = verdict(ts, float(size[ax]))+(len(ts),)
    finally:
        for b in books.values():
            b.close()
    return out


def proven(v, m):
    """两遍读数的疑点能不能由图面线条消掉。返回放行理由，消不掉返回空"""
    if not m or v.get('ok'):
        return ''
    guess, yes = set(v.get('guess') or []), lambda *ks: all(m[k][0] == 'yes' for k in ks)
    if v.get('same') and guess and yes('t'):                # 两个模型读数一致，只是有的尺寸图上没单独标
        if guess == {'t'}:
            return '两个模型读数一致，板厚图上没单独标，在原图线条上量得 %.1f mm' % m['t'][1]
        if guess <= {'t', 'outline'} and yes('a', 'b') and m['face'] >= .97:
            return '两个模型读数一致，没单独标的外形和板厚都和原图线条吻合'
    if v.get('other_t') and guess <= {'t'} and yes('t'):
        return '两个模型外形一致，板厚一个读 %g、一个读 %g，在原图线条上量得 %.1f mm' % (float(v['read']['t']), v['other_t'], m['t'][1])
    if v.get('backed') and guess <= {'t'} and yes('t', 'a', 'b') and m['face'] >= .97 and not (v['read'].get('holes') or v['read'].get('slots') or v['read'].get('cutouts')):
        return '两个模型读法不同，长、宽、板厚三个方向都按原图线条量过，和采用的这份相符'
    return ''
