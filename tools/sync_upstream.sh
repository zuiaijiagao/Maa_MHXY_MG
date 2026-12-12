#!/usr/bin/env bash
# 上游同步：根仓 merge 上游 tag（默认【不动子模块】）
#
# 用法：
#   tools/sync_upstream.sh v4.1.0            只合并，不推送（本地验证用）
#   tools/sync_upstream.sh v4.1.0 --push     合并并推送
#   SUB_SYNC=1 tools/sync_upstream.sh v4.1.0 连子模块（前端 UI）一起升级（一般不用）
#
# 设计约束：
#   - MaaFwApp 是前端 UI，升级它要重编译、有回归风险，且与脚本兼容性关系不大 → 默认【冻结】，
#     合并后把指针强制拨回合并前的值。上游 bump 了指针也照样保持不升级，只打一行提示。
#   - 根仓的脚本/JSON（interface、tasks、resource）必须跟上，那个才是「不更新会卡住」的部分。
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

# .github 永远用我们自己的版本：
#   GitHub 不允许 GITHUB_TOKEN（Actions 机器人）推送任何修改过 .github/workflows 的提交，
#   而我们的自动链路正是靠这个 token 推 main。上游对我们的发布流程本来也全部禁用/自带版本，
#   所以合并后直接把 .github 还原成 main 的样子，顺手清掉上游新加的工作流文件。
restore_github() {
  local base="$1"
  [ -n "$base" ] || return 0
  git -C "$ROOT" checkout "$base" -- .github >/dev/null 2>&1 || true
  git -C "$ROOT" ls-files .github | while IFS= read -r f; do
    if ! git -C "$ROOT" cat-file -e "$base:$f" 2>/dev/null; then
      git -C "$ROOT" rm -q -f --ignore-unmatch "$f" >/dev/null 2>&1 || true
    fi
  done
}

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

SUB_PRE="$(git -C "$ROOT" rev-parse "HEAD:$SUB" 2>/dev/null || echo "")"
echo "   子模块当前指针 = ${SUB_PRE:-（无）}（本次保持不动）"

echo "== 根仓: merge $TAG"
MAIN_BASE="$(git -C "$ROOT" rev-parse HEAD)"
MERGE_RC=0
git -C "$ROOT" merge --no-ff --no-edit "refs/tags/$TAG" || MERGE_RC=$?

echo "== 工作流目录还原成 main 的版本（不采纳上游对 .github 的改动）"
restore_github "$MAIN_BASE"

UNRESOLVED="$(git -C "$ROOT" diff --name-only --diff-filter=U | grep -v '^\.github/' || true)"
OTHERS="$(printf '%s\n' "$UNRESOLVED" | grep -vE '^(interface\.json|agent/custom/action/__init__\.py)$' || true)"
if [ -n "$OTHERS" ]; then
  echo "" >&2
  echo "!! 出现重放脚本管不了的冲突，停下等人处理：" >&2
  printf '%s\n' "$OTHERS" >&2
  echo "!! 解决后 git add <文件> && git commit，然后重跑本脚本" >&2
  exit 2
fi
if [ -n "$UNRESOLVED" ]; then
  echo "   冲突只剩：$UNRESOLVED（由重放脚本处理）"
fi

if [ "${SUB_SYNC:-0}" != "1" ]; then
  echo "== 子模块: 冻结（不升级前端 UI）"
  # 上游若 bump 了指针，合并后 gitlink 会变；这里无条件拨回原值，并清掉可能的 gitlink 冲突
  if [ -n "$SUB_PRE" ]; then
    git -C "$ROOT" rm --cached -q --ignore-unmatch "$SUB" >/dev/null 2>&1 || true
    git -C "$ROOT" update-index --add --cacheinfo "160000,$SUB_PRE,$SUB"
    MERGED_PIN="$(git -C "$ROOT" show ":0:$SUB" 2>/dev/null | head -c 0; git -C "$ROOT" ls-files -s "$SUB" | awk '{print $2}')"
    echo "   指针固定为 $SUB_PRE（索引内实际：${MERGED_PIN:-?}）"
    # 上游这次想升到哪，只提示、不执行
    UP_PIN="$(git -C "$ROOT" ls-tree "refs/tags/$TAG" -- "$SUB" | awk '{print $3}')"
    if [ -n "$UP_PIN" ] && [ "$UP_PIN" != "$SUB_PRE" ]; then
      echo "   提示：上游把 MaaFwApp 指向了 ${UP_PIN:0:10}，已按你的设置保持不升级"
      echo "         （真要升：SUB_SYNC=1 tools/sync_upstream.sh $TAG）"
    fi
    # 工作区里的子模块回到指针对应的提交，保证 status 干净
    git -C "$ROOT" submodule update --init "$SUB" >/dev/null 2>&1 || true
  fi
else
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
    exit 3
  fi

  echo "== 根仓: bump 子模块指针"
  git -C "$ROOT" add "$SUB"
  if git -C "$ROOT" diff --cached --quiet; then
    echo "   子模块指针无变化（我们的分支已包含上游提交）"
  else
    git -C "$ROOT" commit -m "chore(submodule): MaaFwApp -> $(git -C "$SUBDIR" rev-parse --short HEAD)"
  fi
fi

if [ "$MODE" = "--push" ]; then
  echo "== push"
  [ -n "${SUBDIR:-}" ] && git -C "$SUBDIR" push origin HEAD || true
  git -C "$ROOT" push origin HEAD
fi

echo ""
echo "完成: 上游 $TAG → 根仓 $(git -C "$ROOT" rev-parse --short HEAD) / 子模块 $(git -C "$ROOT" rev-parse "HEAD:$SUB" | cut -c1-10)"
echo "要出包就打 tag（v 开头、纯数字三段，带 - 后缀会被应用内更新的稳定渠道过滤）:"
echo "  git tag v${TAG#v} && git push origin v${TAG#v}"
