"""启动器专用。仅从本机读取凭据，不将凭据写入服务参数或页面。"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from http.client import HTTPConnection


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def config(folder):
    cred = folder/'launcher.cred'
    stat = cred.stat()
    if cred.is_symlink() or not cred.is_file() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise ValueError('启动器凭据须为本机用户私有')
    data = json.loads(cred.read_bytes())
    token = json.loads((folder/'loader.json').read_bytes())['node_token']
    secret, uid = data['secret'], data['admin_id']
    if (not token or type(uid) is not int or uid <= 0
            or not re.fullmatch('[a-f0-9]{64}',secret) or secret == token):
        raise ValueError('启动器未配置')
    return token, secret, uid


def main(action):
    token, secret, uid = config(Path(__file__).resolve().parents[1])
    if action == 'binding':
        print(sha(sha(token)+':'+secret+':'+str(uid)),uid)
    elif action == 'code':
        # 直连回环地址，不使用系统代理，不跟随重定向。
        client = HTTPConnection('127.0.0.1',8789,timeout=8)
        try:
            client.request('POST','/api/node/local-code',b'{}',
                           {'Authorization':'Bearer '+token,'X-Launcher-Secret':secret})
            response = client.getresponse()
            if response.status == 200:
                code = json.load(response)['code']
                if re.fullmatch('[A-Za-z0-9]{24,48}',code):
                    print(code)
        finally:
            client.close()


if __name__ == '__main__':
    main(sys.argv[1])
