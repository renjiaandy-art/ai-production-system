"""任务队列 + 进度：AG 自己的任务（报价、知识整理、备份、模型检测、AI 审查…）+ 新建项目导入任务（rkpipe）统一显示进度条。
并行开关：开启后同一个任务里能并行的小活（比如逐个零件复核）按模型数自动开多个 agent 同时干。"""
import os, glob, threading, time, uuid, traceback, concurrent.futures as cf
from . import config
from .util import RKM, dpath, jload, jsave, log, now

JD = dpath('jobs', 'x'); JD = os.path.dirname(JD)
_live = {}
_lock = threading.Lock()


class Job:
    def __init__(self, kind, title, steps, code='', by=''):
        self.id = time.strftime('%m%d%H%M%S') + '_' + uuid.uuid4().hex[:4]
        self.d = {'id': self.id, 'kind': kind, 'title': title, 'code': code, 'by': by, 'steps': steps, 'step': 0, 'state': 'queued',
                  'pct': 0, 'msg': '排队中', 'created': now(), 'updated': now(), 'result': None, 'log': []}
        self.save()

    def save(self):
        self.d['updated'] = now(); jsave(os.path.join(JD, self.id + '.json'), self.d)

    def step(self, i, msg='', pct=None):
        self.d.update(step=i, msg=msg or self.d['steps'][min(i, len(self.d['steps']) - 1)], state='running')
        self.d['pct'] = pct if pct is not None else int(100 * i / max(1, len(self.d['steps'])))
        self.save()

    def sub(self, done, total, msg=''):
        """当前步骤内的细进度（如 37/120 个零件）"""
        n = len(self.d['steps']); i = self.d['step']
        self.d['pct'] = int(100 * (i + done / max(1, total)) / max(1, n)); self.d['msg'] = msg or '%d/%d' % (done, total); self.save()

    def logl(self, s):
        self.d['log'].append(time.strftime('%H:%M:%S ') + s); self.d['log'] = self.d['log'][-200:]; self.save()


def start(kind, title, steps, fn, code='', by=''):
    j = Job(kind, title, steps, code, by)

    def run():
        try:
            j.d['state'] = 'running'; j.save()
            res = fn(j)
            j.d.update(state='done', pct=100, step=len(steps), result=res, msg=(res.get('msg') if isinstance(res, dict) else str(res or '完成'))[:300])
        except Exception as e:
            j.d.update(state='error', msg=str(e)[:300]); j.logl(traceback.format_exc()[-1500:]); log('任务出错 %s %s' % (j.id, e))
        j.save()
        with _lock:
            _live.pop(j.id, None)
    t = threading.Thread(target=run, daemon=True)
    with _lock:
        _live[j.id] = t
    t.start()
    return j.d


def workers():
    """并行度：关=1；开=按可用模型和平台数自动定（最多 8）"""
    c = config.load(); par = c.get('parallel') or {}
    if not par.get('enabled'):
        return 1
    if par.get('max'):
        return max(1, min(16, int(par['max'])))
    from . import roster
    n = len(roster.usable(c)); provs = len([p for p in c['providers'] if p.get('enabled', True)])
    return max(2, min(8, provs * 3, n))


def pmap(fn, items, job=None, label='项'):
    """按并行开关跑一批小活，顺带更新进度"""
    n = workers(); out = [None] * len(items); done = [0]

    def one(i):
        out[i] = fn(items[i]); done[0] += 1
        if job:
            job.sub(done[0], len(items), '%s %d/%d（%d 个 agent 并行）' % (label, done[0], len(items), n))
    if n <= 1:
        for i in range(len(items)):
            one(i)
    else:
        with cf.ThreadPoolExecutor(n) as ex:
            list(ex.map(one, range(len(items))))
    return out


def pipe_jobs():
    """新建项目导入任务（rkpipe 的 status.json）"""
    out = []
    for f in sorted(glob.glob(RKM + '/jobs/*/status.json'), key=os.path.getmtime, reverse=True)[:20]:
        s = jload(f, {}) or {}
        steps = s.get('steps') or []; st = s.get('state')
        pct = 100 if st == 'done' else int(100 * (s.get('step') or 0) / max(1, len(steps)))
        out.append({'id': 'pipe:' + s.get('job', ''), 'kind': 'import', 'title': '导入项目 ' + (s.get('code') or ''), 'code': s.get('code', ''),
                    'state': {'uploading': 'queued'}.get(st, st or 'queued'), 'pct': pct, 'msg': s.get('msg', ''), 'steps': steps, 'step': s.get('step', 0),
                    'created': int(os.path.getctime(f)), 'updated': s.get('ts', 0)})
    return out


def listing(active=False, limit=30):
    out = []
    for f in sorted(glob.glob(JD + '/*.json'), key=os.path.getmtime, reverse=True)[:limit]:
        d = jload(f, {}) or {}
        if d.get('state') in ('running', 'queued') and d.get('id') not in _live and now() - d.get('updated', 0) > 600:
            d['state'] = 'error'; d['msg'] = '任务中断（服务重启过）'
        d.pop('log', None); out.append(d)
    out += pipe_jobs()
    if active:
        out = [d for d in out if d.get('state') in ('running', 'queued') or now() - d.get('updated', 0) < 90]
    return sorted(out, key=lambda d: -d.get('updated', 0))[:limit]


def get(jid):
    return jload(os.path.join(JD, os.path.basename(jid) + '.json'))
