"""白银之城红/黄光（化解/闪避）闪光检测器。

依据 2026-12-16 公测 1080p 视频与 2026-12-18 三段 1080p 实战视频逐帧复核：

- 黄光 → 按鼠标右键「化解」，成功后接攻击打反击；红光 → 不可格挡，只能按 Shift「闪避」；
- 红黄光不是敌人持续描边，而是敌人出手瞬间的全屏彩色十字/星芒闪光（横竖光束在亮核相交）；
- 时长很短：黄光约 3-4 帧 ≈ 0.10s、红光约 4-8 帧 ≈ 0.13s，必须逐帧（约 30fps）抓帧，
  首帧/次帧检测到就立刻按键，不能等闪烁结束再确认；
- 颜色（OpenCV HSV，H 0-179；2026-12-18 复核）：
  黄光主体是偏金黄的浅亮色 H 中位 17-20、S 中位 80-110、V 约 185-210；
  火焰/技能 VFX 是偏橙红的饱和高亮色 H 中位 11-15、S 常 >130 或 V 常 >240；
  因此黄光收紧 H 下限到 14（S/V 仍可配置，`yellow_s_max` 默认 255）：
  黄：H 14-45，S 70-255，V>=170；中心过曝偏白；
  红光主体为品红/绯红 H>=165（165-179），S>=120，V>=140；
  旧默认把 H<=8 的橙红也当红光，实战火焰场景因此整片误报，已去掉橙红低色相（`red_h_max` 默认 0）；
- 十字形状判据（先排除顶部/底部/左下轮盘/右下技能 HUD）：
  取 13px 横/竖带算覆盖率 row_cov/col_cov（带内任一像素覆盖全宽/全高的比例）
  与带内像素占比 row_frac/col_frac（带内像素数 / 全部颜色像素数）；
  黄：total >= 25k 且 row_cov >= 0.34、col_cov >= 0.09、row_frac >= 0.07、col_frac >= 0.015；
  必须横竖两臂都有证据（旧规则 OR 允许只有竖向光柱的火焰/头像特写或只有横向火线的场景通过，
  实测 1055 火焰帧 row_cov=0.13），另要求臂强度/十字强度二选一（`col_cov>=0.25` 或 `row_cov>=0.45`
  或 `row_frac>=0.15` 或 `col_frac>=0.06`，且 `row_frac>=0.12` 或 `col_frac>=0.06` 或
  `row_cov>=0.55&col_frac>=0.045` 或 `row_cov>=0.60&col_cov>=0.45`），挡住暖色火焰/场景光晕；
  红：row_cov >= 0.50、col_cov >= 0.15、row_frac >= 0.08、col_frac >= 0.03，且
  total >= 50k 或（亮场景远距红光例外：total >= 8k 且 row_frac >= 0.40 且 col_frac >= 0.05）；
  （亮场景红光像素少但横臂仍完整；红色技能光效 row_frac 低仍不通过）；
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
    red_h_max: int = 0
    red_h_min_wrap: int = 165
    red_s_min: int = 120
    red_v_min: int = 140
    yellow_h_min: int = 14
    yellow_h_max: int = 45
    yellow_s_min: int = 70
    yellow_s_max: int = 255
    yellow_v_min: int = 170
    band_pixels: int = BAND_PIXELS
    red_total_min: int = 50000
    red_low_total_min: int = 8000
    red_low_row_frac_min: float = 0.40
    red_low_col_frac_min: float = 0.05
    red_row_cov_min: float = 0.50
    red_col_cov_min: float = 0.15
    red_row_frac_min: float = 0.08
    red_col_frac_min: float = 0.03
    yellow_total_min: int = 25000
    yellow_row_cov_min: float = 0.34
    yellow_col_cov_min: float = 0.09
    yellow_row_frac_min: float = 0.07
    yellow_col_frac_min: float = 0.015
    yellow_col_frac_strong_min: float = 0.035
    yellow_col_cov_strong_min: float = 0.25
    yellow_arm_guard_row_cov_min: float = 0.45
    yellow_arm_guard_row_frac_min: float = 0.15
    yellow_row_frac_strong_min: float = 0.12
    yellow_col_frac_strong_min: float = 0.06
    yellow_row_cov_strong_min: float = 0.55
    yellow_col_frac_med_min: float = 0.045
    yellow_row_cov_very_strong_min: float = 0.60
    yellow_col_cov_very_strong_min: float = 0.45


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
    if kind == KIND_RED:
        # 主分支 H>=red_h_min_wrap（品红/绯红 165-179）；仅保留极窄的低色相 H<=red_h_max（默认 0）
        high = cv2.inRange(
            hsv,
            (thresholds.red_h_min_wrap, thresholds.red_s_min, thresholds.red_v_min),
            (179, 255, 255),
        )
        if thresholds.red_h_max < 0:
            return high
        low = cv2.inRange(
            hsv,
            (0, thresholds.red_s_min, thresholds.red_v_min),
            (min(179, int(thresholds.red_h_max)), 255, 255),
        )
        return cv2.bitwise_or(low, high)
    if kind == KIND_YELLOW:
        return cv2.inRange(
            hsv,
            (thresholds.yellow_h_min, thresholds.yellow_s_min, thresholds.yellow_v_min),
            (thresholds.yellow_h_max, min(255, int(thresholds.yellow_s_max)), 255),
        )
    raise ValueError(f"unknown flash kind: {kind!r}")


def _apply_exclusions(mask: np.ndarray, excluded_rects=DEFAULT_EXCLUDED_RECTS) -> np.ndarray:
    height, width = mask.shape[:2]
    for x1, y1, x2, y2 in excluded_rects:
        left = max(0, min(width, int(round(x1 * width))))
        right = max(0, min(width, int(round(x2 * width))))
        top = max(0, min(height, int(round(y1 * height))))
        bottom = max(0, min(height, int(round(y2 * height))))
        if right > left and bottom > top:
            mask[top:bottom, left:right] = 0
    return mask


def _count_nonzero_per_row(mask: np.ndarray) -> np.ndarray:
    # mask 只有 0/255 两种值：按行求和再 //255 得到每行颜色像素数（cv2.reduce 比 numpy sum 快）
    sums = cv2.reduce(mask, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).reshape(-1)
    return sums // 255


def _count_nonzero_per_col(mask: np.ndarray) -> np.ndarray:
    sums = cv2.reduce(mask, 0, cv2.REDUCE_SUM, dtype=cv2.CV_32S).reshape(-1)
    return sums // 255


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


def _analyze_hsv(
    hsv: np.ndarray,
    kind: str,
    thresholds: FlashThresholds,
    excluded_rects=DEFAULT_EXCLUDED_RECTS,
) -> FlashMetrics:
    """基于已转换好的 HSV 帧计算指定颜色的十字闪光指标（analyze_flash 与检测器共用）。"""
    height, width = hsv.shape[:2]
    mask = _apply_exclusions(_color_mask(hsv, kind, thresholds), excluded_rects)
    total = int(cv2.countNonZero(mask))
    band = max(1, int(round(thresholds.band_pixels * height / REF_HEIGHT)))
    if total <= 0:
        empty = (0, 0)
        return FlashMetrics(kind=kind, total=0, row_cov=0.0, col_cov=0.0,
                            row_frac=0.0, col_frac=0.0, row_band=empty, col_band=empty,
                            detected=False)
    rows = _count_nonzero_per_row(mask)
    cols = _count_nonzero_per_col(mask)
    row_y1, row_y2 = _best_band(rows, band)
    col_x1, col_x2 = _best_band(cols, band)
    row_band_pixels = int(rows[row_y1:row_y2].sum())
    col_band_pixels = int(cols[col_x1:col_x2].sum())
    row_hits = cv2.reduce(mask[row_y1:row_y2, :], 0, cv2.REDUCE_MAX, dtype=cv2.CV_8U).reshape(-1)
    col_hits = cv2.reduce(mask[:, col_x1:col_x2], 1, cv2.REDUCE_MAX, dtype=cv2.CV_8U).reshape(-1)
    row_cov = float(np.count_nonzero(row_hits)) / width
    col_cov = float(np.count_nonzero(col_hits)) / height
    row_frac = row_band_pixels / total
    col_frac = col_band_pixels / total
    area_scale = (width * height) / float(REF_WIDTH * REF_HEIGHT)
    if kind == KIND_RED:
        shape_ok = (
            row_cov >= thresholds.red_row_cov_min
            and col_cov >= thresholds.red_col_cov_min
            and row_frac >= thresholds.red_row_frac_min
            and col_frac >= thresholds.red_col_frac_min
        )
        # 亮场景里的远距红光像素少但横臂仍完整（row_frac 很高），允许低总量例外；
        # 避免把总量门槛整体降太低导致红色技能光效（row_frac 低）误报。
        total_ok = (
            total >= thresholds.red_total_min * area_scale
            or (
                total >= thresholds.red_low_total_min * area_scale
                and row_frac >= thresholds.red_low_row_frac_min
                and col_frac >= thresholds.red_low_col_frac_min
            )
        )
        detected = total_ok and shape_ok
    elif kind == KIND_YELLOW:
        # 必须横竖两臂都有证据：只有竖向光柱（火焰/头像特写）或只有横向火线的场景不算十字闪光
        detected = (
            total >= thresholds.yellow_total_min * area_scale
            and row_cov >= thresholds.yellow_row_cov_min
            and col_cov >= thresholds.yellow_col_cov_min
            and row_frac >= thresholds.yellow_row_frac_min
            and col_frac >= thresholds.yellow_col_frac_min
            # 至少一条臂的覆盖/占比够强，挡住主世界/暖色场景里的金色光晕
            and (col_cov >= thresholds.yellow_col_cov_strong_min
                 or row_cov >= thresholds.yellow_arm_guard_row_cov_min
                 or row_frac >= thresholds.yellow_arm_guard_row_frac_min
                 or col_frac >= thresholds.yellow_col_frac_strong_min)
            # 十字强度：细长横臂/高带内占比/高横臂覆盖至少满足一项，挡住暖色火焰与场景光晕
            and (
                row_frac >= thresholds.yellow_row_frac_strong_min
                or col_frac >= thresholds.yellow_col_frac_strong_min
                or (row_cov >= thresholds.yellow_row_cov_strong_min
                    and col_frac >= thresholds.yellow_col_frac_med_min)
                or (row_cov >= thresholds.yellow_row_cov_very_strong_min
                    and col_cov >= thresholds.yellow_col_cov_very_strong_min)
            )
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


def _to_hsv(frame: np.ndarray) -> np.ndarray:
    if frame is None or getattr(frame, "ndim", 0) != 3 or frame.shape[2] < 3:
        raise ValueError("frame must be a BGR image with 3 channels")
    return cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)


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
    return _analyze_hsv(_to_hsv(frame), kind, thresholds, excluded_rects)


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
        # 最近一帧 analyze 的原始指标（FlashDetection）与上一次 detect 的返回值（未命中为 None），
        # 供 BaseCombatTask 实机诊断日志复用，避免重复计算。
        self.last_metrics: FlashDetection | None = None
        self.last_detection: FlashDetection | None = None

    def reset(self):
        for history in self._history.values():
            history.clear()
        self.last_metrics = None
        self.last_detection = None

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
        hsv = _to_hsv(frame)
        red = _analyze_hsv(hsv, KIND_RED, self.thresholds, self.excluded_rects)
        yellow = _analyze_hsv(hsv, KIND_YELLOW, self.thresholds, self.excluded_rects)
        kind = KIND_RED if red.detected else (KIND_YELLOW if yellow.detected else "")
        detection = FlashDetection(kind=kind, red=red, yellow=yellow)
        self.last_metrics = detection
        return detection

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
        self.last_detection = detection
        return detection
