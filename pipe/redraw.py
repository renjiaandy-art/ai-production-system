"""AI生产系统 · 局部重出图：工程师挑出问题后只重画相关零件，不整套重新导入
用法: python3 redraw.py <项目代号|all> <件号路径,件号路径...|*> [--asm]     例: python3 redraw.py all 1.12
步骤: sx_dxf(只画这些件) → 核对清单 → [--asm: 三维 + 部件/焊接图] → 生产图纸上传 MES → 网站文件更新 → 一键导出 zip
部件/焊接图(asm_draw)、工艺路线、BOM 有改动时仍用 sx_import.py 整套导入"""
import os, sys, glob, json, time, shutil, subprocess, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); PY = sys.executable
HM = RKM + '/projects/histmatch.json'; LIB = os.environ.get('SX_LIB', os.path.expanduser('~/mnt/sanxin/图纸库/00 西门子/2026'))


def upload(R, code, since):
    cfg = json.load(open(RKM + '/loader.json')); B = 'http://127.0.0.1:8789'; H = {'Authorization': 'Bearer ' + cfg['node_token']}
    n = 0
    for f in glob.glob('%s/out/prod/%s/*' % (R, code)):
        if os.path.getmtime(f) < since: continue
        q = urllib.parse.urlencode({'key': 'prod/%s/%s' % (code, os.path.basename(f)), 'kind': 'drawing', 'name': os.path.basename(f)})
        req = urllib.request.Request(B + '/api/node/put?' + q, data=open(f, 'rb').read(), method='PUT', headers=dict(H, **{'content-type': 'application/octet-stream'}))
        urllib.request.urlopen(req, timeout=300).read(); n += 1
    return n


def run(code, paths):
    R = '%s/projects/%s' % (RKM, code); t0 = time.time() - 1
    env = dict(os.environ, RK_ROOT=R, MPLBACKEND='Agg', SX_ONLY=','.join(paths))
    r = subprocess.run([PY, '-W', 'ignore', 'sx_dxf.py', code, HM, LIB], cwd=HERE, env=env, capture_output=True, text=True)
    print((r.stdout + r.stderr).strip()[-400:])
    if r.returncode: raise SystemExit('sx_dxf 失败 %s' % code)
    steps = [['gen_issues.py', code]]
    if ASM:
        stps = glob.glob(R + '/src/*.stp') + glob.glob(R + '/src/*.STEP') + glob.glob(R + '/src/*.step')
        steps += [['-W', 'ignore', 'sx_mesh.py', code, stps[0]] if stps else ['-W', 'ignore', 'asm3d.py', code], ['-W', 'ignore', 'asm_draw.py', code]]
    for a in steps:
        r = subprocess.run([PY] + a, cwd=HERE, env=env, capture_output=True, text=True)
        print('$', ' '.join(a[-2:]), 'rc', r.returncode, (r.stdout + r.stderr).strip()[-200:])
    src, dst = '%s/mes/web/d/%s' % (R, code), '%s/web/d/%s' % (RKM, code)
    if ASM: subprocess.run([PY, 'premesh.py', src], cwd=HERE, check=True)
    for f in glob.glob(src + '/*'):                                   # 网站文件：只复制有变化的
        if os.path.isfile(f) and os.path.getmtime(f) >= t0: shutil.copy(f, dst)
    changed = [os.path.basename(f) for f in glob.glob('%s/out/prod/%s/*' % (R, code)) if os.path.getmtime(f) >= t0]
    print(code, '重画', len(changed), '个文件', changed[:8])
    print(code, '上传 MES', upload(R, code, t0))
    subprocess.run([PY, 'export_all.py', code, '--install'], cwd=HERE, env=env, check=True)


ASM = '--asm' in sys.argv
if __name__ == '__main__':
    sys.argv = [a for a in sys.argv if a != '--asm']
    code, paths = sys.argv[1], [p for p in sys.argv[2].split(',') if p and p != '*']   # '*' = 全部零件图
    codes = [os.path.basename(d) for d in sorted(glob.glob(RKM + '/projects/L1D*')) if os.path.exists(d + '/work')] if code == 'all' else [code]
    for c in codes:
        try: run(c, paths)
        except SystemExit as e: print(e)
