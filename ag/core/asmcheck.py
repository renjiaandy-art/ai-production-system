"""AG 装配核对（装配员岗，RJ 10-30：360 交给 AG + 反代中心 API 重新核对组装）
省额度的分工：
1) 脚本（Mac cadenv）跑 clash_cand.py：整机实体两两求交，记下两件和交集的包围盒
2) 脚本给每处干涉算 2~4 个候选挪法（沿交集最薄的方向，挪小件/薄件），附"挪完离对面多远"
3) 模型只做选择题：8 处一批问装配员（反代中心路由的模型），按《装配总成打法》的规矩挑一个或不动
4) 挑中的写成"AG 修正"（fixes，by=AG）套在三维上，网页可一键切换"原样 / AG 修正"对比、逐条撤销；不改原装配文件
结果和每条理由存 data/asmcheck/<项目>.json，知识库记一笔供以后学习。"""
import os, re, json, subprocess
from . import roster, kb, jobs, fixes
from .llm import parse_json
from .util import RKM, WEBD, dpath, jload, jsave, safe_code, log, now

PY = os.path.join(RKM, 'cadenv', 'bin', 'python3')
V3 = os.path.join(RKM, 'dev', 'v3')
BATCH = 8

SYS = """你是机械厂的装配钳工组长（AG 生产系统的装配员）。系统把三维总装里"两个零件互相穿进去"的地方找出来了，每处给了几个候选挪法（脚本算好的）。
按厂里的规矩挑：
- 以客户图纸为准；焊接件插接、轴穿孔、管插座、螺杆穿螺母、板嵌槽这类套装是正常的 → 选 -1（不动）
- 薄板/垫片/压条和别的件贴面差 1~3mm → 挪薄的、轻的那件，贴合不嵌入
- 大件、框架、轴类一般不动，动小件
- 对称件两边要一致
- 穿进去很深（超过薄件厚度很多）、像是整件摆错位置/朝向的 → 选 -1，why 写"疑似整件摆错，需按图重定位"
每处只回一个选择。只输出 JSON 对象：{"items":[{"i":序号,"pick":候选号或-1,"why":"一句话理由"}]}"""


def _book(code):
    b = jload(os.path.join(WEBD, code, 'book.json'))
    if not b:
        raise RuntimeError('没有项目 %s' % code)
    idx = {}

    def walk(o):
        if o.get('p'):
            idx[o['p']] = o
        for k in o.get('kids') or []:
            walk(k)
    walk(b['tree'])
    return idx


def _dims(bb):
    return [round(bb[k + 3] - bb[k], 1) for k in range(3)]


def candidates(c):
    """沿交集最薄的两个方向，各给"挪 a 离开 b"和"挪 b 离开 a"；挪动量 = 交集在该方向的厚度（+0.2 余量）。
    挪动量超过该件最小尺寸 2 倍（不是贴面差，是整件位置问题）的不给。"""
    A, B, O = c.get('abb'), c.get('bbb'), c.get('obb')
    if not (A and B and O):
        return []
    ext = _dims(O); sa = _dims(A); sb = _dims(B)
    ca = [(A[k] + A[k + 3]) / 2 for k in range(3)]; cb = [(B[k] + B[k + 3]) / 2 for k in range(3)]
    out = []
    for k in sorted(range(3), key=lambda k: ext[k])[:2]:
        d = round(ext[k] + 0.2, 1); sg = 1 if ca[k] >= cb[k] else -1
        for who, s, size in (('a', sg, sa), ('b', -sg, sb)):
            if d > max(3.0, 2 * min(size)):
                continue
            v = [0.0, 0.0, 0.0]; v[k] = round(s * d, 1)
            out.append({'who': who, 'move': v, 'axis': 'XYZ'[k], 'mm': d})
    return out[:4]


def _desc(c, idx):
    def part(p, bb, vol):
        o = idx.get(p, {})
        th = o.get('thickness') or o.get('H')
        return '%s %s（%s%s，外形 %s mm%s）' % (p, o.get('n', ''), o.get('sp2') or o.get('sp') or '', (' t%s' % th) if th else '', 'x'.join('%g' % x for x in _dims(bb)),
                                              '，每台 %g 件' % o['tq'] if o.get('tq') else '')
    names = {'a': c['a'], 'b': c['b']}
    lines = ['#%d %s 和 %s 互相穿进去：交集 %g cm³（占小件 %s%%），交集外形 %s mm' % (
        c['i'], part(c['a'], c['abb'], c.get('va')), part(c['b'], c['bbb'], c.get('vb')), round(c['vol'] / 1000, 2), c.get('pct'), 'x'.join('%g' % x for x in _dims(c['obb'])))]
    for j, m in enumerate(c['cands']):
        lines.append('   候选%d：挪 %s 沿 %s %+g mm' % (j, names[m['who']], m['axis'], m['move']['XYZ'.index(m['axis'])]))
    lines.append('   候选-1：不动（正常套装/焊接插接，或整件摆错要按图重定位）')
    return '\n'.join(lines)


def run(code, job=None, min_pct=1.0, min_vol=500.0, reuse=True, only_batches=None):
    code = safe_code(code); idx = _book(code)
    out_dir = dpath('asmcheck'); os.makedirs(out_dir, exist_ok=True)
    cf = os.path.join(out_dir, code + '_clash.json')
    if job:
        job.step(0, '脚本：整机实体求交找干涉（几分钟到十几分钟）')
    inst = os.path.join(WEBD, code, 'inst.json')
    if not (reuse and os.path.exists(cf) and os.path.getmtime(cf) > os.path.getmtime(inst)):       # 装配没变就沿用上次的求交结果（省时间）
        r = subprocess.run([PY, 'clash_cand.py', code, cf], cwd=V3, capture_output=True, text=True, timeout=7200)
        if r.returncode or not os.path.exists(cf):
            raise RuntimeError('干涉计算失败：' + (r.stdout + r.stderr)[-300:])
    raw = json.load(open(cf))
    # 同一对零件（不同实例）只问一次，挪法套到每个实例
    groups = {}
    for c in raw:
        if (c.get('pct') or 0) < min_pct and c['vol'] < min_vol:
            continue
        groups.setdefault((c['a'], c['b']), []).append(c)
    issues = []
    for (a, b), lst in sorted(groups.items(), key=lambda kv: -sum(x['vol'] for x in kv[1])):
        c = dict(lst[0]); c['inst'] = [(x['oa'], x['ob']) for x in lst]; c['i'] = len(issues); c['cands'] = candidates(c)
        issues.append(c)
    if job:
        job.step(1, '装配员挑挪法：%d 处干涉（%d 处有候选）' % (len(issues), sum(1 for c in issues if c['cands'])))
    ask = [c for c in issues if c['cands']]
    rules = kb.context(['装配总成打法.md', 'AG工作手册.md'], '干涉 贴面 压条 垫板 薄板 套装 焊接 对称', budget=1800)
    batches = [ask[i:i + BATCH] for i in range(0, len(ask), BATCH)]

    def one(bt):
        q = '规矩摘要（知识库）：\n%s\n\n下面 %d 处干涉，逐处挑：\n\n%s' % (rules, len(bt), '\n\n'.join(_desc(c, idx) for c in bt))
        try:
            txt, u, by = roster.ask('reviewer', [{'role': 'user', 'content': q + '\n\n不要写分析过程，直接输出 JSON 对象，每处都要有一条。'}], system=SYS, max_tokens=600 + 300 * len(bt), json_mode=True)
            return {'by': by.get('model'), 'res': _norm(_last_json(txt)), 'raw': txt[-4000:]}
        except Exception as e:
            return {'error': str(e)[:200]}
    if only_batches:
        batches = batches[:only_batches]
    outs = jobs.pmap(one, batches, job, '批')
    jsave(os.path.join(out_dir, code + '_raw.json'), [{'ids': [c['i'] for c in bt], **(o or {})} for bt, o in zip(batches, outs)])
    for bt, o in zip(batches, outs):
        got = {x['i']: x for x in (o or {}).get('res', [])}
        for c in bt:
            x = got.get(c['i'])
            if o and o.get('error'):
                c['ai'] = {'error': o['error']}
            elif x is None:
                c['ai'] = {'error': '模型没回这一处'}
            else:
                pk = x['pick']
                c['ai'] = {'pick': pk if 0 <= pk < len(c['cands']) else -1, 'why': x['why'], 'by': o.get('by')}
    if job:
        job.step(2, '写 AG 修正（可在三维里切换原样/AG 修正对比）')
    old = [f for f in fixes.listing(code) if f.get('by') == 'AG']
    for f in old:
        fixes.remove(code, f['id'])
    used = set(); nfix = 0
    for c in issues:
        ai = c.get('ai') or {}
        if ai.get('pick', -1) < 0:
            continue
        m = c['cands'][ai['pick']]; p = c[m['who']]; dx, dy, dz = m['move']
        for oa, ob in c['inst']:
            occ = oa if m['who'] == 'a' else ob
            if occ in used:
                continue
            used.add(occ)
            fixes.add(code, {'target': p, 'occ': occ, 'frame': 'inst', 'M': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, dx, dy, dz, 1],
                             'name': idx.get(p, {}).get('n', ''), 'no': idx.get(p, {}).get('no', ''), 'n': 1,
                             'note': 'AG 装配核对（%s）：%s' % (ai.get('by') or '', ai.get('why', ''))}, user='AG')
            nfix += 1
    rep = {'code': code, 'ts': now(), 'issues': [{k: c.get(k) for k in ('i', 'a', 'b', 'vol', 'pct', 'cands', 'ai', 'inst')} for c in issues]}
    jsave(os.path.join(out_dir, code + '.json'), rep)
    keep = sum(1 for c in issues if c.get('ai') and c['ai'].get('pick', -1) < 0 and not c['ai'].get('error'))
    err = sum(1 for c in issues if c['cands'] and (not c.get('ai') or c['ai'].get('error')))
    nocand = sum(1 for c in issues if not c['cands'])
    kb.learn('asmcheck', {'code': code, 'issues': len(issues), 'fixed': nfix, 'keep': keep, 'nocand': nocand})
    return {'msg': '干涉 %d 处：AG 挪了 %d 个零件实例；判不动/需按图重定位 %d 处；不是贴面差（没有小挪法）%d 处；模型没答 %d 处' % (len(issues), nfix, keep, nocand, err),
            'issues': len(issues), 'fixed': nfix}


def results(code):
    return jload(os.path.join(dpath('asmcheck'), safe_code(code) + '.json'), {}) or {}

_NUM = re.compile(r'-?\d+')


def _int(v, dflt=None):
    """'#3' / '候选1' / '3' / 3 / '-1（不动）' → int"""
    if isinstance(v, bool):
        return dflt
    if isinstance(v, (int, float)):
        return int(v)
    m = _NUM.search(str(v or ''))
    return int(m.group()) if m else dflt


def _norm(res):
    """模型回的 JSON 各种写法统一成 [{'i':int,'pick':int,'why':str}]：数组 / {"items":[..]} / {"3":{..}} / 键名 i/idx/id/序号/index、pick/choice/选择/候选"""
    if isinstance(res, dict):
        lists = [v for v in res.values() if isinstance(v, list)]
        if lists:
            res = lists[0]
        elif all(isinstance(v, dict) for v in res.values()) and res:
            res = [dict(v, i=v.get('i', k)) for k, v in res.items()]
        else:
            res = [res]
    out = []
    for x in res if isinstance(res, list) else []:
        if not isinstance(x, dict):
            continue
        i = next((_int(x[k]) for k in ('i', 'idx', 'id', 'index', 'no', '序号', '编号') if k in x), None)
        pk = next((_int(x[k], -1) for k in ('pick', 'choice', 'select', 'answer', '选择', '候选') if k in x), -1)
        why = next((str(x[k]) for k in ('why', 'reason', 'note', '理由', '原因') if k in x), '')
        if i is not None:
            out.append({'i': i, 'pick': pk, 'why': why[:200]})
    return out


def _last_json(txt):
    """推理型模型会先写一大段分析再给 JSON：从后往前找最后一个能解析的 [...] 或 {...}"""
    t = (txt or '').strip()
    if t[:1] in '[{':
        r = parse_json(t)
        if r is not None:
            return r
    for open_, close in (('[', ']'), ('{', '}')):
        end = t.rfind(close)
        while end > 0:
            st = t.rfind(open_, 0, end)
            while st >= 0:
                try:
                    return json.loads(t[st:end + 1])
                except Exception:
                    st = t.rfind(open_, 0, st)
            end = t.rfind(close, 0, end)
    return parse_json(t)
