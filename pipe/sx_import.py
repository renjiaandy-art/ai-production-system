"""AI生产系统 · PL 清单项目一键导入（本机离线）
用法: python3 sx_import.py <项目资料目录(含 *-PL-*.xls 和图纸 PDF/TIF/STP)> [项目代号]
流程: PL BOM → BOM 树(有层级) → 车间清单+工艺 → 原图入系统 → 系统数据(book/geo/inst) → 黑湖 BOM + 下料图清单 → 导入
先在 jobs/<批次>/build/projects/<代号> 生成检查单。通过后从网页最近批次确认入库。"""
import os, sys, re, json, glob, shutil, subprocess
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
RKM = os.path.dirname(HERE); WEB = RKM + '/web'; PY = sys.executable
import sxbom, heihu_bom
def sh(args, env):
    tool = next((arg for arg in args if arg.endswith('.py')), '')
    stage = {'to_mes.py':'正在核对零件和工艺', 'sx_step.py':'正在提取 STEP 平板实体',
             'sx_dxf.py':'正在生成下料图和生产图','sx_route.py':'正在计算工艺路线',
             'gen_book.py':'正在关联 BOM 和三维','sx_mesh.py':'正在生成装配网格',
             'asm3d.py':'正在按图组装三维','asm_draw.py':'正在生成装配投影，复杂模型可能需要几分钟',
             'gen_issues.py':'正在汇总问题','gen_bomxls.py':'正在生成表格','export_all.py':'正在打包图纸和资料'}
    with open(os.path.join(env['RK_ROOT'],'work/import-phase.txt'),'w') as dest:
        dest.write(stage.get(tool,'正在处理本批资料'))
    r = subprocess.run(args, cwd=HERE, env=dict(os.environ, **env), capture_output=True, text=True)
    print('$', ' '.join(os.path.basename(a) for a in args[:2]), (r.stdout + r.stderr).strip()[-600:])
    if r.returncode:
        tool = next((p for p in args if p.endswith('.py')),args[1])
        raise SystemExit('%s 失败，%s' % (tool,(r.stderr or r.stdout).strip().splitlines()[-1][:250] if r.stderr or r.stdout else r.returncode))
def main(src, code=None, family=None):
    import import_check
    import_check.start()
    src = os.path.abspath(src)                                       # 子步骤在 pipe/ 下跑，相对路径会找不到 STEP(OCC 直接崩)
    import import_source as inputs
    xls, code = inputs.choose_pl(src, code)
    if os.environ.get('RK_STAGE_ONLY') != '1':
        import rkpipe
        return rkpipe.local(src,code,family=family or '')
    pdfs = inputs.select_drawings(src)
    stp = inputs.choose_step(src, code)
    R = '%s/projects/%s' % (RKM, code)
    import site_rules
    site_rules.verify(code, R, inputs_only=True)
    root = sxbom.read(xls, code, src, sxbom.roles_of(R), sxbom.fixes_of(R), family=family,project_root=R); env = {'RK_ROOT': R, 'RK_IMPORT_BUILD':'1', 'MPLBACKEND': 'Agg'}
    for sub in ('work', 'out/drawing/' + code, 'out/prod/' + code, 'mes/web/d/' + code, 'issues', 'asm', 'src'): os.makedirs('%s/%s' % (R, sub), exist_ok=True)
    if not os.path.exists(R + '/issues/seed.json'): json.dump({}, open(R + '/issues/seed.json', 'w'))
    name = '%s %s（%s）' % (code, root['zh'], root['name'])
    json.dump({'project': code, 'name': name, 'root': root}, open('%s/work/%s.json' % (R, code), 'w'), ensure_ascii=False, indent=0)
    # 原图：<图号>A_<n>_<版>.pdf/tif → out/drawing/<code>/<BOM节点图号>.pdf（被代表的部件也指向代表它的那张图）
    def put_dw(node):
        if node.get('cls') == 'drawing' or node is root:
            no = node['code']; f = pdfs.get(node.get('dno') or no) or pdfs.get(no)
            if f:
                f = str(f)
                dst = '%s/out/drawing/%s/%s.pdf' % (R, code, no)
                if f.lower().endswith(('.tif','.tiff')):
                    import fitz
                    with fitz.open(f) as img:
                        with fitz.open('pdf',img.convert_to_pdf()) as doc:
                            doc.save(dst)
                else: shutil.copy(f, dst)
        for k in node.get('kids', []): put_dw(k)
    put_dw(root)
    governed = site_rules.verify(code, R, root)
    sh([PY, 'to_mes.py', code], env)
    HM = RKM + '/projects/histmatch.json'; LIB = __import__('site_rules').library()
    stps = [str(stp)] if stp else []
    if stps: sh([PY, '-W', 'ignore', 'sx_step.py', code, stps[0]], env)      # 客户三维 → 平板件几何
    sh([PY, '-W', 'ignore', 'sx_dxf.py', code, HM, LIB], env)          # 下料图 + 生产图纸 + 零件三维
    sh([PY, 'sx_route.py', code], env)                                   # 工艺路线细化：折弯/转塔冲/坡口/焊接顺序(process.json)
    sh([PY, 'gen_book.py', code], env)
    if stps: sh([PY, '-W', 'ignore', 'sx_mesh.py', code, stps[0]], env)      # 整机真实三维
    elif os.path.exists(R + '/asm.json'): sh([PY, '-W', 'ignore', 'asm3d.py', code], env)   # 按图装配三维(人写的装配规格)
    try:
        if os.path.isfile(R+'/mes/web/d/'+code+'/mesh.json'): sh([PY, '-W', 'ignore', 'asm_draw.py', code], env)              # 部件/焊接图：三视图消隐 + 件号 + 明细表 + 焊缝符号
    except SystemExit as e:
        if governed: raise
        print('跳过 asm_draw', e)
    for s in ('gen_issues.py', 'gen_bomxls.py'):
        try: sh([PY, s, code], env)
        except SystemExit as e:
            if governed: raise
            print('跳过', s, e)
    # 工厂输出：黑湖有层级 BOM + 下料图清单（按人工拆图命名规则）
    out = '%s/mes/web/d/%s' % (R, code)
    heihu_bom.write(root, '%s/%s_黑湖BOM_有层级.xlsx' % (out, code))
    pl = [{'parent': par['code'], 'drawing': par.get('dno') or par['code'], 'rev': par.get('drev'), 'find': k['find'], 't': k['H'], 'qty_per_parent': k['qty'], 'qty_per_unit': q,
           'blank': [k.get('blank_l', k['L']), k.get('blank_w', k['W'])], 'mat': (k['spec'].split(',')[-1] or 'S235JR'), 'dxf': nm, 'kg': k['uw']} for par, k, q, nm in sxbom.plate_list(root)]
    json.dump(pl, open(out + '/plates.json', 'w'), ensure_ascii=False, indent=0)
    for f in stps:
        if os.path.realpath(os.path.dirname(f)) != os.path.realpath(R+'/src'):
            shutil.copy(f, R+'/src/')
    # 审批过的修订件也可能沿用旧格式，只转换本批输出副本。
    from dxf2007 import normalize_output
    for folder in (R + '/out/dxf', R + '/out/prod/' + code):
        for f in glob.glob(folder + '/*'):
            if f.lower().endswith('.dxf'):
                normalize_output(f)
    site_rules.hook('finish', code, R, None)
    sh([PY, 'export_all.py', code], env)
    print('准备区生成完成',code,name)

if __name__ == '__main__': main(*sys.argv[1:])
