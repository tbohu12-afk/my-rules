#!/usr/bin/env python3
"""从 spec.yaml + manual/manual-rules.yaml 生成 OpenClash 侧的全部规则资产。

用法:  python3 tools/gen.py

产出:
  openclash/rule-providers.yaml   rule-providers 段（内核按 interval 自动更新）
  openclash/rules.yaml            rules 段（完整骨架）
  openclash/custom-rules.list     OpenClash 原生自定义规则（插到 rules 最顶部，最高优先级）

设计: 唯一事实源是 spec.yaml + manual/manual-rules.yaml，本脚本不做任何判断。
v2 不再生成订阅转换模板 —— 规则由内核 rule-providers 直接拉取，转换模板这一层整个取消。
"""
import os
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'spec.yaml')
MANUAL = os.path.join(ROOT, 'manual', 'manual-rules.yaml')

# 规则顺序由 spec.yaml 的 order 段决定（唯一事实源）：
#   手工覆盖 → private/lancidr → reject → icloud/apple → gfw → direct
#   → 业务 mrs → proxy → telegramcidr → cncidr → GEOIP,CN → MATCH
# 手工规则可用 position: after-direct 把自己挪到 direct 之后（避免关键字误伤国内域名）


def load():
    with open(SPEC, encoding='utf-8') as f:
        spec = yaml.safe_load(f)
    with open(MANUAL, encoding='utf-8') as f:
        manual = yaml.safe_load(f)
    return spec, manual


def pname(kind, name):
    return f'{kind}-{name}'.replace('!', 'not-').replace('@', '-')


def build(base_url=None):
    spec, manual = load()
    base_url = (base_url or spec['base_url']).rstrip('/')
    interval = int(spec.get('interval', 86400))

    providers, rules, manual_rules = {}, [], []
    before = spec['order']['before_business']
    after = spec['order']['after_business']
    top_manual, late_manual = [], []
    for item in manual['manual_rules']:
        line = f"{item['rule']},{item['group']}"
        manual_rules.append(line)
        (late_manual if item.get('position') == 'after-direct' else top_manual).append(line)

    # 0) apps 特例组（域名 → 独立组，绑定在 nodegen/pools.yaml）
    app_rules = []
    for gname, cfg in (spec.get('apps') or {}).items():
        for dom in cfg.get('domains') or []:
            line = f'DOMAIN-SUFFIX,{dom},{gname}'
            app_rules.append(line)
            rules.append(line)

    # 1) 手工覆盖（最高优先级）
    rules.extend(top_manual)

    # 2) base（clash-rules，YAML payload）
    for name, cfg in spec['base'].items():
        pn = pname('base', name)
        providers[pn] = {
            'type': 'http',
            'behavior': cfg['behavior'],
            'format': 'yaml',
            'url': f"{base_url}/clash/{cfg['file']}",
            'path': f'./rule_provider/{pn}.yaml',
            'interval': interval,
        }

    def emit(name):
        cfg = spec['base'][name]
        tail = ',no-resolve' if cfg.get('no_resolve') else ''
        rules.append(f"RULE-SET,{pname('base', name)},{cfg['group']}{tail}")

    for name in before:
        emit(name)
        if name == 'direct':
            rules.extend(late_manual)

    # 3) 业务分组（MetaCubeX mrs，mihomo 原生）
    for group, cats in spec['business'].items():
        for cat in cats:
            pn = pname('biz', cat)
            providers[pn] = {
                'type': 'http',
                'behavior': 'domain',
                'format': 'mrs',
                'url': f"{base_url}/mrs/{cat}.mrs",
                'path': f'./rule_provider/{pn}.mrs',
                'interval': interval,
            }
            rules.append(f'RULE-SET,{pn},{group}')

    # 4) 被墙代理 + CN IP
    for name in after:
        emit(name)

    # 5) 兜底
    rules.append('GEOIP,CN,🇨🇳 直连')
    rules.append('MATCH,🌍 全球代理')

    return spec, providers, rules, manual_rules, app_rules


def write_dir(subdir, providers, rules, manual_rules, app_rules):
    oc = os.path.join(ROOT, subdir)
    os.makedirs(oc, exist_ok=True)
    with open(os.path.join(oc, 'rule-providers.yaml'), 'w', encoding='utf-8') as f:
        yaml.safe_dump({'rule-providers': providers}, f, allow_unicode=True,
                       sort_keys=False, width=1000)
    with open(os.path.join(oc, 'rules.yaml'), 'w', encoding='utf-8') as f:
        yaml.safe_dump({'rules': rules}, f, allow_unicode=True, sort_keys=False, width=1000)
    # OpenClash 原生自定义规则：顶层 rules: 列表，插件会插到 rules 最顶部
    with open(os.path.join(oc, 'custom-rules.list'), 'w', encoding='utf-8') as f:
        f.write('rules:\n')
        f.write('# 由 tools/gen.py 生成，来源 manual/manual-rules.yaml；勿手改\n')
        for line in app_rules:
            f.write(f'- {line}\n')
        for line in manual_rules:
            f.write(f'- {line}\n')


def main():
    spec = load()[0]
    _, providers, rules, manual_rules, app_rules = build(spec['base_url'])
    write_dir('openclash', providers, rules, manual_rules, app_rules)
    if spec.get('base_url_global'):
        _, gp, gr, gm, ga = build(spec['base_url_global'])
        write_dir('openclash-global', gp, gr, gm, ga)

    used_groups = sorted({r.split(',')[-1] for r in rules} | {'DIRECT'})
    print(f'rule-providers: {len(providers)} 个'
          f'（base {len(spec["base"])} + 业务 {sum(len(v) for v in spec["business"].values())}）')
    print(f'rules: {len(rules)} 条（手工 {len(manual_rules)} 条）')
    print(f'引用到的策略组: {"、".join(used_groups)}')


if __name__ == '__main__':
    main()
