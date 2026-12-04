"""项目管理：套数、删除（挪到备份，不真删）、零件"谁建的"标签（对比不同模型/帮手的建模质量）"""
import os, re, shutil, time
from .util import RKM, WEBD, dpath, jload, jsave, now, safe_code, log

IX = os.path.join(WEBD, 'index.json')


def listing():
    out = []
    for p in jload(IX, []) or []:
        d = os.path.join(WEBD, p['code']); b = jload(os.path.join(d, 'book.json')) or {}
        p = dict(p); p.setdefault('sets', 1)
        p['updated'] = int(os.path.getmtime(os.path.join(d, 'book.json'))) if os.path.exists(os.path.join(d, 'book.json')) else 0
        p['weight'] = round((b.get('tree') or {}).get('tw') or 0, 1)
        out.append(p)
    return out


def set_sets(code, sets):
    sets = max(1, min(100000, int(sets)))
    ix = jload(IX, []) or []
    for p in ix:
        if p['code'] == code:
            p['sets'] = sets
    jsave(IX, ix)
    return sets


def delete(code, by=''):
    code = safe_code(code); ix = jload(IX, []) or []
    if not any(p['code'] == code for p in ix):
        raise RuntimeError('没有项目 %s' % code)
    if len(ix) <= 1:
        raise RuntimeError('至少要留一个项目')
    src = os.path.join(WEBD, code); dst = os.path.join(RKM, 'backup', '_deleted', '%s_%s' % (code, time.strftime('%Y%m%d_%H%M%S')))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isdir(src):
        shutil.move(src, dst)
    jsave(IX, [p for p in ix if p['code'] != code])
    log('删除项目 %s by %s → %s' % (code, by, dst))
    return {'msg': '项目 %s 已删除（数据挪到 backup/_deleted，需要时能找回）' % code, 'backup': dst}


# ---------- 谁建的 ----------
WHO = {'muse': 'Muse', 'hark': 'Hark', 'cue': 'Cue', 'c': 'C', 'a': 'A'}


def prov(code):
    """返回 {BOM序号: {by, model, ts, src}}"""
    out = {}
    log_f = os.path.join(RKM, 'dev', 'gate_install.log')
    if os.path.exists(log_f):
        pat = re.compile(r'^== (\S+ \S+) 安装 (\w+)：(.*)$')
        for ln in open(log_f, encoding='utf-8', errors='ignore'):
            m = pat.match(ln.strip())
            if not m:
                continue
            ts, who, lst = m.groups()
            for it in lst.split():
                c, _, p = it.partition(':')
                if c == code and p:
                    out[p] = {'by': WHO.get(who.lower(), who), 'src': '帮手交付（交叉检查通过）', 'ts': ts}
    for p, v in (jload(dpath('prov', code + '.json'), {}) or {}).items():
        out[p] = v
    return out


def set_prov(code, p, by, model='', src='', review=None):
    f = dpath('prov', safe_code(code) + '.json'); d = jload(f, {}) or {}
    d[p] = {'by': by, 'model': model, 'src': src, 'ts': time.strftime('%Y-%m-%d %H:%M'), 'review': review}
    jsave(f, d)
