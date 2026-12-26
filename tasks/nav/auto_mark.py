"""宝箱/探索奖励自动标点（纯视觉保守策略，参考 MIT 666181/silver-palace-nav）。

原则：
- 结合约 1.6s 位置回溯队列寻找奖励弹出时刻玩家实际所在点位；
- 高置信、单点清晰、距离在 auto_radius_px 内才 `mode="auto"` 自动标清；
- 位置模糊、距离较远或附近存在重叠点位时保守降级为 `mode="confirm"` 交给副屏确认，绝不乱标；
- 6 秒内冷却防抖，避免同一宝箱重复触发；
- 支持加载 Gucia 兼容格式的标点 JSON。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import math
from pathlib import Path
import time
from typing import Iterable, Optional

import cv2
import numpy as np

from tasks.nav.config import RoiRect, default_loot_roi

REWARD_PRIMARY_KEYWORDS = ("反应釜晶体", "晶体")
REWARD_SECONDARY_KEYWORDS = ("声望", "盎司")


@dataclass(frozen=True)
class ChestMarker:
    """地表宝箱或探索事件标点。"""

    id: str
    name: str
    x: float
    y: float
    region: str = ""
    category: str = "chest"
    sub_category: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "region": self.region,
            "category": self.category,
            "sub_category": self.sub_category,
        }


@dataclass(frozen=True)
class LootDetection:
    """右侧奖励提示检测结果。"""

    detected: bool
    crystal_score: float = 0.0
    secondary_score: float = 0.0
    secondary_kind: str = ""
    source: str = ""  # template | ocr | none


@dataclass(frozen=True)
class AutoMarkEvent:
    """自动标点或保守确认事件。"""

    marker_id: str
    name: str
    region: str
    distance_px: float
    timestamp: float
    mode: str = "auto"  # auto | confirm
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "marker_id": self.marker_id,
            "name": self.name,
            "region": self.region,
            "distance_px": round(self.distance_px, 1),
            "timestamp": round(self.timestamp, 3),
            "mode": self.mode,
            "reason": self.reason,
        }


def load_markers_json(path: str | Path) -> list[ChestMarker]:
    """加载标点 JSON（兼容数组格式或包含 ``markers`` / ``items`` 字段的对象）。"""
    target = Path(path)
    if not target.is_file():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw if isinstance(raw, list) else raw.get("markers") or raw.get("items") or []
    out: list[ChestMarker] = []
    for idx, entry in enumerate(items):
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("id") or f"marker_{idx}").strip()
        try:
            x = float(entry["x"])
            y = float(entry["y"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append(
            ChestMarker(
                id=mid,
                name=str(entry.get("name") or entry.get("title") or mid),
                x=x,
                y=y,
                region=str(entry.get("region") or ""),
                category=str(entry.get("category") or "chest"),
                sub_category=str(entry.get("sub_category") or ""),
            )
        )
    return out


class LootToastDetector:
    """右侧奖励提示双路径检测器：可选模板匹配 + OCR 关键词兜底。"""

    def __init__(
        self,
        templates_dir: Optional[str | Path] = None,
        *,
        crystal_threshold: float = 0.76,
        secondary_threshold: float = 0.74,
    ) -> None:
        self._dir = Path(templates_dir) if templates_dir else None
        self._crystal_th = float(crystal_threshold)
        self._secondary_th = float(secondary_threshold)
        self._templates: dict[str, np.ndarray] = {}
        if self._dir and self._dir.is_dir():
            self._load_templates()

    def _load_templates(self) -> None:
        if self._dir is None:
            return
        for name in ("crystal", "ounce", "reputation"):
            path = self._dir / f"{name}.png"
            if not path.is_file():
                continue
            buf = np.fromfile(str(path), dtype=np.uint8)
            img = cv2.imdecode(buf, cv2.IMREAD_COLOR) if buf.size else None
            if img is not None and img.size > 0:
                self._templates[name] = img

    def detect_from_texts(self, texts: Iterable[str]) -> LootDetection:
        """从 OCR 文本判断是否出现「反应釜晶体 + 声望/盎司」奖励提示。"""
        joined = "".join(str(t or "").replace(" ", "") for t in (texts or ()))
        if not joined:
            return LootDetection(detected=False, source="ocr")
        has_primary = any(word in joined for word in REWARD_PRIMARY_KEYWORDS)
        secondary_kind = ""
        for word in REWARD_SECONDARY_KEYWORDS:
            if word in joined:
                secondary_kind = word
                break
        if has_primary and secondary_kind:
            return LootDetection(
                detected=True,
                crystal_score=1.0,
                secondary_score=1.0,
                secondary_kind=secondary_kind,
                source="ocr",
            )
        return LootDetection(detected=False, source="ocr")

    def detect_frame(
        self,
        frame_bgr: np.ndarray,
        roi: Optional[RoiRect] = None,
        ocr_texts: Optional[Iterable[str]] = None,
    ) -> LootDetection:
        """先尝试模板匹配（若已提供模板），再以 OCR 文本兜底。"""
        if frame_bgr is not None and frame_bgr.size > 0 and "crystal" in self._templates:
            h, w = frame_bgr.shape[:2]
            rect = roi or default_loot_roi(w, h)
            ys, xs = rect.as_slice()
            crop = frame_bgr[ys, xs]
            c_tpl = self._templates["crystal"]
            if crop.shape[0] >= c_tpl.shape[0] and crop.shape[1] >= c_tpl.shape[1]:
                c_score = float(cv2.matchTemplate(crop, c_tpl, cv2.TM_CCOEFF_NORMED).max())
                best_sec = 0.0
                best_kind = ""
                for kind in ("reputation", "ounce"):
                    tpl = self._templates.get(kind)
                    if tpl is None or crop.shape[0] < tpl.shape[0] or crop.shape[1] < tpl.shape[1]:
                        continue
                    score = float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED).max())
                    if score > best_sec:
                        best_sec = score
                        best_kind = kind
                if c_score >= self._crystal_th and best_sec >= self._secondary_th:
                    return LootDetection(
                        detected=True,
                        crystal_score=c_score,
                        secondary_score=best_sec,
                        secondary_kind=best_kind,
                        source="template",
                    )
        if ocr_texts is not None:
            return self.detect_from_texts(ocr_texts)
        return LootDetection(detected=False, source="none")


class AutoChestMarker:
    """结合 1.6s 位置回溯与重叠歧义检查的保守自动标点器。"""

    def __init__(
        self,
        markers: Iterable[ChestMarker] = (),
        *,
        lookback_sec: float = 1.6,
        cooldown_sec: float = 6.0,
        auto_radius_px: float = 65.0,
        confirm_radius_px: float = 140.0,
        min_confidence: float = 0.50,
    ) -> None:
        self._markers: list[ChestMarker] = list(markers)
        self._lookback_sec = max(0.0, float(lookback_sec))
        self._cooldown_sec = max(0.5, float(cooldown_sec))
        self._auto_radius_px = max(1.0, float(auto_radius_px))
        self._confirm_radius_px = max(self._auto_radius_px, float(confirm_radius_px))
        self._min_confidence = max(0.0, min(1.0, float(min_confidence)))
        self._history: deque[tuple[float, float, float, float]] = deque()
        self._last_trigger_ts = -1e9

    def set_markers(self, markers: Iterable[ChestMarker]) -> None:
        self._markers = list(markers)

    @property
    def markers(self) -> list[ChestMarker]:
        return list(self._markers)

    def record_pose(
        self,
        map_x: float,
        map_y: float,
        confidence: float,
        timestamp: Optional[float] = None,
    ) -> None:
        ts = time.time() if timestamp is None else float(timestamp)
        self._history.append((ts, float(map_x), float(map_y), float(confidence)))
        cutoff = ts - max(self._lookback_sec * 3.0, 6.0)
        while self._history and self._history[0][0] < cutoff:
            self._history.popleft()

    def _lookback_pose(self, now: float) -> Optional[tuple[float, float, float]]:
        if not self._history:
            return None
        target = now - self._lookback_sec
        best = min(self._history, key=lambda item: abs(item[0] - target))
        if now - best[0] > max(self._lookback_sec * 2.5, 5.0):
            return None
        return (best[1], best[2], best[3])

    def evaluate_loot(
        self,
        detection: LootDetection,
        collected_ids: set[str],
        timestamp: Optional[float] = None,
    ) -> Optional[AutoMarkEvent]:
        """当检测到奖励提示时返回自动标点事件（auto 或 confirm）；无匹配/冷却中返回 None。"""
        if not detection.detected:
            return None
        now = time.time() if timestamp is None else float(timestamp)
        if now - self._last_trigger_ts < self._cooldown_sec:
            return None
        pose = self._lookback_pose(now)
        if pose is None:
            return None
        px, py, conf = pose

        candidates: list[tuple[float, ChestMarker]] = []
        for marker in self._markers:
            if marker.id in collected_ids:
                continue
            dist = math.hypot(marker.x - px, marker.y - py)
            if dist <= self._confirm_radius_px:
                candidates.append((dist, marker))
        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0])
        best_dist, best_marker = candidates[0]
        ambiguous = len(candidates) >= 2 and (candidates[1][0] - best_dist) < 25.0

        self._last_trigger_ts = now
        if conf < self._min_confidence:
            return AutoMarkEvent(
                marker_id=best_marker.id,
                name=best_marker.name,
                region=best_marker.region,
                distance_px=best_dist,
                timestamp=now,
                mode="confirm",
                reason=f"定位置信度偏低 ({conf:.2f})",
            )
        if ambiguous:
            return AutoMarkEvent(
                marker_id=best_marker.id,
                name=best_marker.name,
                region=best_marker.region,
                distance_px=best_dist,
                timestamp=now,
                mode="confirm",
                reason="附近存在多个重叠点位，请手动确认",
            )
        if best_dist > self._auto_radius_px:
            return AutoMarkEvent(
                marker_id=best_marker.id,
                name=best_marker.name,
                region=best_marker.region,
                distance_px=best_dist,
                timestamp=now,
                mode="confirm",
                reason=f"距离点位较远 ({best_dist:.0f}px)，请手动确认",
            )
        return AutoMarkEvent(
            marker_id=best_marker.id,
            name=best_marker.name,
            region=best_marker.region,
            distance_px=best_dist,
            timestamp=now,
            mode="auto",
            reason=f"检测到奖励提示（{detection.source}）",
        )


def nearby_uncollected(
    x: float,
    y: float,
    markers: Iterable[ChestMarker],
    collected_ids: set[str],
    *,
    limit: int = 5,
    category: Optional[str] = None,
) -> list[dict]:
    """筛选最近 N 个未清地表点位（直线像素距离 + 方位角）。"""
    rows = []
    for marker in markers:
        if marker.id in collected_ids:
            continue
        if category and marker.category != category:
            continue
        dx = marker.x - float(x)
        dy = marker.y - float(y)
        dist = math.hypot(dx, dy)
        bearing = (math.degrees(math.atan2(dx, -dy)) + 360.0) % 360.0
        rows.append(
            (
                dist,
                {
                    "id": marker.id,
                    "name": marker.name,
                    "region": marker.region,
                    "category": marker.category,
                    "x": round(marker.x, 2),
                    "y": round(marker.y, 2),
                    "distance_px": round(dist, 1),
                    "bearing_deg": round(bearing, 1),
                },
            )
        )
    rows.sort(key=lambda item: item[0])
    return [item[1] for item in rows[: max(1, int(limit))]]
