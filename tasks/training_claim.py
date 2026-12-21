"""实战锻炼（历练）通关后的领奖闭环：回沙漏 → F「领取奖励」→ 选 x1/x2 → 核验 → 退出历练。

实机取证（2026-12-20 使用者 4 张 1919x1079 截图；脱敏夹具与模板见 ok_templates/、assets/templates/）：
- training_claim_world.png：通关回到主世界，远处沙漏上方是「历练」书页徽记 + 距离「6m」；
- training_claim_prompt.png：走近到 3m 出现「F 领取奖励」交互提示；
- training_claim_dialog.png：「领取奖励」弹窗——可消耗精力领取对应奖励，请确认是否领取；
  x1「消耗 x30 获取奖励」（蓝底选中，默认）/ x2「消耗 x60 获取2倍奖励」；
  底部「放弃奖励」/「领取奖励」；右上角精力 120/240；
- training_claim_success.png：「历练成功」结算页——「获得」奖励、「消耗：30」、
  「退出历练」/「再来一次」。

流程（`_claim_training_reward(run_index)`）：
1. 通关回主世界后，先看当前视角有没有「F 领取奖励」提示；没看到就在原地按
   `Claim Scan Turn Pixels` 一小步一小步转镜头（最多 `Claim Scan Max Turns` 步），寻找沙漏的
   `training_claim_marker` 书页徽记或中央区域的「Nm」距离文字（使用者提示「可能需要转一圈寻找」）；
   镜头转开时只看到 6m/3m 距离文字，看到徽记后先把徽记转到画面中间再靠近；
2. 看到标记后按 W 小步靠近（`Approach Step Seconds`/`Max Approach Steps`，与开副本同一套步长），
   出现「F 领取奖励」提示为止；若只识别到「F 开启历练」= 本轮未通关，直接失败取证；
   转满一圈/超时仍找不到提示也失败取证，不发送任何领奖输入；
3. 按 F 打开弹窗后，OCR 必须同时确认「可消耗精力」「请确认是否领取」「放弃奖励」
   与底部「领取奖励」按钮、两档选项与右上角精力「当前/上限」，缺一项就重试到超时后失败；
4. 按 `Claim Reward Multiplier`（默认 1=消耗 30；2=消耗 60 双倍）选目标档位，并用
   `tasks.training_rules.option_highlight_scores` 的蓝底占比判定当前选中态：选错就点目标档位后
   复核；判不出选中态或复核失败直接失败，绝不在未确认档位时点「领取奖励」；
5. 点「领取奖励」前写 ActionJournal（module_id=stamina, action_id=claim_training_reward），
   点后等「历练成功」结算页并核对「消耗：N」等于所选档位消耗、领奖前精力足够；通过才 confirm，
   否则 mark_uncertain + 截图/OCR 如实失败，不重复点击；
6. 点「退出历练」回主世界（**不点「再来一次」**：其消耗/语义未取证；多轮由一条龙循环走原
   传送链路）。

只读进度：副本内 `_update_dungeon_progress()` 解析「击败所有敌人：N/10」与顶部倒计时，
写日志并进入失败取证说明本轮打没打通，不参与任何放宽判定。宿主类需提供 GameTaskBase 的
公共工具（`_foreground_frame/frame/ocr/click/send_key/_step_key/_fail_with_evidence/` 账本等），
OneDragonTask 满足（`_step_key` 来自 StaminaFlowMixin）。
"""

import re
import time

from tasks import training_dungeons, training_plan, training_rules
from tasks.stamina import APPROACH_STEP_SEC, APPROACH_STEPS, OPEN_PROMPT_TEXT

# 交互提示 / 弹窗 / 结算页 OCR 文案（实机 2026-12-20 截图）
CLAIM_PROMPT_TEXT = "领取奖励"
CLAIM_DIALOG_HINT_TEXTS = ("可消耗精力", "请确认是否领取")
CLAIM_GIVEUP_TEXT = "放弃奖励"
TRAINING_SUCCESS_TEXT = "历练成功"
EXIT_TRAINING_TEXT = "退出历练"
REPEAT_TRAINING_TEXT = "再来一次"
# 沙漏上方的「历练」书页徽记模板（源图 ok_templates/training_claim_world.png）
CLAIM_MARKER_FEATURE = "training_claim_marker"
CLAIM_MARKER_THRESHOLD = 0.70
# 距离文字「6m」「3m」：只在镜头朝向沙漏且未近到出提示时出现，用来兜底定位
DISTANCE_PATTERN = re.compile(r"^\s*\d{1,2}\s*[mM]\s*$")
DEFAULT_CLAIM_MULTIPLIER = 1
DEFAULT_CLAIM_LOCATE_TIMEOUT = 45
DEFAULT_CLAIM_SCAN_TURN_PIXELS = 260
DEFAULT_CLAIM_SCAN_MAX_TURNS = 36
DEFAULT_CLAIM_TURN_SETTLE_SEC = 0.25
DEFAULT_CLAIM_EXIT_TIMEOUT = 30
CLAIM_POLL_SEC = 0.8

TRAINING_CLAIM_DEFAULT_CONFIG = {
    "Claim Reward Multiplier": 1,
    "Claim Locate Timeout": DEFAULT_CLAIM_LOCATE_TIMEOUT,
    "Claim Scan Turn Pixels": DEFAULT_CLAIM_SCAN_TURN_PIXELS,
    "Claim Scan Max Turns": DEFAULT_CLAIM_SCAN_MAX_TURNS,
    "Claim Turn Settle Seconds": DEFAULT_CLAIM_TURN_SETTLE_SEC,
    "Claim Exit Timeout": DEFAULT_CLAIM_EXIT_TIMEOUT,
    # 历练增强（预算/倍率/预留/续战/页面文案）：默认值保持旧行为。
    "Training Stamina Tolerance": 0,
    "Training Repeat In Place": False,
    "Claim Prompt Text": CLAIM_PROMPT_TEXT,
    "Claim Dialog Hint Texts": ",".join(CLAIM_DIALOG_HINT_TEXTS),
    "Claim Giveup Text": CLAIM_GIVEUP_TEXT,
    "Training Success Text": TRAINING_SUCCESS_TEXT,
    "Exit Training Text": EXIT_TRAINING_TEXT,
    "Repeat Training Text": REPEAT_TRAINING_TEXT,
}

TRAINING_CLAIM_CONFIG_DESCRIPTION = {
    "Claim Reward Multiplier": (
        "通关后回沙漏「领取奖励」选哪档精力：1=消耗 x30 领奖励（默认，实机弹窗默认选中）；"
        "2=消耗 x60 领 2 倍奖励。选错档位会先点目标档位并复核选中态，判不出选中态/复核失败"
        "直接失败取证，不在未确认档位时点「领取奖励」"),
    "Claim Locate Timeout": "回到主世界后寻找沙漏「领取奖励」提示的总超时秒数（默认 45）",
    "Claim Scan Turn Pixels": (
        "寻找沙漏时每次相对移动鼠标的像素数（默认 260；实机镜头灵敏度需按这个键校准，"
        "走 SendInput 相对位移并经过输入守卫）"),
    "Claim Scan Max Turns": "寻找沙漏时最多转向/对准多少步（默认 36，覆盖一整圈；含对准步数）",
    "Claim Turn Settle Seconds": "每次转镜头后的等待秒数（默认 0.25）",
    "Claim Exit Timeout": "点击「退出历练」后等待确认回到主世界的秒数（默认 30）",
    "Training Stamina Tolerance": (
        "领奖前后用场景精力核对时的容差（默认 0=严格相等；参考实现因精力自然恢复放行 +3，"
        "本工程未实机验证恢复速度，默认不放宽）"),
    "Training Repeat In Place": (
        "领奖成功后是否点「再来一次」直接续战（默认 False=沿用旧链路：点「退出历练」回主世界再走"
        "传送链路；PLANNED：再来一次的消耗/语义未在本工程实机取证）"),
    "Claim Prompt Text": "主世界沙漏交互提示/领奖弹窗确认按钮文案（默认「领取奖励」）",
    "Claim Dialog Hint Texts": "领奖弹窗提示片段（逗号分隔，默认「可消耗精力,请确认是否领取」）",
    "Claim Giveup Text": "领奖弹窗放弃按钮文案（默认「放弃奖励」，只读确认存在、绝不点击）",
    "Training Success Text": "领奖成功结算页标题文案（默认「历练成功」）",
    "Exit Training Text": "结算页退出按钮文案（默认「退出历练」）",
    "Repeat Training Text": "结算页再来一次按钮文案（默认「再来一次」）",
}


class TrainingClaimFlowMixin:
    """历练领奖子流程：找沙漏「领取奖励」提示 → F → 选档 → 核验 → 退出历练。"""

    # ---------------- 小工具 ----------------

    @staticmethod
    def _box_text(box):
        return str(getattr(box, "name", box) or "").strip()

    @staticmethod
    def _box_center(box):
        return box.x + box.width / 2.0, box.y + box.height / 2.0

    def _frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _claim_config_text(self, key, default):
        value = (getattr(self, "config", None) or {}).get(key)
        if value is None or not str(value).strip():
            return default
        return str(value).strip()

    def _claim_prompt_text(self):
        return self._claim_config_text("Claim Prompt Text", CLAIM_PROMPT_TEXT)

    def _claim_dialog_hints(self):
        raw = self._claim_config_text(
            "Claim Dialog Hint Texts", ",".join(CLAIM_DIALOG_HINT_TEXTS))
        return tuple(part.strip() for part in raw.replace("，", ",").split(",") if part.strip())

    def _claim_giveup_text(self):
        return self._claim_config_text("Claim Giveup Text", CLAIM_GIVEUP_TEXT)

    def _training_success_text(self):
        return self._claim_config_text("Training Success Text", TRAINING_SUCCESS_TEXT)

    def _exit_training_text(self):
        return self._claim_config_text("Exit Training Text", EXIT_TRAINING_TEXT)

    def _repeat_training_text(self):
        return self._claim_config_text("Repeat Training Text", REPEAT_TRAINING_TEXT)

    def _training_repeat_in_place(self):
        return self._cfg_bool("Training Repeat In Place", False)

    def _training_multiplier_mode(self):
        """倍率模式：Training Multiplier 优先；兼容旧键 Claim Reward Multiplier=2。"""
        config = getattr(self, "config", None) or {}
        raw = config.get("Training Multiplier")
        old_value = self._cfg_int("Claim Reward Multiplier", DEFAULT_CLAIM_MULTIPLIER)
        legacy = "double" if old_value == 2 else "single"
        if raw is None or not str(raw).strip():
            return legacy
        mode, error = training_plan.normalize_multiplier(raw)
        if error:
            self.log_info(
                "Training Multiplier=%r 非法（%s），按旧键 Claim Reward Multiplier=%d 处理"
                % (raw, error, old_value))
            return legacy
        if mode == "single" and old_value == 2:
            self.log_info("兼容旧配置 Claim Reward Multiplier=2：Training Multiplier 为默认 single 时按 double 处理")
            return "double"
        return mode

    def _claim_multiplier(self):
        """旧接口：把倍率模式映射成 1/2（auto 在弹窗处按场景余额决定，这里返回 1）。"""
        mode = self._training_multiplier_mode()
        return 2 if mode == "double" else 1

    def _training_claim_settings(self):
        config = getattr(self, "config", None) or {}
        category = training_plan.config_category(config)
        dungeon = training_plan.config_dungeon(config)
        budget = max(0, self._cfg_int("Training Stamina Budget", 0))
        return {
            "category": category,
            "dungeon": dungeon,
            "unit": training_dungeons.training_cost(category, dungeon),
            "weekly": training_dungeons.is_weekly(category),
            "mode": self._training_multiplier_mode(),
            "reserve": max(0, self._cfg_int("Training Reserve Stamina", 0)),
            # 旧链路（未由增强流程注入计划）下预算 0 视为不设上限，保持旧多轮行为。
            "budget_cap": budget if budget > 0 else None,
            "tolerance": max(0, self._cfg_int("Training Stamina Tolerance", 0)),
            "max_rounds": None,
        }

    def _init_training_ledger(self, stamina=None):
        """初始化本轮领奖账本（已存在则沿用，供增强流程注入计划）。"""
        ledger = getattr(self, "_training_ledger", None)
        if ledger is not None:
            return ledger
        settings = self._training_claim_settings()
        ledger = dict(settings)
        ledger.update({
            "spent": 0,
            "rounds_claimed": 0,
            "expected_stamina": None,
            "weekly_quota": getattr(self, "_training_weekly_quota", None),
            "weekly_trial": bool(getattr(self, "_training_weekly_trial", False)),
        })
        self._training_ledger = ledger
        return ledger

    def _reset_training_ledger(self):
        self._training_ledger = None

    def _interaction_prompt(self, boxes, text):
        """从 OCR 框里找「F + 文案」交互提示（实机：F 键帽在左、文案在右，画面中下部）。"""
        size = self._frame_size()
        if not boxes or size is None:
            return None
        width, height = size
        pattern = self._text_pattern(text)
        candidates = []
        for box in boxes:
            name = self._box_text(box)
            cx, cy = self._box_center(box)
            if pattern.match(name):
                if cy >= 0.35 * height and cx >= 0.40 * width:
                    candidates.append(box)
            elif self._text_pattern("F" + text).match(name) and cy >= 0.35 * height:
                # OCR 偶尔把键帽和文案合并成一个框（如「F领取奖励」）
                return box
        if not candidates:
            return None
        key_pattern = self._text_pattern("F")
        keycaps = [box for box in boxes if key_pattern.match(self._box_text(box))]
        for box in candidates:
            _, cy = self._box_center(box)
            for key in keycaps:
                _, key_cy = self._box_center(key)
                gap = box.x - (key.x + key.width)
                if abs(key_cy - cy) <= 0.05 * height and 0 < gap <= 0.15 * width:
                    return box
        return None

    def _find_claim_marker(self, frame, boxes=None):
        """找沙漏上方的「历练」徽记（模板全帧搜索）或中央区域「Nm」距离文字。"""
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        try:
            matches = self.find_feature(
                CLAIM_MARKER_FEATURE, x=0, y=0, to_x=1, to_y=1,
                threshold=CLAIM_MARKER_THRESHOLD, frame=frame, limit=8,
                robust_fallback=False)
        except Exception as exc:
            self.log_info(f"查找沙漏标记模板失败（改用距离文字）: {exc}")
            matches = []
        if matches:
            return max(matches, key=lambda box: getattr(box, "confidence", 0.0))
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        for box in boxes or []:
            if not DISTANCE_PATTERN.match(self._box_text(box)):
                continue
            cx, cy = self._box_center(box)
            if 0.25 * width <= cx <= 0.75 * width and 0.10 * height <= cy <= 0.65 * height:
                return box
        return None

    def _read_claim_world_state(self):
        """取一帧，返回 (state, box)：claim_prompt / open_prompt / marker / none。"""
        self._foreground_frame()
        boxes = self.ocr(log=False) or []
        prompt = self._interaction_prompt(boxes, self._claim_prompt_text())
        if prompt is not None:
            return "claim_prompt", prompt
        open_prompt = self._interaction_prompt(boxes, OPEN_PROMPT_TEXT)
        if open_prompt is not None:
            return "open_prompt", open_prompt
        marker = self._find_claim_marker(self.frame, boxes)
        if marker is not None:
            return "marker", marker
        return "none", None

    # ---------------- 副本内只读进度 ----------------

    def _reset_dungeon_progress(self):
        self._dungeon_progress = {
            "kills": None, "total": None, "max_kills": 0, "countdown": None,
        }

    def _update_dungeon_progress(self):
        """只读解析副本内「击败所有敌人：N/10」和顶部倒计时；写日志/供失败取证。"""
        progress = getattr(self, "_dungeon_progress", None)
        if progress is None:
            self._reset_dungeon_progress()
            progress = self._dungeon_progress
        try:
            boxes = self.ocr(log=False) or []
        except Exception as exc:
            self.log_info(f"读取副本进度失败（忽略）: {exc}")
            return progress
        texts = [self._box_text(box) for box in boxes]
        parsed = training_rules.parse_progress(texts)
        countdown = training_rules.parse_countdown(texts)
        if parsed:
            changed = (progress.get("kills") != parsed["kills"]
                       or progress.get("total") != parsed["total"])
            progress["kills"] = parsed["kills"]
            progress["total"] = parsed["total"]
            progress["max_kills"] = max(int(progress.get("max_kills") or 0), parsed["kills"])
            if changed:
                self.log_info(
                    f"副本进度：击败所有敌人 {parsed['kills']}/{parsed['total']}"
                    + (f"，倒计时 {countdown // 60:02d}:{countdown % 60:02d}" if countdown is not None else ""))
        if countdown is not None:
            progress["countdown"] = countdown
        return progress

    def _dungeon_progress_text(self):
        progress = getattr(self, "_dungeon_progress", None) or {}
        parts = []
        if progress.get("kills") is not None:
            parts.append(
                f"击败所有敌人 {progress.get('max_kills', progress['kills'])}/{progress['total']}")
        if progress.get("countdown") is not None:
            seconds = int(progress["countdown"])
            parts.append(f"倒计时 {seconds // 60:02d}:{seconds % 60:02d}")
        return "，".join(parts) if parts else "未读到副本进度"

    # ---------------- 找沙漏 / 转镜头 ----------------

    def _turn_camera_step(self, dx):
        settle = self._cfg_float("Claim Turn Settle Seconds", DEFAULT_CLAIM_TURN_SETTLE_SEC)
        self._ensure_foreground()
        sent = self.move_mouse_relative(int(dx), 0)
        if not sent:
            self._fail_with_evidence(
                f"发送相对鼠标移动失败，无法转动镜头寻找「{CLAIM_PROMPT_TEXT}」提示",
                "training_claim_turn_failed")
        self._safe_sleep(settle)

    def _locate_claim_prompt(self, run_index):
        """回到主世界后找到「F 领取奖励」提示框；必要时转镜头/靠近，失败如实取证。"""
        timeout = max(1.0, self._cfg_float("Claim Locate Timeout", DEFAULT_CLAIM_LOCATE_TIMEOUT))
        deadline = time.time() + timeout
        turn_px = max(20, self._cfg_int("Claim Scan Turn Pixels", DEFAULT_CLAIM_SCAN_TURN_PIXELS))
        max_turns = max(1, self._cfg_int("Claim Scan Max Turns", DEFAULT_CLAIM_SCAN_MAX_TURNS))
        step_sec = self._cfg_float("Approach Step Seconds", APPROACH_STEP_SEC)
        max_steps = max(1, self._cfg_int("Max Approach Steps", APPROACH_STEPS))
        turns = 0
        walk_phase = None
        walk_done = 0
        while time.time() < deadline:
            state, box = self._read_claim_world_state()
            if state == "claim_prompt":
                self.log_info(
                    f"识别到「{CLAIM_PROMPT_TEXT}」交互提示（转向 {turns} 步，行走 {walk_done} 步）: {box}")
                return box
            if state == "open_prompt":
                self._fail_with_evidence(
                    f"第 {run_index} 轮回到主世界后，沙漏处只识别到「{OPEN_PROMPT_TEXT}」而不是"
                    f"「{CLAIM_PROMPT_TEXT}」（副本进度：{self._dungeon_progress_text()}）；"
                    "本轮未通关/不可领奖，未发送领奖输入",
                    "training_claim_not_cleared")
            if state == "marker":
                if walk_phase is None:
                    size = self._frame_size()
                    if size is not None:
                        width, _ = size
                        marker_cx, _ = self._box_center(box)
                        error = marker_cx - width / 2.0
                        if abs(error) > 0.10 * width and turns < max_turns:
                            dx = int(max(-turn_px, min(turn_px, error * 0.35)))
                            if abs(dx) < 20:
                                dx = 20 if error > 0 else -20
                            self._turn_camera_step(dx)
                            turns += 1
                            continue
                    walk_phase = "w"
                    walk_done = 0
                if walk_phase == "w" and walk_done < max_steps:
                    self._step_key("w", step_sec)
                    walk_done += 1
                    continue
                if walk_phase == "w":
                    walk_phase = "s"
                    walk_done = 0
                    continue
                if walk_phase == "s" and walk_done < max_steps:
                    self._step_key("s", step_sec)
                    walk_done += 1
                    continue
                break
            # state == "none"：重新进入转镜头扫描
            walk_phase = None
            if turns >= max_turns:
                break
            self._turn_camera_step(turn_px)
            turns += 1
        self._fail_with_evidence(
            f"第 {run_index} 轮回到主世界后，原地转向 {turns} 步、行走 {walk_done} 步仍未识别到"
            f"「{CLAIM_PROMPT_TEXT}」交互提示（副本进度：{self._dungeon_progress_text()}）；"
            "未发送领奖输入",
            "training_claim_prompt_not_found")

    # ---------------- 弹窗解析 / 选档 ----------------

    def _parse_claim_dialog(self, boxes):
        """解析领奖弹窗；提示/按钮/选项/精力任一读不清返回 None。

        普通副本要求两档选项（x1/x2）；重案回顾周本只有单档 x1（消耗 60，PLANNED：
        参考实现 bill() 注释与单档页面），因此周本允许且只允许 1 个 x1 选项。
        """
        boxes = list(boxes or [])
        if not boxes:
            return None
        hints = self._claim_dialog_hints()
        prompt_text = self._claim_prompt_text()
        giveup_text = self._claim_giveup_text()
        weekly = training_dungeons.is_weekly(training_plan.config_category(getattr(self, "config", None)))
        texts = [self._box_text(box) for box in boxes]
        if not all(any(fragment in text for text in texts) for fragment in hints):
            return None
        giveup_pattern = self._text_pattern(giveup_text)
        giveups = [box for box in boxes if giveup_pattern.match(self._box_text(box))]
        if not giveups:
            return None
        hint_bottom = max(
            box.y + box.height for box in boxes
            if any(fragment in self._box_text(box) for fragment in hints))
        confirm_pattern = self._text_pattern(prompt_text)
        confirms = [
            box for box in boxes
            if confirm_pattern.match(self._box_text(box)) and box.y > hint_bottom
        ]
        if not confirms:
            return None
        confirm = max(confirms, key=lambda box: box.y + box.height)
        options = []
        for box in boxes:
            parsed = training_rules.parse_option(self._box_text(box))
            if parsed:
                options.append({"multiplier": parsed[0], "cost": parsed[1], "box": box})
        options.sort(key=lambda item: (item["box"].y, item["box"].x))
        if weekly:
            if len(options) != 1 or options[0]["multiplier"] != 1:
                return None
        elif len(options) < 2:
            return None
        size = self._frame_size()
        if size is None:
            return None
        width, height = size
        stamina_texts = []
        for box in boxes:
            cx, cy = self._box_center(box)
            if cx >= 0.75 * width and cy <= 0.15 * height:
                stamina_texts.append(self._box_text(box))
        stamina = training_rules.parse_stamina(stamina_texts)
        if stamina is None:
            return None
        scores = training_rules.option_highlight_scores(
            self.frame, [item["box"] for item in options])
        for item, score in zip(options, scores):
            item["highlight"] = score
        return {
            "confirm_box": confirm,
            "giveup_box": max(giveups, key=lambda box: box.y),
            "options": options,
            "stamina": stamina,
            "selected": training_rules.selected_option(scores),
        }

    def _wait_claim_dialog(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self.ocr(log=False) or []
            view = self._parse_claim_dialog(boxes)
            if view is not None:
                return view
            if time.time() >= deadline:
                return None
            self._safe_sleep(CLAIM_POLL_SEC)

    def _press_claim_prompt(self, prompt_box):
        prompt_text = self._claim_prompt_text()
        hints = self._claim_dialog_hints()
        giveup_text = self._claim_giveup_text()
        self._ensure_foreground()
        self.log_info(f"按 F 交互「{prompt_text}」: {prompt_box}")
        self.send_key("f", after_sleep=1.5)
        view = self._wait_claim_dialog()
        if view is None:
            self._fail_with_evidence(
                f"按 F 后未识别到完整「{prompt_text}」弹窗（需同时识别到"
                f"「{'」「'.join(hints)}」、领奖选项、"
                f"「{giveup_text}」与底部「{prompt_text}」、右上角精力）",
                "training_claim_dialog_failed")
        scores = [round(item["highlight"], 3) for item in view["options"]]
        self.log_info(
            f"已打开「{prompt_text}」弹窗：精力 {view['stamina'][0]}/{view['stamina'][1]}，"
            f"选项={[(o['multiplier'], o['cost']) for o in view['options']]}，"
            f"蓝底占比={scores}，当前选中下标={view['selected']}")
        return view

    def _select_claim_option(self, view, multiplier=None):
        if multiplier is None:
            multiplier = self._claim_multiplier()
        desired_index = next(
            (index for index, item in enumerate(view["options"])
             if item["multiplier"] == multiplier), None)
        if desired_index is None:
            self._fail_with_evidence(
                f"领奖弹窗未出现目标档位 x{multiplier}（现有选项: "
                f"{[(o['multiplier'], o['cost']) for o in view['options']]}），未点击领取",
                "training_claim_option_missing")
        if view["selected"] == desired_index:
            return view
        if len(view["options"]) == 1 and desired_index == 0 and multiplier == 1:
            # 周本只有单档 x1，蓝底选中态可能偏暗（参考实现 bill() 注释）；单档无需切换。
            self.log_info("领奖弹窗只有单档 x1（周本），无需切换选中态")
            return view
        if view["selected"] < 0:
            self._fail_with_evidence(
                f"无法判定领奖弹窗当前选中档位（蓝底占比="
                f"{[round(o['highlight'], 3) for o in view['options']]}），为避免误扣精力未点击领取；"
                f"目标 x{multiplier}",
                "training_claim_option_unknown")
        option = view["options"][desired_index]
        self.log_info(
            f"当前选中 x{view['options'][view['selected']]['multiplier']}，改点目标档位 "
            f"x{multiplier}（消耗 x{option['cost']}）: {option['box']}")
        self._ensure_foreground()
        self.click(option["box"], after_sleep=1.0)
        # 点选档位本身不扣精力，但改选结果必须复核；复核失败绝不再点「领取奖励」
        self._foreground_frame()
        new_view = self._parse_claim_dialog(self.ocr(log=False) or [])
        if new_view is None or new_view["selected"] != desired_index:
            selected = None if new_view is None else new_view["selected"]
            scores = None if new_view is None else [round(o["highlight"], 3) for o in new_view["options"]]
            self._fail_with_evidence(
                f"点击档位 x{multiplier} 后选中态仍未确认（蓝底占比={scores}，selected={selected}），"
                "未点击领取",
                "training_claim_option_verify_failed")
        self.log_info(f"已改选目标档位 x{multiplier}（消耗 x{option['cost']}）并复核")
        return new_view

    def _confirm_claim_dialog(self, view, ledger=None):
        """领奖前核对场景精力/预算/预留/倍率/场次；任一不满足都失败取证、不点领取。"""
        ledger = ledger or self._init_training_ledger()
        prompt_text = self._claim_prompt_text()
        success_text = self._training_success_text()
        if ledger.get("weekly_trial"):
            self._fail_with_evidence(
                "重案回顾本周奖励次数已满（无奖励试炼），不领奖",
                "training_claim_weekly_trial")
        current, maximum = view["stamina"]
        max_rounds = ledger.get("max_rounds")
        if max_rounds is not None and ledger.get("rounds_claimed", 0) >= max_rounds:
            self._fail_with_evidence(
                "已达到本轮计划场次上限（%d 场），不再领奖" % max_rounds,
                "training_claim_rounds_exhausted")
        expected = ledger.get("expected_stamina")
        if expected is not None:
            ok, reason = training_plan.verify_scene_stamina(
                expected, current, tolerance=ledger.get("tolerance", 0))
            if not ok:
                self._fail_with_evidence(
                    "领奖前精力核对失败：%s（期望 %d，弹窗读数 %d/%d）"
                    % (reason, expected, current, maximum),
                    "training_claim_stamina_mismatch")
        if ledger.get("weekly"):
            quota = ledger.get("weekly_quota")
            if quota is None:
                self._fail_with_evidence(
                    "重案回顾未读到本周剩余奖励次数，不领奖",
                    "training_claim_weekly_quota_unknown")
            if quota <= 0:
                self._fail_with_evidence(
                    "重案回顾本周奖励次数已用完，不领奖",
                    "training_claim_weekly_quota_exhausted")
        remaining_budget = None
        if ledger.get("budget_cap") is not None:
            remaining_budget = max(0, ledger["budget_cap"] - ledger.get("spent", 0))
        multiplier, planned_cost, code, reason = training_plan.choose_claim_multiplier(
            ledger["mode"], unit=ledger["unit"], stamina=current,
            remaining_budget=remaining_budget, reserve=ledger.get("reserve", 0),
            weekly=ledger.get("weekly", False))
        if multiplier == 0:
            shot = {
                "insufficient_stamina": "training_claim_insufficient_stamina",
                "reserve_protected": "training_claim_reserve_protected",
                "budget_exhausted": "training_claim_budget_stopped",
                "weekly_double_unsupported": "training_claim_weekly_double_unsupported",
            }.get(code, "training_claim_plan_stopped")
            self._fail_with_evidence(
                "领奖判定停止（%s）：%s；未点击「%s」" % (code, reason, prompt_text), shot)
        view = self._select_claim_option(view, multiplier=multiplier)
        option = next(item for item in view["options"] if item["multiplier"] == multiplier)
        cost = int(option["cost"])
        if cost != planned_cost:
            self._fail_with_evidence(
                "领奖弹窗档位 x%d 消耗 x%d 与计划消耗 x%d 不一致，未点击「%s」"
                % (multiplier, cost, planned_cost, prompt_text),
                "training_claim_option_cost_mismatch")
        current, maximum = view["stamina"]
        if current < cost:
            self._fail_with_evidence(
                f"领奖弹窗精力不足（{current}/{maximum} < 消耗 x{cost}），未点击「{prompt_text}」",
                "training_claim_insufficient_stamina")
        button = view["confirm_box"]
        self._ensure_foreground()
        self.log_info(
            f"点击「{prompt_text}」确认领奖（x{multiplier}，消耗 x{cost} 精力，"
            f"当前精力 {current}/{maximum}）: {button}")
        token = self._begin_claim(
            module_id="stamina",
            action_id="claim_training_reward",
            expected_page=prompt_text,
            target_key=f"{self._box_text(button)}@{round(button.x)},{round(button.y)}",
            expected_effect=(
                f"点击后出现「{success_text}」结算页且「消耗：{cost}」"
                f"（领奖前精力 {current}/{maximum}）"),
        )
        try:
            self.click(button, after_sleep=1.5)
        except Exception as exc:
            self._mark_claim_uncertain(token, f"点击「{prompt_text}」过程中抛出异常: {exc}")
            raise
        return token, multiplier, cost, (current, maximum)

    # ---------------- 回执核验 / 退出历练 ----------------

    def _wait_training_success(self, token, cost, stamina, run_index):
        prompt_text = self._claim_prompt_text()
        success_text = self._training_success_text()
        exit_text = self._exit_training_text()
        deadline = time.time() + max(1, self._ui_timeout())
        success = False
        result_cost = None
        while True:
            self._foreground_frame()
            texts = [self._box_text(box) for box in (self.ocr(log=False) or [])]
            if training_rules.is_training_success_page(texts, success_text, exit_text):
                success = True
                result_cost = training_rules.parse_cost(texts)
                if result_cost is not None:
                    break
            if time.time() >= deadline:
                break
            self._safe_sleep(CLAIM_POLL_SEC)
        ok, reason = training_rules.verify_claim_receipt(success, result_cost, cost, stamina)
        if not ok:
            self._mark_claim_uncertain(
                token,
                f"第 {run_index} 轮领奖回执核验失败：{reason}"
                f"（选择消耗 x{cost}，领奖前精力 {stamina[0]}/{stamina[1]}）")
            self._fail_with_evidence(
                f"第 {run_index} 轮点击「{prompt_text}」后回执未通过：{reason}；"
                "已保留待核验记录，不重复点击领取",
                "training_claim_unverified")
        evidence = (
            f"出现「{success_text}」结算页且识别到「消耗：{result_cost}」"
            f"=所选 x{cost}；领奖前精力 {stamina[0]}/{stamina[1]}")
        self._confirm_claim(token, evidence)
        self.log_info(f"第 {run_index} 轮领奖成功并核验：{evidence}")
        return result_cost

    def _exit_training_success(self, run_index):
        success_text = self._training_success_text()
        exit_text = self._exit_training_text()
        repeat_text = self._repeat_training_text()
        self._foreground_frame()
        boxes = self._find_boxes(exit_text)
        if not boxes:
            self._fail_with_evidence(
                f"第 {run_index} 轮「{success_text}」结算页未识别到「{exit_text}」按钮；"
                f"不点未取证的「{repeat_text}」",
                "training_claim_exit_missing")
        button = max(boxes, key=lambda box: box.y)
        self._ensure_foreground()
        self.log_info(f"点击「{exit_text}」返回主世界: {button}")
        self.click(button, after_sleep=1.5)
        timeout = max(1, self._cfg_int("Claim Exit Timeout", DEFAULT_CLAIM_EXIT_TIMEOUT))
        if not self._wait_main_world(timeout):
            self._fail_with_evidence(
                f"第 {run_index} 轮点击「{exit_text}」后 {timeout}s 内未确认回到主世界",
                "training_claim_exit_failed")
        self.log_info(f"第 {run_index} 轮已退出历练并确认回到主世界")

    def _repeat_training_success(self, run_index):
        """结算页点「再来一次」直接续战（PLANNED：消耗/语义未在本工程实机取证，默认关闭）。"""
        success_text = self._training_success_text()
        repeat_text = self._repeat_training_text()
        self._foreground_frame()
        boxes = self._find_boxes(repeat_text)
        if not boxes:
            self._fail_with_evidence(
                f"第 {run_index} 轮「{success_text}」结算页未识别到「{repeat_text}」按钮，未续战",
                "training_claim_repeat_missing")
        button = max(boxes, key=lambda box: box.y)
        self._ensure_foreground()
        self.log_info("点击「%s」直接续战（PLANNED）: %s" % (repeat_text, button))
        self.click(button, after_sleep=1.5)
        wait_combat = getattr(self, "_wait_combat_started", None)
        started = bool(wait_combat()) if callable(wait_combat) else False
        if not started:
            self._fail_with_evidence(
                "第 %d 轮点击「%s」后未识别到副本内 HUD（PLANNED，需实机取证）"
                % (run_index, repeat_text),
                "training_claim_repeat_failed")
        self.log_info("第 %d 轮已通过「%s」进入下一场战斗" % (run_index, repeat_text))

    # ---------------- 主入口 ----------------

    def _claim_training_reward(self, run_index, repeat=False):
        """通关回主世界后领奖并退出/续战，返回本次领奖记录 dict；任何不确认都如实失败。

        repeat=True 时领奖成功页点「再来一次」直接续战（增强流程按计划启用；默认 False 走旧链路）。
        """
        ledger = self._init_training_ledger()
        prompt_box = self._locate_claim_prompt(run_index)
        view = self._press_claim_prompt(prompt_box)
        token, multiplier, cost, stamina = self._confirm_claim_dialog(view, ledger=ledger)
        result_cost = self._wait_training_success(token, cost, stamina, run_index)
        # 领奖成功并核验后才记账；ActionJournal 已 confirm，预算/场次/下一场预期余额随之更新。
        ledger["spent"] = int(ledger.get("spent", 0)) + int(result_cost)
        ledger["rounds_claimed"] = int(ledger.get("rounds_claimed", 0)) + 1
        ledger["expected_stamina"] = int(stamina[0]) - int(result_cost)
        if ledger.get("weekly") and ledger.get("weekly_quota") is not None:
            ledger["weekly_quota"] = max(0, int(ledger["weekly_quota"]) - 1)
        if repeat:
            self._repeat_training_success(run_index)
        else:
            self._exit_training_success(run_index)
        return {
            "run": run_index,
            "multiplier": multiplier,
            "cost": result_cost,
            "stamina_before": stamina[0],
            "stamina_max": stamina[1],
        }
