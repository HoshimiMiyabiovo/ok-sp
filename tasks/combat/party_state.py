"""队伍轮盘状态读屏：力竭（exhausted）红弧检测（纯只读，不发送任何输入）。

注：2026-12-21 已从战斗主链路（BaseCombatTask）摘除该判定（避免误判），当前全仓无运行时调用，
本模块仅作为历史取证实现保留。

2026-12-19 实机 20:41 截图取证（ok_templates/combat_party_exhausted.png）：
- 力竭槽位头像变暗/发灰，外圈出现饱和红色竖向弧标（1080p 约 24x59 px）；
- 未力竭槽位没有该竖弧；阿芙粉红头发也在框内，但位于头像内部（高约 28-35px、
  非右半竖长弧），不能简单数整框红色像素；
- 切到力竭角色时游戏提示「角色已经力竭，无法继续战斗」并拒绝切换。
判定只认右半框内「高 >= 0.40H、宽 <= 0.40W、高 >= 1.6 宽、归一化面积 >= 80」
的饱和红色连通域；全量夹具（主世界/队伍轮盘/战斗 HUD/脱战/闪光视频帧/日常页）
只有该力竭帧的 1 号侦探与 4 号考狄莱两个槽位命中，其余不命中。
"""

from __future__ import annotations

import cv2
import numpy as np

# HSV 饱和红（OpenCV H: 0-179, S/V: 0-255）；取力竭红弧实测口径
EXHAUSTED_RED_HUE_LOW = 10
EXHAUSTED_RED_HUE_HIGH = 170
EXHAUSTED_RED_SAT_MIN = 140
EXHAUSTED_RED_VAL_MIN = 120
# 竖向弧标几何门槛（相对槽位框宽高）
EXHAUSTED_ARC_MIN_CENTER_X = 0.55
EXHAUSTED_ARC_MIN_HEIGHT = 0.40
EXHAUSTED_ARC_MAX_WIDTH = 0.40
EXHAUSTED_ARC_MIN_ASPECT = 1.6
# 归一化到参考槽位框（115x112）的红色像素面积门槛
EXHAUSTED_ARC_MIN_AREA = 80.0
EXHAUSTED_REFERENCE_BOX_AREA = 115.0 * 112.0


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
        x, y, w, h = int(x), int(y), int(w), int(h)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def slot_is_exhausted(frame, box) -> bool:
    """槽位框内是否检测到力竭红弧标。frame 为 BGR ndarray，box 为已缩放的槽位框。"""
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
    frame_h, frame_w = frame.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(frame_w, x + w), min(frame_h, y + h)
    if x2 <= x1 or y2 <= y1:
        return False
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    try:
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    except Exception:
        return False
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    mask = (((hue <= EXHAUSTED_RED_HUE_LOW) | (hue >= EXHAUSTED_RED_HUE_HIGH))
            & (sat >= EXHAUSTED_RED_SAT_MIN) & (val >= EXHAUSTED_RED_VAL_MIN))
    if not bool(mask.any()):
        return False
    num, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    crop_w, crop_h = crop.shape[1], crop.shape[0]
    area_scale = EXHAUSTED_REFERENCE_BOX_AREA / float(crop_w * crop_h)
    for index in range(1, num):
        cx, _cy, cw, ch, area = (int(v) for v in stats[index])
        if cx + cw / 2.0 < EXHAUSTED_ARC_MIN_CENTER_X * crop_w:
            continue
        if ch < EXHAUSTED_ARC_MIN_HEIGHT * crop_h:
            continue
        if cw > EXHAUSTED_ARC_MAX_WIDTH * crop_w:
            continue
        if ch < EXHAUSTED_ARC_MIN_ASPECT * cw:
            continue
        if area * area_scale < EXHAUSTED_ARC_MIN_AREA:
            continue
        return True
    return False
