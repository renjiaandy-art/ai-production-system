"""荣凯 · 新建项目一键导入（本机离线运行，由 cad_srv.py 的 /svc/proj/* 调用）
流程：解压 → 认资料(BOM/原图DWG/人工拆图) → BOM 解析 → 清单+工艺 → DWG 转 DXF → 原图 PDF → v3 拆图识别(三维+生产图+工艺) → 生成系统数据 → 导入系统
每个项目一个工作目录 ~/AI生产系统/jobs/<job>/，日志 run.log，进度 status.json。"""
import os, sys, json, time, threading, subprocess, zipfile, glob, re, shutil, uuid, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser('~'); RKM = HOME + '/AI生产系统'
JOBS = RKM + '/jobs'; WEB = RKM + '/web'
ODA = HOME + '/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter'
PY = sys.executable
STEPS = ['解压', '认资料', 'BOM 解析', '零件清单', 'DWG 转换', '原图 PDF', '拆图识别', '生产图纸', '系统数据', '导入系统']
_run = {}

def jdir(job): return '%s/%s' % (JOBS, re.sub(r'[^A-Za-z0-9_-]', '', job))
def st_load(job):
    f = jdir(job) + '/status.json'
    return json.load(open(f)) if os.path.exists(f) else None
def st_save(job, **kw):
    s = st_load(job) or {}; s.update(kw); s['ts'] = int(time.time()); s['job'] = job
    json.dump(s, open(jdir(job) + '/status.json', 'w'), ensure_ascii=False)
    return s
def log(job, msg):
    with open(jdir(job) + '/run.log', 'a') as f: f.write(time.strftime('%H:%M:%S ') + msg + '\n')

def handle(sub, g, body):
    if sub == 'list':
        out = []
        for d in sorted(glob.glob(JOBS + '/*/status.json'), key=os.path.getmtime, reverse=True)[:30]: out.append(json.load(open(d)))
        return {'jobs': out}, 200
    if sub == 'new':
        code = re.sub(r'[^A-Za-z0-9_-]', '', g('code'))[:20]; name = g('name')[:80]
        if not code: return {'error': '项目代号只能用字母数字，如 CAB420'}, 400
        if os.path.isdir('%s/d/%s' % (WEB, code)) and g('replace') != '1': return {'error': '已经有项目 %s 了（要覆盖请勾选"覆盖已有项目"）' % code}, 400
        job = time.strftime('%m%d%H%M%S') + '_' + code; os.makedirs(jdir(job) + '/src', exist_ok=True)
        st_save(job, code=code, name=name or code, state='uploading', step=0, steps=STEPS, files=0, msg='等待上传文件')
        return {'job': job}, 200
    job = g('job'); d = jdir(job)
    if not job or not os.path.isdir(d): return {'error': '没有这个任务'}, 404
    if sub == 'upload':
        rel = g('path').replace('\\', '/').lstrip('/'); rel = '/'.join(p for p in rel.split('/') if p not in ('', '.', '..'))
        if not rel: return {'error': '缺文件名'}, 400
        f = d + '/src/' + rel; os.makedirs(os.path.dirname(f), exist_ok=True); open(f, 'wb').write(body)
        s = st_load(job); st_save(job, files=(s.get('files') or 0) + 1, msg='已上传 %d 个文件' % ((s.get('files') or 0) + 1))
        return {'ok': True}, 200
    if sub == 'start':
        if job in _run and _run[job].is_alive(): return {'error': '已经在跑了'}, 400
        t = threading.Thread(target=run, args=(job,), daemon=True); _run[job] = t; t.start()
        return {'ok': True}, 200
    if sub == 'status':
        s = st_load(job) or {}
        try: s['log'] = open(d + '/run.log').read()[-4000:]
        except Exception: s['log'] = ''
        return s, 200
    return {'error': 'no'}, 404

def sh(job, args, env=None, cwd=None, timeout=7200):
    e = dict(os.environ); e.update(env or {})
    r = subprocess.run(args, cwd=cwd or HERE, env=e, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or '')[-1500:] + (r.stderr or '')[-1500:]
    log(job, '$ ' + ' '.join(os.path.basename(a) if i == 0 else a for i, a in enumerate(args))[:300] + '\n' + out.strip()[-1200:])
    if r.returncode != 0: raise RuntimeError('%s 失败：%s' % (os.path.basename(args[1] if len(args) > 1 else args[0]), (r.stderr or r.stdout or '')[-300:]))
    return r.stdout

def unzip_all(src):
    n = 0
    for z in glob.glob(src + '/**/*.zip', recursive=True):
        dst = z[:-4]
        with zipfile.ZipFile(z) as zf:
            for info in zf.infolist():
                name = info.filename
                if not info.flag_bits & 0x800:
                    try: name = name.encode('cp437').decode('gbk')
                    except Exception: pass
                out = os.path.join(dst, name)
                if info.is_dir(): os.makedirs(out, exist_ok=True); continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with zf.open(info) as a, open(out, 'wb') as b: shutil.copyfileobj(a, b)
                n += 1
        os.remove(z)
    return n

def find_bom(src):
    import xlrd
    cands = []
    for f in glob.glob(src + '/**/*.xls', recursive=True) + glob.glob(src + '/**/*.xlsx', recursive=True):
        try:
            if f.endswith('.xls'):
                b = xlrd.open_workbook(f); s = b.sheet_by_index(0)
                for r in range(min(15, s.nrows)):
                    row = [str(c.value).strip() for c in s.row(r)]
                    if '层次' in row and '物料代码' in row: cands.append((f, r)); break
        except Exception: continue
    return cands

def run(job):
    d = jdir(job); s = st_load(job); code, name = s['code'], s['name']; src = d + '/src'
    env = {'RK_ROOT': d, 'MPLBACKEND': 'Agg'}
    for sub in ('work', 'out/p3d/' + code, 'out/drawing/' + code, 'out/prod/' + code, 'mes/web/d/' + code, 'issues', 'asm', 'odxf/' + code, 'v3'):
        os.makedirs('%s/%s' % (d, sub), exist_ok=True)
    if not os.path.exists(d + '/issues/seed.json'): json.dump({}, open(d + '/issues/seed.json', 'w'))
    step = lambda i, msg: st_save(job, state='running', step=i, msg=msg)
    try:
        step(0, '解压压缩包'); n = unzip_all(src); log(job, '解压 %d 个文件' % n)
        step(1, '识别资料')
        boms = find_bom(src); dwgs = glob.glob(src + '/**/*.dwg', recursive=True) + glob.glob(src + '/**/*.DWG', recursive=True)
        dxfs = [f for f in glob.glob(src + '/**/*.dxf', recursive=True) + glob.glob(src + '/**/*.DXF', recursive=True) if '激光' not in f]
        gyt = [f for f in dxfs if re.search(r'工艺|拆图', f) or re.match(r'^\d-\d{5}(件\d|-\d+(、\d+)*号|-\d+(\.\d+)?MM)', os.path.basename(f), re.I)]
        found = {'BOM': len(boms), '原图 DWG': len(dwgs), '人工拆图 DXF': len(gyt)}
        st_save(job, found=found); log(job, '资料：%s' % found)
        if not boms: raise RuntimeError('没找到客户 BOM 表（要有「层次」「物料代码」两列的 xls）')
        step(2, 'BOM 解析')
        bf, hdr = boms[0]
        code_py = "import sys,json,os; sys.path.insert(0,%r); import bom; bom.X=%r; bom.SRC={%r:(%r,%r)}; pname,root=bom.read(%r); json.dump({'project':%r,'name':pname,'root':root},open(%r,'w'),ensure_ascii=False,indent=0); print(root['code'],len(root['kids']))" % (
            HERE, os.path.dirname(bf), code, name, os.path.basename(bf), code, code, '%s/work/%s.json' % (d, code))
        sh(job, [PY, '-c', code_py], env)
        step(3, '零件清单 + 初排工艺'); sh(job, [PY, 'to_mes.py', code], env)
        step(4, 'DWG 转 DXF（%d 张）' % len(dwgs))
        if dwgs:
            tmp = d + '/dwgin'; os.makedirs(tmp, exist_ok=True)
            for f in dwgs: shutil.copy(f, tmp)
            if os.path.exists(ODA): sh(job, [ODA, tmp, d + '/odxf/' + code, 'ACAD2018', 'DXF', '0', '1', '*.dwg'], timeout=7200)
            else: log(job, '没装 ODA 转换器，跳过 DWG 转换')
        step(5, '原图出 PDF')
        sh(job, [PY, 'render_dxf.py', d + '/odxf/' + code, d + '/out/drawing/' + code], env)
        step(6, '拆图识别（三维 + 生产图 + 工艺）')
        sh(job, [PY, 'gen_book.py', code], env)
        book = '%s/mes/web/d/%s/book.json' % (d, code); v3 = d + '/v3'
        groot = os.path.commonpath(gyt) if len(gyt) > 1 else (os.path.dirname(gyt[0]) if gyt else '')
        if gyt:
            sh(job, [PY, 'run.py', code, book, groot, v3], env)
            step(7, '出生产图纸'); sh(job, [PY, 'mkdraw.py', v3, book], env)
        sh(job, [PY, 'drawtext.py', d + '/odxf/' + code, d + '/work/drawtext.json'], env)
        if gyt:
            sh(job, [PY, 'routes.py', code, book, d + '/work/drawtext.json', v3 + '/pd'], env)
            sh(job, [PY, 'publish.py', code, v3], env)
        step(8, '生成系统数据')
        sh(job, [PY, 'gen_book.py', code], env); sh(job, [PY, 'gen_issues.py', code], env); sh(job, [PY, 'gen_bomxls.py', code], env)
        try: sh(job, [PY, 'dwbox.py', code], env)
        except Exception as e: log(job, 'dwbox 跳过：%s' % e)
        step(9, '导入系统'); install(job, code, name)
        st_save(job, state='done', step=len(STEPS), msg='完成：项目 %s 已经导入，可以在项目下拉里切换' % code)
    except Exception as e:
        log(job, '出错：%s' % e); st_save(job, state='error', msg=str(e)[:300])

def install(job, code, name):
    d = jdir(job); dst = '%s/d/%s' % (WEB, code)
    if os.path.isdir(dst): shutil.move(dst, '%s/backup/d_%s_%d' % (RKM, code, int(time.time())))
    shutil.copytree('%s/mes/web/d/%s' % (d, code), dst)
    ix = json.load(open(WEB + '/d/index.json')); ix = [p for p in ix if p['code'] != code]
    ix.append({'code': code, 'name': name, 'short': name.split(' ', 1)[-1] if ' ' in name else name}); json.dump(ix, open(WEB + '/d/index.json', 'w'), ensure_ascii=False)
    cfg = json.load(open(RKM + '/loader.json')); B = 'http://127.0.0.1:8789'; H = {'Authorization': 'Bearer ' + cfg['node_token']}
    pf = '%s/work/%s_payloads.json' % (d, code)
    for p in json.load(open(pf)):
        p['parts'] = [r for r in p['parts'] if r.get('route') and not r.get('excluded')]
        for r in p['parts']: r.pop('route_why', None); r.pop('excluded', None)
        req = urllib.request.Request(B + '/api/node/import', data=json.dumps(p, ensure_ascii=False).encode(), method='POST', headers=dict(H, **{'content-type': 'application/json'}))
        log(job, '导入 %s %s' % (p['assembly']['code'], urllib.request.urlopen(req, timeout=300).read()[:120]))
    n = 0
    for kind, folder, key in (('drawing', 'out/drawing/' + code, 'drawing/%s/' % code), ('drawing', 'out/prod/' + code, 'prod/%s/' % code)):
        for f in glob.glob('%s/%s/*' % (d, folder)):
            if not f.endswith(('.pdf', '.dxf')): continue
            q = urllib.parse.urlencode({'key': key + os.path.basename(f), 'kind': kind, 'name': os.path.basename(f)})
            req = urllib.request.Request(B + '/api/node/put?' + q, data=open(f, 'rb').read(), method='PUT', headers=dict(H, **{'content-type': 'application/octet-stream'}))
            urllib.request.urlopen(req, timeout=120).read(); n += 1
    log(job, '上传图纸文件 %d 个' % n)
