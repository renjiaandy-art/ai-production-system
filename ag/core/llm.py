"""大模型调用：OpenAI 兼容 / Anthropic 两种协议；带超时、重试、熔断（某个模型连错就暂停一会儿，自动换下一个）。
只用标准库，断网时系统其它功能照常。"""
import json, time, base64, threading, urllib.request, urllib.error, ssl, re
from . import config
from .util import log, now

_cool = {}          # (provider_id, model) -> 恢复时间
_fail = {}
_lock = threading.Lock()
_ctx = ssl.create_default_context()
try:
    import certifi
    _ctx = ssl.create_default_context(cafile=certifi.where())
except Exception:
    pass


class LLMError(Exception):
    pass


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
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        txt = e.read().decode('utf-8', 'replace')[:400]
        raise LLMError('HTTP %d %s' % (e.code, txt))
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(str(e)[:300])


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


def call(p, model, messages, system='', images=None, max_tokens=1500, temperature=0.2, timeout=120, json_mode=False):
    """messages: [{'role':'user'|'assistant','content':str}]；images 加到最后一条 user 消息。返回 (文本, 用量dict)"""
    proto = _proto(p); key = config.key_of(p); base = _base(p)
    msgs = [dict(m) for m in messages]
    if images:
        last = msgs[-1]
        parts = [{'type': 'text', 'text': last['content']}] + [_img_part(proto, i) for i in images]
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
        try:
            j = _http(base + '/chat/completions', body, {'authorization': 'Bearer ' + key}, timeout)
        except LLMError as e:
            if json_mode and ('response_format' in str(e) or 'HTTP 400' in str(e)):
                body.pop('response_format', None)
                j = _http(base + '/chat/completions', body, {'authorization': 'Bearer ' + key}, timeout)
            else:
                raise
        ch = (j.get('choices') or [{}])[0].get('message') or {}
        txt = ch.get('content') or ''
        if isinstance(txt, list):
            txt = ''.join(x.get('text', '') for x in txt if isinstance(x, dict))
        if not txt and ch.get('reasoning_content'):
            txt = ch['reasoning_content']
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
        if _fail[k] >= 2 or '429' in err or 'rate' in err.lower() or 'quota' in err.lower():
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
