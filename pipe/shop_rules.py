"""本厂默认做法的硬检查。规矩写在 knowledge/shop-defaults.md，这里只负责拦。
对着 book.json 查，列出不符合的件。返回空列表才算过。只看能明确判断的，拿不准的不报。"""
import re

STEEL = 7.85e-6
RIVET = re.compile(r'焊接?螺母|螺母|螺栓|螺钉|垫圈|管座|接地|接头')


def nums(s):
    return [float(x) for x in re.findall(r'\d+(?:\.\d+)?', str(s or ''))]


def odd(o):
    """规格里有小数点后三位的数，多半是折弯后的外包。英制板厚（1/16 英寸的整数倍）不算"""
    v = re.findall(r'\d+\.\d{3,}', str(o.get('sp2') or o.get('sp') or ''))
    return any(abs(float(x)/25.4*16-round(float(x)/25.4*16)) > .01 for x in v)


def walk(o):
    yield o
    for k in o.get('kids') or []:
        yield from walk(k)


def box(o):
    """外包长、宽、厚。取不到返回 None"""
    v = [o.get('dim_l'), o.get('dim_w'), o.get('thickness') or o.get('dim_h')]
    if not all(isinstance(x, (int, float)) and x > 0 for x in v):
        m = re.search(r'(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)', str(o.get('sp2') or o.get('sp') or ''))
        if not m:
            return None
        v = [float(x) for x in m.groups()]
    return sorted(map(float, v), reverse=True)


def made(o):
    return o.get('k') == 'part' and (o.get('rt') or [''])[0] not in ('STD', 'PURCH', 'OUTS') and (o.get('cat') or '') not in ('标准件', '外购件')


def is_bar_frame(o):
    """厚板大开口的窄边框：外包按实心板算重，实际不到四成"""
    if re.search('棉|泡沫|橡胶|塑|EN AW|FR\\d|木', '%s %s' % (o.get('n'), o.get('material'))) or 'BEND' in (o.get('rt') or []):
        return False
    b, kg = box(o), o.get('uw')
    if not b or not kg:
        return False
    l, w, t = b
    if odd(o):
        return False                                        # 折弯后的外包，不是板料规格
    return 12 <= t <= 60 and w >= 250 and kg < .4*l*w*t*STEEL


def check(book):
    out, tree = [], book.get('tree') or {}
    for o in walk(tree):
        tag, rt = '件 %s %s' % (o.get('p') or '总成', o.get('n') or ''), o.get('rt') or []
        kids = o.get('kids') or []
        if made(o):
            if not [x for x in rt if x not in ('REVIEW', 'QC')]:
                out.append(tag+' · 工艺路线没写。锁下料的件也要写完整做法，锁只管不放行')
            if not str(o.get('rw') or '').strip() and not o.get('ro'):
                out.append(tag+' · 工艺说明没写（怎么下料、怎么折、怎么焊、孔什么时候加工）')
            if odd(o):
                out.append(tag+' · 规格写成了成形后的外包尺寸 %s，要写板料厚度和展开长宽' % (o.get('sp2') or o.get('sp')))
            if is_bar_frame(o) and 'SAW' not in rt:
                out.append(tag+' · 厚窄边框要用冷拉扁钢锯床下料、四根拼焊、磨平校平后钻攻，不许整板掏空')
            if re.search('把手|拉手', str(o.get('n'))) and re.search('圆钢|Φ|Ø', '%s %s %s' % (o.get('n'), o.get('sp'), o.get('sp2'))) and 'BEND' not in rt:
                out.append(tag+' · 弯圆钢把手漏了折弯')
        if 'WELD' in rt and kids:
            real = [k for k in kids if k.get('c') != 'raw' or k.get('k') == 'part']
            if re.search('盖|条组', str(o.get('n'))) and len(real) == 1 and float(real[0].get('q') or 1) == 1 and not real[0].get('kids'):
                out.append(tag+' · 只有一块板，不需要焊接')
            tubes = sum(float(k.get('tq') or k.get('q') or 0) for k in kids if re.search('管', str(k.get('n'))) and not RIVET.search(str(k.get('n'))) and '板' not in str(k.get('n')))
            if tubes >= 100 and not {'EXPAND', 'LEAK', 'WELD2', 'PAINT', 'SEAL'} <= set(rt):
                out.append(tag+' · 管束机壳的路线不全，要有喷漆、穿管胀管、气密、补焊、密封')
    return out
