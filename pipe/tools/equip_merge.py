import sys, os, re, json, openpyxl, xlrd, datetime
D = sys.argv[1]; OUT = sys.argv[2]
def s(v):
    if v is None: return ''
    if isinstance(v, float) and v.is_integer(): v = int(v)
    if isinstance(v, datetime.datetime): return v.strftime('%Y-%m')
    return re.sub(r'\s+', ' ', str(v)).strip()
rows = []
# 1) 三鑫 latest sheet
wb = xlrd.open_workbook(os.path.join(D, '三鑫阳光-生产设备台账及检修计划-2026.12.4.xls'))
ws = wb.sheet_by_name('三鑫设备台账更新12.4')
sec = ''
for i in range(3, ws.nrows):
    r = [s(c) for c in ws.row_values(i)]
    if not any(r): continue
    if not r[1] and r[0] and not r[4]: sec = r[0]; continue
    if not r[1]: continue
    if not r[0] and r[1].startswith('焊机') and '车间' in r[1]:
        rows.append(dict(工厂='三鑫阳光', 设备编号=r[4], 设备名称='电焊机', 型号=r[2], 规格='', 精度='', 制造厂=r[3], 出厂日期='', 出厂编号='', 状态='', 位置=r[1].split()[0], 备注=(' '.join(r[1].split()[1:]) + ' 焊机编号自成一套').strip(), 来源='三鑫台账12.4'))
        continue
    rows.append(dict(工厂='三鑫阳光', 设备编号=r[4], 设备名称=r[1], 型号=r[2], 规格='', 精度='', 制造厂=r[3], 出厂日期=r[5], 出厂编号=r[6], 状态='', 位置=r[7] or sec, 备注=r[8] if len(r) > 8 else '', 来源='三鑫台账12.4'))
# maintenance months
mp = {}
ws = wb.sheet_by_name('设备检修计划改')
for i in range(4, ws.nrows):
    r = [s(c) for c in ws.row_values(i)]
    if len(r) > 3 and r[3].startswith('SX'):
        months = [str(m+1) for m, c in enumerate(r[5:17]) if c]
        mp[r[3]] = '、'.join(months)
for x in rows: x['检修月份'] = mp.get(x['设备编号'], '')
# 2) 国人 大车间 only
ws = openpyxl.load_workbook(os.path.join(D, '国人-2026最新设备清单（大车间+地下室）.xlsx'), data_only=True)['大车间设备']
for r in list(ws.iter_rows(values_only=True))[2:]:
    r = [s(c) for c in r] + [''] * 8
    if not r[1]: continue
    rows.append(dict(工厂='国人', 设备编号='GR-' + r[0], 设备名称=r[1], 型号=r[2], 规格=r[3], 精度=r[4], 制造厂=r[5], 出厂日期='', 出厂编号='', 状态=r[6], 位置='大车间', 备注='', 来源='国人2026清单', 检修月份=''))
# 3) 国人2厂
ws = openpyxl.load_workbook(os.path.join(D, '国人2厂-设备台账及保养月报.xlsx'), data_only=True)['Sheet1']
for r in list(ws.iter_rows(values_only=True))[2:]:
    r = [s(c) for c in r] + [''] * 9
    if not r[2] or r[1] == '设备编号' or r[2] == '设备名称': continue
    rows.append(dict(工厂='国人2厂', 设备编号=r[1], 设备名称=r[2], 型号=r[3], 规格='', 精度='', 制造厂=r[4], 出厂日期=r[5], 出厂编号='', 状态=r[6], 位置=r[7], 备注=r[8], 来源='国人2厂台账', 检修月份=''))
# dedupe: only rows identical in every identifying field are removed; code conflicts are flagged, not dropped
from collections import defaultdict
seen = {}; out = []; dups = []
for x in rows:
    k = (x['工厂'], x['设备编号'], x['设备名称'], x['型号'], x['制造厂'], x['出厂编号'], x['位置'])
    if k in seen: dups.append((x['工厂'], x['设备编号'], x['设备名称'], x['型号'], '完全重复', seen[k]['工厂'], seen[k]['设备编号'])); continue
    seen[k] = x; out.append(x)
byc = defaultdict(list); bys = defaultdict(list)
for x in out:
    pre = {'三鑫阳光': 'SXYG', '国人': 'GR', '国人2厂': 'GR2'}[x['工厂']]
    code = x['设备编号'].replace('GR-', '')
    if x['设备名称'] == '电焊机' and x['位置'].startswith('焊机'): code = x['位置'].replace('焊机', 'HJ').replace('一车间', '1').replace('二车间', '2') + '-' + code
    x['系统编号'] = pre + '-' + code
used = defaultdict(int)
for x in out:
    used[x['系统编号']] += 1
    if used[x['系统编号']] > 1: x['系统编号'] += '-%d' % used[x['系统编号']]
for x in out:
    if x['设备编号']: byc[(x['工厂'], x['设备编号'], x['位置'].startswith('焊机'))].append(x)
    if x['出厂编号']: bys[(x['工厂'], x['出厂编号'])].append(x)
for g in byc.values():
    if len(g) > 1:
        for x in g: x['待核对'] = '原表编号%s对应%d台不同设备' % (x['设备编号'], len(g))
for g in bys.values():
    if len(g) > 1:
        for x in g: x['待核对'] = (x.get('待核对', '') + '；出厂编号%s重复(疑似录入错)' % x['出厂编号']).strip('；')
cols = ['系统编号','工厂','设备编号','设备名称','型号','规格','精度','制造厂','出厂日期','出厂编号','状态','位置','检修月份','备注','待核对','来源']
wb = openpyxl.Workbook(); w = wb.active; w.title = '设备总表'; w.append(cols)
for x in out: w.append([x.get(c, '') for c in cols])
w2 = wb.create_sheet('去掉的重复'); w2.append(['工厂','设备编号','设备名称','型号','','重复于工厂','重复于编号'])
for d in dups: w2.append(list(d))
wb.save(OUT + '.xlsx'); json.dump(out, open(OUT + '.json', 'w'), ensure_ascii=False, indent=0)
from collections import Counter
print('待核对', sum(1 for x in out if x.get('待核对'))); print('in', len(rows), 'out', len(out), 'dups', len(dups)); print(Counter(x['工厂'] for x in out))
for d in dups[:15]: print(d)
