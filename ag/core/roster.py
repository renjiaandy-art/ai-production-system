"""模型花名册：自动发现每家平台的模型 → 实测（能不能用、多快、能不能看图）→ 按岗位自动分工。
客户只填 API Key，其余全自动。每次复核结果回写分数，路由会越用越准。"""
import re, math, time, threading, concurrent.futures as cf
from . import config, llm
from .workflow import ROLES, ROLE
from .util import dpath, jload, jsave, log, now

SCORES = dpath('model_scores.json')        # {model_key: {role: {n, ok}}} 复核通过率
_slock = threading.Lock()

SKIP = re.compile(r'embed|rerank|tts|asr|whisper|audio|speech|paraformer|sensevoice|cosyvoice|wanx|wan2|flux|stable-?diff|sdxl|dall-?e|cogview|cogvideo|kolors|'
                  r'image-gen|imagen|video|moderation|realtime|transcri|voice|-ocr-|guard|safety|tokenizer|search-|reward', re.I)
VISION = re.compile(r'vl\b|-vl|vl-|vision|visual|4v|qvq|omni|gpt-4o|gpt-4\.1|gpt-5|o3|o4|claude|gemini|llama-4|llama-3\.2-(11|90)b|pixtral|mistral-small-3|'
                    r'gemma-?3|gemma-?4|qwen3\.[5-9]-(\d|max|plus|omni)|glm-4\.?\d*v|internvl|minicpm-v|kimi-vl|vision|doubao.*(vision|1\.5|1-5|seed)|step-1v|step-1o|qwen3-vl|qwen2\.5-vl', re.I)
CODE = re.compile(r'coder|codestral|devstral|code', re.I)
REASON = re.compile(r'r1\b|-r1|reasoner|thinking|qwq|\bo1|\bo3|\bo4|gpt-oss|nemotron|opus|deepseek-v3\.[1-9]|kimi-k2|glm-4\.[5-9]|glm-5|qwen3|minimax-m|sonnet|gpt-5|gemini-2\.5-pro|gemini-3', re.I)
FAST = re.compile(r'flash|turbo|mini|nano|micro|lite|haiku|tiny|small|air|speed|fast|instant|\b[1-9](\.\d)?b\b|-[1-9]b', re.I)
STRONG = re.compile(r'max|plus|pro\b|-pro|opus|ultra|sonnet|gpt-5|gpt-4o|gpt-4\.1|deepseek-v3|deepseek-r1|deepseek-chat|deepseek-reasoner|kimi-k2|glm-4\.[5-9]|glm-5|'
                    r'qwen3-max|qwen-max|qwen3-235|qwen3-coder-480|gemini-2\.5|gemini-3|120b|235b|397b|480b|671b|70b|72b|large', re.I)
ZH = re.compile(r'qwen|glm|deepseek|kimi|moonshot|doubao|ernie|hunyuan|baichuan|yi-|minimax|step|internlm|spark', re.I)


# OpenAI 官方：5 代以后按档位估能力（astra 最强最贵，sol 主力，terra 中档，luna/mini/nano 便宜快）
OA_TIER = {'astra': 0.95, 'sol': 0.92, 'terra': 0.85, 'luna': 0.7, 'mini': 0.65, 'nano': 0.45}
OA_SKIP = re.compile(r'image|live|translate|healthcare|codex|-pro\b|search', re.I)      # 不走对话接口的，或行业专用的
OA_DATED = re.compile(r'-\d{4}-\d{2}-\d{2}$')


def _guess_openai(s):
    m = re.match(r'gpt-(?:4o|4\.1)(-mini|-nano)?$', s)              # 老一代：能用，但排在新模型后面
    if m:
        return {'text': True, 'vision': True, 'code': False, 'reason': False, 'fast': bool(m.group(1)), 'zh': False, 'quality': {None: 0.72, '-mini': 0.5, '-nano': 0.35}[m.group(1)]}
    m = re.match(r'gpt-(\d+(?:\.\d+)?)(?:-(astra|sol|terra|luna|mini|nano))?(?![a-z])', s)
    if not m or float(m.group(1)) < 5:
        return None
    v, t = float(m.group(1)), m.group(2)
    q = OA_TIER.get(t, 0.86) + (v - 5) * 0.01
    return {'text': True, 'vision': True, 'code': False, 'reason': t not in ('mini', 'nano'), 'fast': t in ('luna', 'mini', 'nano'), 'zh': False, 'quality': round(min(q, 1.0), 3)}


def _keep_openai(ids):
    """官方清单里同一个模型有带日期的副本，只留不带日期的；对话用不上的去掉"""
    return [m for m in ids if not OA_SKIP.search(m) and not OA_DATED.search(m)]


def size_b(mid):
    m = re.findall(r'(\d+(?:\.\d+)?)b\b', mid.lower())
    return max(float(x) for x in m) if m else 0.0


def guess(mid):
    """按模型名猜能力（检测后会被实测结果修正）"""
    s = mid.lower(); sz = size_b(s)
    oa = _guess_openai(s.split('/')[-1])
    if oa:
        return oa
    q = 0.5
    if sz:
        q = min(1.0, 0.25 + math.log10(max(sz, 1)) / 2.6)       # 1B→0.25, 8B→0.6, 70B→0.96
    if STRONG.search(s):
        q = max(q, 0.85)
    if FAST.search(s) and not STRONG.search(s):
        q = min(q, 0.6)
    return {'text': True, 'vision': bool(VISION.search(s)), 'code': bool(CODE.search(s)), 'reason': bool(REASON.search(s)),
            'fast': bool(FAST.search(s)) or (0 < sz <= 14), 'zh': bool(ZH.search(s)), 'quality': round(q, 2)}


def probe(p, mid):
    """实测：能否对话、多快、能否看图"""
    r = {'ok': False, 'ms': 0, 'vision_ok': None, 'err': '', 'ts': now()}
    try:
        txt, u = llm.call(p, mid, [{'role': 'user', 'content': '只回复两个字：收到'}], max_tokens=600, timeout=60)
        r['ok'] = bool(txt.strip()) or u.get('out', 0) > 0; r['ms'] = u['ms']
    except Exception as e:
        r['err'] = str(e)[:200]; return r
    g = guess(mid)
    if g['vision']:
        try:
            txt, _ = llm.call(p, mid, [{'role': 'user', 'content': '这张图片是什么颜色？只回答一个颜色词。'}], images=[llm.RED_PNG], max_tokens=600, timeout=90)
            r['vision_ok'] = bool(re.search(r'红|red', txt, re.I))
        except Exception as e:
            r['vision_ok'] = False
    return r


def discover(pid=None, deep=True):
    """查模型 + 实测。deep=False 只拉清单不实测。返回配置里的 providers"""
    c = config.load()
    for p in c['providers']:
        if pid and p['id'] != pid or not p.get('enabled', True):
            continue
        try:
            ids = [m for m in llm.list_models(p) if not SKIP.search(m)]
            if llm.official_openai(p):
                ids = _keep_openai(ids)
            p['list_err'] = ''
        except Exception as e:
            p['list_err'] = str(e)[:200]; ids = [m['id'] for m in p.get('models', [])]
        old = {m['id']: m for m in p.get('models', [])}
        models = []
        for mid in ids[:400]:
            m = old.get(mid) or {'id': mid}
            m['caps'] = guess(mid)
            models.append(m)
        if deep:
            # 实测：太多模型时先测"每类最有希望的"，其余标记未测（阿里百炼几百个模型也不会一次烧掉很多 token）
            cand = sorted(models, key=lambda m: -m['caps']['quality'])
            pick = cand[:40] if len(cand) > 40 else cand
            with cf.ThreadPoolExecutor(6) as ex:
                for m, r in zip(pick, ex.map(lambda m: probe(p, m['id']), pick)):
                    m['probe'] = r
        for m in models:
            pr = m.get('probe') or {}
            if pr.get('vision_ok') is not None:
                m['caps']['vision'] = bool(pr['vision_ok'])
        p['models'] = models; p['checked'] = now()
    config.save(c)
    return c['providers']


def usable(c=None):
    """所有可用模型（已实测能对话的；没实测的也算，排在后面）"""
    c = c or config.load(); out = []
    for p in c['providers']:
        if not p.get('enabled', True) or not config.key_of(p):
            continue
        for m in p.get('models', []):
            pr = m.get('probe') or {}
            if pr and not pr.get('ok'):
                continue
            out.append((p, m))
    return out


def _fam(mid):
    s = mid.lower().split('/')[-1]
    return re.split(r'[-_:.]', s)[0]


def score_of(role, p, m, sc):
    caps = m['caps']; r = ROLE[role]
    if any(not caps.get(n) for n in r['need']):
        return None
    s = caps['quality'] * 3
    for k, w in r['want'].items():
        if k == 'quality':
            s += caps['quality'] * w
        elif caps.get(k):
            s += w * 0.6
    if role in ('table', 'quoter') and caps.get('vision') and not caps.get('fast'):
        s -= 1.0                                          # 读表不用贵的视觉模型
    pr = m.get('probe') or {}
    if pr.get('ok'):
        s += 0.8 - min(pr.get('ms', 3000), 20000) / 25000
    else:
        s -= 0.6                                          # 没实测的往后排
    cost = r['cost']
    if caps.get('fast'):
        s += cost * 1.2
    if size_b(m['id']) >= 100 or re.search(r'opus|max\b|-max|ultra|gpt-5\b|astra', m['id'], re.I):
        s -= cost * 1.0
    st = (sc.get(p['id'] + '/' + m['id']) or {}).get(role)
    if st and st.get('n', 0) >= 3:                       # 复核通过率回写：越用越准
        s += (st['ok'] / st['n'] - 0.7) * 3
    return round(s, 3)


def assign(c=None):
    """按岗位分工：每个岗位一个主力 + 备用（断线自动顶上）"""
    c = c or config.load(); sc = jload(SCORES, {}) or {}
    pool = usable(c); out = {}
    for r in ROLES:
        ranked = []
        for p, m in pool:
            s = score_of(r['id'], p, m, sc)
            if s is not None:
                ranked.append((s, p, m))
        ranked.sort(key=lambda x: -x[0])
        ov = (c.get('role_override') or {}).get(r['id'])
        if ov:
            ranked.sort(key=lambda x: 0 if (x[1]['id'] + '/' + x[2]['id']) == ov else 1)
        out[r['id']] = [{'pid': p['id'], 'pname': p.get('name', p['id']), 'model': m['id'], 'score': s, 'vision': m['caps'].get('vision')} for s, p, m in ranked[:6]]
    # 质检员必须和建模员/装配员不同模型，最好不同家族
    for r in ROLES:
        for other in r.get('differ_from', []):
            if not out.get(other) or not out.get(r['id']):
                continue
            busy = out[other][0]['model']
            lst = out[r['id']]
            diff = [x for x in lst if x['model'] != busy and _fam(x['model']) != _fam(busy)] or [x for x in lst if x['model'] != busy]
            if diff:
                out[r['id']] = diff + [x for x in lst if x not in diff]
    return out


def _ranked(role, c):
    """某岗位全部可用模型按分数排（assign 只留前几名）"""
    sc = jload(SCORES, {}) or {}
    rows = [(score_of(role, p, m, sc), p, m) for p, m in usable(c)]
    rows = sorted((r for r in rows if r[0] is not None), key=lambda r: -r[0])
    return [{'pid': p['id'], 'pname': p.get('name', p['id']), 'model': m['id'], 'score': s, 'vision': m['caps'].get('vision')} for s, p, m in rows]


def plan_text(asg=None):
    asg = asg or assign()
    lines = []
    for r in ROLES:
        a = asg.get(r['id']) or []
        lines.append('%s：%s' % (r['name'], (a[0]['model'] + '（' + a[0]['pname'] + '）') if a else '没有可用模型'))
    return lines


def record(role, pid, model, ok):
    """复核结果回写分数"""
    with _slock:
        sc = jload(SCORES, {}) or {}; k = pid + '/' + model
        d = sc.setdefault(k, {}).setdefault(role, {'n': 0, 'ok': 0})
        d['n'] += 1; d['ok'] += 1 if ok else 0
        jsave(SCORES, sc)


def ask(role, messages, system='', images=None, max_tokens=1500, temperature=0.2, json_mode=False, timeout=120, exclude=None, effort=None, only=None):
    """按岗位调用：主力不行自动换备用（不断线）。返回 (文本, 用量, 用的是谁)"""
    c = config.load(); asg = assign(c); provs = {p['id']: p for p in c['providers']}
    cands = list(asg.get(role) or [])
    if images:
        cands = [x for x in cands if x.get('vision')] or cands
    if only:                                              # 指定档位（读图第一、二、三遍各用不同模型）；该档没有时按原顺序
        t = c.get('tiers') or {}                          # 每台机器可以自己定各档用什么模型
        # 总装定位用第一档；总图拆件第二遍用最强的，第三遍用便宜的裁判。自己定过档位的机器按它的第二、三档
        same = {'pose': 'sol', 'cut2': 'terra' if t else 'astra', 'cut3': 'astra' if t else 'terra'}
        only = t.get(only) or t.get(same.get(only), same.get(only, only))
        rows = _ranked(role, c)
        if isinstance(only, list):                        # 写成清单时按清单顺序，前一个忙就换下一个
            pool = [x for rx in only for x in rows if re.search(rx, x['model'])]
        else:                                             # 同一档用最新版，不被测速快慢带偏
            pool = [x for x in rows if re.search(only, x['model'])]
            pool.sort(key=lambda x: -float((re.match(r'gpt-(\d+(?:\.\d+)?)', x['model']) or [0, 0])[1]))
        cands = pool[:3] or cands
    if exclude:
        cands = [x for x in cands if x['model'] not in exclude] or cands
    if not cands:
        raise llm.LLMError('还没有接入可用的大模型（到「设置 → API 接入」填一个 API Key）')
    cap = float((c.get('budget') or {}).get('usd_day') or 0)
    if cap and spent() >= cap:
        raise BudgetError('今天的 API 花费已到上限 %.2f 美元，到「设置 → API 接入」可以调高' % cap)
    cap = float((c.get('budget') or {}).get('usd_month') or 0)
    if cap and spent(time.strftime('%Y-%m')) >= cap:
        raise BudgetError('本月 API 花费已到上限 %.0f 美元，下月自动恢复，也可到「设置 → API 接入」调高' % cap)
    errs = []
    for x in cands:
        if not llm.available(x['pid'], x['model']):
            continue
        try:
            txt, u = llm.call(provs[x['pid']], x['model'], messages, system=system, images=images, max_tokens=max_tokens,
                              temperature=temperature, json_mode=json_mode, timeout=timeout, effort=effort)
            llm.mark(x['pid'], x['model'], True)
            _usage(role, x, u)
            return txt, u, x
        except Exception as e:
            llm.mark(x['pid'], x['model'], False, str(e)); errs.append('%s: %s' % (x['model'], str(e)[:120]))
            log('岗位 %s 调用失败 %s %s' % (role, x['model'], e))
    raise llm.LLMError('该岗位的模型都调用失败：' + ' | '.join(errs[:3]))


USAGE = dpath('usage.json')
# 美元/百万 token（输入, 输出）。按公开报价估算，只用来控制花费，实际以平台账单为准
PRICE = [(r'^@cf/|:free$|-free$', 0, 0), (r'astra', 8, 40), (r'gpt-[5-9].*sol|gpt-5\.\d$', 2, 10), (r'terra', 1, 5), (r'luna|nano', 0.2, 1.2), (r'mini', 0.75, 4.5)]


class BudgetError(llm.LLMError):
    pass


def cost(model, i, o):
    a, b = next(((a, b) for k, a, b in PRICE if re.search(k, model)), (3, 15))
    return (i * a + o * b) / 1e6


def spent(day=None):
    day = day or time.strftime('%Y-%m-%d')
    return sum(cost(k.split('|', 2)[2], v['in'], v['out']) for k, v in (jload(USAGE, {}) or {}).items() if k.split('|')[0].startswith(day))      # day 也可以只给到月


def _usage(role, x, u):
    with _slock:
        d = jload(USAGE, {}) or {}; day = time.strftime('%Y-%m-%d')
        k = '%s|%s|%s' % (day, role, x['model'])
        e = d.setdefault(k, {'calls': 0, 'in': 0, 'out': 0})
        e['calls'] += 1; e['in'] += u.get('in', 0); e['out'] += u.get('out', 0)
        if len(d) > 3000:
            for kk in sorted(d)[:1000]:
                d.pop(kk)
        jsave(USAGE, d)
