"""纯视觉小地图定位与朝向估计（参考 MIT 666181/silver-palace-nav，只读无输入）。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import time
from typing import Optional

import cv2
import numpy as np


@dataclass(frozen=True)
class MinimapCalibration:
    """全局多尺度标定结果。"""

    success: bool
    scale: float = 1.0
    confidence: float = 0.0
    map_x: float = 0.0
    map_y: float = 0.0
    heading_deg: Optional[float] = None
    reason: str = ""


@dataclass(frozen=True)
class MinimapTrackResult:
    """单帧小地图匹配结果。"""

    valid: bool
    map_x: float = 0.0
    map_y: float = 0.0
    heading_deg: Optional[float] = None
    confidence: float = 0.0
    used_scale: float = 1.0
    reason: str = ""


@dataclass(frozen=True)
class NavPose:
    """经状态机平滑与跳变过滤后的对外位姿。"""

    state: str  # idle | tracking | lost | paused
    map_x: Optional[float]
    map_y: Optional[float]
    heading_deg: Optional[float]
    confidence: float
    timestamp: float
    lost_frames: int = 0

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "map_x": round(self.map_x, 2) if self.map_x is not None else None,
            "map_y": round(self.map_y, 2) if self.map_y is not None else None,
            "heading_deg": round(self.heading_deg, 1) if self.heading_deg is not None else None,
            "confidence": round(self.confidence, 3),
            "timestamp": round(self.timestamp, 3),
            "lost_frames": int(self.lost_frames),
        }


@lru_cache(maxsize=64)
def build_annular_mask(
    size: int, inner_ratio: float = 0.22, outer_ratio: float = 0.78
) -> np.ndarray:
    """生成排除中心玩家图标与外圈罗盘边框的环形 uint8 掩膜（0/255）。"""
    dim = max(8, int(size))
    yy, xx = np.ogrid[:dim, :dim]
    center = (dim - 1) * 0.5
    radius = dim * 0.5
    dist2 = (xx - center) ** 2 + (yy - center) ** 2
    mask = (dist2 >= (radius * inner_ratio) ** 2) & (dist2 <= (radius * outer_ratio) ** 2)
    return mask.astype(np.uint8) * 255


def compute_edge_map(bgr: np.ndarray) -> np.ndarray:
    """计算用于地图结构匹配的归一化灰度梯度特征图。"""
    if bgr.ndim == 2:
        gray = bgr
    else:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    max_val = float(mag.max()) if mag.size else 0.0
    if max_val > 1e-6:
        mag = mag * (255.0 / max_val)
    return np.clip(mag, 0, 255).astype(np.uint8)


def extract_center_heading(
    minimap_bgr: np.ndarray,
    map_ref_bgr: Optional[np.ndarray] = None,
) -> Optional[float]:
    """从小地图中心视野锥体与高亮箭头估计指南针朝向（0=北, 90=东, 180=南, 270=西）。"""
    if minimap_bgr is None or minimap_bgr.size == 0 or minimap_bgr.ndim < 2:
        return None
    h, w = minimap_bgr.shape[:2]
    if h < 40 or w < 40:
        return None
    if minimap_bgr.ndim == 2:
        bgr = cv2.cvtColor(minimap_bgr, cv2.COLOR_GRAY2BGR)
    else:
        bgr = minimap_bgr

    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    radius = min(h, w) * 0.5
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    dx = xx - cx
    dy = yy - cy
    dist = np.hypot(dx, dy)

    cone_band = (dist >= radius * 0.08) & (dist <= radius * 0.36)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    v_f = hsv[:, :, 2].astype(np.float32)
    s_f = hsv[:, :, 1].astype(np.float32)
    h_f = hsv[:, :, 0].astype(np.float32)

    if map_ref_bgr is not None and map_ref_bgr.shape[:2] == (h, w):
        ref = map_ref_bgr if map_ref_bgr.ndim == 3 else cv2.cvtColor(map_ref_bgr, cv2.COLOR_GRAY2BGR)
        ref_v = cv2.cvtColor(ref, cv2.COLOR_BGR2HSV)[:, :, 2].astype(np.float32)
        weights = np.maximum(0.0, v_f - ref_v - 10.0)
    else:
        band_v = v_f[cone_band]
        if band_v.size < 32 or float(np.std(band_v)) < 5.0:
            return None
        thresh = float(np.percentile(band_v, 68))
        bright_excess = np.maximum(0.0, v_f - thresh)
        warm_boost = np.where((h_f >= 14) & (h_f <= 38) & (s_f >= 25), 1.6, 1.0).astype(np.float32)
        weights = bright_excess * warm_boost

    weights = np.where(cone_band, weights, 0.0)
    if float(weights.sum()) < 50.0:
        return None

    angles_deg = (np.degrees(np.arctan2(dx, -dy)) + 360.0) % 360.0
    n_bins = 72
    hist, _ = np.histogram(angles_deg, bins=n_bins, range=(0.0, 360.0), weights=weights)
    kernel = np.array([1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1], dtype=np.float64)
    padded = np.concatenate([hist[-5:], hist, hist[:5]])
    smoothed = np.convolve(padded, kernel, mode="valid")
    peak_bin = int(np.argmax(smoothed))
    if float(smoothed[peak_bin]) <= 0.0:
        return None
    return float((peak_bin * (360.0 / n_bins) + 2.5) % 360.0)


class MinimapTracker:
    """基于底图边缘特征的多尺度校准与局部窗口实时小地图跟踪器。"""

    def __init__(
        self,
        map_image: Optional[np.ndarray] = None,
        *,
        confidence_threshold: float = 0.42,
        search_half_px: int = 160,
        default_scale: float = 1.0,
    ) -> None:
        self._map_bgr: Optional[np.ndarray] = None
        self._map_edge: Optional[np.ndarray] = None
        self._confidence_threshold = float(confidence_threshold)
        self._search_half_px = max(40, int(search_half_px))
        self._scale = max(0.25, float(default_scale))
        if map_image is not None:
            self.set_map_image(map_image)

    @property
    def has_map(self) -> bool:
        return self._map_edge is not None and self._map_edge.size > 0

    @property
    def map_size(self) -> tuple[int, int]:
        if not self.has_map or self._map_edge is None:
            return (0, 0)
        h, w = self._map_edge.shape[:2]
        return (w, h)

    @property
    def scale(self) -> float:
        return self._scale

    def set_map_image(self, map_image: np.ndarray) -> None:
        if map_image is None or map_image.size == 0:
            self._map_bgr = None
            self._map_edge = None
            return
        self._map_bgr = map_image if map_image.ndim == 3 else cv2.cvtColor(map_image, cv2.COLOR_GRAY2BGR)
        self._map_edge = compute_edge_map(self._map_bgr)

    def load_map_file(self, path: str | Path) -> bool:
        target = Path(path)
        if not target.is_file():
            return False
        data = np.fromfile(str(target), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        if image is None or image.size == 0:
            return False
        self.set_map_image(image)
        return True

    def _match_on_region(
        self,
        minimap_edge: np.ndarray,
        mask: np.ndarray,
        region_edge: np.ndarray,
        scale: float,
    ) -> tuple[float, float, float]:
        tw = max(12, int(round(minimap_edge.shape[1] * scale)))
        th = max(12, int(round(minimap_edge.shape[0] * scale)))
        if tw >= region_edge.shape[1] or th >= region_edge.shape[0]:
            return (-1.0, 0.0, 0.0)
        tpl = cv2.resize(minimap_edge, (tw, th), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        tpl_mask = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST)
        res = cv2.matchTemplate(region_edge, tpl, cv2.TM_CCOEFF_NORMED, mask=tpl_mask)
        res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        return (float(max_val), float(max_loc[0] + tw * 0.5), float(max_loc[1] + th * 0.5))

    def _crop_map_patch(self, cx: float, cy: float, w: int, h: int) -> Optional[np.ndarray]:
        if self._map_bgr is None:
            return None
        mh, mw = self._map_bgr.shape[:2]
        x0 = int(round(cx - w * 0.5))
        y0 = int(round(cy - h * 0.5))
        if x0 < 0 or y0 < 0 or x0 + w > mw or y0 + h > mh:
            return None
        return self._map_bgr[y0 : y0 + h, x0 : x0 + w]

    def calibrate(
        self,
        minimap_bgr: np.ndarray,
        scales: tuple[float, ...] = (0.75, 0.9, 1.0, 1.1, 1.25),
    ) -> MinimapCalibration:
        """在整张参考底图上多尺度搜索小地图位置与比例。"""
        heading = extract_center_heading(minimap_bgr)
        if not self.has_map or self._map_edge is None:
            return MinimapCalibration(success=False, heading_deg=heading, reason="no_map")
        if minimap_bgr is None or minimap_bgr.size == 0:
            return MinimapCalibration(success=False, heading_deg=heading, reason="empty_minimap")

        edge = compute_edge_map(minimap_bgr)
        mask_size = min(edge.shape[0], edge.shape[1])
        mask = build_annular_mask(mask_size)
        if mask.shape != edge.shape[:2]:
            mask = cv2.resize(mask, (edge.shape[1], edge.shape[0]), interpolation=cv2.INTER_NEAREST)

        best = (-1.0, 0.0, 0.0, self._scale)
        for s in scales:
            score, cx, cy = self._match_on_region(edge, mask, self._map_edge, float(s))
            if score > best[0]:
                best = (score, cx, cy, float(s))

        score, cx, cy, used_scale = best
        if score < self._confidence_threshold:
            return MinimapCalibration(
                success=False,
                scale=used_scale,
                confidence=max(0.0, score),
                map_x=cx,
                map_y=cy,
                heading_deg=heading,
                reason="low_confidence",
            )
        self._scale = used_scale
        ref = self._crop_map_patch(cx, cy, minimap_bgr.shape[1], minimap_bgr.shape[0])
        heading_refined = extract_center_heading(minimap_bgr, ref) if ref is not None else heading
        return MinimapCalibration(
            success=True,
            scale=used_scale,
            confidence=score,
            map_x=cx,
            map_y=cy,
            heading_deg=heading_refined if heading_refined is not None else heading,
            reason="ok",
        )

    def track(
        self,
        minimap_bgr: np.ndarray,
        last_pos: Optional[tuple[float, float]] = None,
    ) -> MinimapTrackResult:
        """在上一帧坐标附近局部窗口快速跟踪；无上次坐标时自动做全局校准。"""
        heading = extract_center_heading(minimap_bgr)
        if not self.has_map or self._map_edge is None:
            return MinimapTrackResult(valid=False, heading_deg=heading, reason="no_map")
        if minimap_bgr is None or minimap_bgr.size == 0:
            return MinimapTrackResult(valid=False, heading_deg=heading, reason="empty_minimap")

        if last_pos is None:
            cal = self.calibrate(minimap_bgr)
            return MinimapTrackResult(
                valid=cal.success,
                map_x=cal.map_x,
                map_y=cal.map_y,
                heading_deg=cal.heading_deg,
                confidence=cal.confidence,
                used_scale=cal.scale,
                reason=cal.reason,
            )

        mh, mw = self._map_edge.shape[:2]
        tw = max(12, int(round(minimap_bgr.shape[1] * self._scale)))
        th = max(12, int(round(minimap_bgr.shape[0] * self._scale)))
        pad_x = self._search_half_px + tw // 2
        pad_y = self._search_half_px + th // 2
        lx, ly = float(last_pos[0]), float(last_pos[1])
        x0 = max(0, int(math.floor(lx - pad_x)))
        y0 = max(0, int(math.floor(ly - pad_y)))
        x1 = min(mw, int(math.ceil(lx + pad_x)))
        y1 = min(mh, int(math.ceil(ly + pad_y)))
        region = self._map_edge[y0:y1, x0:x1]

        edge = compute_edge_map(minimap_bgr)
        mask_size = min(edge.shape[0], edge.shape[1])
        mask = build_annular_mask(mask_size)
        if mask.shape != edge.shape[:2]:
            mask = cv2.resize(mask, (edge.shape[1], edge.shape[0]), interpolation=cv2.INTER_NEAREST)

        score, rcx, rcy = self._match_on_region(edge, mask, region, self._scale)
        cx = x0 + rcx
        cy = y0 + rcy
        if score < self._confidence_threshold:
            return MinimapTrackResult(
                valid=False,
                map_x=cx,
                map_y=cy,
                heading_deg=heading,
                confidence=max(0.0, score),
                used_scale=self._scale,
                reason="low_confidence",
            )
        ref = self._crop_map_patch(cx, cy, minimap_bgr.shape[1], minimap_bgr.shape[0])
        heading_refined = extract_center_heading(minimap_bgr, ref) if ref is not None else heading
        return MinimapTrackResult(
            valid=True,
            map_x=cx,
            map_y=cy,
            heading_deg=heading_refined if heading_refined is not None else heading,
            confidence=score,
            used_scale=self._scale,
            reason="ok",
        )


class NavStateMachine:
    """导航位姿状态机：EMA 平滑、最大跳变抑制与失锁状态转换。"""

    def __init__(
        self,
        *,
        ema_alpha: float = 0.45,
        max_jump_px: float = 180.0,
        lost_after_frames: int = 3,
    ) -> None:
        self._ema_alpha = max(0.05, min(1.0, float(ema_alpha)))
        self._max_jump_px = max(1.0, float(max_jump_px))
        self._lost_after_frames = max(1, int(lost_after_frames))
        self._state = "idle"
        self._paused = False
        self._x: Optional[float] = None
        self._y: Optional[float] = None
        self._heading: Optional[float] = None
        self._confidence = 0.0
        self._lost_frames = 0
        self._last_ts = 0.0

    @property
    def last_position(self) -> Optional[tuple[float, float]]:
        if self._x is None or self._y is None:
            return None
        return (self._x, self._y)

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        if self._paused:
            self._state = "paused"
        elif self._x is not None and self._lost_frames < self._lost_after_frames:
            self._state = "tracking"
        else:
            self._state = "idle"

    def toggle_pause(self) -> bool:
        self.set_paused(not self._paused)
        return self._paused

    def reset(self) -> None:
        self._state = "paused" if self._paused else "idle"
        self._x = None
        self._y = None
        self._heading = None
        self._confidence = 0.0
        self._lost_frames = 0
        self._last_ts = 0.0

    def update(self, result: MinimapTrackResult, timestamp: Optional[float] = None) -> NavPose:
        ts = time.time() if timestamp is None else float(timestamp)
        self._last_ts = ts
        if result.heading_deg is not None:
            self._heading = float(result.heading_deg) % 360.0
        if self._paused:
            return self.current_pose()

        if not result.valid:
            self._lost_frames += 1
            self._confidence = float(result.confidence)
            if self._lost_frames >= self._lost_after_frames:
                self._state = "lost"
            return self.current_pose()

        # 跳变抑制：已锁定情况下若单帧突变超过 max_jump_px，按异常帧计入失锁计数。
        if self._x is not None and self._y is not None and self._state == "tracking":
            dist = math.hypot(result.map_x - self._x, result.map_y - self._y)
            if dist > self._max_jump_px:
                self._lost_frames += 1
                self._confidence = float(result.confidence)
                if self._lost_frames >= self._lost_after_frames:
                    self._state = "lost"
                return self.current_pose()

        if self._x is None or self._y is None or self._state in ("idle", "lost"):
            self._x = float(result.map_x)
            self._y = float(result.map_y)
        else:
            a = self._ema_alpha
            self._x = (1.0 - a) * self._x + a * float(result.map_x)
            self._y = (1.0 - a) * self._y + a * float(result.map_y)

        self._confidence = float(result.confidence)
        self._lost_frames = 0
        self._state = "tracking"
        return self.current_pose()

    def current_pose(self) -> NavPose:
        return NavPose(
            state=self._state,
            map_x=self._x,
            map_y=self._y,
            heading_deg=self._heading,
            confidence=self._confidence,
            timestamp=self._last_ts,
            lost_frames=self._lost_frames,
        )
