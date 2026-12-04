"""螺纹孔识别与底孔标准（GB/T 196/197 粗牙，攻丝底孔按车间习惯）。
原图(波兰设计)画螺纹孔：内圈=螺纹小径 D1(实线整圆)、外圈=公称直径 D(3/4 细实线圆弧)。
工人拆图改画成攻丝底孔。系统一律按本表出底孔，不取图上圆的实测直径。"""
import math, re
# 公称 D: (螺距, 小径 D1, 车间底孔)
COARSE = {
    3: (0.5, 2.459, 2.5), 4: (0.7, 3.242, 3.3), 5: (0.8, 4.134, 4.2), 6: (1.0, 4.917, 5.0), 8: (1.25, 6.647, 6.8),
    10: (1.5, 8.376, 8.5), 12: (1.75, 10.106, 10.2), 14: (2.0, 11.835, 12.0), 16: (2.0, 13.835, 14.0), 18: (2.5, 15.294, 15.5),
    20: (2.5, 17.294, 17.5), 22: (2.5, 19.294, 19.5), 24: (3.0, 20.752, 21.0), 27: (3.0, 23.752, 24.0), 30: (3.5, 26.211, 26.5),
    36: (4.0, 31.670, 32.0), 42: (4.5, 37.129, 37.5), 48: (5.0, 42.587, 43.0),
}
# 原图里常见的"近似小径"画法（如 M8 画 6.4、M16 画 13.3），容差放宽到 ±6%
def thread_from_circle(d, major_arcs=()):
    """d=图上圆直径；major_arcs=同心圆弧直径列表(3/4 圆弧 = 螺纹大径)。→ (M, 底孔) 或 None"""
    for D in sorted(COARSE):
        p, d1, drill = COARSE[D]
        if any(abs(a - D) < 0.25 for a in major_arcs) and d < D: return D, drill
    return None

def thread_guess(d, tol=0.06):
    """没有大径圆弧时，按小径/底孔反查（只在上下文有 M 标注时采用）"""
    best = None
    for D, (p, d1, drill) in COARSE.items():
        for ref in (d1, drill):
            e = abs(d - ref) / ref
            if e <= tol and (best is None or e < best[0]): best = (e, D, drill)
    return (best[1], best[2]) if best else None

def parse_callouts(texts):
    """从标注文字里找螺纹/孔/沉孔：'4-M8'、'M16'、'2-Ø13'、'Ø11深5'、'沉孔Ø11*5-Ø7'… → dict"""
    out = {'threads': {}, 'holes': {}, 'cbore': []}
    for t in texts:
        if not t: continue
        s = t.replace('%%C', 'Ø').replace('%%c', 'Ø').replace('φ', 'Ø').replace('Φ', 'Ø').replace('×', 'X').replace('x', 'X').replace('*', 'X')
        for m in re.finditer(r'(?:(\d+)\s*[-X]\s*)?M(\d{1,2})(?![\d.])', s):
            n = int(m.group(1)) if m.group(1) else 1; D = int(m.group(2))
            if D in COARSE: out['threads'][D] = max(out['threads'].get(D, 0), n)
        for m in re.finditer(r'(?:(\d+)\s*[-X]\s*)?Ø\s*(\d+(?:\.\d+)?)', s):
            n = int(m.group(1)) if m.group(1) else 1; d = float(m.group(2)); out['holes'][d] = max(out['holes'].get(d, 0), n)
    return out

def norm_dim_text(t, meas):
    """把 DIMENSION 的文字(含 <> 占位)还原成人看到的文字"""
    t = t or ''
    v = ('%.2f' % meas).rstrip('0').rstrip('.') if isinstance(meas, (int, float)) else ''
    if not t or t == '<>': return v
    t = re.sub(r'\\[A-Za-z][^;]*;', '', t).replace('{', '').replace('}', '').replace('<>', v)
    return t.replace('%%C', 'Ø').replace('%%c', 'Ø').replace('%%D', '°').replace('%%d', '°').replace('%%P', '±')
