"""AI生产系统 · 工艺路线细化（下料图出来以后跑：要用到孔数、折弯线）
用法: python3 sx_route.py <项目代号>
读  projects/<代号>/work/<代号>_payloads.json、mes/web/d/<代号>/dxf_index.json、projects/<代号>/process.json(可无)
写回 payloads 的 route / route_why。规则来源见 knowledge/review/lessons-log.md（2026-12-07 工程师审图）。

通用规则（零件类型）：
- 有折弯线的板 → 下料后加 BEND
- 板厚 ≤5 且孔 ≥ PUNCH_HOLES 的密集孔板 → 数控转塔冲 PUNCH（激光热变形大）
- 铝管 → 切管 TUBE；圆钢 → 锯床 SAW。空冷器、冷却器扁钢走钢带激光下料，进风罩单独核对
项目规则 process.json：
  {"late_weld": {"parts": ["1.5","1.9"], "why": "..."},     # 机壳焊接时后焊的件（先穿管胀管、喷漆，再补焊）
   "bevel": {"1.12": "说明"},                              # 坡口焊接件：加 BEVEL，下料长度 +2（焊接收缩）
   "tap": {"1.29": "M10"},                                  # 有螺纹孔 → TAP
   "route": {"1.18": [["LASER","BEVEL","WELD","GRIND","DRILL","QC"], "说明"]}}   # 整条路线人工指定
"""
import os, sys, json, re
RKM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUNCH_T, PUNCH_HOLES = 5, 200     # 管板/孔板几百上千孔；机壳几十个孔不算密集
SHRINK = 2          # 坡口焊接收缩余量(mm)，工程师 12-07

def main(code):
    R = '%s/projects/%s' % (RKM, code)
    pf = '%s/work/%s_payloads.json' % (R, code); pays = json.load(open(pf))
    ix = {i['pn']: i for i in json.load(open('%s/mes/web/d/%s/dxf_index.json' % (R, code)))} if os.path.exists('%s/mes/web/d/%s/dxf_index.json' % (R, code)) else {}
    P = json.load(open(R + '/process.json')) if os.path.exists(R + '/process.json') else {}
    late = P.get('late_weld') or {}; n = 0
    import site_rules
    if late.get('auto') and site_rules.verify(code).get('assembly_route'):
        late = {}   # 全量导入尚无装配网格，已签审的顺序由 shop_routes 恢复。
    if late.get('auto'):                                   # 按功能推(工程师 12-07)：同类产品编号不同，功能相同
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sxbom
        rl = sxbom.roles_of(R)
        endp = sorted(p_ for p_, r in rl.items() if 'NDE端板' in r)
        # 工程师 12-08：件 1.5(NDE端板)及其连接件、1.5 与 1.4(NDE管板)中间的部件先不焊；吊耳 1.9 可以先焊
        mid = []
        try:
            from asm_draw import load
            parts = load(code); bb = {}
            for p_ in parts:
                k_ = '.'.join(p_['path'].split('.')[:2]); lo_, hi_ = p_['V'][:, 0].min(), p_['V'][:, 0].max()
                bb[k_] = (min(bb.get(k_, (1e9, -1e9))[0], lo_), max(bb.get(k_, (1e9, -1e9))[1], hi_))
            tsn = [p_ for p_, r in rl.items() if 'NDE管板' in r]
            if tsn and endp and tsn[0] in bb and endp[0] in bb:
                xa = bb[tsn[0]][1] - 1                                       # NDE 管板外侧面
                mid = sorted(k_ for k_, (lo_, hi_) in bb.items() if lo_ >= xa - 2 and k_ not in endp and k_ not in tsn and 'NDE' not in (rl.get(k_) or '') + 'x'
                             and rl.get(k_) != '吊耳' and k_.count('.') == 1)
                mid = sorted(set(mid + [k_ for k_, r in rl.items() if 'NDE腔' in (r or '') or 'NDE顶部吊耳' in (r or '')]))
        except Exception as e: print('后焊件推算失败', repr(e)[:120])
        late = dict(late, parts=endp + mid, why=(late.get('why') or '') + ('按工程师工序：NDE端板 %s 及其连接件、与 NDE 管板之间的部件 %s 后焊；吊耳先焊' % ('、'.join(endp), '、'.join(mid) or '—')))
    for p in pays:
        for r in p['parts']:
            path = r['part_no'].split('-', 2)[-1]; rt = list(r.get('route') or []); why = []; ops = {}
            if r.get('kind') == 'assembly' and late and not late.get('parts') and '机壳' in (r.get('name') or ''):
                late_only = {'PREP', 'WELD2', 'GRIND2', 'PAINT2'}                 # 重跑时去掉上次按后焊件排的工序和说明
                rt = [x for x in rt if x not in late_only]
                r['op_notes'] = {x: v for x, v in (r.get('op_notes') or {}).items() if x not in late_only and str(v)[:1] not in '①②③④⑤⑥⑦⑧⑨⑩⑪⑫'}      # 只清自动编号的说明，人工备注保留
                r['route_why'] = '；'.join(x for x in (r.get('route_why') or '').split('；') if not x.startswith(('焊接顺序', '按工程师工序', '吊耳先焊')))
                why.append('没有识别出后焊件，穿管、补焊顺序待工程师确认')            # 不编造焊接顺序
            elif r.get('kind') == 'assembly' and late and '机壳' in (r.get('name') or ''):
                # 工程师 12-08 五套空冷器机壳焊接工序(12 步)：1 部件调平 2 组焊(件1.5及连接件、1.5与1.4中间部件先不焊，1.9可先焊) 3 组焊后调平
                # 4 打磨 5 打砂、调平、喷底漆 6 穿管、胀管、测气密性 7 打磨补焊件1.5位置的底漆 8 补焊件1.5及其余部件 9 调平补焊部件 10 打磨 11 喷底漆和面漆 12 打密封胶
                rt = ['WELD', 'GRIND', 'BLAST', 'PAINT', 'EXPAND', 'LEAK', 'PREP', 'WELD2', 'GRIND2', 'PAINT2', 'SEAL', 'QC']
                lp = '、'.join(late['parts']); alu = [x['part_no'].split('-', 2)[-1] for x in p['parts'] if '铝管' in (x.get('name') or '')]
                ops = {'WELD': '①个别不平整部件先调平；②按焊接图组对、点焊定位，复核总体尺寸和对角线后满焊。件 %s 本工序不焊(吊耳可先焊)；③组焊后整体调平' % lp,
                       'GRIND': '④清渣、去飞溅，打磨焊缝和锐边',
                       'BLAST': '⑤打砂、调平',
                       'PAINT': '⑤喷底漆',
                       'EXPAND': '⑥穿冷却管%s：两端管板逐根穿入，用胀管器胀管固定，管口平齐、清理' % (' ' + '、'.join(alu) if alu else ''),
                       'LEAK': '⑥测气密性(管路试压，压降按技术要求)',
                       'PREP': '⑦件 %s 补焊位置两侧打磨去底漆' % lp,
                       'WELD2': '⑧补焊件 %s 及其余部件，焊脚按焊接图' % lp,
                       'GRIND2': '⑨调平补焊部件；⑩打磨',
                       'PAINT2': '⑪喷底漆和面漆(颜色、漆膜厚度按技术要求)',
                       'SEAL': '⑫打密封胶'}
                why.append('焊接顺序：部件调平 → 组焊(件 %s 先不焊，吊耳可先焊) → 调平 → 打磨 → 打砂调平、喷底漆 → 穿管胀管、测气密性 → 打磨件 %s 位置底漆 → 补焊 → 调平 → 打磨 → 喷底漆面漆 → 打密封胶%s'
                           % (lp, late['parts'][0], ('；' + late['why']) if late.get('why') else ''))
            elif path in (P.get('route') or {}):
                rt, w = P['route'][path]; why.append(w)
            elif r.get('kind') == 'part':
                i = ix.get(r['part_no']); t = r.get('thickness') or (i or {}).get('t') or 0
                nm = r.get('name') or ''; sp = r.get('spec') or ''
                if '铝管' in nm:
                    rt = ['TUBE', 'QC']; why.append('铝管按长度切管，穿管胀管在机壳工序里做')
                elif '钢管' in nm and 'SAW' in rt:
                    rt[rt.index('SAW')] = 'TUBE'; why.append('钢管用切管机下料，端头斜切一次切出')
                elif i:                                         # 钢板
                    if t and t <= PUNCH_T and i['holes'] >= PUNCH_HOLES and 'LASER' in rt:
                        rt[rt.index('LASER')] = 'PUNCH'; why.append('t%g 密集孔板(%d 孔)：数控转塔冲，避免激光热变形' % (t, i['holes']))
                    if i.get('split') and not i['bends']:          # 超 2m 平板拆块拼焊：先拼后冲孔(孔位不受焊接变形影响)
                        dense = 'PUNCH' in rt
                        cut0 = 'PUNCH' if dense else 'LASER'
                        rt = [cut0, 'BEVEL', 'WELD', 'GRIND'] + [x for x in rt if x not in ('LASER', 'PUNCH', 'QC', 'BEVEL', 'WELD', 'GRIND')] + ['QC']
                        why.append('超 2m 从下往上 2m 处拆 %d 块：%s→开坡口→拼焊→磨平校平' % (i['split'], '数控转塔冲下料(外形+孔，拼缝在孔区外)' if dense else '激光下料'))
                        ops['PUNCH' if dense else 'LASER'] = ('按拆分生产图逐块用数控转塔冲冲出外形和孔(各块冲完再拼焊)；各块对接边留坡口' if dense else '按拆分生产图逐块激光切割外形和孔；各块对接边留坡口')
                        ops['BEVEL'] = '各块对接边开 K 形坡口(两面各 45°，钝边 t≤5 取 1、t>5 取 2~3)，清除氧化皮'
                        ops['WELD'] = '各块按拼接图对齐(孔区不得错位)，背面加垫板对接焊，单面焊双面成形'
                        ops['GRIND'] = '焊缝磨平(与板面齐平)，整板校平，平面度 ≤2/1000'
                    elif i.get('split'): why.append('超 2m 在折弯线处拆 %d 块，拼缝随机壳焊接' % i['split'])
                    if i['bends'] and 'BEND' not in rt:
                        k = next((j for j, x in enumerate(rt) if x in ('LASER', 'PUNCH', 'FLAME', 'PLASMA')), -1); rt.insert(k + 1, 'BEND'); why.append('%d 条折弯线' % i['bends'])
                if path in (P.get('bevel') or {}):
                    k = next((j for j, x in enumerate(rt) if x in ('SAW', 'LASER', 'PUNCH', 'FLAME', 'TUBE')), -1)
                    if 'BEVEL' not in rt: rt.insert(k + 1, 'BEVEL')
                    why.append('坡口焊接：打坡口，下料长度 +%d（焊接收缩）%s' % (SHRINK, ('；' + (P['bevel'][path].get('why', '') if isinstance(P['bevel'][path], dict) else P['bevel'][path])) if P['bevel'][path] else ''))
                    if r.get('dim_l'): r['note'] = (r.get('note') or '') + ' · 坡口焊接下料长 %d(+%d)' % (r['dim_l'] + SHRINK, SHRINK)
                if path in (P.get('tap') or {}) and 'TAP' not in rt:
                    k = len(rt) - (1 if rt and rt[-1] == 'QC' else 0)
                    if 'DRILL' not in rt: rt.insert(k, 'DRILL'); k += 1                     # 盲孔螺纹：先钻底孔再攻丝(工程师 12-09)
                    rt.insert(k, 'TAP'); why.append('螺纹孔 %s：钻底孔、攻丝' % P['tap'][path])
            if ops: r['op_notes'] = ops
            if path in (P.get('op_notes') or {}): r['op_notes'] = dict(r.get('op_notes') or {}, **P['op_notes'][path])
            if rt != (r.get('route') or []) or why:
                ws = []
                for x in ((r.get('route_why') or '').split('；') + [y for w_ in why for y in w_.split('；')]):   # 重跑不重复累加
                    if x and x not in ws: ws.append(x)
                r['route'] = rt; r['route_why'] = '；'.join(ws); n += 1
    import product_rules
    product_rules.update(json.load(open('%s/work/%s.json' % (R, code)))['root'],pays)
    site_rules.hook('shop_routes',code,pays)
    json.dump(pays, open(pf, 'w'), ensure_ascii=False, indent=0)
    print(code, '工艺路线细化', n, '件')

if __name__ == '__main__': main(sys.argv[1])
