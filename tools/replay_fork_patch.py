#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""以上游原件为基准，重放本 fork 的固定差异。

用法：
    python3 tools/replay_fork_patch.py <上游ref>          # 例如 v4.0.2 或 up/main
    python3 tools/replay_fork_patch.py <上游ref> --dry-run # 只打印差异，不落盘

两个文件：
    interface.json                     —— github 指本 fork、去掉 mirrorchyan_*、import 追加小蜜任务
    agent/custom/action/__init__.py    —— 追加 from .menghuan_xiaomi import *

设计要点：
    * 基准永远取 `git show <ref>:<文件>`，不读工作区：跑多少次结果都一样（幂等）。
    * interface.json 只做文本级改动，不 json.dump 重排（上游是 4 空格缩进、末尾无换行）。
    * 锚点找不到就报错退出，绝不静默跳过。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

FORK_URL = "https://github.com/zuiaijiagao/Maa_MHXY_MG"
EXTRA_TASK = "tasks/dream_xiaomi_gold.json"
EXTRA_ACTION = "from .menghuan_xiaomi import *"
# 手机缺 opencv 轮子，古迹寻宝（4.0.8 起）的 import cv2 会失败。
# 先试真 cv2，ImportError 才装本地垫片，桌面端行为不变。
CV2_GUIDE = (
    "try:\n"
    "    import cv2\n"
    "except ImportError:\n"
    "    from . import _cv2_android\n"
    "    _cv2_android.install()\n"
)
WANTED_INIT = EXTRA_ACTION + "\n" + CV2_GUIDE

INTERFACE = "interface.json"
INIT_PY = "agent/custom/action/__init__.py"


class ReplayError(RuntimeError):
    pass


def upstream_text(ref: str, path: str) -> str:
    try:
        out = subprocess.run(
            ["git", "show", f"{ref}:{path}"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise ReplayError(f"取不到 {ref}:{path}：{exc.stderr.strip()}") from exc
    if not out:
        raise ReplayError(f"{ref}:{path} 是空文件")
    return out


def _drop_trailing_comma_before_brace(text: str) -> str:
    """`,\\n    }` -> `\\n    }`；合法 JSON 本来就没有这种逗号，所以全局替换是安全的。"""
    return re.sub(r",(\s*)\n(\s*\})", r"\n\2", text)


def replay_interface(text: str) -> str:
    # 1) github 指本 fork（上游写的是上游仓库地址）
    new_text, n = re.subn(
        r'("github"\s*:\s*")https://github\.com/[^/"\s]+/Maa_MHXY_MG(")',
        rf"\g<1>{FORK_URL}\g<2>",
        text,
        count=1,
    )
    if n != 1:
        raise ReplayError("interface.json 里找不到 github 字段（上游结构可能变了）")
    text = new_text

    # 2) 去掉 mirrorchyan_*（本 fork 不走该分发渠道）
    for key in ("mirrorchyan_rid", "mirrorchyan_multiplatform"):
        text = re.sub(rf'^[ \t]*"{key}"[^\n]*\n', "", text, flags=re.M)

    # 3) import 数组追加小蜜任务（已存在则不动）
    if f'"{EXTRA_TASK}"' not in text:
        m = re.search(r'\n(\s*)"import":\s*\[', text)
        if not m:
            raise ReplayError("interface.json 里找不到 import 数组")
        start = m.start() + 1
        end = text.find("\n" + m.group(1) + "]", start)
        if end < 0:
            raise ReplayError("import 数组没有正常闭合")
        body = text[start:end]
        indent = re.search(r'\n(\s+)"', body)
        indent = indent.group(1) if indent else m.group(1) + "    "
        body = body.rstrip()
        if not body.endswith(","):
            body += ","
        body += f'\n{indent}"{EXTRA_TASK}"'
        text = text[:start] + body + text[end:]

    # 4) 语法兜底 + 校验
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        text = _drop_trailing_comma_before_brace(text)
        data = json.loads(text)  # 再失败就直接抛，交给调用方报错
    if data.get("github") != FORK_URL:
        raise ReplayError("github 字段没改成 fork 地址")
    if any(k.startswith("mirrorchyan") for k in data):
        raise ReplayError("mirrorchyan_* 没删干净")
    if EXTRA_TASK not in data["import"]:
        raise ReplayError("import 里没有小蜜任务")
    return text


def replay_init_py(text: str) -> str:
    if WANTED_INIT in text:
        return text
    anchor = re.compile(r'^from \.NodeSuccessNum import \*[ \t]*\n', re.M)
    m = anchor.search(text)
    if not m:
        raise ReplayError("__init__.py 里找不到 `from .NodeSuccessNum import *` 锚点")
    return text[: m.end()] + WANTED_INIT + text[m.end():]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv[1:]
    if len(args) != 1:
        print("用法：python3 tools/replay_fork_patch.py <上游ref> [--dry-run]", file=sys.stderr)
        return 2
    ref = args[0]

    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"],
                               capture_output=True, text=True, check=True).stdout.strip())

    jobs = [(INTERFACE, replay_interface), (INIT_PY, replay_init_py)]
    changed = []
    for path, fn in jobs:
        target = root / path
        base = upstream_text(ref, path)
        try:
            want = fn(base)
        except ReplayError as exc:
            print(f"[FAIL] {path}: {exc}", file=sys.stderr)
            return 1
        have = target.read_text(encoding="utf-8") if target.exists() else ""
        if want == have:
            print(f"[same] {path}（已是「上游+补丁」状态）")
            continue
        changed.append(path)
        if dry:
            print(f"[diff] {path}：需要更新（{len(have)} -> {len(want)} 字节）")
        else:
            target.write_text(want, encoding="utf-8")
            print(f"[wrote] {path}")

    if changed and not dry:
        print("已重放：" + ", ".join(changed))
        print("下一步：git add interface.json agent/custom/action/__init__.py agent/custom/action/_cv2_android.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
