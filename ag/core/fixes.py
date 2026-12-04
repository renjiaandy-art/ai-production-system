"""三维人工微调：在总成里移动/旋转/镜像修正某个件的位置 → 保存成修正记录，网页每次显示都套上；
同时记进知识库学习素材（哪类件、错在哪、怎么改的），知识员定时整理成经验，下次装配员自动参考。"""
import os, uuid, json
from . import kb
from .util import WEBD, dpath, jload, jsave, now, safe_code


def _f(code):
    return dpath('fixes', safe_code(code) + '.json')


def listing(code):
    return jload(_f(code), []) or []


def describe(m, center=None):
    """把 4x4 矩阵（列主序，three.js）翻成人话：移动多少、转了多少、有没有镜像"""
    import math
    e = m; tx, ty, tz = e[12], e[13], e[14]
    r = [[e[0], e[4], e[8]], [e[1], e[5], e[9]], [e[2], e[6], e[10]]]
    det = r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1]) - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0]) + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
    parts = []
    mv = ['%s%+.1f' % (a, v) for a, v in zip('XYZ', (tx, ty, tz)) if abs(v) > 0.05]
    if mv:
        parts.append('平移 ' + ' '.join(mv) + ' mm')
    tr = r[0][0] + r[1][1] + r[2][2]
    if det < 0:
        parts.append('镜像翻转')
    else:
        ang = math.degrees(math.acos(max(-1, min(1, (tr - 1) / 2))))
        if ang > 0.5:
            parts.append('旋转 %.0f°' % ang)
    return '，'.join(parts) or '无变化'


def add(code, rec, user=''):
    lst = listing(code)
    rec = {'id': uuid.uuid4().hex[:10], 'code': code, 'target': rec['target'], 'occ': rec.get('occ', ''), 'view': rec.get('view', ''), 'frame': rec.get('frame', 'inst'), 'M': [float(x) for x in rec['M']][:16],
           'name': rec.get('name', ''), 'no': rec.get('no', ''), 'note': rec.get('note', ''), 'n': rec.get('n', 0), 'by': user, 'ts': now()}
    rec['desc'] = describe(rec['M'])
    lst.append(rec); jsave(_f(code), lst)
    kb.learn('fix', {'code': code, 'part': rec['target'], 'name': rec['name'], 'no': rec['no'], 'change': rec['desc'], 'note': rec['note'], 'by': user,
                     'view': rec['view']})
    return rec


def remove(code, fid):
    lst = [x for x in listing(code) if x['id'] != fid]; jsave(_f(code), lst)
    return {'ok': True}
