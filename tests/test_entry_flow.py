"""一键登录 + 小月卡（tasks/entry_flow.py）离线测试：假 OCR / 假帧 / 假时钟 / 内存账本。

覆盖：纯识别区域与风险词、两帧稳定、一键登录只点一次、验证码/协议停下等待手动、
小月卡领取与关闭各最多点一次 + 补点一次、关闭自动领取时停止提示、ActionJournal 账本、
timeout 失败取证与超时/宽限期逻辑、纯等主世界超时降级（RESULT_TIMEOUT）。全部离线，不连真实窗口，不发真实输入。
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
from tasks.entry_flow import (
    ENTRY_CONFIG_LOGIN_KEY, ENTRY_CONFIG_MONTHLY_KEY, EntryCue, EntryFlowController,
    EntryFlowTask, EntryRegions, KIND_AUTH, KIND_IDLE, KIND_LOGIN_UNCONFIRMED, KIND_MONTHLY,
    KIND_MONTHLY_CLOSE, KIND_REVIEW, KIND_SAVED_LOGIN, RESULT_COMPLETED, RESULT_DISABLED,
    RESULT_STOPPED, RESULT_TIMEOUT, classify_entry_rows, entry_rows_from_boxes,
)
from tasks.framework.evidence import EvidenceLevel
from tasks.framework.journal import PendingOperationError

FAKE_PHONE = "138****0000"


def box_at(name, rx, ry, width=60, height=24, screen=(1280, 720)):
    w, h = screen
    return SimpleNamespace(
        name=name,
        x=int(round(rx * w - width / 2.0)),
        y=int(round(ry * h - height / 2.0)),
        width=width,
        height=height,
    )


def login_boxes(phone=FAKE_PHONE, login_text="一键登录"):
    return [
        box_at(phone, 0.42, 0.452),
        box_at(login_text, 0.50, 0.63),
        box_at("登录其他账号", 0.50, 0.688),
    ]


def monthly_boxes():
    return [box_at("剩余天数：28", 0.50, 0.277), box_at("点击领取", 0.50, 0.785)]


def close_boxes():
    return [box_at("剩余天数：28", 0.50, 0.277), box_at("点击空白区域关闭", 0.50, 0.785)]


def auth_boxes():
    return [
        box_at("短信验证码", 0.50, 0.43),
        box_at("一键登录", 0.50, 0.63),
        box_at("登录其他账号", 0.50, 0.688),
    ]


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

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
        self.calls.append(("begin", plan.module_id, plan.action_id, plan.target_key))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeClock:
    def __init__(self, start=0.0):
        self.now = start

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


class FakeEntryTask(EntryFlowTask):
    def __init__(self, config=None, frames=None, world=None, journal=None):
        base_config = {
            "Main World Features": "main_world_key_h",
            "Main World Threshold": 0.70,
            "UI Timeout": 1,
            "Entry Timeout Seconds": 10.0,
            "Entry Poll Seconds": 0.5,
            "Entry Click Settle Seconds": 0.0,
            "Monthly Retry Delay Seconds": 2.0,
            "Monthly Give Up Seconds": 8.0,
            "World Grace Seconds": 1.0,
        }
        base_config.update(config or {})
        self.config = base_config
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = journal or FakeJournal()
        self._executor.frame = SimpleNamespace(shape=(720, 1280, 3))
        self._frames = list(frames or [])
        self._frame_index = 0
        self._world = world or (lambda: False)
        self.on_click = None
        self.attach_calls = 0
        self.frame_calls = 0
        self.ocr_calls = 0
        self.clicks = []
        self.click_journal_states = []
        self.failures = []

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _attach_game(self):
        self.attach_calls += 1

    def _foreground_frame(self):
        self.frame_calls += 1

    def _ensure_foreground(self):
        pass

    def ocr(self, *args, **kwargs):
        self.ocr_calls += 1
        if not self._frames:
            return []
        index = min(self._frame_index, len(self._frames) - 1)
        self._frame_index += 1
        return list(self._frames[index])

    def box_of_screen(self, x, y, width=0.0, height=0.0, name=None, **kwargs):
        return SimpleNamespace(x=x, y=y, width=width, height=height, name=name)

    def click(self, box, after_sleep=0, **kwargs):
        self.clicks.append(box)
        self.click_journal_states.append(self._claim_journal_override.has_pending())
        if self.on_click is not None:
            self.on_click(box)
        return True

    def _is_main_world(self):
        return bool(self._world())

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((str(reason), screenshot_name))
        raise TaskDisabledException(str(reason))


def run_with_admin(task, clock, timeout=None):
    with mock.patch("tasks.entry_flow.is_admin", return_value=True):
        return task.run_entry_flow(clock=clock, sleeper=clock.sleep, timeout=timeout)


class ClassifyEntryRowsTest(unittest.TestCase):
    def test_saved_login_requires_buttons_and_unique_masked_phone(self):
        cue = classify_entry_rows([
            (FAKE_PHONE, 0.42, 0.452),
            ("一键登录", 0.50, 0.63),
            ("登录其他账号", 0.50, 0.688),
        ])
        self.assertEqual(cue.kind, KIND_SAVED_LOGIN)
        self.assertEqual(cue.point, (0.50, 0.63))
        self.assertIsNotNone(cue.account_key)
        # 脱敏手机号只用于计算 account_key，不出现在数据结构/日志文本里
        self.assertNotIn("****", repr(cue))
        self.assertNotIn(FAKE_PHONE, repr(cue))

    def test_saved_login_tolerates_ocr_spacing_and_missing_first_stroke(self):
        cue = classify_entry_rows([
            (FAKE_PHONE, 0.42, 0.452),
            ("一 键 登 录", 0.50, 0.63),
            ("登录其他帐号", 0.50, 0.688),
        ])
        self.assertEqual(cue.kind, KIND_SAVED_LOGIN)
        missed = classify_entry_rows([
            (FAKE_PHONE, 0.42, 0.452),
            ("键登录", 0.50, 0.63),
            ("登录其他账号", 0.50, 0.688),
        ])
        self.assertEqual(missed.kind, KIND_SAVED_LOGIN)

    def test_login_without_unique_masked_phone_is_unconfirmed(self):
        missing = classify_entry_rows([
            ("一键登录", 0.50, 0.63),
            ("登录其他账号", 0.50, 0.688),
        ])
        self.assertEqual(missing.kind, KIND_LOGIN_UNCONFIRMED)
        self.assertEqual(missing.point, ())
        two = classify_entry_rows([
            (FAKE_PHONE, 0.42, 0.452),
            ("139****1111", 0.42, 0.47),
            ("一键登录", 0.50, 0.63),
            ("登录其他账号", 0.50, 0.688),
        ])
        self.assertEqual(two.kind, KIND_LOGIN_UNCONFIRMED)
        outside = classify_entry_rows([
            (FAKE_PHONE, 0.80, 0.20),
            ("一键登录", 0.50, 0.63),
            ("登录其他账号", 0.50, 0.688),
        ])
        self.assertEqual(outside.kind, KIND_LOGIN_UNCONFIRMED)
    def test_login_block_words_in_saved_login_prevent_click(self):
        for text in ("是否切换账号", "确认登录", "购买", "异常提示"):
            with self.subTest(text=text):
                cue = classify_entry_rows([
                    (FAKE_PHONE, 0.42, 0.452),
                    ("一键登录", 0.50, 0.63),
                    ("登录其他账号", 0.50, 0.688),
                    (text, 0.50, 0.50),
                ])
                self.assertEqual(cue.kind, KIND_LOGIN_UNCONFIRMED)

    def test_auth_and_review_pages_never_click(self):
        auth_samples = (
            [("短信验证码", 0.50, 0.43)],
            [("账号密码", 0.50, 0.43)],
            [("扫码登录", 0.50, 0.43)],
            [("+86", 0.42, 0.43)],
            [("一键登录", 0.50, 0.63)],  # 只有单个登录文案、没有已保存账号三件套
        )
        for rows in auth_samples:
            with self.subTest(rows=rows):
                cue = classify_entry_rows(rows)
                self.assertEqual(cue.kind, KIND_AUTH)
                self.assertEqual(cue.point, ())
        for rows in ([("用户协议", 0.50, 0.50)], [("隐私政策", 0.50, 0.80)],
                     [("网络错误", 0.50, 0.50)]):
            with self.subTest(rows=rows):
                cue = classify_entry_rows(rows)
                self.assertEqual(cue.kind, KIND_REVIEW)
                self.assertEqual(cue.point, ())

    def test_monthly_claim_and_close(self):
        claim = classify_entry_rows([
            ("剩余天数：28", 0.50, 0.277),
            ("点击领取", 0.50, 0.785),
        ])
        self.assertEqual(claim.kind, KIND_MONTHLY)
        self.assertEqual(claim.days_left, "28")
        self.assertEqual(claim.point, (0.50, 0.785))
        close = classify_entry_rows([
            ("剩余天数:28天", 0.50, 0.277),
            ("点击空白区域关闭", 0.50, 0.785),
        ])
        self.assertEqual(close.kind, KIND_MONTHLY_CLOSE)
        self.assertEqual(close.days_left, "28")
        self.assertEqual(close.point, (0.50, 0.785))

    def test_monthly_requires_days_unique_label_and_no_risk_words(self):
        base = [("剩余天数：28", 0.50, 0.277), ("点击领取", 0.50, 0.785)]
        cases = {
            "missing_days": [("点击领取", 0.50, 0.785)],
            "risk_purchase": base + [("购买", 0.50, 0.40)],
            "continue_text": base + [("点击空白处继续", 0.50, 0.50)],
            "two_labels": base + [("点击空白区域关闭", 0.50, 0.82)],
            "label_out_of_region": [("剩余天数：28", 0.50, 0.277), ("点击领取", 0.50, 0.40)],
            "days_out_of_region": [("剩余天数：28", 0.50, 0.50), ("点击领取", 0.50, 0.785)],
        }
        for label, rows in cases.items():
            with self.subTest(case=label):
                cue = classify_entry_rows(rows)
                self.assertEqual(cue.kind, "idle")

    def test_regions_can_be_injected(self):
        regions = EntryRegions(
            login=(0.05, 0.05, 0.20, 0.15),
            other_account=(0.05, 0.16, 0.20, 0.25),
            masked_phone=(0.05, 0.26, 0.30, 0.35),
        )
        cue = classify_entry_rows([
            (FAKE_PHONE, 0.10, 0.30),
            ("一键登录", 0.10, 0.10),
            ("登录其他账号", 0.10, 0.20),
        ], regions=regions)
        self.assertEqual(cue.kind, KIND_SAVED_LOGIN)
        self.assertEqual(cue.point, (0.10, 0.10))

    def test_rows_from_boxes_uses_centers_and_frame_size(self):
        rows = entry_rows_from_boxes([box_at("一键登录", 0.50, 0.63)], 1280, 720)
        self.assertEqual(len(rows), 1)
        text, x, y = rows[0]
        self.assertEqual(text, "一键登录")
        self.assertAlmostEqual(x, 0.50, places=2)
        self.assertAlmostEqual(y, 0.63, places=2)
        self.assertEqual(entry_rows_from_boxes([], 0, 720), [])


class EntryFlowControllerTest(unittest.TestCase):
    def test_login_requires_two_matching_frames_and_clicks_once(self):
        controller = EntryFlowController(auto_login=True, auto_monthly=False)
        cue = EntryCue(KIND_SAVED_LOGIN, point=(0.50, 0.63), account_key=11)
        first = controller.plan(cue, 0.0)
        self.assertEqual(first.kind, "wait")
        self.assertFalse(first.stable)
        second = controller.plan(cue, 0.3)
        self.assertEqual(second.kind, "click")
        self.assertEqual(second.code, "login")
        controller.mark_clicked(second, 0.3)
        self.assertEqual(controller.login_clicks, 1)
        self.assertEqual(controller.plan(cue, 0.6).kind, "wait")  # 点击后重新要求两帧
        repeat = controller.plan(cue, 0.9)
        self.assertEqual(repeat.kind, "manual")
        self.assertEqual(repeat.code, "login_clicked_once")
        self.assertNotEqual(repeat.kind, "click")

    def test_stability_resets_on_account_point_or_idle_change(self):
        cue = EntryCue(KIND_SAVED_LOGIN, point=(0.50, 0.63), account_key=11)
        other_account = EntryCue(KIND_SAVED_LOGIN, point=(0.50, 0.63), account_key=12)
        moved = EntryCue(KIND_SAVED_LOGIN, point=(0.56, 0.63), account_key=11)
        for changed in (other_account, moved, EntryCue("idle")):
            with self.subTest(changed=changed.kind):
                controller = EntryFlowController(auto_login=True)
                self.assertEqual(controller.plan(cue, 0.0).kind, "wait")
                self.assertEqual(controller.plan(changed, 0.3).kind, "wait")
                self.assertEqual(controller.plan(cue, 0.6).kind, "wait")
                self.assertEqual(controller.plan(cue, 0.9).kind, "click")

    def test_point_tolerance_allows_small_drift(self):
        controller = EntryFlowController(auto_login=True, point_tolerance=0.02)
        first = EntryCue(KIND_SAVED_LOGIN, point=(0.50, 0.63), account_key=11)
        drifted = EntryCue(KIND_SAVED_LOGIN, point=(0.51, 0.635), account_key=11)
        self.assertEqual(controller.plan(first, 0.0).kind, "wait")
        self.assertEqual(controller.plan(drifted, 0.3).kind, "click")

    def test_auto_login_disabled_or_manual_pages_stop_without_click(self):
        cue = EntryCue(KIND_SAVED_LOGIN, point=(0.50, 0.63), account_key=11)
        controller = EntryFlowController(auto_login=False)
        self.assertEqual(controller.plan(cue, 0.0).kind, "wait")
        action = controller.plan(cue, 0.3)
        self.assertEqual((action.kind, action.code), ("manual", "login_disabled"))
        for kind, code in ((KIND_AUTH, "auth_required"), (KIND_REVIEW, "review_required"),
                           (KIND_LOGIN_UNCONFIRMED, "login_unconfirmed")):
            with self.subTest(kind=kind):
                controller = EntryFlowController(auto_login=True)
                manual_cue = EntryCue(kind)
                self.assertEqual(controller.plan(manual_cue, 0.0).kind, "wait")
                action = controller.plan(manual_cue, 0.3)
                self.assertEqual((action.kind, action.code), ("manual", code))

    def test_monthly_click_retry_and_give_up(self):
        controller = EntryFlowController(auto_login=False, auto_monthly=True,
                                         retry_delay=2.0, give_up=8.0)
        cue = EntryCue(KIND_MONTHLY, point=(0.50, 0.785), days_left="28")
        self.assertEqual(controller.plan(cue, 0.0).kind, "wait")
        first = controller.plan(cue, 0.5)
        self.assertEqual((first.kind, first.code), ("click", "monthly_claim"))
        controller.mark_clicked(first, 0.5)
        self.assertEqual(controller.plan(cue, 1.0).kind, "wait")
        early = controller.plan(cue, 1.5)
        self.assertEqual((early.kind, early.code), ("wait", "monthly_waiting"))
        retry = controller.plan(cue, 2.5)
        self.assertEqual((retry.kind, retry.code), ("click", "monthly_claim_retry"))
        controller.mark_clicked(retry, 2.5)
        self.assertEqual(controller.plan(cue, 3.0).kind, "wait")
        self.assertEqual(controller.plan(cue, 3.5).kind, "wait")
        give_up = controller.plan(cue, 8.5)
        self.assertEqual((give_up.kind, give_up.code), ("give_up", "monthly_stuck"))
        self.assertEqual(controller.monthly_claim_clicks, 2)
        self.assertTrue(controller.monthly_seen)

    def test_monthly_close_has_independent_click_budget(self):
        controller = EntryFlowController(auto_login=False, auto_monthly=True,
                                         retry_delay=1.0, give_up=4.0)
        cue = EntryCue(KIND_MONTHLY_CLOSE, point=(0.50, 0.785), days_left="28")
        first = controller.plan(cue, 0.0)
        self.assertEqual(first.kind, "wait")
        click1 = controller.plan(cue, 0.5)
        self.assertEqual((click1.kind, click1.code), ("click", "monthly_close"))
        controller.mark_clicked(click1, 0.5)
        self.assertEqual(controller.plan(cue, 2.0).kind, "wait")  # 点击后重新要求两帧
        retry = controller.plan(cue, 2.3)
        self.assertEqual((retry.kind, retry.code), ("click", "monthly_close_retry"))
        controller.mark_clicked(retry, 2.3)
        self.assertEqual(controller.plan(cue, 3.0).kind, "wait")
        self.assertEqual(controller.plan(cue, 3.5).kind, "wait")
        stuck = controller.plan(cue, 5.0)
        self.assertEqual((stuck.kind, stuck.code), ("give_up", "monthly_close_stuck"))
        self.assertEqual(controller.monthly_close_clicks, 2)
        self.assertEqual(controller.monthly_claim_clicks, 0)

    def test_auto_monthly_disabled_returns_stop_after_two_frames(self):
        for kind in (KIND_MONTHLY, KIND_MONTHLY_CLOSE):
            with self.subTest(kind=kind):
                controller = EntryFlowController(auto_login=True, auto_monthly=False)
                cue = EntryCue(kind, point=(0.50, 0.785), days_left="28")
                self.assertEqual(controller.plan(cue, 0.0).kind, "wait")
                action = controller.plan(cue, 0.3)
                self.assertEqual((action.kind, action.code), ("stop", "monthly_disabled"))
                self.assertIn("自动领取小月卡已关闭", action.reason)

    def test_mark_clicked_rejects_non_click(self):
        controller = EntryFlowController(auto_login=True)
        action = controller.plan(EntryCue(KIND_IDLE), 0.0)
        self.assertEqual(action.kind, "wait")
        with self.assertRaises(ValueError):
            controller.mark_clicked(action, 0.0)


class EntryFlowTaskDefaultsTest(unittest.TestCase):
    @staticmethod
    def _columns(text):
        return sum(1 if ord(char) < 128 else 2 for char in text)

    def test_defaults_are_disabled_hidden_and_described(self):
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
            task = EntryFlowTask()
        self.assertEqual(task.name, "一键登录与小月卡")
        self.assertFalse(task.visible)
        self.assertFalse(task.default_config[ENTRY_CONFIG_LOGIN_KEY])
        self.assertFalse(task.default_config[ENTRY_CONFIG_MONTHLY_KEY])
        self.assertEqual(task.evidence, EvidenceLevel.OFFLINE_VERIFIED)
        self.assertLessEqual(self._columns(task.description), 34)
        self.assertIn(task.group_name, "日常")
        for key in ("Entry Timeout Seconds", "Entry Poll Seconds", "Monthly Retry Delay Seconds",
                    "Monthly Give Up Seconds", "World Grace Seconds"):
            self.assertIn(key, task.default_config)
            self.assertIn(key, task.config_description)
        self.assertIn("纯等主世界超时", task.config_description["Entry Timeout Seconds"])


class EntryFlowRunnerTest(unittest.TestCase):
    def test_both_switches_off_returns_disabled_without_attach(self):
        task = FakeEntryTask(frames=[login_boxes()])
        clock = FakeClock()
        result = run_with_admin(task, clock)
        self.assertEqual(result.status, RESULT_DISABLED)
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.ocr_calls, 0)
        self.assertEqual(task.clicks, [])

    def test_pending_journal_blocks_before_attach(self):
        journal = FakeJournal()
        journal.pending = "stale"
        task = FakeEntryTask(config={ENTRY_CONFIG_LOGIN_KEY: True}, frames=[login_boxes()],
                             journal=journal)
        with self.assertRaises(TaskDisabledException) as ctx:
            run_with_admin(task, FakeClock())
        self.assertIn("未核验", str(ctx.exception))
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.ocr_calls, 0)

    def test_login_clicked_once_then_waits_for_world_grace(self):
        state = {"login_clicked": False}
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "World Grace Seconds": 1.0, "Entry Poll Seconds": 0.5},
            frames=[login_boxes(), login_boxes(), [], []],
            world=lambda: state["login_clicked"],
        )
        task.on_click = lambda box: state.__setitem__("login_clicked", True)
        clock = FakeClock()
        result = run_with_admin(task, clock)
        self.assertEqual(result.status, RESULT_COMPLETED)
        self.assertEqual(result.login_clicks, 1)
        self.assertEqual(result.monthly_claim_clicks, 0)
        self.assertEqual(len(task.clicks), 1)
        self.assertEqual(task.clicks[0].name, "entry_saved_login")
        self.assertAlmostEqual(task.clicks[0].x + task.clicks[0].width / 2.0, 0.5, places=2)
        self.assertAlmostEqual(task.clicks[0].y + task.clicks[0].height / 2.0, 0.63, places=2)
        self.assertFalse(task.click_journal_states[0], "一键登录不是领取动作，不写 pending")
        self.assertEqual(task._claim_journal_override.calls, [])
        joined = chr(10).join(task.logs)
        self.assertNotIn(FAKE_PHONE, joined, "日志不得输出脱敏手机号")
        self.assertNotIn("0000", joined)
        self.assertTrue(any("一键登录" in line for line in task.logs))

    def test_auth_page_waits_manual_then_timeout_with_evidence(self):
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, "Entry Timeout Seconds": 2.0,
                    "Entry Poll Seconds": 0.5},
            frames=[auth_boxes()],
        )
        with self.assertRaises(TaskDisabledException) as ctx:
            run_with_admin(task, FakeClock())
        self.assertEqual(task.clicks, [])
        self.assertEqual(len(task.failures), 1)
        self.assertEqual(task.failures[0][1], "entry_flow_timeout")
        self.assertIn("验证码", str(ctx.exception))
        self.assertTrue(any("不输入账号密码" in line for line in task.logs))

    def test_monthly_claim_then_close_with_journal(self):
        state = {"close_clicked": False}
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: False, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "World Grace Seconds": 1.0, "Entry Poll Seconds": 0.5},
            frames=[monthly_boxes(), monthly_boxes(), close_boxes(), close_boxes(), []],
            world=lambda: state["close_clicked"],
            journal=journal,
        )
        task.on_click = lambda box: state.__setitem__("close_clicked", True)
        result = run_with_admin(task, FakeClock())
        self.assertEqual(result.status, RESULT_COMPLETED)
        self.assertEqual(result.monthly_claim_clicks, 1)
        self.assertEqual(result.monthly_close_clicks, 1)
        self.assertEqual([box.name for box in task.clicks], ["entry_monthly", "entry_monthly_close"])
        self.assertEqual(task.click_journal_states, [True, False],
                         "领取前写 pending，奖励页回执确认后才点关闭")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        self.assertEqual(journal.calls[0][1], "entry_flow")
        self.assertEqual(journal.calls[0][2], "claim_monthly_card")
        self.assertFalse(journal.has_pending())

    def test_monthly_retry_once_then_give_up_keeps_pending(self):
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: False, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "Entry Timeout Seconds": 20.0, "Entry Poll Seconds": 0.5,
                    "Monthly Retry Delay Seconds": 1.0, "Monthly Give Up Seconds": 3.0},
            frames=[monthly_boxes()],
            journal=journal,
        )
        with self.assertRaises(TaskDisabledException):
            run_with_admin(task, FakeClock())
        self.assertEqual(len(task.clicks), 2, "首次点击 + 最多补点一次")
        self.assertEqual([box.name for box in task.clicks], ["entry_monthly", "entry_monthly"]),
        self.assertEqual(task.failures[-1][1], "entry_monthly_stuck")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending(), "未确认回执必须保留 pending")

    def test_auto_monthly_disabled_stops_and_prompts_without_click(self):
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, ENTRY_CONFIG_MONTHLY_KEY: False,
                    "Entry Poll Seconds": 0.5},
            frames=[monthly_boxes(), monthly_boxes()],
            journal=journal,
        )
        result = run_with_admin(task, FakeClock())
        self.assertEqual(result.status, RESULT_STOPPED)
        self.assertIn("自动领取小月卡已关闭", result.reason)
        self.assertEqual(task.clicks, [])
        self.assertEqual(journal.calls, [])
        self.assertEqual(task.failures, [])

    def test_login_page_persisting_after_one_click_times_out_without_reclick(self):
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, "Entry Timeout Seconds": 2.0,
                    "Entry Poll Seconds": 0.5},
            frames=[login_boxes()],
        )
        with self.assertRaises(TaskDisabledException):
            run_with_admin(task, FakeClock())
        self.assertEqual(len(task.clicks), 1)
        self.assertEqual(task.failures[-1][1], "entry_flow_timeout")
        self.assertTrue(any("不重复点击" in line for line in task.logs))
        joined = chr(10).join(task.logs)
        self.assertNotIn(FAKE_PHONE, joined)

    def test_idle_timeout_returns_timeout_without_failure_evidence(self):
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, "Entry Timeout Seconds": 2.0,
                    "Entry Poll Seconds": 0.5},
            frames=[[]],
            journal=journal,
        )
        result = run_with_admin(task, FakeClock())
        self.assertEqual(result.status, RESULT_TIMEOUT)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.failures, [], "纯等主世界超时不再截图 + 全量 OCR 判失败")
        self.assertEqual(journal.calls, [], "没有领取动作，不写账本")
        self.assertIn("交回主世界确认", result.reason)
        self.assertTrue(any("交回主世界确认" in line for line in task.logs))

    def test_monthly_claimed_and_closed_then_idle_timeout_degrades_cleanly(self):
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: False, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "Entry Timeout Seconds": 3.0, "Entry Poll Seconds": 0.5,
                    "World Grace Seconds": 1.0},
            frames=[monthly_boxes(), monthly_boxes(), close_boxes(), close_boxes(), []],
            journal=journal,
        )
        result = run_with_admin(task, FakeClock())
        self.assertEqual(result.status, RESULT_TIMEOUT)
        self.assertEqual(result.monthly_claim_clicks, 1)
        self.assertEqual(result.monthly_close_clicks, 1)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        self.assertFalse(journal.has_pending(), "奖励页回执已确认，超时不再留 pending")
        self.assertEqual(task.failures, [])

    def test_timeout_with_unverified_claim_still_fails_and_keeps_pending(self):
        journal = FakeJournal()
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: False, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "Entry Timeout Seconds": 2.0, "Entry Poll Seconds": 0.5},
            frames=[monthly_boxes(), monthly_boxes(), []],
            journal=journal,
        )
        with self.assertRaises(TaskDisabledException):
            run_with_admin(task, FakeClock())
        self.assertEqual(task.failures[-1][1], "entry_flow_timeout")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending(), "月卡点了没回执仍判失败并保留 pending")

    def test_debug_shell_run_raises_timeout(self):
        task = FakeEntryTask()
        with mock.patch.object(task, "run_entry_flow", return_value=SimpleNamespace(
                status=RESULT_TIMEOUT, reason="纯等主世界超时", login_clicks=0,
                monthly_claim_clicks=0, monthly_close_clicks=0)):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("纯等主世界超时", str(ctx.exception))

    def test_late_monthly_popup_during_world_grace_is_handled(self):
        state = {"login_clicked": False, "close_clicked": False}
        journal = FakeJournal()
        frames = [
            login_boxes(), login_boxes(), [],
            monthly_boxes(), monthly_boxes(),
            close_boxes(), close_boxes(), [],
        ]
        task = FakeEntryTask(
            config={ENTRY_CONFIG_LOGIN_KEY: True, ENTRY_CONFIG_MONTHLY_KEY: True,
                    "World Grace Seconds": 1.0, "Entry Poll Seconds": 0.5},
            frames=frames,
            world=lambda: state["login_clicked"],
            journal=journal,
        )

        def on_click(box):
            if box.name == "entry_saved_login":
                state["login_clicked"] = True
            elif box.name == "entry_monthly_close":
                state["close_clicked"] = True

        task.on_click = on_click
        result = run_with_admin(task, FakeClock())
        self.assertEqual(result.status, RESULT_COMPLETED)
        self.assertEqual(result.login_clicks, 1)
        self.assertEqual(result.monthly_claim_clicks, 1)
        self.assertEqual(result.monthly_close_clicks, 1)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])

    def test_missing_frame_size_fails_with_evidence(self):
        task = FakeEntryTask(config={ENTRY_CONFIG_LOGIN_KEY: True}, frames=[login_boxes()])
        task._executor.frame = None
        with self.assertRaises(TaskDisabledException):
            run_with_admin(task, FakeClock())
        self.assertEqual(task.failures[-1][1], "entry_frame_size_missing")
        self.assertEqual(task.clicks, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
