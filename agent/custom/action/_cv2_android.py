# -*- coding: utf-8 -*-
"""Android 上的 cv2 最小垫片（只服务古迹寻宝的识别路径）。

opencv 没有 Android 轮子（见 requirementsAndroid.txt 里的 --exclude opencv-python-headless），
4.0.8 起的「古迹寻宝」在手机上 import cv2 就失败，只能整条任务降级。
这里用 PIL + numpy 补出它真正用到的三个函数和几个常量：

    imdecode(np.fromfile(p, np.uint8), IMREAD_GRAYSCALE)   -> HxW uint8 灰度
    resize(img, (25, 25), interpolation=INTER_AREA)        -> 面积加权缩放
    imencode(".png", img)[1].tofile(p)                     -> PNG 字节（仅调试落盘）

数值对齐（都做过对照，见 Android/README.md 末尾）：
  * 灰度读取走 PIL 的 L 转换，与 cv2.IMREAD_GRAYSCALE 逐像素一致；
  * 缩放按面积权重累加，等价 cv2.INTER_AREA。实测 27x27 -> 25x25 最大差 0.499/255，
    即量化级。古迹寻宝的费用字形判定阈值在 red>205 / green>178，这点误差不翻结论。

没实现的符号一律抛 NotImplementedError：等哪天 skimage 有了 Android 轮子、tayin 真的能
import 成功，它会在这里明确报错，而不是拿假 cv2 静默算出错误轨迹乱画。

桌面端用不到本模块：__init__.py 是先 import cv2，装上了就不装垫片。
"""

from __future__ import annotations

import sys
import types
from io import BytesIO

import numpy as np
from PIL import Image

__version__ = "shim-1"

IMREAD_GRAYSCALE = 0
IMREAD_COLOR = 1
INTER_NEAREST = 0
INTER_LINEAR = 1
INTER_AREA = 3

_PUBLIC = (
    "imdecode",
    "resize",
    "imencode",
    "IMREAD_GRAYSCALE",
    "IMREAD_COLOR",
    "INTER_NEAREST",
    "INTER_LINEAR",
    "INTER_AREA",
)


def _as_uint8_array(buf) -> np.ndarray:
    if isinstance(buf, (bytes, bytearray, memoryview)):
        return np.frombuffer(bytes(buf), dtype=np.uint8)
    return np.asarray(buf, dtype=np.uint8).reshape(-1)


def imdecode(buf, flags=IMREAD_COLOR):
    """等价 cv2.imdecode：输入是文件字节（这里通常来自 np.fromfile(...)）。失败返回 None。"""
    data = _as_uint8_array(buf)
    if data.size == 0:
        return None
    try:
        img = Image.open(BytesIO(data.tobytes()))
        img.load()
    except Exception:  # noqa: BLE001 - cv2 解不开时也是返回 None，不抛
        return None
    if flags == IMREAD_GRAYSCALE:
        return np.array(img.convert("L"), dtype=np.uint8)
    rgb = np.array(img.convert("RGB"), dtype=np.uint8)
    return rgb[:, :, ::-1].copy()  # cv2 的通道序是 BGR


def _area_weights(n: int, d: int):
    """把长度 n 的一维切成 d 段，每段给出「原下标区间 + 归一化权重」。"""
    scale = n / d
    out = []
    for i in range(d):
        a, b = i * scale, (i + 1) * scale
        ia, ib = int(np.floor(a)), min(int(np.ceil(b)), n)
        w = np.array(
            [max(0.0, min(b, k + 1) - max(a, k)) for k in range(ia, ib)],
            dtype=np.float64,
        )
        total = w.sum()
        out.append((ia, ib, w / total if total > 0 else w))
    return out


def _resize_area(src: np.ndarray, dh: int, dw: int) -> np.ndarray:
    h, w = src.shape[:2]
    work = src.astype(np.float64)
    squeeze = work.ndim == 2
    if squeeze:
        work = work[:, :, None]

    cols = _area_weights(w, dw)
    tmp = np.empty((h, dw, work.shape[2]), dtype=np.float64)
    for i, (ia, ib, wv) in enumerate(cols):
        tmp[:, i, :] = np.tensordot(work[:, ia:ib, :], wv, axes=([1], [0]))

    rows = _area_weights(h, dh)
    out = np.empty((dh, dw, work.shape[2]), dtype=np.float64)
    for j, (ia, ib, wv) in enumerate(rows):
        out[j, :, :] = np.tensordot(wv, tmp[ia:ib, :, :], axes=([0], [0]))

    if squeeze:
        out = out[:, :, 0]
    return out


def resize(src, dsize, dst=None, fx=0.0, fy=0.0, interpolation=INTER_LINEAR):
    """只实现 INTER_AREA（缩小用的面积平均）。其它插值方式直接报错，别静默算错。"""
    arr = np.asarray(src)
    if arr.ndim not in (2, 3):
        raise ValueError(f"resize 只吃 2D/3D 图像，收到 shape={arr.shape}")
    if interpolation != INTER_AREA:
        raise NotImplementedError(
            f"cv2 垫片只实现了 INTER_AREA，收到 interpolation={interpolation}"
        )
    if dsize:
        dw, dh = int(dsize[0]), int(dsize[1])
    elif fx and fy:
        dh, dw = int(round(arr.shape[0] * fy)), int(round(arr.shape[1] * fx))
    else:
        raise ValueError("resize 需要 dsize 或 fx/fy")
    if dh <= 0 or dw <= 0:
        raise ValueError(f"resize 目标尺寸非法：{dw}x{dh}")

    out = _resize_area(arr, dh, dw)
    if arr.dtype == np.uint8:
        return np.floor(out + 0.5).clip(0, 255).astype(np.uint8)
    return out.astype(arr.dtype)


def imencode(ext, img, params=None):
    """等价 cv2.imencode：返回 (True, uint8 一维数组)。img 按 BGR 解释，与 cv2 一致。"""
    arr = np.asarray(img)
    if arr.ndim == 3:
        if arr.shape[2] != 3:
            raise NotImplementedError(f"imencode 只支持 1/3 通道，收到 {arr.shape}")
        arr = arr[:, :, ::-1]  # BGR -> RGB
    pil = Image.fromarray(arr.astype(np.uint8) if arr.dtype != np.uint8 else arr)
    buf = BytesIO()
    suffix = (ext or ".png").lower()
    pil.save(buf, format="JPEG" if suffix in (".jpg", ".jpeg") else "PNG")
    return True, np.frombuffer(buf.getvalue(), dtype=np.uint8)


class MissingSymbol(NotImplementedError, AttributeError):
    """没实现的符号。

    同时是 AttributeError，是为了让 `from cv2 import xxx` 走 Python 的既有转换变成 ImportError，
    被上游那些 `try: from .任务 import * except ImportError:` 兜住——否则一个没实现的名字就会
    在 agent 启动时把整包 import 链炸掉。
    """


def __getattr__(name):
    if name.startswith("__") and name.endswith("__"):
        raise AttributeError(name)
    raise MissingSymbol(
        f"cv2 垫片未实现 {name}（只有 {', '.join(_PUBLIC)}）；"
        "依赖这个符号的任务请不要在手机上跑"
    )


def install() -> None:
    """把垫片注册成 sys.modules['cv2']。已存在真 cv2 时什么都不做。"""
    if "cv2" in sys.modules:
        return
    mod = types.ModuleType("cv2")
    mod.__doc__ = __doc__
    mod.__file__ = __file__
    mod.__version__ = __version__
    for name in _PUBLIC:
        setattr(mod, name, globals()[name])
    mod.__getattr__ = __getattr__  # PEP 562：模块级 __getattr__ 才能拦未知符号
    sys.modules["cv2"] = mod
