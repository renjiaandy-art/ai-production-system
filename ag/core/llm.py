"""大模型调用：OpenAI 兼容 / Anthropic 两种协议；带超时、重试、熔断（某个模型连错就暂停一会儿，自动换下一个）。
只用标准库，断网时系统其它功能照常。"""
import contextlib, http.client, json, socket, time, base64, threading, urllib.request, urllib.error, ssl, re
from . import config
from .util import log, now

_cool = {}          # (provider_id, model) -> 恢复时间
_fail = {}
_quirk = {}         # (provider_id, model) -> 该模型不认的参数，试出来后记住，下次直接按对的发
_lock = threading.Lock()
_ctx = ssl.create_default_context()
try:
    import certifi
    _ctx = ssl.create_default_context(cafile=certifi.where())
except Exception:
    pass


class LLMError(Exception):
    pass


class _Alive(http.client.HTTPSConnection):
    """模型思考几分钟时连接上没有数据，会被路由器或代理悄悄断开，程序却一直干等。每 20 秒发一次心跳，断了马上知道"""
    def connect(self):
        super().connect()
        _beat(self.sock)


class _AlivePlain(http.client.HTTPConnection):
    def connect(self):
        super().connect()
        _beat(self.sock)


def _beat(sock):
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        idle = getattr(socket, 'TCP_KEEPIDLE', 0x10)       # macOS 上叫 TCP_KEEPALIVE，编号 0x10
        for opt, v in ((idle, 20), (getattr(socket, 'TCP_KEEPINTVL', 0x101), 10), (getattr(socket, 'TCP_KEEPCNT', 0x102), 3)):
            sock.setsockopt(socket.IPPROTO_TCP, opt, v)
    except OSError:
        pass


class _HTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Alive, req, context=_ctx)


class _HTTP(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_AlivePlain, req)


def _open(req, timeout):
    return urllib.request.build_opener(_HTTPS, _HTTP).open(req, timeout=timeout)


def _proto(p):
    pr = p.get('protocol') or 'auto'
    if pr == 'auto':
        pr = 'anthropic' if 'anthropic.com' in (p.get('base_url') or '') else 'openai'
    return pr


def _base(p):
    return (p.get('base_url') or '').rstrip('/')


def _http(url, body, headers, timeout):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=dict({'content-type': 'application/json', 'user-agent': 'AG-system/1.0'}, **headers),
                                 method='POST' if data is not None else 'GET')
    try:
        with _open(req, timeout) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        txt = e.read().decode('utf-8', 'replace')[:400]
        raise LLMError('HTTP %d %s' % (e.code, txt))
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(str(e)[:300])


def _http_stream(url, body, headers, timeout):
    """边生成边收，拼成和一次性返回一样的格式。免费平台对长回答会掐断一次性请求"""
    req = urllib.request.Request(url, data=json.dumps(dict(body, stream=True, stream_options={'include_usage': True})).encode(),
                                 headers=dict({'content-type': 'application/json', 'user-agent': 'AG-system/1.0'}, **headers), method='POST')
    txt, think, usage, fin, t0 = [], [], {}, None, time.time()
    try:
        with _open(req, min(timeout, 180)) as r:
            for line in r:
                line = line.decode('utf-8', 'replace').strip()
                if not line.startswith('data:') or line[5:].strip() == '[DONE]':
                    continue
                d = json.loads(line[5:]); usage = d.get('usage') or usage
                if d.get('error'):
                    raise LLMError('HTTP 502 ' + str(d['error'])[:300])
                for c in d.get('choices') or []:
                    m = c.get('delta') or {}; fin = c.get('finish_reason') or fin
                    if m.get('content') is not None:
                        txt.append(str(m['content']))
                    if m.get('reasoning_content') or m.get('reasoning'):
                        think.append(str(m.get('reasoning_content') or m.get('reasoning')))
                if time.time() - t0 > timeout:
                    raise LLMError('timed out：%d 秒没有写完' % timeout)
    except urllib.error.HTTPError as e:
        raise LLMError('HTTP %d %s' % (e.code, e.read().decode('utf-8', 'replace')[:400]))
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(str(e)[:300])
    if not ''.join(txt).strip() and think:
        raise LLMError('一直在思考，没有写出正文')
    if not fin:
        raise LLMError('回答中途断开（connection reset by peer）')
    return {'choices': [{'message': {'content': ''.join(txt)}, 'finish_reason': fin}], 'usage': usage}


def list_models(p):
    """查这家平台有哪些模型"""
    key = config.key_of(p); base = _base(p)
    if _proto(p) == 'anthropic':
        j = _http(base + '/v1/models?limit=200', None, {'x-api-key': key, 'anthropic-version': '2023-06-01'}, 30)
    else:
        try:
            j = _http(base + '/models', None, {'authorization': 'Bearer ' + key}, 30)
        except LLMError:
            if base.endswith('/v1'):
                raise
            j = _http(base + '/v1/models', None, {'authorization': 'Bearer ' + key}, 30)
            p['base_url'] = base + '/v1'
    return [m.get('id') for m in (j.get('data') or j.get('models') or []) if m.get('id')]


def official_openai(p):
    return 'api.openai.com' in (p.get('base_url') or '')


# OpenAI 5 代以后和 o 系列：只认 max_completion_tokens、不认自定义温度，思考也占输出额度
_NEWGEN = re.compile(r'^(gpt-([5-9]|\d\d)|o\d|chat-latest)', re.I)
THINK_ROOM = 4000   # 给思考留的额度（只是上限，按实际用量计费）


_SHAKY = re.compile(r'HTTP (5\d\d|408|429)|server_error|rate_limit|EOF occurred|closed connection|reset by peer|timed out|Broken pipe|Temporary failure|unreachable|refused|getaddrinfo|nodename', re.I)


def _steady(fn, waits):
    """网络瞬断、平台忙时等一会儿再发；余额不足这类重发没用的直接报"""
    for w in list(waits) + [None]:
        try:
            return fn()
        except LLMError as e:
            if w is None or not _SHAKY.search(str(e)) or 'insufficient_quota' in str(e):
                raise
            time.sleep(w)


_queue = {}


def _turn(p, model):
    """有的免费平台同一时间只接一个请求：配置 serial 里的模型在本机排队，一个一个发"""
    if not any(re.search(rx, model) for rx in p.get('serial') or []):
        return contextlib.nullcontext()
    with _lock:
        return _queue.setdefault(p.get('id'), threading.Lock())


def _chat_openai(p, model, body, key, timeout):
    """发 chat/completions；平台说哪个参数不支持就换掉重发，并记住"""
    k = (p.get('id'), model); q = _quirk.setdefault(k, set())
    if official_openai(p):
        q.add('mct')
        if _NEWGEN.match(model):
            q.update(('think', 'notemp'))
    for _ in range(4):
        b = dict(body)
        if 'think' in q:
            b['max_tokens'] += THINK_ROOM
        if 'mct' in q:
            b['max_completion_tokens'] = b.pop('max_tokens')
        if 'notemp' in q:
            b.pop('temperature', None)
        if 'nojson' in q:
            b.pop('response_format', None)
        try:
            return (_http_stream if p.get('stream') else _http)(_base(p) + '/chat/completions', b, {'authorization': 'Bearer ' + key}, timeout)
        except LLMError as e:
            s = str(e); new = None
            if 'HTTP 400' in s:
                if 'max_completion_tokens' in s and 'mct' not in q:
                    new = ('mct', 'think')
                elif 'temperature' in s and 'temperature' in b:
                    new = ('notemp',)
                elif 'response_format' in b:
                    new = ('nojson',)
            if not new:
                raise
            q.update(new)
    raise LLMError('参数换了几次平台都不接受')


def _background(p, model, body, key, timeout):
    """OpenAI 后台任务：交上去马上拿到编号，再一次次短查结果。模型想几分钟也不占着连接，断线不丢、不用重发多花钱"""
    base, head = _base(p), {'authorization': 'Bearer ' + key}
    items = []
    for m in body['messages']:
        c = m['content']
        kind = 'output_text' if m['role'] == 'assistant' else 'input_text'
        parts = [dict(type=kind, text=c)] if isinstance(c, str) else [
            dict(type=kind, text=x['text']) if x['type'] == 'text' else
            dict(type='input_image', image_url=x['image_url']['url'], detail=x['image_url'].get('detail') or 'auto') for x in c]
        items.append(dict(role='developer' if m['role'] == 'system' else m['role'], content=parts))
    b = dict(model=model, input=items, background=True, store=True, reasoning=dict(effort=body['reasoning_effort']),
             max_output_tokens=body['max_tokens'] + THINK_ROOM)
    if body.get('response_format'):
        b['text'] = dict(format=body['response_format'])
    r = _http(base + '/responses', b, head, 120)
    rid, end, lost, wait = r['id'], time.time() + timeout, 0, 2
    url = '%s/responses/%s' % (base, rid)
    try:
        while r.get('status') in ('queued', 'in_progress'):
            if time.time() > end:
                raise LLMError('想了 %d 秒还没算完，已取消' % timeout)
            time.sleep(wait)
            wait = min(wait + 1, 6)
            try:
                r = _http(url, None, head, 20)
                lost = 0
            except LLMError as e:                           # 查结果时断线：任务还在算，接着查就行
                lost += 1
                if lost >= 12 or not _SHAKY.search(str(e)):
                    raise
        if r.get('status') not in ('completed', 'incomplete'):
            e = r.get('error') or {}
            raise LLMError('%s %s %s' % (r.get('status'), e.get('code') or '', str(e.get('message') or '')[:200]))
    finally:                                                # 图纸不留在平台上；没算完的顺手取消，免得白花钱
        threading.Thread(target=_forget, args=(url, head, r.get('status') in ('queued', 'in_progress')), daemon=False).start()
    txt = ''.join(c.get('text') or '' for o in r.get('output') or [] if o.get('type') == 'message' for c in o.get('content') or [])
    u = r.get('usage') or {}
    return dict(choices=[dict(message=dict(content=txt), finish_reason='length' if r['status'] == 'incomplete' else 'stop')],
                usage=dict(prompt_tokens=u.get('input_tokens', 0), completion_tokens=u.get('output_tokens', 0)))


def _forget(url, head, running):
    for tail, method in (([('/cancel', 'POST')] if running else []) + [('', 'DELETE')]):
        for _ in range(3):
            try:
                _open(urllib.request.Request(url + tail, headers=head, method=method), 20).close()
                break
            except urllib.error.HTTPError:
                break
            except Exception:
                time.sleep(2)


def _img_part(proto, img):
    """img: bytes 或 data URL"""
    if isinstance(img, bytes):
        mt = 'image/png' if img[:4] == b'\x89PNG' else 'image/jpeg'
        b64 = base64.b64encode(img).decode()
    else:
        m = re.match(r'data:([^;]+);base64,(.*)', img, re.S)
        mt, b64 = (m.group(1), m.group(2)) if m else ('image/png', img)
    if proto == 'anthropic':
        return {'type': 'image', 'source': {'type': 'base64', 'media_type': mt, 'data': b64}}
    return {'type': 'image_url', 'image_url': {'url': 'data:%s;base64,%s' % (mt, b64)}}


def call(p, model, messages, system='', images=None, max_tokens=1500, temperature=0.2, timeout=120, json_mode=False, effort=None):
    """messages: [{'role':'user'|'assistant','content':str}]；images 加到最后一条 user 消息。返回 (文本, 用量dict)"""
    timeout = timeout * float(p.get('slow') or 1)          # 免费平台慢，按平台放宽
    proto = _proto(p); key = config.key_of(p); base = _base(p)
    msgs = [dict(m) for m in messages]
    if images:
        last = msgs[-1]
        parts = [{'type': 'text', 'text': last['content']}] + [_img_part(proto, i) for i in images]
        if official_openai(p) or model.startswith("gemini"):      # 高清档够读图，不按原始像素计费
            for x in parts[1:]:
                x['image_url']['detail'] = 'high'
        last['content'] = parts
    t0 = time.time()
    if proto == 'anthropic':
        body = {'model': model, 'max_tokens': max_tokens, 'temperature': temperature, 'messages': msgs}
        if system:
            body['system'] = system
        j = _http(base + '/v1/messages', body, {'x-api-key': key, 'anthropic-version': '2023-06-01'}, timeout)
        txt = ''.join(b.get('text', '') for b in j.get('content', []) if b.get('type') == 'text')
        u = j.get('usage') or {}
        usage = {'in': u.get('input_tokens', 0), 'out': u.get('output_tokens', 0)}
    else:
        if system:
            msgs = [{'role': 'system', 'content': system}] + msgs
        body = {'model': model, 'messages': msgs, 'max_tokens': max_tokens, 'temperature': temperature}
        if json_mode:
            body['response_format'] = {'type': 'json_object'}
        if effort and official_openai(p) and _NEWGEN.match(model):      # 读图等难活：加深思考，额度也要放宽
            body['reasoning_effort'] = effort; body['max_tokens'] = max(max_tokens, 26000)
        if p.get('think') is False:                       # 平台给的时间不够想完，就直接答
            body['chat_template_kwargs'] = {'enable_thinking': False}
        if effort:                                        # 读图等难活：各模型的思考开关写法不同，按模型名配置
            for rx, more in (p.get("model_params") or {}).items():
                if re.search(rx, model):
                    body.update(more)
        line = _turn(p, model)
        with line:
            send = lambda: _chat_openai(p, model, body, key, timeout)
            if body.get('reasoning_effort') and official_openai(p):
                send = lambda: _background(p, model, body, key, timeout)
            j = _steady(send, ((20, 60, 120, 180) if p.get('serial') else (4, 12, 30)) if effort else (1,))
        c0 = (j.get('choices') or [{}])[0]; ch = c0.get('message') or {}
        txt = ch.get('content') or ''
        if isinstance(txt, list):
            txt = ''.join(x.get('text', '') for x in txt if isinstance(x, dict))
        if not txt and ch.get('reasoning_content'):
            txt = ch['reasoning_content']
        if not txt and c0.get('finish_reason') == 'length':
            raise LLMError('输出额度被思考用完，没有写出正文')
        u = j.get('usage') or {}
        usage = {'in': u.get('prompt_tokens', 0), 'out': u.get('completion_tokens', 0)}
    usage['ms'] = int((time.time() - t0) * 1000)
    txt = re.sub(r'<think>.*?</think>', '', txt or '', flags=re.S).strip()
    return txt, usage


def available(pid, model):
    with _lock:
        return _cool.get((pid, model), 0) < time.time()


def mark(pid, model, ok, err=''):
    with _lock:
        k = (pid, model)
        if ok:
            _fail[k] = 0
            return
        _fail[k] = _fail.get(k, 0) + 1
        if _fail[k] >= 2 or '429' in err or re.search(r'rate.?limit', err, re.I) or 'quota' in err.lower():
            _cool[k] = time.time() + min(600, 60 * _fail[k])          # 熔断：连续出错先歇 1~10 分钟
            log('熔断 %s/%s %s' % (pid, model, err[:120]))


def parse_json(txt):
    """从模型回复里把 JSON 抠出来（有的模型会包 ```json）"""
    if not txt:
        return None
    m = re.search(r'```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```', txt, re.S)
    s = m.group(1) if m else txt
    for cand in (s, s[s.find('{'):s.rfind('}') + 1] if '{' in s else '', s[s.find('['):s.rfind(']') + 1] if '[' in s else ''):
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:
            continue
    return None


# 小测试图：32x32 纯红 PNG，用来实测模型是否真能看图
RED_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAKklEQVR4nGO4IyJCU8QwasGoBaMWjFowasGoBaMWjFowasGoBaMWDBULAJ3LED3QqzauAAAAAElFTkSuQmCC')
