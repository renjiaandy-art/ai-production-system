"""AI 审查（质检员）：导入后的问题清单逐条给出"原因 + 推荐解决方案"，不是单纯抛给人。
脚本先把问题、零件数据、知识库相关段落拼好，模型只负责推理和写方案；并行开关打开时多个 agent 同时审。"""
import os, json
from . import roster, kb, jobs
from .llm import parse_json
from .util import WEBD, dpath, jload, jsave, safe_code, log, now

SYS = """你是机械加工厂的资深质检/工艺工程师（AG 生产系统的质检员）。下面是系统自动识图建模后发现的一个问题。
要求：用工厂里的常理判断（以客户图纸为准、力学常理、对称、相邻件关系、国标），给出：
1. reason：最可能的原因（一句话）
2. solution：推荐解决方案（具体到怎么改，数值要有依据）
3. confidence：0~1 你的把握
4. need_human：true/false 是否必须人确认
只输出 JSON：{"reason":"","solution":"","confidence":0.0,"need_human":false}"""


def run(code, job=None, limit=200):
    code = safe_code(code); b = jload(os.path.join(WEBD, code, 'book.json'))
    if not b:
        raise RuntimeError('没有项目 %s' % code)
    items = []

    def walk(o):
        for t in o.get('iss') or []:
            items.append((o, t))
        for k in o.get('kids') or []:
            walk(k)
    walk(b['tree'])
    items = items[:limit]
    if not items:
        return {'msg': '这个项目没有待审的问题', 'n': 0}
    out_f = dpath('review', code + '.json'); done = jload(out_f, {}) or {}

    def one(it):
        o, t = it; key = '%s|%s' % (o.get('p'), t[:80])
        if key in done:
            return done[key]
        info = {k: o.get(k) for k in ('p', 'n', 'no', 'sp', 'material', 'uw', 'tq', 'rt', 'dim_l', 'dim_w', 'thickness', 'mnote')}
        ctx = kb.context(['犯错分析.md', '建模与工艺知识库.md'], '%s %s %s' % (o.get('n', ''), o.get('sp', ''), t), budget=3500)
        q = '零件：%s\n问题：%s\n\n参考知识库：\n%s' % (json.dumps(info, ensure_ascii=False), t, ctx)
        try:
            txt, u, by = roster.ask('reviewer', [{'role': 'user', 'content': q}], system=SYS, max_tokens=700, json_mode=True)
            r = parse_json(txt) or {'solution': txt}
            r.update(by=by['model'], ts=now(), p=o.get('p'), issue=t)
        except Exception as e:
            r = {'error': str(e)[:200], 'p': o.get('p'), 'issue': t}
        done[key] = r
        return r
    res = jobs.pmap(one, items, job, '审查问题')
    jsave(out_f, done)
    ok = [r for r in res if r and not r.get('error')]
    for r in ok:
        kb.learn('issue', {'code': code, 'p': r['p'], 'issue': r['issue'][:300], 'reason': r.get('reason', ''), 'solution': r.get('solution', '')[:500]})
    return {'msg': '审查 %d 条问题，给出方案 %d 条，需人确认 %d 条' % (len(items), len(ok), sum(1 for r in ok if r.get('need_human'))), 'n': len(items)}


def results(code):
    return list((jload(dpath('review', safe_code(code) + '.json'), {}) or {}).values())
