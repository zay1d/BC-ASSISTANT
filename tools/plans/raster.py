"""SVG подложки -> PNG: тонкие линии, белый фон, серые стены. Usage: raster.py outdir floor [ppm]"""
import sys, os, re, json, subprocess, io
import numpy as np
from PIL import Image
out, floor = sys.argv[1], sys.argv[2]
PPM = float(sys.argv[3]) if len(sys.argv) > 3 else 56
SS = 2                                             # суперсэмплинг
CH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
d = json.load(open(f'{out}/f{floor}.json'))
W = round(d['w_m'] * PPM); H = round(d['h_m'] * PPM)
s = open(f'{out}/f{floor}.svg', encoding='utf-8').read()
m = re.search(r'viewBox="0 0 (\d+) (\d+)"', s); vw, vh = int(m.group(1)), int(m.group(2))
unit = vw / (W * SS)                               # единиц viewBox на 1 px суперсэмпла
lw = 1.5 * unit
s = re.sub(r'stroke-width: \d+(\.\d+)?;', 'stroke-width: %.1f;' % lw, s)
def _tone(m):                                      # единый тон: заливки стен/колонн и линии одинаковые на всех этажах
    kind, hx = m.group(1), m.group(2)
    lum = max(int(hx[i:i + 2], 16) for i in (0, 2, 4)) / 255
    if lum < 0.3: return m.group(0)
    return '%s: %s;' % (kind, '#ffffff' if kind == 'fill' else '#dcdcdc')
s = re.sub(r'\b(fill|stroke): #([0-9a-fA-F]{6});', _tone, s)
s = re.sub(r'fill-opacity: 0\.\d+;', 'fill-opacity: 1.000;', s)   # полупрозрачные заливки стен -> тот же тон
s = re.sub(r'<svg ([^>]*?)width="[^"]*" height="[^"]*"', r'<svg \1width="%d" height="%d"' % (W * SS, H * SS), s, count=1)
tmp = f'{out}/png/_f{floor}.svg'; open(tmp, 'w', encoding='utf-8').write(s)
html = f'{out}/png/_f{floor}.html'
open(html, 'w').write(f'<!doctype html><body style="margin:0;background:#000;overflow:hidden"><img src="_f{floor}.svg" style="display:block;width:{W*SS}px;height:{H*SS}px">')
raw = f'{out}/png/_f{floor}.png'
subprocess.run([CH, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=1', f'--window-size={W*SS},{H*SS}', f'--screenshot={raw}', 'file://' + html], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=600)
im = Image.open(raw).convert('RGB')
assert im.size == (W * SS, H * SS), im.size
a = np.asarray(im).astype(np.float32)
lum = a.max(axis=2)                                # яркость на чёрном фоне: любая цветная линия = линия
im2 = Image.fromarray(lum.astype(np.uint8), 'L').resize((W, H), Image.LANCZOS)
g = np.asarray(im2).astype(np.float32) / 255.0
g = np.clip(g * 1.2, 0, 1) ** 0.85                 # тонкие линии чётче после уменьшения
res = 255 - g * 188                                # линии и стены -> графит (#434343), фон -> белый
res = np.round(res / 17) * 17                      # 16 уровней серого: PNG сильно меньше
Image.fromarray(np.clip(res, 0, 255).astype(np.uint8), 'L').save(f'{out}/png/f{floor}.png', optimize=True)
for f in (tmp, html, raw): os.remove(f)
d['w'] = W; d['h'] = H; d['ppm'] = PPM
json.dump(d, open(f'{out}/f{floor}.json', 'w'))
print(floor, W, H, os.path.getsize(f'{out}/png/f{floor}.png') // 1024, 'KB')
