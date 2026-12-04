"""把 asm/<项目>_<图号>.json 的真实装配位置写进总成三维模型(替换平铺)。placed 里可以是零件 {'part_no',pos,rot}，
也可以是子部件 {'sub': 图号, pos, rot}(该子部件自己的 asm 文件按此位姿整体放进来，可多层)。
python3 asm_to_spec.py 项目 顶层图号 [MES总成代号]"""
import json, sys, collections, math, os
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
import numpy as np
def R(rot):
    rx, ry, rz = [math.radians(a) for a in (rot or [0, 0, 0])]
    X = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]]); Y = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]]); Z = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    return X @ Y @ Z            # three.js Euler 'XYZ'
def euler(m):                    # 矩阵 → three.js 'XYZ' 欧拉角(度)
    y = math.asin(max(-1, min(1, m[0, 2])))
    if abs(m[0, 2]) < 0.9999999: x = math.atan2(-m[1, 2], m[2, 2]); z = math.atan2(-m[0, 1], m[0, 0])
    else: x = math.atan2(m[2, 1], m[1, 1]); z = 0
    return [round(math.degrees(a), 4) for a in (x, y, z)]
def expand(code, no, M=np.eye(3), T=np.zeros(3), depth=0, issues=None):
    f = RKR + '/asm/%s_%s.json' % (code, no)
    if not os.path.exists(f): raise SystemExit('缺子部件装配：%s' % no)
    d = json.load(open(f)); out = []
    if issues is not None: issues += ['%s：%s' % (no, x) for x in d.get('issues', [])]
    for it in d['placed']:
        m2 = M @ R(it.get('rot')); t2 = M @ np.array(it.get('pos', [0, 0, 0]), float) + T
        if it.get('sub'): out += expand(code, it['sub'], m2, t2, depth + 1, issues)
        else: out.append({'part_no': it['part_no'], 'pos': [round(v, 3) for v in t2], 'rot': euler(m2), **({'shapes': it['shapes']} if it.get('shapes') else {})})
    return out
if __name__ == '__main__':
    code, no = sys.argv[1], sys.argv[2]; top = sys.argv[3] if len(sys.argv) > 3 else no
    iss = []; placed = expand(code, no, issues=iss)
    mf = RKR + '/work/model_%s_%s.json' % (code, top); spec = json.load(open(mf))
    ps = json.load(open(RKR + '/work/%s_payloads.json' % code)); P = next(p for p in ps if p['assembly']['code'] == top)
    byref = {o['id']: o for o in spec['objects']}; rows = {r['part_no']: r for r in P['parts']}
    g = collections.OrderedDict()
    for it in placed: g.setdefault(it['part_no'], []).append(it)
    miss = []
    for pn, its in g.items():
        r = rows.get(pn); o = byref.get(r.get('model_ref')) if r else None
        pf = RKR + '/out/p3d/%s/%s.json' % (code, pn)
        if not o and r and os.path.exists(pf):     # 平铺时还没实体的件(如后补的辊子)：用零件实体新建一个对象
            o = dict(json.load(open(pf))['object'], id='P_' + pn, qty=r.get('qty') or 1, note='【已按图装配·' + (r.get('name') or '') + '】' + (json.load(open(pf))['object'].get('note') or ''))
            spec['objects'].append(o); r['model_ref'] = o['id']
        if not o: miss.append(pn); continue
        shs = json.load(open(RKR + '/out/p3d/%s/%s.json' % (code, pn)))['object']['shapes']
        R0 = R(shs[0].get('rot')); p0 = np.array(shs[0].get('pos') or [0, 0, 0], float); o['shapes'] = []
        for it in its:          # 第 1 段按 placed 的位姿放；其余段(轴头/轮毂等)保持相对第 1 段的位置
            Mp = R(it['rot']); Tp = np.array(it['pos'], float)
            if it.get('shapes'):    # 折弯件按折好的形状给出(placed 里的 shapes，坐标在部件坐标系)
                for sh in it['shapes']: o['shapes'].append(dict(sh, pos=[round(v, 3) for v in Mp @ np.array(sh['pos'], float) + Tp], rot=euler(Mp @ R(sh.get('rot')))))
                continue
            for k, sh in enumerate(shs):
                if k == 0: o['shapes'].append(dict(sh, pos=it['pos'], rot=it['rot'])); continue
                rel = R0.T @ R(sh.get('rot')); tr = R0.T @ (np.array(sh.get('pos') or [0, 0, 0], float) - p0)
                o['shapes'].append(dict(sh, pos=[round(v, 3) for v in Mp @ tr + Tp], rot=euler(Mp @ rel)))
        o['note'] = (o.get('note') or '').replace('【零件平铺·', '【已按图装配·')
    left = [o for o in spec['objects'] if '零件平铺' in (o.get('note') or '')]
    if g:   # 已有真实装配：没装上的件不再平铺(会把视图拉乱)，列进疑问
        spec['objects'] = [o for o in spec['objects'] if o not in left]
        iss += ['未装配(三维里暂不显示)：%s %s' % (o.get('no') or '', o.get('name')) for o in left]
    spec['source'] = ('按图纸装配' if not left else '部分按图纸装配(还有 %d 种零件平铺待装)' % len(left))
    spec['issues'] = iss
    json.dump(spec, open(mf, 'w'), ensure_ascii=False); print('ok', len(g), '种已装配；未装配', len(left), '；找不到模型', miss[:5])
