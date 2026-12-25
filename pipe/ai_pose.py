"""总装定位的几何部分：零件特征、按“哪个面对哪个面”求位置、干涉和贴合、三维投影和客户原图线条逐件对照。
模型只给方向和对位关系，坐标全部由零件精确实体算出来，不采用模型心算的坐标。
总成坐标：主视图向右 +X，向上 +Z，往纸里 +Y（右手系）。"""
import math
import re

import numpy as np

from ai_geom import GeomError, need, num

DIRS = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}
AXES = 'XYZ'
INCH = 72/25.4


# ---------- 实体小工具 ----------
def bounds(s):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(s, b, False, False)
    q = b.Get()
    return np.array(q[:3]), np.array(q[3:])


def moved(s, R, T):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*[float(v) for i in range(3) for v in (*R[i], T[i])])
    return BRepBuilderAPI_Transform(s, t, True).Shape()


def compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def volume(s):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g)
    return g.Mass()


def features(s):
    """零件自己坐标里的平面和圆柱面，编号给模型引用"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    flat, cyl = {}, {}
    e = TopExp_Explorer(s, TopAbs_FACE)
    while e.More():
        f = TopoDS.Face_s(e.Current())
        e.Next()
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        a, k = g.Mass(), BRepAdaptor_Surface(f)
        rev = f.Orientation() == TopAbs_REVERSED
        if k.GetType() == GeomAbs_Plane:
            p, d = k.Plane().Location(), k.Plane().Axis().Direction()
            n = np.array([d.X(), d.Y(), d.Z()])*(-1 if rev ^ (not k.Plane().Direct()) else 1)
            off = float(n @ [p.X(), p.Y(), p.Z()])
            q = tuple(np.round(n, 4)+0.0)+(round(off, 2)+0.0,)
            flat.setdefault(q, dict(n=n, off=off, area=0))['area'] += a
        elif k.GetType() == GeomAbs_Cylinder:
            c = k.Cylinder()
            p, d, r = c.Axis().Location(), c.Axis().Direction(), c.Radius()
            d, p = np.array([d.X(), d.Y(), d.Z()]), np.array([p.X(), p.Y(), p.Z()])
            if d[np.argmax(abs(d))] < 0:
                d = -d
            flip = -1 if np.array([c.Axis().Direction().X(), c.Axis().Direction().Y(), c.Axis().Direction().Z()]) @ d < 0 else 1
            s0 = float(p @ d)
            p = p-d*s0
            u = k.LastUParameter()-k.FirstUParameter()
            inside = rev ^ (not c.Position().Direct())
            m = sorted(s0+flip*v for v in (k.FirstVParameter(), k.LastVParameter()))
            q = tuple(np.round(np.concatenate([p, d, [r]]), 2)+0.0)+(inside,)
            h = cyl.setdefault(q, dict(p=p, d=d, r=r, inside=inside, turn=0, lo=m[0], hi=m[1]))
            h['turn'] += u
            h['lo'], h['hi'] = min(h['lo'], m[0]), max(h['hi'], m[1])
    out, straight = {}, lambda v: max(abs(v)) > 1-1e-6
    ps = sorted(flat.values(), key=lambda f: -f['area'])
    for i, f in enumerate([f for f in ps if straight(f['n'])][:18]+[f for f in ps if not straight(f['n'])][:6], 1):
        out['P%d' % i] = dict(f, kind='plane')
    full = sorted((h for h in cyl.values() if h['turn'] > 2*math.pi-0.01), key=lambda h: -h['r'])
    part = sorted((h for h in cyl.values() if h['turn'] <= 2*math.pi-0.01 and h['r'] >= 8), key=lambda h: -h['r']*h['turn'])
    for i, h in enumerate(full[:20]+part[:6], 1):
        out['C%d' % i] = dict(h, kind='cyl', full=h['turn'] > 2*math.pi-0.01)
    return out


def say_features(F, lo, hi):
    ax = 'xyz'
    rows = ['外形 x %.2f～%.2f，y %.2f～%.2f，z %.2f～%.2f' % tuple(v for i in range(3) for v in (lo[i], hi[i]))]
    for k, f in F.items():
        if f['kind'] == 'plane':
            n = f['n']
            i = int(np.argmax(abs(n)))
            if abs(n[i]) > 1-1e-6:
                rows.append('%s 平面 %s=%.2f 朝 %s%s 面积 %.0f' % (k, ax[i], f['off']*n[i], '+' if n[i] > 0 else '-', ax[i], f['area']))
            else:
                rows.append('%s 斜面 法向 (%.4f,%.4f,%.4f) 面积 %.0f' % (k, *n, f['area']))
        else:
            i = int(np.argmax(abs(f['d'])))
            if abs(f['d'][i]) < 1-1e-6:                     # 斜孔：给两端圆心
                rows.append('%s %s Ø%.2f 斜轴 (%.4f,%.4f,%.4f)，两端圆心 %sa (%.2f,%.2f,%.2f)、%sb (%.2f,%.2f,%.2f)' % (
                    k, '孔' if f['inside'] else '外圆', 2*f['r'], *f['d'], k, *(f['p']+f['lo']*f['d']), k, *(f['p']+f['hi']*f['d'])))
                continue
            p = '，'.join('%s=%.2f' % (ax[j], f['p'][j]) for j in range(3) if j != i)
            rows.append('%s %s Ø%.2f%s 轴向 %s，轴心 %s，%s %.2f～%.2f' % (k, '孔' if f['inside'] else '外圆', 2*f['r'], '' if f['full'] else '（不满一圈，R%.2f）' % f['r'], ax[i], p, ax[i], f['lo'], f['hi']))
    return rows


# ---------- 求位置 ----------
def direction(v):
    if isinstance(v, str):
        need(v.strip().upper() in DIRS, '方向写法不对：%s' % v)
        return np.array(DIRS[v.strip().upper()], float)
    need(isinstance(v, list) and len(v) == 3, '方向写法不对：%s' % v)
    a = np.array([num(x) for x in v])
    need(np.linalg.norm(a) > 1e-6, '方向是零向量')
    return a/np.linalg.norm(a)


def rotation(pl):
    x, y = direction(pl.get('x')), direction(pl.get('y'))
    need(abs(x @ y) < 0.02, '局部 x、y 方向不垂直')
    y = y-x*(x @ y)
    y /= np.linalg.norm(y)
    R = np.array([x, y, np.cross(x, y)]).T
    for s in pl.get('spin') or []:
        a, t = str(s.get('axis')).upper(), math.radians(num(s.get('deg'), '转角'))
        need(a in AXES, '转角没写绕哪根轴')
        i = AXES.index(a)
        j, k = (i+1) % 3, (i+2) % 3
        M = np.eye(3)
        M[j, j] = M[k, k] = math.cos(t)
        M[j, k], M[k, j] = -math.sin(t), math.sin(t)
        R = M @ R
    return R


class Item:
    """总成里的一件。part 是同图号共用的 {shape, F, name…}"""

    def __init__(self, id, part):
        self.id, self.part, self.R, self.T = id, part, None, np.full(3, np.nan)

    def turn(self, R):
        self.R = R
        self.lo, self.hi = bounds(moved(self.part['shape'], R, (0, 0, 0)))

    def ref(self, name, i):
        """特征在总成第 i 轴上的坐标（未平移）"""
        n = str(name or '').strip()
        if n.lower() in ('min', 'max', 'mid'):
            return {'min': self.lo[i], 'max': self.hi[i], 'mid': (self.lo[i]+self.hi[i])/2}[n.lower()]
        m = re.fullmatch(r'([Cc]\d+)([ab])', n)
        if m and m[1].upper() in self.part['F']:            # 圆柱某一端的圆心
            c = self.part['F'][m[1].upper()]
            return float((self.R @ (c['p']+c['lo' if m[2] == 'a' else 'hi']*c['d']))[i])
        f = self.part['F'].get(n.upper())
        need(f is not None, '%s 没有特征 %s' % (self.id, n))
        if f['kind'] == 'plane':
            v = self.R @ f['n']
            need(abs(v[i]) > 0.9999, '%s 的 %s 不垂直于 %s 轴，不能用来定 %s' % (self.id, n, AXES[i], AXES[i]))
            return f['off']*v[i]
        v = self.R @ f['d']
        need(abs(v[i]) < 0.02, '%s 的 %s 轴线不垂直于 %s，不能用来定 %s，请改用两端圆心 %sa 或 %sb' % (self.id, n, AXES[i], AXES[i], n, n))
        return float((self.R @ f['p'])[i])

    def at(self, name, i):
        return self.ref(name, i)+self.T[i]

    def shape(self):
        return moved(self.part['shape'], self.R, self.T)


def solve(parts, ids, place):
    """对位关系 → 每件的旋转和平移。每根轴只能定一次，互相引用成圈或漏定都报错"""
    items = {i: Item(i, parts[i.split('#')[0]]) for i in ids}
    todo, errs, copy = {}, [], {}
    rows = {}
    for pl in place or []:
        if str(pl.get('id')) in items:                      # 多写了没有卡片的标准件不算错，不用它
            rows[str(pl['id'])] = pl
    for i, it in items.items():
        pl = rows.get(i)
        if not pl:
            errs.append('%s 没有给位置' % i)
            continue
        if pl.get('like'):                                  # 和另一件朝向相同、只是平移
            k = str(pl['like'])
            if k not in items or k == i or k.split('#')[0] != i.split('#')[0]:
                errs.append('%s 写的“同 %s”不成立，只能参照同一种件' % (i, k))
            else:
                copy[i] = (k, pl.get('shift') or [0, 0, 0])
            continue
        try:
            it.turn(rotation(pl))
            got = {}
            for f in pl.get('fix') or []:
                a = str(f.get('axis')).upper()
                need(a in AXES and len(a) == 1 and a not in got, '%s 的 %s 轴重复或写错' % (i, a))
                got[a] = f
            need(len(got) == 3, '%s 没有把 X、Y、Z 都定住' % i)
            for a, f in got.items():
                todo[i, AXES.index(a)] = f
        except GeomError as exc:
            errs.append(str(exc))
    while todo or copy:
        n = len(todo)+len(copy)
        for i, (k, d) in list(copy.items()):
            o = items[k]
            if o.R is None or np.isnan(o.T).any():
                continue
            del copy[i]
            try:
                need(isinstance(d, list) and len(d) == 3, '%s 的平移量要写三个数' % i)
                it, v = items[i], np.array([num(x, '平移量') for x in d])
                it.R, it.lo, it.hi, it.T = o.R, o.lo, o.hi, o.T+v
            except GeomError as exc:
                errs.append(str(exc))
        for (i, a), f in list(todo.items()):
            to, base = str(f.get('to') if f.get('to') is not None else '0').strip(), 0.0
            try:
                m = re.fullmatch(r'(.+#\d+)\.(\w+)', to)
                if m:
                    need(m[1] in items and m[1] != i, '%s 对位的 %s 不存在' % (i, m[1]))
                    o = items[m[1]]
                    if o.R is None or math.isnan(o.T[a]):
                        continue
                    base = o.at(m[2], a)
                else:
                    base = num(to, '%s 的对位目标' % i)
                items[i].T[a] = base+num(f.get('off') or 0, '偏移')-items[i].ref(f.get('my'), a)
            except GeomError as exc:
                errs.append(str(exc))
            del todo[i, a]
        if len(todo)+len(copy) == n:
            errs.append('对位关系成圈或引用了没定位的件：'+'、'.join(['%s %s' % (i, AXES[a]) for i, a in todo]+['%s 同 %s' % (i, k) for i, (k, _) in copy.items()]))
            break
    for i, it in items.items():
        if it.R is not None and np.isnan(it.T).any() and not any(i in e for e in errs):
            errs.append('%s 没有定住' % i)
    return items, list(dict.fromkeys(errs))


# ---------- 实体检查 ----------
def near(a, b, pad):
    (l1, h1), (l2, h2) = a, b
    return bool(np.all(l1-pad <= h2) and np.all(l2-pad <= h1))


def surface(s):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(s, g)
    return g.Mass()


def clashes(items, depth=0.5):
    """互相穿透的件。只算真正占了同一块体积的，贴合面不算"""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    sh = {i: it.shape() for i, it in items.items()}
    bb, out, touch = {i: bounds(s) for i, s in sh.items()}, [], {i: {} for i in sh}
    ks = list(sh)
    for n, i in enumerate(ks):
        for j in ks[n+1:]:
            if not near(bb[i], bb[j], 5):
                continue
            d = BRepExtrema_DistShapeShape(sh[i], sh[j])
            gap = d.Value() if d.IsDone() else 9
            touch[i][j] = touch[j][i] = gap
            if gap > 1e-3:
                continue
            c = BRepAlgoAPI_Common(sh[i], sh[j]).Shape()
            v = volume(c)
            thick = 2*v/max(surface(c), 1e-9)               # 平均厚度。尺寸取整造成的擦边很薄，不算
            if v > 1 and thick > depth and v > 1e-4*min(volume(sh[i]), volume(sh[j])):
                lo, hi = bounds(c)
                out.append(dict(a=i, b=j, vol=round(v, 1), thick=round(thick, 2), size=[round(float(x), 2) for x in hi-lo], at=[round(float(x), 1) for x in (lo+hi)/2]))
    return sorted(out, key=lambda c: -c['vol']), touch


# ---------- 投影和原图对照 ----------
def outlines(shapes, right, up, smooth=False):
    """消隐后每件看得见的线，二维点列 [[(u,v)…]…]，单位 mm"""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepLib import BRepLib
    from OCP.GCPnts import GCPnts_TangentialDeflection
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    n = np.cross(right, up)                                 # 朝向看图的人
    alg = HLRBRep_Algo()
    for s in shapes:
        alg.Add(s)
    alg.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*n), gp_Dir(*right))))
    alg.Update()
    alg.Hide()
    get, out = HLRBRep_HLRToShape(alg), []
    for s in shapes:
        rows = []
        for k in (get.VCompound, get.OutLineVCompound)+((get.Rg1LineVCompound,) if smooth else ()):
            c = k(s)
            if c is None or c.IsNull():
                continue
            BRepLib.BuildCurves3d_s(c)
            e = TopExp_Explorer(c, TopAbs_EDGE)
            while e.More():
                q = BRepAdaptor_Curve(TopoDS.Edge_s(e.Current()))
                t = GCPnts_TangentialDeflection(q, 0.15, 0.05)
                rows.append(np.array([(t.Value(i+1).X(), t.Value(i+1).Y()) for i in range(t.NbPoints())]))
                e.Next()
        out.append(rows)
    return out


def sample(rows, step):
    """点列按等间距取点"""
    out = []
    for p in rows:
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
        if d[-1] > step/2:
            t = np.linspace(0, d[-1], max(2, int(d[-1]/step)+1))
            out.append(np.c_[np.interp(t, d, p[:, 0]), np.interp(t, d, p[:, 1])])
    return np.vstack(out) if out else np.zeros((0, 2))


class Sheet:
    """客户装配图的一页，按线条做对照"""

    def __init__(self, path, page, res=2.0):
        import fitz
        with fitz.open(path) as d:
            pg = d[page]
            self.res = min(res, 5200/max(pg.rect.width, pg.rect.height))
            p = pg.get_pixmap(matrix=fitz.Matrix(self.res, self.res), colorspace=fitz.csGRAY)
        a = np.frombuffer(p.samples, np.uint8).reshape(p.height, p.stride)[:, :p.width]
        self.ink = np.pad(a < 170, ((0, a.shape[0] % 2), (0, a.shape[1] % 2)))
        self.grown = {}

    def small(self):
        """缩小的一份，用来快速试比例"""
        if not hasattr(self, '_small'):
            n = max(1, int(np.ceil(max(self.ink.shape)/1500)))
            H, W = (v//n//2*2 for v in self.ink.shape)
            t = object.__new__(Sheet)
            t.res, t.grown = self.res/n, {}
            t.ink = self.ink[:H*n, :W*n].reshape(H, n, W, n).any((1, 3))
            self._small = t
        return self._small

    def use(self, k):
        """按比例加粗线条作容差：实物 0.6 mm，至少一个像素、最多四个像素"""
        n = int(min(4, max(1, round(0.6*k))))
        if n not in self.grown:
            g = self.ink.copy()
            for _ in range(n):
                h = g.copy()
                h[1:] |= g[:-1]
                h[:-1] |= g[1:]
                h[:, 1:] |= g[:, :-1]
                h[:, :-1] |= g[:, 1:]
                g = h
            self.grown[n] = (g, np.fft.rfft2(g.astype(np.float32)))
        return self.grown[n]

    def locate(self, pts, k, top=1):
        """整套线在图面哪里最吻合：(吻合率, 左, 上)。k 为像素/mm"""
        q = np.round(np.c_[pts[:, 0]*k, -pts[:, 1]*k]).astype(int)
        o = q.min(0)
        q -= o
        fat, freq = self.use(k)
        H, W = fat.shape
        if q[:, 0].max() >= W or q[:, 1].max() >= H or len(q) < 20:
            return 0.0, 0, 0
        m = np.zeros((H, W), np.float32)
        np.add.at(m, (q[:, 1], q[:, 0]), 1)
        c = np.fft.irfft2(freq*np.conj(np.fft.rfft2(m)), s=(H, W))
        c = c[:H-q[:, 1].max(), :W-q[:, 0].max()]
        y, x = np.unravel_index(int(np.argmax(c)), c.shape)
        top = float(c[y, x]/len(q))
        y0, x0 = max(0, y-6), max(0, x-6)                   # 线条加粗过，最吻合的是一小片，取中心，不取边上那点
        near = np.argwhere(c[y0:y+7, x0:x+7] >= (top-0.01)*len(q))
        y, x = (near.mean(0)+[y0, x0]).round().astype(int)
        return top, int(x-o[0]), int(y-o[1])

    def hit(self, pts, k, x, y):
        """已知摆放位置时，每个点是否压在图线上"""
        q = np.round(np.c_[pts[:, 0]*k+x, -pts[:, 1]*k+y]).astype(int)
        fat, _ = self.use(k)
        H, W = fat.shape
        ok = (q[:, 0] >= 0) & (q[:, 0] < W) & (q[:, 1] >= 0) & (q[:, 1] < H)
        r = np.zeros(len(q), bool)
        r[ok] = fat[q[ok, 1], q[ok, 0]]
        return r

    def shift(self, pts, k, x, y, reach):
        """单件在附近挪多少最吻合：(吻合率, 右移 mm, 上移 mm)"""
        n = int(reach*k)
        q = np.round(np.c_[pts[:, 0]*k+x, -pts[:, 1]*k+y]).astype(int)
        pad = np.pad(self.use(k)[0], n+1)
        q = np.clip(q+n+1, n, [pad.shape[1]-n-1, pad.shape[0]-n-1])
        got = []
        for dy in range(-n, n+1):
            for dx in range(-n, n+1):
                if dx and dy and abs(dx)+abs(dy) > n:
                    continue
                got.append((float(pad[q[:, 1]+dy, q[:, 0]+dx].mean()), dx, dy))
        top = max(g[0] for g in got)
        flat = [g for g in got if g[0] >= top-0.01]         # 线条加粗过，最吻合的是一小片，取离原位最近那片的中心
        _, cx, cy = min(flat, key=lambda g: abs(g[1])+abs(g[2]))
        flat = [g for g in flat if abs(g[1]-cx) <= 8 and abs(g[2]-cy) <= 8]
        return top, sum(g[1] for g in flat)/len(flat)/k, -sum(g[2] for g in flat)/len(flat)/k
