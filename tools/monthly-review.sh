#!/bin/bash
# 月度规则体检：只读，不改任何规则。产出报告到 docs/my-rules-review/YYYY-MM.md
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR=/vol2/1000/AI工作区/docs/my-rules-review
mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/$(date +%Y-%m).md"
cd "$ROOT" || exit 1

{
  echo "# my-rules 月度体检 $(date '+%F %T')"
  echo
  echo "## 一、个人规则体检（review-rules.py，跟上游比对，不联网）"
  echo '```'
  python3 -u tools/review-rules.py --hits 2>&1
  echo '```'
  echo
  echo "## 二、误分流巡检（inspect-misroute.py，只报告）"
  echo '```'
  python3 -u tools/inspect-misroute.py 2>&1
  echo '```'
} > "$OUT"

echo "报告已生成: $OUT"
grep -E "^== |个人规则 .* 条|活跃连接" "$OUT" | head -20
