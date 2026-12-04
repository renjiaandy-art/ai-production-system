"""本地知识库：跟着系统走（ag/kb/*.md）。
- 调模型时按岗位+任务关键词自动挑相关段落喂进去（不用向量库，离线可用）
- 出错/人工修正/复核不过 → 记进 kb/learn/*.jsonl；知识员定时整理成「经验沉淀.md」
- 自动备份到网盘（WebDAV：坚果云/Alist 挂的百度/阿里盘都行），没配就备份在本机"""
import os, re, glob, time, zipfile, io, base64, urllib.request, ssl
from . import config
from .util import KB, DATA, dpath, jappend, jlines, jload, jsave, log, now

LEARN = os.path.join(KB, 'learn')
os.makedirs(LEARN, exist_ok=True)
_cache = {'ts': 0, 'chunks': []}


def docs():
    out = []
    for f in sorted(glob.glob(KB + '/*.md')):
        st = os.stat(f)
        out.append({'name': os.path.basename(f), 'size': st.st_size, 'mtime': int(st.st_mtime)})
    return out


def read(name):
    f = os.path.join(KB, os.path.basename(name))
    return open(f, encoding='utf-8').read() if os.path.exists(f) else ''


def write(name, text):
    name = os.path.basename(name)
    if not name.endswith('.md'):
        name += '.md'
    open(os.path.join(KB, name), 'w', encoding='utf-8').write(text)
    _cache['ts'] = 0
    learn('kb_edit', {'doc': name, 'size': len(text)})


def _chunks():
    mt = max([os.path.getmtime(f) for f in glob.glob(KB + '/*.md')] or [0])
    if _cache['ts'] >= mt and _cache['chunks']:
        return _cache['chunks']
    out = []
    for f in sorted(glob.glob(KB + '/*.md')):
        name = os.path.basename(f); txt = open(f, encoding='utf-8').read()
        parts = re.split(r'\n(?=#{1,3} )', txt)
        for i, p in enumerate(parts):
            p = p.strip()
            if len(p) < 20:
                continue
            for j in range(0, len(p), 1800):               # 过长段落切开
                seg = p[j:j + 1800]
                out.append({'doc': name, 'i': i, 'text': seg, 'grams': _grams(seg)})
    _cache.update(ts=time.time(), chunks=out)
    return out


def _grams(s):
    s = s.lower(); g = set(re.findall(r'[a-z0-9][a-z0-9._-]+', s))
    zh = re.findall(r'[一-鿿]+', s)
    for w in zh:
        g.update(w[i:i + 2] for i in range(len(w) - 1))
    return g


def search(q, k=6, docs_first=None):
    qg = _grams(q)
    if not qg:
        return []
    res = []
    for c in _chunks():
        hit = len(qg & c['grams'])
        if not hit:
            continue
        s = hit / (1 + len(qg)) + (0.3 if docs_first and c['doc'] in docs_first else 0)
        res.append((s, c))
    res.sort(key=lambda x: -x[0])
    return [{'doc': c['doc'], 'text': c['text'], 'score': round(s, 3)} for s, c in res[:k]]


def context(role_kb, q, budget=6000):
    """给某岗位拼知识库上下文：默认文档的开头 + 按任务关键词检索的段落，控制在 budget 字以内（省 token）"""
    out, used = [], 0
    for c in search(q, k=10, docs_first=role_kb):
        t = '【%s】\n%s' % (c['doc'], c['text'])
        if used + len(t) > budget:
            break
        out.append(t); used += len(t)
    exp = read('经验沉淀.md')
    if exp and used < budget:
        tail = exp[-min(len(exp), budget - used):]
        out.append('【经验沉淀（最近）】\n' + tail)
    return '\n\n'.join(out)


def learn(kind, rec):
    """记一条学习素材：fix(人工修正) / review_fail(复核不过) / issue(问题+方案) / chat(对话反馈) / kb_edit"""
    rec = dict(rec, ts=now(), kind=kind)
    jappend(os.path.join(LEARN, kind + '.jsonl'), rec)


def pending_learn():
    st = jload(dpath('kb_state.json'), {}) or {}
    last = st.get('curated', 0); out = []
    for f in glob.glob(LEARN + '/*.jsonl'):
        out += [r for r in jlines(f) if r.get('ts', 0) > last and r.get('kind') != 'kb_edit']
    return sorted(out, key=lambda r: r['ts'])


def curate(progress=None):
    """知识员：把新学习素材整理进 经验沉淀.md。没接模型时也会把原始记录按条目追加，不丢。"""
    from . import roster
    recs = pending_learn()
    if not recs:
        return '没有新的学习素材'
    f = os.path.join(KB, '经验沉淀.md')
    if not os.path.exists(f):
        open(f, 'w', encoding='utf-8').write('# 经验沉淀（系统自动整理，越用越准）\n\n每条：问题 → 原因 → 做法 → 怎么验证。来源：人工三维修正、复核不通过、问题清单。\n')
    raw = '\n'.join('- [%s] %s' % (r['kind'], _brief(r)) for r in recs[-80:])
    text = None
    try:
        sysmsg = '你是AG生产系统的知识员。把下面的原始记录整理成可复用的经验条目，供以后识图/建模/装配/复核时参考。只写机械制图、建模、装配、工艺相关的规律，合并重复项，每条格式：\n### 标题\n- 问题：\n- 原因：\n- 做法：\n- 验证：\n不要编造记录里没有的事实。'
        text, _, _ = roster.ask('curator', [{'role': 'user', 'content': raw}], system=sysmsg, max_tokens=2500)
    except Exception as e:
        log('知识整理没用模型：%s' % e)
    if text and not text.lstrip().startswith('###'):          # 推理型模型没写出正文（只剩思考过程）→ 不当结果写进知识库，退回原始记录
        log('知识整理：模型没给出条目（%d 字），按原始记录追加' % len(text)); text = None
    block = '\n\n## %s 整理（%d 条素材）\n\n' % (time.strftime('%Y-%m-%d %H:%M'), len(recs)) + (text or raw)
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write(block + '\n')
    st = jload(dpath('kb_state.json'), {}) or {}; st['curated'] = recs[-1]['ts']; jsave(dpath('kb_state.json'), st)
    _cache['ts'] = 0
    return '已整理 %d 条' % len(recs)


def _brief(r):
    d = {k: v for k, v in r.items() if k not in ('ts', 'kind', 'M', 'items')}
    return str(d)[:400]


# ---------- 备份 ----------
def make_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in glob.glob(KB + '/**/*', recursive=True):
            if os.path.isfile(f):
                z.write(f, 'kb/' + os.path.relpath(f, KB))
        for sub in ('fixes', 'stdlib', 'prov'):
            for f in glob.glob(os.path.join(DATA, sub, '**/*'), recursive=True):
                if os.path.isfile(f) and os.path.getsize(f) < 20e6:
                    z.write(f, 'data/' + os.path.relpath(f, DATA))
        for f in ('model_scores.json', 'usage.json'):
            p = os.path.join(DATA, f)
            if os.path.exists(p):
                z.write(p, 'data/' + f)
    return buf.getvalue()


def backup():
    c = config.load(); b = c['backup']; data = make_zip()
    name = 'AG_kb_%s.zip' % time.strftime('%Y%m%d_%H%M')
    loc = dpath('backup', name); open(loc, 'wb').write(data)
    olds = sorted(glob.glob(dpath('backup', 'AG_kb_*.zip')))
    for o in olds[:-15]:
        os.remove(o)
    msg = '本机已备份 %s（%.1f MB）' % (name, len(data) / 1e6)
    if b.get('webdav_url'):
        try:
            base = b['webdav_url'].rstrip('/') + '/' + urllib.request.quote(b.get('dir') or 'AG系统备份')
            auth = 'Basic ' + base64.b64encode(('%s:%s' % (b.get('user', ''), config.unseal(b.get('password', '')))).encode()).decode()
            ctx = ssl.create_default_context()
            try:
                urllib.request.urlopen(urllib.request.Request(base, method='MKCOL', headers={'authorization': auth}), timeout=30, context=ctx)
            except Exception:
                pass
            urllib.request.urlopen(urllib.request.Request(base + '/' + urllib.request.quote(name), data=data, method='PUT',
                                                          headers={'authorization': auth, 'content-type': 'application/zip'}), timeout=300, context=ctx)
            msg += '；网盘已上传'
        except Exception as e:
            msg += '；网盘上传失败：%s' % str(e)[:150]
    c = config.load(); c['backup']['last'] = now(); c['backup']['last_msg'] = msg; config.save(c)
    return msg
