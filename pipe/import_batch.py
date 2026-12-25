"""一次导入只使用一个批次。上传的内容只作数据，不从资料目录加载代码。"""
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import import_source as source
import site_rules

HERE = Path(__file__).resolve().parent
FORMATS = {'sx': 'Teamcenter PL', 'tb': '塔臂物料表', 'erp': 'ERP 层级 BOM', 'vp': '零件版本报告', 'ai': '客户原图（模型读图）'}
DATA = {'.xls','.xlsx','.pdf','.dwg','.dxf','.tif','.tiff','.step','.stp','.png','.jpg','.jpeg','.docx','.txt'}


def detect(src, code, rev=''):
    paths = list(source.files(src))
    pl = [p for p in paths if source.PL_FILE.match(p.name)]
    towers = [p for p in paths if source.BOOM_FILE.search(p.name) and re.fullmatch(r'100\d{7}',code)]
    erp = source.erp_boms(src)
    if sum(bool(x) for x in (pl,towers,erp)) > 1 or len(erp)>1:
        raise ValueError('发现多套物料表，请只保留本批版本：'+'、'.join(p.name for p in (pl+towers+[Path(q) for q,_ in erp])[:6]))
    if pl:
        file, _ = source.choose_pl(src,code)
        source.choose_step(src,code)
        source.select_drawings(src)
        return 'sx', file, ''
    if towers:
        ids = set()
        revs = {rev} if rev else set()
        for p in towers:
            path = str(p.relative_to(src))
            ids.update(re.findall(r'(?<!\d)100\d{7}(?!\d)',path))
            revs.update(re.findall(re.escape(code)+r'[-_]([A-Za-z])\b',path))
        if ids and ids != {code}:
            raise ValueError('塔臂清单代号与项目不符，请核对本批文件夹和文件名')
        revs = {x.upper() for x in revs}
        if len(revs) != 1 or not re.fullmatch('[A-Z]',next(iter(revs))):
            raise ValueError('未能确定唯一塔臂版次，请选代号带版次的目录或填写版次，例如 G')
        if len({p.parent for p in towers})>1 or len({p.suffix.lower() for p in towers}) != len(towers):
            raise ValueError('有多份塔臂清单，请只保留本批目录及版本')
        return 'tb', next((p for p in towers if p.suffix.lower()=='.pdf'),towers[0]), revs.pop()
    if erp:
        return 'erp',Path(erp[0][0]),''
    vp = [p for p in paths if re.fullmatch(re.escape(code)+r'_P\d\d\.pdf',p.name,re.I)]
    if vp:
        return 'vp',vp[0],''
    if any(p.suffix.lower() in ('.rar','.7z') for p in paths):
        raise ValueError('RAR/7z 打不开，请先解压再导入')
    drawings = [p for p in paths if p.suffix.lower() in ('.pdf','.tif','.tiff','.png','.jpg','.jpeg')]
    if drawings:                                            # 没有标准物料表，由模型逐页读原图
        return 'ai',drawings[0],''
    raise ValueError('没有可识别的 BOM，也没有能读的图纸。请提供 PDF、TIF 或图片格式的客户原图。')


def matching_rules(home,code,raw,target):
    """仅相同代号、相同整套输入可复用已确认的项目规则。不复用旧导出或借用别的订单。"""
    previous = home/'projects'/code
    names=('bom_fix.json','roles.json','process.json','asm.json','sub_asm.json','mesh_extra.json')
    found=[p for p in (previous/name for name in names) if p.is_file()]
    if not found:return []
    folders = [p.parent for p in (home/'projects/_src').glob('*/*')
               if p.is_file() and source.PL_FILE.match(p.name) and source.PL_FILE.match(p.name)[1].upper()==code]
    def signature(folder):
        out=[]
        for p in source.files(folder):
            if p.suffix.lower() not in DATA:continue
            digest=hashlib.sha256()
            with p.open('rb') as f:
                for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
            out.append((p.name.casefold(),digest.digest()))
        return sorted(out)
    if len(folders)!=1 or signature(raw)!=signature(folders[0]):
        if site_rules.verify(code):
            raise site_rules.ReviewRequired('专用规则待复核：本批原图或版本与签审批次不一致')
        return ['资料与现有项目不完全相同，未套用旧批的修订单、装配和工艺。请复核 '+ '、'.join(p.name for p in found)]
    for p in found:shutil.copyfile(p,target/p.name)
    for kind in ('overrides','cust3d'):
        folder=previous/kind
        if not folder.is_dir():continue
        for p in source.files(folder):
            if p.suffix.lower() not in {'.json','.dxf','.pdf','.brep','.stp','.step'}:continue
            dest=target/kind/p.relative_to(folder)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,dest)
    return []


def workspace(job, home, code, mode, file, rev, meta):
    """老脚本按脚本所在目录寻找 projects 和 web。使用独立目录避免试跑写入正式项目。"""
    base = job/'build'
    engine = base/'pipe'
    engine.mkdir(parents=True)
    for p in HERE.iterdir():
        if p.suffix in ('.py','.json') and p.is_file():
            shutil.copyfile(p,engine/p.name)
        elif p.name in ('fonts','simhei.ttf'):
            (engine/p.name).symlink_to(p)
    (base/'web/d').mkdir(parents=True)
    (base/'web/d/index.json').write_text(json.dumps([meta] if meta else []))
    root = base/'projects'/code
    root.mkdir(parents=True)
    if (home/'projects/_cfg').is_dir():
        shutil.copytree(home/'projects/_cfg',base/'projects/_cfg')
    registry = home/'projects/site-requirements.json'
    if registry.is_file():
        shutil.copyfile(registry, base/'projects'/registry.name)
    (base/'projects/histmatch.json').write_text('{}')
    label = '塔臂 '+code+'-'+rev if mode=='tb' else code+' 原图'
    raw = base/'projects/_src'/label
    raw.mkdir(parents=True)
    for p in source.files(job/'src'):
        if p.suffix.lower() not in DATA:
            continue
        relative = p.relative_to(job/'src')
        if mode=='tb' and p.parent == file.parent:
            relative = Path(p.name)
        dest = raw/relative.with_suffix(p.suffix.lower())
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists():
            raise ValueError('文件名冲突，请核对 '+p.name)
        shutil.copyfile(p,dest)
    return engine,root,raw


def stage_drawings(home,root,raw,code,rev,spec):
    """仅当原批文件、版次与签审 PDF 分别精确匹配时复用，避免重新合并改变 PDF 指纹。"""
    for rel, row in spec.get('source_drawings',{}).items():
        original = raw/row['source']
        source = home/'projects'/code/rel
        if (rev!=row['rev'] or not original.is_file() or not original.resolve().is_relative_to(raw.resolve())
                or hashlib.sha256(original.read_bytes()).hexdigest()!=row['sha256']
                or not source.is_file() or source.is_symlink()
                or rel!='out/drawing/'+code+'/'+source.name or not spec['approved'].get(rel)
                or hashlib.sha256(source.read_bytes()).hexdigest()!=spec['approved'][rel]):
            raise site_rules.ReviewRequired('专用规则待复核：原始资料或签审图不符 '+source.name)
        dest = root/'work/signed'/source.name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,dest)


def generate(job,home,status,run,progress,oda,meta):
    code,name = status['code'],status['name']
    spec = site_rules.verify(code)
    mode,file,rev = detect(job/'src',code,status.get('rev',''))
    if spec and mode != spec['mode']:
        raise site_rules.ReviewRequired('专用规则待复核：资料类型与签审批次不符')
    progress(2,'没有标准物料表，由模型逐页读原图' if mode=='ai' else '已识别 '+FORMATS[mode]+'，解析 '+file.name,kind=FORMATS[mode],bom=file.name,revision=rev)
    engine,root,raw = workspace(job,home,code,mode,file,rev,meta)
    env = dict(RK_ROOT=str(root), RK_STAGE_ONLY='1', RK_IMPORT_BUILD='1', MPLBACKEND='Agg',
               SX_ONLY='', SX_LIB=str(engine.parent/'projects/_src'),
               RK_SITE_CFG=str(engine.parent/'projects/_cfg'),
               RK_AI_HOME=str(home), RK_AI_STORE=str(job/'ai'))
    def script(tool,*args):
        try:
            run([sys.executable,tool]+[str(x) for x in args],env=env,cwd=str(engine))
        except RuntimeError as exc:
            if spec:
                raise site_rules.ReviewRequired('专用规则待复核：'+str(exc)) from exc
            raise
    notices=[]
    if mode=='sx':
        notices.extend(matching_rules(home,code,raw,root))
        if spec:
            site_rules.verify(code,root,inputs_only=True)
            for stem, record in site_rules.sheet_rows(spec).items():
                for suffix, key in [('.pdf','pdf'),('_图.dxf','cad')]+([('.dxf','cut')] if 'cut' in record else []):
                    src = home/'projects'/code/'out/prod'/code/(stem+suffix)
                    if src.is_symlink() or not src.is_file() or hashlib.sha256(src.read_bytes()).hexdigest()!=record[key]:
                        raise site_rules.ReviewRequired('专用规则待复核：签审钻孔面失配 '+src.name)
                    dest = root/'out/prod'/code/src.name
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(src,dest)
        if site_rules.rule(code, 'needs_overrides') and not (root/'overrides').is_dir():
            raise ValueError('本项目有专用修订图。资料版本与原批不符或修订文件缺失，请先核对客户批复和图纸。')
    elif mode=='tb':
        stage_drawings(home,root,raw,code,rev,spec)
    elif mode=='erp' and any(p.suffix in ('.stp','.step') for p in source.files(raw)):
        notices.append('ERP 模板仅归档 STEP，未自动装配。请按原图核对。')
    if notices:(root/'source-review.json').write_text(json.dumps(notices,ensure_ascii=False))
    if mode=='erp':
        build_erp(root,raw,code,name,script,run,progress,oda)
    else:
        progress(3, '按本批明细生成工艺、图纸和三维，暂不写入正式项目')
        if mode=='sx':
            script('sx_import.py',raw,code,status.get('family',''))
        elif mode=='vp':
            if not (engine/'vp_import.py').is_file():raise ValueError('本机没有安装零件版本报告的导入脚本，请先按该客户资料编写')
            script('vp_import.py',raw,code)
        elif mode=='ai':
            script('ai_import.py',raw,code,name)
        else:
            script('tb_import.py',raw)
    return root


def unique(out,key,p):
    if key in out and out[key].read_bytes()!=p.read_bytes():
        raise ValueError('同图号文件内容不同，请核版：'+str(out[key].parent.name)+'/'+out[key].name+' 和 '+p.parent.name+'/'+p.name)
    out[key] = p


def build_erp(root,raw,code,name,script,run,progress,oda):
    import bom
    from heihu_bom import write
    src = source.erp_boms(raw)[0][0]
    _,tree = bom.read(code,src,name)
    folder = root/'out/drawing'/code
    web = root/'mes/web/d'/code
    odxf = root/'odxf'/code
    for p in (folder,web,odxf,root/'out/prod'/code,root/'out/p3d'/code,root/'out/dxf',
              root/'issues',root/'work',root/'v3',root/'asm',root/'split'):
        p.mkdir(parents=True,exist_ok=True)
    (root/'issues/seed.json').write_text('{}')
    (root/'work'/(code+'.json')).write_text(json.dumps(dict(project=code,name=name,root=tree),ensure_ascii=False))
    progress(3,'按图号核对 DWG、PDF、DXF 和工艺拆图')
    split, dwg, dxf, pdf = {}, {}, {}, {}
    conflicts = []
    def register(mapping,key,p):
        try:unique(mapping,key,p)
        except ValueError as exc:conflicts.append(str(exc))
    for p in source.files(raw):
        ext = p.suffix.lower()
        if ext not in ('.pdf','.dwg','.dxf'):
            continue
        m = re.match(r'^(\d-\d{5})(?=$|[\s_（(])',p.stem)
        no = m[1] if m else p.stem
        if ext=='.dxf' and '激光' not in str(p.relative_to(raw)) and (re.search('工艺|拆图',str(p.relative_to(raw))) or re.match(r'^\d-\d{5}(件\d|-\d+(、\d+)*号|-\d+(\.\d+)?MM)',p.name,re.I)):
            register(split,p.name,p)
        elif ext!='.dxf' or '激光' not in str(p.relative_to(raw)):
            register({'.pdf':pdf,'.dwg':dwg,'.dxf':dxf}[ext],no,p)
    if conflicts:
        notice='。本机还缺 ODA，请给独有 DWG 配同图号的 PDF 或 DXF。' if not oda and set(dwg)-set(pdf)-set(dxf) else ''
        (root/'work'/'图纸冲突.txt').write_text('\n'.join(conflicts))
        raise ValueError('发现 %d 处图纸冲突，详见本批 work/图纸冲突.txt%s\n%s' % (len(conflicts),notice,'\n'.join(conflicts[:7])))
    for key,p in dxf.items():
        shutil.copyfile(p,odxf/(key+'.dxf'))
    todo = sorted(set(dwg)-set(dxf))
    if todo and not oda:
        missing = [k for k in todo if k not in pdf]
        if missing:
            raise ValueError('本机未找到 ODA 转换器。以下 DWG 请附同图号 PDF 或 DXF：'+'、'.join(missing[:8]))
    if todo and oda:
        tmp = root/'dwgin'
        tmp.mkdir()
        for no in todo:
            shutil.copyfile(dwg[no],tmp/(no+'.dwg'))
        run([oda,str(tmp),str(odxf),'ACAD2007','DXF','0','1','*.dwg'])
        for p in list(odxf.iterdir()):
            if p.suffix=='.DXF':
                p.rename(p.with_suffix('.dxf'))
        failed = [no for no in todo if no not in pdf and not (odxf/(no+'.dxf')).is_file()]
        if failed:
            raise ValueError('DWG 转换未生成文件，请核对：'+'、'.join(failed[:6]))
    script('to_mes.py',code)
    if any(odxf.glob('*.dxf')):
        script('render_dxf.py',odxf,folder)
    for key,p in pdf.items():
        shutil.copyfile(p,folder/(key+'.pdf'))
    script('gen_book.py',code)
    book,v3=web/'book.json',root/'v3'
    if split:
        for p in split.values():
            shutil.copyfile(p,root/'split'/p.name)
        script('run.py',code,book,root/'split',v3)
        script('mkdraw.py',v3,book)
        script('drawtext.py',odxf,root/'work/drawtext.json')
        script('routes.py',code,book,root/'work/drawtext.json',v3/'pd')
        script('publish.py',code,v3)
    for tool in ('gen_book.py','gen_issues.py','gen_bomxls.py','dwbox.py'):
        script(tool,code)
    write(tree,web/(code+'_黑湖BOM_有层级.xlsx'),erp=True)
    cuts = []
    def collect(n):
        for f in (n.get('prod') or {}).get('files',[]):
            stem = f.get('f','')
            if stem and Path(stem).name==stem and not f.get('nodxf') and f.get('cut') and not stem.endswith('_图'):
                p = root/'out/prod'/code/(stem+'.dxf')
                if p.is_file():
                    cuts.append(p)
        for k in n.get('kids',[]):collect(k)
    collect(json.loads(book.read_text())['tree'])
    for p in sorted(set(cuts)):
        shutil.copyfile(p,root/'out/dxf'/(p.stem+'.DXF'))
    script('export_all.py',code)
