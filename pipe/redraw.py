"""AI生产系统 · 局部重出图：工程师挑出问题后只重画相关零件，不整套重新导入
用法: python3 redraw.py <项目代号|all> <件号路径,件号路径...|*> [--asm]     例: python3 redraw.py all 1.12
步骤: sx_dxf(只画这些件) → 核对清单 → [--asm: 三维 + 部件/焊接图] → 生产图纸上传 MES → 网站文件更新 → 一键导出 zip
--route：process.json 的 tap/route/op_notes 改了(工艺路线推到 MES)；BOM 结构改了仍用 sx_import.py 整套导入"""
import os, sys, glob, json, time, shutil, subprocess, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); PY = sys.executable
HM = RKM + '/projects/histmatch.json'; LIB = __import__('site_rules').library()


def upload(R, code, since):
    cfg = json.load(open(RKM + '/loader.json')); B = 'http://127.0.0.1:8789'; H = {'Authorization': 'Bearer ' + cfg['node_token']}
    from cut_output import uploadable
    with open('%s/mes/web/d/%s/book.json' % (R,code)) as stream:
        book = json.load(stream)
    n = 0
    for f in glob.glob('%s/out/prod/%s/*' % (R, code)):
        if os.path.getmtime(f) < since or not uploadable(book,f): continue
        q = urllib.parse.urlencode({'key': 'prod/%s/%s' % (code, os.path.basename(f)), 'kind': 'drawing', 'name': os.path.basename(f)})
        req = urllib.request.Request(B + '/api/node/put?' + q, data=open(f, 'rb').read(), method='PUT', headers=dict(H, **{'content-type': 'application/octet-stream'}))
        urllib.request.urlopen(req, timeout=300).read(); n += 1
    return n


def run(code, paths):
    R = '%s/projects/%s' % (RKM, code); t0 = time.time() - 1
    import site_rules
    site_rules.verify(code, R)
    for store in (R+'/mes/web/d/'+code, RKM+'/web/d/'+code):
        if os.path.isfile(store+'/cut-release.json') or (os.path.isfile(store+'/book.json') and json.load(open(store+'/book.json')).get('cutRelease')):
            raise ValueError('已下发项目请从本批下发清单换版，禁止局部重画覆盖')
    env = dict(os.environ, RK_ROOT=R, MPLBACKEND='Agg', SX_ONLY=','.join(paths))
    r = subprocess.run([PY, '-W', 'ignore', 'sx_dxf.py', code, HM, LIB], cwd=HERE, env=env, capture_output=True, text=True)
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode: raise SystemExit('sx_dxf 失败 %s' % code)
    steps = ([['sx_route.py', code]] if ROUTE else []) + [['gen_book.py', code],['gen_issues.py', code]]   # --route：工艺路线(process.json tap/route/op_notes)改了
    if ASM or ROUTE:
        stps = glob.glob(R + '/src/*.stp') + glob.glob(R + '/src/*.STEP') + glob.glob(R + '/src/*.step')
        steps += [['-W', 'ignore', 'sx_mesh.py', code, stps[0]] if stps else ['-W', 'ignore', 'asm3d.py', code], ['-W', 'ignore', 'asm_draw.py', code]]
    for a in steps:
        r = subprocess.run([PY] + a, cwd=HERE, env=env, capture_output=True, text=True)
        print('$', ' '.join(a[-2:]), 'rc', r.returncode, (r.stdout + r.stderr).strip()[-200:])
        r.check_returncode()
    src, dst = '%s/mes/web/d/%s' % (R, code), '%s/web/d/%s' % (RKM, code)
    if ROUTE:
        r = subprocess.run([PY, 'gen_bomxls.py', code], cwd=HERE, env=env, capture_output=True, text=True); print('$ gen_bomxls rc', r.returncode)
        r.check_returncode()
    site_rules.hook('finish', code, R, None if ROUTE or ASM or not paths else set(paths))
    # 先完成校验和打包，失败时不上传单张或覆盖已发布版本。
    subprocess.run([PY, 'export_all.py', code], cwd=HERE, env=env, check=True)
    from cut_output import verify_exports
    verify_exports(R, code, src, json.load(open(src+'/book.json')))
    if any(x.get('cls')=='D' for x in json.load(open(src+'/dxf_index.json'))):
        raise ValueError('仍有仅含外形的占位图，暂停上传')
    if ROUTE:
        cfg = json.load(open(RKM + '/loader.json')); B = 'http://127.0.0.1:8789'; H = {'Authorization': 'Bearer ' + cfg['node_token']}
        for p in json.load(open('%s/work/%s_payloads.json' % (R, code))):     # 工艺路线推到 MES(同整套导入的 install)
            p['parts'] = [x for x in p['parts'] if x.get('route') and not x.get('excluded')]
            for x in p['parts']: x.pop('route_why', None); x.pop('excluded', None)
            req = urllib.request.Request(B + '/api/node/import', data=json.dumps(p, ensure_ascii=False).encode(), method='POST', headers=dict(H, **{'content-type': 'application/json'}))
            print('MES 工艺路线', p['assembly']['code'], urllib.request.urlopen(req, timeout=300).read()[:80])
    if ASM or ROUTE: subprocess.run([PY, 'premesh.py', src], cwd=HERE, check=True)
    for f in glob.glob(src + '/*'):                                   # 网站文件：只复制有变化的
        if os.path.isfile(f) and os.path.getmtime(f) >= t0: shutil.copy(f, dst)
    changed = [os.path.basename(f) for f in glob.glob('%s/out/prod/%s/*' % (R, code)) if os.path.getmtime(f) >= t0]
    print(code, '重画', len(changed), '个文件', changed[:8])
    print(code, '上传 MES', upload(R, code, t0))
    r = subprocess.run([PY, '-W', 'ignore', 'drawcheck.py', code, '--quiet'], cwd=HERE, env=env, capture_output=True, text=True)   # 出图自检(不过关的图列在 check/drawcheck.json，红圈图在 check/shots)
    print(code, (r.stdout.strip().splitlines() or [''])[-1])
    sd = '%s/check/shots' % R; shutil.rmtree(sd, ignore_errors=True)
    subprocess.run([PY, '-W', 'ignore', 'checkshot.py', code, '--out=' + sd], cwd=HERE, env=dict(env, MPLBACKEND='Agg'), capture_output=True)


ASM = '--asm' in sys.argv; ROUTE = '--route' in sys.argv
if __name__ == '__main__':
    sys.argv = [a for a in sys.argv if a not in ('--asm', '--route')]
    code, paths = sys.argv[1], [p for p in sys.argv[2].split(',') if p and p != '*']   # '*' = 全部零件图
    codes = [os.path.basename(d) for d in sorted(glob.glob(RKM + '/projects/L1D*')) if os.path.exists(d + '/work')] if code == 'all' else [code]
    for c in codes:
        try: run(c, paths)
        except SystemExit as e: print(e)
