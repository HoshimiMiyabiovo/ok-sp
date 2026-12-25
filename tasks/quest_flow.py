"""自动推进/跳过剧情触发流程（QuestFlowMixin / QuestFlowTask）。

行为与边界（参考 ok-spa「自动推进剧情」任务文档 + Els00Qan/ok-sp 的 vision.py/quest.py 行为；
只借鉴文案/流程，不拷贝代码）：
- 默认只推进对话：检测到剧情对话右下角推进提示 → 点击；只有字幕没有推进提示 → 发空格；
  字幕旁出现选项 → 保留手动选择（不点推进提示、不发空格）；
- 「跳过剧情」默认关闭；开启后点击跳过按钮并识别「跳过剧情」确认框里的确认按钮；确认框或
  「剧情梗概」页含奖励/支付/消耗等风险文案时绝不确认；
- 点击首次跳过按钮或剧情梗概「跳过剧情」进入确认观察阶段：至少观察
  `Confirm Observe Seconds`（下限强制 4 秒），期间只接受确认框确认按钮/剧情梗概「跳过剧情」，
  不再点首次跳过按钮、不发空格；
- 「剧情梗概」页（标题 + 继续观看 + 跳过剧情）：开启跳过点右侧「跳过剧情」，否则自动推进
  点左侧「继续观看」；
- 角色控制/探索界面（主世界 HUD 特征命中）不触发；只在前台游戏窗口操作（不在前台直接放弃
  本轮，不切前台）；每次点击前用真实鼠标相对位移唤醒游戏自动隐藏的指针，点击后恢复原指针位置。

证据状态：本仓库没有剧情对话/确认框/剧情梗概实机截图夹具；规则与流程仅通过离线合成帧/假 OCR
测试（tests/test_quest_flow.py），**未实机验证**。`Advance Prompt Feature` / `Skip Button Feature`
默认模板名在当前 assets/templates 中不存在（缺失时自动退回 OCR/颜色形状启发式，不报错也不猜
硬编码坐标）；实机取证后再补模板/区域配置。任务页触发区可见（`visible=True`），但默认关闭
（TriggerTask `_enabled=False`），需使用者手动开启后才会轮询。
"""

import ctypes
from dataclasses import replace
import os
import re
import time

from ok import Box, TaskDisabledException, TriggerTask

from tasks import quest_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui
from tasks.ui_config import cfg_bool, cfg_float

TRIGGER_INTERVAL = 0.4
DEFAULT_CLICK_COOLDOWN = 1.0
DEFAULT_MATCH_THRESHOLD = 0.8
DEFAULT_CONFIRM_OBSERVE_SEC = 4.0
DEFAULT_CONFIRM_MAX_CLICKS = 3
DEFAULT_WAKE_POINTER_PIXELS = 8

QUEST_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "Auto Advance": True,
    "Skip Story": False,
    "Click Cooldown (s)": DEFAULT_CLICK_COOLDOWN,
    "Match Threshold": DEFAULT_MATCH_THRESHOLD,
    "Confirm Observe Seconds": DEFAULT_CONFIRM_OBSERVE_SEC,
    "Confirm Max Clicks": DEFAULT_CONFIRM_MAX_CLICKS,
    "Wake Pointer Pixels": DEFAULT_WAKE_POINTER_PIXELS,
    "Use Prompt Shape Heuristic": True,
    "Advance Prompt Feature": "quest_advance_prompt",
    "Skip Button Feature": "quest_skip_button",
    "Advance Prompt Region": "0.78,0.80,0.99,0.99",
    "Subtitle Region": "0.10,0.78,0.90,0.98",
    "Option Region": "0.58,0.32,0.99,0.74",
    "Top Controls Region": "0.00,0.00,1.00,0.20",
    "Dialog Region": "0.16,0.18,0.84,0.88",
    "Summary Region": "0.08,0.10,0.96,0.98",
    "Risk Keywords": ",".join(quest_rules.DEFAULT_RISK_KEYWORDS),
    "Skip Texts": ",".join(quest_rules.DEFAULT_SKIP_TEXTS),
    "Advance Texts": ",".join(quest_rules.DEFAULT_ADVANCE_TEXTS),
    "Confirm Texts": ",".join(quest_rules.DEFAULT_CONFIRM_TEXTS),
}

QUEST_CONFIG_DESCRIPTION = {
    "Auto Advance": "自动推进对话：点右下角推进提示；只有字幕没有提示时发送空格（默认开）",
    "Skip Story": (
        "是否跳过剧情（默认关）：开启后才点跳过按钮/剧情梗概的「跳过剧情」并识别确认框；"
        "确认框或剧情梗概页含奖励/支付/消耗等风险文案时绝不确认"),
    "Click Cooldown (s)": "两次自动输入（点击或空格）之间的最小间隔秒（默认 1.0）",
    "Match Threshold": "推进提示/跳过按钮模板匹配阈值（默认 0.8；仅模板存在时生效）",
    "Confirm Observe Seconds": (
        "点击首次跳过按钮后的确认观察秒数（默认 4 秒；代码强制下限 4 秒，"
        "避免短暂确认弹窗被轮询错过）"),
    "Confirm Max Clicks": "单个确认观察阶段最多确认/跳过点击次数（默认 3，防重复点击）",
    "Wake Pointer Pixels": (
        "点击前用相对鼠标位移唤醒游戏自动隐藏指针的像素（默认 8）；点击后按相对位移恢复原位置"),
    "Use Prompt Shape Heuristic": (
        "模板缺失时是否用右下角亮暖色小图形启发式定位推进提示（离线验证，未实机取证）"),
    "Advance Prompt Feature": "右下角推进提示模板特征名（默认 quest_advance_prompt；模板缺失自动退回 OCR/启发式）",
    "Skip Button Feature": "跳过按钮模板特征名（默认 quest_skip_button；模板缺失自动退回顶部 OCR 文案）",
    "Advance Prompt Region": "推进提示检测区域 x1,y1,x2,y2（帧比例，默认 0.78,0.80,0.99,0.99，未实机取证）",
    "Subtitle Region": "字幕检测区域 x1,y1,x2,y2（默认 0.10,0.78,0.90,0.98，未实机取证）",
    "Option Region": "对话选项检测区域 x1,y1,x2,y2（默认 0.58,0.32,0.99,0.74，未实机取证）",
    "Top Controls Region": "顶部跳过/自动控件检测区域（默认 0.00,0.00,1.00,0.20，未实机取证）",
    "Dialog Region": "确认弹窗识别区域（默认 0.16,0.18,0.84,0.88，未实机取证）",
    "Summary Region": "剧情梗概页识别区域（默认 0.08,0.10,0.96,0.98，未实机取证）",
    "Risk Keywords": "风险文案关键词（逗号分隔；默认 奖励/支付/消耗/购买/充值/解锁/兑换/花费/扣除/扣费）",
    "Skip Texts": "跳过按钮文案（逗号分隔；默认 跳过/跳过剧情/跳过动画/跳过对话/跳过Esc/Esc跳过）",
    "Advance Texts": "推进提示文案（逗号分隔；默认 点击继续/点击屏幕继续/点击空白处继续/下一句/点击推进/继续对话）",
    "Confirm Texts": "跳过确认框的确认按钮文案（逗号分隔；默认 确认/确定/确认跳过）",
}


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def read_cursor_position():
    """读取当前鼠标屏幕绝对坐标；非 Windows 或 API 不可用返回 None（只读，不发送输入）。"""

    if os.name != "nt":
        return None
    try:
        point = _Point()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
            return int(point.x), int(point.y)
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None
    return None


class QuestFlowMixin:
    """剧情推进/跳过子流程：宿主类需提供 GameTaskBase 的取帧/OCR/输入/配置/日志工具。

    公开入口：`quest_step(now=None)` 执行一次观察-决策-动作并返回 `QuestStep`；
    `run()` 由 `QuestFlowTask` 实现为触发任务入口（返回本轮是否真的发送了输入）。
    """

    def _quest_state(self):
        state = getattr(self, "_quest_state_obj", None)
        if state is None:
            state = {
                "cooldown_until": 0.0,
                "confirm_pending": False,
                "phase_started": 0.0,
                "phase_until": 0.0,
                "phase_hard_until": 0.0,
                "confirm_clicks": 0,
                "last_log": None,
                "missing_features": set(),
            }
            self._quest_state_obj = state
        return state

    def reset_quest_state(self):
        """清空冷却/确认观察阶段等运行态（任务停用或手工重置时调用）。"""

        self._quest_state_obj = None

    # ---------------- 主循环单步 ----------------

    def quest_step(self, now=None):
        """执行一次剧情观察与动作；返回 QuestStep（输入守卫拒绝时本轮放弃）。"""

        now = time.time() if now is None else float(now)
        state = self._quest_state()
        auto_advance = cfg_bool(self.config, "自动推进对话", "Auto Advance", True)
        skip_story = cfg_bool(self.config, "自动跳过剧情", "Skip Story", False)
        if not self._is_window_foreground():
            return self._quest_result(state, quest_rules.QuestAction(
                quest_rules.ACTION_IDLE, reason="游戏窗口不在前台，放弃本轮"), False)
        if not auto_advance and not skip_story:
            return self._quest_result(state, quest_rules.QuestAction(
                quest_rules.ACTION_IDLE, reason="自动推进与跳过剧情均已关闭"), False)
        frame = self.frame
        size = quest_rules.frame_size(frame)
        if frame is None or size is None:
            return self._quest_result(state, quest_rules.QuestAction(
                quest_rules.ACTION_IDLE, reason="取不到有效画面帧"), False)
        if self._quest_in_exploration(frame):
            self._quest_clear_phase(state)
            return self._quest_result(state, quest_rules.QuestAction(
                quest_rules.ACTION_IDLE, reason="角色控制/探索界面，不触发"), False)

        boxes = self.ocr(frame=frame, log=False) or []
        view = self._quest_classify(frame, boxes, size)
        if (view.story_context and view.summary is None and not view.advance_boxes
                and self._cfg_bool("Use Prompt Shape Heuristic", True)):
            region = quest_rules.parse_region(
                self.config.get("Advance Prompt Region"), quest_rules.DEFAULT_ADVANCE_REGION)
            detected = quest_rules.find_advance_prompt_shape(frame, region)
            if detected is not None:
                view = replace(view, advance_boxes=(detected,))

        max_clicks = max(1, self._cfg_int("Confirm Max Clicks", DEFAULT_CONFIRM_MAX_CLICKS))
        pending = bool(state["confirm_pending"])
        if pending and now >= float(state["phase_until"]):
            hold = quest_rules.confirm_phase_should_hold(
                view, skip_story=skip_story, confirm_clicks=int(state["confirm_clicks"]),
                max_confirm_clicks=max_clicks)
            if not hold or now >= float(state["phase_hard_until"]):
                elapsed = max(0.0, now - float(state["phase_started"]))
                self._quest_clear_phase(state)
                pending = False
                self.log_info("剧情推进：确认观察阶段结束（已观察 %.1f 秒）" % elapsed)

        action = quest_rules.decide_quest_action(
            view, skip_story=skip_story, auto_advance=auto_advance,
            confirm_pending=pending, confirm_clicks=int(state["confirm_clicks"]),
            max_confirm_clicks=max_clicks)
        cooldown = max(0.0, cfg_float(self.config, "点击间隔（秒）", "Click Cooldown (s)", DEFAULT_CLICK_COOLDOWN))
        if action.is_input and now < float(state["cooldown_until"]):
            throttled = replace(action, reason=action.reason + "（点击冷却中）")
            return self._quest_result(state, throttled, False, log=False)

        performed = self._quest_perform(action, pending)
        if not performed:
            return self._quest_result(state, action, False)
        state["cooldown_until"] = now + cooldown
        if action.enters_confirm_phase:
            observe = quest_rules.clamp_confirm_observe_seconds(
                self._cfg_float("Confirm Observe Seconds", DEFAULT_CONFIRM_OBSERVE_SEC))
            state["confirm_pending"] = True
            state["phase_started"] = now
            state["phase_until"] = now + observe
            state["phase_hard_until"] = now + observe * 2.0
            state["confirm_clicks"] = 0
            self.log_info("剧情跳过：触发确认观察阶段（至少 %.1f 秒，只接受确认框/剧情梗概跳过）" % observe)
        elif pending and action.kind in (quest_rules.ACTION_CONFIRM_SKIP,
                                         quest_rules.ACTION_SUMMARY_SKIP):
            state["confirm_clicks"] = int(state["confirm_clicks"]) + 1
        state["last_log"] = None
        self.log_info("剧情推进：执行 %s（%s）" % (action.kind, action.reason))
        return quest_rules.QuestStep(action, True)

    def _quest_perform(self, action, pending):
        """真正发送一轮输入；守卫拒绝/任务停止时返回 False（本轮放弃，不记新冷却）。"""

        kind = action.kind
        try:
            if kind == quest_rules.ACTION_ADVANCE_CLICK:
                self._quest_wake_click(action.box)
                return True
            if kind == quest_rules.ACTION_ADVANCE_SPACE:
                self.send_key("space")
                return True
            if kind in (quest_rules.ACTION_SKIP, quest_rules.ACTION_SUMMARY_SKIP,
                        quest_rules.ACTION_SUMMARY_WATCH, quest_rules.ACTION_CONFIRM_SKIP):
                self._quest_wake_click(action.box)
                return True
        except TaskDisabledException as exc:
            self.log_info("剧情推进：输入被守卫拒绝或任务已停止，放弃本轮（%s）" % exc)
            return False
        except (AttributeError, TypeError, ValueError) as exc:
            # 动作框异常（例如模板命中框字段缺失）：记录并放弃，不猜坐标补点
            self.log_info("剧情推进：动作框无效，放弃本轮（%s）" % exc)
            return False
        return False

    # ---------------- 读屏 → StoryView ----------------

    def _quest_classify(self, frame, boxes, size):
        threshold = self._cfg_float("Match Threshold", DEFAULT_MATCH_THRESHOLD)
        advance_template = self._quest_find_feature(
            self.config.get("Advance Prompt Feature", ""), frame, threshold)
        skip_template = self._quest_find_feature(
            self.config.get("Skip Button Feature", ""), frame, threshold)
        return quest_rules.classify_story_view(
            boxes, size,
            skip_texts=quest_rules.split_keywords(
                self.config.get("Skip Texts"), quest_rules.DEFAULT_SKIP_TEXTS),
            advance_texts=quest_rules.split_keywords(
                self.config.get("Advance Texts"), quest_rules.DEFAULT_ADVANCE_TEXTS),
            confirm_texts=quest_rules.split_keywords(
                self.config.get("Confirm Texts"), quest_rules.DEFAULT_CONFIRM_TEXTS),
            risk_keywords=quest_rules.split_keywords(
                self.config.get("Risk Keywords"), quest_rules.DEFAULT_RISK_KEYWORDS),
            advance_region=quest_rules.parse_region(
                self.config.get("Advance Prompt Region"), quest_rules.DEFAULT_ADVANCE_REGION),
            subtitle_region=quest_rules.parse_region(
                self.config.get("Subtitle Region"), quest_rules.DEFAULT_SUBTITLE_REGION),
            option_region=quest_rules.parse_region(
                self.config.get("Option Region"), quest_rules.DEFAULT_OPTION_REGION),
            top_region=quest_rules.parse_region(
                self.config.get("Top Controls Region"), quest_rules.DEFAULT_TOP_REGION),
            dialog_region=quest_rules.parse_region(
                self.config.get("Dialog Region"), quest_rules.DEFAULT_DIALOG_REGION),
            summary_region=quest_rules.parse_region(
                self.config.get("Summary Region"), quest_rules.DEFAULT_SUMMARY_REGION),
            advance_template=advance_template, skip_template=skip_template,
        )

    def _quest_main_world_features(self):
        raw = str(self.config.get("Main World Features") or "")
        return [part.strip() for part in re.split(r"[,，]", raw) if part.strip()]

    def _quest_in_exploration(self, frame):
        """角色控制/探索界面判定：主世界 HUD 特征全部命中即视为探索界面。"""

        features = self._quest_main_world_features()
        if not features:
            return False
        threshold = self._cfg_float("Main World Threshold", 0.70)
        for name in features:
            if self._quest_find_feature(name, frame, threshold) is None:
                return False
        return True

    def _quest_find_feature(self, name, frame, threshold):
        """模板匹配（可选）：特征不存在/运行时报错只记一次日志并返回 None，不阻断 OCR 兜底。"""

        name = str(name or "").strip()
        if not name:
            return None
        state = self._quest_state()
        missing = state["missing_features"]
        if name in missing:
            return None
        exists = getattr(self, "feature_exists", None)
        if callable(exists):
            try:
                if not exists(name):
                    missing.add(name)
                    return None
            except Exception as exc:  # ok-script 运行时无 feature_set 时可能抛任意异常
                missing.add(name)
                self.log_info("剧情推进：模板特征 %s 不可用（%s），改用 OCR/启发式" % (name, exc))
                return None
        try:
            box = self.find_one(name, threshold=threshold, frame=frame)
        except Exception as exc:  # 特征缺失/匹配器异常都退回 OCR/启发式
            missing.add(name)
            self.log_info("剧情推进：模板匹配 %s 失败（%s），改用 OCR/启发式" % (name, exc))
            return None
        return quest_rules.to_text_box(box) if box is not None else None

    # ---------------- 点击与鼠标指针唤醒/恢复 ----------------

    def _read_pointer_position(self):
        """读取鼠标屏幕坐标（测试可覆盖注入）；失败返回 None 时不做唤醒/恢复。"""

        return read_cursor_position()

    @staticmethod
    def _quest_ok_box(box):
        """规则层 TextBox → ok.Box（click 需要 ok.Box 才会按框中心点击）。"""

        if isinstance(box, Box):
            return box
        return Box(box.x, box.y, max(1.0, box.width), max(1.0, box.height),
                   confidence=float(getattr(box, "confidence", 1.0) or 1.0),
                   name=str(getattr(box, "name", "") or ""))

    def _quest_wake_click(self, box):
        """点击前相对移动真实鼠标唤醒隐藏指针，点击后按相对位移恢复原指针位置。"""

        if box is None:
            raise TaskDisabledException("缺少可点击的目标框")
        origin = self._read_pointer_position()
        wake = max(0, self._cfg_int("Wake Pointer Pixels", DEFAULT_WAKE_POINTER_PIXELS))
        if origin is not None and wake > 0:
            self.move_mouse_relative(wake, 0)
        try:
            self.click(self._quest_ok_box(box), after_sleep=0)
        finally:
            self._quest_restore_pointer(origin)

    def _quest_restore_pointer(self, origin):
        if origin is None:
            return
        current = self._read_pointer_position()
        if current is None:
            return
        dx = int(round(origin[0] - current[0]))
        dy = int(round(origin[1] - current[1]))
        if dx == 0 and dy == 0:
            return
        try:
            self.move_mouse_relative(dx, dy)
        except TaskDisabledException as exc:
            self.log_info("剧情推进：恢复鼠标指针被输入守卫拒绝（%s）" % exc)

    # ---------------- 状态/日志 ----------------

    @staticmethod
    def _quest_clear_phase(state):
        state["confirm_pending"] = False
        state["confirm_clicks"] = 0

    def _quest_result(self, state, action, performed, log=True):
        """按状态去重写日志（避免每轮轮询刷屏），返回 QuestStep。"""

        key = (action.kind, action.reason)
        if log and key != state.get("last_log"):
            state["last_log"] = key
            if action.kind == quest_rules.ACTION_WAIT_OPTIONS:
                self.log_info("剧情推进：字幕旁出现选项，保留手动选择（不点推进提示、不发空格）")
            elif action.kind in (quest_rules.ACTION_CONFIRM_BLOCKED_RISK,
                                 quest_rules.ACTION_SUMMARY_BLOCKED_RISK):
                self.log_info("剧情推进：%s（不确认）" % action.reason)
            elif action.kind in (quest_rules.ACTION_WAIT_CONFIRM, quest_rules.ACTION_WAIT,
                                 quest_rules.ACTION_IDLE):
                self.log_info("剧情推进：%s" % action.reason)
        return quest_rules.QuestStep(action, performed)


class QuestFlowTask(QuestFlowMixin, GameTaskBase, TriggerTask):
    """自动推进剧情触发任务（任务页触发区可见、默认 `_enabled=False`；离线验证，未实机取证）。"""

    module_id = "quest_flow"
    title = "自动推进剧情"
    evidence = EvidenceLevel.OFFLINE_VERIFIED
    evidence_note = "离线合成帧/假 OCR 测试通过；无实机截图夹具，未实机验证"
    live_verified = False
    TRIGGER_INTERVAL = TRIGGER_INTERVAL

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="自动推进剧情",
            description="推进对话并可选跳过剧情",
            icon="chat",
            group="日常",
        )
        self.default_config.update({
            "自动推进对话": True,
            "自动跳过剧情": False,
            "点击间隔（秒）": DEFAULT_CLICK_COOLDOWN,
        })
        self.config_description.update({
            "自动推进对话": "遇到剧情对话时自动点继续或按空格，出现选项时保留手动选择",
            "自动跳过剧情": "自动点击跳过按钮与无风险确认框（遇奖励或消费提示会停下）",
            "点击间隔（秒）": "两次自动推进或点击之间的最小间隔",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "点击间隔（秒）": {"min": 0.3, "max": 5.0, "step": 0.1},
        })
        self.trigger_interval = TRIGGER_INTERVAL
        # 2026-12-21：常驻触发任务在任务页触发区显示（默认 _enabled=False，未实机验证；
        # 需使用者手动开启后才会轮询画面）
        self.visible = True

    def disable(self):
        self.reset_quest_state()
        super().disable()

    def run(self):
        step = self.quest_step()
        return step.performed
