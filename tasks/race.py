"""皇家骑术竞技赛自动化流程（默认关闭；未实机验证，证据等级 offline/planned）。

行为/取证参考（只读，未复制代码/素材）：
- Xicheng-Z/ok-sp 的 README / TEST-RESULT.txt（AGPL 公开版仅文档可作行为参考）：
  仅支持「白日大道教堂北区」赛道，沿用当前骑手与坐骑；单场两圈，冲线后释放按键；
  结算页实录核实过「重新挑战」按钮；领取每次消耗 25 行程（实录 235→210）、
  奖励入账（25000）。其 docs/activities.md 在参考副本里缺失，文案与布局未取证。
- Els00Qan/ok-sp 旧版已移除皇家骑术竞技赛，无可用实现细节。
- 本工程红线：不猜坐标/文案。开始/倒计时/终点/结算/领取/退出等文案全部走配置
  （仅「重新挑战」默认值来自 Xicheng-Z 实录）；留空即禁用识别，不发送对应输入。
  绿条区域留空即不测绿条、不按 Shift；转向依赖注入的视觉提供者，默认为 None。

流程（从「白日大道教堂北区」赛前页或赛中接手；入口导航未实机取证）：
1. 先核对页面 OCR 含赛道名「白日大道教堂北区」，否则不发送任何输入直接失败取证；
2. 开始页（Race Start Text）点击开始 → 倒计时（数字 1-5 或 Race Countdown Text）不按键
   → 进入比赛后按住 W；按注入的视觉读数按 A/D；绿条 >= 满阈值且标记未消失且未停滞
   时按住 Shift，低余量/标记消失/停滞松开（滞回）；停滞/标记消失只松开 Shift；
3. 终点（Race Finish Text 或 finish_crossed 边沿）计一圈，默认 2 圈（Race Laps 可配）
   到圈后释放全部按键；Race Result Text（或结算标签+领取文案）判定到达结算页；
4. Race Claim Count 默认 0（只跑不领）；1-10 时每场结束后核对成绩/消耗预览=25/
   奖励预览/行程余额，全部通过才写 ActionJournal 并点击领取；点击后必须核验行程 -25
   且货币 +预览奖励；多场用「重新挑战」进入下一场，失败不重复点击；
5. 可选 Race Exit Text 点击退出并确认主世界；未配置则停在结算页日志提醒手动返回。
"""

import time
from dataclasses import dataclass

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import race_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui
from tasks.ui_config import cfg_get

RACE_ENABLE_KEY = "启用皇家骑术竞技赛"
DEFAULT_TRACK = race_rules.SUPPORTED_TRACKS[0]
DEFAULT_RESTART_TEXT = race_rules.DEFAULT_RESTART_TEXT
START_CLICK_SETTLE_SEC = 1.0
CLAIM_CLICK_SETTLE_SEC = 1.0
EXIT_CLICK_SETTLE_SEC = 1.0
DEFAULT_STEP_INTERVAL = 0.08
DEFAULT_LAP_TIMEOUT = 300
DEFAULT_RESULT_TIMEOUT = 15

RACE_DEFAULT_CONFIG = {
    RACE_ENABLE_KEY: False,
    "Race Track": DEFAULT_TRACK,
    "Race Laps": race_rules.DEFAULT_LAPS,
    "Race Claim Count": race_rules.DEFAULT_CLAIM_COUNT,
    "Race Start Text": "",
    "Race Countdown Text": "",
    "Race Finish Text": "",
    "Race Result Text": "",
    "Race Claim Text": "",
    "Race Restart Text": DEFAULT_RESTART_TEXT,
    "Race Exit Text": "",
    "Race Score Label": "",
    "Race Cost Label": "",
    "Race Reward Label": "",
    "Race Travel Label": "",
    "Race Currency Label": "",
    "Race Green Bar Region": "",
    "Race Green Full Threshold": race_rules.DEFAULT_BOOST_FULL_THRESHOLD,
    "Race Green Release Threshold": race_rules.DEFAULT_BOOST_RELEASE_THRESHOLD,
    "Race Stall Seconds": race_rules.DEFAULT_STALL_SECONDS,
    "Race Steer Deadzone": race_rules.DEFAULT_STEER_DEADZONE,
    "Race Step Interval": DEFAULT_STEP_INTERVAL,
    "Race Lap Timeout": DEFAULT_LAP_TIMEOUT,
    "Race Result Timeout": DEFAULT_RESULT_TIMEOUT,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": 15,
}

RACE_CONFIG_DESCRIPTION = {
    "Race Track": "赛道（仅支持「白日大道教堂北区」；其他值拒绝运行，且赛前页 OCR 必须核对到该名称）",
    "Race Laps": "单场圈数（默认 2；终点每次计一圈，达到即释放全部按键并进入结算）",
    "Race Claim Count": (
        "可选领取次数 0-10（默认 0=只跑不领；每次 25 行程，需结算页成绩/预览/余额核对通过"
        "并核验行程 -25 与货币 +奖励，多场用「重新挑战」进入下一场）"),
    "Race Start Text": "赛前「开始」按钮 OCR 文案（未实机取证；留空则不点开始，只从倒计时/赛中接手）",
    "Race Countdown Text": "倒计时文字（留空仍识别单独成框的 1-5 数字；未实机取证）",
    "Race Finish Text": "终点/冲线提示 OCR 文案（未实机取证；留空则依赖注入的 finish_crossed/Settle 文案）",
    "Race Result Text": "结算页 OCR 文案（未实机取证；留空时若配置的结算标签+领取文案出现也判为结算页）",
    "Race Claim Text": "结算页「领取奖励」按钮 OCR 文案（未实机取证；Race Claim Count>0 时必填）",
    "Race Restart Text": "结算页下一场按钮 OCR 文案（默认「重新挑战」，来源 Xicheng-Z TEST-RESULT.txt 实录）",
    "Race Exit Text": "可选退出按钮 OCR 文案（未实机取证；留空则停在结算页不发送退出输入）",
    "Race Score Label": "结算页成绩标签 OCR（如「成绩」；未实机取证；留空则无法核对成绩，不领取）",
    "Race Cost Label": "结算页领取消耗预览标签 OCR（未实机取证；数值必须等于 25 行程）",
    "Race Reward Label": "结算页奖励预览标签 OCR（未实机取证；留空不领取）",
    "Race Travel Label": "当前行程余额标签 OCR（未实机取证；领取前需 >=25，领取后需恰减 25）",
    "Race Currency Label": "当前货币余额标签 OCR（未实机取证；领取后需恰增奖励预览值）",
    "Race Green Bar Region": "绿条归一化区域 x1,y1,x2,y2（留空=不测绿条不按 Shift；未实机校准）",
    "Race Green Full Threshold": "绿条满阈值（按住 Shift 加速；默认 0.90，未实机校准）",
    "Race Green Release Threshold": "绿条低余量松开阈值（默认 0.30，未实机校准）",
    "Race Stall Seconds": "进度停滞判定秒数（进度读数超过该秒数未增长则松开 Shift；默认 1.5）",
    "Race Steer Deadzone": "视觉转向死区（归一化偏移 -1..1 内不按 A/D；默认 0.08）",
    "Race Step Interval": "竞速主循环每帧间隔秒数（默认 0.08）",
    "Race Lap Timeout": "单场从开始到终点/结算的超时秒数（默认 300）",
    "Race Result Timeout": "等待结算页/领取回执/重新挑战生效的超时秒数（默认 15）",
}


@dataclass(frozen=True)
class RaceSnapshot:
    """一帧赛场读数的归并：OCR 文本框、阶段与绿条/视觉样本。"""

    texts: tuple
    boxes: tuple
    phase: str
    observation: race_rules.RaceObservation


class RaceFlowMixin:
    """皇家骑术竞技赛子流程。

    宿主需提供 GameTaskBase 的公共工具（_foreground_frame / frame / click /
    send_key_down/up / _begin_claim / _confirm_claim / _mark_claim_uncertain /
    _fail_with_evidence / 主世界确认与配置读取）。视觉转向/进度可注入：
    self._race_vision_provider(frame, boxes) -> race_rules.RaceVision。
    """

    # ---------------- 入口 ----------------

    def _run_royal_race(self):
        settings = self._race_validate_settings()
        self._race_held = race_rules.HeldKeys()
        self._race_racing = False
        self._race_start_clicked = False
        try:
            snap = self._race_observe(settings)
            if not self._race_track_visible(snap.texts, settings):
                self._fail_with_evidence(
                    "未识别到赛道名称「%s」（仅支持该赛道），未发送任何按键；"
                    "入口导航未实机取证，请先手动到赛前页" % settings["track"],
                    "race_track_missing")
            claim_count = int(settings["claim_count"])
            claims_done = 0
            total_races = claim_count if claim_count > 0 else 1
            for race_index in range(1, total_races + 1):
                self.log_info("皇家骑术竞技赛：第 %d/%d 场（%d 圈）"
                              % (race_index, total_races, settings["laps"]))
                result_snap = self._race_run_one(settings, race_index)
                if claim_count <= 0:
                    self.log_info(
                        "Race Claim Count=0：只跑不领，已识别终点/结算，不点击领取奖励")
                    break
                if claims_done >= claim_count:
                    break
                if result_snap is None:
                    self._fail_with_evidence(
                        "未取得结算页读数，无法核对成绩/预览，未点击领取",
                        "race_result_missing")
                before_view = self._race_parse_result(result_snap.texts, settings)
                check = race_rules.check_claim(before_view, race_rules.CLAIM_COST)
                if not check.ok:
                    self._fail_with_evidence(
                        "结算页成绩/预览核对未通过：%s；未点击领取" % check.reason,
                        "race_claim_check_failed")
                self._race_claim_once(result_snap, before_view, settings)
                claims_done += 1
                if claims_done >= claim_count:
                    break
                self._race_restart(settings)
            summary = (
                "皇家骑术竞技赛完成：%d 场 × %d 圈，领取 %d 次（每次 25 行程）；"
                "未实机验证（offline/planned）"
                % (total_races, settings["laps"], claims_done))
            self.log_info(summary)
            self._race_exit_if_configured(settings)
            return summary
        finally:
            self._race_release_all_keys()
            self._race_racing = False

    # ---------------- 配置 / 基础工具 ----------------

    def _race_validate_settings(self):
        track_raw = cfg_get(self.config, "赛道", "Race Track", DEFAULT_TRACK)
        track_error = race_rules.validate_track(track_raw)
        if track_error:
            self._fail_with_evidence(
                "皇家骑术竞技赛配置非法：%s；未发送输入" % track_error,
                "race_config_invalid")
        laps_raw = cfg_get(self.config, "单场圈数", "Race Laps", race_rules.DEFAULT_LAPS)
        laps = race_rules.validate_laps(laps_raw)
        if laps is None:
            self._fail_with_evidence(
                "Race Laps=%s 非法（只接受 1-%d）"
                % (laps_raw, race_rules.MAX_LAPS),
                "race_config_invalid")
        claim_raw = cfg_get(
            self.config, "领取奖励次数", "Race Claim Count", race_rules.DEFAULT_CLAIM_COUNT)
        claim_count = race_rules.validate_claim_count(claim_raw)
        if claim_count is None:
            self._fail_with_evidence(
                "Race Claim Count=%s 非法（只接受 0-%d）"
                % (claim_raw, race_rules.MAX_CLAIM_COUNT),
                "race_config_invalid")
        full = self._cfg_float("Race Green Full Threshold", race_rules.DEFAULT_BOOST_FULL_THRESHOLD)
        release = self._cfg_float(
            "Race Green Release Threshold", race_rules.DEFAULT_BOOST_RELEASE_THRESHOLD)
        if not (0.0 < release < full <= 1.0):
            self._fail_with_evidence(
                "绿条阈值非法：Release=%s / Full=%s（需 0 < Release < Full <= 1）"
                % (release, full), "race_config_invalid")
        region_raw = str(self.config.get("Race Green Bar Region") or "").strip()
        region = None
        if region_raw:
            region = race_rules.parse_region(region_raw)
            if region is None:
                self._fail_with_evidence(
                    "Race Green Bar Region=%s 非法（需要归一化 x1,y1,x2,y2 且 0<=x1<x2<=1）"
                    % region_raw, "race_config_invalid")
        return {
            "track": race_rules.normalize_text(track_raw),
            "laps": laps,
            "claim_count": claim_count,
            "start_text": str(self.config.get("Race Start Text") or "").strip(),
            "countdown_text": str(self.config.get("Race Countdown Text") or "").strip(),
            "finish_text": str(self.config.get("Race Finish Text") or "").strip(),
            "result_text": str(self.config.get("Race Result Text") or "").strip(),
            "claim_text": str(self.config.get("Race Claim Text") or "").strip(),
            "restart_text": str(self.config.get("Race Restart Text", DEFAULT_RESTART_TEXT) or "").strip(),
            "exit_text": str(self.config.get("Race Exit Text") or "").strip(),
            "score_label": str(self.config.get("Race Score Label") or "").strip(),
            "cost_label": str(self.config.get("Race Cost Label") or "").strip(),
            "reward_label": str(self.config.get("Race Reward Label") or "").strip(),
            "travel_label": str(self.config.get("Race Travel Label") or "").strip(),
            "currency_label": str(self.config.get("Race Currency Label") or "").strip(),
            "green_region": region,
            "full_threshold": full,
            "release_threshold": release,
            "stall_seconds": max(0.1, self._cfg_float(
                "Race Stall Seconds", race_rules.DEFAULT_STALL_SECONDS)),
            "deadzone": max(0.0, self._cfg_float(
                "Race Steer Deadzone", race_rules.DEFAULT_STEER_DEADZONE)),
            "step_interval": max(0.01, self._cfg_float("Race Step Interval", DEFAULT_STEP_INTERVAL)),
            "lap_timeout": max(1.0, self._cfg_float("Race Lap Timeout", DEFAULT_LAP_TIMEOUT)),
            "result_timeout": max(0.5, self._cfg_float("Race Result Timeout", DEFAULT_RESULT_TIMEOUT)),
        }

    @staticmethod
    def _race_box_text(box):
        return str(getattr(box, "name", box) or "")

    @staticmethod
    def _race_box_center(box):
        try:
            return (float(box.x) + float(box.width) / 2.0,
                    float(box.y) + float(box.height) / 2.0)
        except (AttributeError, TypeError, ValueError):
            return 0.0, 0.0

    def _race_capture_boxes(self):
        self._foreground_frame()
        return list(self.ocr(log=False) or [])

    def _race_find_box(self, boxes, text):
        wanted = race_rules.normalize_text(text)
        if not wanted:
            return None
        exact = None
        partial = None
        for box in boxes or ():
            name = race_rules.normalize_text(self._race_box_text(box))
            if name == wanted:
                exact = box
                break
            if partial is None and wanted in name:
                partial = box
        return exact if exact is not None else partial

    def _race_track_visible(self, texts, settings):
        track = settings["track"]
        return any(track in race_rules.normalize_text(text) for text in texts or ())

    def _race_has_result_labels(self, texts, settings):
        norm = [race_rules.normalize_text(text) for text in texts or ()]
        labels = [settings[key] for key in (
            "score_label", "cost_label", "reward_label", "travel_label", "currency_label")]
        tokens = [race_rules.normalize_text(label) for label in labels if label]
        if not tokens:
            return False
        return any(token in text for text in norm for token in tokens)

    def _race_vision_sample(self, frame, boxes):
        provider = getattr(self, "_race_vision_provider", None)
        if not callable(provider):
            return race_rules.RaceVision()
        sample = provider(frame, boxes)
        if isinstance(sample, race_rules.RaceVision):
            return sample
        if isinstance(sample, dict):
            return race_rules.RaceVision(
                steer=sample.get("steer"),
                marker_present=sample.get("marker_present"),
                progress=sample.get("progress"),
                finish_crossed=bool(sample.get("finish_crossed", False)),
            )
        return race_rules.RaceVision()

    def _race_observe(self, settings):
        boxes = tuple(self._race_capture_boxes() or ())
        texts = tuple(self._race_box_text(box) for box in boxes)
        phase = race_rules.classify_phase(
            texts,
            start_text=settings["start_text"],
            countdown_text=settings["countdown_text"],
            finish_text=settings["finish_text"],
            result_text=settings["result_text"],
        )
        if phase == "unknown" and settings["claim_text"]:
            claim_box = self._race_find_box(boxes, settings["claim_text"])
            if claim_box is not None and self._race_has_result_labels(texts, settings):
                phase = "result"
        if phase == "unknown" and self._race_racing:
            phase = "racing"
        green = None
        if settings["green_region"] is not None:
            green = race_rules.green_bar_fill_ratio(self.frame, settings["green_region"])
        vision = self._race_vision_sample(self.frame, boxes)
        observation = race_rules.RaceObservation(
            phase=phase,
            green_ratio=green,
            marker_present=vision.marker_present,
            steer=vision.steer,
            progress=vision.progress,
            finish_crossed=vision.finish_crossed,
        )
        return RaceSnapshot(texts=texts, boxes=boxes, phase=phase, observation=observation)

    def _race_parse_result(self, texts, settings):
        return race_rules.parse_result_view(
            texts,
            score_label=settings["score_label"],
            cost_label=settings["cost_label"],
            reward_label=settings["reward_label"],
            travel_label=settings["travel_label"],
            currency_label=settings["currency_label"],
            claim_text=settings["claim_text"],
        )

    def _race_sync_keys(self, desired):
        press, release = self._race_held.update(desired)
        for key in release:
            self.send_key_up(key)
        for key in press:
            self.send_key_down(key)
        if press or release:
            self.log_info("赛车按键更新：按下 %s / 松开 %s"
                          % (",".join(press) or "-", ",".join(release) or "-"))

    def _race_release_all_keys(self):
        held = getattr(self, "_race_held", None)
        if held is None:
            return
        for key in held.release_all():
            try:
                self.send_key_up(key)
            except Exception as exc:
                self.log_info("赛车松开按键 %s 失败（忽略）: %s" % (key, exc))

    def _race_click_box(self, box, label, settle):
        cx, cy = self._race_box_center(box)
        self.log_info("点击%s「%s」: (%.0f, %.0f)"
                      % (label, self._race_box_text(box), cx, cy))
        self._ensure_foreground()
        self.click(box, after_sleep=settle)

    # ---------------- 单场竞速 ----------------

    def _race_run_one(self, settings, race_index):
        controller = race_rules.RaceController(
            laps=settings["laps"],
            boost_full=settings["full_threshold"],
            boost_release=settings["release_threshold"],
            stall_seconds=settings["stall_seconds"],
        )
        self._race_racing = False
        self._race_start_clicked = False
        countdown_seen = False
        deadline = time.time() + float(settings["lap_timeout"])
        last_snap = None
        while not controller.done:
            if time.time() >= deadline:
                self._race_sync_keys(set())
                self._fail_with_evidence(
                    "第 %d 场竞速超过 %ss 仍未识别到终点/结算（Race Finish/Result Text 需配置并核对）"
                    % (race_index, int(settings["lap_timeout"])), "race_lap_timeout")
            snap = self._race_observe(settings)
            last_snap = snap
            phase = snap.phase
            if phase == "start":
                self._race_racing = False
                self._race_handle_start(snap, settings)
                self._safe_sleep(settings["step_interval"])
                continue
            if phase == "countdown":
                if not countdown_seen:
                    countdown_seen = True
                    self.log_info("识别到倒计时，等待发车（不按任何键）")
                # 倒计时出现后，数字消失即进入比赛（无倒计时文案时仍按住 W）
                self._race_racing = True
            command = controller.observe(time.time(), snap.observation)
            self._race_sync_keys(command.desired_keys())
            if command.done:
                self.log_info("竞速结束：%s（已跑 %d/%d 圈）"
                              % (command.reason, controller.lap, controller.laps))
                break
            self._safe_sleep(settings["step_interval"])
        self._race_racing = False
        self._race_sync_keys(set())
        if settings["claim_count"] <= 0:
            return last_snap
        return self._race_wait_result(settings, last_snap)

    def _race_handle_start(self, snap, settings):
        if self._race_start_clicked:
            self._fail_with_evidence(
                "点击开始后仍停留在开始页，不重复点击，交还手动", "race_start_stuck")
        box = self._race_find_box(snap.boxes, settings["start_text"])
        if box is None:
            self._fail_with_evidence(
                "识别到开始页文案「%s」但未定位到按钮 OCR 框，未点击" % settings["start_text"],
                "race_start_box_missing")
        self._race_click_box(box, "开始比赛按钮", START_CLICK_SETTLE_SEC)
        self._race_start_clicked = True
        self._safe_sleep(0.5)

    def _race_wait_result(self, settings, initial_snap=None):
        deadline = time.time() + float(settings["result_timeout"])
        snap = initial_snap
        while True:
            if snap is None:
                snap = self._race_observe(settings)
            if snap.phase == "result":
                return snap
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "终点后 %ss 内未识别到结算页（Race Result Text 或结算标签+领取文案）"
                    % settings["result_timeout"], "race_result_timeout")
            self._safe_sleep(settings["step_interval"])
            snap = None

    # ---------------- 领取 / 重新挑战 / 退出 ----------------

    def _race_claim_once(self, snap, before_view, settings):
        claim_text = settings["claim_text"]
        if not claim_text:
            self._fail_with_evidence(
                "Race Claim Text 未配置，无法定位领取按钮，未点击领取", "race_claim_text_missing")
        claim_box = self._race_find_box(snap.boxes, claim_text)
        if claim_box is None:
            self._fail_with_evidence(
                "结算页未定位到领取按钮「%s」的 OCR 框，未点击" % claim_text,
                "race_claim_box_missing")
        self._assert_claim_journal_clear()
        cx, cy = self._race_box_center(claim_box)
        token = self._begin_claim(
            module_id="royal_race",
            action_id="claim_reward",
            expected_page="白日大道教堂北区结算",
            target_key="%s@%d,%d" % (claim_text, round(cx), round(cy)),
            expected_effect=(
                "点击领取后行程减少 %d 且货币增加预览奖励 %s"
                % (race_rules.CLAIM_COST, before_view.reward)),
        )
        try:
            self._race_click_box(claim_box, "领取奖励按钮", CLAIM_CLICK_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(
                token, "点击领取奖励按钮过程中抛出异常，结果未知")
            raise
        deadline = time.time() + float(settings["result_timeout"])
        while True:
            after_snap = self._race_observe(settings)
            after_view = self._race_parse_result(after_snap.texts, settings)
            if race_rules.verified_claim(before_view, after_view, race_rules.CLAIM_COST):
                self._confirm_claim(
                    token,
                    "领取回执：行程 %s→%s（-%d），货币 %s→%s（+%s）"
                    % (before_view.travel, after_view.travel, race_rules.CLAIM_COST,
                       before_view.currency, after_view.currency, before_view.reward))
                self.log_info(
                    "领取奖励核验通过：行程 %s→%s，货币 %s→%s"
                    % (before_view.travel, after_view.travel,
                       before_view.currency, after_view.currency))
                return
            if time.time() >= deadline:
                break
            self._safe_sleep(settings["step_interval"])
        self._mark_claim_uncertain(
            token, "点击领取后未通过行程 -%d 且货币 +%s 的回执核验"
            % (race_rules.CLAIM_COST, before_view.reward))
        self._fail_with_evidence(
            "点击领取奖励后回执核验失败（需行程 -%d 且货币 +%s），不重复点击"
            % (race_rules.CLAIM_COST, before_view.reward), "race_claim_verify_failed")

    def _race_restart(self, settings):
        restart_text = settings["restart_text"]
        if not restart_text:
            self._fail_with_evidence(
                "Race Restart Text 未配置，无法继续下一场领取，交还手动",
                "race_restart_text_missing")
        snap = self._race_observe(settings)
        box = self._race_find_box(snap.boxes, restart_text)
        if box is None:
            self._fail_with_evidence(
                "结算页未定位到「%s」按钮 OCR 框，无法开始下一场" % restart_text,
                "race_restart_box_missing")
        self._race_click_box(box, "重新挑战按钮", START_CLICK_SETTLE_SEC)
        self._race_racing = False
        deadline = time.time() + float(settings["result_timeout"])
        while True:
            snap = self._race_observe(settings)
            if snap.phase in ("countdown", "start"):
                self.log_info("点击「%s」后已进入下一场（%s）" % (restart_text, snap.phase))
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "点击「%s」后 %ss 内未进入下一场（仍为 %s），不重复点击"
                    % (restart_text, settings["result_timeout"], snap.phase),
                    "race_restart_failed")
            self._safe_sleep(settings["step_interval"])

    def _race_exit_if_configured(self, settings):
        exit_text = settings["exit_text"]
        if not exit_text:
            self.log_info(
                "未配置 Race Exit Text：停在终点/结算页，不发送退出输入；"
                "活动入口与退出导航未实机取证，请手动返回大世界")
            return
        deadline = time.time() + float(settings["result_timeout"])
        box = None
        while True:
            snap = self._race_observe(settings)
            box = self._race_find_box(snap.boxes, exit_text)
            if box is not None:
                break
            if time.time() >= deadline:
                break
            self._safe_sleep(settings["step_interval"])
        if box is None:
            self._fail_with_evidence(
                "未定位到 Race Exit Text「%s」的按钮 OCR 框，未退出" % exit_text,
                "race_exit_box_missing")
        self._race_click_box(box, "退出按钮", EXIT_CLICK_SETTLE_SEC)
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，点击退出后跳过主世界确认")
            return
        if self._wait_main_world(self._ui_timeout()):
            self.log_info("已确认回到主世界")
            return
        self._fail_with_evidence(
            "点击退出后未确认回到主世界（主世界 HUD 特征未全部命中）",
            "race_exit_not_main_world")


class RoyalRaceFlowTask(RaceFlowMixin, GameTaskBase):
    """皇家骑术竞技赛独立手动任务（无入口导航，任务页可见 `visible=True`；默认关闭，未实机验证）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="皇家骑术竞技赛",
            description="白日大道两圈竞速与领奖",
            icon="gamepad",
            group="活动",
        )
        self.default_config.update({
            RACE_ENABLE_KEY: False,
            "赛道": DEFAULT_TRACK,
            "单场圈数": race_rules.DEFAULT_LAPS,
            "领取奖励次数": race_rules.DEFAULT_CLAIM_COUNT,
        })
        self.config_description.update({
            RACE_ENABLE_KEY: "手动进入白日大道教堂北区赛前页后再开启运行（未实机校准）",
            "赛道": "当前仅支持「白日大道教堂北区」赛道",
            "单场圈数": "单场比赛跑几圈（默认 2 圈）",
            "领取奖励次数": "本次最多领取几次奖励（0 表示只跑不领，每次消耗 25 行程）",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "赛道": {"type": "drop_down", "options": list(race_rules.SUPPORTED_TRACKS)},
            "单场圈数": {"min": 1, "max": race_rules.MAX_LAPS, "step": 1},
            "领取奖励次数": {"min": 0, "max": race_rules.MAX_CLAIM_COUNT, "step": 1},
        })
        # 无入口导航：需使用者手动到赛前页后再运行（默认开关仍 False，未实机验证）
        self.visible = True

    def run(self):
        if not self._cfg_bool(RACE_ENABLE_KEY, False):
            self.log_info("皇家骑术竞技赛未启用（%s=False），跳过" % RACE_ENABLE_KEY)
            return
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        summary = self._run_royal_race()
        self.log_info("皇家骑术竞技赛结束：%s" % summary)
