"""生成出图细字体 SXThin.ttf(RJ 12-12：字体要纤细清晰)：macOS 黑体-简 细体(Heiti SC Light) + 从 Arial Unicode 补 ↧ ⌀ 字形。
字体由本机系统字体派生，不能分发，不进仓库；新机器上运行一次：
  cadenv/bin/python3 pipe/mkfont.py   → pipe/fonts/SXThin.ttf，并复制到 /Library/Fonts，重建 ezdxf 字体缓存"""
import os, shutil
from fontTools.ttLib import TTCollection, TTFont
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, 'fonts', 'SXThin.ttf')
base = TTCollection('/System/Library/Fonts/STHeiti Light.ttc').fonts[1]          # [1] = Heiti SC Light(简体)
base['cmap'].tables = [t for t in base['cmap'].tables if t.platformID == 0]   # Mac 编码子表重新编译会溢出，只留 Unicode
src = TTFont('/Library/Fonts/Arial Unicode.ttf'); k = base['head'].unitsPerEm / src['head'].unitsPerEm
sc = src.getBestCmap(); sgs = src.getGlyphSet(); go = list(base.getGlyphOrder()); glyf = base['glyf']
for ch in '↧⌀':
    gn = sc[ord(ch)]; new = 'sx%04x' % ord(ch); pen = TTGlyphPen(None); sgs[gn].draw(TransformPen(pen, (k, 0, 0, k, 0, 0)))
    go.append(new); glyf.glyphs[new] = pen.glyph(); base['hmtx'].metrics[new] = (int(src['hmtx'][gn][0] * k), 0)
    if 'vmtx' in base: base['vmtx'].metrics[new] = (base['head'].unitsPerEm, 0)
    base['cmap'].tables[0].cmap[ord(ch)] = new
base.setGlyphOrder(go); glyf.glyphOrder = go
if 'post' in base: base['post'].formatType = 3.0
for rec in base['name'].names:
    if rec.nameID in (1, 4, 6, 16): rec.string = {1: 'SX Thin', 4: 'SX Thin', 6: 'SXThin', 16: 'SX Thin'}[rec.nameID]
os.makedirs(os.path.dirname(OUT), exist_ok=True); base.save(OUT); shutil.copy(OUT, '/Library/Fonts/SXThin.ttf')
from ezdxf.fonts import fonts; fonts.build_system_font_cache(); print('ok', OUT)
