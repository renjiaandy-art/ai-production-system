"""AI生产系统 · 茵梦达(三鑫)项目一键导入（本机离线）
用法: python3 sx_import.py <项目资料目录(含 *-PL-*.xls 和图纸 PDF/TIF/STP)> [项目代号]
流程: PL BOM → BOM 树(有层级) → 车间清单+工艺 → 原图入系统 → 系统数据(book/geo/inst) → 黑湖 BOM + 下料图清单 → 导入
工作目录: ~/AI生产系统/projects/<代号>/ (RK_ROOT)，导入后在 web/d/<代号>/"""
import os, sys, re, json, glob, shutil, subprocess, urllib.request, urllib.parse, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
RKM = os.path.dirname(HERE); WEB = RKM + '/web'; PY = sys.executable
import sxbom, heihu_bom
def sh(args, env):
    r = subprocess.run(args, cwd=HERE, env=dict(os.environ, **env), capture_output=True, text=True)
    print('$', ' '.join(os.path.basename(a) for a in args[:2]), (r.stdout + r.stderr).strip()[-600:])
    if r.returncode: raise SystemExit('失败: %s' % args[1])
def main(src, code=None):
    src = os.path.abspath(src)                                       # 子步骤在 pipe/ 下跑，相对路径会找不到 STEP(OCC 直接崩)
    xls = sorted(glob.glob(src + '/*-PL-*.xls'))[0]
    code = code or re.match(r'(L1D\d+|A5E\d+)', os.path.basename(xls)).group(1)
    R = '%s/projects/%s' % (RKM, code)
    root = sxbom.read(xls, code, src, sxbom.roles_of(R), sxbom.fixes_of(R)); env = {'RK_ROOT': R, 'MPLBACKEND': 'Agg'}
    for sub in ('work', 'out/drawing/' + code, 'out/prod/' + code, 'mes/web/d/' + code, 'issues', 'asm', 'src'): os.makedirs('%s/%s' % (R, sub), exist_ok=True)
    if not os.path.exists(R + '/issues/seed.json'): json.dump({}, open(R + '/issues/seed.json', 'w'))
    name = '%s %s %s' % (code, root['zh'], re.sub(r'^\S+\s+\S+\s*', '', root['name']) if root['zh'] != root['name'] else '')
    name = '%s %s（%s）' % (code, root['zh'], root['name'])
    json.dump({'project': code, 'name': name, 'root': root}, open('%s/work/%s.json' % (R, code), 'w'), ensure_ascii=False, indent=0)
    # 原图：<图号>A_<n>_<版>.pdf/tif → out/drawing/<code>/<BOM节点图号>.pdf（被代表的部件也指向代表它的那张图）
    pdfs = {}
    for f in glob.glob(src + '/*'):
        m = re.match(r'^([A-Z0-9]+?)A_\d+_[A-Z]{2}\.(pdf|PDF|tif|TIF)$', os.path.basename(f))
        if m: pdfs[m.group(1)] = f
    def put_dw(node):
        if node.get('cls') == 'drawing' or node is root:
            no = node['code']; f = pdfs.get(node.get('dno') or no) or pdfs.get(no)
            if f:
                dst = '%s/out/drawing/%s/%s.pdf' % (R, code, no)
                if f.lower().endswith('.tif'):
                    import fitz; d = fitz.open(); img = fitz.open(f)
                    for pg in img: r_ = pg.rect; p = d.new_page(width=r_.width, height=r_.height); p.insert_image(r_, filename=f)
                    d.save(dst)
                else: shutil.copy(f, dst)
        for k in node.get('kids', []): put_dw(k)
    put_dw(root)
    sh([PY, 'to_mes.py', code], env)
    HM = RKM + '/projects/histmatch.json'; LIB = os.environ.get('SX_LIB', os.path.expanduser('~/mnt/sanxin/图纸库/00 西门子/2026'))
    stps = glob.glob(src + '/*.stp') + glob.glob(src + '/*.STEP') + glob.glob(src + '/*.step')
    if stps: sh([PY, '-W', 'ignore', 'sx_step.py', code, stps[0]], env)      # 客户三维 → 平板件几何
    sh([PY, '-W', 'ignore', 'sx_dxf.py', code, HM, LIB], env)          # 下料图 + 生产图纸 + 零件三维
    sh([PY, 'sx_route.py', code], env)                                   # 工艺路线细化：折弯/转塔冲/坡口/焊接顺序(process.json)
    sh([PY, 'gen_book.py', code], env)
    if stps: sh([PY, '-W', 'ignore', 'sx_mesh.py', code, stps[0]], env)      # 整机真实三维
    elif os.path.exists(R + '/asm.json'): sh([PY, '-W', 'ignore', 'asm3d.py', code], env)   # 按图装配三维(人写的装配规格)
    try: sh([PY, '-W', 'ignore', 'asm_draw.py', code], env)              # 部件/焊接图：三视图消隐 + 件号 + 明细表 + 焊缝符号
    except SystemExit as e: print('跳过 asm_draw', e)
    for s in ('gen_issues.py', 'gen_bomxls.py'):
        try: sh([PY, s, code], env)
        except SystemExit as e: print('跳过', s, e)
    # 三鑫专用输出：黑湖有层级 BOM + 下料图清单（按人工拆图命名规则）
    out = '%s/mes/web/d/%s' % (R, code)
    heihu_bom.write(root, '%s/%s_黑湖BOM_有层级.xlsx' % (out, code))
    pl = [{'parent': par['code'], 'drawing': par.get('dno') or par['code'], 'rev': par.get('drev'), 'find': k['find'], 't': k['H'], 'qty_per_parent': k['qty'], 'qty_per_unit': q,
           'blank': [k['L'], k['W']], 'mat': (k['spec'].split(',')[-1] or 'S235JR'), 'dxf': nm, 'kg': k['uw']} for par, k, q, nm in sxbom.plate_list(root)]
    json.dump(pl, open(out + '/plates.json', 'w'), ensure_ascii=False, indent=0)
    for f in glob.glob(src + '/*.stp') + glob.glob(src + '/*.STEP') + glob.glob(src + '/*.step'): shutil.copy(f, '%s/src/' % R)
    import zipfile                                                       # 全部下料图打包，车间一次下载
    with zipfile.ZipFile('%s/%s_下料图DXF.zip' % (out, code), 'w', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(glob.glob(R + '/out/dxf/*.DXF')): z.write(f, os.path.basename(f))
    try: sh([PY, 'export_all.py', code], env)                          # 一键导出：整个项目资料打成一个 zip(RJ 12-08)
    except SystemExit as e: print('跳过 一键导出', e)
    install(R, code, name)
    print('完成', code, name, '钢板', len(pl))
def install(R, code, name):
    dst = '%s/d/%s' % (WEB, code)
    if os.path.isdir(dst): shutil.rmtree(dst)
    subprocess.run([RKM + '/cadenv/bin/python3', HERE + '/premesh.py', '%s/mes/web/d/%s' % (R, code)], check=True)   # 多孔板预三角化(三维不卡)
    shutil.copytree('%s/mes/web/d/%s' % (R, code), dst)
    subprocess.run([RKM + '/cadenv/bin/python3', HERE + '/dwprev.py', code], check=True)      # 原图预览图(看图不卡)
    ix = json.load(open(WEB + '/d/index.json')); old = next((p for p in ix if p['code'] == code), {}); ix = [p for p in ix if p['code'] != code]
    ix.append(dict({'code': code, 'name': name, 'short': name.split(' ', 1)[-1]}, **({'sets': old['sets']} if old.get('sets') else {})))   # 重新导入保留套数(订单台数)
    json.dump(ix, open(WEB + '/d/index.json', 'w'), ensure_ascii=False)
    cfg = json.load(open(RKM + '/loader.json')); B = 'http://127.0.0.1:8789'; H = {'Authorization': 'Bearer ' + cfg['node_token']}
    for p in json.load(open('%s/work/%s_payloads.json' % (R, code))):
        p['parts'] = [r for r in p['parts'] if r.get('route') and not r.get('excluded')]
        for r in p['parts']: r.pop('route_why', None); r.pop('excluded', None)
        req = urllib.request.Request(B + '/api/node/import', data=json.dumps(p, ensure_ascii=False).encode(), method='POST', headers=dict(H, **{'content-type': 'application/json'}))
        print('导入', p['assembly']['code'], urllib.request.urlopen(req, timeout=300).read()[:120])
    n = 0
    for f in glob.glob('%s/out/drawing/%s/*.pdf' % (R, code)):
        q = urllib.parse.urlencode({'key': 'drawing/%s/%s' % (code, os.path.basename(f)), 'kind': 'drawing', 'name': os.path.basename(f)})
        req = urllib.request.Request(B + '/api/node/put?' + q, data=open(f, 'rb').read(), method='PUT', headers=dict(H, **{'content-type': 'application/octet-stream'}))
        urllib.request.urlopen(req, timeout=300).read(); n += 1
    m = 0
    for f in glob.glob('%s/out/prod/%s/*' % (R, code)):
        q = urllib.parse.urlencode({'key': 'prod/%s/%s' % (code, os.path.basename(f)), 'kind': 'drawing', 'name': os.path.basename(f)})
        req = urllib.request.Request(B + '/api/node/put?' + q, data=open(f, 'rb').read(), method='PUT', headers=dict(H, **{'content-type': 'application/octet-stream'}))
        urllib.request.urlopen(req, timeout=300).read(); m += 1
    print('上传原图', n, '生产图纸', m)
if __name__ == '__main__': main(*sys.argv[1:])
