"""活动签到（tasks/signin.py）离线测试：假 OCR / 假帧 / 内存账本 / 假主世界。

覆盖：入口文案/坐标配置、7 格 OCR 读数（行排序/区域/静态点覆盖/自定义文案）、恰好唯一可领才点、
两帧回执（含旧帧拒绝、首帧旧态重试）、ActionJournal 账本、skip/unknown、失败取证、ESC 回主世界。
全部离线，不连真实窗口，不发真实输入。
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
from tasks import sign_rules
from tasks.flow_modules import SignInFlowTask
from tasks.framework.evidence import EvidenceLevel, ModuleStatus
from tasks.framework.journal import PendingOperationError
from tasks.sign_rules import DONE, READY, WAIT
from tasks.signin import SIGNIN_CALIBRATED_DEFAULTS, SignInTask


def make_box(name, x, y, width=140, height=50):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def entry_boxes(name="活动签到"):
    return [make_box(name, 1500, 260, 120, 40)]


def page_boxes(states, title="活动签到"):
    boxes = [make_box(title, 880, 80, 160, 40)]
    for index, state in enumerate(states):
        boxes.append(make_box(state, 300 + index * 200, 600, 140, 50))
    return boxes


def cell_rects_text():
    parts = []
    for index in range(7):
        x1 = (300 + index * 200) / 1920.0
        x2 = (300 + index * 200 + 140) / 1920.0
        parts.append("%.6f,%.6f,%.6f,%.6f" % (x1, 600 / 1080.0, x2, 650 / 1080.0))
    return ";".join(parts)


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0
        self._last_frame_time = 0.0
        self.frame = SimpleNamespace(shape=(1080, 1920, 3))

    def check_enabled(self):
        self.check_enabled_calls += 1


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
        self.calls.append(("begin", plan))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeSignInTask(SignInTask):
    def __init__(self, config=None, ocr_provider=None, journal=None, on_click=None, on_key=None,
                 on_scroll=None):
        base_config = {
            "Main World Features": "main_world_key_h",
            "Main World Threshold": 0.70,
            "UI Timeout": 0,
            "Claim Settle Seconds": 0.0,
            "Sign Entry Texts": "活动签到",
            "Sign Verify Poll Seconds": 0.0001,
            "Sign Verify Timeout": 5.0,
            "Sign Esc Settle Seconds": 0.0,
            "Sign Max Exit Escapes": 2,
        }
        base_config.update(config or {})
        self.config = base_config
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = journal or FakeJournal()
        self._ocr_provider = ocr_provider or (lambda: [])
        self.on_click = on_click
        self.on_key = on_key
        self.on_scroll = on_scroll
        self.clicks = []
        self.click_journal_states = []
        self.keys = []
        self.scrolls = []
        self.failures = []
        self.attach_calls = 0
        self.foreground_calls = 0
        self.advance_stamp = True
        self.main_world_results = None
        self.main_world_calls = 0
        self.main_world_features = ["main_world_key_h"]

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _attach_game(self):
        self.attach_calls += 1

    def _ensure_foreground(self):
        pass

    def _foreground_frame(self):
        self.foreground_calls += 1
        if self.advance_stamp:
            self._executor._last_frame_time += 1.0

    def ocr(self, *args, **kwargs):
        return list(self._ocr_provider())

    def box_of_screen(self, x, y, width=0.0, height=0.0, name=None, **kwargs):
        return SimpleNamespace(x=x, y=y, width=width, height=height, name=name)

    def click(self, box, after_sleep=0, **kwargs):
        self.clicks.append(box)
        self.click_journal_states.append(self._claim_journal_override.has_pending())
        if self.on_click is not None:
            self.on_click(box)
        return True

    def send_key(self, key, after_sleep=0, **kwargs):
        self.keys.append(key)
        if self.on_key is not None:
            self.on_key(key)
        return True

    def scroll(self, x, y, count):
        # 左栏页签列表滚动（经守卫的滚轮输入）在离线测试里只记录，不发真实输入
        self.scrolls.append((x, y, count))
        if self.on_scroll is not None:
            self.on_scroll(x, y, count)
        return True

    def _safe_sleep(self, seconds):
        # 滚动后的 settle / 等页轮询在离线测试里不真睡
        return True

    def _ui_timeout(self):
        return int(self.config.get("UI Timeout", 0) or 0)

    def _main_world_features(self):
        return list(self.main_world_features)

    def _wait_main_world(self, timeout, **kwargs):
        self.main_world_calls += 1
        if self.main_world_results is None:
            return True
        try:
            return bool(next(self.main_world_results))
        except StopIteration:
            return False

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((str(reason), screenshot_name))
        raise TaskDisabledException(str(reason))


def run_task(task):
    with mock.patch("tasks.signin.is_admin", return_value=True):
        return task.run_module()


def make_scene(before_states=(DONE, READY, WAIT, WAIT, WAIT, WAIT, WAIT),
               after_states=(DONE, DONE, WAIT, WAIT, WAIT, WAIT, WAIT),
               after_sequence=None):
    """返回 (状态字典, ocr 提供者, on_click, on_key)：模拟主世界→签到页→领取后页面。"""

    state = {"phase": "main", "after_calls": 0}

    def provider():
        if state["phase"] == "main":
            return entry_boxes()
        if state["phase"] == "sign":
            return page_boxes(before_states)
        if after_sequence is not None:
            index = min(state["after_calls"], len(after_sequence) - 1)
            state["after_calls"] += 1
            return page_boxes(after_sequence[index])
        return page_boxes(after_states)

    def on_click(box):
        if state["phase"] == "main":
            state["phase"] = "sign"
        elif box.name == "signin_claim":
            state["phase"] = "claimed"

    return state, provider, on_click


class SignInTaskDefaultsTest(unittest.TestCase):
    @staticmethod
    def _columns(text):
        return sum(1 if ord(char) < 128 else 2 for char in text)

    def test_defaults_disabled_hidden_and_described(self):
        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.icon = None
            self.group_name = None
            self.group_icon = None
            self.visible = True
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = SignInTask()
        self.assertTrue(issubclass(SignInTask, SignInFlowTask))
        self.assertEqual(task.name, "活动签到")
        self.assertFalse(task.visible)
        self.assertFalse(task.default_config["启用活动签到"])
        # 2026-12-27 实机验收后校准常量并入默认配置（新装机默认即可用）
        self.assertEqual(task.default_config["Sign Entry Open Key"], "f1")
        self.assertEqual(task.default_config["Sign Entry Texts"], "城中大事")
        self.assertEqual(task.default_config["Sign Entry Open Esc"], True)
        self.assertEqual(task.default_config["Sign Entry Point"], "")
        self.assertEqual(task.default_config["Sign Panel Tab Texts"], "十四日推演,一四日推演,四日推演")
        self.assertEqual(task.default_config["Sign Panel Tab Rect"], "0,0.08,0.20,0.95")
        self.assertEqual(task.default_config["Sign Page Title Texts"], "十四日推演,活动签到,开幕签到,签到")
        for key, value in SIGNIN_CALIBRATED_DEFAULTS.items():
            self.assertEqual(task.default_config[key], value, f"校准常量 {key} 应并入默认配置")
        self.assertEqual(task.default_config["Sign Done Text"], DONE)
        self.assertEqual(task.default_config["Sign Ready Text"], READY)
        self.assertEqual(task.default_config["Sign Wait Text"], WAIT)
        self.assertLessEqual(self._columns(task.description), 34)
        self.assertEqual(task.evidence, EvidenceLevel.LIVE_VERIFIED)
        self.assertEqual(str(task.page_unavailable_reason).strip(), "")
        for key in ("Sign Entry Open Key", "Sign Entry Texts", "Sign Entry Point", "Sign Cell Rects",
                    "Sign Claim Point", "Sign Verify Timeout", "Sign Verify Poll Seconds",
                    "Sign Entry Open Esc", "Sign Panel Tab Texts", "Sign Panel Tab Rect"):
            self.assertIn(key, task.config_description)

    def test_calibrated_defaults_include_left_panel_tab_fallback(self):
        self.assertEqual(SIGNIN_CALIBRATED_DEFAULTS["Sign Entry Open Key"], "f1")
        self.assertEqual(SIGNIN_CALIBRATED_DEFAULTS["Sign Entry Open Esc"], True)
        self.assertEqual(SIGNIN_CALIBRATED_DEFAULTS["Sign Entry Texts"], "城中大事")
        self.assertEqual(SIGNIN_CALIBRATED_DEFAULTS["Sign Panel Tab Texts"], "十四日推演,一四日推演,四日推演")
        self.assertEqual(SIGNIN_CALIBRATED_DEFAULTS["Sign Panel Tab Rect"], "0,0.08,0.20,0.95")

    def test_rule_mapping_reuses_sign_rules(self):
        task = FakeSignInTask()
        before = sign_rules.SignView(page="签到", states=(DONE, READY) + (WAIT,) * 5,
                                     claim_point=(0.3, 0.6))
        after = sign_rules.SignView(page="签到", states=(DONE, DONE) + (WAIT,) * 5)
        self.assertEqual(task.decide(before), "claim")
        self.assertEqual(task.decide(None), "unknown")
        self.assertEqual(task.point_key_for("claim"), "Sign Claim Point")
        self.assertIsNone(task.point_key_for("skip"))
        self.assertTrue(task.verify(before, after, "claim"))
        self.assertFalse(task.verify(before, before, "claim"))
        self.assertFalse(task.verify(before, after, "other"))
        self.assertEqual(task.action_effect("claim"), "所有「待领取」格变为「已领取」，其余「已领取/待签到」格不变")
        strict = FakeSignInTask(config={"Sign Multi Ready": False})
        self.assertEqual(strict.action_effect("claim"), "恰好唯一「待领取」格变为「已领取」，其余 6 格不变")


class SignInReadViewTest(unittest.TestCase):
    def test_reads_seven_cells_and_unique_ready_point(self):
        boxes = list(reversed(page_boxes((DONE, READY) + (WAIT,) * 5)))
        task = FakeSignInTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.page, "签到")
        self.assertEqual(view.states, (DONE, READY) + (WAIT,) * 5)
        self.assertAlmostEqual(view.claim_point[0], (300 + 200 + 70) / 1920.0, places=5)
        self.assertAlmostEqual(view.claim_point[1], 625 / 1080.0, places=5)
        self.assertEqual(task.decide(view), "claim")

    def test_ocr_spacing_is_normalized(self):
        states = ("已 领 取", "待领取", "待 签 到", WAIT, WAIT, WAIT, WAIT)
        boxes = page_boxes(states)
        task = FakeSignInTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.states, (DONE, READY) + (WAIT,) * 5)
        self.assertEqual(task.decide(view), "claim")

    def test_orders_two_rows_by_row_then_column(self):
        states = (DONE, DONE, READY) + (WAIT,) * 4
        boxes = [make_box("活动签到", 880, 80, 160, 40)]
        positions = [(300, 460), (560, 460), (820, 460), (1080, 460),
                     (300, 700), (560, 700), (820, 700)]
        cells = [make_box(state, x, y, 140, 50) for state, (x, y) in zip(states, positions)]
        boxes.extend(reversed(cells))
        task = FakeSignInTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.states, states)
        self.assertEqual(task.decide(view), "claim")
        self.assertAlmostEqual(view.claim_point[0], (820 + 70) / 1920.0, places=5)

    def test_cell_rects_define_order(self):
        states = (DONE, DONE, DONE, DONE, READY, WAIT, WAIT)
        boxes = page_boxes(states)
        state_before = {"calls": 0}

        def provider():
            state_before["calls"] += 1
            return list(reversed(boxes))

        task = FakeSignInTask(config={"Sign Cell Rects": cell_rects_text()}, ocr_provider=provider)
        view = task.read_view()
        self.assertEqual(view.states, states)
        self.assertEqual(task.decide(view), "claim")
        self.assertAlmostEqual(view.claim_point[0], (300 + 4 * 200 + 70) / 1920.0, places=5)

    def test_bad_or_incomplete_cells_never_claim(self):
        states = (DONE, READY) + (WAIT,) * 5
        boxes = page_boxes(states)
        task = FakeSignInTask(config={"Sign Cell Rects": cell_rects_text()},
                              ocr_provider=lambda: [box for box in boxes if box.name != "待领取"])
        view = task.read_view()
        self.assertEqual(view.states, ())
        self.assertEqual(task.decide(view), "unknown")
        self.assertNotEqual(task.decide(view), "claim")

    def test_static_claim_point_overrides_dynamic_centre(self):
        task = FakeSignInTask(config={"Sign Claim Point": "0.5,0.5"},
                              ocr_provider=lambda: page_boxes((DONE, READY) + (WAIT,) * 5))
        view = task.read_view()
        self.assertEqual(view.claim_point, (0.5, 0.5))
        self.assertEqual(task._signin_claim_point(view), (0.5, 0.5))

    def test_custom_state_texts(self):
        boxes = page_boxes(("已完成", "可领取", "未开启", "未开启", "未开启", "未开启", "未开启"))
        task = FakeSignInTask(config={
            "Sign Done Text": "已完成", "Sign Ready Text": "可领取", "Sign Wait Text": "未开启",
        }, ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.states, (DONE, READY) + (WAIT,) * 5)
        self.assertEqual(task.decide(view), "claim")

    def test_missing_title_or_missing_cell_is_unknown(self):
        task = FakeSignInTask(ocr_provider=lambda: [])
        self.assertIsNone(task.read_view())
        no_title = [box for box in page_boxes((DONE, READY) + (WAIT,) * 5) if box.name != "活动签到"]
        task = FakeSignInTask(ocr_provider=lambda: no_title)
        view = task.read_view()
        self.assertEqual(view.page, "")
        self.assertEqual(task.decide(view), "unknown")
        missing = page_boxes((DONE, READY) + (WAIT,) * 5)[:-1]
        task = FakeSignInTask(ocr_provider=lambda: missing)
        view = task.read_view()
        self.assertEqual(view.states, ())
        self.assertEqual(task.decide(view), "unknown")
        extra = page_boxes((DONE, READY) + (WAIT,) * 5) + [make_box(WAIT, 1700, 600, 100, 50)]
        task = FakeSignInTask(ocr_provider=lambda: extra)
        view = task.read_view()
        self.assertEqual(task.decide(view), "unknown")

    def test_duplicate_state_text_config_is_unknown(self):
        task = FakeSignInTask(config={"Sign Ready Text": "已领取"},
                              ocr_provider=lambda: page_boxes((DONE, READY) + (WAIT,) * 5))
        self.assertEqual(task.decide(task.read_view()), "unknown")

    def test_left_tab_same_title_does_not_make_other_activity_a_sign_page(self):
        boxes = [make_box("十四日推演", 60, 300, 120, 40),
                 make_box("拾星入夜", 880, 80, 160, 40),
                 make_box("待领取", 1400, 500, 140, 50)]
        task = FakeSignInTask(
            config={"Sign Page Title Texts": "十四日推演,活动签到,开幕签到,签到"},
            ocr_provider=lambda: boxes)
        self.assertFalse(task._signin_is_page())
        view = task.read_view()
        self.assertEqual(view.page, "")
        self.assertEqual(task.decide(view), "unknown")


class SignInFlowTest(unittest.TestCase):
    def test_happy_path_clicks_unique_ready_cell_and_confirms_journal(self):
        _state, provider, on_click = make_scene()
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual((result.actions, result.verified_actions), (1, 1))
        self.assertTrue(result.returned_home)
        self.assertEqual([box.name for box in task.clicks], ["活动签到", "signin_claim"])
        claim_box = task.clicks[1]
        self.assertAlmostEqual(claim_box.x + claim_box.width / 2.0, (300 + 200 + 70) / 1920.0, places=5)
        self.assertAlmostEqual(claim_box.y + claim_box.height / 2.0, 625 / 1080.0, places=5)
        self.assertEqual(task.click_journal_states, [False, True], "点击唯一待领取格前必须已写 pending")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        plan = journal.calls[0][1]
        self.assertEqual(plan.module_id, "signin")
        self.assertEqual(plan.action_id, "claim")
        self.assertEqual(plan.expected_page, "活动签到")
        self.assertTrue(plan.target_key.startswith("signin_claim@"))
        self.assertIn("待领取", plan.expected_effect)
        self.assertFalse(journal.has_pending())
        self.assertEqual(task.failures, [])

    def test_disabled_returns_skipped_without_attach_or_input(self):
        task = FakeSignInTask(config={"启用活动签到": False}, ocr_provider=lambda: entry_boxes())
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.foreground_calls, 0)

    def test_missing_entry_config_returns_not_implemented_without_attach(self):
        task = FakeSignInTask(config={"启用活动签到": True, "Sign Entry Texts": ""},
                              ocr_provider=lambda: entry_boxes())
        task.config["Sign Entry Point"] = ""
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
        self.assertIn("Sign Entry Texts", result.note)
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.clicks, [])

    def test_invalid_config_refuses_before_attach(self):
        cases = [
            ({"Sign Entry Point": "0.5;0.5"}, "Sign Entry Point"),
            ({"Sign Cell Rects": "0.1,0.1,0.2"}, "Sign Cell Rects"),
            ({"Sign Claim Point": "nope"}, "Sign Claim Point"),
            ({"Sign Ready Text": "已领取"}, "重复"),
            ({"Sign Entry Open Key": "f13"}, "Sign Entry Open Key"),
            ({"Sign Entry Open Key": "ctrl+f1"}, "Sign Entry Open Key"),
            ({"Sign Panel Tab Rect": "0.1,0.2,0.3"}, "Sign Panel Tab Rect"),
            ({"Sign Panel Tab Rect": "0.5,0.1,0.4,0.9"}, "Sign Panel Tab Rect"),
            ({"Sign Panel Tab Rect": "0,0.08,0.20,1.2"}, "Sign Panel Tab Rect"),
        ]
        for overrides, marker in cases:
            with self.subTest(overrides=overrides):
                config = {"启用活动签到": True}
                config.update(overrides)
                task = FakeSignInTask(config=config, ocr_provider=lambda: entry_boxes())
                result = run_task(task)
                self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
                self.assertIn(marker, result.note)
                self.assertEqual(task.attach_calls, 0)

    def test_pending_journal_blocks_before_attach(self):
        journal = FakeJournal()
        journal.pending = "stale"
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=lambda: entry_boxes(),
                              journal=journal)
        with self.assertRaises(TaskDisabledException) as ctx:
            run_task(task)
        self.assertIn("未核验", str(ctx.exception))
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.clicks, [])

    def test_entry_not_found_fails_with_evidence_and_no_click(self):
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=lambda: [])
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.failures[-1][1], "signin_entry_not_found")

    def test_ambiguous_entry_text_is_not_clicked(self):
        boxes = [make_box("活动签到", 1500, 260, 120, 40), make_box("活动签到", 900, 400, 120, 40)]
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=lambda: boxes)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.failures[-1][1], "signin_entry_not_found")
        self.assertTrue(any("需唯一" in line for line in task.logs))

    def test_entry_click_but_page_not_reached_fails_with_evidence(self):
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=lambda: entry_boxes())
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(len(task.clicks), 1)
        self.assertEqual(task.failures[-1][1], "signin_page_failed")

    def test_entry_via_esc_and_static_point(self):
        state, provider, on_click = make_scene()
        state["phase"] = "esc"

        def esc_provider():
            if state["phase"] == "esc":
                return []
            return provider()

        def click_handler(box):
            if state["phase"] == "esc" and box.name == "signin_entry":
                state["phase"] = "sign"
                return
            on_click(box)

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Texts": "", "Sign Entry Point": "0.8,0.3",
            "Sign Entry Open Esc": True,
        }, ocr_provider=esc_provider, on_click=click_handler)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["esc"])
        self.assertEqual(task.clicks[0].name, "signin_entry")
        self.assertAlmostEqual(task.clicks[0].x + task.clicks[0].width / 2.0, 0.8, places=5)
        self.assertAlmostEqual(task.clicks[0].y + task.clicks[0].height / 2.0, 0.3, places=5)

    def test_open_key_direct_page_skips_entry_click(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        phase = {"value": "main"}

        def provider():
            if phase["value"] == "main":
                return entry_boxes()
            return page_boxes(states if phase["value"] == "sign" else after)

        def on_key(key):
            if key == "f1" and phase["value"] == "main":
                phase["value"] = "sign"

        def on_click(box):
            if box.name == "signin_claim" and phase["value"] == "sign":
                phase["value"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "", "Sign Entry Point": "",
        }, ocr_provider=provider, on_click=on_click, on_key=on_key)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1"])
        self.assertEqual([box.name for box in task.clicks], ["signin_claim"])
        self.assertTrue(any("直接进入活动签到页" in line for line in task.logs))

    def test_open_key_not_direct_falls_back_to_entry_click(self):
        _state, provider, on_click = make_scene()
        task = FakeSignInTask(config={"启用活动签到": True, "Sign Entry Open Key": "F1"},
                              ocr_provider=provider, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys[0], "f1")
        self.assertEqual([box.name for box in task.clicks], ["活动签到", "signin_claim"])
        self.assertTrue(any("回退入口点击" in line for line in task.logs))

    def test_open_key_without_fallback_fails_with_evidence(self):
        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "", "Sign Entry Point": "",
        }, ocr_provider=lambda: [])
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.keys, ["f1"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.failures[-1][1], "signin_entry_not_found")
        self.assertIn("F1", task.failures[-1][0])

    def test_left_tab_fallback_clicks_only_inside_left_region_then_enters_page(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "panel":
                return [make_box("一四日推演", 60, 300, 120, 40),
                        make_box("十四日推演", 1400, 80, 160, 40),
                        make_box("拾星入夜", 60, 380, 120, 40)]
            if phase == "sign":
                return page_boxes(states)
            return page_boxes(after)

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel"

        def on_click(box):
            if box.name in ("十四日推演", "一四日推演"):
                if (box.x + box.width / 2.0) / 1920.0 <= 0.20:
                    state["phase"] = "sign"
            elif box.name == "signin_claim" and state["phase"] == "sign":
                state["phase"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "城中大事",
            "Sign Panel Tab Texts": "十四日推演,一四日推演",
            "Sign Panel Tab Rect": "0,0.08,0.20,0.95",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1"], "左栏页签兜底成功时不应再按 ESC")
        self.assertEqual([box.name for box in task.clicks], ["一四日推演", "signin_claim"])
        self.assertAlmostEqual(task.clicks[0].x, 60, places=3,
                               msg="必须点左栏区域内那一处，不是右上同名标题")
        self.assertTrue(any("左栏页签" in line for line in task.logs))
        self.assertEqual(task.failures, [])

    def test_entry_fallback_panel_on_other_tab_clicks_left_tab_once(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "panel_title_only":
                return [make_box("十四日推演", 1400, 80, 160, 40),
                        make_box("拾星入夜", 60, 300, 120, 40)]
            if phase == "esc_menu":
                return [make_box("城中大事", 1150, 280, 120, 36)]
            if phase == "panel_tab":
                return [make_box("十四日推演", 60, 300, 120, 40),
                        make_box("十四日推演", 1400, 80, 160, 40)]
            if phase == "sign":
                return page_boxes(states)
            return page_boxes(after)

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel_title_only"
            elif key == "esc" and state["phase"] == "panel_title_only":
                state["phase"] = "esc_menu"

        def on_click(box):
            if box.name == "城中大事":
                state["phase"] = "panel_tab"
            elif box.name == "十四日推演":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Open Esc": True,
            "Sign Entry Texts": "城中大事",
            "Sign Panel Tab Texts": "十四日推演",
            "Sign Panel Tab Rect": "0,0.08,0.20,0.95",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1", "esc"])
        self.assertEqual([box.name for box in task.clicks],
                         ["城中大事", "十四日推演", "signin_claim"])
        self.assertAlmostEqual(task.clicks[1].x, 60, places=3)

    def test_right_side_same_name_title_is_never_clicked(self):
        state = {"phase": "main"}

        def provider():
            if state["phase"] == "panel":
                return [make_box("十四日推演", 1400, 80, 160, 40),
                        make_box("拾星入夜", 60, 300, 120, 40)]
            return []

        def on_key(key):
            if key == "f1":
                state["phase"] = "panel"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "",
            "Sign Entry Point": "",
            "Sign Panel Tab Texts": "十四日推演",
        }, ocr_provider=provider, on_key=on_key)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.failures[-1][1], "signin_entry_not_found")

    def test_other_activity_page_state_text_does_not_block_left_tab_fallback(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        phase = {"value": "main"}

        def provider():
            if phase["value"] == "main":
                return entry_boxes()
            if phase["value"] == "panel_other":
                return [make_box("十四日推演", 60, 300, 120, 40),
                        make_box("拾星入夜", 880, 80, 160, 40),
                        make_box("待领取", 1400, 500, 140, 50)]
            if phase["value"] == "sign":
                return page_boxes(states)
            return page_boxes(after)

        def on_key(key):
            if key == "f1" and phase["value"] == "main":
                phase["value"] = "panel_other"

        def on_click(box):
            if box.name == "十四日推演":
                phase["value"] = "sign"
            elif box.name == "signin_claim":
                phase["value"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "城中大事",
            "Sign Page Title Texts": "十四日推演,活动签到,开幕签到,签到",
            "Sign Panel Tab Texts": "十四日推演",
            "Sign Panel Tab Rect": "0,0.08,0.20,0.95",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1"])
        self.assertEqual([box.name for box in task.clicks], ["十四日推演", "signin_claim"])

    def test_ambiguous_left_tab_is_not_clicked(self):
        state = {"phase": "main"}

        def provider():
            if state["phase"] == "panel":
                return [make_box("十四日推演", 20, 300, 120, 40),
                        make_box("十四日推演", 200, 300, 120, 40)]
            return []

        def on_key(key):
            if key == "f1":
                state["phase"] = "panel"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "",
            "Sign Entry Point": "",
            "Sign Panel Tab Texts": "十四日推演",
        }, ocr_provider=provider, on_key=on_key)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.clicks, [])
        self.assertTrue(any("需唯一" in line for line in task.logs))
        self.assertEqual(task.failures[-1][1], "signin_entry_not_found")

    def test_panel_tab_is_clicked_at_most_once_per_open_flow(self):
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase in ("panel", "stuck", "panel_again"):
                return [make_box("十四日推演", 60, 300, 120, 40)]
            if phase == "esc_menu":
                return [make_box("城中大事", 1150, 280, 120, 36)]
            return []

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel"
            elif key == "esc" and state["phase"] == "stuck":
                state["phase"] = "esc_menu"

        def on_click(box):
            if box.name == "十四日推演":
                state["phase"] = "stuck"
            elif box.name == "城中大事":
                state["phase"] = "panel_again"

        task = FakeSignInTask(config={
            "启用活动签到": True,
            "Sign Entry Open Key": "f1",
            "Sign Entry Open Esc": True,
            "Sign Entry Texts": "城中大事",
            "Sign Panel Tab Texts": "十四日推演",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual([box.name for box in task.clicks], ["十四日推演", "城中大事"])
        self.assertEqual(task.failures[-1][1], "signin_page_failed")

    def test_all_done_skips_without_clicking(self):
        states = (DONE,) * 7
        _state, provider, on_click = make_scene(before_states=states, after_states=states)
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertTrue(result.returned_home)
        self.assertEqual([box.name for box in task.clicks], ["活动签到"])
        self.assertEqual(journal.calls, [])

    def test_two_ready_cells_is_unknown_and_not_clicked(self):
        states = (READY, READY) + (WAIT,) * 5
        _state, provider, on_click = make_scene(before_states=states, after_states=states)
        journal = FakeJournal()
        task = FakeSignInTask(
            config={"启用活动签到": True, "Sign Multi Ready": False},
            ocr_provider=provider, journal=journal, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.UNCONFIRMED)
        self.assertTrue(result.returned_home)
        self.assertEqual([box.name for box in task.clicks], ["活动签到"])
        self.assertEqual(journal.calls, [])

    def test_disordered_states_is_unknown_and_not_clicked(self):
        states = (WAIT, DONE, READY, WAIT, WAIT, WAIT, WAIT)
        _state, provider, on_click = make_scene(before_states=states, after_states=states)
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.UNCONFIRMED)
        self.assertEqual([box.name for box in task.clicks], ["活动签到"])

    def test_verify_failure_marks_uncertain_and_keeps_pending(self):
        before = (DONE, READY) + (WAIT,) * 5
        _state, provider, on_click = make_scene(before_states=before, after_states=before)
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True, "Sign Verify Timeout": 0.001},
                              ocr_provider=provider, journal=journal, on_click=on_click)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "signin_verify_failed")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending(), "回执不符必须保留 pending")
        self.assertEqual([box.name for box in task.clicks], ["活动签到", "signin_claim"])

    def test_stale_after_frame_marks_uncertain(self):
        _state, provider, on_click = make_scene()
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True, "Sign Verify Timeout": 0.001},
                              ocr_provider=provider, journal=journal, on_click=on_click)
        task.advance_stamp = False
        task._executor._last_frame_time = 5.0
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "signin_stale_frame")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending())

    def test_verify_requires_two_consecutive_good_frames(self):
        before = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        wrong = (DONE, WAIT, READY) + (WAIT,) * 4
        state, provider, on_click = make_scene(before_states=before, after_states=after,
                                               after_sequence=[before, wrong, after, after])
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(state["after_calls"], 4)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])

    def test_click_exception_marks_uncertain_and_preserves_pending(self):
        _state, provider, on_click = make_scene()
        journal = FakeJournal()

        def bad_click(box):
            if box.name == "signin_claim":
                raise RuntimeError("click boom")
            on_click(box)

        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=bad_click)
        with self.assertRaises(RuntimeError):
            run_task(task)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending())

    def test_leave_to_main_world_uses_esc_and_verifies(self):
        _state, provider, on_click = make_scene()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              on_click=on_click)
        task.main_world_results = iter([True, False, True])
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["esc"])
        self.assertTrue(result.returned_home)

    def test_return_home_failure_with_evidence_after_confirm(self):
        _state, provider, on_click = make_scene()
        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=on_click)
        task.main_world_results = iter([True, False, False, False, False])
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "signin_return_main_world_failed")
        self.assertEqual(task.keys, ["esc", "esc"])
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        self.assertFalse(journal.has_pending(), "领取回执已确认，回主世界失败不再保留 pending")

    def test_run_wrapper_logs_result_when_disabled(self):
        task = FakeSignInTask(config={"启用活动签到": False})
        with mock.patch("tasks.signin.is_admin", return_value=True):
            result = task.run()
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertTrue(any("执行结果" in line for line in task.logs))

    def test_missing_frame_size_read_view_returns_none(self):
        task = FakeSignInTask(ocr_provider=lambda: page_boxes((DONE, READY) + (WAIT,) * 5))
        task._executor.frame = None
        self.assertIsNone(task.read_view())

    def test_multi_ready_provides_first_ready_claim_point_and_verifies(self):
        before = (READY, READY, READY, READY, WAIT, WAIT, WAIT)
        after = (DONE, DONE, DONE, DONE, WAIT, WAIT, WAIT)
        state, provider, on_click = make_scene(before_states=before, after_states=after)
        task = FakeSignInTask(
            config={"启用活动签到": True, "Sign Multi Ready": True},
            ocr_provider=provider,
            on_click=on_click,
        )
        state["phase"] = "sign"
        view = task.read_view()
        self.assertIsNotNone(view)
        self.assertEqual(view.states, before)
        self.assertIsNotNone(view.claim_point)
        state["phase"] = "main"
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(result.actions, 1)
        self.assertEqual(result.verified_actions, 1)

    # ---------------- 2026-12-27 实机验收后补的行为 ----------------

    @staticmethod
    def _reveal_boxes():
        # 实机 2026-12-27 08:32 失败取证：新道具展示页（OCR 把「白」读成「自」，conf 0.93）
        return [make_box("新", 28, 465, 34, 21), make_box("午间梦之谜", 86, 478, 200, 48),
                make_box("点击空自处继续", 876, 987, 164, 29)]

    @staticmethod
    def _reward_overlay_boxes():
        # 实机 2026-12-27 08:34：「已获得」浮层
        return [make_box("已获得", 906, 210, 108, 44), make_box("点击空白区域关闭", 868, 977, 182, 28)]

    def test_post_claim_reveal_and_reward_overlay_are_dismissed_then_verified(self):
        # 实机 2026-12-27 第 14 天：领前 6「已领取」+ 1「待领取」，领后 7 格全「已领取」
        before = (DONE,) * 6 + (READY,)
        after = (DONE,) * 7
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "reveal":
                return self._reveal_boxes()
            if phase == "reward":
                return self._reward_overlay_boxes()
            return page_boxes(before if phase == "sign" else after)

        def on_click(box):
            if state["phase"] == "main":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "reveal"
            elif box.name == "点击空自处继续":
                state["phase"] = "reward"
            elif box.name == "点击空白区域关闭":
                state["phase"] = "claimed"

        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True}, ocr_provider=provider,
                              journal=journal, on_click=on_click)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(result.verified_actions, 1)
        self.assertEqual([box.name for box in task.clicks],
                         ["活动签到", "signin_claim", "点击空自处继续", "点击空白区域关闭"])
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        self.assertFalse(journal.has_pending())
        self.assertTrue(any("新道具展示页" in line for line in task.logs))
        self.assertTrue(any("「已获得」奖励浮层" in line for line in task.logs))

    def test_stuck_post_claim_page_is_clicked_once_then_fails_with_pending(self):
        before = (DONE, READY) + (WAIT,) * 5
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "reveal":
                return self._reveal_boxes()
            return page_boxes(before)

        def on_click(box):
            if state["phase"] == "main":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "reveal"

        journal = FakeJournal()
        task = FakeSignInTask(config={"启用活动签到": True, "Sign Verify Timeout": 0.05},
                              ocr_provider=provider, journal=journal, on_click=on_click)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "signin_verify_failed")
        self.assertEqual([box.name for box in task.clicks], ["活动签到", "signin_claim", "点击空自处继续"])
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending())

    def test_panel_tab_found_only_after_scrolling_down(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        state = {"phase": "main", "scrolls": 0}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "panel":
                # 实机 2026-12-27：面板停在「成长叙事」，左栏视野里没有签到页签
                return [make_box("城中大事", 104, 48, 106, 33), make_box("拾星入夜", 70, 302, 98, 34)]
            if phase == "panel_scrolled":
                return [make_box("城中大事", 104, 48, 106, 33),
                        make_box("十四日推演", 74, 927, 110, 28)]
            return page_boxes(states if phase == "sign" else after)

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel"

        def on_scroll(x, y, count):
            self.assertEqual(state["phase"], "panel")
            if count < 0:
                state["scrolls"] += 1
            if state["scrolls"] >= 2:
                state["phase"] = "panel_scrolled"

        def on_click(box):
            if box.name == "十四日推演":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1",
            "Sign Page Title Texts": "十四日推演,活动签到,开幕签到,签到",
            "Sign Panel Tab Texts": "十四日推演,一四日推演,四日推演",
            "Sign Panel Tab Rect": "0,0.08,0.20,0.95",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click, on_scroll=on_scroll)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1"])
        self.assertEqual([box.name for box in task.clicks], ["十四日推演", "signin_claim"])
        self.assertEqual([call[2] for call in task.scrolls], [-6, -6], "先向下滚动左栏找页签")
        # 滚动点落在左栏页签列表中部（实机 (185, 600) ≈ 比例 (0.096, 0.555)）
        self.assertTrue(all(abs(call[0] - 0.096) < 0.02 and abs(call[1] - 0.555) < 0.02
                            for call in task.scrolls), task.scrolls)

    def test_panel_scroll_is_bounded_when_tab_never_appears(self):
        state = {"phase": "main"}

        def provider():
            if state["phase"] == "main":
                return entry_boxes()
            return [make_box("城中大事", 104, 48, 106, 33), make_box("拾星入夜", 70, 302, 98, 34)]

        def on_key(key):
            if key == "f1":
                state["phase"] = "panel"

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1",
            "Sign Entry Texts": "", "Sign Panel Tab Texts": "十四日推演",
        }, ocr_provider=provider, on_key=on_key)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        from tasks.signin import SIGNIN_PANEL_MAX_SCROLLS
        self.assertEqual(len(task.scrolls), SIGNIN_PANEL_MAX_SCROLLS)
        counts = [call[2] for call in task.scrolls]
        self.assertGreater(counts[-1], 0, "最后几次向上兜底")
        self.assertLess(counts[0], 0, "先向下滚动")
        self.assertEqual(task.clicks, [])

    def test_fallback_closes_open_panel_before_opening_esc_menu(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        state = {"phase": "main"}

        def provider():
            phase = state["phase"]
            if phase in ("main", "main_again"):
                return entry_boxes()
            if phase == "panel_other":
                return [make_box("城中大事", 104, 48, 106, 33), make_box("拾星入夜", 70, 302, 98, 34)]
            if phase == "esc_menu":
                return [make_box("城中大事", 410, 471, 76, 21)]
            return page_boxes(states if phase == "sign" else after)

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel_other"
            elif key == "esc" and state["phase"] == "panel_other":
                state["phase"] = "main_again"
            elif key == "esc" and state["phase"] == "main_again":
                state["phase"] = "esc_menu"

        def on_click(box):
            if box.name == "城中大事":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "claimed"

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1", "Sign Entry Open Esc": True,
            "Sign Entry Texts": "城中大事", "Sign Panel Tab Texts": "十四日推演",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        task.main_world_results = iter([True, False, True, False, True])
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        # 第 1 个 ESC 关面板、第 2 个开 ESC 菜单、第 3 个是领取后退出面板回主世界
        self.assertEqual(task.keys, ["f1", "esc", "esc", "esc"], "先关面板回主世界，再开 ESC 菜单")
        self.assertEqual([box.name for box in task.clicks], ["城中大事", "signin_claim"])

    def test_panel_open_grace_ends_page_wait_early(self):
        states = (DONE, READY) + (WAIT,) * 5
        after = (DONE, DONE) + (WAIT,) * 5
        state = {"phase": "main", "ticks": 0}

        def provider():
            phase = state["phase"]
            if phase == "main":
                return entry_boxes()
            if phase == "panel_other":
                return [make_box("城中大事", 104, 48, 106, 33), make_box("拾星入夜", 70, 302, 98, 34)]
            return page_boxes(states if phase == "sign" else after)

        def on_key(key):
            if key == "f1" and state["phase"] == "main":
                state["phase"] = "panel_other"
            elif key == "esc" and state["phase"] == "panel_other":
                state["phase"] = "main"

        def on_click(box):
            if box.name == "活动签到":
                state["phase"] = "sign"
            elif box.name == "signin_claim":
                state["phase"] = "claimed"

        def fake_time():
            state["ticks"] += 1
            return 1000.0 + state["ticks"]

        task = FakeSignInTask(config={
            "启用活动签到": True, "Sign Entry Open Key": "f1", "UI Timeout": 600,
            "Sign Entry Open Esc": True, "Sign Entry Texts": "活动签到",
        }, ocr_provider=provider, on_key=on_key, on_click=on_click)
        task.main_world_results = iter([True, False, True, False, True])
        with mock.patch("tasks.signin.time.time", side_effect=fake_time):
            result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(task.keys, ["f1", "esc", "esc", "esc"], "面板已开 3s 仍不是签到页，不再干等 600s")
        self.assertTrue(any("提前转入页签/入口回退" in line for line in task.logs))
        self.assertLess(state["ticks"], 200, "宽限到期后应很快离开等页循环")


if __name__ == "__main__":
    unittest.main(verbosity=2)
