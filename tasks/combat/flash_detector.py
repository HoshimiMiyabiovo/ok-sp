"""白银之城红/黄光（化解/闪避）闪光检测器。

依据 2026-12-16 对公测 1080p 实战视频的逐帧分析（B 站二压，实机阈值需放宽/微调）：
- 黄光 → 按鼠标右键「化解」，成功后接攻击打反击；红光 → 不可格挡，只能按 Shift「闪避」；
- 红黄光不是敌人持续描边，而是敌人出手瞬间的全屏彩色十字/星芒闪光（横竖光束贯穿屏幕）；
- 时长很短：黄光约 3 帧 ≈ 0.10s、红光约 4 帧 ≈ 0.13s，必须逐帧（约 30fps）抓帧，
  首帧检测到就立刻按键，不能等闪烁结束再确认；
- 颜色（OpenCV HSV，H 0-179）：
  黄：H 10-45（核心 15-23），松阈值 S>=70、V>=170；中心过曝偏白；
  红：H<=8 或 H>=170（实测 170-178），S>=120、V>=140；
- 十字形状判据（先排除顶部/底部/左下轮盘/右下技能 HUD）：
  取 13px 横/竖带算覆盖率 row_cov/col_cov（带内任一像素覆盖全宽/全高的比例）
  与带内像素占比 row_frac/col_frac（带内像素数 / 全部颜色像素数）；
  红：total >= 50k 且 row_cov >= 0.50、col_cov >= 0.35、row_frac >= 0.08、col_frac >= 0.03；
  （取证口径为 row_cov >= 0.55、row_frac >= 0.09；实测 41s 红光帧 row_cov≈0.546、
   row_frac≈0.105，B 站二压帧临界，阈值各留一点余量）；
  黄：total >= 40k 且 (row_cov >= 0.40 或 col_cov >= 0.45) 且 (row_frac >= 0.12 或 col_frac >= 0.10)；
- 另加「相对上一帧的颜色像素突增」过滤（spike）：与最近一帧的颜色像素数比较，
  当前像素数没有明显突增就抑制（同一段 3-4 帧闪光只按键一次、常驻红/黄色场景不重复触发）。

本模块只做纯读帧识别（输入 BGR ndarray，输出检测结果/指标），不发按键；
按键反应由 BaseCombatTask.react_to_flash / 角色轴负责。阈值与排除区在 1080p 上标定，
其它分辨率按面积/高度缩放；视频二压后的实机阈值仍需实机校准。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

KIND_RED = "red"
KIND_YELLOW = "yellow"

REF_WIDTH = 1920
REF_HEIGHT = 1080
BAND_PIXELS = 13
# 归一化排除区 (x1, y1, x2, y2)：顶部敌人血条/小地图、底部玩家血条、左下轮盘、右下 E/Q 技能图标
DEFAULT_EXCLUDED_RECTS = (
    (0.00, 0.00, 1.00, 0.12),
    (0.00, 0.84, 1.00, 1.00),
    (0.00, 0.68, 0.22, 1.00),
    (0.80, 0.72, 1.00, 1.00),
)


@dataclass(frozen=True)
class FlashThresholds:
    red_h_max: int = 8
    red_h_min_wrap: int = 170
    red_s_min: int = 120
    red_v_min: int = 140
    yellow_h_min: int = 10
    yellow_h_max: int = 45
    yellow_s_min: int = 70
    yellow_v_min: int = 170
    band_pixels: int = BAND_PIXELS
    red_total_min: int = 50000
    red_row_cov_min: float = 0.50
    red_col_cov_min: float = 0.35
    red_row_frac_min: float = 0.08
    red_col_frac_min: float = 0.03
    yellow_total_min: int = 40000
    yellow_row_cov_min: float = 0.40
    yellow_col_cov_min: float = 0.45
    yellow_row_frac_min: float = 0.12
    yellow_col_frac_min: float = 0.10


@dataclass(frozen=True)
class FlashMetrics:
    kind: str
    total: int
    row_cov: float
    col_cov: float
    row_frac: float
    col_frac: float
    row_band: tuple[int, int]
    col_band: tuple[int, int]
    detected: bool


@dataclass(frozen=True)
class FlashDetection:
    """一次闪光判定；红黄同时满足时按更危险的红光返回。"""

    kind: str
    red: FlashMetrics
    yellow: FlashMetrics


def _color_mask(hsv: np.ndarray, kind: str, thresholds: FlashThresholds) -> np.ndarray:
    h = hsv[:, :, 0]
    s = hsv[:, :, 1]
    v = hsv[:, :, 2]
    if kind == KIND_RED:
        hue_ok = (h <= thresholds.red_h_max) | (h >= thresholds.red_h_min_wrap)
        return hue_ok & (s >= thresholds.red_s_min) & (v >= thresholds.red_v_min)
    if kind == KIND_YELLOW:
        hue_ok = (h >= thresholds.yellow_h_min) & (h <= thresholds.yellow_h_max)
        return hue_ok & (s >= thresholds.yellow_s_min) & (v >= thresholds.yellow_v_min)
    raise ValueError(f"unknown flash kind: {kind!r}")


def _apply_exclusions(mask: np.ndarray, excluded_rects=DEFAULT_EXCLUDED_RECTS) -> np.ndarray:
    height, width = mask.shape[:2]
    excluded = np.zeros_like(mask, dtype=bool)
    for x1, y1, x2, y2 in excluded_rects:
        left = max(0, min(width, int(round(x1 * width))))
        right = max(0, min(width, int(round(x2 * width))))
        top = max(0, min(height, int(round(y1 * height))))
        bottom = max(0, min(height, int(round(y2 * height))))
        if right > left and bottom > top:
            excluded[top:bottom, left:right] = True
    return mask & ~excluded


def _best_band(profile: np.ndarray, band: int) -> tuple[int, int]:
    """返回长度为 band 的最大像素和窗口 (start, end)。"""
    length = int(profile.shape[0])
    if length <= 0:
        return 0, 0
    band = max(1, min(int(band), length))
    prefix = np.concatenate(([0], np.cumsum(profile, dtype=np.int64)))
    sums = prefix[band:] - prefix[:-band]
    start = int(np.argmax(sums))
    return start, start + band


def analyze_flash(
    frame: np.ndarray,
    kind: str,
    thresholds: FlashThresholds | None = None,
    excluded_rects=DEFAULT_EXCLUDED_RECTS,
) -> FlashMetrics:
    """对单帧做指定颜色（red/yellow）的十字闪光指标计算（无状态）。"""
    if frame is None or getattr(frame, "ndim", 0) != 3 or frame.shape[2] < 3:
        raise ValueError("frame must be a BGR image with 3 channels")
    thresholds = thresholds or FlashThresholds()
    height, width = frame.shape[:2]
    hsv = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)
    mask = _apply_exclusions(_color_mask(hsv, kind, thresholds), excluded_rects)
    total = int(mask.sum())
    band = max(1, int(round(thresholds.band_pixels * height / REF_HEIGHT)))
    if total <= 0:
        empty = (0, 0)
        return FlashMetrics(kind=kind, total=0, row_cov=0.0, col_cov=0.0,
                            row_frac=0.0, col_frac=0.0, row_band=empty, col_band=empty,
                            detected=False)
    rows = mask.sum(axis=1)
    cols = mask.sum(axis=0)
    row_y1, row_y2 = _best_band(rows, band)
    col_x1, col_x2 = _best_band(cols, band)
    row_band_pixels = int(rows[row_y1:row_y2].sum())
    col_band_pixels = int(cols[col_x1:col_x2].sum())
    row_cov = float(mask[row_y1:row_y2, :].any(axis=0).sum()) / width
    col_cov = float(mask[:, col_x1:col_x2].any(axis=1).sum()) / height
    row_frac = row_band_pixels / total
    col_frac = col_band_pixels / total
    area_scale = (width * height) / float(REF_WIDTH * REF_HEIGHT)
    if kind == KIND_RED:
        detected = (
            total >= thresholds.red_total_min * area_scale
            and row_cov >= thresholds.red_row_cov_min
            and col_cov >= thresholds.red_col_cov_min
            and row_frac >= thresholds.red_row_frac_min
            and col_frac >= thresholds.red_col_frac_min
        )
    elif kind == KIND_YELLOW:
        detected = (
            total >= thresholds.yellow_total_min * area_scale
            and (row_cov >= thresholds.yellow_row_cov_min or col_cov >= thresholds.yellow_col_cov_min)
            and (row_frac >= thresholds.yellow_row_frac_min or col_frac >= thresholds.yellow_col_frac_min)
        )
    else:
        raise ValueError(f"unknown flash kind: {kind!r}")
    return FlashMetrics(
        kind=kind,
        total=total,
        row_cov=row_cov,
        col_cov=col_cov,
        row_frac=row_frac,
        col_frac=col_frac,
        row_band=(row_y1, row_y2),
        col_band=(col_x1, col_x2),
        detected=bool(detected),
    )


class CombatFlashDetector:
    """有状态的红黄闪光检测器：逐帧调用 detect(frame)，带相对前几帧的颜色像素突增过滤。"""

    def __init__(
        self,
        thresholds: FlashThresholds | None = None,
        spike_ratio: float = 1.5,
        spike_window: int = 8,
        excluded_rects=DEFAULT_EXCLUDED_RECTS,
    ):
        self.thresholds = thresholds or FlashThresholds()
        self.spike_ratio = float(spike_ratio)
        self.spike_window = max(1, int(spike_window))
        self.excluded_rects = excluded_rects
        self._history = {
            KIND_RED: deque(maxlen=self.spike_window),
            KIND_YELLOW: deque(maxlen=self.spike_window),
        }

    def reset(self):
        for history in self._history.values():
            history.clear()

    def _suppressed_by_spike(self, kind: str, total: int) -> bool:
        if self.spike_ratio <= 0:
            return False
        history = self._history[kind]
        if not history:
            return False
        baseline = history[-1]
        if baseline <= 0:
            return False
        return total < baseline * self.spike_ratio

    def _record(self, kind: str, total: int):
        self._history[kind].append(int(total))

    def analyze(self, frame: np.ndarray) -> FlashDetection:
        """只算指标，不过滤不记录历史（调试/离线分析用）。"""
        red = analyze_flash(frame, KIND_RED, self.thresholds, self.excluded_rects)
        yellow = analyze_flash(frame, KIND_YELLOW, self.thresholds, self.excluded_rects)
        kind = KIND_RED if red.detected else (KIND_YELLOW if yellow.detected else "")
        return FlashDetection(kind=kind, red=red, yellow=yellow)

    def detect(self, frame: np.ndarray) -> FlashDetection | None:
        """逐帧检测；命中黄光/红光返回 FlashDetection，否则 None。

        首帧命中（历史为空）直接返回；同一段闪光后续帧因相对上一帧没有明显突增会被抑制，
        避免一次 3-4 帧的闪烁重复按键；暗场之后的新闪光仍能通过。
        """
        metrics = self.analyze(frame)
        detection = None
        if metrics.kind:
            kind = metrics.kind
            total = metrics.red.total if kind == KIND_RED else metrics.yellow.total
            if not self._suppressed_by_spike(kind, total):
                detection = metrics
        self._record(KIND_RED, metrics.red.total)
        self._record(KIND_YELLOW, metrics.yellow.total)
        return detection
