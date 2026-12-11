#!/usr/bin/env bash
# 上游同步：根仓 merge 上游 tag → 从合并后的树里取子模块 pin → 子模块 merge 该提交 → 回根仓 bump 指针
#
# 用法：
#   tools/sync_upstream.sh v4.1.0            只合并，不推送（本地验证用）
#   tools/sync_upstream.sh v4.1.0 --push     合并并推送（子模块推到 origin 当前分支，根仓推到 origin 当前分支）
#
# 设计约束：
#   - 两层都要动。只 merge 根仓不 bump 子模块指针，等于「以为同步了、包里还是旧壳」。
#   - 冲突就停在冲突点，不自动 force/放弃；解决后重跑本脚本即可（已合并的部分会报 already up to date）。
#   - 不做任何历史重写：versionCode 由提交数算，截断历史会让包变成降级包、装不上。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TAG="${1:-}"
MODE="${2:-}"
SUB="Android/MaaFwApp"
ROOT_UPSTREAM="${ROOT_UPSTREAM:-https://github.com/gitlihang/Maa_MHXY_MG.git}"
SUB_UPSTREAM="${SUB_UPSTREAM:-https://github.com/Aliothmoon/MaaFwApp.git}"

if [ -z "$TAG" ]; then
  echo "用法: $0 <上游tag，例如 v4.1.0> [--push]" >&2
  exit 1
fi

echo "== 根仓: fetch upstream"
git -C "$ROOT" remote get-url upstream >/dev/null 2>&1 \
  || git -C "$ROOT" remote add upstream "$ROOT_UPSTREAM"
# --force：我们 fork 里也有一个 v4.0.1 tag（指向自己的提交），和上游同名但不同 SHA，
# 不加 --force 时 fetch 会以「would clobber existing tag」整体失败（exit 1）。
git -C "$ROOT" fetch upstream --tags --prune --force

if ! git -C "$ROOT" rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "根仓找不到上游 tag $TAG（fetch 后仍不存在，检查 tag 名或上游是否只发了 branch）" >&2
  exit 1
fi

echo "== 根仓: merge $TAG"
if ! git -C "$ROOT" merge --no-ff --no-edit "refs/tags/$TAG"; then
  echo "" >&2
  echo "!! 根仓 merge 有冲突，冲突文件：" >&2
  git -C "$ROOT" diff --name-only --diff-filter=U >&2
  echo "!! 解决后 git add <文件> && git commit，然后重跑本脚本（子模块那步还没执行）" >&2
  exit 2
fi

echo "== 子模块: 按合并后的树取 pin"
git -C "$ROOT" submodule update --init "$SUB"
SUBDIR="$ROOT/$SUB"
PIN="$(git -C "$SUBDIR" rev-parse HEAD)"
echo "   pin = $PIN"

echo "== 子模块: fetch upstream 并 merge pin"
git -C "$SUBDIR" remote get-url upstream >/dev/null 2>&1 \
  || git -C "$SUBDIR" remote add upstream "$SUB_UPSTREAM"
git -C "$SUBDIR" fetch upstream --tags --prune --force
if ! git -C "$SUBDIR" cat-file -e "${PIN}^{commit}" 2>/dev/null; then
  # pin 可能只来自我们的 fork（上游新提交 + 我们的二改），先从 fork 补
  git -C "$SUBDIR" fetch origin --tags --prune || true
fi
if ! git -C "$SUBDIR" cat-file -e "${PIN}^{commit}" 2>/dev/null; then
  echo "!! 子模块里没有 commit $PIN，无法 merge（先 git -C $SUB fetch origin）" >&2
  exit 1
fi

if ! git -C "$SUBDIR" merge --no-ff --no-edit "$PIN"; then
  echo "" >&2
  echo "!! 子模块 merge 有冲突，冲突文件：" >&2
  git -C "$SUBDIR" diff --name-only --diff-filter=U >&2
  echo "!! 解决后 git -C $SUB add <文件> && git -C $SUB commit，然后重跑本脚本" >&2
  exit 3
fi

echo "== 根仓: bump 子模块指针"
git -C "$ROOT" add "$SUB"
if git -C "$ROOT" diff --cached --quiet; then
  echo "   子模块指针无变化（我们的分支已包含上游提交）"
else
  git -C "$ROOT" commit -m "chore(submodule): MaaFwApp -> $(git -C "$SUBDIR" rev-parse --short HEAD)"
fi

if [ "$MODE" = "--push" ]; then
  echo "== push"
  git -C "$SUBDIR" push origin HEAD
  git -C "$ROOT" push origin HEAD
fi

echo ""
echo "完成: 上游 $TAG → 根仓 $(git -C "$ROOT" rev-parse --short HEAD) / 子模块 $(git -C "$SUBDIR" rev-parse --short HEAD)"
echo "要出包就打 tag（v 开头、纯数字三段，带 - 后缀会被应用内更新的稳定渠道过滤）:"
echo "  git tag v${TAG#v} && git push origin v${TAG#v}"
