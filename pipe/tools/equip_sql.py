"""设备总表(去重) → equipment 表 SQL（kind 按名称/型号判断，能力参数从型号里读）"""
import json, re, sys, time
d = json.load(open(sys.argv[1])); now = int(time.time())
def kind(n, m):
    s = n + ' ' + m
    if re.search(r'焊', n) and not re.search(r'切割', n): return 'WELD'
    if re.search(r'切管', s): return 'TUBE'
    if re.search(r'激光(?!打标)|光纤切割', s): return 'LASER'
    if re.search(r'折弯|WC67|WE67|PBB|PSH', s, re.I): return 'BEND'
    if re.search(r'锯床|带锯|锯', s): return 'SAW'
    if re.search(r'车床|车铣|CA6|CK6|CAK|TK3|HTC', s, re.I): return 'TURN'
    if re.search(r'铣|加工中心|VMC|HMC|镗', s, re.I): return 'MILL'
    if re.search(r'钻|攻丝|套扣', s): return 'DRILL'
    if re.search(r'焊|NB-|MIG|TIG', s, re.I): return 'WELD'
    if re.search(r'等离子|火焰|气割', s): return 'FLAME'
    if re.search(r'卷板|卷圆|W11', s): return 'ROLL'
    return 'OTHER'
def params(k, n, m, spec):
    p = {}
    if k == 'BEND':
        x = re.search(r'(\d{2,4})\s*[Tt/]\s*(\d{4})', m) or re.search(r'-(\d{2,4})\D+(\d{3,4})', m)
        if x: p['tonnage'] = int(x.group(1)); p['bend_len'] = int(x.group(2)) if int(x.group(2)) > 999 else int(x.group(2)) * 10
    if k == 'LASER':
        x = re.search(r'(\d+(?:\.\d+)?)\s*kw', n + m, re.I) or re.search(r'-(\d{4,5})(?:GS|KS|W)\b', m)
        if x: v = float(x.group(1)); p['power_kw'] = v / 1000 if v > 500 else v
        b = re.search(r'(?:^|[A-Z])(\d{2,3})(\d{2})(?=-)', m)
        if b: L, W = int(b.group(1)), int(b.group(2)); p['bed_l'] = L * 100 if L < 100 else L * 100; p['bed_w'] = W * 100
        LT = [[1, 10, 4], [1.5, 14, 5], [2, 16, 6], [3, 20, 8], [4, 22, 10], [6, 25, 16], [8, 30, 20], [10, 35, 25], [12, 40, 30], [15, 45, 35], [20, 50, 40], [30, 60, 50]]
        if p.get('power_kw'):
            r = [x for x in LT if x[0] <= p['power_kw']]
            if r: p['max_t_cs'], p['max_t_ss'] = r[-1][1], r[-1][2]
    if k in ('MILL', 'TURN') and spec:
        x = re.findall(r'\d+(?:\.\d+)?', spec)
        if x: p['max_mm'] = max(float(v) * (1000 if float(v) < 10 else 1) for v in x)
    return p
q = lambda s: "'" + str(s).replace("'", "''") + "'"
out = ['BEGIN;', 'DELETE FROM equipment;']
from collections import Counter; c = Counter()
for x in d:
    k = kind(x['设备名称'], x['型号']); c[k] += 1
    note = ' | '.join(v for v in ['工厂:' + x['工厂'], '编号:' + x['系统编号'] + ('(原 ' + x['设备编号'] + ')' if x['设备编号'] and x['设备编号'] not in x['系统编号'] else ''),
                                  ('位置:' + x['位置']) if x['位置'] else '', ('规格:' + x['规格']) if x['规格'] else '', ('精度:' + x['精度']) if x['精度'] else '',
                                  ('出厂:' + x['出厂日期']) if x['出厂日期'] else '', ('出厂编号:' + x['出厂编号']) if x['出厂编号'] else '', ('状态:' + x['状态']) if x['状态'] else '',
                                  ('检修月份:' + x['检修月份']) if x.get('检修月份') else '', ('备注:' + x['备注']) if x['备注'] else '', ('★待核对:' + x['待核对']) if x.get('待核对') else ''] if v)
    out.append('INSERT INTO equipment(kind,name,brand,model,params,qty,note,ocr,updated,by) VALUES(%s,%s,%s,%s,%s,1,%s,%s,%d,%s);' % (
        q(k), q(x['设备名称']), q(x['制造厂']), q(x['型号']), q(json.dumps(params(k, x['设备名称'], x['型号'], x['规格']), ensure_ascii=False)), q(note), q(x['系统编号']), now, q('导入:设备台账2026-12-04')))
out.append('COMMIT;')
open(sys.argv[2], 'w').write('\n'.join(out)); print(dict(c))
