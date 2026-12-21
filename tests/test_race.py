"""皇家骑术竞技赛规则与流程离线测试（不连真实窗口，假 OCR/假帧）。

覆盖 race_rules（配置校验、阶段识别、绿条像素比例、控制器滞回/停滞/圈数/按键、
结算页成绩与领取回执）和 RaceFlowMixin（假状态机页面流转、ActionJournal、失败路径）。
所有文案/坐标/数值为测试假数据或参考文档值，不代表实机验证。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from tasks import race_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.framework.journal import PendingOperationError
from tasks.race import (
    RACE_DEFAULT_CONFIG,
    RACE_ENABLE_KEY,
    RoyalRaceFlowTask,
)

STANDARD_LABELS = {
    "Race Start Text": "开始比赛",
    "Race Finish Text": "冲过终点",
    "Race Result Text": "比赛结算",
    "Race Claim Text": "领取奖励",
    "Race Restart Text": "重新挑战",
    "Race Score Label": "成绩",
    "Race Cost Label": "消耗",
    "Race Reward Label": "奖励",
    "Race Travel Label": "剩余行程",
    "Race Currency Label": "货币",
    "Race Green Bar Region": "0.4,0.8,0.6,0.9",
    "Race Step Interval": 0.005,
    "Race Result Timeout": 0.03,
    "Race Lap Timeout": 1.0,
}


def make_frame(fill=1.0, region=(0.4, 0.8, 0.6, 0.9)):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    x1, y1, x2, y2 = region
    left, right = int(x1 * 1920), int(x2 * 1920)
    top, bottom = int(y1 * 1080), int(y2 * 1080)
    width = right - left
    filled = max(0, min(width, int(round(width * fill))))
    if filled > 0:
        frame[top:bottom, left:left + filled] = (0, 220, 0)
    return frame


def box(name, x=200, y=200, width=160, height=32):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class FakeExecutor:
    def check_enabled(self):
        return None


class FakeJournal:
    path = "memory"

    def __init__(self):
        self.pending = None
        self.calls = []

    def has_pending(self):
        return self.pending is not None

    def pending_message(self):
        return "存在未核验记录" if self.pending is not None else ""

    def assert_clear(self):
        if self.pending is not None:
            raise PendingOperationError("存在未核验记录")

    def begin(self, plan):
        self.assert_clear()
        self.pending = plan
        self.calls.append(("begin", plan.module_id, plan.action_id, plan.target_key))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeRace(RoyalRaceFlowTask):
    """绕过 BaseTask.__init__ 的离线状态机：每次观测按当前 stage 生成假 OCR 框。"""

    def __init__(self, config=None, state="start"):
        self.config = dict(RACE_DEFAULT_CONFIG)
        if config:
            self.config.update(config)
        self._executor = FakeExecutor()
        self.logs = []
        self.events = []
        self.failures = []
        self._claim_journal_override = FakeJournal()
        self._frame = make_frame(1.0)
        self._race_vision_provider = self._vision
        self.state = state
        self.click_handlers = {}
        self.vision_steer = "left"
        self.vision_marker = True
        self.track_progress = True
        self.progress = 0.0
        self.racing_observations = 1
        self.racing_obs = 0
        self.finish_count = 0
        self.target_finishes = int(self.config.get("Race Laps", 2))
        self.travel = 235
        self.currency = 5000
        self.result_cost = 25
        self.result_reward = 25000
        self.result_score = "01:23.45"
        self.main_world_ok = True
        self.wait_main_world_calls = 0
        self._race_held = race_rules.HeldKeys()
        self._race_racing = False
        self._race_start_clicked = False

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    def _cfg_bool(self, key, default):
        value = self.config.get(key)
        if isinstance(value, bool):
            return value
        if value is None or value == "":
            return default
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")

    def _cfg_int(self, key, default):
        try:
            return int(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key, default):
        try:
            return float(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _safe_sleep(self, seconds):
        self.events.append(("sleep", round(float(seconds), 4)))

    def _ensure_foreground(self):
        return None

    def _foreground_frame(self):
        return None

    def _vision(self, frame, boxes):
        self.events.append(("vision",))
        if self.track_progress:
            self.progress += 1.0
        return race_rules.RaceVision(
            steer=self.vision_steer,
            marker_present=self.vision_marker,
            progress=self.progress if self.track_progress else None,
        )

    def _result_boxes(self, include_claim=True):
        names = [str(self.config.get("Race Result Text") or "比赛结算")]
        if self.result_score is not None:
            names.append("成绩 %s" % self.result_score)
        if self.result_cost is not None:
            names.append("消耗 %s" % self.result_cost)
        if self.result_reward is not None:
            names.append("奖励 %s" % self.result_reward)
        names.append("剩余行程 %d/240" % self.travel)
        names.append("货币 %d" % self.currency)
        if include_claim and self.config.get("Race Claim Text"):
            names.append(str(self.config["Race Claim Text"]))
        if self.config.get("Race Restart Text"):
            names.append(str(self.config["Race Restart Text"]))
        if self.config.get("Race Exit Text"):
            names.append(str(self.config["Race Exit Text"]))
        return names

    def _race_capture_boxes(self):
        boxes = []
        if self.state == "start":
            names = ["白日大道教堂北区"]
            if self.config.get("Race Start Text"):
                names.append(str(self.config["Race Start Text"]))
            boxes = names
        elif self.state == "start_no_track":
            boxes = [str(self.config.get("Race Start Text") or "开始比赛")]
        elif self.state == "countdown":
            if self._race_racing:
                self.state = "racing"
                boxes = ["白日大道教堂北区"]
            else:
                boxes = [str(self.config.get("Race Countdown Text") or "3")]
        elif self.state == "racing":
            self.racing_obs += 1
            if self.racing_obs > self.racing_observations:
                self.racing_obs = 0
                self.finish_count += 1
                if self.finish_count >= self.target_finishes:
                    self.state = "result_after_finish"
                boxes = [str(self.config.get("Race Finish Text") or "冲过终点")]
            else:
                boxes = ["白日大道教堂北区"]
        elif self.state == "result_after_finish":
            self.state = "result"
            boxes = self._result_boxes(include_claim=True)
        elif self.state == "result":
            boxes = self._result_boxes(include_claim=True)
        elif self.state == "claim_done":
            boxes = self._result_boxes(include_claim=False)
        elif self.state == "loading":
            boxes = ["白日大道教堂北区"]
        elif self.state == "world_final":
            boxes = []
        x = 120
        result = []
        for item in boxes:
            if hasattr(item, "name"):
                result.append(item)
            else:
                result.append(box(str(item), x=x, y=300))
                x += 180
        return result

    def box_of_screen(self, x, y, width=0, height=0, name=None):
        return SimpleNamespace(name=name or "box", x=x, y=y, width=width, height=height)

    def click(self, box=None, after_sleep=0, **kwargs):
        name = str(getattr(box, "name", box))
        self.events.append(("click", name))
        handler = self.click_handlers.get(name)
        if callable(handler):
            handler(self)

    def send_key(self, key, after_sleep=0, **kwargs):
        self.events.append(("key", key))

    def send_key_down(self, key, after_sleep=0, **kwargs):
        self.events.append(("down", key))

    def send_key_up(self, key, after_sleep=0, **kwargs):
        self.events.append(("up", key))

    def _wait_main_world(self, timeout):
        self.wait_main_world_calls += 1
        self.events.append(("wait_world", float(timeout)))
        return self.main_world_ok

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((reason, screenshot_name))
        self.logs.append(str(reason))
        raise TaskDisabledException(reason)

    def event_names(self, kind):
        return [item[1] if len(item) > 1 else kind for item in self.events if item[0] == kind]

    def downs(self, key):
        return sum(1 for item in self.events if item == ("down", key))

    def ups(self, key):
        return sum(1 for item in self.events if item == ("up", key))

    def clear_events(self):
        self.events = []


def observe_obs(phase, **kwargs):
    return race_rules.RaceObservation(phase=phase, **kwargs)


class RaceRulesTest(unittest.TestCase):
    def test_config_validators(self):
        self.assertIsNone(race_rules.validate_track("白日大道教堂北区"))
        self.assertIsNotNone(race_rules.validate_track(""))
        self.assertIsNotNone(race_rules.validate_track("其他赛道"))
        self.assertEqual(race_rules.validate_laps(2), 2)
        self.assertEqual(race_rules.validate_laps("10"), 10)
        self.assertIsNone(race_rules.validate_laps(0))
        self.assertIsNone(race_rules.validate_laps(11))
        self.assertIsNone(race_rules.validate_laps("x"))
        self.assertEqual(race_rules.validate_claim_count(0), 0)
        self.assertEqual(race_rules.validate_claim_count(10), 10)
        self.assertIsNone(race_rules.validate_claim_count(-1))
        self.assertIsNone(race_rules.validate_claim_count(11))

    def test_phase_classification_requires_configured_texts_or_digits(self):
        self.assertEqual(race_rules.parse_countdown(["3"]), 3)
        self.assertEqual(race_rules.parse_countdown(["2", "2"]), 2)
        self.assertIsNone(race_rules.parse_countdown(["2", "1"]))
        self.assertIsNone(race_rules.parse_countdown(["10"]))
        self.assertEqual(
            race_rules.classify_phase(["开始比赛"], start_text="开始比赛"), "start")
        self.assertEqual(race_rules.classify_phase(["3"]), "countdown")
        self.assertEqual(
            race_rules.classify_phase(["比赛结算"], result_text="比赛结算"), "result")
        self.assertEqual(
            race_rules.classify_phase(["冲过终点"], finish_text="冲过终点"), "finish")
        self.assertEqual(
            race_rules.classify_phase(["开始比赛", "比赛结算"],
                                      start_text="开始比赛", result_text="比赛结算"),
            "result")
        # 未配置文案时不得靠猜测的默认词判定
        self.assertEqual(race_rules.classify_phase(["开始比赛", "终点"]), "unknown")

    def test_region_and_green_bar_ratio(self):
        region = race_rules.parse_region("0.4,0.8,0.6,0.9")
        self.assertEqual(region, (0.4, 0.8, 0.6, 0.9))
        self.assertIsNone(race_rules.parse_region(""))
        self.assertIsNone(race_rules.parse_region("0.6,0.8,0.4,0.9"))
        self.assertIsNone(race_rules.parse_region("0.4,0.8,0.6"))
        full = race_rules.green_bar_fill_ratio(make_frame(1.0), region)
        self.assertAlmostEqual(full, 1.0, places=2)
        half = race_rules.green_bar_fill_ratio(make_frame(0.5), region)
        self.assertAlmostEqual(half, 0.5, places=2)
        empty = race_rules.green_bar_fill_ratio(make_frame(0.0), region)
        self.assertEqual(empty, 0.0)
        self.assertIsNone(race_rules.green_bar_fill_ratio(make_frame(1.0), None))
        self.assertIsNone(race_rules.green_bar_fill_ratio(None, region))
        gray = np.zeros((1080, 1920), dtype=np.uint8)
        self.assertIsNone(race_rules.green_bar_fill_ratio(gray, region))

    def test_steer_and_held_keys(self):
        self.assertEqual(race_rules.decide_steer(-0.2), "left")
        self.assertEqual(race_rules.decide_steer(0.2), "right")
        self.assertEqual(race_rules.decide_steer(0.01), "center")
        self.assertIsNone(race_rules.decide_steer(None))
        self.assertIsNone(race_rules.decide_steer(float("nan")))
        held = race_rules.HeldKeys()
        self.assertEqual(held.update({"w", "shift"}), (["shift", "w"], []))
        self.assertEqual(held.update({"w", "a"}), (["a"], ["shift"]))
        self.assertEqual(held.update({"w", "a"}), ([], []))
        self.assertEqual(held.release_all(), ["a", "w"])
        self.assertEqual(held.release_all(), [])

    def test_controller_countdown_start_and_result_release_keys(self):
        ctl = race_rules.RaceController(laps=2)
        cmd = ctl.observe(0.0, observe_obs("start"))
        self.assertFalse(cmd.hold_w or cmd.boost or cmd.steer)
        cmd = ctl.observe(0.1, observe_obs("countdown"))
        self.assertFalse(cmd.hold_w)
        self.assertTrue(ctl.seen_countdown)
        cmd = ctl.observe(0.2, observe_obs("result"))
        self.assertTrue(cmd.done)
        self.assertFalse(cmd.desired_keys())

    def test_controller_boost_hysteresis_marker_and_steer(self):
        ctl = race_rules.RaceController(laps=2, stall_seconds=1.0)
        cmd = ctl.observe(0.0, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True, steer="left"))
        self.assertEqual(cmd.desired_keys(), {"w", "a", "shift"})
        cmd = ctl.observe(0.1, observe_obs("racing", green_ratio=0.5,
                                           marker_present=True, steer="right"))
        self.assertTrue(cmd.boost)  # 滞回：高于 release(0.30) 仍保持按住
        self.assertEqual(cmd.desired_keys(), {"w", "d", "shift"})
        cmd = ctl.observe(0.2, observe_obs("racing", green_ratio=0.2,
                                           marker_present=True))
        self.assertFalse(cmd.boost)
        cmd = ctl.observe(0.3, observe_obs("racing", green_ratio=0.5,
                                           marker_present=True))
        self.assertFalse(cmd.boost)  # 未达 full(0.90) 不重新加速
        cmd = ctl.observe(0.4, observe_obs("racing", green_ratio=0.95,
                                           marker_present=False))
        self.assertFalse(cmd.boost)  # 标记消失不加速/松开
        cmd = ctl.observe(0.5, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True))
        self.assertTrue(cmd.boost)
        cmd = ctl.observe(0.6, observe_obs("racing", green_ratio=None,
                                           marker_present=True))
        self.assertFalse(cmd.boost)

    def test_controller_stall_releases_boost_until_progress(self):
        ctl = race_rules.RaceController(laps=2, stall_seconds=1.0)
        cmd = ctl.observe(0.0, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True, progress=1.0))
        self.assertTrue(cmd.boost)
        cmd = ctl.observe(0.5, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True, progress=1.0))
        self.assertTrue(cmd.boost)
        self.assertFalse(ctl.stalled)
        cmd = ctl.observe(1.5, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True, progress=1.0))
        self.assertTrue(ctl.stalled)
        self.assertFalse(cmd.boost)
        cmd = ctl.observe(1.6, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True, progress=2.0))
        self.assertFalse(ctl.stalled)
        self.assertTrue(cmd.boost)

    def test_controller_finish_laps_and_finish_crossed_edge(self):
        ctl = race_rules.RaceController(laps=2)
        cmd = ctl.observe(0.0, observe_obs("racing", green_ratio=0.95,
                                           marker_present=True))
        self.assertTrue(cmd.hold_w)
        cmd = ctl.observe(0.1, observe_obs("finish"))
        self.assertEqual(ctl.lap, 1)
        self.assertFalse(cmd.done)
        self.assertFalse(cmd.hold_w)
        # 仍处于同一 finish 相位不重复计圈
        ctl.observe(0.2, observe_obs("finish"))
        self.assertEqual(ctl.lap, 1)
        cmd = ctl.observe(0.3, observe_obs("racing"))
        self.assertTrue(cmd.hold_w)
        cmd = ctl.observe(0.4, observe_obs("finish"))
        self.assertEqual(ctl.lap, 2)
        self.assertTrue(cmd.done)
        self.assertFalse(cmd.desired_keys())
        # finish_crossed 边沿在 racing 相位也计圈
        ctl2 = race_rules.RaceController(laps=1)
        cmd = ctl2.observe(0.0, observe_obs("racing", finish_crossed=True))
        self.assertEqual(ctl2.lap, 1)
        self.assertTrue(cmd.done)
        self.assertFalse(cmd.desired_keys())
        with self.assertRaises(ValueError):
            race_rules.RaceController(laps=0)

    def test_result_parsing_and_claim_checks(self):
        texts = ["比赛结算", "成绩 01:23.45", "消耗 25", "奖励 25,000",
                 "剩余行程 235/240", "货币 5000", "领取奖励"]
        view = race_rules.parse_result_view(
            texts, score_label="成绩", cost_label="消耗", reward_label="奖励",
            travel_label="剩余行程", currency_label="货币", claim_text="领取奖励")
        self.assertEqual(view.score, "01:23.45")
        self.assertEqual(view.cost, 25)
        self.assertEqual(view.reward, 25000)
        self.assertEqual(view.travel, 235)
        self.assertEqual(view.currency, 5000)
        self.assertTrue(view.claim_visible)
        self.assertTrue(race_rules.check_claim(view).ok)
        missing_score = race_rules.parse_result_view(
            [text for text in texts if not text.startswith("成绩")],
            score_label="成绩", cost_label="消耗", reward_label="奖励",
            travel_label="剩余行程", currency_label="货币", claim_text="领取奖励")
        self.assertFalse(race_rules.check_claim(missing_score).ok)
        for field, value, needle in (
                ("cost", 30, "不符"), ("cost", None, "读不清"),
                ("reward", 0, "非正数"), ("reward", None, "读不清"),
                ("travel", 10, "不足"), ("travel", None, "读不清"),
                ("currency", None, "货币余额读不清")):
            broken = race_rules.RaceResultView(
                score="s", cost=25, reward=25000, travel=235, currency=5000,
                claim_visible=True)
            broken = race_rules.RaceResultView(**{**broken.__dict__, field: value})
            check = race_rules.check_claim(broken)
            self.assertFalse(check.ok, field)
            self.assertIn(needle, check.reason)
        no_claim = race_rules.RaceResultView(
            score="s", cost=25, reward=25000, travel=235, currency=5000,
            claim_visible=False)
        self.assertFalse(race_rules.check_claim(no_claim).ok)
        self.assertFalse(race_rules.check_claim(None).ok)
        # 回执：行程 -25 且货币 +奖励预览值
        before = race_rules.RaceResultView(
            score="s", cost=25, reward=25000, travel=235, currency=5000,
            claim_visible=True)
        after = race_rules.RaceResultView(
            score=None, cost=None, reward=None, travel=210, currency=30000)
        self.assertTrue(race_rules.verified_claim(before, after))
        wrong = race_rules.RaceResultView(travel=211, currency=30000)
        self.assertFalse(race_rules.verified_claim(before, wrong))
        self.assertFalse(race_rules.verified_claim(before, None))


class RaceFlowTest(unittest.TestCase):
    def make(self, overrides=None, state="start"):
        cfg = {RACE_ENABLE_KEY: True}
        cfg.update(STANDARD_LABELS)
        if overrides:
            cfg.update(overrides)
        task = FakeRace(cfg, state=state)
        task.target_finishes = int(cfg.get("Race Laps", 2))
        task.click_handlers["开始比赛"] = lambda t: setattr(t, "state", "countdown")
        return task

    def test_disabled_skips_without_input(self):
        task = FakeRace({}, state="start")
        task.run()
        self.assertTrue(task.has_log("未启用"))
        self.assertEqual(task.events, [])
        self.assertEqual(task.failures, [])

    def test_invalid_config_rejected_before_input(self):
        cases = [
            {"Race Track": "其他赛道"},
            {"Race Track": ""},
            {"Race Laps": 0},
            {"Race Claim Count": 11},
            {"Race Green Bar Region": "0.5,0.5,0.4,0.6"},
            {"Race Green Full Threshold": 0.2, "Race Green Release Threshold": 0.5},
        ]
        for override in cases:
            with self.subTest(override=override):
                task = self.make(override)
                with self.assertRaises(TaskDisabledException):
                    task._run_royal_race()
                self.assertEqual(task.failures[-1][1], "race_config_invalid")
                self.assertEqual(task.events, [])
                self.assertEqual(task.event_names("click"), [])
                self.assertEqual(task.event_names("down"), [])

    def test_track_name_missing_on_page_fails_without_input(self):
        task = self.make(state="start_no_track")
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_track_missing")
        self.assertEqual(task.event_names("click"), [])
        self.assertEqual(task.event_names("down"), [])

    def test_run_two_laps_no_claim_holds_and_releases_keys(self):
        task = self.make()
        summary = task._run_royal_race()
        self.assertIn("1 场 × 2 圈", summary)  # 只跑 1 场（每场 2 圈），不领奖
        self.assertIn("领取 0 次", summary)
        self.assertEqual(task.event_names("click"), ["开始比赛"])
        self.assertIn("w", task.event_names("down"))
        self.assertIn("shift", task.event_names("down"))
        self.assertIn("a", task.event_names("down"))
        # 结束时所有按下的键都已松开，且不点击领取/退出
        for key in ("w", "a", "d", "shift"):
            self.assertEqual(task.downs(key), task.ups(key), key)
        self.assertTrue(task.has_log("只跑不领"))
        self.assertEqual(task.failures, [])
        self.assertFalse(any(call[0] == "begin"
                             for call in task._claim_journal_override.calls))

    def test_green_region_disabled_or_marker_missing_or_low_no_shift(self):
        task = self.make({"Race Green Bar Region": ""})
        task._run_royal_race()
        self.assertNotIn("shift", task.event_names("down"))
        self.assertIn("w", task.event_names("down"))

        task = self.make()
        task.vision_marker = False
        task._run_royal_race()
        self.assertNotIn("shift", task.event_names("down"))

        task = self.make()
        task._race_vision_provider = None  # 无视觉提供者 → 标记未知，不猜加速
        task._run_royal_race()
        self.assertNotIn("shift", task.event_names("down"))

        task = self.make()
        task._frame = make_frame(0.4)
        task._run_royal_race()
        self.assertNotIn("shift", task.event_names("down"))

    def test_claim_once_verifies_balance_and_journal(self):
        task = self.make({"Race Claim Count": 1})

        def on_claim(t):
            t.travel -= race_rules.CLAIM_COST
            t.currency += t.result_reward
            t.state = "claim_done"

        task.click_handlers["领取奖励"] = on_claim
        summary = task._run_royal_race()
        self.assertIn("领取 1 次", summary)
        self.assertEqual(task.event_names("click"), ["开始比赛", "领取奖励"])
        calls = task._claim_journal_override.calls
        begins = [call for call in calls if call[0] == "begin"]
        confirms = [call for call in calls if call[0] == "confirm"]
        self.assertEqual(len(begins), 1)
        self.assertEqual(begins[0][1:3], ("royal_race", "claim_reward"))
        self.assertEqual(len(confirms), 1)
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("领取奖励核验通过"))

    def test_claim_two_times_restarts_between_races(self):
        task = self.make({"Race Claim Count": 2})

        def on_claim(t):
            t.travel -= race_rules.CLAIM_COST
            t.currency += t.result_reward
            t.state = "claim_done"

        def on_restart(t):
            t.finish_count = 0
            t.racing_obs = 0
            t.state = "countdown"

        task.click_handlers["领取奖励"] = on_claim
        task.click_handlers["重新挑战"] = on_restart
        summary = task._run_royal_race()
        self.assertIn("领取 2 次", summary)
        self.assertEqual(task.event_names("click"), [
            "开始比赛", "领取奖励", "重新挑战", "领取奖励"])
        begins = [call for call in task._claim_journal_override.calls if call[0] == "begin"]
        self.assertEqual(len(begins), 2)
        self.assertEqual(task.travel, 185)
        self.assertEqual(task.currency, 55000)

    def test_claim_precheck_failure_does_not_click_claim(self):
        task = self.make({"Race Claim Count": 1})
        task.result_cost = 30
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_claim_check_failed")
        self.assertEqual(task.event_names("click"), ["开始比赛"])
        self.assertFalse(any(call[0] == "begin"
                             for call in task._claim_journal_override.calls))

        task = self.make({"Race Claim Count": 1})
        task.config["Race Currency Label"] = ""  # 缺货币标签 → 无法核验回执，不领取
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_claim_check_failed")
        self.assertEqual(task.event_names("click"), ["开始比赛"])

    def test_claim_receipt_mismatch_marks_uncertain_and_fails(self):
        task = self.make({"Race Claim Count": 1, "Race Result Timeout": 0.02})
        task.click_handlers["领取奖励"] = lambda t: setattr(t, "state", "claim_done")
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_claim_verify_failed")
        self.assertEqual(task.event_names("click"), ["开始比赛", "领取奖励"])
        self.assertIsNotNone(task._claim_journal_override.pending)
        self.assertTrue(any(call[0] == "uncertain"
                            for call in task._claim_journal_override.calls))

    def test_restart_missing_or_stuck_fails(self):
        def on_claim(t):
            t.travel -= race_rules.CLAIM_COST
            t.currency += t.result_reward
            t.state = "claim_done"

        task = self.make({"Race Claim Count": 2})
        task.click_handlers["领取奖励"] = on_claim
        task.config["Race Restart Text"] = ""
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_restart_text_missing")

        task = self.make({"Race Claim Count": 2, "Race Result Timeout": 0.02})
        task.click_handlers["领取奖励"] = on_claim
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_restart_failed")
        clicks = task.event_names("click")
        self.assertEqual(clicks, ["开始比赛", "领取奖励", "重新挑战"])

    def test_start_stuck_no_second_click(self):
        task = self.make({"Race Lap Timeout": 0.5})
        task.click_handlers["开始比赛"] = lambda t: None
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_start_stuck")
        self.assertEqual(task.event_names("click"), ["开始比赛"])

    def test_lap_timeout_without_countdown_finish(self):
        task = self.make({"Race Lap Timeout": 0.03}, state="loading")
        task.state = "start"
        task.click_handlers["开始比赛"] = lambda t: setattr(t, "state", "loading")
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_lap_timeout")
        self.assertEqual(task.event_names("click"), ["开始比赛"])

    def test_exit_configured_success_and_failure(self):
        cfg = {"Race Exit Text": "退出比赛"}
        task = self.make(cfg)

        def on_exit(t):
            t.state = "world_final"

        task.click_handlers["退出比赛"] = on_exit
        task.main_world_ok = True
        task._run_royal_race()
        self.assertEqual(task.wait_main_world_calls, 1)
        self.assertIn("退出比赛", task.event_names("click"))
        self.assertTrue(task.has_log("已确认回到主世界"))

        task = self.make(cfg)
        task.click_handlers["退出比赛"] = on_exit
        task.main_world_ok = False
        with self.assertRaises(TaskDisabledException):
            task._run_royal_race()
        self.assertEqual(task.failures[-1][1], "race_exit_not_main_world")

    def test_exit_unconfigured_stops_at_result_without_input(self):
        task = self.make()
        summary = task._run_royal_race()
        self.assertIn("领取 0 次", summary)
        self.assertEqual(task.wait_main_world_calls, 0)
        self.assertTrue(task.has_log("请手动返回大世界"))
        self.assertNotIn("退出比赛", task.event_names("click"))


class RaceTaskMetadataTest(unittest.TestCase):
    @staticmethod
    def fake_base_init(self, *args, **kwargs):
        self.default_config = {}
        self.config = {}
        self.config_description = {}
        self.info = {}
        self._enabled = False
        self.name = ""
        self.description = ""
        self.icon = None
        self.group_name = None
        self.visible = True
        self.logger = mock.Mock()

    def test_task_metadata_and_defaults(self):
        with mock.patch.object(BaseTask, "__init__", self.fake_base_init):
            task = RoyalRaceFlowTask()
        self.assertEqual(task.name, "皇家骑术竞技赛")
        self.assertTrue(task.description)
        self.assertTrue(task.icon)
        self.assertEqual(task.group_name, "骨架")
        # 2026-12-21：任务页可见（常驻触发任务/手动赛前页任务），默认开关仍关闭且未实机验证
        self.assertTrue(task.visible)
        self.assertFalse(task.default_config[RACE_ENABLE_KEY])
        self.assertEqual(task.default_config["Race Track"], "白日大道教堂北区")
        self.assertEqual(task.default_config["Race Laps"], 2)
        self.assertEqual(task.default_config["Race Claim Count"], 0)
        self.assertEqual(task.default_config["Race Restart Text"], "重新挑战")
        self.assertEqual(task.default_config["Race Green Bar Region"], "")
        self.assertEqual(RoyalRaceFlowTask.evidence, EvidenceLevel.PLANNED)


if __name__ == "__main__":
    unittest.main()
