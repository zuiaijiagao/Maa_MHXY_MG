#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同步落 main 之前的闸门。任何一项不过就退出非 0，绝不推 main。

用法：
    python3 tools/verify_sync.py

检查项：
    1. 没有未解冲突（根仓 + 子模块）
    2. interface.json：能解析、github 指本 fork、无 mirrorchyan_*、import 带小蜜任务
    3. __init__.py：还在注册小蜜自定义动作
    4. 小蜜三件套文件都还在（任务、管线、动作脚本）
    5. .gitmodules 仍指向自己的 MaaFwApp fork
    6. android-build.yml 里 versionCode 那段还在（别被上游构建改动冲掉）
    7. 子模块指针已在该提交里，且与合并前一致（前端 UI 冻结）
    8. resource/base 下所有 JSON 都能解析（不依赖任何外部包）
    9. tools/ci/check_resource.py 通过（仓库自带的资源门禁；需要 maa 包，CI 没装就跳过）
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

EXPECT_SUB = ""   # --expect-sub：合并前的子模块指针，用来确认 UI 一点没动

FORK_OWNER = "zuiaijiagao"
FORK_URL = f"https://github.com/{FORK_OWNER}/Maa_MHXY_MG"
SUB_URL = f"https://github.com/{FORK_OWNER}/MaaFwApp"
EXTRA_TASK = "tasks/dream_xiaomi_gold.json"
EXTRA_ACTION = "from .menghuan_xiaomi import *"

RESULTS: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    RESULTS.append((ok, msg))
    print(("  OK   " if ok else "  FAIL ") + msg)


def _has_maa() -> bool:
    try:
        import maa  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True).stdout.strip()


def main() -> int:
    root = Path(git("rev-parse", "--show-toplevel"))
    print(f"仓库：{root}")

    # 1) 冲突
    root_u = git("diff", "--name-only", "--diff-filter=U")
    sub_u = git("-C", "Android/MaaFwApp", "diff", "--name-only", "--diff-filter=U")
    check(not root_u and not sub_u, f"无未解冲突（根仓[{root_u}] 子模块[{sub_u}]）")

    # 2) interface.json
    try:
        data = json.loads((root / "interface.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        check(False, f"interface.json 解析失败：{exc}")
        data = None
    if data is not None:
        check(data.get("github") == FORK_URL, f"github 指本 fork（实际 {data.get('github')}）")
        leftovers = [k for k in data if k.startswith("mirrorchyan")]
        check(not leftovers, f"无 mirrorchyan_* 残留（实际 {leftovers}）")
        check(EXTRA_TASK in data.get("import", []), "import 里有小蜜任务")

    # 3) __init__.py 注册
    init_py = root / "agent/custom/action/__init__.py"
    check(init_py.exists() and EXTRA_ACTION in init_py.read_text(encoding="utf-8"),
          "custom action 仍注册小蜜模块")

    # 4) 三件套都在
    for rel in ("tasks/dream_xiaomi_gold.json",
                "resource/base/pipeline/dream_xiaomi_gold.json",
                "agent/custom/action/menghuan_xiaomi.py"):
        check((root / rel).exists(), f"文件在：{rel}")

    # 5) 子模块指向自己的 fork
    gsub = (root / ".gitmodules").read_text(encoding="utf-8")
    check(SUB_URL in gsub, f".gitmodules 指向 {SUB_URL}")

    # 6) versionCode 那段还在
    build = (root / ".github/workflows/android-build.yml").read_text(encoding="utf-8")
    check("Resolve versionCode" in build, "android-build.yml 里 versionCode 段还在")

    # 7) 子模块指针
    pin = git("ls-tree", "HEAD", "Android/MaaFwApp").split()
    pin_sha = pin[2] if len(pin) > 2 else ""
    check(len(pin) >= 3 and pin[0] == "160000", f"子模块指针已提交（{pin_sha[:8] or '缺失'}）")
    if EXPECT_SUB:
        check(pin_sha == EXPECT_SUB, f"子模块指针未变（{pin_sha[:8]} == 合并前 {EXPECT_SUB[:8]}）")

    # 8) 资源 JSON 能解析（不依赖任何包，这是最常见的破坏方式）
    base = root / "resource/base"
    files = sorted(base.rglob("*.json"))
    bad: list[str] = []
    for f in files:
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            bad.append(f"{f.relative_to(root)}: {exc}")
    check(not bad, f"resource/base 的 {len(files)} 个 JSON 都能解析（坏：{bad[:2]}）")

    # 9) 上游自带的 MaaFw 资源门禁（要 import maa；CI runner 没装，跳过而不是判负）
    if os.environ.get("VERIFY_NO_MAA") == "1" or not _has_maa():
        print("  SKIP  check_resource.py（本机没有 maa 包，跳过这项）")
    else:
        cp = subprocess.run([sys.executable, "tools/ci/check_resource.py", "resource/base/"],
                            capture_output=True, text=True, cwd=root)
        if cp.returncode != 0:
            print(cp.stdout[-1500:])
            print(cp.stderr[-1500:])
        check(cp.returncode == 0, f"check_resource.py 通过（rc={cp.returncode}）")

    bad = [m for ok, m in RESULTS if not ok]
    print()
    if bad:
        print(f"[BLOCK] {len(bad)} 项未通过，不要推 main：")
        for m in bad:
            print("  - " + m)
        return 1
    print(f"[PASS] 全部 {len(RESULTS)} 项通过，可以推 main")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect-sub", default="", help="合并前的子模块指针（核对 UI 没被升级）")
    EXPECT_SUB = ap.parse_args().expect_sub
    sys.exit(main())
