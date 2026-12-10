#!/usr/bin/env bash
# 把工作副本切换成「自己的 fork」：改三处地址 + 默认更新源
#
# 用法：tools/set_fork_owner.sh <你的GitHub账号> [子模块仓库名，默认 MaaFwApp]
#
# 改完要做三件事（脚本会打印出来）：
#   1. 根仓提交 interface.json + .gitmodules
#   2. 子模块提交 AppSettings.kt（默认更新源 GitHub）
#   3. 根仓 bump 子模块指针
set -euo pipefail

OWNER="${1:-}"
SUB_REPO="${2:-MaaFwApp}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUB="$ROOT/Android/MaaFwApp"

if [ -z "$OWNER" ]; then
  echo "用法: $0 <你的GitHub账号> [子模块仓库名]" >&2
  exit 1
fi

echo "== interface.json: github → 你的 fork，去掉 mirrorchyan_rid"
python3 - "$ROOT/interface.json" "$OWNER" <<'PY'
import re, sys
path, owner = sys.argv[1], sys.argv[2]
s = open(path, encoding='utf-8').read()
s = re.sub(r'"github":\s*"[^"]*"', f'"github": "https://github.com/{owner}/Maa_MHXY_MG"', s, count=1)
# mirrorchyan_rid 必须去掉：留着会去查上游的 Mirror 酱渠道，可能把用户带去装上游的包
s = re.sub(r'\s*"mirrorchyan_rid":\s*"[^"]*",', '', s, count=1)
open(path, 'w', encoding='utf-8').write(s)
print("   interface.json 已改")
PY

echo "== .gitmodules: Android/MaaFwApp → 你的 fork"
python3 - "$ROOT/.gitmodules" "$OWNER" "$SUB_REPO" <<'PY'
import re, sys
path, owner, repo = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(path, encoding='utf-8').read()
s = re.sub(r'(path = Android/MaaFwApp\n\turl = )https://github\.com/[^/]+/[^\n]+',
           rf'\g<1>https://github.com/{owner}/{repo}', s, count=1)
open(path, 'w', encoding='utf-8').write(s)
print("   .gitmodules 已改")
PY

echo "== 子模块: 默认更新源 MIRRORCHYAN → GITHUB"
python3 - "$SUB/app/src/main/java/com/aliothmoon/maafw/settings/AppSettings.kt" <<'PY'
import sys
path = sys.argv[1]
s = open(path, encoding='utf-8').read()
old = 'val updateSource: String = "MIRRORCHYAN"'
new = 'val updateSource: String = "GITHUB"'
if old not in s:
    if new in s:
        print("   已经是 GITHUB，跳过")
    else:
        raise SystemExit(f"   找不到 updateSource 默认值，请手工检查 {path}")
else:
    open(path, 'w', encoding='utf-8').write(s.replace(old, new, 1))
    print("   已改为 GITHUB（否则点检查更新会去查 Mirror 酱，需要 CDK）")
PY

cat <<EOF

== 接下来手动执行（在 $ROOT）：
  git add interface.json .gitmodules
  git commit -m "chore: 指向自己的 fork（github 更新源 + 子模块地址）"
  git -C $SUB add app/src/main/java/com/aliothmoon/maafw/settings/AppSettings.kt
  git -C $SUB commit -m "chore: 默认更新源改为 GitHub Releases"
  git add Android/MaaFwApp
  git commit -m "chore(submodule): 默认更新源改为 GitHub"
EOF
