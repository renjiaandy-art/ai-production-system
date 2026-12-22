"""下料尺寸的依据。图纸或三维展开是真实尺寸，BOM 毛坯通常取整，只用来检查有没有取错视图、比例或版次。"""
import math

LIMIT = 1.0     # mm，超过即认为几何与清单不是同一件，停发待核
NOTE = 0.05     # mm，超过即在核对清单写明两个值


def settle(real, blank, limit=LIMIT):
    """返回 (下料尺寸, 最大差值)。尺寸保持真实几何的 X、Y 次序，绝不按毛坯缩放。差值超限时尺寸为 None。"""
    if not all(math.isfinite(v) and v > 0 for v in (*real, *blank)):
        return None, math.inf
    gap = max(abs(a - b) for a, b in zip(sorted(real), sorted(blank)))
    return (None if gap > limit else tuple(real)), gap


def text(size):
    return ' × '.join('%g' % round(v, 3) for v in size)
