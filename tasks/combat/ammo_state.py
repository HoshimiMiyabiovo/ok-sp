"""主角（侦探）弹药读数：HUD 能量条上方 6 格子弹图标，亮着的格数 = 剩余子弹。

2026-12-19 使用者口径：E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E 不受子弹
数量限制，能量条（重力势能）满就能放。实机夹具（均 1080p 脱敏帧）：
- ok_templates/combat_hud_full_ammo.png：6/6 全亮；
- ok_templates/daily_training_combat.png：6/6；
- ok_templates/combat_hud_energy_full.png / combat_hud.png：2/6；
- ok_templates/combat_hud_energy_partial.png：4/6。

每格子弹图标在 1919x1079 参考帧上是 18px 间距的固定槽位；按 6 个槽位内亮像素占比
判定该格是否点亮，不靠猜剩余格数。
"""

from __future__ import annotations

import numpy as np

BULLET_SLOT_COUNT = 6
BULLET_REFERENCE_SIZE = (1919, 1079)
BULLET_SLOT_X0 = 802.0
BULLET_SLOT_STEP = 18.0
BULLET_SLOT_WIDTH = 18.0
BULLET_SLOT_Y0 = 952.0
BULLET_SLOT_Y1 = 970.0
BULLET_BRIGHT_THRESHOLD = 200
BULLET_LIT_RATIO_THRESHOLD = 0.12


def count_bullets(frame) -> int | None:
    """读 6 格子弹图标中亮着的格数（0~6）；帧缺失/格式异常返回 None。"""
    if frame is None:
        return None
    try:
        arr = np.asarray(frame)
    except Exception:  # noqa: BLE001
        return None
    if arr.ndim == 2:
        brightness = arr
    elif arr.ndim == 3 and arr.shape[2] >= 3:
        brightness = arr[..., :3].max(axis=2)
    else:
        return None
    if brightness.size == 0:
        return None
    if brightness.dtype.kind == "f" and float(brightness.max()) <= 1.5:
        brightness = brightness * 255.0
    height, width = brightness.shape[:2]
    if height <= 0 or width <= 0:
        return None
    scale_x = width / BULLET_REFERENCE_SIZE[0]
    scale_y = height / BULLET_REFERENCE_SIZE[1]
    lit = 0
    for index in range(BULLET_SLOT_COUNT):
        x0 = int(round((BULLET_SLOT_X0 + BULLET_SLOT_STEP * index) * scale_x))
        x1 = int(round((BULLET_SLOT_X0 + BULLET_SLOT_STEP * index + BULLET_SLOT_WIDTH) * scale_x))
        y0 = int(round(BULLET_SLOT_Y0 * scale_y))
        y1 = int(round(BULLET_SLOT_Y1 * scale_y))
        x0 = max(0, min(width, x0))
        x1 = max(0, min(width, x1))
        y0 = max(0, min(height, y0))
        y1 = max(0, min(height, y1))
        if x1 <= x0 or y1 <= y0:
            return None
        region = brightness[y0:y1, x0:x1]
        bright_ratio = float((region >= BULLET_BRIGHT_THRESHOLD).mean())
        if bright_ratio >= BULLET_LIT_RATIO_THRESHOLD:
            lit += 1
    return lit
