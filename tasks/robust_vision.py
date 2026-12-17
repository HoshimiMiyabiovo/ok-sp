"""模板匹配兜底：原尺寸原始匹配优先，未命中时才启用亮度/轻微缩放容忍通道。

只依赖 cv2/numpy，不依赖 ok-script，供 GameTaskBase.find_feature 等入口在普通匹配
失败后调用。坐标约定与 ``cv2.matchTemplate`` 一致：返回框的左上角在输入 image 内。

流程：
1. 先对输入 image/template 做原尺寸 TM_CCOEFF_NORMED；只要存在 >= threshold 的
   原始峰值，就只返回这些原始匹配（mode="raw", scale=1.0），不跑稳健通道。
2. 原始没有命中时，才在 scales（默认 0.9~1.1）的缩放金字塔上，分别计算彩色
   TM_CCOEFF_NORMED 与灰度 DoG 高通轮廓 TM_CCOEFF_NORMED，逐像素取 min 后再找
   >= threshold 的峰值；这样仅有轮廓相似、颜色/填充不同的目标无法只靠 DoG 通过。
3. 合并所有尺度的候选，按中心距离去重（非极大值抑制），按分数降序返回，limit>0
   时截断。

边界：不修改入参数组；空数组、维度不支持、模板边长不足 2px、模板比图像大、
常量（零方差）模板或图像、非有限阈值一律返回 []；相关响应里的 NaN/Inf 统一替换为
低于有效相关下界（-1）的哨兵值，避免被当成命中。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

__all__ = ["ROBUST_SCALES", "RobustMatch", "find_template_matches"]

# 稳健通道的缩放金字塔：轻微 UI 缩放/分辨率漂移的搜索范围
ROBUST_SCALES: tuple[float, ...] = (0.9, 0.95, 1.0, 1.05, 1.1)

# TM_CCOEFF_NORMED 的有效范围是 [-1, 1]；用它作为无效/NaN/Inf 响应的哨兵
_INVALID_SCORE = -2.0
_MIN_TEMPLATE_SIDE = 2
# limit<=0 时理论上返回全部峰值，这里只作防止异常数据死循环的硬上限
_MAX_PEAKS_NO_LIMIT = 1024
# 稳健通道按尺度收集候选时至少留出的候选数，避免去重后不够 limit
_MIN_ROBUST_PEAKS = 8
# 同一物理目标在相邻尺度间的中心去重半径（相对模板短边）
_DEDUPE_RADIUS_RATIO = 0.25


@dataclass(frozen=True)
class RobustMatch:
    """一次匹配结果；x/y 为左上角，width/height 为该尺度下模板的实际尺寸。"""

    score: float
    x: int
    y: int
    width: int
    height: int
    scale: float = 1.0
    mode: str = "raw"


def _to_uint8_contiguous(array: np.ndarray) -> np.ndarray:
    """裁剪到 2D/3ch、清理 NaN/Inf、转 uint8 并保证连续；返回新数组或只读视图，不改入参。"""
    arr = np.asarray(array)
    if np.issubdtype(arr.dtype, np.complexfloating):
        raise TypeError("complex arrays are not supported")
    if arr.ndim == 3:
        channels = arr.shape[2]
        if channels == 1:
            arr = arr[:, :, 0]
        elif channels == 4:
            # 忽略 alpha，只保留 BGR
            arr = arr[:, :, :3]
        elif channels == 2:
            arr = arr[:, :, 0]
        elif channels > 4:
            arr = arr[:, :, :3]
    if arr.dtype != np.uint8:
        if np.issubdtype(arr.dtype, np.floating):
            arr = np.nan_to_num(arr, nan=0.0, posinf=255.0, neginf=0.0)
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(arr)


def _has_variation(array: np.ndarray) -> bool:
    """常量模板/图像的相关值无定义（OpenCV 会把常量模板与任意位置算成 1.0），直接拒绝。"""
    if array.size == 0:
        return False
    return int(array.min()) != int(array.max())


def _too_large(image: np.ndarray, template: np.ndarray) -> bool:
    return template.shape[0] > image.shape[0] or template.shape[1] > image.shape[1]


def _match_response(image: np.ndarray, template: np.ndarray) -> np.ndarray:
    """TM_CCOEFF_NORMED 并把 NaN/Inf 替换成无效分数。"""
    response = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    np.nan_to_num(
        response, copy=False, nan=_INVALID_SCORE,
        posinf=_INVALID_SCORE, neginf=_INVALID_SCORE,
    )
    return response


def _to_gray_float(array: np.ndarray) -> np.ndarray:
    if array.ndim == 3:
        array = cv2.cvtColor(array, cv2.COLOR_BGR2GRAY)
    return array.astype(np.float32)


def _high_pass(gray: np.ndarray, sigma: float) -> np.ndarray:
    """高斯差分（DoG）：先轻度模糊去噪，再减去更宽的高斯，留下轮廓/边缘。"""
    base = cv2.GaussianBlur(gray, (0, 0), 1.0)
    return base - cv2.GaussianBlur(base, (0, 0), sigma)


def _template_scale(image: np.ndarray, template: np.ndarray, scale: float) -> np.ndarray | None:
    """按 scale 缩放模板；尺寸不合法时返回 None。"""
    template_h, template_w = template.shape[:2]
    target_w = int(round(template_w * scale))
    target_h = int(round(template_h * scale))
    if target_w < _MIN_TEMPLATE_SIDE or target_h < _MIN_TEMPLATE_SIDE:
        return None
    if target_w > image.shape[1] or target_h > image.shape[0]:
        return None
    if target_w == template_w and target_h == template_h:
        return template
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    try:
        scaled = cv2.resize(template, (target_w, target_h), interpolation=interpolation)
    except cv2.error:
        return None
    return np.ascontiguousarray(scaled)


def _extract_peaks(
    response: np.ndarray,
    threshold: float,
    *,
    width: int,
    height: int,
    scale: float,
    mode: str,
    max_peaks: int,
) -> list[RobustMatch]:
    """反复取响应最大值并用矩形掩码抑制邻域，得到按分数降序的峰值。"""
    work = response.copy()
    rows, cols = work.shape[:2]
    radius_x = max(2, width // 2)
    radius_y = max(2, height // 2)
    peaks: list[RobustMatch] = []
    for _ in range(max_peaks):
        _, max_value, _, max_location = cv2.minMaxLoc(work)
        score = float(max_value)
        if not math.isfinite(score) or score < threshold:
            break
        x, y = int(max_location[0]), int(max_location[1])
        peaks.append(RobustMatch(score, x, y, int(width), int(height), float(scale), mode))
        x0 = max(0, x - radius_x)
        x1 = min(cols, x + radius_x + 1)
        y0 = max(0, y - radius_y)
        y1 = min(rows, y + radius_y + 1)
        work[y0:y1, x0:x1] = _INVALID_SCORE
    return peaks


def _iter_scales(scales: Sequence[float]) -> list[float]:
    if scales is None:
        scales = ROBUST_SCALES
    result: list[float] = []
    seen: set[float] = set()
    try:
        iterator = list(scales)
    except TypeError:
        return result
    for item in iterator:
        try:
            value = float(item)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value) or value <= 0.0:
            continue
        # 1.0 附近的浮点误差归一化，避免重复计算同一尺度
        if abs(value - 1.0) < 1e-9:
            value = 1.0
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _dedupe_candidates(
    candidates: list[RobustMatch],
    threshold: float,
    *,
    template_width: int,
    template_height: int,
    limit: int,
) -> list[RobustMatch]:
    """把不同尺度命中的同一物理目标合并，按分数降序返回。"""
    radius = max(2.0, min(template_width, template_height) * _DEDUPE_RADIUS_RATIO)
    ordered = sorted(
        candidates,
        key=lambda m: (-m.score, abs(m.scale - 1.0), m.scale, m.y, m.x),
    )
    selected: list[RobustMatch] = []
    for candidate in ordered:
        if not math.isfinite(candidate.score) or candidate.score < threshold:
            continue
        cx = candidate.x + candidate.width / 2.0
        cy = candidate.y + candidate.height / 2.0
        if any(
            abs(cx - (kept.x + kept.width / 2.0)) <= radius
            and abs(cy - (kept.y + kept.height / 2.0)) <= radius
            for kept in selected
        ):
            continue
        selected.append(candidate)
        if limit > 0 and len(selected) >= limit:
            break
    return selected


def find_template_matches(
    image: np.ndarray,
    template: np.ndarray,
    *,
    threshold: float = 0.8,
    scales: Sequence[float] = ROBUST_SCALES,
    limit: int = 0,
) -> list[RobustMatch]:
    """在 image 中查找 template，返回按分数降序的匹配峰值列表。

    原始尺寸的彩色 TM_CCOEFF_NORMED 只要存在 >= threshold 的峰值就原样返回
    （mode="raw"）；否则才跑缩放金字塔的彩色 + 灰度 DoG 轮廓 min 通道
    （mode="robust"）。不改动入参数组；无法匹配时返回 []。
    """
    try:
        threshold_value = float(threshold)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(threshold_value):
        return []
    # 相关值下界为 -1；把阈值下限钳到 -1，保证无效哨兵 -2 永远不会合格
    threshold_value = max(threshold_value, -1.0)
    try:
        limit_value = int(limit or 0)
    except (TypeError, ValueError):
        limit_value = 0
    if limit_value < 0:
        limit_value = 0

    if not isinstance(image, np.ndarray) or not isinstance(template, np.ndarray):
        return []
    if image.size == 0 or template.size == 0:
        return []
    if image.ndim not in (2, 3) or template.ndim not in (2, 3):
        return []
    try:
        raw_image = _to_uint8_contiguous(image)
        raw_template = _to_uint8_contiguous(template)
    except (TypeError, ValueError, OverflowError):
        return []
    if raw_image.size == 0 or raw_template.size == 0:
        return []
    # 单通道与彩色混用时统一成灰度，避免 cv2.matchTemplate 通道断言报错
    if raw_image.ndim == 2 or raw_template.ndim == 2:
        if raw_image.ndim == 3:
            raw_image = cv2.cvtColor(raw_image, cv2.COLOR_BGR2GRAY)
        if raw_template.ndim == 3:
            raw_template = cv2.cvtColor(raw_template, cv2.COLOR_BGR2GRAY)
        raw_image = np.ascontiguousarray(raw_image)
        raw_template = np.ascontiguousarray(raw_template)
    if min(raw_template.shape[:2]) < _MIN_TEMPLATE_SIDE:
        return []
    if _too_large(raw_image, raw_template):
        return []
    if not _has_variation(raw_template) or not _has_variation(raw_image):
        return []

    template_height, template_width = raw_template.shape[:2]
    try:
        raw_response = _match_response(raw_image, raw_template)
    except cv2.error:
        return []

    raw_max_peaks = limit_value if limit_value > 0 else _MAX_PEAKS_NO_LIMIT
    raw_matches = _extract_peaks(
        raw_response, threshold_value,
        width=template_width, height=template_height,
        scale=1.0, mode="raw", max_peaks=raw_max_peaks,
    )
    if raw_matches:
        return raw_matches[:limit_value] if limit_value > 0 else raw_matches

    # ---- 稳健通道：仅原始匹配没有命中时执行 ----
    sigma = max(1.5, min(4.0, min(template_width, template_height) / 8.0))
    gray_image = _to_gray_float(raw_image)
    dog_image = _high_pass(gray_image, sigma)
    per_scale_cap = max(limit_value, _MIN_ROBUST_PEAKS) if limit_value > 0 else _MAX_PEAKS_NO_LIMIT
    candidates: list[RobustMatch] = []
    for scale in _iter_scales(scales):
        scaled_template = _template_scale(raw_image, raw_template, scale)
        if scaled_template is None:
            continue
        scaled_height, scaled_width = scaled_template.shape[:2]
        try:
            if scale == 1.0:
                color_response = raw_response
            else:
                color_response = _match_response(raw_image, scaled_template)
            dog_template = _high_pass(_to_gray_float(scaled_template), sigma)
            dog_response = _match_response(dog_image, dog_template)
        except cv2.error:
            continue
        if color_response.shape != dog_response.shape:
            continue
        combined = np.minimum(color_response, dog_response)
        candidates.extend(_extract_peaks(
            combined, threshold_value,
            width=scaled_width, height=scaled_height,
            scale=scale, mode="robust", max_peaks=per_scale_cap,
        ))
    return _dedupe_candidates(
        candidates, threshold_value,
        template_width=template_width, template_height=template_height,
        limit=limit_value,
    )
