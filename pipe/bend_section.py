"""由切点构造板厚两侧的同心弧。以实体端面消隐投影校验截面。单位为实物 mm。"""

import math
import numpy as np


def unit(a):
    return a / np.linalg.norm(a)


def normal(d):
    return np.array([-d[1], d[0]])


def section(Q, S, t, R, disp):
    q = np.asarray(Q, float) * S
    u = [unit(b - a) for a, b in zip(q, q[1:])]
    turn = [math.atan2(normal(a) @ b, a @ b) for a, b in zip(u, u[1:])]
    if not turn or not all(1e-6 < abs(a) < math.pi - 1e-5 for a in turn):
        raise ValueError("折弯转角无效")
    os = [0] + [(R + t) * math.tan(abs(a) / 2) for a in turn] + [0]
    # 从外侧虚交点退到切点。反向折弯的外侧会换面，不能直接偏移尖角折线。
    p = q[0] + math.copysign(t / 2, turn[0]) * normal(u[0])
    path = []
    corners = []
    for i, d in enumerate(u):
        length = disp[i] - os[i] - os[i + 1]
        if length <= 1e-6:
            raise ValueError("两折弯切点交叉")
        v = normal(d)
        b = p + length * d
        path.append((p, b, v))
        if i < len(turn):
            s = math.copysign(1, turn[i])
            c = b + s * (R + t / 2) * v
            p = c - s * (R + t / 2) * normal(u[i + 1])
            corners.append((c, -s * v, -s * normal(u[i + 1]), s))
    edges = []
    for sign in [1, -1]:
        for i, (p, b, v) in enumerate(path):
            edges.append((p + sign * t / 2 * v, b + sign * t / 2 * v, None, i))
            if i < len(turn):
                c, a, b, s = corners[i]
                radius = R + (0 if sign == s else t)
                edges.append((c + a * radius, c + b * radius, c, i))
    for j in [0, -1]:
        p = path[j][abs(j)]
        v = path[j][2]
        edges.append((p + t / 2 * v, p - t / 2 * v, None, None))
    return edges, corners


def mid_arc(a, b, c):
    return c + unit(a + b - 2 * c) * np.linalg.norm(a - c)


def verify(edges):
    import cadquery as cq
    from shapely.geometry import MultiLineString
    import proj3d

    oc = []
    paths = []

    def V(p):
        return cq.Vector(float(p[0]), float(p[1]), 0)

    for a, b, c, i in edges:
        if c is None:
            oc.append(cq.Edge.makeLine(V(a), V(b)))
            paths.append([a, b])
        else:
            oc.append(cq.Edge.makeThreePointArc(V(a), V(mid_arc(a, b, c)), V(b)))
            theta = math.atan2((a - c)[1], (a - c)[0])
            delta = math.atan2(normal(a - c) @ (b - c), (a - c) @ (b - c))
            paths.append(
                [
                    c + np.linalg.norm(a - c) * np.array([math.cos(k), math.sin(k)])
                    for k in np.linspace(theta, theta + delta, 121)
                ]
            )
    w = cq.Wire.assembleEdges(oc)
    s = cq.Solid.extrudeLinear(w, [], (0, 0, 30))
    if not s.isValid() or s.Volume() <= 0:
        raise ValueError("折弯截面体无效")
    lines = proj3d.hlr(s.wrapped, (0, 0, 1), (0, 1, 0))["vis"]
    err = MultiLineString(paths).hausdorff_distance(MultiLineString(lines))
    if not err < 0.055:
        raise ValueError("截面投影偏差 %.4f mm" % err)
    return float(err)


def arc(sh, a, b, c, layer="OUT"):
    t1, t2 = [math.degrees(math.atan2((p - c)[1], (p - c)[0])) % 360 for p in (a, b)]
    if (t2 - t1) % 360 > 180:
        t1, t2 = t2, t1
    return sh.m.add_arc(tuple(c), float(np.linalg.norm(a - c)), t1, t2, dxfattribs={"layer": layer})


def draw(sh, Q, S, t, R, disp, cut, check=True):
    edges, corners = section(Q, S, t, R, disp)
    err = verify(edges) if check else None
    for a, b, c, i in edges:
        if c is not None:
            arc(sh, a / S, b / S, c / S)
            continue
        if i in cut:
            u = unit(b - a)
            mid = np.dot((np.array(Q[i]) + Q[i + 1]) / 2 - a / S, u)
            sh.line(a / S, a / S + u * (mid - 1.6))
            sh.line(a / S + u * (mid + 1.6), b / S)
        else:
            sh.line(a / S, b / S)
    return err, corners
