"""地图快速传送辅助（MapFastTravelMixin / MapFastTravelTask）。

职责：
1. ``MapFastTravelMixin.fast_travel_to_waypoint(target_name)``：按 ``m`` 打开大地图 →
   OCR 匹配目标传送点并点击 → 核对右侧面板出现「快速移动」（未解锁只见「追踪/未解锁」
   则返回 ``"locked"`` 绝不盲点）→ 点击「快速移动」→ 等待确认回到主世界。
2. ``MapFastTravelTask``：常驻触发任务（默认 ``_enabled=False``，未实机验证，
   ``evidence=EvidenceLevel.OFFLINE_VERIFIED``），在大地图选中传送点弹出「快速移动」
   详情面板时自动确认点击并带冷却防连点；遇到禁词或未解锁提示一律拦截不点。

所有输入均经 ``GameTaskBase`` 输入守卫（``click`` / ``send_key``）。

实机只读取证（2026-12-29，提权冷启动，1920×1080）：
- 按 ``m`` 打开大地图、ESC 关闭回主世界；地图左上角是「<区域名> / 探索度 N%」，没有「地图」标题
  （``map_travel_rules.MAP_EXPLORE_TEXTS``），选中图标后右侧面板才出现「快速移动」；
- 点击 OCR 地标文字（如「联合矿物大厦」）不会选中任何东西，可选的是地图图标；点活动图标打开
  「电激实验」面板（标题/描述/可获得奖励/消耗精力：30/快速移动）。本轮只读未点击「快速移动」，
  传送结果与是否扣精力未实机确认；``fast_travel_to_waypoint`` 按名称点击地标文本的路径因此未通过
  实机验证，仅作离线能力/文字列表地图模式保留。

2026-12-30 提权实机补验（1920×1080，WGC）：按 `m` 打开大地图（左上「临河区 / 探索度 5.35%」）、
按住 ESC 0.08s 关闭回主世界；**可点的是地图图标，地标文字不可点**：
- 蓝色菱形「思维图钉」图标（点 (1041,592)）→ 右侧面板「思维图钉 / 爵区莫戈街临河区 / 快速移动」
  → 点「快速移动」→ 回主世界（任务距离 856m→34m）；地图体力 133/240 → 134/240（自然恢复），
  **不扣精力**；
- 深色菱形活动图标（点 (1156,134)）→ 右侧「英雄的道路 / 消耗精力：30 / 快速移动」→ 点「快速移动」
  → 回主世界「英雄的道路 / 手法积累」入口；地图体力 134/240 → 135/240（自然恢复），
  **「快速移动」不扣「消耗精力：30」**（该数值是活动/副本进入消耗，不是传送费）；
- 点蓝色菱形图标 (388,254) 会把地图视图切到相邻区域（临河区），不是打开传送面板；图标选择仍按
  图标位置点击，`fast_travel_to_waypoint(target_name)` 的按 OCR 地标文字匹配路径实机无效。
"""

from __future__ import annotations

import time

from ok import TriggerTask
from ok.util.process import is_admin

from tasks import map_travel_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase
from tasks.task_ui import apply_task_ui
from tasks.ui_config import cfg_bool, cfg_float

TRIGGER_INTERVAL = 0.5
DEFAULT_CLICK_COOLDOWN = 1.5
MAP_KEY = "m"
MAP_OPEN_WAIT_SEC = 1.0


class MapFastTravelMixin:
    """大地图快速传送子流程（宿主需提供 GameTaskBase 的 OCR/点击/等待/日志工具）。"""

    def _map_frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _map_open_and_ocr(self, timeout=8.0):
        deadline = time.time() + max(0.5, float(timeout))
        while True:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or ())
            view = map_travel_rules.parse_map_panel(boxes, self._map_frame_size())
            if view.on_map:
                return boxes, view
            if time.time() >= deadline:
                return boxes, view
            self._safe_sleep(0.5)

    def fast_travel_to_waypoint(self, target_name: str, *, timeout: float = 12.0) -> str:
        """按 M 打开大地图并传送到指定名称的传送点。

        返回：``"teleported"`` / ``"locked"`` / ``"not_found"`` / ``"forbidden"`` / ``"timeout"``。
        """
        name = str(target_name or "").strip()
        if not name:
            return "not_found"
        self._ensure_foreground()
        self.send_key(MAP_KEY, after_sleep=MAP_OPEN_WAIT_SEC)
        boxes, view = self._map_open_and_ocr(timeout=min(timeout, 6.0))
        if view.forbidden_hit:
            self.log_info(f"地图快速传送中止：{view.reason}")
            return "forbidden"
        if not view.on_map:
            self.log_info("未确认打开大地图，中止快速传送")
            return "timeout"

        waypoint = map_travel_rules.match_waypoint_box(boxes, name)
        if waypoint is None:
            self.log_info(f"大地图未唯一识别到传送点「{name}」")
            return "not_found"

        self.log_info(f"大地图点击传送点「{name}」: {waypoint}")
        self._ensure_foreground()
        self.click(waypoint, after_sleep=0.9)

        deadline = time.time() + max(1.0, float(timeout))
        while True:
            self._foreground_frame()
            panel_boxes = list(self.ocr(log=False) or ())
            panel = map_travel_rules.parse_map_panel(panel_boxes, self._map_frame_size())
            decision = map_travel_rules.decide_fast_travel(
                panel, require_map_screen=True, auto_confirm=True
            )
            if decision.action == "forbidden":
                self.log_info(f"地图快速传送拦截：{decision.reason}")
                return "forbidden"
            if decision.action == "locked":
                self.log_info(f"传送点「{name}」未解锁，不点击追踪")
                return "locked"
            if decision.action == "click_fast_travel":
                self.log_info(f"点击「快速移动」前往「{name}」")
                self._ensure_foreground()
                self.click(decision.target_box, after_sleep=1.2)
                if self._wait_main_world(max(1.0, float(timeout))):
                    return "teleported"
                return "timeout"
            if time.time() >= deadline:
                return "timeout"
            self._safe_sleep(0.5)


class MapFastTravelTask(MapFastTravelMixin, GameTaskBase, TriggerTask):
    """大地图自动确认快速移动触发任务（默认关闭；快速移动点击→传送已实机验证，选图标未自动化）。"""

    module_id = "map_fast_travel"
    title = "地图快速传送"
    evidence = EvidenceLevel.LIVE_PARTIAL
    evidence_note = ("纯逻辑与假 OCR 触发测试通过；2026-12-29 实机只读：M 大地图无「地图」标题、"
                     "以「探索度 N%」识别，选中图标后右侧面板含「快速移动」；2026-12-30 实机确认"
                     "点「快速移动」→回主世界、不扣精力（思维图钉与英雄的道路各一次），地图图标按坐标点击，"
                     "快速移动按钮由本任务自动点击尚未实机跑过；按名称点地标文字的路径实机无效")
    live_verified = False
    TRIGGER_INTERVAL = TRIGGER_INTERVAL

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="地图快速传送",
            description="大地图自动确认快速移动",
            icon="globe",
            group="日常",
        )
        self.default_config.update({
            "自动确认快速移动": True,
            "仅限大地图界面": True,
            "点击冷却（秒）": DEFAULT_CLICK_COOLDOWN,
            "检测间隔（秒）": TRIGGER_INTERVAL,
        })
        self.config_description.update({
            "自动确认快速移动": "在大地图选中传送点后自动点击右侧「快速移动」按钮",
            "仅限大地图界面": "仅在确认左上角处于大地图界面时触发，避免其他页面误点",
            "点击冷却（秒）": "两次自动点击之间的最小冷却间隔",
            "检测间隔（秒）": "轮询大地图界面的间隔秒数",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "点击冷却（秒）": {"min": 0.5, "max": 10.0, "step": 0.1},
            "检测间隔（秒）": {"min": 0.2, "max": 5.0, "step": 0.1},
        })
        self.trigger_interval = TRIGGER_INTERVAL
        self._last_click_at = 0.0
        self.visible = True

    def map_travel_step(self, now: float | None = None) -> map_travel_rules.FastTravelDecision:
        """执行单帧检测与可选快速移动点击（返回本次决策，供单测直接验证）。"""
        ts = time.time() if now is None else float(now)
        interval = max(0.2, cfg_float(self.config, "检测间隔（秒）", None, TRIGGER_INTERVAL))
        self.trigger_interval = interval
        cooldown = max(0.5, cfg_float(self.config, "点击冷却（秒）", None, DEFAULT_CLICK_COOLDOWN))
        if ts - float(getattr(self, "_last_click_at", 0.0)) < cooldown:
            return map_travel_rules.FastTravelDecision("idle", reason="冷却中")
        auto_confirm = cfg_bool(self.config, "自动确认快速移动", None, True)
        require_map = cfg_bool(self.config, "仅限大地图界面", None, True)
        frame = getattr(self, "frame", None)
        if frame is None:
            return map_travel_rules.FastTravelDecision("idle", reason="无可用画面帧")
        boxes = list(self.ocr(log=False) or ())
        view = map_travel_rules.parse_map_panel(boxes, self._map_frame_size())
        decision = map_travel_rules.decide_fast_travel(
            view,
            require_map_screen=require_map,
            auto_confirm=auto_confirm,
        )
        if decision.action == "click_fast_travel" and decision.target_box is not None:
            self.log_info(f"地图快速传送：点击「快速移动」({decision.reason})")
            self._ensure_foreground()
            self.click(decision.target_box, after_sleep=0.4)
            self._last_click_at = ts
        elif decision.action in ("forbidden", "locked"):
            self.log_info(f"地图快速传送：{decision.reason}")
        return decision

    def run(self):
        if not is_admin():
            return False
        decision = self.map_travel_step()
        return decision.action == "click_fast_travel"
