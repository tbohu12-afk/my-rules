#!/usr/bin/env python3
"""误分流巡检：只报告，绝不自动改规则。

用法:
  python3 tools/inspect-misroute.py              # 报告
  python3 tools/inspect-misroute.py --json

判定:
  A. 走了代理，但目标 IP 在中国大陆段      → 很可能该直连
  B. 走了直连，但域名命中 gfw/proxy 清单    → 很可能该代理
  C. 被 REJECT，但域名命中 direct 清单      → 很可能被误拦（v1 抖音卡顿那类）

数据源: 路由 clash API /connections（当前活跃连接）
"""
import argparse
import ipaddress
import json
import os
import sys
import urllib.request
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'spec.yaml')
CLASH = os.path.join(ROOT, 'clash')
API = 'http://192.168.124.2:9090'


def load_domains(fname):
    suf, plain = set(), set()
    path = os.path.join(CLASH, fname)
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line.startswith('- '):
            continue
        v = line[2:].strip().strip("'\"")
        (suf if v.startswith('+.') else plain).add(v.lower())
    return suf, plain


def load_cn_nets():
    nets = []
    path = os.path.join(CLASH, 'cncidr.txt')
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if line.startswith('- '):
            v = line[2:].strip().strip("'\"")
            try:
                nets.append(ipaddress.ip_network(v))
            except ValueError:
                pass
    return nets


def covered(domain, suf, plain):
    d = domain.lower()
    if d in plain or d in suf:
        return True
    parts = d.split('.')
    return any('.'.join(parts[i:]) in suf for i in range(1, len(parts)))


def is_cn(ip, nets):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.version != 4:
        return False
    return any(addr in n for n in nets)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    secret = open(os.path.join(ROOT, '.clash_secret')).read().strip()
    req = urllib.request.Request(f'{API}/connections',
                                 headers={'Authorization': f'Bearer {secret}'})
    with urllib.request.urlopen(req, timeout=20) as r:
        conns = json.loads(r.read().decode()).get('connections') or []

    spec = yaml.safe_load(open(SPEC, encoding='utf-8'))
    base = {n: c['file'] for n, c in spec['base'].items()}
    direct = load_domains(base['direct'])
    proxy = load_domains(base['proxy'])
    gfw = load_domains(base['gfw'])
    cn_nets = load_cn_nets()

    found = {'该直连': [], '该代理': [], '疑似误拦': []}
    seen = set()
    for c in conns:
        m = c.get('metadata') or {}
        host = (m.get('host') or m.get('sniffHost') or '').strip().lower()
        ip = m.get('destinationIP') or ''
        chains = c.get('chains') or []
        if not host or not chains:
            continue
        out = chains[0]
        total = (c.get('download') or 0) + (c.get('upload') or 0)
        key = (host, out)
        if key in seen:
            continue
        seen.add(key)

        if out not in ('DIRECT', 'REJECT') and ip and is_cn(ip, cn_nets):
            found['该直连'].append({'host': host, 'ip': ip, 'out': out, 'bytes': total})
        elif out == 'DIRECT' and (covered(host, *gfw) or covered(host, *proxy)):
            found['该代理'].append({'host': host, 'ip': ip, 'bytes': total})
        elif out == 'REJECT' and covered(host, *direct):
            found['疑似误拦'].append({'host': host, 'ip': ip, 'bytes': total})

    if args.json:
        print(json.dumps(found, ensure_ascii=False, indent=2))
        return 0

    for k, items in found.items():
        print(f'\n== {k}（{len(items)}）==')
        for it in sorted(items, key=lambda x: -x['bytes'])[:30]:
            print(f"  {it['host']:45s} {it.get('ip', ''):16s} {it.get('out', 'DIRECT'):12s} {it['bytes'] // 1024}KB")
    total = sum(len(v) for v in found.values())
    print(f'\n活跃连接 {len(conns)} 条，可疑 {total} 项。确认后用 add-rule.py 加规则。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
