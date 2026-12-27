"""反应釜「奇袭就绪」切换槽读屏（纯只读）。

2026-12-27 基于 22 张 1080p 实机/测试夹具（ok_templates/）与两段 1080p 实战录像全量扫描
（BV1rAS3zCEky / 本机 2026-12-21 录像，约 460 帧）标定：
- 队伍轮盘中心的反应釜圆心参考坐标 ``(209, 895)``（1920x1080，按当前帧宽高比例缩放），
  与 ``base_task.PARTY_SLOT_BOXES`` 四槽位几何一致。
- 三态分离度（实测 0 误报 / 0 漏判）：
  1. **战斗奇袭就绪（满格金色熔岩纹理）**：
     ``gold_ratio`` 0.498~0.579、``gold_bright_ratio`` 0.161~0.254、``quadrant_min_gold`` ≥ 0.30、
     ``sat_median`` 184~203、``val_median`` 110~119、``val_p85`` 152~169、``val_std`` 38.8~48.2，
     外圈厚黑墨环（r=54..86）``ink_frac`` ≥ 0.10、``ink_sectors`` ≥ 4。
  2. **战斗未满 / 充能中（暗色或灰褐液面）**：``gold_ratio == 0.000``、``gold_bright_ratio == 0.000``。
  3. **非战斗轮盘（半透明暗金）/ 奇袭触发瞬间白黄闪 / 大招全屏特写**：
     - 非战斗：``gold_ratio`` 0.211~0.245、``gold_bright_ratio`` 0.016~0.072、``val_p85`` 120~128；
     - 触发瞬间白黄闪：``sat_median`` 94~128（被冲淡）；
     - 大招全屏金火特写：``val_median`` ≥ 186、``val_p85`` ≥ 194、``val_std`` 2.9~13.8、无墨环。

说明：本模块只输出「0.0 未就绪/未知」或「1.0 满格可触发奇袭」，不猜测未取证的中间百分比。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

CAULDRON_REFERENCE_SIZE = (1920.0, 1080.0)
CAULDRON_CENTER = (209.0, 895.0)
CAULDRON_INNER_RADIUS = 34.0
CAULDRON_INK_RING_RANGE = (54.0, 86.0)
CAULDRON_SAMPLE_RADIUS = 92.0

# 熔岩金色液体阈值（HSV：OpenCV H∈[0,179]）
GOLD_HUE_RANGE = (14, 32)
GOLD_SAT_MIN = 110
GOLD_VAL_MIN = 110
GOLD_BRIGHT_HUE_RANGE = (14, 34)
GOLD_BRIGHT_SAT_MIN = 90
GOLD_BRIGHT_VAL_MIN = 150

# 判定阈值（相对实测分离区间留足余量）
CAULDRON_GOLD_MIN = 0.38
CAULDRON_GOLD_BRIGHT_MIN = 0.12
CAULDRON_QUADRANT_GOLD_MIN = 0.25
CAULDRON_SAT_MEDIAN_MIN = 155.0
CAULDRON_VAL_MEDIAN_RANGE = (95.0, 145.0)
CAULDRON_VAL_P85_RANGE = (138.0, 195.0)
CAULDRON_VAL_STD_MIN = 22.0

# 战斗态轮盘外围厚黑墨环（过滤大招全屏金火/菜单背景）
CAULDRON_INK_VAL_MAX = 50
CAULDRON_INK_FRAC_MIN = 0.06
CAULDRON_INK_SECTOR_COUNT = 12
CAULDRON_INK_SECTOR_FRAC_MIN = 0.08
CAULDRON_INK_SECTORS_MIN = 3


@dataclass(frozen=True)
class CauldronGaugeState:
    ready: bool
    gold_ratio: float = 0.0
    gold_bright_ratio: float = 0.0
    quadrant_min_gold: float = 0.0
    sat_median: float = 0.0
    val_median: float = 0.0
    val_p85: float = 0.0
    val_std: float = 0.0
    ink_frac: float = 0.0
    ink_sectors: int = 0

    @property
    def gauge(self) -> float:
        return 1.0 if self.ready else 0.0


def _as_bgr_frame(frame) -> np.ndarray | None:
    if frame is None:
        return None
    try:
        arr = np.asarray(frame)
    except Exception:  # noqa: BLE001
        return None
    if arr.ndim != 3 or arr.shape[0] <= 0 or arr.shape[1] <= 0 or arr.shape[2] < 3:
        return None
    if arr.shape[2] > 3:
        arr = arr[:, :, :3]
    if arr.dtype != np.uint8:
        if arr.dtype.kind == "f" and float(arr.max()) <= 1.5:
            arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
        else:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
    return arr


def inspect_switch_gauge(
    frame,
    *,
    center: tuple[float, float] = CAULDRON_CENTER,
) -> CauldronGaugeState | None:
    """分析一帧战斗画面的反应釜状态；无帧/越界返回 None。"""
    bgr = _as_bgr_frame(frame)
    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    sx = w / CAULDRON_REFERENCE_SIZE[0]
    sy = h / CAULDRON_REFERENCE_SIZE[1]
    cpx = float(center[0]) * sx
    cpy = float(center[1]) * sy
    rad = max(8, int(round(CAULDRON_SAMPLE_RADIUS * max(sx, sy))))
    x0 = max(0, int(round(cpx)) - rad)
    x1 = min(w, int(round(cpx)) + rad)
    y0 = max(0, int(round(cpy)) - rad)
    y1 = min(h, int(round(cpy)) + rad)
    if x1 <= x0 or y1 <= y0:
        return None

    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx = (xx - cpx) / sx
    dy = (yy - cpy) / sy
    dist = np.sqrt(dx * dx + dy * dy)
    inner = dist <= CAULDRON_INNER_RADIUS
    ink_zone = (dist >= CAULDRON_INK_RING_RANGE[0]) & (dist <= CAULDRON_INK_RING_RANGE[1])
    if not inner.any() or not ink_zone.any():
        return None

    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]

    gold_mask = (
        (hue >= GOLD_HUE_RANGE[0])
        & (hue <= GOLD_HUE_RANGE[1])
        & (sat >= GOLD_SAT_MIN)
        & (val >= GOLD_VAL_MIN)
    )
    gold_bright_mask = (
        (hue >= GOLD_BRIGHT_HUE_RANGE[0])
        & (hue <= GOLD_BRIGHT_HUE_RANGE[1])
        & (sat >= GOLD_BRIGHT_SAT_MIN)
        & (val >= GOLD_BRIGHT_VAL_MIN)
    )
    gold_ratio = float(gold_mask[inner].mean())
    gold_bright_ratio = float(gold_bright_mask[inner].mean())
    sat_median = float(np.median(sat[inner]))
    val_median = float(np.median(val[inner]))
    val_p85 = float(np.percentile(val[inner], 85))
    val_std = float(np.std(val[inner]))

    ang = np.arctan2(dy, dx)
    quadrant_ratios = []
    for i in range(4):
        a0 = -np.pi + i * (np.pi / 2.0)
        a1 = a0 + (np.pi / 2.0)
        q_mask = inner & (ang >= a0) & (ang <= a1 if i == 3 else ang < a1)
        if not q_mask.any():
            quadrant_ratios.append(0.0)
        else:
            quadrant_ratios.append(float(gold_mask[q_mask].mean()))
    quadrant_min_gold = min(quadrant_ratios)

    ink_mask = val < CAULDRON_INK_VAL_MAX
    ink_frac = float(ink_mask[ink_zone].mean())
    ink_sectors = 0
    step = (2.0 * np.pi) / CAULDRON_INK_SECTOR_COUNT
    for k in range(CAULDRON_INK_SECTOR_COUNT):
        a0 = -np.pi + k * step
        a1 = a0 + step
        s_mask = ink_zone & (ang >= a0) & (ang <= a1 if k == CAULDRON_INK_SECTOR_COUNT - 1 else ang < a1)
        if s_mask.any() and float(ink_mask[s_mask].mean()) >= CAULDRON_INK_SECTOR_FRAC_MIN:
            ink_sectors += 1

    ready = (
        gold_ratio >= CAULDRON_GOLD_MIN
        and gold_bright_ratio >= CAULDRON_GOLD_BRIGHT_MIN
        and quadrant_min_gold >= CAULDRON_QUADRANT_GOLD_MIN
        and sat_median >= CAULDRON_SAT_MEDIAN_MIN
        and CAULDRON_VAL_MEDIAN_RANGE[0] <= val_median <= CAULDRON_VAL_MEDIAN_RANGE[1]
        and CAULDRON_VAL_P85_RANGE[0] <= val_p85 <= CAULDRON_VAL_P85_RANGE[1]
        and val_std >= CAULDRON_VAL_STD_MIN
        and ink_frac >= CAULDRON_INK_FRAC_MIN
        and ink_sectors >= CAULDRON_INK_SECTORS_MIN
    )
    return CauldronGaugeState(
        ready=ready,
        gold_ratio=gold_ratio,
        gold_bright_ratio=gold_bright_ratio,
        quadrant_min_gold=quadrant_min_gold,
        sat_median=sat_median,
        val_median=val_median,
        val_p85=val_p85,
        val_std=val_std,
        ink_frac=ink_frac,
        ink_sectors=ink_sectors,
    )


def is_cauldron_ready(frame) -> bool:
    """反应釜是否处于满格金色（奇袭就绪）态；无帧/异常保守返回 False。"""
    state = inspect_switch_gauge(frame)
    return bool(state is not None and state.ready)


def read_switch_gauge(frame) -> float:
    """返回切换槽读数（0.0=未满/未知，1.0=奇袭就绪）。"""
    state = inspect_switch_gauge(frame)
    return 0.0 if state is None else state.gauge
