"""荣凯 CAD 导出服务(本机 127.0.0.1:8791)：GET /cad?code=CAB360&p=1.2&fmt=step|igs → 按需生成真实 CAD 实体，带缓存（模型更新后自动失效）"""
import http.server, os, sys, urllib.parse, threading, json, time, shutil
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('RK_D', os.path.expanduser('~/AI生产系统/web/d'))
import gen_cad
CACHE = os.path.expanduser('~/AI生产系统/cadcache'); LOCK = threading.Lock()
OV = os.path.expanduser('~/AI生产系统/overrides')
MESHABLE = ('step', 'stp', 'igs', 'iges')
def ov_dir(code, p): return '%s/%s/%s' % (OV, code, p)
def to_stl(src, fmt, dst):
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IGESControl import IGESControl_Reader
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer
    r = STEPControl_Reader() if fmt in ('step', 'stp') else IGESControl_Reader(); r.ReadFile(src); r.TransferRoots(); sh = r.OneShape()
    BRepMesh_IncrementalMesh(sh, 0.3, False, 0.35, True); w = StlAPI_Writer(); w.ASCIIMode = False; w.Write(sh, dst)
def ov_list(code):
    out = []; d = '%s/%s' % (OV, code)
    if os.path.isdir(d):
        for p in os.listdir(d):
            f = '%s/%s/meta.json' % (d, p)
            if os.path.exists(f): out.append(dict(json.load(open(f)), p=p))
    return out
# ---------- 本机文字识别（macOS 自带 Vision，离线）：库存单/送货单/设备铭牌拍照 ----------
import subprocess, tempfile
OCR_JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ocr.js')
def ocr(img_bytes, ext='jpg'):
    with tempfile.NamedTemporaryFile(suffix='.' + ext, delete=False) as f: f.write(img_bytes); fn = f.name
    try:
        r = subprocess.run(['osascript', '-l', 'JavaScript', OCR_JS, fn], capture_output=True, text=True, timeout=120)
        if r.returncode != 0: raise RuntimeError(r.stderr.strip()[:200] or '识别失败')
        return json.loads(r.stdout or '[]')
    finally:
        try: os.unlink(fn)
        except Exception: pass
JOBS = os.path.expanduser('~/AI生产系统/jobs')
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_GET(s):
        u = urllib.parse.urlparse(s.path); q = urllib.parse.parse_qs(u.query)
        if u.path == '/ping': return s.reply(200, b'ok', 'text/plain')
        if u.path.startswith('/svc/'): return s.svc(u, lambda k: (q.get(k) or [''])[0])
        if u.path == '/ov/list': return s.reply(200, json.dumps(ov_list((q.get('code') or [''])[0]), ensure_ascii=False).encode(), 'application/json')
        if u.path == '/ov/file':
            code = (q.get('code') or [''])[0]; p = (q.get('p') or [''])[0]; d = ov_dir(code, p)
            if not code.isalnum() or not all(c.isdigit() or c == '.' for c in p) or not os.path.exists(d + '/meta.json'): return s.reply(404, b'none', 'text/plain')
            m = json.load(open(d + '/meta.json')); f = d + '/' + m['mesh']; return s.reply(200, open(f, 'rb').read(), 'application/octet-stream')
        code = (q.get('code') or [''])[0]; p = (q.get('p') or [''])[0]; fmt = (q.get('fmt') or ['step'])[0]
        if not code.isalnum() or not all(c.isdigit() or c == '.' for c in p) or fmt not in ('step', 'igs', 'step203'): return s.reply(400, '参数不对'.encode(), 'text/plain; charset=utf-8')
        try:
            mt = int(os.path.getmtime('%s/%s/inst.json' % (os.environ['RK_D'], code))) + sum(int(x.get('ts', 0)) + (7 if x.get('xf') else 0) for x in ov_list(code))
            d = '%s/%s/%d' % (CACHE, code, mt); os.makedirs(d, exist_ok=True); f = '%s/%s' % (d, p or 'root')
            with LOCK:
                if not os.path.exists(f + '.' + fmt):
                    if not gen_cad.make(code, p, f): return s.reply(404, '这一项没有三维实体'.encode(), 'text/plain; charset=utf-8')
            b = open(f + '.' + fmt, 'rb').read(); return s.reply(200, b, 'application/step' if fmt.startswith('step') else 'application/iges')
        except Exception as e: return s.reply(500, ('生成失败：%s' % e).encode(), 'text/plain; charset=utf-8')
    def do_POST(s):
        u = urllib.parse.urlparse(s.path); q = urllib.parse.parse_qs(u.query); g = lambda k: (q.get(k) or [''])[0]
        if u.path.startswith('/svc/'): return s.svc(u, g)
        code, p = g('code'), g('p')
        if not code.isalnum() or not p or not all(c.isdigit() or c == '.' for c in p): return s.reply(400, '参数不对'.encode(), 'text/plain; charset=utf-8')
        d = ov_dir(code, p); n = int(s.headers.get('content-length') or 0); body = s.rfile.read(n) if n else b''
        try:
            if u.path == '/ov/upload':
                fmt = g('fmt').lower().lstrip('.')
                if fmt not in ('step', 'stp', 'igs', 'iges', 'stl', 'obj', 'glb'): return s.reply(400, '只支持 STEP/IGES/STL/OBJ/GLB'.encode(), 'text/plain; charset=utf-8')
                if len(body) < 50: return s.reply(400, '文件是空的'.encode(), 'text/plain; charset=utf-8')
                tmp = d + '.new'; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
                open('%s/orig.%s' % (tmp, fmt), 'wb').write(body); mesh = 'orig.' + fmt
                if fmt in MESHABLE:
                    with LOCK: to_stl('%s/orig.%s' % (tmp, fmt), fmt, tmp + '/mesh.stl')
                    mesh = 'mesh.stl'
                json.dump({'fmt': fmt, 'name': g('name')[:120], 'mesh': mesh, 'ts': int(time.time()), 'by': g('by')[:40], 'xf': None, 'size': len(body)}, open(tmp + '/meta.json', 'w'), ensure_ascii=False)
                shutil.rmtree(d, ignore_errors=True); os.makedirs(os.path.dirname(d), exist_ok=True); os.rename(tmp, d)
                return s.reply(200, json.dumps({'ok': True, 'mesh': mesh}).encode(), 'application/json')
            if u.path == '/ov/xf':
                m = json.load(open(d + '/meta.json')); m['xf'] = json.loads(body)['xf']; m['ok'] = True; json.dump(m, open(d + '/meta.json', 'w'), ensure_ascii=False)
                return s.reply(200, b'{"ok":true}', 'application/json')
            if u.path == '/ov/del':
                if os.path.isdir(d): os.makedirs(OV + '/_deleted', exist_ok=True); shutil.move(d, '%s/_deleted/%s_%s_%d' % (OV, code, p, int(time.time())))
                return s.reply(200, b'{"ok":true}', 'application/json')
        except Exception as e: return s.reply(500, ('处理失败：%s' % e).encode(), 'text/plain; charset=utf-8')
        return s.reply(404, b'no', 'text/plain')
    def svc(s, u, g):
        n = int(s.headers.get('content-length') or 0); body = s.rfile.read(n) if n else b''
        J = lambda o, c=200: s.reply(c, json.dumps(o, ensure_ascii=False).encode(), 'application/json')
        try:
            if u.path == '/svc/ocr':
                if len(body) < 100: return J({'error': '图片是空的'}, 400)
                ext = (g('ext') or 'jpg').lower()[:5]
                with LOCK: lines = ocr(body, ext)
                return J({'lines': lines})
            if u.path.startswith('/svc/proj/'):
                sys.path.insert(0, os.path.expanduser('~/AI生产系统/pipe')); import rkpipe
                return J(*rkpipe.handle(u.path[len('/svc/proj/'):], g, body))
        except Exception as e: return J({'error': str(e)[:300]}, 500)
        return J({'error': 'no'}, 404)
    def reply(s, code, b, ct):
        s.send_response(code); s.send_header('content-type', ct); s.send_header('content-length', str(len(b))); s.end_headers(); s.wfile.write(b)
http.server.ThreadingHTTPServer(('127.0.0.1', 8791), H).serve_forever()
