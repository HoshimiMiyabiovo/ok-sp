"""邮箱「领取全部」多状态识别（亮起/灰置/未知）的离线测试。

不连真实窗口：像素分类用合成帧 + 两份实机夹具验证阈值：
- ok_templates/daily_mail.png（2026-12-17，亮起态，V>=140 占比 0.807）；
- ok_templates/daily_mail_gray.png（2026-12-30，灰置态，V>=140 占比 0.000、采样区最大 V=119）。
流程用 mock 替换 OCR/取帧/点击。默认关闭 Verify Mail Button State 时灰置前置判定仍生效（灰置跳过），
亮起/未知沿用 test_mail.py 的旧默认点击口径（本文件同时验证兼容与严格模式路径）。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.framework.journal import PendingOperationError
from tasks.mail import (
    CLAIM_ALL_TEXT, MAIL_BUTTON_BRIGHT_VALUE, MAIL_BUTTON_GRAY_MAX_RATIO, MAIL_BUTTON_LIT_MIN_RATIO,
    MAIL_BUTTON_STATE_GRAY, MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_UNKNOWN,
    MAIL_BUTTON_SAMPLE_EXPAND_X, MAIL_BUTTON_SAMPLE_EXPAND_Y, MailDailyTask,
    classify_mail_button_frame, mail_button_bright_ratio, mail_button_sample_box,
    stable_mail_button_state,
)

FIXTURE_MAIL = os.path.join(ROOT, "ok_templates", "daily_mail.png")
FIXTURE_MAIL_GRAY = os.path.join(ROOT, "ok_templates", "daily_mail_gray.png")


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
        self.calls.append(("begin", plan.module_id, plan.action_id))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeMail(MailDailyTask):
    """绕过 BaseTask.__init__（会拉起运行时），只保留被测方法要用的字段。"""

    def __init__(self, config=None, frame=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._frame = frame
        self._claim_journal_override = FakeJournal()

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def button_box():
    return make_box(CLAIM_ALL_TEXT, 330, 966, 98, 34)


def button_frame(bright=True, fill=None, size=(1079, 1919), box=None):
    """构造带「领取全部」按钮底色的合成帧。

    按钮底色采样区随 OCR 框外扩（expand_x/expand_y）；亮起=金色高亮底，灰置=暗灰底。
    """

    height, width = size
    frame = np.full((height, width, 3), 40, dtype=np.uint8)
    box = box or button_box()
    region = mail_button_sample_box(frame, box, expand_x=MAIL_BUTTON_SAMPLE_EXPAND_X,
                                    expand_y=MAIL_BUTTON_SAMPLE_EXPAND_Y)
    x1, y1, x2, y2 = region
    if fill is not None:
        frame[y1:y2, x1:x2] = fill
    elif bright:
        frame[y1:y2, x1:x2] = (70, 160, 235)  # BGR 金色亮底，V≈235
    else:
        frame[y1:y2, x1:x2] = (60, 60, 60)    # 暗灰底，V=60
    # OCR 文字区域画深色字块，贴近真实按钮「亮底深字」的像素分布
    tx1, ty1 = int(box.x), int(box.y)
    frame[ty1:ty1 + int(box.height), tx1:tx1 + int(box.width)] //= 3
    frame[ty1 + 4:ty1 + int(box.height) - 4, tx1 + 6:tx1 + int(box.width) - 6] = (30, 30, 30)
    return frame


class MailButtonPixelTest(unittest.TestCase):
    def test_sample_box_expands_text_box_and_clamps(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        box = make_box(CLAIM_ALL_TEXT, 60, 40, 40, 20)
        region = mail_button_sample_box(frame, box)
        self.assertIsNotNone(region)
        x1, y1, x2, y2 = region
        self.assertLess(x1, 60)
        self.assertGreater(x2, 100)
        self.assertLess(y1, 40)
        self.assertGreater(y2, 60)
        # 贴边按钮不会越界；无效帧/框一律 None
        edge = make_box(CLAIM_ALL_TEXT, 0, 0, 10, 10)
        x1, y1, x2, y2 = mail_button_sample_box(frame, edge)
        self.assertEqual((x1, y1), (0, 0))
        self.assertIsNone(mail_button_sample_box(None, box))
        self.assertIsNone(mail_button_sample_box(frame, None))
        self.assertIsNone(mail_button_sample_box(frame, make_box(CLAIM_ALL_TEXT, 0, 0, 0, 10)))

    def test_real_lit_button_fixture_classifies_lit(self):
        frame = cv2.imread(FIXTURE_MAIL, cv2.IMREAD_COLOR)
        self.assertIsNotNone(frame, "缺少 daily_mail.png 夹具")
        box = button_box()
        ratio = mail_button_bright_ratio(frame, box, bright_value=MAIL_BUTTON_BRIGHT_VALUE)
        self.assertIsNotNone(ratio)
        self.assertGreaterEqual(ratio, MAIL_BUTTON_LIT_MIN_RATIO)
        self.assertEqual(classify_mail_button_frame(frame, box), MAIL_BUTTON_STATE_LIT)

    def test_real_gray_button_fixture_classifies_gray(self):
        frame = cv2.imread(FIXTURE_MAIL_GRAY, cv2.IMREAD_COLOR)
        self.assertIsNotNone(frame, "缺少 daily_mail_gray.png 夹具")
        # 2026-12-30 实机 OCR 框「领取全部」(332,969,94,28)；同时复核旧框位置，防 OCR 抖动
        for box in (make_box(CLAIM_ALL_TEXT, 332, 969, 94, 28),
                    make_box(CLAIM_ALL_TEXT, 330, 966, 98, 34)):
            with self.subTest(box=(box.x, box.y, box.width, box.height)):
                ratio = mail_button_bright_ratio(frame, box, bright_value=MAIL_BUTTON_BRIGHT_VALUE)
                self.assertIsNotNone(ratio)
                # 实测 V>=140 占比 0.000（采样区最大 V=119 < 阈值 140），远离灰置上限 0.25
                self.assertLess(ratio, 0.05)
                self.assertLessEqual(ratio, MAIL_BUTTON_GRAY_MAX_RATIO)
                self.assertEqual(classify_mail_button_frame(frame, box), MAIL_BUTTON_STATE_GRAY)

    def test_synthetic_lit_and_gray_and_unknown(self):
        box = button_box()
        lit = button_frame(bright=True)
        gray = button_frame(bright=False)
        self.assertEqual(classify_mail_button_frame(lit, box), MAIL_BUTTON_STATE_LIT)
        self.assertEqual(classify_mail_button_frame(gray, box), MAIL_BUTTON_STATE_GRAY)
        # 亮像素占比落在灰置上限与亮起下限之间 → 未知，不猜
        unknown_mid = classify_mail_button_frame(lit, box, lit_min_ratio=0.95,
                                                gray_max_ratio=0.1)
        self.assertEqual(unknown_mid, MAIL_BUTTON_STATE_UNKNOWN)
        # 阈值可配置：调整亮起阈值后同一帧改判
        self.assertEqual(classify_mail_button_frame(
            gray, box, bright_value=50, lit_min_ratio=0.5), MAIL_BUTTON_STATE_LIT)
        self.assertEqual(classify_mail_button_frame(None, box), MAIL_BUTTON_STATE_UNKNOWN)
        self.assertEqual(classify_mail_button_frame(lit, None), MAIL_BUTTON_STATE_UNKNOWN)

    def test_mid_ratio_boundaries(self):
        # 灰置上限/亮起下限的边界语义：>=lit_min 亮起，<=gray_max 灰置，中间未知
        self.assertGreater(MAIL_BUTTON_LIT_MIN_RATIO, MAIL_BUTTON_GRAY_MAX_RATIO)
        self.assertGreater(MAIL_BUTTON_LIT_MIN_RATIO, 0.5)
        self.assertLess(MAIL_BUTTON_GRAY_MAX_RATIO, 0.3)
        box = button_box()
        frame = button_frame(bright=True)
        ratio = mail_button_bright_ratio(frame, box)
        self.assertEqual(classify_mail_button_frame(
            frame, box, lit_min_ratio=ratio, gray_max_ratio=0.1), MAIL_BUTTON_STATE_LIT)
        self.assertEqual(classify_mail_button_frame(
            frame, box, lit_min_ratio=min(0.99, ratio + 0.01), gray_max_ratio=0.1),
            MAIL_BUTTON_STATE_UNKNOWN)

    def test_stable_requires_same_state_and_position(self):
        state, detail = stable_mail_button_state(
            (MAIL_BUTTON_STATE_LIT, 100.0, 200.0), (MAIL_BUTTON_STATE_LIT, 102.0, 198.0))
        self.assertEqual(state, MAIL_BUTTON_STATE_LIT)
        self.assertEqual(detail, "")
        state, _ = stable_mail_button_state(
            (MAIL_BUTTON_STATE_GRAY, 100.0, 200.0), (MAIL_BUTTON_STATE_GRAY, 100.0, 200.0))
        self.assertEqual(state, MAIL_BUTTON_STATE_GRAY)
        self.assertEqual(stable_mail_button_state(
            (MAIL_BUTTON_STATE_LIT, 100.0, 200.0), (MAIL_BUTTON_STATE_GRAY, 100.0, 200.0))[0],
            MAIL_BUTTON_STATE_UNKNOWN)
        self.assertEqual(stable_mail_button_state(
            (MAIL_BUTTON_STATE_LIT, 100.0, 200.0), (MAIL_BUTTON_STATE_UNKNOWN, 100.0, 200.0))[0],
            MAIL_BUTTON_STATE_UNKNOWN)
        self.assertEqual(stable_mail_button_state(
            (MAIL_BUTTON_STATE_LIT, 100.0, 200.0), (MAIL_BUTTON_STATE_LIT, 150.0, 200.0))[0],
            MAIL_BUTTON_STATE_UNKNOWN)
        self.assertEqual(stable_mail_button_state(None, (MAIL_BUTTON_STATE_LIT, 1, 1))[0],
                         MAIL_BUTTON_STATE_UNKNOWN)
        self.assertEqual(stable_mail_button_state(
            (MAIL_BUTTON_STATE_LIT, 100.0, 200.0), (MAIL_BUTTON_STATE_LIT, 104.0, 200.0),
            tolerance=2.0)[0], MAIL_BUTTON_STATE_UNKNOWN)


class ObserveStateTest(unittest.TestCase):
    def test_two_lit_frames_returns_lit(self):
        box = button_box()
        task = FakeMail({"Mail State Verify Timeout": 1.0}, frame=button_frame(bright=True))
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[box]), \
                mock.patch.object(task, "_safe_sleep"):
            state, observed, detail = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_LIT)
        self.assertIs(observed, box)
        self.assertEqual(detail, "")

    def test_two_gray_frames_returns_gray(self):
        box = button_box()
        task = FakeMail({"Mail State Verify Timeout": 1.0}, frame=button_frame(bright=False))
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[box]), \
                mock.patch.object(task, "_safe_sleep"):
            state, observed, _ = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_GRAY)
        self.assertIs(observed, box)

    def test_real_lit_fixture_two_frames_returns_lit(self):
        frame = cv2.imread(FIXTURE_MAIL, cv2.IMREAD_COLOR)
        box = button_box()
        task = FakeMail({"Mail State Verify Timeout": 1.0}, frame=frame)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[box]), \
                mock.patch.object(task, "_safe_sleep"):
            state, observed, detail = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_LIT)
        self.assertIs(observed, box)
        self.assertEqual(detail, "")

    def test_real_gray_fixture_two_frames_returns_gray(self):
        frame = cv2.imread(FIXTURE_MAIL_GRAY, cv2.IMREAD_COLOR)
        box = make_box(CLAIM_ALL_TEXT, 332, 969, 94, 28)
        task = FakeMail({"Mail State Verify Timeout": 1.0}, frame=frame)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[box]), \
                mock.patch.object(task, "_safe_sleep"):
            state, observed, detail = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_GRAY)
        self.assertIs(observed, box)
        self.assertEqual(detail, "")

    def test_flicker_times_out_unknown(self):
        box = button_box()
        frames = [button_frame(bright=True), button_frame(bright=False),
                  button_frame(bright=True)]
        task = FakeMail({"Mail State Verify Timeout": 2.0, "Mail State Poll Seconds": 0.0})
        side_effects = [frames.pop(0) if frames else button_frame(bright=True) for _ in range(6)]
        times = [0.0, 0.1, 10.0]  # deadline=2.0；两次观测后强制超时
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[box]), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(FakeMail, "frame", new_callable=mock.PropertyMock,
                                  side_effect=side_effects), \
                mock.patch("tasks.mail.time.time", side_effect=times):
            state, observed, detail = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_UNKNOWN)
        self.assertIs(observed, box)
        self.assertIn("不一致", detail)
        self.assertTrue(task.has_log("未能"))

    def test_missing_button_times_out_unknown(self):
        task = FakeMail({"Mail State Verify Timeout": 0.0})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[]), \
                mock.patch.object(task, "_safe_sleep"):
            state, observed, _ = task._observe_mail_button_state()
        self.assertEqual(state, MAIL_BUTTON_STATE_UNKNOWN)
        self.assertIsNone(observed)


class StrictClaimFlowTest(unittest.TestCase):
    def setUp(self):
        self.button = button_box()

    def test_gray_button_skips_without_click_or_journal(self):
        task = FakeMail({"Verify Mail Button State": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_GRAY, self.button, "")) as obs, \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result") as wait:
            task._claim_all_mails()
        obs.assert_called_once()
        click.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("灰置"))

    def test_strict_mode_with_verify_off_gray_skips_without_click_or_journal(self):
        # 2026-12-30 事故配置复现：Require Claim Confirmation=true，Verify Mail Button State 默认关；
        # 灰置前置判定必须先于点击生效，不再误报 mail_claim_unconfirmed / 写 pending。
        task = FakeMail({"Require Claim Confirmation": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_GRAY, self.button, "")) as obs, \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result") as wait:
            task._claim_all_mails()
        obs.assert_called_once()
        click.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("灰置"))

    def test_default_gate_off_gray_skips_without_click_or_journal(self):
        task = FakeMail({})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_GRAY, self.button, "")), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result") as wait:
            task._claim_all_mails()
        click.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertIsNone(task._claim_journal_override.pending)

    def test_strict_mode_unknown_state_fails_before_click_without_journal(self):
        task = FakeMail({"Require Claim Confirmation": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, self.button, "闪烁")), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_all_mails()
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        shot.assert_called_once_with("mail_button_state_unknown")
        self.assertIn("闪烁", str(ctx.exception))

    def test_unknown_state_fails_with_evidence_before_click(self):
        task = FakeMail({"Verify Mail Button State": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, self.button, "闪烁")), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_all_mails()
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        shot.assert_called_once_with("mail_button_state_unknown")
        self.assertIn("闪烁", str(ctx.exception))

    def test_lit_stable_button_clicks_confirms_and_closes_reward(self):
        task = FakeMail({"Verify Mail Button State": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_LIT, self.button, "")), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result", return_value="reward"), \
                mock.patch.object(task, "_close_reward_overlay") as close, \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._claim_all_mails()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], self.button)
        close.assert_called_once()
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "mail_daily", "claim_all"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)

    def test_lit_stable_no_receipt_keeps_idempotent_default(self):
        task = FakeMail({"Verify Mail Button State": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_LIT, self.button, "")), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_claim_result", return_value=None), \
                mock.patch.object(task, "_wait_mail_page", return_value=True), \
                mock.patch.object(task, "screenshot") as shot:
            task._claim_all_mails()
        shot.assert_not_called()
        self.assertTrue(task.has_log("默认口径"))
        self.assertIsNone(task._claim_journal_override.pending)

    def test_lit_stable_receipt_timeout_strict_marks_uncertain(self):
        task = FakeMail({"Verify Mail Button State": True, "Require Claim Confirmation": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_LIT, self.button, "")), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_claim_result", return_value=None), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._claim_all_mails()
        shot.assert_called_once_with("mail_claim_unconfirmed")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_default_gate_off_unknown_state_keeps_legacy_click_path(self):
        # 默认关闭 Verify Mail Button State：灰置前置判定仍会运行，但未知/无帧时沿用旧默认点击口径
        task = FakeMail({})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "无帧")) as obs, \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result", return_value="notice"), \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._claim_all_mails()
        obs.assert_called_once()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], self.button)
        self.assertIsNone(task._claim_journal_override.pending)

    def test_default_config_has_gate_off_and_state_keys(self):
        from ok import BaseTask

        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = MailDailyTask()
        self.assertFalse(task.default_config["Verify Mail Button State"])
        self.assertNotIn("offline", task.config_description["Verify Mail Button State"])
        for key in ("Verify Mail Button State", "Mail Button Bright Value",
                    "Mail Button Lit Min Ratio", "Mail Button Gray Max Ratio",
                    "Mail Button Stable Tolerance", "Mail State Verify Timeout",
                    "Mail State Poll Seconds"):
            self.assertIn(key, task.default_config, key)
            self.assertIn(key, task.config_description, key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
