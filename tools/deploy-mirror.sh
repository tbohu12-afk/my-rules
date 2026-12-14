#!/bin/bash
# 把 GitHub 上的 my-rules v2 镜像到两台服务器（156 国内主源 / 大阪海外源）。
# 幂等：只同步内容，不动 nginx 配置；失败不影响线上正在用的旧目录。
#
# 用法:  bash tools/deploy-mirror.sh
# 建议由每日定时任务调用（本仓库不自带调度）。
set -u

REPO_URL=https://raw.githubusercontent.com/tbohu12-afk/my-rules/main
DEST_156=/var/www/rules-v2
DEST_OSAKA=/var/www/rules-v2
OSAKA_KEY=/vol1/1000/ssh/jp-amd-2.key
OSAKA_HOST=ubuntu@129.225.134.161
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

FILES=(
  README.md spec.yaml
  manual/manual-rules.yaml
  openclash/rules.yaml openclash/rule-providers.yaml openclash/custom-rules.list
  openclash-global/rules.yaml openclash-global/rule-providers.yaml openclash-global/custom-rules.list
  tools/gen.py tools/check-conflicts.py tools/deploy-mirror.sh
)
# 清单与 mrs 数量多，按目录整取
DIRS=(clash mrs)

log() { echo "[$(date '+%F %T')] $*"; }

# 1) 拉取
log "拉取 $REPO_URL ..."
for f in "${FILES[@]}"; do
  mkdir -p "$TMP/$(dirname "$f")"
  curl -sfL -m 120 -o "$TMP/$f" "$REPO_URL/$f" || { log "FAIL 拉取 $f"; exit 1; }
done
# 目录清单从 GitHub API 取文件名，再逐个拉
for d in "${DIRS[@]}"; do
  mkdir -p "$TMP/$d"
  names=$(curl -sfL -m 60 "https://api.github.com/repos/tbohu12-afk/my-rules/contents/$d" \
          | python3 -c 'import json,sys; [print(x["name"]) for x in json.load(sys.stdin)]') \
          || { log "FAIL 列出 $d"; exit 1; }
  for n in $names; do
    curl -sfL -m 180 -o "$TMP/$d/$n" "$REPO_URL/$d/$n" || { log "FAIL 拉取 $d/$n"; exit 1; }
  done
  log "$d: $(ls "$TMP/$d" | wc -l) 个文件"
done

# 2) 推到 156
log "推送 156 ..."
tar -C "$TMP" -czf - . | ssh -o BatchMode=yes -o ConnectTimeout=15 root@8.148.20.156 "
  set -e
  rm -rf ${DEST_156}.new && mkdir -p ${DEST_156}.new
  tar -C ${DEST_156}.new -xzf -
  chmod -R a+rX ${DEST_156}.new
  rm -rf ${DEST_156}.old
  [ -d ${DEST_156} ] && mv ${DEST_156} ${DEST_156}.old
  mv ${DEST_156}.new ${DEST_156}
  rm -rf ${DEST_156}.old
  echo 156 ok
" || { log "FAIL 推送 156"; exit 1; }

# 3) 推到大阪
log "推送大阪 ..."
tar -C "$TMP" -czf - . | ssh -i "$OSAKA_KEY" -o BatchMode=yes -o ConnectTimeout=15 "$OSAKA_HOST" "
  set -e
  sudo rm -rf ${DEST_OSAKA}.new && sudo mkdir -p ${DEST_OSAKA}.new
  sudo tar -C ${DEST_OSAKA}.new -xzf -
  sudo chmod -R a+rX ${DEST_OSAKA}.new
  sudo rm -rf ${DEST_OSAKA}.old
  [ -d ${DEST_OSAKA} ] && sudo mv ${DEST_OSAKA} ${DEST_OSAKA}.old
  sudo mv ${DEST_OSAKA}.new ${DEST_OSAKA}
  sudo rm -rf ${DEST_OSAKA}.old
  echo osaka ok
" || { log "FAIL 推送大阪"; exit 1; }

# 4) 校验（从 156 拉回两个哨兵文件）
log "校验 ..."
for f in clash/direct.txt mrs/google.mrs openclash/rules.yaml; do
  code=$(curl -s -o /dev/null -m 30 -w '%{http_code}' "http://8.148.20.156/rules-v2/$f")
  [ "$code" = "200" ] || { log "FAIL 校验 $f -> $code"; exit 1; }
done
log "完成"
