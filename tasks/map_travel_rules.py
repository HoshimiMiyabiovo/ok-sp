"""地图快速传送纯逻辑规则（离线可测，不抓帧、不点击、不依赖 ok-script 运行时）。

职责：
- 从大地图 OCR 框解析当前是否处于大地图界面、右侧详情面板是否出现「快速移动」按钮、
  是否命中「追踪/未解锁/暂未解锁」未解锁态、是否命中危险/消耗禁词；
- 决定本轮动作：``click_fast_travel`` / ``locked`` / ``forbidden`` / ``idle``；
- 按目标传送点名称匹配大地图上的候选框（精确优先，唯一包含次之）。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

MAP_TITLE_TEXTS = ("地图",)
# 2026-12-29 提权实机（按 M 打开大地图）：左上角显示「<区域名> / 探索度 N%」，没有「地图」标题；
# 选中活动/地点图标后右侧详情面板才有「快速移动」，此时左上角探索度不再 OCR。两处都算大地图界面。
MAP_EXPLORE_TEXTS = ("探索度",)
FAST_TRAVEL_TEXT = "快速移动"
LOCKED_TEXTS = ("追踪", "未解锁", "暂未解锁")
FORBIDDEN_TEXTS = ("放弃", "退出游戏", "购买", "充值", "消耗道具", "补充精力")


def _compact(text) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def _box_text(box) -> str:
    if isinstance(box, dict):
        return str(box.get("name") or box.get("text") or box.get("t") or "")
    return str(getattr(box, "name", box) or "")


def _box_center(box) -> tuple[float, float]:
    if isinstance(box, dict):
        x = float(box.get("x", 0) or 0)
        y = float(box.get("y", 0) or 0)
        w = float(box.get("width", box.get("w", 0)) or 0)
        h = float(box.get("height", box.get("h", 0)) or 0)
        return x + w / 2.0, y + h / 2.0
    x = float(getattr(box, "x", 0) or 0)
    y = float(getattr(box, "y", 0) or 0)
    w = float(getattr(box, "width", 0) or 0)
    h = float(getattr(box, "height", 0) or 0)
    return x + w / 2.0, y + h / 2.0


@dataclass(frozen=True)
class MapPanelView:
    """大地图当前帧解析结果。"""

    on_map: bool
    fast_travel_box: object = None
    locked: bool = False
    title: str = ""
    forbidden_hit: str = ""
    reason: str = ""


@dataclass(frozen=True)
class FastTravelDecision:
    """快速传送纯逻辑决策。"""

    action: str  # click_fast_travel | locked | forbidden | idle
    target_box: object = None
    reason: str = ""


def parse_map_panel(boxes, frame_size=None) -> MapPanelView:
    """解析大地图界面 OCR 结果。"""
    items = list(boxes or ())
    if not items:
        return MapPanelView(on_map=False, reason="当前帧无 OCR 文本")

    width = height = 0.0
    if frame_size and len(frame_size) == 2:
        try:
            width, height = float(frame_size[0]), float(frame_size[1])
        except (TypeError, ValueError):
            width = height = 0.0

    title = ""
    on_map = False
    fast_travel_candidates = []
    locked = False
    forbidden_hit = ""

    for box in items:
        compact = _compact(_box_text(box))
        if not compact:
            continue
        cx, cy = _box_center(box)

        if not forbidden_hit:
            for bad in FORBIDDEN_TEXTS:
                if bad in compact:
                    forbidden_hit = bad
                    break

        if not on_map:
            for marker in MAP_TITLE_TEXTS:
                if compact == marker:
                    if height <= 0 or (cy <= 0.18 * height and (width <= 0 or cx <= 0.30 * width)):
                        on_map = True
                        title = marker
                        break
        if not on_map:
            for marker in MAP_EXPLORE_TEXTS:
                if marker in compact and "%" in compact:
                    if height <= 0 or (cy <= 0.18 * height and (width <= 0 or cx <= 0.30 * width)):
                        on_map = True
                        title = compact
                        break

        if compact == FAST_TRAVEL_TEXT:
            if width <= 0 or cx >= 0.50 * width:
                fast_travel_candidates.append(box)
        elif FAST_TRAVEL_TEXT in compact and (width <= 0 or cx >= 0.55 * width):
            fast_travel_candidates.append(box)

        for marker in LOCKED_TEXTS:
            if compact == marker or (marker in compact and (width <= 0 or cx >= 0.55 * width)):
                locked = True
                break

    fast_travel_box = None
    if fast_travel_candidates:
        fast_travel_box = max(
            fast_travel_candidates,
            key=lambda b: _box_center(b)[1],
        )
        # 若已有「快速移动」按钮，视为大地图传送详情面板已打开且传送点可用。
        on_map = True
        if not title:
            title = "快速移动详情"
        locked = False

    if forbidden_hit:
        return MapPanelView(
            on_map=on_map,
            fast_travel_box=fast_travel_box,
            locked=locked,
            title=title,
            forbidden_hit=forbidden_hit,
            reason=f"检测到禁词「{forbidden_hit}」，拒绝自动点击",
        )
    if fast_travel_box is not None:
        return MapPanelView(
            on_map=True,
            fast_travel_box=fast_travel_box,
            locked=False,
            title=title,
            reason="识别到「快速移动」按钮",
        )
    if locked and on_map:
        return MapPanelView(
            on_map=True,
            fast_travel_box=None,
            locked=True,
            title=title,
            reason="传送点未解锁（仅显示「追踪/未解锁」）",
        )
    if on_map:
        return MapPanelView(
            on_map=True,
            fast_travel_box=None,
            locked=False,
            title=title,
            reason="大地图已打开，未选中可传送点",
        )
    return MapPanelView(
        on_map=False,
        reason="非大地图界面",
    )


def decide_fast_travel(
    view: Optional[MapPanelView],
    *,
    require_map_screen: bool = True,
    auto_confirm: bool = True,
) -> FastTravelDecision:
    """根据大地图解析结果决定是否点击「快速移动」。"""
    if view is None:
        return FastTravelDecision("idle", reason="未读取到地图状态")
    if view.forbidden_hit:
        return FastTravelDecision("forbidden", reason=view.reason)
    if require_map_screen and not view.on_map:
        return FastTravelDecision("idle", reason="当前不在大地图界面")
    if view.locked:
        return FastTravelDecision("locked", reason=view.reason or "传送点未解锁，不点击追踪")
    if view.fast_travel_box is None:
        return FastTravelDecision("idle", reason=view.reason or "未见「快速移动」按钮")
    if not auto_confirm:
        return FastTravelDecision("idle", reason="未开启自动确认快速移动")
    return FastTravelDecision(
        "click_fast_travel",
        target_box=view.fast_travel_box,
        reason="大地图详情面板出现「快速移动」，允许自动确认传送",
    )


def match_waypoint_box(boxes, target_name: str):
    """按目标传送点名称匹配 OCR 框：精确唯一优先，其次唯一包含匹配。"""
    target = _compact(target_name)
    if not target:
        return None
    exact = [box for box in (boxes or ()) if _compact(_box_text(box)) == target]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    loose = [box for box in (boxes or ()) if target in _compact(_box_text(box))]
    if len(loose) == 1:
        return loose[0]
    return None
