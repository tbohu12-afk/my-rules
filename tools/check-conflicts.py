#!/usr/bin/env python3
"""my-rules v2 体检：防止规则再次腐化。

用法:  python3 tools/check-conflicts.py [--json]

检查项（任何一项失败都返回非 0）:
  1. 顺序断言：顶层手工规则在所有 RULE-SET 之前；after-direct 手工规则紧跟 base-direct；
     reject/gfw 在 direct 之前；direct 在所有业务分组之前；业务分组在 proxy 之前
  2. 抢占：顶层手工规则是否被更靠前的 base 清单（private/reject）覆盖
  3. 关键字误伤：仍处在顶层（direct 之前）的 DOMAIN-KEYWORD 命中 direct 清单多少域名
  4. 清单重叠：direct/proxy/reject/gfw 之间的重叠必须被规则顺序明确仲裁（否则 FAIL）
  5. 清单健康：空清单、格式（首行 payload:）、条目数
  6. 冗余：spec 里 unused 列出的文件必须确实没被引用；重复的 mrs 不得同时引用
"""
import json
import os
import sys
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'spec.yaml')
MANUAL = os.path.join(ROOT, 'manual', 'manual-rules.yaml')
RULES = os.path.join(ROOT, 'openclash', 'rules.yaml')
PROVIDERS = os.path.join(ROOT, 'openclash', 'rule-providers.yaml')
CLASH = os.path.join(ROOT, 'clash')

problems, warnings = [], []


def add(sev, code, msg):
    (problems if sev == 'FAIL' else warnings).append({'level': sev, 'code': code, 'msg': msg})


def load_list(fname):
    """读 clash-rules 的 YAML payload 清单，返回 (suffix集合, plain集合, 条目数, 合法?)"""
    path = os.path.join(CLASH, fname)
    if not os.path.exists(path):
        return set(), set(), 0, False
    suf, plain, n = set(), set(), 0
    with open(path, encoding='utf-8', errors='ignore') as f:
        first = f.readline().strip()
        ok = first == 'payload:'
        for line in f:
            line = line.strip()
            if not line.startswith('- '):
                continue
            v = line[2:].strip().strip("'\"")
            n += 1
            if v.startswith('+.'):
                suf.add(v[2:].lower())
            else:
                plain.add(v.lower())
    return suf, plain, n, ok


def covered(domain, suf, plain):
    d = domain.lower()
    if d in plain or d in suf:
        return True
    parts = d.split('.')
    for i in range(1, len(parts)):
        if '.'.join(parts[i:]) in suf:
            return True
    return False


def main():
    spec = yaml.safe_load(open(SPEC, encoding='utf-8'))
    manual = yaml.safe_load(open(MANUAL, encoding='utf-8'))
    rules = yaml.safe_load(open(RULES, encoding='utf-8'))['rules']
    providers = yaml.safe_load(open(PROVIDERS, encoding='utf-8'))['rule-providers']

    # —— 1. 顺序断言 ——
    def idx(prefix):
        return next((i for i, r in enumerate(rules) if r.startswith(f'RULE-SET,{prefix}')), -1)

    first_ruleset = next((i for i, r in enumerate(rules) if r.startswith('RULE-SET')), len(rules))
    i_direct = idx('base-direct')
    i_reject, i_gfw, i_proxy = idx('base-reject'), idx('base-gfw'), idx('base-proxy')
    biz_idx = [i for i, r in enumerate(rules) if r.startswith('RULE-SET,biz-')]

    top_manual, late_manual = [], []
    for i, r in enumerate(rules):
        if not r.startswith('DOMAIN'):
            continue
        if i < first_ruleset:
            top_manual.append((i, r))
        elif i_direct < i < (min(biz_idx) if biz_idx else len(rules)):
            late_manual.append((i, r))
        else:
            add('FAIL', 'order-manual', f'手工规则位置非法（既不在顶层也不在 direct 之后）: {r}')

    for name, i in (('base-reject', i_reject), ('base-direct', i_direct), ('base-proxy', i_proxy)):
        if i < 0:
            add('FAIL', 'order-missing', f'{name} 未出现在 rules 中')
    if i_reject >= 0 and i_direct >= 0 and i_reject > i_direct:
        add('FAIL', 'order-reject', 'reject 排在 direct 之后，国内域名可能被广告清单拦掉')
    if i_gfw >= 0 and i_direct >= 0 and i_gfw > i_direct:
        add('WARN', 'order-gfw', 'gfw 排在 direct 之后，已失去「明确被墙优先」的作用')
    if biz_idx and i_direct > min(biz_idx):
        add('FAIL', 'order-direct', 'direct 排在业务分组之后，业务分类会抢走国内直连')
    if biz_idx and i_proxy < max(biz_idx):
        add('FAIL', 'order-proxy', 'proxy 排在业务分组之前，业务分组将失效')

    # —— 2/3. 手工规则被抢占 + 关键字误伤 ——
    lists = {name: load_list(cfg['file']) for name, cfg in spec['base'].items()}
    early = [n for n in ('private', 'reject') if n in spec['base']]
    for item in manual['manual_rules']:
        rule = item['rule']
        kind, _, value = rule.partition(',')
        is_top = item.get('position') != 'after-direct'
        if kind == 'DOMAIN-SUFFIX' and is_top:
            for n in early:
                suf, plain, _, _ = lists[n]
                if covered(value, suf, plain):
                    add('FAIL', 'shadowed', f'手工规则 {rule} 会被更靠前的 {n} 清单抢占')
        elif kind == 'DOMAIN-KEYWORD' and is_top:
            kw = value.lower()
            suf, plain, _, _ = lists['direct']
            hits = sorted({d for d in (suf | plain) if kw in d})
            if hits:
                add('FAIL', 'keyword-collateral',
                    f'{rule} 位于顶层，误伤 direct 清单 {len(hits)} 个域名，样例: {", ".join(hits[:5])}'
                    f'（修法：在 manual-rules.yaml 给它加 position: after-direct）')

    # —— 4. 清单重叠（必须被顺序仲裁）——
    order_pairs = [
        ('reject', 'direct', i_reject, i_direct, '广告优先于直连'),
        ('gfw', 'direct', i_gfw, i_direct, '明确被墙优先于直连'),
        ('direct', 'proxy', i_direct, i_proxy, '国内直连优先于一般代理'),
        ('reject', 'proxy', i_reject, i_proxy, '广告优先于代理'),
    ]
    for an, bn, ia, ib, why in order_pairs:
        if an not in spec['base'] or bn not in spec['base']:
            continue  # 该清单已不在规则里引用
        a_suf, a_plain, _, _ = lists[an]
        b_suf, b_plain, _, _ = lists[bn]
        both = {x for x in (a_suf | a_plain) if covered(x, b_suf, b_plain)}
        if not both:
            continue
        if ia < 0 or ib < 0 or ia > ib:
            add('FAIL', 'overlap-unarbitrated',
                f'{an} 与 {bn} 重叠 {len(both)} 条，但顺序未仲裁（{an}@{ia} vs {bn}@{ib}）')
        else:
            add('WARN', 'overlap-arbitrated',
                f'{an}∩{bn} {len(both)} 条，按顺序由 {an} 生效（{why}），样例: {", ".join(sorted(both)[:4])}')

    # —— 5. 清单健康 ——
    for name, cfg in spec['base'].items():
        suf, plain, n, ok = lists[name]
        if not ok:
            add('FAIL', 'bad-format', f'{cfg["file"]} 首行不是 payload:，内核可能解析失败')
        if n == 0:
            add('FAIL', 'empty-list', f'{cfg["file"]} 是空清单')
        if n and n < 10:
            add('WARN', 'tiny-list', f'{cfg["file"]} 只有 {n} 条，确认是否符合预期')

    # —— 6. 冗余 ——
    referenced = {os.path.basename(p['url']) for p in providers.values()}
    for fname, why in spec.get('unused', {}).items():
        if fname in referenced:
            add('FAIL', 'unused-referenced', f'{fname} 在 spec.unused 里标为不用，但 rule-providers 引用了它')
    mrs_refs = [os.path.basename(p['url']) for p in providers.values() if p['url'].endswith('.mrs')]
    if len(mrs_refs) != len(set(mrs_refs)):
        add('FAIL', 'dup-provider', '同一个 mrs 被引用多次')

    report = {
        'rules': len(rules),
        'providers': len(providers),
        'problems': problems,
        'warnings': warnings,
    }
    if '--json' in sys.argv:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f'规则 {len(rules)} 条 / 规则集 {len(providers)} 个')
        for p in problems:
            print(f'  FAIL [{p["code"]}] {p["msg"]}')
        for w in warnings:
            print(f'  WARN [{w["code"]}] {w["msg"]}')
        print('结论: ' + ('通过' if not problems else f'{len(problems)} 个问题'))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
