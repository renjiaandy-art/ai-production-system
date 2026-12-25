"""AG 配置：API 接入（多家）、并行开关、备份、单价表。钥匙只存在本机 data/config.json（权限 600），接口返回时打码。"""
import os, base64, hashlib, uuid, copy
from .util import dpath, jload, jsave, _lock

F = dpath('config.json')

# 常见国内/国外平台：客户只选平台、粘贴 API Key 就能用
PRESETS = [
    {'id': 'dashscope', 'name': '阿里云百炼（通义千问等几百种模型）', 'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'protocol': 'openai'},
    {'id': 'deepseek', 'name': 'DeepSeek 深度求索', 'base_url': 'https://api.deepseek.com/v1', 'protocol': 'openai'},
    {'id': 'zhipu', 'name': '智谱 GLM', 'base_url': 'https://open.bigmodel.cn/api/paas/v4', 'protocol': 'openai'},
    {'id': 'moonshot', 'name': '月之暗面 Kimi', 'base_url': 'https://api.moonshot.cn/v1', 'protocol': 'openai'},
    {'id': 'volc', 'name': '火山方舟（豆包）', 'base_url': 'https://ark.cn-beijing.volces.com/api/v3', 'protocol': 'openai'},
    {'id': 'siliconflow', 'name': '硅基流动', 'base_url': 'https://api.siliconflow.cn/v1', 'protocol': 'openai'},
    {'id': 'openai', 'name': 'OpenAI', 'base_url': 'https://api.openai.com/v1', 'protocol': 'openai'},
    {'id': 'anthropic', 'name': 'Anthropic Claude', 'base_url': 'https://api.anthropic.com', 'protocol': 'anthropic'},
    {'id': 'custom', 'name': '自建/反代中心（OpenAI 兼容）', 'base_url': '', 'protocol': 'openai'},
]

DEFAULT_PRICES = {
    'material': {'碳钢': 5.2, '不锈钢': 19.0, '铝': 26.0, '铜': 75.0, '其它': 8.0},          # 元/kg
    'route': {'LASER': 1.5, 'FLAME': 1.2, 'PLASMA': 1.3, 'SAW': 0.6, 'TUBE': 1.0, 'BEND': 0.8, 'WELD': 3.5, 'TURN': 9.0,
              'MILL': 12.0, 'DRILL': 1.2, 'TAP': 1.0, 'PAINT': 2.2, 'OUTS': 6.0, 'HEAT': 3.0},             # 元/kg（工时折算）
    'std_unit': 2.0, 'buy_unit': 120.0,                 # 标准件/外购件 没有单价时的估算（元/件）
    'manage_pct': 8.0, 'profit_pct': 15.0, 'tax_pct': 13.0,
}

DEFAULT = {
    'providers': [],
    'parallel': {'enabled': False, 'max': 0},          # max=0 自动
    'backup': {'webdav_url': '', 'user': '', 'password': '', 'dir': 'AG系统备份', 'auto': True, 'last': 0, 'last_msg': ''},
    'prices': DEFAULT_PRICES,
    'role_override': {},
    'tiers': {},                                        # 读图三档用什么模型（正则），如 {"sol": "qwen3.8", "terra": "gemma-4"}；空的按 OpenAI 档位
    'budget': {'usd_day': 10.0, 'usd_month': 0},                         # 每天最多花多少美元，0=不限；到了就停，不再调用
    'company': {'name': ''},
}

_SEED = hashlib.sha256(('ag-' + str(uuid.getnode())).encode()).digest()


def _xor(b):
    return bytes(x ^ _SEED[i % len(_SEED)] for i, x in enumerate(b))


def seal(s):
    return 'ag1:' + base64.b64encode(_xor(s.encode())).decode() if s else ''


def unseal(s):
    if not s:
        return ''
    if not s.startswith('ag1:'):
        return s
    try:
        return _xor(base64.b64decode(s[4:])).decode()
    except Exception:
        return ''


def load():
    with _lock:
        c = jload(F, None) or {}
        out = copy.deepcopy(DEFAULT)
        for k, v in c.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update(v)
            else:
                out[k] = v
        p = out['prices']
        for k in ('material', 'route'):
            p[k] = dict(DEFAULT_PRICES[k], **(p.get(k) or {}))
        return out


def save(c):
    with _lock:
        jsave(F, c)
        try:
            os.chmod(F, 0o600)
        except Exception:
            pass


def key_of(p):
    return unseal(p.get('key', ''))


def mask(k):
    return (k[:4] + '…' + k[-4:]) if k and len(k) > 10 else ('已填' if k else '')


def public(c=None):
    """给网页看的配置：钥匙打码"""
    c = copy.deepcopy(c or load())
    for p in c['providers']:
        p['key_mask'] = mask(key_of(p))
        p.pop('key', None)
    b = c['backup']
    b['password_set'] = bool(b.get('password'))
    b.pop('password', None)
    return c
