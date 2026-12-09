"""Террасы входят в GLA прилегающего помещения (решение 09.12.2026).
Usage: terraces.py building.json [--dry]
Каждая терраса (aux с kind != 'corridor') переносится в соседний офис: office.terr=[{id,area,poly}],
office.area увеличивается на площадь террасы. Сосед — офис с самой длинной общей границей с террасой.
Если терраса почти поровну примыкает к двум офисам (вторая граница >= 70 % первой), она делится пополам
поперёк длинной стороны — так же, как в DWG разделены террасы 6-го и 11-го этажей.
Повторный запуск ничего не меняет (террас в aux уже нет)."""
import sys, json, math
from shapely.geometry import Polygon, LineString
from shapely.ops import split

path = sys.argv[1]; dry = '--dry' in sys.argv
B = json.load(open(path, encoding='utf-8'))
moved = 0

def attach(f, o, tid, area, poly):
    print('этаж %s: терраса %s %.2f м² -> %s: %.2f + %.2f = %.2f м²' % (f['floor'], tid, area, o['id'], o['area'], area, round(o['area'] + area, 2)))
    o.setdefault('terr', []).append({'id': tid, 'area': round(area, 2), 'poly': [[round(x, 1), round(y, 1)] for x, y in poly]})
    o['area'] = round(o['area'] + area, 2)

for f in B['floors']:
    ppm = f.get('ppm', 64)
    offs = [(o, Polygon(o['poly'], o.get('holes') or []).buffer(0).buffer(0.45 * ppm)) for o in f['offices']]
    shared = lambda t: sorted(((t.exterior.intersection(p).length / ppm, i) for i, (o, p) in enumerate(offs)), reverse=True)
    keep = []
    for a in f.get('aux', []):
        if a['kind'] == 'corridor': keep.append(a); continue
        t = Polygon(a['poly']).buffer(0)
        sh = shared(t)
        if not sh or sh[0][0] < 0.3:
            print('этаж %s: терраса %s (%.2f м²) — соседнее помещение не найдено, оставлена отдельно' % (f['floor'], a.get('id'), a['area']))
            keep.append(a); continue
        tid = a.get('id', '')
        if len(sh) > 1 and sh[1][0] >= 0.7 * sh[0][0]:
            # делим пополам поперёк длинной стороны
            r = list(t.minimum_rotated_rectangle.exterior.coords)[:4]
            e = [(math.dist(r[i], r[(i + 1) % 4]), i) for i in range(4)]
            i = max(e)[1]; ux, uy = r[(i + 1) % 4][0] - r[i][0], r[(i + 1) % 4][1] - r[i][1]
            n = math.hypot(ux, uy); ux, uy = ux / n, uy / n
            c = t.centroid; L = 10 * n
            parts = [g for g in split(t, LineString([(c.x + uy * L, c.y - ux * L), (c.x - uy * L, c.y + ux * L)])).geoms if g.area > 1]
            if len(parts) == 2:
                tot = sum(g.area for g in parts)
                for g in parts:
                    j = shared(g)[0][1]
                    attach(f, offs[j][0], tid, a['area'] * g.area / tot, list(g.exterior.coords)[:-1])
                print('    (терраса %s разделена пополам между двумя помещениями)' % tid)
                moved += 1; continue
        attach(f, offs[sh[0][1]][0], tid, a['area'], a['poly'])
        moved += 1
    f['aux'] = keep
print('перенесено террас:', moved, '| GLA:', round(sum(o['area'] for f in B['floors'] for o in f['offices']), 2))
if not dry and moved:
    json.dump(B, open(path, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
