# my-rules v2

OpenClash / mihomo 专用分流规则集。**只有两个上游，职责不重叠**：

| 层 | 上游 | 用途 |
|---|---|---|
| 基础分流 | [Loyalsoldier/clash-rules](https://github.com/Loyalsoldier/clash-rules)（release 分支，每日 06:30 构建） | reject / direct / proxy / gfw / private / lancidr / apple / icloud / cncidr / telegramcidr |
| 业务分组 | [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat)（meta 分支 `.mrs`，每日更新） | 谷歌 / AI / 开发 / 社交 / 流媒体 / 游戏 / 云服务 / 购物支付 / JAV / 测速 |
| 手工层 | `manual/manual-rules.yaml` | 30 条自有规则，优先级最高 |

> v1 的教训：把 anti-AD、Loyalsoldier、1Hosts、onehosts、h2yad 五个底座 + v2fly GEOSITE + 手工规则叠在一起，
> 每层对"同一个域名怎么走"都有自己的判断，而优先级藏在各自的规则顺序里 —— 于是出现
> reject 压死 direct（抖音卡顿）、GEOSITE 抢走 442 条国内直连、`DOMAIN-KEYWORD,jav` 误伤 31 个国内站。
> v2 的做法是：**上游只有两个，顺序只有一份，写在 `spec.yaml` 里。**

## 目录

```
spec.yaml                  唯一事实源：上游清单、业务分组、规则顺序
manual/manual-rules.yaml   手工规则（30 条，含每条意图与迁移注意事项）
clash/                     基础分流清单（clash-rules 原样镜像，YAML payload）
mrs/                       业务分组规则集（MetaCubeX .mrs，mihomo 原生格式）
openclash/                 由 tools/gen.py 生成，直接给 OpenClash 用
  ├── rule-providers.yaml    rule-providers 段（内核按 interval 自动更新）
  ├── rules.yaml             rules 段（完整骨架）
  └── custom-rules.list      OpenClash 原生自定义规则（插到 rules 最顶部）
tools/gen.py               spec + manual → openclash/*
tools/check-conflicts.py   体检：顺序断言 / 抢占 / 关键字误伤 / 清单重叠 / 空清单 / 冗余
```

## 规则顺序（核心，不要随手改）

```
手工覆盖(top)
  → private / lancidr        私有与局域网
  → reject                   广告拦截
  → icloud / apple           国内可直连
  → gfw                      明确被墙（GFWList）—— 优先于 direct
  → direct                   国内直连 —— 优先于所有业务分组
  → [after-direct 手工规则]   例如 DOMAIN-KEYWORD,jav
  → 业务 mrs                  谷歌/AI/开发/社交/流媒体/游戏/云/购物/JAV/测速
  → proxy                    其余被墙域名
  → telegramcidr / cncidr    IP 段
  → GEOIP,CN → MATCH
```

三层优先级解决上游自身的重叠（体检脚本会持续盯这三条）：
`gfw > direct > 业务分组 > proxy`

| 重叠 | 条数 | 仲裁 |
|---|---|---|
| reject ∩ direct | 2271 | reject 生效（广告优先） |
| gfw ∩ direct | 57 | gfw 生效（明确被墙优先） |
| direct ∩ proxy | 670 | direct 生效（国内直连优先） |
| reject ∩ proxy | 5712 | reject 生效 |

## 用法

**OpenClash（推荐）**
1. `rule-providers` 用 `openclash/rule-providers.yaml` 的内容（内核自己按 `interval` 更新，不需要任何构建脚本）。
2. `rules` 用 `openclash/rules.yaml`；或者把 `openclash/custom-rules.list` 放到
   `/etc/openclash/custom/openclash_custom_rules.list` 并启用 `enable_custom_clash_rules=1`
   （OpenClash 会把它插到 `rules` 最顶部，订阅更新也丢不了）。
3. 策略组名必须与 `rules` 里引用的一致，缺组会被 OpenClash 跳过并打 WARN。

**改规则**
```bash
vim spec.yaml manual/manual-rules.yaml
python3 tools/gen.py              # 重新生成 openclash/*
python3 tools/check-conflicts.py  # 体检，有 FAIL 必须先修
```

## 与 v1 的差异（迁移必读）

- 清单格式从 classical 文本（`DOMAIN-SUFFIX,x`）改为 **YAML payload**，只服务 mihomo/Clash。
  Surge / Loon / Shadowrocket / sing-box 的古典文本清单**不再提供**。
- 不再有订阅转换模板（`.ini`）—— 规则由内核 `rule-providers` 直接拉取。
- 不再有构建/发布/补丁链（`build.py` / `deploy.sh` / `fix_providers.sh` 全部退役）。
- `DOMAIN-KEYWORD,jav` 仍在，但排在 `direct` 之后，避免误伤国内域名。
- 私有网络与局域网规则补齐（`private` + `lancidr`）。

## 上游许可

- clash-rules：GPL-3.0
- meta-rules-dat：GPL-3.0

## 个人规则维护（v2 的主要工作面）

底座（`clash/`、`mrs/`）**冻结于 2026-12-15**，之后不再同步上游。
所有变化都发生在个人规则层 `manual/manual-rules.yaml`。

```bash
# 加一条纠正（自动写入、生成、体检；不通过会回滚）
python3 tools/add-rule.py "DOMAIN-SUFFIX,x.com,🇨🇳 直连" --why "上游误判成代理，实际国内可直连"

# 关键字规则必须排在 direct 之后，否则误伤国内域名
python3 tools/add-rule.py "DOMAIN-KEYWORD,foo,🔞 JAV" --why "..." --position after-direct

python3 tools/add-rule.py --list                       # 看现有规则
python3 tools/add-rule.py --remove "DOMAIN-SUFFIX,x.com"

# 体检：默认只跟上游比对（可退休 / 上游冲突 / 被抢占），不联网
python3 tools/review-rules.py --hits                   # 顺带查路由当前命中
python3 tools/review-rules.py --dns                    # 可选：加做 DNS 复核（慢，CDN 域名会误报）
bash tools/monthly-review.sh                           # 月度体检，报告写到 docs/my-rules-review/

# 误分流巡检（只报告，绝不自动改）
python3 tools/inspect-misroute.py
```

每条规则都带 `intent`（为什么加）、`category`、`added` 日期，回顾时能想起当初的判断。

### 路由侧生效
个人规则走 OpenClash 原生自定义规则（`/etc/openclash/custom/openclash_custom_rules.list`，
需 `enable_custom_clash_rules=1`），OpenClash 每次启动会把它插到 `rules` 最顶部。
所以改完规则 → `deploy-mirror.sh` → 路由同步 custom rules → 重启即生效，订阅更新也丢不了。
