"""主页对话框背后的助手：只能干 AG 生产系统里的活（导入/报价/查进度/查零件/问题/知识库），其它一律拒绝。
不依赖模型的"工具调用"功能：让模型按固定 JSON 回复 {scope, reply, actions}，国产/开源模型都能用。
没接模型时也能用：常用指令按规则直接执行。"""
import os, re, json, time
from . import roster, kb, jobs, quote
from .llm import parse_json, LLMError
from .util import WEBD, dpath, jload, jappend, projects, safe_code, log

OUT_OF_SCOPE = '这件事超出了 AG 生产系统的工作范围，我不能做。我能帮你：导入图纸全自动建模出图、报价、查进度、查零件和问题清单、整理知识库、系统使用说明。'

TOOLS = {
    'projects': '列出所有项目和概况。args: {}',
    'project_info': '某项目的统计（零件数、总重、问题数、建模覆盖）。args: {"code":"项目代号"}',
    'find_part': '在项目 BOM 里找零件。args: {"code":"项目代号","q":"图号/名称/序号"}',
    'quote': '对已导入项目出报价单（Excel）。args: {"code":"项目代号","sets":套数}',
    'jobs': '查看正在跑的任务和进度。args: {}',
    'kb_search': '查知识库。args: {"q":"关键词"}',
    'kb_curate': '让知识员整理新经验进知识库并备份。args: {}',
    'goto': '在网页上打开某页面（前端执行）。args: {"page":"home|bom|cls|buy|stock|equip|iss|prog|lib|settings","code":"项目代号(可选)","p":"BOM序号(可选)"}',
    'open_import': '弹出"导入图纸"窗口（前端执行，全自动工作流）。args: {}',
    'open_quote_upload': '弹出"上传资料只报价"窗口（前端执行）。args: {}',
}
CLIENT = {'goto', 'open_import', 'open_quote_upload'}

SYS = """你是「AG 生产系统」的助手（调度员）。系统用途：机械加工厂把客户图纸导入后，自动识图建三维、出生产图纸和工艺、算材料请购、报价、跟踪生产进度。
规则：
1. 只处理和本系统相关的工作。闲聊、写文章、编程、上网查资料、讲笑话、政治、其它公司的事 → scope 填 "out"。
2. 回答用简体中文，讲人话，简短。不确定的不要编，先用工具查。
3. 需要用工具时在 actions 里列出（最多 3 个）；工具结果会再发给你，你再给最终回答。
4. 只输出一个 JSON 对象：{"scope":"in"或"out","reply":"给用户看的话","actions":[{"tool":"工具名","args":{...}}]}
可用工具：
%s
当前项目：%s"""


def _book(code):
    return jload(os.path.join(WEBD, safe_code(code), 'book.json'))


def _flat(b):
    out = []

    def w(o):
        out.append(o)
        for k in o.get('kids') or []:
            w(k)
    w(b['tree'])
    return out


def run_tool(name, a, user):
    a = a or {}
    if name == 'projects':
        out = []
        for p in projects():
            b = _book(p['code'])
            n = len(_flat(b)) - 1 if b else 0
            out.append({'code': p['code'], 'name': p['name'], 'sets': p.get('sets', 1), 'bom_items': n})
        return out
    if name == 'project_info':
        b = _book(a.get('code', ''))
        if not b:
            return {'error': '没有这个项目'}
        fl = _flat(b)[1:]
        parts = [o for o in fl if not o.get('kids') and o.get('c') not in ('std', 'buy')]
        return {'code': a['code'], 'name': b.get('name'), 'BOM行数': len(fl), '自制零件': len(parts), '有三维的零件': sum(1 for o in parts if o.get('g')),
                '标准件': sum(1 for o in fl if o.get('c') == 'std'), '外购件': sum(1 for o in fl if o.get('c') == 'buy'),
                '总重kg': round(b['tree'].get('tw') or sum((o.get('uw') or 0) * (o.get('tq') or 0) for o in parts), 1),
                '图纸问题条数': sum(len(o.get('iss') or []) for o in fl)}
    if name == 'find_part':
        b = _book(a.get('code', ''))
        if not b:
            return {'error': '没有这个项目'}
        q = str(a.get('q', '')).lower(); res = []
        for o in _flat(b)[1:]:
            if q and (q == o.get('p') or q in (o.get('no') or '').lower() or q in (o.get('n') or '').lower()):
                res.append({k: o.get(k) for k in ('p', 'n', 'no', 'q', 'tq', 'uw', 'sp', 'rt')})
        return res[:15] or {'msg': '没找到'}
    if name == 'quote':
        code = safe_code(a.get('code', '')); sets = max(1, int(a.get('sets') or 1))
        if not _book(code):
            return {'error': '没有这个项目'}
        d = jobs.start('quote', '报价 %s ×%d套' % (code, sets), ['计算报价'], lambda j: quote.quote_project(code, sets), code, user)
        return {'job': d['id'], 'msg': '报价任务已开始，完成后在进度条里点下载'}
    if name == 'jobs':
        return [{k: d.get(k) for k in ('title', 'state', 'pct', 'msg')} for d in jobs.listing(limit=8)]
    if name == 'kb_search':
        return [{'doc': x['doc'], 'text': x['text'][:500]} for x in kb.search(a.get('q', ''), k=4)]
    if name == 'kb_curate':
        def fn(j):
            j.step(0, '整理经验'); m = kb.curate(); j.step(1, '备份'); m2 = kb.backup(); return m + '；' + m2
        d = jobs.start('kb', '知识库整理+备份', ['整理经验', '备份'], fn, '', user)
        return {'job': d['id']}
    return {'error': '没有这个工具'}


def fallback(text):
    """没接模型时：常用指令按规则直接执行"""
    t = text.strip(); acts = []
    m = re.search(r'报价\s*([A-Za-z0-9_-]+)?\D*(\d+)?\s*套?', t)
    if '报价' in t:
        code = (m and m.group(1)) or ''; sets = int((m and m.group(2)) or 1)
        if code:
            acts.append({'tool': 'quote', 'args': {'code': code, 'sets': sets}})
            return {'scope': 'in', 'reply': '好的，开始给 %s 做 %d 套的报价。' % (code, sets), 'actions': acts}
        return {'scope': 'in', 'reply': '要给哪个项目报价？已导入的项目直接说「报价 项目代号 N套」；还没导入的点「上传资料只报价」。', 'actions': [{'tool': 'open_quote_upload', 'args': {}}]}
    if re.search(r'导入|新建项目|上传图纸', t):
        return {'scope': 'in', 'reply': '打开导入窗口：选压缩包或整个文件夹，系统全自动处理。', 'actions': [{'tool': 'open_import', 'args': {}}]}
    if re.search(r'进度|任务', t):
        return {'scope': 'in', 'reply': '当前任务：', 'actions': [{'tool': 'jobs', 'args': {}}]}
    if re.search(r'项目', t):
        return {'scope': 'in', 'reply': '项目列表：', 'actions': [{'tool': 'projects', 'args': {}}]}
    return {'scope': 'in', 'reply': '（还没接入大模型，只能执行常用指令：导入、报价 项目代号 N套、进度、项目。到「设置 → API 接入」填 API Key 后就能自由对话。）', 'actions': []}


def chat(history, user='', cur_code=''):
    """history: [{'role':'user'|'assistant','content':..}]，最后一条是用户新消息。返回 {reply, results, client, scope, by}"""
    text = history[-1]['content'] if history else ''
    plist = ', '.join('%s(%s)' % (p['code'], p.get('short') or p['name']) for p in projects())
    system = SYS % ('\n'.join('- %s：%s' % kv for kv in TOOLS.items()), (cur_code or '未选') + '；全部项目：' + plist)
    ctx = kb.context(['AG工作手册.md'], text, budget=2500)
    if ctx:
        system += '\n\n参考资料（系统知识库）：\n' + ctx
    msgs = [{'role': m['role'], 'content': str(m['content'])[:4000]} for m in history[-12:]]
    by = None; results = []; client = []
    try:
        txt, u, by = roster.ask('dispatcher', msgs, system=system, max_tokens=900, json_mode=True)
        j = parse_json(txt) or {'scope': 'in', 'reply': txt, 'actions': []}
    except LLMError as e:
        j = fallback(text); j['reply'] += '' if '没接入' in j['reply'] or 'API' in j['reply'] else ''
        if '没有接入' not in str(e):
            log('chat 模型失败，改规则：%s' % e)
    for rnd in range(2):
        if j.get('scope') == 'out':
            j['reply'] = OUT_OF_SCOPE; j['actions'] = []; break
        acts = [x for x in (j.get('actions') or []) if isinstance(x, dict) and x.get('tool') in TOOLS][:3]
        srv = [x for x in acts if x['tool'] not in CLIENT]; client += [x for x in acts if x['tool'] in CLIENT]
        if not srv:
            break
        res = []
        for x in srv:
            try:
                r = run_tool(x['tool'], x.get('args') or {}, user)
            except Exception as e:
                r = {'error': str(e)[:200]}
            res.append({'tool': x['tool'], 'args': x.get('args'), 'result': r})
        results += res
        if not by:
            j = {'scope': 'in', 'reply': j.get('reply', ''), 'actions': []}; break
        msgs = msgs + [{'role': 'assistant', 'content': json.dumps(j, ensure_ascii=False)[:3000]},
                       {'role': 'user', 'content': '工具结果：' + json.dumps(res, ensure_ascii=False)[:6000] + '\n请根据结果给用户最终回答（JSON，actions 一般为空）。'}]
        try:
            txt, u, by = roster.ask('dispatcher', msgs, system=system, max_tokens=900, json_mode=True)
            j = parse_json(txt) or {'scope': 'in', 'reply': txt, 'actions': []}
        except LLMError:
            break
    out = {'reply': j.get('reply') or '', 'scope': j.get('scope', 'in'), 'results': results, 'client': client, 'by': by and by['model']}
    jappend(dpath('chat', time.strftime('%Y%m') + '.jsonl'), {'ts': int(time.time()), 'user': user, 'q': text[:1000], 'a': out['reply'][:1000], 'by': out['by']})
    return out
