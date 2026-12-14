#!/usr/bin/env python3
"""个人规则体检：哪些该留、哪些该改、哪些该删。只报告，不自动改。

用法:
  python3 tools/review-rules.py                # 默认：只跟上游比对，不联网
  python3 tools/review-rules.py --hits         # 额外查路由当前连接里命中了哪些个人规则
  python3 tools/review-rules.py --dns          # 可选：加做 DNS 复核（慢，且 CDN 域名会误报）

检查项:
  1. 上游已覆盖  个人规则与上游清单指向一致 → 可以退休
  2. 上游冲突    个人规则与上游清单指向不一致 → 保留（你优先），但要知情
  3. 被抢占      个人规则被更靠前的 private/reject 盖住 → 永远不生效
  4. 当前命中    （--hits）路由 /connections 里实际命中情况
  5. 失效域名    （--dns，默认关闭）DNS 复核 NXDOMAIN / 无解析记录

默认不联网：全量 DNS 探测慢且噪音大（Steam CDN 域名经常阶段性无解析记录），
判断规则是否还有必要，跟上游清单比对就够了。
"""
import argparse
import concurrent.futures
import json
import os
import ssl
import sys
import urllib.parse
import urllib.request
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUAL = os.path.join(ROOT, 'manual', 'manual-rules.yaml')
SPEC = os.path.join(ROOT, 'spec.yaml')
CLASH = os.path.join(ROOT, 'clash')
DOH = 'https://dns.alidns.com/resolve'
API = 'http://192.168.124.2:9090'

# 路由 API 在内网，必须绕过代理
NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def load_list(fname):
    suf, plain = set(), set()
    path = os.path.join(CLASH, fname)
    if not os.path.exists(path):
        return suf, plain
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line.startswith('- '):
            continue
        v = line[2:].strip().strip("'\"")
        (suf if v.startswith('+.') else plain).add(v.lower())
    return suf, plain


def covered(domain, suf, plain):
    d = domain.lower()
    if d in plain or d in suf:
        return True
    parts = d.split('.')
    return any('.'.join(parts[i:]) in suf for i in range(1, len(parts)))


def doh(name, endpoint=DOH):
    url = f'{endpoint}?{urllib.parse.urlencode({"name": name, "type": "A"})}'
    req = urllib.request.Request(url, headers={'accept': 'application/dns-json'})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=8, context=ctx) as r:
            d = json.loads(r.read().decode())
    except Exception as e:
        return f'查询失败({type(e).__name__})'
    status = d.get('Status')
    if status == 3:
        return 'NXDOMAIN'
    if status == 0:
        ans = [a for a in d.get('Answer', []) if a.get('type') in (1, 5)]
        return 'OK' if ans else '无解析记录'
    return f'status={status}'


def fetch_hits(secret):
    req = urllib.request.Request(f'{API}/connections',
                                 headers={'Authorization': 'Bearer ' + secret})
    with NO_PROXY_OPENER.open(req, timeout=15) as r:
        return json.loads(r.read().decode()).get('connections') or []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dns', action='store_true', help='加做 DNS 复核（默认关闭）')
    ap.add_argument('--no-dns', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--hits', action='store_true')
    ap.add_argument('--doh', default=DOH, help='DoH 端点，默认阿里 DNS')
    ap.add_argument('--proxy', default=os.environ.get('MYRULES_PROXY', ''),
                    help='DoH 走代理（一般不需要，阿里 DoH 直连即可）')
    args = ap.parse_args()

    if args.proxy:
        for k in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY'):
            os.environ[k] = args.proxy

    manual = yaml.safe_load(open(MANUAL, encoding='utf-8'))
    spec = yaml.safe_load(open(SPEC, encoding='utf-8'))
    rules = manual['manual_rules']
    base = {n: load_list(c['file']) for n, c in spec['base'].items()}

    report = {'可退休': [], '上游冲突': [], '被抢占': [], '当前命中': [], '失效': []}

    # 1) DNS：并发查询
    dns_status = {}
    if args.dns:
        targets = sorted({r['rule'].split(',')[1].lower() for r in rules
                          if r['rule'].split(',')[0] in ('DOMAIN', 'DOMAIN-SUFFIX')})
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            for dom, st in zip(targets, ex.map(lambda d: doh(d, args.doh), targets)):
                dns_status[dom] = st

    for item in rules:
        rule, group = item['rule'], item['group']
        kind, _, value = rule.partition(',')
        if kind not in ('DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD'):
            continue
        dom = value.lower()

        st = dns_status.get(dom)
        if st and st != 'OK':
            report['失效'].append((rule, st))

        # 2/3) 上游覆盖与冲突
        if kind != 'DOMAIN-KEYWORD':
            hit = {n: covered(dom, *base[n]) for n in ('reject', 'gfw', 'direct', 'proxy')}
            if hit['direct'] and group in ('DIRECT', '🇨🇳 直连'):
                report['可退休'].append((rule, '上游 direct 已覆盖且指向一致'))
            elif hit['proxy'] and group == '🌍 全球代理':
                report['可退休'].append((rule, '上游 proxy 已覆盖且指向一致'))
            elif hit['reject'] and group == '🛑 广告拦截':
                report['可退休'].append((rule, '上游 reject 已覆盖且指向一致'))
            else:
                for n, g in (('direct', '🇨🇳 直连'), ('proxy', '🌍 全球代理'), ('reject', '🛑 广告拦截')):
                    if hit[n] and group != g:
                        report['上游冲突'].append((rule, f'上游 {n} 也命中（指向 {g}），以你的规则为准'))

        # 4) 被抢占
        if kind == 'DOMAIN-SUFFIX' and item.get('position') != 'after-direct':
            for n in ('private', 'reject'):
                if covered(dom, *base[n]):
                    report['被抢占'].append((rule, f'被更靠前的 {n} 清单盖住，永远不生效'))

    # 5) 当前命中
    if args.hits:
        secret_path = os.path.join(ROOT, '.clash_secret')
        if not os.path.exists(secret_path):
            print('缺少 .clash_secret，跳过 --hits')
        else:
            secret = open(secret_path, encoding='utf-8').read().strip()
            try:
                conns = fetch_hits(secret)
            except Exception as e:
                print(f'路由 API 不可达: {e}')
                conns = []
            payload = {r['rule'].split(',')[1].lower(): r for r in rules if r['rule'].startswith('DOMAIN')}
            seen = set()
            for c in conns:
                m = c.get('metadata') or {}
                host = (m.get('host') or m.get('sniffHost') or '').lower()
                if not host:
                    continue
                for dom, item in payload.items():
                    if (host == dom or host.endswith('.' + dom)) and (dom, host) not in seen:
                        seen.add((dom, host))
                        report['当前命中'].append((item['rule'], host, (c.get('chains') or [''])[0]))

    total = sum(len(v) for v in report.values())
    for k, items in report.items():
        if not items:
            continue
        print(f'\n== {k}（{len(items)}）==')
        for it in items:
            print('  ' + ' | '.join(str(x) for x in it))
    print(f'\n个人规则 {len(rules)} 条，发现 {total} 项待处理' if total else f'\n个人规则 {len(rules)} 条，无待处理项')
    return 0


if __name__ == '__main__':
    sys.exit(main())
