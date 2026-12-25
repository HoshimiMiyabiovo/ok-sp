"""希尔伯特旅馆规则与流程离线测试（不连真实窗口/OCR，全部假帧/假 OCR）。

覆盖：hotel_rules 纯逻辑 + HotelFlowMixin 页面流转（假 OCR 序列状态机、假点击/按键、
ActionJournal 账本、失败取证路径）。所有文案/坐标为测试假数据或参考值，不代表实机验证。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from tasks import hotel_rules
from tasks.combat.base_task import BaseCombatTask
from tasks.framework.evidence import EvidenceLevel
from tasks.framework.journal import PendingOperationError
from tasks.hotel import (
    HOTEL_DEFAULT_CONFIG,
    HOTEL_ENABLE_KEY,
    HilbertHotelFlowTask,
)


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


def box(name, x=100, y=200, width=120, height=32):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def prompt_boxes(text="开启战斗"):
    # F 键帽在左同一行 + 交互文案在右（1920x1080 下半屏，模拟实机布局）
    return [box("F", x=600, y=600, width=30, height=30),
            box(text, x=640, y=601, width=150, height=28)]


class FakeHotel(HilbertHotelFlowTask):
    """绕过 BaseTask.__init__，用状态页模拟 OCR/点击/按键（离线）。"""

    def __init__(self, config=None, pages=None, state="world", main_world=None):
        self.config = dict(HOTEL_DEFAULT_CONFIG)
        if config:
            self.config.update(config)
        self._executor = FakeExecutor()
        self.logs = []
        self.events = []
        self.failures = []
        self._claim_journal_override = FakeJournal()
        self._frame = SimpleNamespace(shape=(1080, 1920, 3))
        self.pages = dict(pages or {})
        self.state = state
        self.main_world = set(main_world or ("world", "world_final"))
        self.click_handlers = {}
        self.key_handlers = {}
        self.combat_handler = None
        self.move_handler = None
        self.incentive_balance = None
        self._hotel_combat_runner = self._fake_combat
        self._hotel_balance_reader = lambda: self.incentive_balance
        self._hotel_card_rounds = 0
        self._hotel_entry_clicked = False
        self._hotel_combat_f_pending = False
        self._hotel_combat_f_retries = 0
        self._hotel_combat_count = 0
        self._hotel_doors_passed = 0
        self._hotel_incentive_spent = 0
        self._hotel_incentive_claims = 0
        self._hotel_approach_left = 12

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
        self.events.append(("sleep", round(float(seconds), 3)))

    def _ensure_foreground(self):
        return None

    def _foreground_frame(self):
        return None

    def _hotel_on_main_world(self):
        return self.state in self.main_world

    def _hotel_capture_boxes(self):
        items = self.pages.get(self.state, [])
        result = []
        x = 120
        for item in items:
            if hasattr(item, "name"):
                result.append(item)
            else:
                result.append(box(str(item), x=x, y=300))
                x += 160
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
        handler = self.key_handlers.get(key)
        if callable(handler):
            handler(self)

    def send_key_down(self, key, after_sleep=0, **kwargs):
        self.events.append(("down", key))
        handler = self.key_handlers.get(key)
        if callable(handler):
            handler(self)

    def send_key_up(self, key, after_sleep=0, **kwargs):
        self.events.append(("up", key))

    def move_mouse_relative(self, dx, dy=0):
        self.events.append(("move", dx, dy))
        if callable(self.move_handler):
            self.move_handler(self, dx, dy)

    def _fake_combat(self):
        self.events.append(("combat",))
        if callable(self.combat_handler):
            return self.combat_handler(self)
        return True

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((reason, screenshot_name))
        self.logs.append(str(reason))
        raise TaskDisabledException(reason)

    def event_names(self, kind):
        return [item[1] if len(item) > 1 else kind for item in self.events if item[0] == kind]

    def clear_events(self):
        self.events = []


class HotelRulesTest(unittest.TestCase):
    def test_classify_page_variants(self):
        cases = [
            (["点击空白区域关闭"], "notice"),
            (["获得礼宾卡", "点击空白区域关闭"], "notice"),
            (["退房离店"], "checkout"),
            (["退出", "重新挑战"], "result"),
            (["登记入住", "终止并结算"], "entry"),
            (["续订客房"], "entry"),
            (["催化剂选择"], "cards"),
            (["纪念品选择"], "cards"),
            (["补给商店出口"], "manual"),
            (["随机事件"], "manual"),
            (["教学提示"], "manual"),
            (["已通关，请手动结算"], "manual"),
            (["住宿激励"], "incentive"),
            (["普通战斗", "困难战斗"], "doors"),
            (["与目标交互后开启战斗"], "combat"),
            (["无关文字"], "unknown"),
        ]
        for texts, expected in cases:
            with self.subTest(texts=texts):
                self.assertEqual(hotel_rules.classify_page(texts), expected)
        self.assertEqual(
            hotel_rules.classify_page(["自定义停止"], extra_manual=("自定义停止",)), "manual")

    def test_entry_exact_and_conflict(self):
        choice, reason = hotel_rules.decide_entry(["终止并结算"])
        self.assertIsNone(choice)
        self.assertIn("未识别到入口", reason)
        choice, _ = hotel_rules.decide_entry(["登 记 入 住", "终止并结算"])
        self.assertEqual(choice, "登记入住")
        choice, _ = hotel_rules.decide_entry(["登记入住", "续订客房"])
        self.assertIsNone(choice)
        choice, _ = hotel_rules.decide_entry(["登记入住", "续订客房"], preferred="续订客房")
        self.assertEqual(choice, "续订客房")
        choice, _ = hotel_rules.decide_entry(["登记入住"], preferred="续订客房")
        self.assertIsNone(choice)
        choice, _ = hotel_rules.decide_entry(["登记入住"], preferred="非法")
        self.assertIsNone(choice)

    def test_level_and_difficulty_rules(self):
        self.assertEqual(hotel_rules.normalize_level("辉煌岁月"), "辉煌岁月")
        self.assertEqual(hotel_rules.normalize_level(""), "")
        self.assertIsNone(hotel_rules.normalize_level("不存在"))
        self.assertEqual(hotel_rules.normalize_level("窃语与秘辛"), "窃语与秘辛")
        self.assertEqual(hotel_rules.normalize_level("摩登时代"), "摩登时代")
        self.assertEqual(hotel_rules.normalize_difficulty("4"), "IV")
        self.assertEqual(hotel_rules.normalize_difficulty("Ⅱ"), "II")
        self.assertEqual(hotel_rules.normalize_difficulty("v"), "V")
        self.assertIsNone(hotel_rules.normalize_difficulty("VI"))
        self.assertTrue(hotel_rules.level_choice_valid(["关卡：辉煌岁月"], "辉煌岁月"))
        self.assertFalse(hotel_rules.level_choice_valid(["关卡：辉煌岁月"], "摩登时代"))
        self.assertTrue(hotel_rules.difficulty_choice_valid(["难度 IV"], "IV"))
        self.assertFalse(hotel_rules.difficulty_choice_valid(["难度 IV"], "I"))
        self.assertFalse(hotel_rules.difficulty_choice_valid(["难度 IV"], "V"))
        self.assertTrue(hotel_rules.difficulty_choice_valid(["难度II"], "II"))

    def test_team_decision(self):
        self.assertEqual(hotel_rules.team_decision("keep", []), ("keep", ""))
        self.assertEqual(hotel_rules.team_decision("", []), ("keep", ""))
        action, reason = hotel_rules.team_decision("2", ["队伍2"], "")
        self.assertIsNone(action)
        self.assertIn("Hotel Team Option Text", reason)
        self.assertEqual(hotel_rules.team_decision("2", ["选择队伍2"], "队伍2"), ("select", "队伍2"))
        action, _ = hotel_rules.team_decision("2", ["队伍1"], "队伍2")
        self.assertIsNone(action)
        action, _ = hotel_rules.team_decision("9", [], "队伍2")
        self.assertIsNone(action)

    def test_card_rounds_and_title(self):
        self.assertEqual(hotel_rules.card_page_title(["催化剂选择"]), "催化剂选择")
        self.assertEqual(hotel_rules.card_page_title(["无关"]), "")
        for rounds in range(0, 7):
            self.assertTrue(hotel_rules.card_rounds_open(rounds))
        self.assertFalse(hotel_rules.card_rounds_open(7))
        self.assertFalse(hotel_rules.card_rounds_open(0, max_rounds=0))
        self.assertFalse(hotel_rules.card_rounds_open(-1))

    def test_door_priority_and_approach_helpers(self):
        self.assertEqual(hotel_rules.choose_door(["困难战斗", "普通战斗"]), ("normal", ""))
        self.assertEqual(hotel_rules.choose_door(["首领战斗", "困难战斗"]), ("hard", ""))
        self.assertEqual(hotel_rules.choose_door(["首领战斗"]), ("final", ""))
        choice, _ = hotel_rules.choose_door(["补给商店"])
        self.assertIsNone(choice)
        choice, _ = hotel_rules.choose_door([])
        self.assertIsNone(choice)
        self.assertEqual(hotel_rules.approach_action(100, 1920), "turn_left")
        self.assertEqual(hotel_rules.approach_action(800, 1920), "turn_left")
        self.assertEqual(hotel_rules.approach_action(960, 1920), "forward")
        self.assertEqual(hotel_rules.approach_action(1500, 1920), "turn_right")
        self.assertEqual(hotel_rules.approach_action(None, 1920), "unknown")
        self.assertEqual(hotel_rules.recovery_steps(0), ("s", "a"))
        self.assertEqual(hotel_rules.recovery_steps(1), ("s", "d"))
        self.assertEqual(hotel_rules.recovery_steps(-1), ())

    def test_incentive_budget_drops_and_decision(self):
        self.assertEqual(hotel_rules.validate_incentive_budget(60), 60)
        self.assertEqual(hotel_rules.validate_incentive_budget("120"), 120)
        self.assertIsNone(hotel_rules.validate_incentive_budget(90))
        self.assertIsNone(hotel_rules.validate_incentive_budget(0))
        self.assertEqual(hotel_rules.parse_drop_list(""), ())
        self.assertEqual(hotel_rules.parse_drop_list("掉落A,掉落B"), ("掉落A", "掉落B"))
        self.assertIsNone(hotel_rules.parse_drop_list("掉落A,掉落A"))
        self.assertIsNone(hotel_rules.parse_drop_list("A,B,C"))
        self.assertEqual(hotel_rules.incentive_decision(120, 130, True), ("claim", 2, ""))
        self.assertEqual(hotel_rules.incentive_decision(120, 100, True), ("claim", 1, ""))
        self.assertEqual(hotel_rules.incentive_decision(60, 200, True), ("claim", 1, ""))
        self.assertEqual(hotel_rules.incentive_decision(120, 130, False), ("claim", 1, ""))
        self.assertEqual(hotel_rules.incentive_decision(60, 10, True)[0], "skip")
        self.assertEqual(hotel_rules.incentive_decision(60, None, True)[0], "unknown")
        self.assertEqual(hotel_rules.incentive_decision(0, 200, True)[0], "skip")
        self.assertEqual(hotel_rules.incentive_budget_after(120, 2), 0)
        self.assertEqual(hotel_rules.incentive_budget_after(120, 1), 60)
        self.assertIsNone(hotel_rules.incentive_budget_after(60, 2))
        self.assertEqual(hotel_rules.incentive_cost(2), 120)
        self.assertIsNone(hotel_rules.incentive_cost(3))
        self.assertTrue(hotel_rules.incentive_selection_ok(
            ["掉落A", "掉落B", "已选 2/2"], ("掉落A", "掉落B")))
        self.assertFalse(hotel_rules.incentive_selection_ok(
            ["掉落A", "掉落B"], ("掉落A", "掉落B")))
        self.assertFalse(hotel_rules.incentive_selection_ok(
            ["掉落A", "2/2"], ("掉落A", "掉落B")))
        self.assertTrue(hotel_rules.incentive_selection_ok([], ()))
        self.assertTrue(hotel_rules.incentive_receipt_ok(["领取成功"], "领取成功"))
        self.assertFalse(hotel_rules.incentive_receipt_ok(["x"], ""))

    def test_result_page_ready_and_fractions(self):
        self.assertTrue(hotel_rules.result_page_ready(["退出", "重新挑战"]))
        self.assertFalse(hotel_rules.result_page_ready(["退出", "退出历练"]))
        self.assertEqual(hotel_rules.parse_fractions(["击败所有敌人 8/8", "12/12"]),
                         [(8, 8), (12, 12)])
        self.assertEqual(hotel_rules.parse_fractions(["13/12", "x"]), [])


class HotelFlowTest(unittest.TestCase):
    def make(self, config=None, pages=None, state="world", main_world=None):
        settings = {HOTEL_ENABLE_KEY: True}
        if config:
            settings.update(config)
        task = FakeHotel(settings, pages=pages, state=state, main_world=main_world)
        return task

    def test_disabled_skips_without_input(self):
        task = FakeHotel({}, pages={"world": []})
        result = task._run_hilbert_hotel()
        self.assertIn("未启用", result)
        self.assertEqual(task.events, [])
        self.assertEqual(task.failures, [])

    def test_invalid_config_rejected_before_input(self):
        cases = [
            {"Hotel Level": "不存在"},
            {"Hotel Difficulty": "VI"},
            {"Hotel Team": "9"},
            {"Hotel Team": "2"},
            {"Hotel Entry Preference": "非法入口"},
            {"Hotel Card Point": ""},
            {"Hotel Claim Incentive": True, "Hotel Incentive Budget": 90},
            {"Hotel Claim Incentive": True, "Hotel Incentive Drops": "A,B,C"},
            {"Hotel Claim Incentive": True, "Hotel Incentive Drops": "A,A"},
        ]
        for override in cases:
            with self.subTest(override=override):
                cfg = {HOTEL_ENABLE_KEY: True}
                cfg.update(override)
                task = FakeHotel(cfg)
                with self.assertRaises(TaskDisabledException):
                    task._run_hilbert_hotel()
                self.assertTrue(any(name == "hotel_config_invalid"
                                    for _, name in task.failures))
                self.assertEqual(task.events, [])
                self.assertEqual(task.event_names("click"), [])

    def test_navigation_from_world_click_sequence(self):
        task = self.make(pages={
            "esc_menu": ["城中动向"],
            "business": ["万能事务"],
            "hotel_select": ["希尔伯特旅馆"],
            "map": ["快速移动"],
            "world_after": [],
        }, state="world")
        task.click_handlers.update({
            "城中动向": lambda t: setattr(t, "state", "business"),
            "万能事务": lambda t: setattr(t, "state", "hotel_select"),
            "希尔伯特旅馆": lambda t: setattr(t, "state", "map"),
            "快速移动": lambda t: setattr(t, "state", "world_after"),
        })
        task.key_handlers["esc"] = lambda t: setattr(t, "state", "esc_menu")
        settings = task._hotel_validate_settings()
        task._hotel_navigate_from_world(settings)
        self.assertEqual(task.event_names("click"),
                         ["城中动向", "万能事务", "希尔伯特旅馆", "快速移动"])
        self.assertEqual(task.state, "world_after")
        self.assertNotIn("f", task.event_names("key"))

    def test_navigation_go_only_fails_without_clicking(self):
        task = self.make(pages={
            "esc_menu": ["城中动向"],
            "business": ["万能事务"],
            "hotel_select": ["希尔伯特旅馆"],
            "map": ["前往", "追踪"],
        }, state="world")
        task.key_handlers["esc"] = lambda t: setattr(t, "state", "esc_menu")
        task.click_handlers.update({
            "城中动向": lambda t: setattr(t, "state", "business"),
            "万能事务": lambda t: setattr(t, "state", "hotel_select"),
            "希尔伯特旅馆": lambda t: setattr(t, "state", "map"),
        })
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_navigate_from_world(settings)
        self.assertEqual(task.failures[-1][1], "hotel_nav_quick_move_missing")
        self.assertEqual(task.event_names("click"),
                         ["城中动向", "万能事务", "希尔伯特旅馆"])

    def test_entry_clicks_once_and_confirms_journal(self):
        task = self.make(
            config={"Hotel Level": "辉煌岁月", "Hotel Difficulty": "IV",
                    "Hotel Claim Incentive": True, "Hotel Incentive Drops": "掉落A,掉落B"},
            pages={"entry": ["登记入住", "辉煌岁月", "难度 IV", "掉落A", "掉落B", "2/2"],
                   "cards": ["催化剂选择"]},
            state="entry",
        )
        task.click_handlers["登记入住"] = lambda t: setattr(t, "state", "cards")
        settings = task._hotel_validate_settings()
        snap = task._hotel_observe()
        self.assertEqual(snap.kind, "entry")
        task._hotel_handle_entry(snap, settings)
        self.assertEqual(task.event_names("click"), ["登记入住"])
        self.assertTrue(task._hotel_entry_clicked)
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0][:3], ("begin", "hotel", "enter_hotel"))
        self.assertEqual(calls[1][0], "confirm")
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_entry(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_entry_stuck")
        self.assertEqual(task.event_names("click"), ["登记入住"])

    def test_entry_conflict_or_mismatch_or_drops_fail_before_click(self):
        cases = [
            ({"Hotel Entry Preference": ""}, ["登记入住", "续订客房"], "hotel_entry_ambiguous"),
            ({"Hotel Level": "摩登时代"}, ["登记入住", "辉煌岁月"], "hotel_level_mismatch"),
            ({"Hotel Difficulty": "V"}, ["登记入住", "难度 IV"], "hotel_difficulty_mismatch"),
        ]
        for cfg, texts, shot in cases:
            with self.subTest(cfg=cfg):
                task = self.make(config=cfg, pages={"entry": texts}, state="entry")
                settings = task._hotel_validate_settings()
                with self.assertRaises(TaskDisabledException):
                    task._hotel_handle_entry(task._hotel_observe(), settings)
                self.assertEqual(task.failures[-1][1], shot)
                self.assertEqual(task.event_names("click"), [])
        task = self.make(
            config={"Hotel Claim Incentive": True, "Hotel Incentive Drops": "掉落A,掉落B"},
            pages={"entry": ["登记入住", "掉落A", "2/2"]}, state="entry")
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_entry(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_drops_unverified")
        self.assertEqual(task.event_names("click"), [])

    def test_entry_team_option_clicked_before_entry(self):
        task = self.make(
            config={"Hotel Team": "2", "Hotel Team Option Text": "队伍2"},
            pages={"entry": ["登记入住", "队伍2"], "cards": ["纪念品选择"]},
            state="entry")
        task.click_handlers.update({
            "登记入住": lambda t: setattr(t, "state", "cards"),
        })
        settings = task._hotel_validate_settings()
        task._hotel_handle_entry(task._hotel_observe(), settings)
        self.assertEqual(task.event_names("click"), ["队伍2", "登记入住"])

    def test_cards_click_middle_wait_then_f_and_limit_seven(self):
        task = self.make(
            config={"Hotel Card Pick Delay": 0.5, "Hotel Card Confirm Wait": 3.0},
            pages={"cards": ["催化剂选择"]}, state="cards")
        settings = task._hotel_validate_settings()
        task._hotel_handle_cards(task._hotel_observe(), settings)
        self.assertEqual(task.event_names("click"), ["hotel_card_middle"])
        self.assertEqual(task.event_names("key"), ["f"])
        sleeps = [item[1] for item in task.events if item[0] == "sleep"]
        self.assertIn(0.5, sleeps)
        self.assertIn(3.0, sleeps)
        self.assertEqual(task._hotel_card_rounds, 1)
        task._hotel_card_rounds = hotel_rules.MAX_CARD_ROUNDS
        task.clear_events()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_cards(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_cards_exhausted")
        self.assertEqual(task.events, [])

    def test_cards_page_change_after_click_skips_f(self):
        task = self.make(
            pages={"cards": ["催化剂选择"], "combat": ["与目标交互后开启战斗"]},
            state="cards")
        task.click_handlers["hotel_card_middle"] = lambda t: setattr(t, "state", "combat")
        settings = task._hotel_validate_settings()
        task._hotel_handle_cards(task._hotel_observe(), settings)
        self.assertEqual(task.event_names("click"), ["hotel_card_middle"])
        self.assertNotIn("f", task.event_names("key"))
        self.assertEqual(task._hotel_card_rounds, 0)

    def test_notice_clicks_close_hint_without_f(self):
        task = self.make(pages={"notice": ["获得礼宾卡", "点击空白区域关闭"]}, state="notice")
        snap = task._hotel_observe()
        self.assertEqual(snap.kind, "notice")
        task._hotel_dismiss_notice(snap)
        self.assertEqual(task.event_names("click"), ["点击空白区域关闭"])
        self.assertNotIn("f", task.event_names("key"))

    def test_manual_stops_hand_over_without_input(self):
        for texts in (["补给商店出口"], ["随机事件"], ["教学弹窗"]):
            with self.subTest(texts=texts):
                task = self.make(pages={"manual": texts}, state="manual")
                with self.assertRaises(TaskDisabledException):
                    task._run_hilbert_hotel()
                self.assertEqual(task.failures[-1][1], "hotel_manual_handover")
                self.assertEqual(task.events, [])
        task = self.make(config={"Hotel Manual Stop Texts": "自定义停止"},
                         pages={"manual": ["自定义停止"]}, state="manual")
        self.assertEqual(task._hotel_observe().kind, "manual")

    def test_combat_prompt_presses_f_once_then_callback(self):
        task = self.make(
            pages={"combat": prompt_boxes(), "cards": ["催化剂选择"]}, state="combat")
        task.combat_handler = lambda t: setattr(t, "state", "cards")
        snap = task._hotel_observe()
        self.assertEqual(snap.kind, "combat")
        self.assertTrue(task._hotel_handle_combat_prompt(snap))
        self.assertEqual(task.event_names("key"), ["f"])
        self.assertEqual(task.event_names("combat"), ["combat"])
        self.assertEqual(task._hotel_combat_count, 1)
        self.assertEqual(task.state, "cards")
        task.clear_events()
        objective_only = self.make(pages={"combat": ["与目标交互后开启战斗"]}, state="combat")
        snap2 = objective_only._hotel_observe()
        self.assertEqual(snap2.kind, "combat")
        self.assertFalse(objective_only._hotel_handle_combat_prompt(snap2))
        self.assertEqual(objective_only.event_names("key"), [])

    def test_combat_prompt_stuck_retries_once_then_fails(self):
        task = self.make(pages={"combat": prompt_boxes()}, state="combat")
        snap = task._hotel_observe()
        self.assertTrue(task._hotel_handle_combat_prompt(snap))
        self.assertTrue(task._hotel_handle_combat_prompt(task._hotel_observe()))
        self.assertEqual(task.event_names("key"), ["f", "f"])
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_combat_prompt(task._hotel_observe())
        self.assertEqual(task.failures[-1][1], "hotel_combat_prompt_stuck")
        self.assertEqual(task.event_names("key"), ["f", "f"])

    def test_approach_hourglass_steps_and_fail(self):
        task = self.make(pages={"world": []}, state="world")
        settings = task._hotel_validate_settings()
        settings["approach_max_steps"] = 2
        task._hotel_approach_left = 2
        snap = task._hotel_observe()
        task._hotel_approach_once(snap, settings)
        task._hotel_approach_once(snap, settings)
        self.assertEqual(task.event_names("down"), ["w", "w"])
        self.assertEqual(task.event_names("up"), ["w", "w"])
        with self.assertRaises(TaskDisabledException):
            task._hotel_approach_once(snap, settings)
        self.assertEqual(task.failures[-1][1], "hotel_approach_failed")

    def test_door_turn_steers_to_normal_door_not_f(self):
        door_boxes = [box("困难战斗", x=1000, y=300, width=160, height=30),
                      box("普通战斗", x=100, y=300, width=80, height=30)]
        task = self.make(pages={"doors": door_boxes, "cards": ["催化剂选择"]},
                         state="doors")
        task.move_handler = lambda t, dx, dy: setattr(t, "state", "cards")
        settings = task._hotel_validate_settings()
        task._hotel_walk_door(settings)
        moves = [item for item in task.events if item[0] == "move"]
        self.assertEqual(moves, [("move", -260, 0)])
        self.assertNotIn("f", task.event_names("key"))
        self.assertEqual(task._hotel_doors_passed, 1)

    def test_door_blocked_backs_and_strafes_then_fails(self):
        door_boxes = [box("普通战斗", x=880, y=300, width=160, height=30)]
        task = self.make(pages={"doors": door_boxes}, state="doors")
        settings = task._hotel_validate_settings()
        settings["door_max_steps"] = 2
        settings["door_max_retries"] = 2
        with self.assertRaises(TaskDisabledException):
            task._hotel_walk_door(settings)
        self.assertEqual(task.failures[-1][1], "hotel_door_blocked")
        downs = task.event_names("down")
        self.assertEqual(downs.count("w"), 6)
        self.assertEqual(downs.count("s"), 2)
        self.assertEqual(downs.count("a"), 1)
        self.assertEqual(downs.count("d"), 1)
        self.assertNotIn("f", task.event_names("key"))

    def test_incentive_claim_double_and_single_budget(self):
        for balance, expected_mult, expected_cost in ((150, 2, 120), (100, 1, 60)):
            with self.subTest(balance=balance):
                task = self.make(
                    config={
                        "Hotel Claim Incentive": True,
                        "Hotel Incentive Budget": 120,
                        "Hotel Incentive Claim Text": "领取",
                        "Hotel Incentive Receipt Text": "发放回执",
                    },
                    pages={"incentive": ["住宿激励", "领取"],
                           "incentive_done": ["发放回执"]},
                    state="incentive")
                task.incentive_balance = balance
                task.click_handlers["领取"] = lambda t: setattr(t, "state", "incentive_done")
                settings = task._hotel_validate_settings()
                snap = task._hotel_observe()
                self.assertEqual(snap.kind, "incentive")
                task._hotel_handle_incentive(snap, settings)
                self.assertEqual(task.event_names("click"), ["领取"])
                self.assertEqual(task._hotel_incentive_spent, expected_cost)
                self.assertEqual(task._hotel_incentive_claims, 1)
                self.assertTrue(task.has_log("x%d" % expected_mult))
                calls = task._claim_journal_override.calls
                self.assertEqual(calls[0][:3], ("begin", "hotel", "claim_incentive"))
                self.assertEqual(calls[1][0], "confirm")

    def test_incentive_gating_and_receipt_failure(self):
        base = {
            "Hotel Claim Incentive": True,
            "Hotel Incentive Budget": 60,
            "Hotel Incentive Claim Text": "领取",
            "Hotel Incentive Receipt Text": "发放回执",
        }
        task = self.make(config=dict(base, **{"Hotel Claim Incentive": False}),
                         pages={"incentive": ["住宿激励", "领取"]}, state="incentive")
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_incentive(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_incentive_disabled")
        self.assertEqual(task.event_names("click"), [])

        task = self.make(config=base, pages={"incentive": ["住宿激励", "领取"]},
                         state="incentive")
        task.incentive_balance = None
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_incentive(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_incentive_skipped")
        self.assertEqual(task.event_names("click"), [])

        for override, shot in (
                ({"Hotel Incentive Claim Text": ""}, "hotel_incentive_text_missing"),
                ({"Hotel Incentive Receipt Text": ""}, "hotel_incentive_text_missing")):
            with self.subTest(override=override):
                task = self.make(config=dict(base, **override),
                                 pages={"incentive": ["住宿激励", "领取"]}, state="incentive")
                task.incentive_balance = 200
                settings = task._hotel_validate_settings()
                with self.assertRaises(TaskDisabledException):
                    task._hotel_handle_incentive(task._hotel_observe(), settings)
                self.assertEqual(task.failures[-1][1], shot)
                self.assertEqual(task.event_names("click"), [])

        task = self.make(config=base, pages={"incentive": ["住宿激励", "领取"]},
                         state="incentive")
        task.incentive_balance = 200
        settings = task._hotel_validate_settings()
        settings["wait_timeout"] = 0.01
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_incentive(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_incentive_unverified")
        self.assertEqual(task.event_names("click"), ["领取"])
        self.assertEqual(task._hotel_incentive_spent, 60)
        self.assertTrue(any(call[0] == "uncertain"
                            for call in task._claim_journal_override.calls))

    def test_checkout_press_f_click_exit_and_confirm_world(self):
        task = self.make(pages={
            "checkout": ["退房离店"],
            "result": ["退出", "重新挑战"],
            "world_final": [],
        }, state="checkout", main_world={"world_final"})
        task.key_handlers["f"] = lambda t: setattr(t, "state", "result") if t.state == "checkout" else None
        task.click_handlers["退出"] = lambda t: setattr(t, "state", "world_final")
        settings = task._hotel_validate_settings()
        result = task._hotel_checkout(settings, task._hotel_observe())
        self.assertIn("主世界", result)
        self.assertEqual(task.event_names("key"), ["f"])
        self.assertEqual(task.event_names("click"), ["退出"])
        calls = task._claim_journal_override.calls
        begins = [c for c in calls if c[0] == "begin"]
        confirms = [c for c in calls if c[0] == "confirm"]
        self.assertEqual(len(begins), 1)
        self.assertEqual(begins[0][2], "checkout_exit")
        self.assertEqual(len(confirms), 1)

    def test_checkout_result_page_direct_and_stuck(self):
        task = self.make(pages={"result": ["退出", "重新挑战"], "world_final": []},
                         state="result", main_world={"world_final"})
        task.click_handlers["退出"] = lambda t: setattr(t, "state", "world_final")
        settings = task._hotel_validate_settings()
        task._hotel_checkout(settings, task._hotel_observe())
        self.assertEqual(task.event_names("click"), ["退出"])
        self.assertNotIn("f", task.event_names("key"))

        task2 = self.make(pages={"result": ["退出", "重新挑战"]}, state="result",
                          main_world=set())
        settings2 = task2._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task2._hotel_checkout(settings2, task2._hotel_observe())
        self.assertEqual(task2.failures[-1][1], "hotel_exit_stuck")
        self.assertEqual(task2.event_names("click"), ["退出"])

    def test_checkout_timeout_keeps_pending_and_no_repeat_f(self):
        task = self.make(pages={"checkout": ["退房离店"]}, state="checkout", main_world=set())
        settings = task._hotel_validate_settings()
        settings["exit_timeout"] = 0.01
        with self.assertRaises(TaskDisabledException):
            task._hotel_checkout(settings, task._hotel_observe())
        self.assertEqual(task.failures[-1][1], "hotel_exit_timeout")
        self.assertEqual(task.event_names("key"), ["f"])
        self.assertIsNotNone(task._claim_journal_override.pending)
        self.assertTrue(any(call[0] == "uncertain"
                            for call in task._claim_journal_override.calls))

    def test_full_run_state_machine_offline(self):
        door_boxes = [box("普通战斗", x=880, y=300, width=160, height=30)]
        pages = {
            "esc_menu": ["城中动向"],
            "business": ["万能事务"],
            "hotel_select": ["希尔伯特旅馆"],
            "map": ["快速移动"],
            "near_hourglass": [],
            "entry": ["登记入住"],
            "combat": prompt_boxes(),
            "cards": ["催化剂选择"],
            "doors": door_boxes,
            "checkout": ["退房离店"],
            "result": ["退出", "重新挑战"],
            "world_final": [],
        }
        task = self.make(pages=pages, state="world",
                         main_world={"world", "near_hourglass", "world_final"})
        task.click_handlers.update({
            "城中动向": lambda t: setattr(t, "state", "business"),
            "万能事务": lambda t: setattr(t, "state", "hotel_select"),
            "希尔伯特旅馆": lambda t: setattr(t, "state", "map"),
            "快速移动": lambda t: setattr(t, "state", "near_hourglass"),
            "登记入住": lambda t: setattr(t, "state", "combat"),
            "退出": lambda t: setattr(t, "state", "world_final"),
        })

        def on_key(t, key):
            if key == "esc" and t.state == "world":
                t.state = "esc_menu"
            elif key == "w":
                if t.state == "near_hourglass":
                    t.state = "entry"
                elif t.state == "doors":
                    t.state = "checkout"
            elif key == "f":
                if t.state == "cards":
                    t.state = "doors"
                elif t.state == "checkout":
                    t.state = "result"

        for key in ("esc", "w", "f"):
            task.key_handlers[key] = (lambda k: lambda t: on_key(t, k))(key)
        task.combat_handler = lambda t: setattr(t, "state", "cards")
        summary = task._run_hilbert_hotel()
        self.assertIn("已退房并返回主世界", summary)
        self.assertIn("选卡 1 次", summary)
        self.assertIn("战斗 1 次", summary)
        self.assertIn("过门 1 次", summary)
        clicks = task.event_names("click")
        self.assertEqual(clicks, [
            "城中动向", "万能事务", "希尔伯特旅馆", "快速移动",
            "登记入住", "hotel_card_middle", "退出"])
        self.assertIn("f", task.event_names("key"))
        self.assertEqual(task.failures, [])
        begins = [c for c in task._claim_journal_override.calls if c[0] == "begin"]
        confirms = [c for c in task._claim_journal_override.calls if c[0] == "confirm"]
        self.assertEqual([b[2] for b in begins], ["enter_hotel", "checkout_exit"])
        self.assertEqual(len(confirms), 2)
        self.assertIsNone(task._claim_journal_override.pending)


class HotelTaskMetadataTest(unittest.TestCase):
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

    def test_task_metadata_defaults_and_combat_inheritance(self):
        with mock.patch.object(BaseTask, "__init__", self.fake_base_init):
            task = HilbertHotelFlowTask()
        self.assertEqual(task.name, "希尔伯特旅馆")
        self.assertTrue(task.description)
        self.assertTrue(task.icon)
        self.assertEqual(task.group_name, "活动")
        self.assertFalse(task.visible)
        self.assertFalse(task.default_config[HOTEL_ENABLE_KEY])
        self.assertFalse(task.default_config["自动领取住宿激励"])
        self.assertEqual(task.default_config["激励预算"], 60)
        self.assertEqual(task.default_config["选卡策略"], "固定选中间")
        self.assertEqual(HOTEL_DEFAULT_CONFIG["Hotel Card Point"], "0.5, 0.3083")
        self.assertEqual(HOTEL_DEFAULT_CONFIG["Hotel Run Timeout"], 900)
        self.assertFalse(HOTEL_DEFAULT_CONFIG["Hotel Allow Post Combat Renew"])
        self.assertFalse(HOTEL_DEFAULT_CONFIG["Hotel Card Fallback Middle"])
        self.assertEqual(HOTEL_DEFAULT_CONFIG["Hotel Recommended Team Text"], "")
        self.assertEqual(HOTEL_DEFAULT_CONFIG["Hotel Final Reward Texts"], "")
        self.assertEqual(HilbertHotelFlowTask.evidence, EvidenceLevel.PLANNED)
        self.assertTrue(issubclass(HilbertHotelFlowTask, BaseCombatTask))
        self.assertTrue(callable(getattr(task, "run_combat_round", None)))


class HotelP2RulesTest(unittest.TestCase):
    def test_default_run_timeout_is_900(self):
        self.assertEqual(hotel_rules.DEFAULT_RUN_TIMEOUT, 900)
        self.assertEqual(HOTEL_DEFAULT_CONFIG["Hotel Run Timeout"], 900)

    def test_recommended_team_rules_and_roster_verification(self):
        self.assertEqual(hotel_rules.parse_team_mode("recommended"), "recommended")
        self.assertEqual(hotel_rules.parse_team_mode("推荐编队"), "recommended")
        self.assertEqual(hotel_rules.parse_team_mode("keep"), "keep")
        self.assertIsNone(hotel_rules.parse_team_mode("unknown"))

        action, reason = hotel_rules.team_decision("recommended", ["推荐编队"], "")
        self.assertIsNone(action)
        self.assertIn("Hotel Recommended Team Text", reason)

        action, label = hotel_rules.team_decision(
            "recommended", ["登记入住", "推荐编队"], recommended_text="推荐编队")
        self.assertEqual((action, label), ("recommended", "推荐编队"))

        action, _ = hotel_rules.team_decision(
            "recommended", ["登记入住"], recommended_text="推荐编队")
        self.assertIsNone(action)

        self.assertTrue(hotel_rules.recommended_team_ready(["侦探", "劳伦"], ("侦探", "劳伦")))
        self.assertFalse(hotel_rules.recommended_team_ready(["侦探"], ("侦探", "劳伦")))
        self.assertTrue(hotel_rules.recommended_team_ready(["任意"], ()))

    def test_card_column_scoring_by_keyword_and_roster(self):
        self.assertEqual(hotel_rules.normalize_card_strategy(""), "middle")
        self.assertEqual(hotel_rules.normalize_card_strategy("增益"), "keyword")
        self.assertEqual(hotel_rules.normalize_card_strategy("阵容"), "roster")
        self.assertIsNone(hotel_rules.normalize_card_strategy("invalid"))

        self.assertEqual(
            hotel_rules.parse_card_slots("0.2,0.3; 0.5,0.31; 0.8,0.3"),
            ((0.2, 0.3), (0.5, 0.31), (0.8, 0.3)),
        )
        self.assertEqual(hotel_rules.parse_card_slots(""), ())
        self.assertIsNone(hotel_rules.parse_card_slots("0.2,0.3; 0.5,0.3"))
        self.assertIsNone(hotel_rules.parse_card_slots("1.2,0.3; 0.5,0.3; 0.8,0.3"))

        boxes = [
            box("催化剂选择", x=850, y=50, width=200, height=40),
            box("降低生命上限", x=100, y=350, width=220, height=40),
            box("重力势能增伤", x=1350, y=350, width=220, height=40),
            box("普通攻击", x=850, y=350, width=220, height=40),
        ]
        cols = hotel_rules.partition_card_columns(boxes, frame_width=1920, frame_height=1080)
        self.assertEqual(len(cols[0]), 1)
        self.assertEqual(len(cols[1]), 1)
        self.assertEqual(len(cols[2]), 1)

        chosen, candidates, _ = hotel_rules.select_card_column(
            cols, strategy="roster", roster_names=("侦探",), category="催化剂选择",
            fallback_middle=False)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.slot_index, 2)
        self.assertLess(candidates[0].score, 0)

        # 并列/全 0 分默认不猜点，开 fallback_middle 才退回中间
        tie_cols = ((box("甲", 100, 350),), (box("乙", 850, 350),), (box("丙", 1400, 350),))
        chosen_none, _, reason = hotel_rules.select_card_column(
            tie_cols, strategy="keyword", preferred=("暴击",), fallback_middle=False)
        self.assertIsNone(chosen_none)
        self.assertIn("0 分", reason)
        chosen_mid, _, _ = hotel_rules.select_card_column(
            tie_cols, strategy="keyword", preferred=("暴击",), fallback_middle=True)
        self.assertEqual(chosen_mid.slot_index, 1)

        # 用户屏蔽词重罚压过偏好词
        blocked_cols = (
            (box("暴击且扣血", 100, 350),),
            (box("生命回复", 850, 350),),
            (box("无关", 1400, 350),),
        )
        chosen_safe, _, _ = hotel_rules.select_card_column(
            blocked_cols, strategy="roster", preferred=("暴击",), blocked=("扣血",),
            roster_names=("考狄莱",), category="礼宾卡选择", combat_count=0)
        self.assertEqual(chosen_safe.slot_index, 1)

    def test_door_drift_proportional_and_oscillation_damping(self):
        # 大偏移满步长 -260，小偏移比例微调不大幅过冲
        self.assertEqual(hotel_rules.door_turn_delta(140, 1920, 260), -260)
        small = hotel_rules.door_turn_delta(1080, 1920, 260)
        self.assertTrue(30 < small < 120, small)
        self.assertEqual(hotel_rules.door_turn_delta(960, 1920, 260), 0)

        self.assertTrue(hotel_rules.detect_door_oscillation(["left", "right", "left", "right"]))
        self.assertFalse(hotel_rules.detect_door_oscillation(["left", "left", "right"]))

        action, dx, _, damped = hotel_rules.door_alignment_plan(
            1100, 1920, 260, prev_error_ratio=-0.08,
            recent_turns=["left", "right", "left"])
        self.assertEqual(action, "turn_right")
        self.assertTrue(damped)
        raw_dx = hotel_rules.door_turn_delta(1100, 1920, 260)
        self.assertLess(abs(dx), abs(raw_dx))

    def test_post_combat_decision_and_end_marker(self):
        self.assertEqual(
            hotel_rules.post_combat_decision(5, 20, has_checkout=True), "checkout")
        self.assertEqual(
            hotel_rules.post_combat_decision(5, 20, has_renew_entry=True, allow_renew=True,
                                             renew_count=0, max_renews=1), "renew")
        self.assertEqual(
            hotel_rules.post_combat_decision(5, 20, has_renew_entry=True, allow_renew=False,
                                             renew_count=0, max_renews=1), "stop_no_renew")
        self.assertEqual(
            hotel_rules.post_combat_decision(5, 20, has_renew_entry=True, allow_renew=True,
                                             renew_count=1, max_renews=1), "stop_no_renew")
        self.assertEqual(hotel_rules.post_combat_decision(5, 20), "wait")
        self.assertEqual(hotel_rules.post_combat_decision(25, 20, scan_exhausted=False), "scan")
        self.assertEqual(hotel_rules.post_combat_decision(25, 20, scan_exhausted=True), "fail_no_door")

        self.assertEqual(hotel_rules.classify_end_marker(["退房离店"]), ("checkout", "退房离店"))
        self.assertEqual(hotel_rules.classify_end_marker(["退出", "重新挑战"]), ("result", "退出"))
        self.assertEqual(hotel_rules.classify_end_marker(["领取奖励"]), ("none", ""))
        self.assertEqual(
            hotel_rules.classify_end_marker(["领取奖励"], reward_texts=("领取奖励",)),
            ("reward", "领取奖励"))


class HotelP2FlowTest(unittest.TestCase):
    def make(self, config=None, pages=None, state="world", main_world=None):
        settings = {HOTEL_ENABLE_KEY: True}
        if config:
            settings.update(config)
        return FakeHotel(settings, pages=pages, state=state, main_world=main_world)

    def test_recommended_team_clicks_and_verifies_roster(self):
        task = self.make(
            config={
                "Hotel Team": "recommended",
                "Hotel Recommended Team Text": "推荐编队",
                "Hotel Recommended Team Roster": "侦探,劳伦",
            },
            pages={
                "entry": ["登记入住", "推荐编队"],
                "entry_ready": ["登记入住", "推荐编队", "侦探", "劳伦"],
                "cards": ["催化剂选择"],
            },
            state="entry",
        )
        task.click_handlers.update({
            "推荐编队": lambda t: setattr(t, "state", "entry_ready"),
            "登记入住": lambda t: setattr(t, "state", "cards"),
        })
        settings = task._hotel_validate_settings()
        task._hotel_handle_entry(task._hotel_observe(), settings)
        self.assertEqual(task.event_names("click"), ["推荐编队", "登记入住"])

    def test_recommended_team_missing_roster_fails_before_entry(self):
        task = self.make(
            config={
                "Hotel Team": "recommended",
                "Hotel Recommended Team Text": "推荐编队",
                "Hotel Recommended Team Roster": "侦探,劳伦",
            },
            pages={
                "entry": ["登记入住", "推荐编队"],
                "entry_bad": ["登记入住", "推荐编队", "侦探"],
            },
            state="entry",
        )
        task.click_handlers["推荐编队"] = lambda t: setattr(t, "state", "entry_bad")
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_entry(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_team_unverified")
        self.assertEqual(task.event_names("click"), ["推荐编队"])

    def test_recommended_team_requires_text_config(self):
        task = self.make(config={"Hotel Team": "recommended"})
        with self.assertRaises(TaskDisabledException):
            task._run_hilbert_hotel()
        self.assertEqual(task.failures[-1][1], "hotel_config_invalid")
        self.assertEqual(task.events, [])

    def test_cards_roster_strategy_clicks_winning_column_and_slot_memory(self):
        card_boxes = [
            box("催化剂选择", x=850, y=40, width=200, height=40),
            box("普通防御", x=100, y=350, width=180, height=40),
            box("降低生命上限", x=850, y=350, width=200, height=40),
            box("重力势能强化", x=1420, y=350, width=220, height=40),
        ]
        task = self.make(
            config={"Hotel Card Strategy": "roster", "Hotel Card Pick Delay": 0.1},
            pages={"cards": card_boxes},
            state="cards",
        )
        task._slot_char_memory = {0: "detective"}
        settings = task._hotel_validate_settings()
        task._hotel_handle_cards(task._hotel_observe(), settings)
        self.assertEqual(task.event_names("click"), ["重力势能强化"])
        self.assertEqual(task.event_names("key"), ["f"])

    def test_cards_strategy_tie_fails_without_clicking_by_default(self):
        card_boxes = [
            box("催化剂选择", x=850, y=40, width=200, height=40),
            box("暴击提升", x=100, y=350, width=180, height=40),
            box("暴击增幅", x=1420, y=350, width=180, height=40),
        ]
        task = self.make(
            config={"Hotel Card Strategy": "keyword", "Hotel Card Preferred Keywords": "暴击"},
            pages={"cards": card_boxes},
            state="cards",
        )
        settings = task._hotel_validate_settings()
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_cards(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_card_choice_unverified")
        self.assertEqual(task.events, [])

    def test_post_combat_no_door_renew_clicks_only_renew_with_journal(self):
        task = self.make(
            config={
                "Hotel Allow Post Combat Renew": True,
                "Hotel Max Post Combat Renews": 1,
                "Hotel No Door Timeout": 0,
            },
            pages={
                "unknown_after": [],
                "entry_renew": ["登记入住", "续订客房", "终止并结算"],
                "combat": prompt_boxes(),
            },
            state="unknown_after",
            main_world=set(),
        )
        task.move_handler = lambda t, dx, dy: setattr(t, "state", "entry_renew")
        task.click_handlers["续订客房"] = lambda t: setattr(t, "state", "combat")
        settings = task._hotel_validate_settings()
        task._hotel_reset_state(settings)
        task._hotel_entry_clicked = True
        task._hotel_awaiting_post_combat = True
        task._hotel_no_door_since = 0.0

        self.assertEqual(task._hotel_handle_post_combat_no_door(task._hotel_observe(), settings), "scan")
        self.assertEqual(task._hotel_handle_post_combat_no_door(task._hotel_observe(), settings), "renew")
        self.assertEqual(task.event_names("click"), ["续订客房"])
        self.assertEqual(task._hotel_renew_count, 1)
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0][:3], ("begin", "hotel", "renew_hotel"))
        self.assertEqual(calls[1][0], "confirm")

    def test_post_combat_renew_disabled_stops_without_clicking(self):
        task = self.make(
            config={"Hotel Allow Post Combat Renew": False, "Hotel No Door Timeout": 0},
            pages={"entry_renew": ["续订客房", "终止并结算"]},
            state="entry_renew",
        )
        settings = task._hotel_validate_settings()
        task._hotel_reset_state(settings)
        task._hotel_entry_clicked = True
        task._hotel_awaiting_post_combat = True
        task._hotel_no_door_since = 0.0
        with self.assertRaises(TaskDisabledException):
            task._hotel_handle_post_combat_no_door(task._hotel_observe(), settings)
        self.assertEqual(task.failures[-1][1], "hotel_post_combat_renew_stopped")
        self.assertEqual(task.event_names("click"), [])

    def test_door_drift_reacquires_last_side_and_damps_oscillation(self):
        seq = [
            [box("普通战斗", x=1060, y=300, width=120, height=30)],
            [],  # 短暂漂移出画
            [box("普通战斗", x=880, y=300, width=120, height=30)],
        ]
        idx = {"i": 0}
        task = self.make(config={"Hotel Door Reacquire Turns": 2}, pages={}, state="doors")

        def fake_capture():
            if idx["i"] < len(seq):
                items = seq[idx["i"]]
                idx["i"] += 1
                return items
            return ["催化剂选择"]

        task._hotel_capture_boxes = fake_capture
        settings = task._hotel_validate_settings()
        task._hotel_walk_door(settings)
        moves = [item for item in task.events if item[0] == "move"]
        # 第一步右转小步对齐（比例），第二步出画朝 right 重捕获，第三步已居中前进
        self.assertEqual(len(moves), 2)
        self.assertTrue(0 < moves[0][1] < 260)
        self.assertEqual(moves[1][1], 130)
        self.assertEqual(task.event_names("down"), ["w"])
        self.assertEqual(task._hotel_doors_passed, 1)

    def test_checkout_seek_locates_reward_then_checkout_and_exits(self):
        task = self.make(
            config={"Hotel Final Reward Texts": "领取奖励", "Hotel Checkout Scan Max Turns": 5},
            pages={
                "room": [],
                "reward": prompt_boxes("领取奖励"),
                "checkout_far": [box("退房离店", x=900, y=350, width=120, height=30)],
                "checkout_near": prompt_boxes("退房离店"),
                "result": ["退出", "重新挑战"],
                "world_final": [],
            },
            state="room",
            main_world={"world_final"},
        )
        task.move_handler = lambda t, dx, dy: setattr(t, "state", "reward") if t.state == "room" else None
        task.key_handlers["w"] = lambda t: setattr(t, "state", "checkout_near") if t.state == "checkout_far" else None
        task.key_handlers["f"] = lambda t: (
            setattr(t, "state", "checkout_far") if t.state == "reward"
            else setattr(t, "state", "result") if t.state == "checkout_near" else None
        )
        task.click_handlers["退出"] = lambda t: setattr(t, "state", "world_final")
        settings = task._hotel_validate_settings()
        task._hotel_reset_state(settings)
        result = task._hotel_checkout(settings)
        self.assertIn("主世界", result)
        self.assertEqual(task._hotel_final_reward_claims, 1)
        begins = [c[2] for c in task._claim_journal_override.calls if c[0] == "begin"]
        self.assertEqual(begins, ["claim_final_reward", "checkout_exit"])

    def test_checkout_seek_exhausted_fails_without_blind_f(self):
        task = self.make(
            config={"Hotel Checkout Scan Max Turns": 2},
            pages={"room": []},
            state="room",
            main_world=set(),
        )
        settings = task._hotel_validate_settings()
        task._hotel_reset_state(settings)
        with self.assertRaises(TaskDisabledException):
            task._hotel_checkout(settings)
        self.assertEqual(task.failures[-1][1], "hotel_checkout_not_found")
        self.assertEqual(len([e for e in task.events if e[0] == "move"]), 2)
        self.assertNotIn("f", task.event_names("key"))

    def test_run_deadline_stops_walk_door_subloop(self):
        task = self.make(
            pages={"doors": [box("普通战斗", x=880, y=300, width=160, height=30)]},
            state="doors",
        )
        settings = task._hotel_validate_settings()
        task._hotel_reset_state(settings)
        task._hotel_deadline = 0.0
        with self.assertRaises(TaskDisabledException):
            task._hotel_walk_door(settings)
        self.assertEqual(task.failures[-1][1], "hotel_run_timeout")


if __name__ == "__main__":
    unittest.main()
