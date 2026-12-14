#!/usr/bin/env python3
"""一条命令往个人规则层加/改/删规则，不用手改 YAML。

用法:
  python3 tools/add-rule.py "DOMAIN-SUFFIX,x.com,🇨🇳 直连" --why "上游误判成代理"
  python3 tools/add-rule.py "DOMAIN-KEYWORD,foo,🔞 JAV" --why "..." --position after-direct
  python3 tools/add-rule.py --remove "DOMAIN-SUFFIX,x.com"
  python3 tools/add-rule.py --list

行为:
  1. 校验规则格式与策略组名（组必须在 spec/手工规则里出现过，除非 --allow-new-group）
  2. 去重：同一条 rule 已存在则更新 why/position，不重复添加
  3. 写入 manual/manual-rules.yaml（带 category / added 日期）
  4. 重新生成 openclash/*，并跑体检；体检 FAIL 则回滚 YAML 并退出非 0
  5. 默认不动线上；加 --deploy 才推 GitHub + 镜像到两台服务器
"""
import argparse
import datetime
import os
import re
import subprocess
import sys
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUAL = os.path.join(ROOT, 'manual', 'manual-rules.yaml')
SPEC = os.path.join(ROOT, 'spec.yaml')

RULE_RE = re.compile(r'^(DOMAIN|DOMAIN-SUFFIX|DOMAIN-KEYWORD|DOMAIN-REGEX|IP-CIDR|IP-CIDR6|'
                     r'PROCESS-NAME|SRC-IP-CIDR|DST-PORT),[^,]+,[^,]+$')

CATEGORIES = ['直连修正', '代理修正', '钉节点', '拉黑', '其他']


def known_groups():
    groups = {'DIRECT', 'REJECT'}
    spec = yaml.safe_load(open(SPEC, encoding='utf-8'))
    for cfg in spec['base'].values():
        groups.add(cfg['group'])
    groups.update(spec['business'].keys())
    groups.add('🇨🇳 直连')
    return groups


def load_manual():
    return yaml.safe_load(open(MANUAL, encoding='utf-8'))


def save_manual(data):
    with open(MANUAL, 'w', encoding='utf-8') as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, width=1000)


def run(cmd):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rule', nargs='?', help='如 DOMAIN-SUFFIX,x.com,🇨🇳 直连')
    ap.add_argument('--why', default='', help='为什么加这条（必填，方便以后回顾）')
    ap.add_argument('--category', default='其他', choices=CATEGORIES)
    ap.add_argument('--position', default=None, choices=['after-direct'],
                    help='关键字规则建议 after-direct，避免误伤国内域名')
    ap.add_argument('--remove', metavar='RULE', help='删除一条规则（只填 TYPE,value）')
    ap.add_argument('--list', action='store_true', help='列出当前个人规则')
    ap.add_argument('--allow-new-group', action='store_true')
    ap.add_argument('--deploy', action='store_true', help='推送 GitHub 并镜像到 156/大阪')
    args = ap.parse_args()

    data = load_manual()
    rules = data['manual_rules']

    if args.list:
        for r in rules:
            pos = f" [{r['position']}]" if r.get('position') else ''
            cat = r.get('category', '其他')
            print(f"{r['rule']},{r['group']}{pos}  <{cat}>  {r.get('intent', '')}")
        print(f'共 {len(rules)} 条')
        return 0

    if args.remove:
        before = len(rules)
        data['manual_rules'] = [r for r in rules if r['rule'] != args.remove]
        if len(data['manual_rules']) == before:
            print(f'未找到规则: {args.remove}')
            return 1
        save_manual(data)
        print(f'已删除 {args.remove}，剩余 {len(data["manual_rules"])} 条')
    else:
        if not args.rule:
            ap.print_help()
            return 2
        if not RULE_RE.match(args.rule):
            print(f'规则格式不合法: {args.rule}')
            return 2
        if not args.why:
            print('必须写 --why，否则以后没人知道为什么加这条')
            return 2
        kind, value, group = args.rule.split(',', 2)
        if group not in known_groups() and not args.allow_new_group:
            print(f'策略组 {group} 不在已知集合里。确认组名无误可加 --allow-new-group')
            print('已知组: ' + '、'.join(sorted(known_groups())))
            return 2
        if kind == 'DOMAIN-KEYWORD' and args.position != 'after-direct':
            print('关键字规则建议加 --position after-direct，否则会误伤 direct 清单里的国内域名')
            return 2

        existing = next((r for r in rules if r['rule'] == args.rule), None)
        if existing:
            existing['intent'] = args.why
            if args.position:
                existing['position'] = args.position
            existing['category'] = args.category
            existing['updated'] = datetime.date.today().isoformat()
            print(f'已更新已有规则: {args.rule}')
        else:
            item = {'rule': args.rule, 'group': group, 'intent': args.why,
                    'category': args.category, 'added': datetime.date.today().isoformat()}
            if args.position:
                item['position'] = args.position
            rules.append(item)
            print(f'已添加: {args.rule} -> {group}')

    backup = MANUAL + '.bak'
    with open(MANUAL, encoding='utf-8') as f:
        open(backup, 'w', encoding='utf-8').write(f.read())

    rc, out = run([sys.executable, 'tools/gen.py'])
    if rc != 0:
        os.replace(backup, MANUAL)
        print('生成失败，已回滚:\n' + out)
        return 1
    rc, out = run([sys.executable, 'tools/check-conflicts.py'])
    print(out.strip())
    if rc != 0:
        os.replace(backup, MANUAL)
        run([sys.executable, 'tools/gen.py'])
        print('体检未通过，已回滚 manual-rules.yaml（线上未受影响）')
        return 1
    os.remove(backup)

    if args.deploy:
        rc, out = run(['bash', 'tools/deploy-mirror.sh'])
        print(out.strip())
        if rc != 0:
            print('镜像失败，GitHub 可能已更新但服务器未同步')
            return 1
        print('已推送并镜像。路由侧需同步 custom rules 才会生效（见 README）')
    else:
        print('未推送（加 --deploy 才推 GitHub + 镜像）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
