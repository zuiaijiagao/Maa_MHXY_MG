#!/usr/bin/env bash
# 列出「上游有、我们还没有」的提交，给挑选复刻用
#
# 用法：
#   tools/list_upstream_commits.sh                # 跟上游 main
#   tools/list_upstream_commits.sh v4.1.0         # 跟某个 tag
#
# 输出两段：根仓（任务/资源/配方）与壳（MaaFwApp）。复制 SHA 填进
# GitHub → Actions → Cherry-pick upstream 的对应输入框即可。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUB="$ROOT/Android/MaaFwApp"
REF="${1:-main}"

git -C "$ROOT" remote get-url upstream >/dev/null 2>&1 \
  || git -C "$ROOT" remote add upstream https://github.com/gitlihang/Maa_MHXY_MG.git
git -C "$ROOT" fetch upstream --tags --prune

echo "==== 根仓：upstream/${REF} 上我们还没有的提交（新→旧）===="
git -C "$ROOT" log --no-merges --format='%h  %ad  %s' --date=short \
  "HEAD..refs/remotes/upstream/${REF}" 2>/dev/null \
  || git -C "$ROOT" log --no-merges --format='%h  %ad  %s' --date=short "HEAD..${REF}" \
  || echo "（没有新提交）"

echo ""
echo "==== 壳（MaaFwApp）：上游有、我们还没合并的提交 ===="
git -C "$SUB" remote get-url upstream >/dev/null 2>&1 \
  || git -C "$SUB" remote add upstream https://github.com/Aliothmoon/MaaFwApp.git
git -C "$SUB" fetch upstream --tags --prune
git -C "$SUB" log --no-merges --format='%h  %ad  %s' --date=short HEAD..refs/remotes/upstream/main \
  2>/dev/null || echo "（没有新提交，或上游默认分支不叫 main）"

cat <<'EOF'

提示：
- 只挑你要的提交（比如只要某个任务 json 修复，就别把整个资源更新带上）
- 有依赖的提交要按顺序填，cherry-pick 是按你给的顺序逐个应用的
- 冲突会在 Actions 里当场失败并列出冲突文件，不会静默跳过
EOF
