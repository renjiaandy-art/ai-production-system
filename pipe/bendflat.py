"""多道折弯板的成形截面 ⇄ 展开长。一次算出展开总长、各折弯线位置和切点，供下料图和三维共用同一组数。

K 系数必须由调用方给出（客户图、材料试折或本厂折弯表），这里不设默认值，避免把假定值当成依据。
"""
import math


def develop(points, t, ri, k, side='outer'):
    """points 为截面一侧的尖角折线（mm）。side 说明这条线在每道弯的外侧、内侧，或逐弯给出列表。

    返回 {'length', 'bends': [{'line', 'start', 'end', 'deg', 'dir'}], 'flats'}，位置均从首点沿展开方向量。
    dir 为 1 表示左弯，-1 表示右弯。
    """
    if not (t > 0 and ri >= 0 and 0 < k <= .5):
        raise ValueError('板厚、内半径或 K 系数无效')
    legs = [math.dist(a, b) for a, b in zip(points, points[1:])]
    if not legs or min(legs) <= 0:
        raise ValueError('截面至少需要一段非零长度的直边')
    n = len(legs)-1
    sides = [side]*n if isinstance(side, str) else list(side)
    if len(sides) != n or any(s not in ('outer', 'inner') for s in sides):
        raise ValueError('每道弯都要说明尺寸线在外侧还是内侧')
    turns, setback = [], []
    for (a, b, c), s in zip(zip(points, points[1:], points[2:]), sides):
        u, v = (b[0]-a[0], b[1]-a[1]), (c[0]-b[0], c[1]-b[1])
        turn = math.atan2(u[0]*v[1]-u[1]*v[0], u[0]*v[0]+u[1]*v[1])
        if not 1e-9 < abs(turn) < math.pi-1e-6:
            raise ValueError('折弯角为零或对折，需单独处理')
        turns.append(turn)
        setback.append((ri+t if s == 'outer' else ri)*math.tan(abs(turn)/2))
    pads = [0, *setback, 0]
    flats = [leg-pads[i]-pads[i+1] for i, leg in enumerate(legs)]
    if min(flats) < -1e-9:
        raise ValueError('直边不足以容纳相邻两道弯，请核对内半径和边长')
    pos, bends = 0, []
    for i, flat in enumerate(flats):
        pos += flat
        if i < n:
            arc = abs(turns[i])*(ri+k*t)
            bends.append(dict(line=pos+arc/2, start=pos, end=pos+arc, deg=math.degrees(abs(turns[i])), dir=1 if turns[i] > 0 else -1))
            pos += arc
    return dict(length=pos, bends=bends, flats=flats)
