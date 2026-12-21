"""处决提示读屏：F 键帽 + 红白圆环校验（纯只读，不发送任何输入）。

2026-12-19 实机截图取证（ok_templates/combat_execute_prompt.png，1919x1079，左下 UID/延迟已涂黑）：
- 敌人可处决时画面出现 F 键帽（深色圆角方框 + 米色衬线 F），外围一圈红/白圆环；
- 键帽图标与其它按键提示同风格（「F 开启历练」交互提示、侦探行令页的 E/Q 键帽），
  只靠键帽模板会误报：29x29 模板在 pass_tabs_chron/track 的 E 键帽上原始得分 0.638、
  「F 开启历练」0.606；关闭稳健兜底前，整帧多尺度兜底还会在普通战斗帧命中 0.71~0.75。
  因此模板命中后必须再校验键帽外围的红、白圆环。
- 正样本：本机实机帧 + 两帧含处决提示的公测视频帧（combat_flash_fire_negative_n8_10606/10515.jpg，
  未用稳健兜底时原始得分 0.77~0.79）；红环占比 47%~88%、白弧占比 10%~29%；
  所有负样本帧红环占比 0%、白弧占比 <=1.2%；阈值取红环 >=10%、白弧 >=3%。

只读：不点击、不按键。由 BaseCombatTask.find_execute_prompt / is_execute_prompt_visible 调用。
"""

from __future__ import annotations

import cv2
import numpy as np

EXECUTE_PROMPT_FEATURE = "combat_execute_prompt"
# HSV 口径（OpenCV H: 0-179, S/V: 0-255）
PROMPT_RING_RED_HUE_LOW = 12
PROMPT_RING_RED_HUE_HIGH = 165
PROMPT_RING_RED_SAT_MIN = 110
PROMPT_RING_RED_VAL_MIN = 100
PROMPT_RING_WHITE_SAT_MAX = 70
PROMPT_RING_WHITE_VAL_MIN = 200
# 圆环半径相对键帽框平均边长（实机 29x29 键帽：红环约 16~33px，白弧约 26~39px）
PROMPT_RING_RED_RANGE = (0.55, 1.15)
PROMPT_RING_WHITE_RANGE = (0.90, 1.35)
PROMPT_RING_RED_MIN_RATIO = 0.10
PROMPT_RING_WHITE_MIN_RATIO = 0.03
MIN_KEYCAP_SIDE = 8.0


def _box_rect(box):
    """取 Box/tuple 的 (x, y, w, h)；字段缺失或非法返回 None。"""
    if box is None:
        return None
    x = getattr(box, "x", None)
    y = getattr(box, "y", None)
    w = getattr(box, "width", None)
    h = getattr(box, "height", None)
    if x is None or y is None or w is None or h is None:
        if isinstance(box, (tuple, list)) and len(box) >= 4:
            x, y, w, h = box[:4]
        else:
            return None
    try:
        x, y, w, h = int(round(float(x))), int(round(float(y))), int(round(float(w))), int(round(float(h)))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def execute_prompt_ring_present(frame, box) -> bool:
    """键帽框外围是否同时存在红色光环与白色弧线（处决提示的圆环特征）。

    frame 为 BGR ndarray，box 为键帽模板命中框。只读；帧/框非法、越界或颜色占比不足返回 False。
    占比分母为落在画面内的圆环区域面积，因此不同分辨率/缩放比例下口径一致。
    """
    if frame is None:
        return False
    try:
        if getattr(frame, "ndim", 0) < 3 or frame.shape[0] <= 0 or frame.shape[1] <= 0:
            return False
    except Exception:
        return False
    rect = _box_rect(box)
    if rect is None:
        return False
    x, y, w, h = rect
    side = (w + h) / 2.0
    if side < MIN_KEYCAP_SIDE:
        return False
    cx, cy = x + w / 2.0, y + h / 2.0
    outer_radius = max(PROMPT_RING_RED_RANGE[1], PROMPT_RING_WHITE_RANGE[1]) * side
    frame_h, frame_w = frame.shape[:2]
    x0 = max(0, int(np.floor(cx - outer_radius)) - 1)
    y0 = max(0, int(np.floor(cy - outer_radius)) - 1)
    x1 = min(frame_w, int(np.ceil(cx + outer_radius)) + 2)
    y1 = min(frame_h, int(np.ceil(cy + outer_radius)) + 2)
    if x1 <= x0 or y1 <= y0:
        return False
    crop = frame[y0:y1, x0:x1]
    if getattr(crop, "ndim", 0) == 3 and crop.shape[2] > 3:
        crop = crop[:, :, :3]
    try:
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    except Exception:
        return False
    hue, sat, val = hsv[:, :, 0].astype(np.int16), hsv[:, :, 1].astype(np.int16), hsv[:, :, 2].astype(np.int16)
    red_mask = (((hue <= PROMPT_RING_RED_HUE_LOW) | (hue >= PROMPT_RING_RED_HUE_HIGH))
                & (sat >= PROMPT_RING_RED_SAT_MIN) & (val >= PROMPT_RING_RED_VAL_MIN))
    white_mask = (sat <= PROMPT_RING_WHITE_SAT_MAX) & (val >= PROMPT_RING_WHITE_VAL_MIN)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    red_lo, red_hi = PROMPT_RING_RED_RANGE[0] * side, PROMPT_RING_RED_RANGE[1] * side
    white_lo, white_hi = PROMPT_RING_WHITE_RANGE[0] * side, PROMPT_RING_WHITE_RANGE[1] * side
    red_ring = (dist >= red_lo) & (dist <= red_hi)
    white_ring = (dist >= white_lo) & (dist <= white_hi)
    red_total = int(red_ring.sum())
    white_total = int(white_ring.sum())
    if red_total <= 0 or white_total <= 0:
        return False
    red_ratio = int((red_mask & red_ring).sum()) / float(red_total)
    white_ratio = int((white_mask & white_ring).sum()) / float(white_total)
    return red_ratio >= PROMPT_RING_RED_MIN_RATIO and white_ratio >= PROMPT_RING_WHITE_MIN_RATIO
