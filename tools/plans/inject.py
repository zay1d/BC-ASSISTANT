"""Подставляет новый window.BUILDING в leasing-crm-v2.html. Usage: inject.py html building.json"""
import sys, json
html, bj = sys.argv[1], sys.argv[2]
s = open(html, encoding='utf-8').read()
lines = s.split('\n')
idx = [i for i, l in enumerate(lines) if l.startswith('<script>window.BUILDING=')]
assert len(idx) == 1, idx
data = open(bj, encoding='utf-8').read()
json.loads(data)
lines[idx[0]] = '<script>window.BUILDING=' + data.replace('</', '<\\/') + '</script>'
open(html, 'w', encoding='utf-8').write('\n'.join(lines))
print('injected at line', idx[0] + 1, 'html bytes', len('\n'.join(lines).encode()))
