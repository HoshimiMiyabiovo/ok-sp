"""馨西亚二世空中 E 技能轮盘（猫耳转盘）高亮区与指针读屏判定。

2026-12-26 1080p 公测实机视频（BV1J4mXzHEhn + BV1N8C1zaEAP 交叉验证）取证结论：
- 馨西亚二世按 E 骑上蛋糕球起跳后，在画面固定位置出现猫耳圆形转盘：
  1920x1080 下圆心约 (1200, 514)，轨道半径 r≈83px，外框 r≈91.5px，正下方为 [E] 键帽
  (1186, 625, 28, 29)，对应导出模板 `cynthia_dial_e_key`。
- 常规跳跃轮盘：左侧轨道有一段亮黄色高亮区（约占圆周 25%~35%），白金指针从 12 点钟起
  顺时针旋转（约 165°/s）；指针进入亮黄色区域时按 E 额外积累蓬松值（连续命中 2 次即满 100）。
- 满蓬松值终结轮盘：整圈 360° 轨道全部亮起金黄（arc_coverage >= 0.72），此时直接按 E
  即可释放「强化跃击」（全队伤害加深 +12%，持续 50s）。

本模块用极坐标采样（180 档 = 2° 步长）同时识别高亮弧段与旋转指针角度（不假设高亮区固定
在同一角度），单帧耗时 < 1ms，不影响 30fps 红黄闪光轮询。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

CYNTHIA_DIAL_KEY_FEATURE = "cynthia_dial_e_key"
# [E] 键帽搜索区（相对整帧比例）：覆盖 (1186, 625, 28, 29)@1080p 及小幅偏移
CYNTHIA_DIAL_KEY_SEARCH_RECT = (0.58, 0.54, 0.67, 0.65)
CYNTHIA_DIAL_KEY_THRESHOLD = 0.72

_REF_HEIGHT = 1080.0
# [E] 键帽顶边 (y=625) 到转盘圆心 (y=514) 的垂直距离（1080p 基准像素）
_CENTER_OFFSET_Y_REF = 111.0
_TRACK_RADII_REF = np.array([80.5, 82.0, 83.5, 85.0], dtype=np.float32)
_BEZEL_RADII_REF = np.array([89.5, 92.0, 94.5], dtype=np.float32)
_TIP_RADII_REF = np.linspace(66.0, 90.0, 10, dtype=np.float32)
_SHAFT_RADII_REF = np.linspace(22.0, 66.0, 12, dtype=np.float32)

_N_ANGLES = 180
_THETAS = np.linspace(0.0, 2.0 * np.pi, _N_ANGLES, endpoint=False, dtype=np.float32)
_SIN_T = np.sin(_THETAS)
_COS_T = np.cos(_THETAS)

# 判定门槛（BV1J4mXzHEhn 99.8s..106.5s 逐帧 + ok_templates 全量 40+ 负样本零误报校准）
MIN_BEZEL_RATIO = 0.55
MIN_ARC_COVERAGE = 0.12
FULL_RING_ARC_COVERAGE = 0.72
MIN_POINTER_SCORE = 0.45
# 顺时针提前量（档数，1 档 = 2°）：补偿单帧抓帧/发键延迟（指针约 165°/s，6° ≈ 36ms）
POINTER_LEAD_BINS = 3


@dataclass(frozen=True)
class CynthiaDialState:
    """馨西亚二世空中 E 轮盘的单帧解析结果。"""

    present: bool = False
    trigger: bool = False
    full_ring: bool = False
    arc_coverage: float = 0.0
    bezel_ratio: float = 0.0
    pointer_deg: float = -1.0
    pointer_score: float = 0.0
    in_arc: bool = False


def _unpack_box(box):
    if box is None:
        return None
    if isinstance(box, (tuple, list)) and len(box) == 4:
        x, y, w, h = box
    else:
        x = getattr(box, "x", None)
        y = getattr(box, "y", None)
        w = getattr(box, "width", None)
        h = getattr(box, "height", None)
    if None in (x, y, w, h):
        return None
    x, y, w, h = float(x), float(y), float(w), float(h)
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _sample_hsv_bgr(frame: np.ndarray, cx: float, cy: float, radii: np.ndarray):
    height, width = frame.shape[:2]
    xs = np.clip(np.round(cx + _SIN_T[:, None] * radii[None, :]).astype(np.int32), 0, width - 1)
    ys = np.clip(np.round(cy - _COS_T[:, None] * radii[None, :]).astype(np.int32), 0, height - 1)
    bgr = frame[ys, xs]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return bgr, hsv


def analyze_cynthia_dial(frame, key_box) -> CynthiaDialState:
    """以匹配到的 [E] 键帽框为锚点，解析猫耳转盘是否可见、亮区范围及指针是否命中亮区。"""
    if frame is None or not hasattr(frame, "shape") or len(frame.shape) < 3 or frame.shape[2] < 3:
        return CynthiaDialState()
    rect = _unpack_box(key_box)
    if rect is None:
        return CynthiaDialState()
    height, width = frame.shape[:2]
    if height < 120 or width < 120:
        return CynthiaDialState()
    bgr_frame = frame[:, :, :3]
    bx, by, bw, _bh = rect
    sy = height / _REF_HEIGHT
    cx = bx + bw / 2.0
    cy = by - _CENTER_OFFSET_Y_REF * sy
    if cy < 0 or cy >= height or cx < 0 or cx >= width:
        return CynthiaDialState()

    # 1. 外框环（红棕/金橙猫耳圆环）校验，排除普通场景里的孤立 E 键帽
    _bezel_bgr, bezel_hsv = _sample_hsv_bgr(bgr_frame, cx, cy, _BEZEL_RADII_REF * sy)
    bh, bs, bv = bezel_hsv[:, :, 0], bezel_hsv[:, :, 1], bezel_hsv[:, :, 2]
    bezel_ratio = float((((bh <= 25) | (bh >= 165)) & (bs >= 45) & (bv >= 75)).mean())

    # 2. 轨道环亮黄色高亮区（常规约 25%~35%，满蓬松全环金光 >= 72%）
    track_bgr, track_hsv = _sample_hsv_bgr(bgr_frame, cx, cy, _TRACK_RADII_REF * sy)
    th, ts, tv = track_hsv[:, :, 0], track_hsv[:, :, 1], track_hsv[:, :, 2]
    tg = track_bgr[:, :, 1]
    tr = track_bgr[:, :, 2]
    is_yellow = (th >= 12) & (th <= 42) & (tv >= 205) & (ts >= 40) & (tr >= 205) & (tg >= 180)
    arc_mask = is_yellow.mean(axis=1) >= 0.5
    arc_coverage = float(arc_mask.mean())

    if bezel_ratio < MIN_BEZEL_RATIO or arc_coverage < MIN_ARC_COVERAGE:
        return CynthiaDialState(
            present=False,
            arc_coverage=arc_coverage,
            bezel_ratio=bezel_ratio,
        )

    # 3. 顺时针旋转指针（纯白箭头尖端 + 淡金指针杆）
    _tip_bgr, tip_hsv = _sample_hsv_bgr(bgr_frame, cx, cy, _TIP_RADII_REF * sy)
    tip_white = ((tip_hsv[:, :, 2] >= 225) & (tip_hsv[:, :, 1] <= 80)).mean(axis=1)

    _shaft_bgr, shaft_hsv = _sample_hsv_bgr(bgr_frame, cx, cy, _SHAFT_RADII_REF * sy)
    sh, ss, sv = shaft_hsv[:, :, 0], shaft_hsv[:, :, 1], shaft_hsv[:, :, 2]
    shaft_bright = ((sv >= 185) & ((ss <= 125) | ((sh >= 15) & (sh <= 48)))).mean(axis=1)

    ptr_raw = 0.65 * tip_white + 0.35 * shaft_bright
    ptr_smooth = np.convolve(np.r_[ptr_raw[-1], ptr_raw, ptr_raw[0]], [0.25, 0.5, 0.25], mode="valid")
    best_idx = int(np.argmax(ptr_smooth))
    pointer_score = float(ptr_smooth[best_idx])
    pointer_deg = best_idx * (360.0 / _N_ANGLES)

    full_ring = arc_coverage >= FULL_RING_ARC_COVERAGE
    in_arc = any(bool(arc_mask[(best_idx + offset) % _N_ANGLES]) for offset in range(POINTER_LEAD_BINS + 1))
    trigger = full_ring or (pointer_score >= MIN_POINTER_SCORE and in_arc)
    return CynthiaDialState(
        present=True,
        trigger=trigger,
        full_ring=full_ring,
        arc_coverage=arc_coverage,
        bezel_ratio=bezel_ratio,
        pointer_deg=pointer_deg,
        pointer_score=pointer_score,
        in_arc=in_arc,
    )
