"""工艺路线规则（v3）。优先级：RJ/设计师核对意见 > 客户 BOM 工艺栏 > 原图技术要求 > 零件类型通用规则。
用法：python3 routes.py <项目> <book.json> <drawtext.json> <pd目录> → 打印新旧对照；--apply 写回 payloads。"""
import re, json, sys, os, glob, collections

TRADES = {'LEAK': '气密性试验', 'SEAL': '打密封胶', 'PURCH': '外购/到货', 'OUTS': '外协/外购(按图)', 'PUNCH': '数控转塔冲', 'BEVEL': '开坡口', 'EXPAND': '穿管胀管', 'PREP': '去漆打磨', 'WELD2': '补焊(后焊件)', 'GRIND2': '补焊打磨', 'PAINT2': '补漆', 'SAW': '锯床下料', 'TUBE': '切管机', 'LASER': '激光切割', 'FLAME': '火焰切割', 'PLASMA': '等离子切割',
          'BEND': '折弯', 'ROLL': '围弯/卷圆', 'DRILL': '钻孔/锪孔', 'TAP': '攻丝', 'TURN': '车削', 'MILL': '铣削', 'QT': '调质', 'HARD': '淬火',
          'WELD': '焊接', 'GRIND': '打磨', 'BLAST': '喷砂', 'PAINT': '喷漆', 'GALV': '镀锌', 'OXID': '发黑/氧化', 'ASSY': '装配', 'QC': '检验'}
LASER_MAX_CS, LASER_MAX_SS = 35, 12

# 2026-10-23 设计师核对 + RJ 意见（按图号；'*' 表示该图号自身那一行）
OVERRIDE = {
    '3-32167': ['SAW', 'TURN', 'QT', 'QC'],                 # 调节螺杆：锯床/切管机下料→车削→调质（不喷漆）
    '2-33720-2': ['SAW', 'MILL', 'QC'],                     # 锯床或切管机下料→铣床
    '2-33720-3': ['SAW', 'TURN', 'QC'],                     # 锯床或切管机下料→车削倒角
    '4-41150': ['SAW', 'TURN', 'MILL', 'QT', 'GALV', 'QC'], # 螺母：锯床→车→铣→调质→镀锌（原来给的喷漆不对）
    '3-27039': ['SAW', 'TURN', 'MILL', 'QT', 'QC'],         # 链轮4
    '4-27040': ['SAW', 'TURN', 'MILL', 'QT', 'QC'],         # 轴
    '3-28656': ['SAW', 'TURN', 'MILL', 'QT', 'QC'],         # 转换法兰
    '4-22505-1': ['LASER', 'MILL', 'QC'],                   # 止动挡板件1：激光下料→铣
    '3-27045-1': ['SAW', 'TURN', 'MILL', 'QC'],             # 调整螺栓件1
    '3-31186-8': ['SAW', 'MILL', 'QC'],                     # M24 丝杆：锯床下料→铣
    '4-27424-1': ['TUBE', 'QC'],                            # 原材料改为 Ø75×2 管料，切管
}
BUY_BY_DRAWING = {'3-33721', '3-33722', '4-49729', '3-33724', '3-45332', '3-49730', '3-23712', '3-49913', '3-23733', '3-27056', '3-41145',
                  '3-33521', '3-20373', '3-20374', '3-14906', '3-14907', '3-20377'}          # "出图可购买"：整件外协/外购，按原图
STANDARD = {'3-41145'}                                                                       # 同步带轮 30-S5M-24 = 标准件
SYSTEM_BUY = {'4-40733'}                                                                     # 压缩空气系统：整套外购
EXCLUDE = {'2-49719-10'}                                                                     # 图纸错误，不要

def key_of(o):
    no = o.get('dwr') or o.get('no'); it = o.get('item')
    return ('%s-%s' % (no, it)) if (o.get('dwr') and it) else (o.get('no') or '')

def cut_plate(t, ss, pr):
    if '火焰' in pr: return 'FLAME'
    if '等离子' in pr: return 'PLASMA'
    t = t or 0
    if ss: return 'LASER' if t <= LASER_MAX_SS else 'PLASMA'
    return 'LASER' if t <= LASER_MAX_CS else 'FLAME'

def surf_steps(sf, assembly=False):
    r = []
    if sf.get('heat'):
        r.append('HARD' if re.search(r'淬火', sf['heat']) and '调质' not in sf['heat'] else 'QT')
    if sf.get('paint') and assembly and re.search(r'喷砂', sf['paint']): r.append('BLAST')
    if sf.get('coat'): r.append('GALV' if '镀锌' in sf['coat'] else 'OXID')
    if sf.get('paint'): r.append('PAINT')
    return r

def route(o, par_chain, dt, pd):
    """o=book 节点；par_chain=上级节点列表(近→远)；dt=原图文字；pd=零件定义(可无)。→ (路线, 说明)"""
    k = key_of(o); no = o.get('no'); pr = o.get('pr') or ''; sec = o.get('sec'); c = o.get('c'); kind = o.get('k')
    why = []
    if k in EXCLUDE or no in EXCLUDE: return [], '设计确认：图纸错误，不生产'
    for q in par_chain:
        if q.get('no') in BUY_BY_DRAWING or q.get('no') in SYSTEM_BUY: return [], '随上级 %s 整件外购/外协' % q.get('no')
    if k in OVERRIDE: return OVERRIDE[k], '按设计师核对意见'
    if no in OVERRIDE and o.get('k') == 'part': return OVERRIDE[no], '按设计师核对意见'
    if no in STANDARD: return ['PURCH', 'QC'], '标准件，直接采购'
    if no in SYSTEM_BUY: return ['PURCH', 'QC'], '整套外购系统'
    if no in BUY_BY_DRAWING: return ['OUTS', 'QC'], '可按原图外协/外购'
    if kind in ('standard', 'purchased'): return ['PURCH'], ''
    own = dt.get(no or '', {}).get('surface', {}) if no else {}
    if kind == 'assembly':
        welded = 'WELD' in (o.get('rt') or [])
        sf = surf_steps(own, True); why = '；'.join(v for v in own.values() if isinstance(v, str))
        if welded and not sf and not str(o.get('mc', '')).startswith('S.27.15'):
            top = not any('WELD' in (q.get('rt') or []) for q in par_chain[:1])
            if top: sf = ['PAINT']; why = '原图未注表面处理：碳钢焊接件按惯例整体喷漆【待确认】'
            else: why = '原图未注：随上级焊接件一起喷漆'
        r = (['WELD', 'GRIND'] if welded else ['ASSY']) + sf + ['QC']
        return r, ('原图技术要求：' + why if why and not why.startswith('原图未注') else why)
    # ---- 零件 ----
    ss = '不锈' in (o.get('material') or '') or str(o.get('mc', '')).startswith('S.27.15')
    pk = (pd or {}).get('kind')
    t = (pd or {}).get('t') or o.get('thickness')
    r = []
    if pk in ('tube', 'angle', 'channel') or sec in ('tube', 'angle', 'channel', 'pipe'):
        r.append('SAW' if '锯床' in pr else 'TUBE'); why.append('型材：%s' % ('BOM 写锯床' if '锯床' in pr else '切管机下料，孔和端口异形直接切出'))
        if '机加' in pr: r.append('DRILL')
    elif pk in ('plate', 'bent') or sec in ('plate', 'flat'):
        r.append(cut_plate(t, ss, pr)); why.append('板件 t=%s' % t)
        if pk == 'bent' or '折弯' in pr: r.append('BEND')
        if '围弯' in pr: r.append('ROLL')
    elif sec in ('bar', 'wire', 'cast') or c in ('drawing', 'sp'):
        r.append('PURCH' if sec == 'cast' else 'SAW')
        if '折弯' in pr: r.append('BEND')
        if '围弯' in pr: r.append('ROLL')
        turned = c in ('drawing', 'sp') or '机加' in pr or re.search(r'轴|轮|辊|螺杆|螺栓|螺母|套|法兰|销|垫圈', o.get('n') or '')
        if turned and '外购' not in pr: r.append('TURN')
        if '外购' in pr and '机加' in pr: r.append('MILL')
        mat = (o.get('material') or '') + (o.get('sp') or '')
        if turned and re.search(r'(?<!\d)45|40Cr|42CrMo', mat) and not own.get('heat'): r.append('QT'); why.append('45 钢机加件按惯例调质(RJ 规则)')
    else:
        r.append('SAW')
    # 螺纹/沉孔 → 攻丝/锪孔
    if pd:
        hs = [h for var in pd.get('variants', []) for v in var['views'] for h in v['holes']]
        if any(h.get('thread') for h in hs) and 'TAP' not in r: r.append('TAP'); why.append('有螺纹孔')
        if any(h.get('cbore') for h in hs) or any(v.get('role') == 'side' for var in pd.get('variants', []) for v in var['views']):
            if 'DRILL' not in r: r.insert(len(r), 'DRILL'); why.append('有沉孔/侧面孔需钻、锪')
    if '机加' in pr and not any(x in r for x in ('DRILL', 'TURN', 'MILL', 'TAP')): r.append('DRILL')
    r += [x for x in surf_steps(own) if x not in r]
    if any(isinstance(v, str) for v in own.values()): why.append('原图：' + '；'.join(v for v in own.values() if isinstance(v, str)))
    r.append('QC')
    return r, '；'.join(why)

def run(code, bookf, dtf, pddir, apply=False):
    book = json.load(open(bookf)); dt = json.load(open(dtf)) if os.path.exists(dtf) else {}
    pds = {}
    for f in glob.glob(pddir + '/*.json'):
        d = json.load(open(f)); pds[d['pn']] = d
    res = {}
    def walk(o, chain):
        if o.get('pn'):
            r, why = route(o, chain, dt, pds.get(o['pn']))
            res[o['pn']] = {'p': o['p'], 'n': o['n'], 'old': o.get('rt') or [], 'new': r, 'why': why, 'no': key_of(o)}
        for kk in o.get('kids', []): walk(kk, [o] + chain)
    walk(book['tree'], [])
    return res

if __name__ == '__main__':
    code, bookf, dtf, pddir = sys.argv[1:5]
    res = run(code, bookf, dtf, pddir)
    ch = [v for v in res.values() if v['old'] != v['new']]
    for v in sorted(ch, key=lambda v: [int(x) if x.isdigit() else 0 for x in v['p'].split('.')]):
        print('%-12s %-12s %-14s %-34s → %-40s %s' % (v['p'], v['no'], v['n'][:12], '→'.join(v['old']), '→'.join(v['new']), v['why'][:60]))
    print(len(res), 'changed', len(ch))
    json.dump(res, open(os.path.join(os.path.dirname(pddir), 'routes.json'), 'w'), ensure_ascii=False, indent=0)
