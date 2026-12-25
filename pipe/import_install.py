"""共用预检与入库。预检和重查可离线运行，不连接工单接口。"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

import import_check as check

HERE = Path(__file__).resolve().parent


def get_meta(home,code):
    index = Path(home)/'web/d/index.json'
    rows = json.loads(index.read_text()) if index.exists() else []
    matches = [x for x in rows if x['code'].casefold()==code.casefold()]
    if len(matches)>1 or (matches and matches[0]['code']!=code):
        raise ValueError('同代号项目存在大小写冲突，请核对项目列表')
    return matches[0] if matches else {}


def stamp(home,code):
    dest = Path(home)/'web/d'/code
    meta = get_meta(home,code)
    if not dest.exists() and not meta:
        return ''
    if dest.is_symlink() or not dest.is_dir() or not meta:
        raise ValueError('项目目录和列表不一致，请先核对原项目')
    h=hashlib.sha256(json.dumps(meta,sort_keys=True).encode())
    for item in sorted(dest.rglob('*')):
        st=item.stat()
        h.update(('%s:%s:%s' % (item.relative_to(dest),st.st_size,st.st_mtime_ns)).encode())
    return h.hexdigest()


def check_packages(d,code):
    errors = []
    for name, suffix in [('BOM_'+code+'.xlsx','.xml'), (code+'_黑湖BOM_有层级.xlsx','.xml'),
                         (code+'_全部资料.zip',''),(code+'_下料图DXF.zip','.dxf')]:
        path = d/name
        if not check.has(path):
            continue
        try:
            with zipfile.ZipFile(path) as z:
                if not any(not x.is_dir() and x.file_size and x.filename.lower().endswith(suffix) for x in z.infolist()) or z.testzip():
                    errors.append('导出文件为空或校验失败 '+name)
        except (OSError,zipfile.BadZipFile,RuntimeError):
            errors.append('导出文件损坏 '+name)
    return errors


def inspect(root,code,emit):
    root=Path(root)
    data=root/'mes/web/d'/code
    # Resolve standard parts in the staged package, before the first review.
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from ag.core.partrefs import attach
    matched = attach(data)
    if matched:
        emit('标准件库匹配 %d 项，保留已有装配坐标' % matched)
    amount=check.link_drawings(root,code)
    if amount:emit('按生产图文件名补齐 %d 个配套 CAD 关联' % amount)
    report=check.finish(root,code,data,emit,extra=check_packages(data,code))
    report['links']=amount
    return report


def prepare(root,code,emit):
    root=Path(root)
    d = root/'mes/web/d'/code
    env=dict(os.environ,RK_ROOT=str(root),RK_PREVIEW_DIR=str(d))
    for tool,arg in [('premesh.py',str(d)),('dwprev.py',code)]:
        r = subprocess.run([sys.executable,str(HERE/tool),arg],env=env,capture_output=True,text=True,timeout=1800)
        if r.returncode:raise ValueError('准备预览失败 '+tool+' '+(r.stderr or r.stdout)[-250:])
    return inspect(root,code,emit)


def transfer(home,root,code,replace,emit,name=None):
    import site_rules
    # 先在工单服务核实整批路线与项目，再上传图纸，最后写工单。请求均可按相同键重试。
    from cut_output import verify_exports, uploadable
    live = root/'mes/web/d'/code
    book = json.loads((live/'book.json').read_text())
    site_rules.verify_book(code,root,book)
    verify_exports(root,code,live,book)
    import drawing_pair, recheck
    registered = drawing_pair.registered(root,code,book)
    recheck.validate(live/(code+'_全部资料.zip'),book,root/'out/prod'/code,registered)
    token=json.loads((home/'loader.json').read_text())['node_token']
    def request(path,raw,put=False):
        headers={'Authorization':'Bearer '+token,'content-type':'application/octet-stream' if put else 'application/json'}
        req=urllib.request.Request('http://127.0.0.1:8789/api/node/'+path,data=raw,
                                   method='PUT' if put else 'POST',headers=headers)
        try:
            with urllib.request.urlopen(req,timeout=300) as reply:
                data=json.loads(reply.read())
                if data.get('error'):raise ValueError(str(data['error'])[:160])
        except urllib.error.HTTPError as exc:
            try:reason=json.loads(exc.read()).get('error','')
            except Exception:reason=''
            raise ValueError('本机导入接口 %s 未完成，HTTP %s %s' % (path.split('?')[0],exc.code,str(reason)[:120])) from exc
    payloads=json.loads((root/'work'/(code+'_payloads.json')).read_text())
    if not payloads: raise ValueError('本批没有加工清单')
    for p in payloads:
        if p['project']['code']!=code:raise ValueError('工单代号不符')
        if name:p['project']['name']=name
        p['parts']=[r for r in p['parts'] if r.get('route') and not r.get('excluded')]
        for r in p['parts']:
            if not r['part_no'].startswith(code+'-'): raise ValueError('工单零件编号不属于本批项目')
            r.pop('route_why',None)
            r.pop('excluded',None)
        if not p['parts']:raise ValueError('存在空工单，请先核对排除项')
        p['prune']=False
    for kind in ('drawing','prod'):
        for f in (root/'out'/kind/code).iterdir():
            if f.is_file() and f.suffix.lower() in ('.pdf','.dxf') and not 0 < f.stat().st_size <= 95*1024**2:
                raise ValueError('图纸为空或超过上传限制，请检查 '+f.name)
    request('import-check',json.dumps(dict(code=code,replace=replace,payloads=payloads),ensure_ascii=False).encode())
    count=0
    for kind in ('drawing','prod'):
        for f in sorted((root/'out'/kind/code).iterdir()):
            if not f.is_file() or f.suffix.lower() not in ('.pdf','.dxf'):continue
            if kind == 'prod' and not uploadable(book, f):
                continue
            query=urllib.parse.urlencode(dict(key=kind+'/'+code+'/'+f.name,kind='drawing',name=f.name))
            request('put?'+query,f.read_bytes(),True)
            count+=1
    emit('上传本批图纸 %d 份' % count)
    for p in payloads:
        request('import',json.dumps(p,ensure_ascii=False).encode())
        emit('已写入总成 '+p['assembly']['code'])


def publish_draft(home,root,code,name,emit=print,job=None):
    """模型读图的新项目直接进系统供查看：只登记为待签审，不写工单、不放行下料。已有同代号项目时绝不覆盖。"""
    from cut_output import uploadable
    home,root=Path(home),Path(root)
    if not check.valid_code(code):raise ValueError('无效项目代号')
    backups=home/'backup'
    backups.mkdir(exist_ok=True)
    with (backups/'.import.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if stamp(home,code):
            raise ValueError('系统里已有同代号项目，本批留在准备区，不自动覆盖')
        report=prepare(root,code,emit)
        web,index=home/'web/d',home/'web/d/index.json'
        book=json.loads((root/'mes/web/d'/code/'book.json').read_text())
        if book.get('training') is not True or '禁止投产' not in str(book.get('status')):
            raise ValueError('草稿缺少待签审标记，未上线')
        before=index.read_bytes()
        rows=json.loads(before)+[dict(code=code,name=name,short=name.split(' ',1)[-1],training=True,sets=1)]
        token=json.loads((home/'loader.json').read_text())['node_token']
        count=0
        for kind in ('drawing','prod'):
            for f in sorted((root/'out'/kind/code).iterdir()):
                if not f.is_file() or f.suffix.lower() not in ('.pdf','.dxf'):continue
                if kind=='prod' and (not uploadable(book,f) or f.suffix.lower()=='.dxf' and not f.name.endswith('_图.dxf')):
                    continue                                # 签审前不上传裸下料 DXF
                query=urllib.parse.urlencode(dict(key=kind+'/'+code+'/'+f.name,kind='drawing',name=f.name))
                req=urllib.request.Request('http://127.0.0.1:8789/api/node/put?'+query,data=f.read_bytes(),method='PUT',
                                           headers={'Authorization':'Bearer '+token,'content-type':'application/octet-stream'})
                with urllib.request.urlopen(req,timeout=300) as reply:
                    if json.loads(reply.read()).get('error'):raise ValueError('上传图纸失败 '+f.name)
                count+=1
        save=backups/('import_'+code+'_'+uuid.uuid4().hex)
        save.mkdir()
        (save/'index.before.json').write_bytes(before)
        shutil.copytree(root/'mes/web/d'/code,save/'new')
        (save/'new/import-batch.json').write_text(json.dumps(dict(job=job)))
        pending=save/'index.next.json'
        pending.write_text(json.dumps(rows,ensure_ascii=False))
        if index.read_bytes()!=before or stamp(home,code):
            raise ValueError('写入期间项目列表发生变化，请重查')
        os.replace(save/'new',web/code)
        try:
            os.replace(pending,index)
        except Exception:
            os.replace(web/code,save/'new')
            raise
        emit('上传图纸 %d 份，已作为待签审草稿上线' % count)
        return report


def publish(home,root,code,name,expected,emit=print,job=None):
    """入库前重查并串行提交。保留原目录与索引，HTTP 写入中断时明确提示核对。"""
    home,root=Path(home),Path(root)
    if not check.valid_code(code):raise ValueError('无效项目代号')
    backups=home/'backup'
    backups.mkdir(exist_ok=True)
    with (backups/'.import.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if stamp(home,code)!=expected:
            raise ValueError('原项目已变化，为防止覆盖请按当前项目重新核对')
        current = home/'web/d'/code
        if (current/'cut-release.json').exists() or (check.load(current/'book.json', {}) or {}).get('cutRelease'):
            raise ValueError('该项目已下发。请从本批清单换版，同步更新生产单张、合订本及下料包。')
        report=prepare(root,code,emit)
        if report['missing'] or report.get('failure'):return report
        web=home/'web/d'
        dst=web/code
        index=web/'index.json'
        before=index.read_bytes()
        rows=json.loads(before)
        old=get_meta(home,code)
        if old.get('training') or old.get('development'):
            raise ValueError('训练或专项开发项目需从专用流程复核，当前批次保留在准备区')
        meta=dict(old,code=code,name=name,short=old.get('short') or name.split(' ',1)[-1])
        rows=[meta if r['code']==code else r for r in rows]
        if not old: rows.append(meta)
        save=backups/('import_'+code+'_'+uuid.uuid4().hex)
        save.mkdir()
        (save/'index.before.json').write_bytes(before)
        shutil.copytree(root/'mes/web/d'/code,save/'new')
        if job:(save/'new/import-batch.json').write_text(json.dumps(dict(job=job)))
        pending=save/'index.next.json'
        pending.write_text(json.dumps(rows,ensure_ascii=False))
        swapped=False
        try:
            transfer(home,root,code,bool(expected),emit,name)
            if index.read_bytes()!=before or stamp(home,code)!=expected:
                raise ValueError('写入期间原项目发生变化')
            if dst.exists():os.replace(dst,save/'previous')
            os.replace(save/'new',dst)
            swapped=True
            os.replace(pending,index)
        except Exception as exc:
            if swapped:os.replace(dst,save/'new')
            if (save/'previous').exists():os.replace(save/'previous',dst)
            raise RuntimeError('入库未完成，项目目录未切换。图纸或工单可能部分写入，请核对后再试。'+str(exc)[:180]) from exc
        emit('原项目目录和索引备份位置 '+str(save))
        return report
