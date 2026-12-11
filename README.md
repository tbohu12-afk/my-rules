# my-rules · 自维护分流规则集

> anti-AD + Loyalsoldier 国内直连 + GFWList 被墙代理 + 1Hosts 补充 + 自维护个例，**每日自动构建更新**。
> 同一份规则数据，输出 **6 种客户端格式**，各取所需。

## 规则构成

| 规则集 | 内容 | 当前条目 |
|---|---|---|
| `reject` | 广告 / 追踪拦截（anti-AD + 1Hosts Lite + 自维护） | ~162k |
| `direct` | 国内域名直连（Loyalsoldier + 自维护 + 自动纠偏） | ~108k |
| `proxy` | 被墙域名代理（GFWList + 自维护 + 自动纠偏） | ~26k |
| `special-*` | 特殊规则行（IP 段 / DOMAIN-KEYWORD，如电报） | 少量 |
| `auto-*` | 流量观察器自动纠偏 | 动态 |

数据源每日 05:23 构建，仓库每日 05:40 自动同步（单提交，仓库体积稳定不膨胀）。

## 地址说明

两种加速前缀任选（国内推荐 gh-proxy，海外推荐 jsDelivr）：

- **gh-proxy**：`https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/`
- **jsDelivr**：`https://cdn.jsdelivr.net/gh/tbohu12-afk/my-rules@main/`

下文统一用 `gh-proxy` 前缀，自行替换即可。`raw.githubusercontent.com` 国内直连不通，别用。

---

## 各客户端接入方式

### 1️⃣ Clash / mihomo / OpenClash / Clash Verge / Stash

配置文件 `rule-providers` 段：

```yaml
rule-providers:
  my-reject:
    type: http
    behavior: classical
    format: text
    url: https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/reject.list
    path: ./rule_provider/my-reject.yaml
    interval: 86400
  my-direct:
    type: http
    behavior: classical
    format: text
    url: https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/direct.list
    path: ./rule_provider/my-direct.yaml
    interval: 86400
  my-proxy:
    type: http
    behavior: classical
    format: text
    url: https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/proxy.list
    path: ./rule_provider/my-proxy.yaml
    interval: 86400
```

`rules` 段按顺序引用（拦截在前，兜底在后）：

```yaml
rules:
  - RULE-SET,my-reject,🛑 广告拦截
  - RULE-SET,my-direct,🎯 全球直连
  - RULE-SET,my-proxy,🚀 节点选择
  - GEOIP,CN,🎯 全球直连
  - MATCH,🐟 漏网之鱼
```

**OpenClash 订阅转换用户**：不用手改 YAML，直接填模板地址：
```
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/my-rules.ini
```
在 OpenClash → 配置文件订阅 → 编辑 → 勾选「在线订阅转换」→ 模板地址填上面这条，转换时自动带上规则和分组。

**在线生成面板**（不想手改配置）：贴订阅或自建节点直接出完整配置，支持按国家自动分组：
```
https://amd2.222611.xyz/
```

### 2️⃣ Surge / Loon

规则集无策略名，在配置里用 `RULE-SET` 绑定到你的策略组：

```
[Rule]
RULE-SET,https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/reject.list,REJECT
RULE-SET,https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/direct.list,DIRECT
RULE-SET,https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/surge/proxy.list,你的代理组名
GEOIP,CN,DIRECT
FINAL,你的代理组名
```

Loon 同理，同一套 `surge/` 目录。

### 3️⃣ Shadowrocket（小火箭）

用**模块**形式，策略名已内置（`REJECT` / `DIRECT` / `PROXY`），小火箭 → 配置 → 模块 → 右上角「+」依次添加：

```
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/shadowrocket/sr_reject_list.module
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/shadowrocket/sr_direct_list.module
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/shadowrocket/sr_proxy_list.module
```

- 黑名单模式（默认代理）：加 proxy 模块 + 配置末尾 `FINAL,DIRECT`
- 白名单模式（默认直连）：加 direct 模块 + `GEOIP,cn,DIRECT` + 末尾 `FINAL,PROXY`
- 去广告：再加 reject 模块
- 注意：**模块优先级高于配置**；特殊规则自建一个小模块放最上面

### 4️⃣ sing-box / NekoBox

用 JSON rule-set（无策略，策略在配置里绑）：

```json
{
  "type": "remote",
  "tag": "my-reject",
  "format": "source",
  "url": "https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/singbox/reject.json",
  "download_detour": "direct"
}
```

`direct.json` / `proxy.json` 同理，改文件名即可。规则里用 `rule_set` 引用并绑 action。

### 5️⃣ Quantumult X

`[filter_remote]` 段引用，策略用 `force-policy` 指定：

```
[filter_remote]
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/quantumultx/reject.list, tag=my-reject, force-policy=reject, enabled=true
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/quantumultx/direct.list, tag=my-direct, force-policy=direct, enabled=true
https://gh-proxy.com/https://raw.githubusercontent.com/tbohu12-afk/my-rules/main/quantumultx/proxy.list, tag=my-proxy, force-policy=你的代理组名, enabled=true
```

`reject` / `direct` 是 QX 内置策略；`proxy` 那条的 `force-policy` 换成你自己的组名。

### 6️⃣ v2rayN / v2rayNG

不吃文本规则（走 `geosite.dat` / `geoip.dat`），本仓库不提供此格式。推荐用 [Loyalsoldier/v2ray-rules-dat](https://github.com/Loyalsoldier/v2ray-rules-dat)。

---

## 常见问题

**Q：自建节点没有国家名怎么办？**
用生成面板 `https://amd2.222611.xyz/`，粘贴节点后手动给每个节点选国家，不靠节点名识别。

**Q：规则多久更新一次？**
每日自动构建同步，`interval: 86400`（每天拉一次）即可。

**Q：哪个加速前缀好？**
国内用 gh-proxy（实测 0.8s），海外用 jsDelivr。两者都 200 可用。

**Q：规则误拦了某个网站？**
`reject` 上游含 1Hosts Lite（较激进），个别站点可能误杀。去 [Issues](../../issues) 反馈，或在你客户端的自定义规则里加一条放行。

## 致谢

上游数据：[anti-AD](https://github.com/privacy-protection-tools/anti-AD) · [Loyalsoldier/clash-rules](https://github.com/Loyalsoldier/clash-rules) · [1Hosts](https://github.com/badmojr/1Hosts)

加速：[gh-proxy](https://gh-proxy.com) · [jsDelivr](https://www.jsdelivr.com)
