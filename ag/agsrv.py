"""AG 生产系统 · agent 服务（本机 127.0.0.1:8792，网页通过 /api/ag/* 转过来，权限在 _worker.js 里先查）
启动：cadenv/bin/python3 ag/agsrv.py   （start.sh 自动拉起）"""
import os, sys, json, time, threading, urllib.parse, http.server, uuid, shutil, glob, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import issuetalk, config, roster, kb, jobs, chat, quote, people, stdlib, projects, fixes, review, workflow, asmcheck
from core.util import DATA, dpath, jload, jsave, now, safe_code, safe_path, log

PORT = int(os.environ.get('AG_PORT', '8792'))
QUP = os.path.join(DATA, 'qupload')


def body_json(h):
    n = int(h.headers.get('content-length') or 0)
    raw = h.rfile.read(n) if n else b''
    h._raw = raw
    try:
        return json.loads(raw.decode('utf-8')) if raw else {}
    except Exception:
        return {}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def user(self):
        try:
            return json.loads(urllib.parse.unquote(self.headers.get('x-ag-user') or '{}'))
        except Exception:
            return {}

    def J(self, o, code=200):
        b = json.dumps(o, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('content-type', 'application/json; charset=utf-8'); self.send_header('content-length', str(len(b)))
        self.send_header('cache-control', 'no-store'); self.end_headers(); self.wfile.write(b)

    def F(self, data, ctype, name=None):
        self.send_response(200); self.send_header('content-type', ctype); self.send_header('content-length', str(len(data)))
        if name:
            self.send_header('content-disposition', "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
        self.end_headers(); self.wfile.write(data)

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def route(self, M):
        u = urllib.parse.urlparse(self.path); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}; p = u.path.rstrip('/') or '/'
        try:
            b = body_json(self) if M == 'POST' and not p.startswith(('/issue/voice', '/lib/upload', '/people/xlsx', '/people/image', '/qupload/put', '/quote/template')) else {}
            r = self.dispatch(M, p, q, b)
            if r is not None:
                self.J(r)
        except Exception as e:
            log('接口出错 %s %s\n%s' % (p, e, traceback.format_exc()[-800:]))
            self.J({'error': str(e)[:300]}, 500)

    def raw(self):
        n = int(self.headers.get('content-length') or 0)
        return self.rfile.read(n) if n else b''

    def dispatch(self, M, p, q, b):
        U = self.user(); un = U.get('name') or U.get('username') or ''
        if p == '/ping':
            return {'ok': True, 'ts': now()}
        # ---------- 问题清单的回复窗口（谁能调用由 _worker.js 先查） ----------
        if p == '/issue/talk':
            return issuetalk.view(q.get('code'))
        if p == '/issue/say' and M == 'POST':
            return issuetalk.say(b.get('code'), b.get('id'), b.get('who'), b.get('text'), b.get('custom'), b.get('email') or '', b.get('audio') or '')
        if p == '/issue/submit' and M == 'POST':
            return issuetalk.submit(b.get('code'), b.get('id'), b.get('who'), b.get('custom'), b.get('force'), b.get('email') or '')
        if p in ('/issue/approve', '/issue/cancel') and M == 'POST':
            return issuetalk.admin(b.get('code'), b.get('id'), p[7:], b.get('who'), b.get('email') or '', bool(b.get('boss')))
        if p == '/issue/voice' and M == 'POST':
            return issuetalk.voice(q.get('code'), self.raw())
        if p == '/issue/audio':
            d = issuetalk.audio(q.get('code'), q.get('f'))
            return self.F(d, 'audio/wav') if d else {'error': '没有这段录音'}
        if p == '/issue/log':
            return issuetalk.history(q.get('code') or '')
        # ---------- 设置：API 接入 / 岗位 / 并行 / 备份 / 单价 ----------
        if p == '/config':
            c = config.load()
            return {'config': config.public(c), 'presets': config.PRESETS, 'roles': workflow.ROLES, 'pipeline': workflow.PIPELINE,
                    'perms': people.PERMS, 'tpl': people.TPL, 'role_names': people.ROLE_NAME}
        if p == '/providers' and M == 'POST':
            c = config.load(); lst = c['providers']
            pid = b.get('id') or (b.get('preset') or 'p') + '_' + uuid.uuid4().hex[:5]
            pv = next((x for x in lst if x['id'] == pid), None)
            if not pv:
                pre = next((x for x in config.PRESETS if x['id'] == b.get('preset')), {})
                pv = {'id': pid, 'preset': b.get('preset', 'custom'), 'name': b.get('name') or pre.get('name', '自定义'), 'base_url': pre.get('base_url', ''),
                      'protocol': pre.get('protocol', 'openai'), 'enabled': True, 'models': [], 'added': now()}
                lst.append(pv)
            for k in ('name', 'base_url', 'protocol'):
                if b.get(k):
                    pv[k] = b[k].strip()
            if 'enabled' in b:
                pv['enabled'] = bool(b['enabled'])
            if b.get('key'):
                pv['key'] = config.seal(b['key'].strip())
            if not pv.get('base_url'):
                return {'error': '请填接口地址（Base URL）'}
            config.save(c)
            if b.get('key') or b.get('check'):
                jd = jobs.start('probe', '检测模型：' + pv['name'], ['拉模型清单', '实测能力', '自动分工'], lambda j: _probe(j, pid), '', un)
                return {'ok': True, 'id': pid, 'job': jd['id']}
            return {'ok': True, 'id': pid}
        if p == '/providers/del' and M == 'POST':
            c = config.load(); c['providers'] = [x for x in c['providers'] if x['id'] != b.get('id')]; config.save(c); return {'ok': True}
        if p == '/providers/check' and M == 'POST':
            jd = jobs.start('probe', '检测全部模型', ['拉模型清单', '实测能力', '自动分工'], lambda j: _probe(j, b.get('id')), '', un)
            return {'job': jd['id']}
        if p == '/assign':
            a = roster.assign(); return {'assign': a, 'plan': roster.plan_text(a), 'workers': jobs.workers()}
        if p == '/role_override' and M == 'POST':
            c = config.load(); ro = c.setdefault('role_override', {})
            if b.get('key'):
                ro[b['role']] = b['key']
            else:
                ro.pop(b.get('role'), None)
            config.save(c); return {'ok': True}
        if p == '/budget' and M == 'POST':
            c = config.load(); bd = dict(c['budget']); k = 'usd_month' if 'usd_month' in b else 'usd_day'
            v = float(b.get(k) or 0)
            if not 0 <= v <= 1000:
                return {'error': '上限填 0 到 1000 之间，0 表示不限'}
            bd[k] = v; c['budget'] = bd; config.save(c); return {'ok': True}
        if p == '/parallel' and M == 'POST':
            c = config.load(); c['parallel'] = {'enabled': bool(b.get('enabled')), 'max': int(b.get('max') or 0)}; config.save(c)
            return {'ok': True, 'workers': jobs.workers()}
        if p == '/backup/config' and M == 'POST':
            c = config.load(); bk = c['backup']
            for k in ('webdav_url', 'user', 'dir'):
                if k in b:
                    bk[k] = str(b[k]).strip()
            if 'auto' in b:
                bk['auto'] = bool(b['auto'])
            if b.get('password'):
                bk['password'] = config.seal(b['password'])
            config.save(c); return {'ok': True}
        if p == '/backup/run' and M == 'POST':
            jd = jobs.start('backup', '知识库备份', ['打包上传'], lambda j: kb.backup(), '', un); return {'job': jd['id']}
        if p == '/prices' and M == 'POST':
            c = config.load(); pr = c['prices']
            for k, v in b.items():
                if isinstance(v, dict) and isinstance(pr.get(k), dict):
                    pr[k].update({kk: float(vv) for kk, vv in v.items()})
                elif k in pr:
                    pr[k] = float(v)
            config.save(c); return {'ok': True, 'prices': pr}
        if p == '/usage':
            d = jload(dpath('usage.json'), {}) or {}; agg = {}
            for k, v in d.items():
                day, role, model = k.split('|', 2)
                a = agg.setdefault(day, {'calls': 0, 'in': 0, 'out': 0}); a['calls'] += v['calls']; a['in'] += v['in']; a['out'] += v['out']
                a['usd'] = round(a.get('usd', 0) + roster.cost(model, v['in'], v['out']), 4)
            return {'days': sorted(agg.items())[-30:], 'detail': d, 'today_usd': round(roster.spent(), 3), 'cap': config.load()['budget']['usd_day'],
                    'month_usd': round(roster.spent(time.strftime('%Y-%m')), 2), 'month_cap': config.load()['budget'].get('usd_month') or 0}
        # ---------- 任务 / 进度 ----------
        if p == '/jobs':
            return {'jobs': jobs.listing(active=q.get('active') == '1')}
        if p == '/job':
            return {'job': jobs.get(q.get('id', ''))}
        if p == '/file':
            f = dpath('out', os.path.basename(q.get('name', '')))
            if not os.path.exists(f):
                return {'error': '文件不存在'}
            return self.F(open(f, 'rb').read(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', os.path.basename(f))
        # ---------- 对话 ----------
        if p == '/chat' and M == 'POST':
            return chat.chat(b.get('history') or [], un, b.get('code', ''))
        # ---------- 报价 ----------
        if p == '/quote' and M == 'POST':
            code = safe_code(b.get('code')); sets = max(1, int(b.get('sets') or 1)); tpl = _tpl() if b.get('template') else None
            jd = jobs.start('quote', '报价 %s ×%d套' % (code, sets), ['计算报价'], lambda j: quote.quote_project(code, sets, tpl), code, un)
            return {'job': jd['id']}
        if p == '/quote/template' and M == 'POST':
            data = self.raw()
            if len(data) < 100:
                return {'error': '文件是空的'}
            open(dpath('quote_template.xlsx'), 'wb').write(data); return {'ok': True}
        if p == '/quote/template':
            return {'has': os.path.exists(dpath('quote_template.xlsx'))}
        if p == '/qupload/new' and M == 'POST':
            qid = time.strftime('%m%d%H%M%S') + uuid.uuid4().hex[:4]; os.makedirs(os.path.join(QUP, qid, 'src'), exist_ok=True); return {'id': qid}
        if p == '/qupload/put' and M == 'POST':
            d = os.path.join(QUP, os.path.basename(q.get('id', '')), 'src')
            rel = '/'.join(x for x in q.get('path', 'f').replace('\\', '/').split('/') if x not in ('', '.', '..'))
            f = os.path.join(d, rel); os.makedirs(os.path.dirname(f), exist_ok=True); open(f, 'wb').write(self.raw()); return {'ok': True}
        if p == '/qupload/start' and M == 'POST':
            qid = os.path.basename(b.get('id', '')); code = safe_code(b.get('code')) or 'Q' + qid[-4:]; sets = max(1, int(b.get('sets') or 1))
            tpl = _tpl() if b.get('template') else None; src = os.path.join(QUP, qid, 'src')
            jd = jobs.start('quote', '只报价 %s ×%d套' % (code, sets), ['解压', '找 BOM', 'BOM 解析', '计算报价'], lambda j: quote.quote_files(j, src, code, sets, tpl), code, un)
            return {'job': jd['id']}
        # ---------- 项目 ----------
        if p == '/projects':
            return {'projects': projects.listing()}
        if p == '/projects/sets' and M == 'POST':
            return {'sets': projects.set_sets(safe_code(b.get('code')), b.get('sets') or 1)}
        if p == '/projects/delete' and M == 'POST':
            return projects.delete(b.get('code'), un)
        if p == '/prov':
            return {'prov': projects.prov(safe_code(q.get('code')))}
        # ---------- 三维人工微调 ----------
        if p == '/fixes':
            if M == 'POST':
                return {'fix': fixes.add(safe_code(b.get('code')), b, un)}
            return {'fixes': fixes.listing(safe_code(q.get('code')))}
        if p == '/fixes/del' and M == 'POST':
            return fixes.remove(safe_code(b.get('code')), b.get('id'))
        # ---------- 标准件库 ----------
        if p == '/lib':
            ix = stdlib.load(); k = q.get('kind'); s = (q.get('q') or '').lower()
            return {'items': [e for e in ix if (not k or e['kind'] == k) and (not s or s in (e['name'] + e.get('spec', '') + e['id']).lower())]}
        if p == '/lib/file':
            d = os.path.join(stdlib.LIB, os.path.basename(q.get('id', ''))); f = os.path.join(d, os.path.basename(q.get('f', 'mesh.stl')))
            if not os.path.exists(f):
                return {'error': '没有文件'}
            return self.F(open(f, 'rb').read(), 'application/octet-stream', os.path.basename(q.get('id', '')) + '_' + os.path.basename(f))
        if p == '/lib/upload' and M == 'POST':
            return {'item': stdlib.put_file(q.get('id', ''), self.raw(), q.get('fmt', 'step'), q.get('name', ''), q.get('spec', ''), q.get('kind', 'std'), un)}
        if p == '/lib/scan' and M == 'POST':
            code = safe_code(b.get('code'))
            jd = jobs.start('lib', '标准件入库 %s' % code, ['扫描 BOM'], lambda j: stdlib.scan_book(code, j), code, un); return {'job': jd['id']}
        if p == '/lib/import_dir' and M == 'POST':
            jd = jobs.start('lib', '网盘模型入库', ['导入'], lambda j: stdlib.import_dir(b.get('path', ''), b.get('kind', 'std')), '', un); return {'job': jd['id']}
        if p == '/lib/del' and M == 'POST':
            stdlib.remove(b.get('id', '')); return {'ok': True}
        # ---------- 知识库 ----------
        if p == '/kb/docs':
            return {'docs': kb.docs(), 'pending': len(kb.pending_learn())}
        if p == '/kb/doc':
            if M == 'POST':
                kb.write(b.get('name', ''), b.get('text', '')); return {'ok': True}
            return {'name': q.get('name'), 'text': kb.read(q.get('name', ''))}
        if p == '/kb/search':
            return {'hits': kb.search(q.get('q', ''), k=8)}
        if p == '/kb/learn':
            return {'items': kb.pending_learn()[-100:]}
        if p == '/kb/curate' and M == 'POST':
            def fn(j):
                j.step(0, '知识员整理经验'); m = kb.curate(); j.step(1, '备份到网盘'); return m + '；' + kb.backup()
            jd = jobs.start('kb', '知识库整理+备份', ['整理经验', '备份'], fn, '', un); return {'job': jd['id']}
        # ---------- 人员花名册 ----------
        if p == '/people/xlsx' and M == 'POST':
            return {'rows': people.parse_xlsx(self.raw()), 'by': 'Excel'}
        if p == '/people/image' and M == 'POST':
            rows, by = people.parse_image(self.raw()); return {'rows': rows, 'by': by}
        if p == '/people/auto' and M == 'POST':
            role, trades, perms = people.auto_role(b.get('title'), b.get('dept')); return {'role': role, 'trades': trades, 'perms': perms}
        # ---------- AI 审查 ----------
        if p == '/review':
            if M == 'POST':
                code = safe_code(b.get('code'))
                jd = jobs.start('review', 'AI 审查问题 %s' % code, ['质检员审查'], lambda j: review.run(code, j), code, un); return {'job': jd['id']}
            return {'items': review.results(q.get('code', ''))}
        # ---------- AG 装配核对（干涉 → 候选挪法 → 装配员模型挑 → AG 修正）----------
        if p == '/asmcheck':
            if M == 'POST':
                code = safe_code(b.get('code'))
                jd = jobs.start('asmcheck', 'AG 装配核对 %s' % code, ['脚本求交找干涉', '装配员挑挪法', '写 AG 修正'], lambda j: asmcheck.run(code, j, only_batches=b.get('only') or None, reuse=b.get('reuse', True)), code, un); return {'job': jd['id']}
            return asmcheck.results(q.get('code', ''))
        return {'error': '没有这个接口 ' + p}


def _tpl():
    f = dpath('quote_template.xlsx')
    return open(f, 'rb').read() if os.path.exists(f) else None


def _probe(j, pid):
    j.step(0, '拉模型清单'); provs = roster.discover(pid, deep=False)
    n = sum(len(p.get('models', [])) for p in provs if not pid or p['id'] == pid)
    j.step(1, '实测能力（%d 个模型，先测最有希望的）' % n); roster.discover(pid, deep=True)
    j.step(2, '自动分工'); plan = roster.plan_text()
    errs = [p['name'] + '：' + p['list_err'] for p in config.load()['providers'] if p.get('list_err')]
    return {'msg': ('；'.join(errs) + '；' if errs else '') + '发现 %d 个模型，已自动分好岗位' % n, 'plan': plan}


def daily():
    """每天：经验多了自动整理、自动备份到网盘"""
    while True:
        try:
            c = config.load(); bk = c['backup']
            if len(kb.pending_learn()) >= 20:
                kb.curate()
            if bk.get('auto', True) and now() - (bk.get('last') or 0) > 86400:
                kb.backup()
        except Exception as e:
            log('定时任务出错 %s' % e)
        time.sleep(3600)


if __name__ == '__main__':
    threading.Thread(target=daily, daemon=True).start()
    log('AG agent 服务启动 :%d' % PORT)
    issuetalk.start()
    http.server.ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()
