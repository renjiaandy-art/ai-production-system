"""AI生产系统 · 项目按批次试导入。网页先核对准备区，确认后才写入系统。"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import import_batch
import import_check
import import_install
import import_source as inputs

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser('~')
RKM = os.path.dirname(HERE)
JOBS = RKM + '/jobs'
WEB = RKM + '/web'
ODA = next((f for f in (HOME + '/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter',
                        '/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter',
                        shutil.which('ODAFileConverter')) if f and os.access(f,os.X_OK)), None)
PY = sys.executable
STEPS = ['解压', '认资料', '读明细', '生成资料', '逐件检查', '确认入库']
_run = {}
_guard = threading.RLock()
unzip_all = inputs.unzip
find_bom = inputs.erp_boms


def jdir(job):
    if not re.fullmatch('[A-Za-z0-9_-]{1,150}',job or ''):
        raise ValueError('无效任务号')
    return os.path.join(JOBS,job)


def st_load(job):
    f = jdir(job) + '/status.json'
    if os.path.exists(f):
        with open(f) as src:
            return json.load(src)
def st_save(job, **kw):
    s = st_load(job) or {}; s.update(kw); s['ts'] = int(time.time()); s['job'] = job
    path = jdir(job) + '/status.json'
    tmp = path + '.' + uuid.uuid4().hex
    with open(tmp, 'w') as out:
        json.dump(s, out, ensure_ascii=False)
    os.replace(tmp, path)
    return s
def log(job, msg):
    with open(jdir(job) + '/run.log', 'a') as f: f.write(time.strftime('%H:%M:%S ') + msg + '\n')

def handle(sub, g, body):
    if sub == 'capabilities':
        return {'version':2,'cutScaleCheck':'mm-1to1-v1','formats':list(import_batch.FORMATS.values()),'oda':bool(ODA)},200
    if sub == 'check':
        code = g('code')
        if not body or not import_check.valid_code(code):
            return {'error': '请从项目资料检查按钮发起'}, 400
        try:
            root, live = import_check.locate(RKM, code)
            result = import_check.audit(root, code, live)
            result['summary'] = import_check.summary(result)
            return result, 200
        except ValueError as exc:
            return {'error': str(exc)}, 400
        except Exception:
            return {'error': '项目资料异常，检查未完成，请核对本批数据'}, 500
    try:
        if sub=='list':
            rows=[]
            for path in sorted(Path(JOBS).glob('*/status.json'),key=os.path.getmtime,reverse=True)[:30]:
                s=import_check.load(path,{})
                if s.get('version')==2:
                    rows.append({k:s.get(k) for k in ('job','code','name','state','msg','ts','files','family','rev','replace')})
            return {'jobs':rows},200
        if sub=='status':
            job=g('job')
            s=st_load(job)
            if not s:return {'error':'没有这个任务'},404
            if s.get('version')==2 and s.get('state')=='running' and s.get('step')==3:
                phase=Path(jdir(job))/'build/projects'/s['code']/'work/import-phase.txt'
                if phase.is_file():
                    s['msg']=phase.read_text()[:90]+'。本批仍在准备区，可关闭窗口后从最近批次查看。'
            logpath=Path(jdir(job))/'run.log'
            if logpath.exists():
                with logpath.open('rb') as src:
                    src.seek(max(0,logpath.stat().st_size-8000))
                    s['log']=src.read().decode('utf8','replace')[-4000:]
            return s,200
        if not body:return {'error':'请在新建项目窗口提交资料'},400
        with _guard:
            return change(sub,g,body)
    except (ValueError,FileExistsError) as exc:
        return {'error':str(exc)[:400]},400


def change(sub,g,body):
    if sub=='new':
        code=(g('code') or '').strip()
        name=(g('name') or '').strip() or code
        family=(g('family') or '').strip()
        rev=(g('rev') or '').strip().upper()
        if not import_check.valid_code(code) or not code[0].isalnum() or len(name)>120:
            raise ValueError('代号须以字母或数字开头，限 80 位字母、数字、下划线或连字符。名称限 120 字')
        if family and family not in inputs.FAMILIES:raise ValueError('请核对产品分组')
        if rev and not re.fullmatch('[A-Z]',rev):raise ValueError('塔臂版次应为单个字母')
        expected=import_install.stamp(RKM,code)
        replace=g('replace')=='1'
        if expected and not replace:raise ValueError('该代号已有项目，请核实后勾选“核对已有项目的新版本”')
        if name==code and expected:name=import_install.get_meta(RKM,code).get('name') or code
        job=time.strftime('%Y%m%d%H%M%S')+'_'+code+'_'+uuid.uuid4().hex[:12]
        dest=Path(jdir(job))/'src'
        dest.mkdir(parents=True)
        st_save(job,code=code,name=name,family=family,rev=rev,replace=replace,expected=expected,version=2,
                state='uploading',step=0,steps=STEPS,files=0,msg='等待上传资料')
        return {'job':job},200
    job=g('job')
    d=Path(jdir(job))
    s=st_load(job)
    if not s or s.get('version')!=2:return {'error':'没有本版任务，请新建批次'},404
    if sub=='upload':
        if s['state']!='uploading':raise ValueError('该批已经开始处理，不能改写原资料')
        rel=(g('path') or '').replace('\\','/')
        if not rel or any(k in ('','.','..') or ':' in k or '\x00' in k for k in rel.split('/')):
            raise ValueError('文件路径无效')
        dest=d/'src'/rel
        if not dest.resolve().is_relative_to((d/'src').resolve()):raise ValueError('文件路径越界')
        if dest.exists():raise ValueError('文件名重复，未覆盖：'+rel)
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as out:out.write(body)
        n=s['files']+1
        st_save(job,files=n,msg='已上传 %d 个文件'%n)
        return {'ok':True},200
    allowed={'start':('uploading',),'recheck':('review','ready','error'),'commit':('ready',)}
    if sub not in allowed:return {'error':'不支持此操作'},404
    if s['state'] not in allowed[sub] or (job in _run and _run[job].is_alive()):
        return {'error':'批次状态已更新，请查看最新进度'},409
    if not s.get('files'):raise ValueError('请先上传非空资料')
    if sub!='start' and not (d/'build/projects'/s['code']/'mes/web/d'/s['code']/'book.json').is_file():
        if sub=='recheck' and (d/'ai').is_dir():            # 模型读图中途停下：已读的页留着，接着往下读
            shutil.rmtree(d/'build',ignore_errors=True)
            sub='start'
        else:raise ValueError('还未生成本批 BOM，请修正资料后重新试导入')
    st_save(job,state='running',msg='正在处理本批资料',step={'start':0,'recheck':4,'commit':5}[sub])
    t=threading.Thread(target=run,args=(job,sub),daemon=True)
    _run[job]=t
    t.start()
    return {'ok':True},200


def sh(job, args, env=None, cwd=None, timeout=7200):
    e = dict(os.environ); e.update(env or {})
    r = subprocess.run(args, cwd=cwd or HERE, env=e, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or '')[-1500:] + (r.stderr or '')[-1500:]
    log(job, '$ ' + ' '.join(os.path.basename(a) if i == 0 else a for i, a in enumerate(args))[:300] + '\n' + out.strip()[-1200:])
    if r.returncode != 0:
        brief=(r.stderr or r.stdout or '').strip().splitlines()
        raise RuntimeError('%s 失败，%s' % (os.path.basename(args[1] if len(args)>1 else args[0]),
                                            brief[-1][:350] if brief else '请查看本批日志'))
    return r.stdout

def run(job,operation='start'):
    import site_rules
    d=Path(jdir(job))
    s=st_load(job)
    code=s['code']
    root=d/'build/projects'/code
    def emit(msg):log(job,msg)
    def progress(step,msg,**kw):st_save(job,state='running',step=step,msg=msg,**kw)
    try:
        if operation=='start':
            emit(import_check.NOTICE)
            progress(0,'展开 ZIP，保留原文件')
            count=unzip_all(d/'src')
            found=inputs.describe(d/'src')
            emit('解压 %d 个文件，识别到 %s' % (count,found))
            progress(1,'识别资料类型和版次',found=found)
            root=import_batch.generate(d,Path(RKM),s,lambda args,**kw:sh(job,args,**kw),
                                       progress,ODA,import_install.get_meta(RKM,code))
        if operation=='start' and s['name']==code:
            source=import_check.load(root/'work'/(code+'.json'),{})
            if source.get('name') and source['name']!=code:
                s['name']=source['name']
                st_save(job,name=s['name'])
        progress(4 if operation!='commit' else 5,'检查本批资料和加工清单')
        site_rules.verify(code,root)
        if import_check.load(root/'mes/web/d'/code/'book.json',{}).get('ai'):      # 模型读图：自动进系统供查看，永远是待签审
            if s['expected']:
                report=import_install.inspect(root,code,emit)
                st_save(job,state='review',step=4,check=report,work=str(root),msg='读图完成。系统里已有同代号项目，本批留在准备区，没有覆盖。'+report['summary'])
                return
            report=import_install.publish_draft(RKM,root,code,s['name'],emit,job=job)
            st_save(job,state='done',step=len(STEPS),check=report,work=str(root),
                    msg='已自动进系统，标为待签审、禁止投产。请看图和问题清单。'+report['summary'])
            return
        if operation=='commit':
            report=install(job,code,s['name'])
            if not report.get('failure') and not report['missing']:
                st_save(job,state='done',step=len(STEPS),check=report,msg='已写入项目 '+code+'。'+report['summary'])
                return
        else:
            report=import_install.inspect(root,code,emit)
        blocked=report.get('failure') or bool(report['missing'])
        state='review' if blocked else 'ready'
        msg='本批已暂存，补齐后可直接重查。' if blocked else '本批资料检查通过，请核实待确认项后再入库。'
        st_save(job,state=state,step=4 if blocked else 5,check=report,
                work=str(root),msg=msg+'还未写入正式项目。'+report['summary'])
    except Exception as exc:
        if isinstance(exc,site_rules.ReviewRequired) or '专用规则待复核' in str(exc):
            emit(str(exc))
            st_save(job,state='review',step=4,work=str(root),msg=str(exc)[:900],
                    check=dict(missing=[str(exc)],review=[],summary='签审依据待复核，未入库。'))
            return
        emit('出错：'+str(exc))
        st_save(job,state='error',work=str(root),msg=str(exc)[:900],check=None)
    finally:
        with _guard:_run.pop(job,None)


def install(job,code,name):
    d=Path(jdir(job))
    return import_install.publish(RKM,d/'build/projects'/code,code,name,st_load(job)['expected'],
                                  lambda msg:log(job,msg),job=job)


def preview(folder,code,name='',family='',rev=''):
    """本机 Agent 也从同一入口试导入，只生成批次和检查单。"""
    folder=Path(folder).expanduser().resolve()
    if not folder.is_dir() or Path(JOBS).resolve().is_relative_to(folder):
        raise ValueError('请选择单个项目的资料目录')
    q=dict(code=code,name=name,family=family,rev=rev,replace='1')
    reply,status=handle('new',lambda k:q.get(k,''),b'{}')
    if status!=200:raise ValueError(reply['error'])
    job=reply['job']
    dest=Path(jdir(job))/'src'/folder.name
    count=0
    for p in inputs.files(folder):
        if p.suffix.lower() not in import_batch.DATA|{'.zip'}:continue
        target=dest/p.relative_to(folder)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,target)
        count+=1
    st_save(job,files=count,state='running')
    run(job)
    return st_load(job)


def local(folder,code,**kwargs):
    result=preview(folder,code,**kwargs)
    print(result['job'],result.get('work',''),result['msg'],sep='\n')
    if result['state']!='ready':
        raise SystemExit(1 if result['state']=='review' else 2)
    return result


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='离线试导入，生成批次，不直接写入项目或工单')
    parser.add_argument('folder')
    parser.add_argument('code')
    parser.add_argument('--name',default='')
    parser.add_argument('--family',choices=inputs.FAMILIES,default='')
    parser.add_argument('--rev',default='')
    args=parser.parse_args()
    local(**vars(args))
