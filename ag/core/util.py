"""AG 生产系统 · 公共工具：路径、JSON 读写、日志（Python 3.9 兼容）"""
import os, json, time, threading, re

RKM = os.environ.get('RK_HOME', os.path.expanduser('~/AI生产系统'))      # 系统根目录（Mac: ~/AI生产系统）
AG = os.path.join(RKM, 'ag')
DATA = os.path.join(AG, 'data')          # 运行数据：配置、任务、修正记录、标准件库……（不进 git）
KB = os.path.join(AG, 'kb')              # 知识库：跟着系统走，接 API 时自动喂给模型
WEB = os.path.join(RKM, 'web')
WEBD = os.path.join(WEB, 'd')
for _d in (DATA, KB):
    os.makedirs(_d, exist_ok=True)

_lock = threading.RLock()


def now():
    return int(time.time())


def dpath(*a):
    p = os.path.join(DATA, *a)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def jload(f, d=None):
    try:
        with open(f, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return d


def jsave(f, o):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    tmp = f + '.tmp%d' % threading.get_ident()
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(o, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, f)


def jappend(f, o):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with _lock, open(f, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(o, ensure_ascii=False) + '\n')


def jlines(f, limit=None):
    out = []
    try:
        with open(f, encoding='utf-8') as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except Exception:
                        pass
    except Exception:
        pass
    return out[-limit:] if limit else out


def log(msg):
    with _lock, open(dpath('ag.log'), 'a', encoding='utf-8') as fh:
        fh.write(time.strftime('%m-%d %H:%M:%S ') + msg + '\n')


def safe_code(s):
    return re.sub(r'[^A-Za-z0-9_-]', '', s or '')[:24]


def safe_path(s):
    return bool(s) and all(c.isdigit() or c == '.' for c in s)


def projects():
    return jload(os.path.join(WEBD, 'index.json'), []) or []
