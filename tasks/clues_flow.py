"""自动收集线索触发流程（CluesFlowMixin / CluesFlowTask）。

行为与边界（参考 ok-spa「自动收集线索」任务文档；本仓库无实机截图夹具，仅离线合成帧/假 OCR
测试，**未实机验证**）：
- 识别线索收集界面：16:9 下只 OCR 右上角标题小区域（减少每轮扫描开销）与右下角控件区域；
  标题暂识别不到时由右下角「寻找线索」提示兜底；非 16:9 保留全帧 OCR 找标题；
- 模板特征 `Clue Icon Features`（默认 clue_icon_1/2/3、clue_core，当前模板缺失自动跳过）
  与颜色/形状启发式（默认开，离线合成帧验证）合并去重后逐个点击可见线索；
- 无线索时：若右下角出现已核对 OCR 文字的「结束观察」→ 点击（双按钮取右侧，不点继续观察）；
  否则若仍在找线索界面 → 按住 `Scan Key`（默认 S）0.8 秒移动镜头、松开等 0.2 秒再识别；
- 页面不明/离开展示界面/窗口失焦/会话超时/达到最大搜索次数时停止发输入；
- 点击「结束观察」后若按钮 5 秒内未消失，等待 `End Retry Wait (s)` 后再重试；
- 任务页触发区可见（`visible=True`），但默认未启用（TriggerTask `_enabled=False`），未实机验证。
"""

import time

import cv2

from ok import Box, TaskDisabledException, TriggerTask

from tasks import clues_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase
from tasks.task_ui import apply_task_ui
from tasks.ui_config import cfg_float, cfg_str

TRIGGER_INTERVAL = 0.5
DEFAULT_MATCH_THRESHOLD = 0.8
DEFAULT_CLUE_CLICK_INTERVAL = 1.0
DEFAULT_CLICK_COOLDOWN = 1.0
DEFAULT_SCAN_KEY = "s"
DEFAULT_SCAN_HOLD_SEC = 0.8
DEFAULT_SCAN_SETTLE_SEC = 0.2
DEFAULT_MAX_SCAN_MOVES = 40
DEFAULT_SESSION_TIMEOUT = 300.0
DEFAULT_END_RETRY_WAIT = 5.0
DEFAULT_HEURISTIC_MAX_TARGETS = 8
ASPECT_RATIO_16_9 = 16.0 / 9.0
ASPECT_TOLERANCE = 0.04
REGION_OCR_ZOOM = 2.0

CLUES_DEFAULT_CONFIG = {
    "Clue Icon Features": clues_rules.DEFAULT_CLUE_ICON_FEATURES,
    "Clue Match Threshold": DEFAULT_MATCH_THRESHOLD,
    "Use Clue Color Heuristic": True,
    "Clue Click Interval (s)": DEFAULT_CLUE_CLICK_INTERVAL,
    "Click Cooldown (s)": DEFAULT_CLICK_COOLDOWN,
    "Scan Key": DEFAULT_SCAN_KEY,
    "Scan Hold Seconds": DEFAULT_SCAN_HOLD_SEC,
    "Scan Settle Seconds": DEFAULT_SCAN_SETTLE_SEC,
    "Max Scan Moves": DEFAULT_MAX_SCAN_MOVES,
    "Session Timeout (s)": DEFAULT_SESSION_TIMEOUT,
    "End Retry Wait (s)": DEFAULT_END_RETRY_WAIT,
    "Heuristic Max Targets": DEFAULT_HEURISTIC_MAX_TARGETS,
    "Title Region": "0.72,0.00,1.00,0.16",
    "Control Region": "0.60,0.76,1.00,1.00",
    "Title Texts": clues_rules.DEFAULT_TITLE_TEXTS_TEXT,
    "Hint Texts": clues_rules.DEFAULT_HINT_TEXTS_TEXT,
    "End Texts": clues_rules.DEFAULT_END_TEXTS_TEXT,
    "Continue Texts": clues_rules.DEFAULT_CONTINUE_TEXTS_TEXT,
    "Risk Keywords": clues_rules.DEFAULT_RISK_KEYWORDS_TEXT,
}

CLUES_CONFIG_DESCRIPTION = {
    "Clue Icon Features": (
        "线索图标模板特征名（逗号分隔；默认 clue_icon_1,clue_icon_2,clue_icon_3,clue_core；"
        "模板缺失或留空时退回颜色/形状启发式）"),
    "Clue Match Threshold": "线索图标模板匹配阈值（默认 0.8）",
    "Use Clue Color Heuristic": "模板缺失时是否启用亮暖/高亮小图形启发式（离线验证，未实机取证）",
    "Clue Click Interval (s)": "线索到线索点击的最小间隔秒（默认 1.0；不约束最后的结束观察）",
    "Click Cooldown (s)": "所有自动点击共用的最低冷却秒（默认 1.0）",
    "Scan Key": "无线索且仍在线索界面时按住移动镜头的按键（默认 s）",
    "Scan Hold Seconds": "每次移动镜头按住 Scan Key 的秒数（默认 0.8）",
    "Scan Settle Seconds": "松开按键后等待画面稳定的秒数（默认 0.2）",
    "Max Scan Moves": "单次线索会话最多移动镜头次数（默认 40；达到后停止输入）",
    "Session Timeout (s)": "单次线索会话最长秒数（默认 300；超时停止输入，离开展示界面后重置）",
    "End Retry Wait (s)": "点击结束观察后按钮仍在时的重试等待秒数（默认 5）",
    "Heuristic Max Targets": "启发式/模板合并后每帧最多点击的线索目标数（默认 8）",
    "Title Region": "16:9 右上角标题检测区域 x1,y1,x2,y2（默认 0.72,0.00,1.00,0.16，未实机取证）",
    "Control Region": "右下角寻找线索提示/结束观察按钮区域（默认 0.60,0.76,1.00,1.00，未实机取证）",
    "Title Texts": "界面标题文案（逗号分隔；默认 线索,线索收集）",
    "Hint Texts": "寻找线索提示文案（逗号分隔；默认 寻找线索）",
    "End Texts": "结束观察按钮文案（逗号分隔；默认 结束观察；点击前必须由 OCR 文本核对）",
    "Continue Texts": "继续观察按钮文案（逗号分隔；默认 继续观察；双按钮时不点左侧）",
    "Risk Keywords": "风险文案（逗号分隔；结束观察按钮文案同时含风险词时不点）",
}


class CluesFlowMixin:
    """自动收集线索子流程：宿主类需提供 GameTaskBase 的取帧/OCR/输入/配置/日志工具。

    公开入口：`clues_step(now=None)` 执行一次观察-决策-动作并返回 `CluesStep`；
    `reset_clues_state()` 清空会话状态（离开展示界面时自动重置）。
    """

    def _clues_state(self):
        state = getattr(self, "_clues_state_obj", None)
        if state is None:
            state = {
                "session_started_at": None,
                "last_clue_click_at": None,
                "last_any_click_at": None,
                "scan_moves": 0,
                "end_clicked_at": None,
                "last_clicked_target": None,
                "last_log": None,
                "missing_features": set(),
            }
            self._clues_state_obj = state
        return state

    def reset_clues_state(self):
        self._clues_state_obj = None

    def _clues_reset_session(self, state):
        """离开线索界面/超时重置：保留全局点击时间戳仅用于冷却，清空会话计数。"""

        state["session_started_at"] = None
        state["last_clue_click_at"] = None
        state["scan_moves"] = 0
        state["end_clicked_at"] = None
        state["last_clicked_target"] = None

    # ---------------- 主循环单步 ----------------

    def clues_step(self, now=None):
        """执行一次线索界面观察与动作；返回 CluesStep（失焦/守卫拒绝本轮放弃）。"""

        now = time.time() if now is None else float(now)
        state = self._clues_state()
        if not self._is_window_foreground():
            return self._clues_result(state, clues_rules.CluesAction(
                clues_rules.ACTION_IDLE, reason="游戏窗口不在前台，放弃本轮"), False)
        frame = self.frame
        size = clues_rules.frame_size(frame)
        if frame is None or size is None:
            return self._clues_result(state, clues_rules.CluesAction(
                clues_rules.ACTION_IDLE, reason="取不到有效画面帧"), False)

        width, height = size
        is_16_9 = abs(width / float(height) - ASPECT_RATIO_16_9) <= ASPECT_TOLERANCE
        title_region = clues_rules.parse_region(
            self.config.get("Title Region"), clues_rules.DEFAULT_TITLE_REGION)
        control_region = clues_rules.parse_region(
            self.config.get("Control Region"), clues_rules.DEFAULT_CONTROL_REGION)
        if is_16_9:
            # 16:9：只扫右上角标题与右下角控件两个小区域，普通画面不再全帧 OCR
            title_boxes = self._clues_ocr_region(frame, title_region)
            control_boxes = self._clues_ocr_region(frame, control_region)
        else:
            # 16:10 等旧画面比例：保留全帧 OCR 兼容
            full_boxes = [clues_rules.to_text_box(box) for box in (self.ocr(frame=frame, log=False) or [])]
            title_boxes = full_boxes
            control_boxes = full_boxes

        targets = self._clues_detect_targets(frame, size, title_region, control_region)
        scene = clues_rules.classify_clue_scene(
            title_boxes, control_boxes, size,
            title_texts=clues_rules.split_keywords(
                self.config.get("Title Texts"), clues_rules.DEFAULT_TITLE_TEXTS),
            hint_texts=clues_rules.split_keywords(
                self.config.get("Hint Texts"), clues_rules.DEFAULT_HINT_TEXTS),
            end_texts=clues_rules.split_keywords(
                self.config.get("End Texts"), clues_rules.DEFAULT_END_TEXTS),
            continue_texts=clues_rules.split_keywords(
                self.config.get("Continue Texts"), clues_rules.DEFAULT_CONTINUE_TEXTS),
            risk_keywords=clues_rules.split_keywords(
                self.config.get("Risk Keywords"), clues_rules.DEFAULT_RISK_KEYWORDS),
            title_region=title_region, control_region=control_region,
            clue_targets=targets, restrict_title_region=is_16_9,
        )
        if not scene.page_confirmed:
            if state["session_started_at"] is not None:
                self.log_info("线索收集：离开线索界面或页面无法确认，停止输入并重置会话")
                self._clues_reset_session(state)
            return self._clues_result(state, clues_rules.CluesAction(
                clues_rules.ACTION_IDLE, reason="不在线索收集界面/页面不明"), False)
        if state["session_started_at"] is None:
            state["session_started_at"] = now
            self.log_info("线索收集：确认在线索收集界面，开始会话（标题=%s 提示=%s 线索=%d）" % (
                bool(scene.title_boxes), bool(scene.hint_boxes), len(scene.clue_targets)))

        action = clues_rules.decide_clues_action(
            scene, now=now,
            last_clue_click_at=state["last_clue_click_at"],
            last_any_click_at=state["last_any_click_at"],
            clue_click_interval=max(0.0, cfg_float(
                self.config, "线索点击间隔（秒）", "Clue Click Interval (s)", DEFAULT_CLUE_CLICK_INTERVAL)),
            click_cooldown=max(0.0, self._cfg_float("Click Cooldown (s)", DEFAULT_CLICK_COOLDOWN)),
            scan_moves=int(state["scan_moves"]),
            max_scan_moves=self._cfg_int("Max Scan Moves", DEFAULT_MAX_SCAN_MOVES),
            session_started_at=state["session_started_at"],
            session_timeout=max(0.0, cfg_float(
                self.config, "单次会话超时（秒）", "Session Timeout (s)", DEFAULT_SESSION_TIMEOUT)),
            end_clicked_at=state["end_clicked_at"],
            end_retry_interval=max(0.0, self._cfg_float("End Retry Wait (s)", DEFAULT_END_RETRY_WAIT)),
            last_clicked_target=state["last_clicked_target"],
        )
        if action.kind in (clues_rules.ACTION_STOP_TIMEOUT, clues_rules.ACTION_STOP_MAX_SCAN):
            return self._clues_result(state, action, False)
        if not action.is_input:
            return self._clues_result(state, action, False)

        performed = self._clues_perform(action, scene, state)
        if not performed:
            return self._clues_result(state, action, False)
        if action.kind == clues_rules.ACTION_CLICK_CLUE:
            state["last_clue_click_at"] = now
            state["last_any_click_at"] = now
            state["last_clicked_target"] = action.box
        elif action.kind == clues_rules.ACTION_END_OBSERVATION:
            state["last_any_click_at"] = now
            state["end_clicked_at"] = now
        state["last_log"] = None
        return clues_rules.CluesStep(action, True)

    def _clues_perform(self, action, scene, state):
        """执行点击线索/结束观察/按住 S 搜索；守卫拒绝或任务停止时放弃本轮。"""

        kind = action.kind
        try:
            if kind in (clues_rules.ACTION_CLICK_CLUE, clues_rules.ACTION_END_OBSERVATION):
                box = self._clues_ok_box(action.box)
                self.click(box, after_sleep=0)
                if kind == clues_rules.ACTION_CLICK_CLUE:
                    self.log_info("线索收集：点击线索 @(%d,%d)，当前可见 %d 个" % (
                        round(box.x + box.width / 2.0), round(box.y + box.height / 2.0),
                        len(scene.clue_targets)))
                else:
                    self.log_info("线索收集：无可见线索且已核对按钮文字「结束观察」，点击 @(%d,%d)" % (
                        round(box.x + box.width / 2.0), round(box.y + box.height / 2.0)))
                return True
            if kind == clues_rules.ACTION_SCAN_MOVE:
                if not self._is_window_foreground():
                    self.log_info("线索收集：移动镜头前窗口失去前台，放弃本轮")
                    return False
                key = (cfg_str(self.config, "转镜头按键", "Scan Key", DEFAULT_SCAN_KEY) or DEFAULT_SCAN_KEY).lower()
                hold = max(0.0, self._cfg_float("Scan Hold Seconds", DEFAULT_SCAN_HOLD_SEC))
                settle = max(0.0, self._cfg_float("Scan Settle Seconds", DEFAULT_SCAN_SETTLE_SEC))
                self.send_key_down(key)
                try:
                    self._safe_sleep(hold)
                finally:
                    self.send_key_up(key)
                self._safe_sleep(settle)
                state["scan_moves"] = int(state["scan_moves"]) + 1
                self.log_info("线索收集：无可见线索，按住 %s %.1f 秒移动镜头搜索（第 %d 次）" % (
                    key, hold, int(state["scan_moves"])))
                return True
        except TaskDisabledException as exc:
            self.log_info("线索收集：输入被守卫拒绝或任务已停止，放弃本轮（%s）" % exc)
            return False
        except (AttributeError, TypeError, ValueError) as exc:
            # 目标框/配置异常：记录并停止本轮，不猜坐标补点
            self.log_info("线索收集：动作参数无效，放弃本轮（%s）" % exc)
            return False
        return False

    # ---------------- 读屏 ----------------

    def _clues_ocr_region(self, frame, region, zoom=REGION_OCR_ZOOM):
        """只 OCR 归一化区域内的小图（放大 zoom 倍），并把框映射回整帧坐标。"""

        size = clues_rules.frame_size(frame)
        if size is None or region is None:
            return []
        width, height = size
        x1, y1, x2, y2 = clues_rules.region_pixels(region, width, height)
        left, top = max(0, int(round(x1))), max(0, int(round(y1)))
        right, bottom = min(width, int(round(x2))), min(height, int(round(y2)))
        if right - left < 2 or bottom - top < 2:
            return []
        part = frame[top:bottom, left:right].copy()
        factor = float(zoom) if zoom and zoom > 0 else 1.0
        if factor != 1.0:
            part = cv2.resize(part, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        boxes = self.ocr(frame=part, log=False) or []
        mapped = []
        for box in boxes:
            mapped.append(clues_rules.TextBox(
                left + float(box.x) / factor,
                top + float(box.y) / factor,
                max(1.0, float(box.width) / factor),
                max(1.0, float(box.height) / factor),
                str(getattr(box, "name", "") or ""),
                float(getattr(box, "confidence", 1.0) or 0.0),
            ))
        return mapped

    def _clues_icon_features(self):
        """线索模板特征名列表；显式留空表示不用模板（仅启发式）。"""

        if "Clue Icon Features" not in self.config:
            raw = clues_rules.DEFAULT_CLUE_ICON_FEATURES
        else:
            raw = self.config.get("Clue Icon Features")
        if raw is None:
            return []
        if isinstance(raw, (list, tuple)):
            return [str(item).strip() for item in raw if str(item or "").strip()]
        return [part.strip() for part in str(raw).replace("，", ",").split(",") if part.strip()]

    def _clues_detect_targets(self, frame, size, title_region, control_region):
        max_targets = max(1, self._cfg_int("Heuristic Max Targets", DEFAULT_HEURISTIC_MAX_TARGETS))
        threshold = self._cfg_float("Clue Match Threshold", DEFAULT_MATCH_THRESHOLD)
        template_boxes = []
        for name in self._clues_icon_features():
            template_boxes.extend(self._clues_find_features(name, frame, threshold, max_targets))
        heuristic_boxes = []
        if self._cfg_bool("Use Clue Color Heuristic", True):
            heuristic_boxes = clues_rules.find_clue_color_targets(
                frame, ignore_regions=(title_region, control_region), max_targets=max_targets)
        return clues_rules.merge_clue_targets(
            template_boxes, heuristic_boxes, size, max_targets=max_targets)

    def _clues_find_features(self, name, frame, threshold, limit):
        """模板特征匹配（可选）：特征不存在/报错只记一次日志并返回 []。"""

        name = str(name or "").strip()
        if not name:
            return []
        state = self._clues_state()
        missing = state["missing_features"]
        if name in missing:
            return []
        exists = getattr(self, "feature_exists", None)
        if callable(exists):
            try:
                if not exists(name):
                    missing.add(name)
                    return []
            except Exception as exc:  # ok-script 运行时无 feature_set 时可能抛任意异常
                missing.add(name)
                self.log_info("线索收集：模板特征 %s 不可用（%s），改用颜色/形状启发式" % (name, exc))
                return []
        try:
            found = self.find_feature(name, threshold=threshold, frame=frame, limit=limit,
                                      robust_fallback=False)
        except Exception as exc:  # 特征缺失/匹配器异常都退回启发式
            missing.add(name)
            self.log_info("线索收集：模板匹配 %s 失败（%s），改用启发式" % (name, exc))
            return []
        if found is None:
            return []
        if not isinstance(found, (list, tuple)):
            found = [found]
        return [clues_rules.to_text_box(box) for box in found if box is not None][:limit]

    @staticmethod
    def _clues_ok_box(box):
        """规则层 TextBox → ok.Box（click 需要 ok.Box 才会按框点击）。"""

        return Box(box.x, box.y, max(1.0, box.width), max(1.0, box.height),
                   confidence=float(getattr(box, "confidence", 1.0) or 1.0),
                   name=str(getattr(box, "name", "") or ""))

    # ---------------- 状态/日志 ----------------

    def _clues_result(self, state, action, performed, log=True):
        key = (action.kind, action.reason)
        if log and key != state.get("last_log"):
            state["last_log"] = key
            if action.kind in (clues_rules.ACTION_IDLE, clues_rules.ACTION_WAIT,
                               clues_rules.ACTION_STOP_TIMEOUT,
                               clues_rules.ACTION_STOP_MAX_SCAN):
                self.log_info("线索收集：%s" % action.reason)
        return clues_rules.CluesStep(action, performed)


class CluesFlowTask(CluesFlowMixin, GameTaskBase, TriggerTask):
    """自动收集线索触发任务（任务页触发区可见、默认 `_enabled=False`；离线验证，未实机取证）。"""

    module_id = "clues_flow"
    title = "自动收集线索"
    evidence = EvidenceLevel.OFFLINE_VERIFIED
    evidence_note = "离线合成帧/假 OCR 测试通过；无线索界面实机截图夹具，未实机验证"
    live_verified = False
    TRIGGER_INTERVAL = TRIGGER_INTERVAL

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="自动收集线索",
            description="线索界面逐个点击并结束观察",
            icon="search",
            group="日常",
        )
        self.default_config.update({
            "线索点击间隔（秒）": DEFAULT_CLUE_CLICK_INTERVAL,
            "转镜头按键": DEFAULT_SCAN_KEY,
            "单次会话超时（秒）": int(DEFAULT_SESSION_TIMEOUT),
        })
        self.config_description.update({
            "线索点击间隔（秒）": "依次点击可见线索之间的最小间隔",
            "转镜头按键": "画面无线索时按住移动镜头的按键（默认 s）",
            "单次会话超时（秒）": "单次线索收集的最长等待时间",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "线索点击间隔（秒）": {"min": 0.3, "max": 5.0, "step": 0.1},
            "单次会话超时（秒）": {"min": 30, "max": 900, "step": 30},
        })
        self.trigger_interval = TRIGGER_INTERVAL
        # 2026-12-21：常驻触发任务在任务页触发区显示（默认 _enabled=False，未实机验证；
        # 需使用者手动开启后才会轮询画面）
        self.visible = True

    def disable(self):
        self.reset_clues_state()
        super().disable()

    def run(self):
        step = self.clues_step()
        return step.performed
