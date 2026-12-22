"""本厂专用规则的唯一入口。公开代码不写任何客户、项目代号或审定数值。

私有内容放在 projects/_cfg（不入库）：
  site.json              {"projects": {"代号": {"family": "空冷器", "drawing_grade": true, ...}}}
  patches/site_hooks.py  可选。按名字提供函数，处理个别项目已签审的特例
没有私有配置时全部按通用规则运行。
"""
import importlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

CFG = Path(os.environ.get('RK_SITE_CFG') or Path(__file__).resolve().parents[1]/'projects/_cfg')


@lru_cache(maxsize=None)
def _projects():
    f = CFG/'site.json'
    return json.loads(f.read_text(encoding='utf8')).get('projects', {}) if f.is_file() else {}


def rule(code, key, default=None):
    """项目级开关。code 可以是项目代号，也可以是以“代号-”开头的零件编号或文件名。"""
    rows = _projects()
    name = str(code or '')
    row = rows.get(name) or rows.get(name.split('-', 1)[0]) or {}
    return row.get(key, default)


def setting(key, default=None):
    """本机设置，写在 site.json 顶层，例如历史图库位置。"""
    f = CFG/'site.json'
    return json.loads(f.read_text(encoding='utf8')).get(key, default) if f.is_file() else default


def library():
    """历史图库目录：环境变量 SX_LIB 优先，其次本机设置。"""
    return os.environ.get('SX_LIB') or os.path.expanduser(setting('drawing_library', '~/drawing-library'))


def codes(key, value=True):
    return tuple(c for c, row in _projects().items() if row.get(key) == value)


@lru_cache(maxsize=None)
def _hooks():
    folder = CFG/'patches'
    if not (folder/'site_hooks.py').is_file():
        return None
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
    return importlib.import_module('site_hooks')


def hook(name, *args, default=None, **kw):
    """调用私有特例。没有对应函数时返回 default，特例自身出错照常抛出，不得静默跳过。"""
    module = _hooks()
    fn = getattr(module, name, None) if module else None
    return default if fn is None else fn(*args, **kw)


def data(name, default=None):
    f = CFG/name
    return json.loads(f.read_text(encoding='utf8')) if f.is_file() else default
