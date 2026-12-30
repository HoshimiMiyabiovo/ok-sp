"""邮箱领取（MailDailyTask / MailClaimMixin）的纯逻辑测试：不连真实窗口，mock 识别与输入。

坐标与文案取自 2026-12-17 实机截图夹具（ok_templates/esc_menu_mail.png、daily_mail.png）：
ESC 菜单信封图标中心 (1420.5, 321.5) / 1919x1079 → 比例 (0.7402, 0.2980)；
邮件页「删除已读」(102,966)、「领取全部」(330,966)、「邮件」标题 (98,48)、「领取」(1659,968)。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.framework.journal import PendingOperationError
from tasks.mail import (
    CLAIM_ALL_TEXT, CLAIM_NOTICE_TEXTS, CLAIM_REWARD_CLOSE_HINT, CLAIM_REWARD_TEXT,
    MAIL_BUTTON_STATE_GRAY, MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_UNKNOWN, MAIL_ICON_X,
    MAIL_ICON_Y, MAIL_PAGE_MARKER_TEXTS, MAIL_TITLE_TEXT, MAX_MAIL_ATTEMPTS, REWARD_CLOSE_BLANK_X,
    REWARD_CLOSE_BLANK_Y, MailDailyTask,
)


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeJournal:
    """内存账本：记录 begin/confirm/uncertain，单测不落 configs/ 文件。"""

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
    """绕过 BaseTask.__init__（它会拉起运行时），只保留被测方法要用的字段。"""

    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = FakeJournal()

    def log_info(self, message):
        self.logs.append(str(message))


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class TextPatternTest(unittest.TestCase):
    def test_claim_all_pattern_tolerates_spacing(self):
        pattern = MailDailyTask._mail_text_pattern(CLAIM_ALL_TEXT)
        self.assertTrue(pattern.search("领取全部"))
        self.assertTrue(pattern.search("领 取 全 部"))
        self.assertFalse(pattern.search("领取全部奖励"))

    def test_mail_title_pattern_is_exact(self):
        pattern = MailDailyTask._mail_text_pattern(MAIL_TITLE_TEXT)
        self.assertTrue(pattern.search("邮件"))
        self.assertFalse(pattern.search("邮件附件"))
        self.assertFalse(pattern.search("邮件数：11/1000"))


class ConfigBoolTest(unittest.TestCase):
    def test_true_values(self):
        for value in (True, "True", "1", "yes", "是"):
            with self.subTest(value=value):
                self.assertTrue(FakeMail({"Flag": value})._cfg_bool("Flag", False))

    def test_false_values(self):
        for value in (False, "false", "0", "no"):
            with self.subTest(value=value):
                self.assertFalse(FakeMail({"Flag": value})._cfg_bool("Flag", True))

    def test_missing_or_empty_falls_back_to_default(self):
        self.assertTrue(FakeMail()._cfg_bool("Flag", True))
        self.assertTrue(FakeMail({"Flag": ""})._cfg_bool("Flag", True))


class MailIconBoxTest(unittest.TestCase):
    def test_uses_measured_ratio_by_default(self):
        task = FakeMail()
        with mock.patch.object(task, "box_of_screen", return_value="icon-box") as box_of_screen:
            self.assertEqual(task._mail_icon_box(), "icon-box")
        args, kwargs = box_of_screen.call_args
        # 点击框以实机测得的信封图标中心 (0.7402, 0.2980) 为中心
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, MAIL_ICON_X, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, MAIL_ICON_Y, places=4)
        self.assertLess(kwargs["width"], 0.05, "点击框不能宽到碰到旁边的箱子/相机图标")

    def test_config_overrides_ratio(self):
        task = FakeMail({"Mail Icon X": 0.5, "Mail Icon Y": 0.25})
        with mock.patch.object(task, "box_of_screen", return_value="box") as box_of_screen:
            task._mail_icon_box()
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, 0.5)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, 0.25)


class EscMenuTest(unittest.TestCase):
    def test_open_esc_menu_retries_once(self):
        task = FakeMail()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_esc_menu", side_effect=[False, True]):
            task._open_esc_menu()
        self.assertEqual(send_key.call_count, 2)
        self.assertEqual(send_key.call_args[0][0], "esc")

    def test_open_esc_menu_fails_with_evidence(self):
        task = FakeMail()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "_wait_esc_menu", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_esc_menu()
        self.assertIn("ESC 菜单", str(ctx.exception))
        shot.assert_called_once_with("mail_esc_menu_failed")

    def test_is_esc_menu_needs_both_markers(self):
        task = FakeMail()
        with mock.patch.object(task, "_mail_boxes", side_effect=lambda t: [make_box(t)]):
            self.assertTrue(task._is_esc_menu())
        with mock.patch.object(task, "_mail_boxes",
                               side_effect=lambda t: [make_box(t)] if t == "城中大事" else []):
            self.assertFalse(task._is_esc_menu())


class OpenMailPageTest(unittest.TestCase):
    def test_clicks_icon_and_enters_page(self):
        task = FakeMail()
        with mock.patch.object(task, "_click_mail_icon") as click_icon, \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._open_mail_page()
        click_icon.assert_called_once_with(1)

    def test_retries_then_fails_with_evidence(self):
        task = FakeMail()
        with mock.patch.object(task, "_click_mail_icon") as click_icon, \
                mock.patch.object(task, "_wait_mail_page", return_value=False), \
                mock.patch.object(task, "_reopen_esc_menu") as reopen, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_mail_page()
        self.assertEqual(click_icon.call_count, MAX_MAIL_ATTEMPTS)
        self.assertEqual(reopen.call_count, MAX_MAIL_ATTEMPTS - 1)
        self.assertIn(MAIL_PAGE_MARKER_TEXTS[0], str(ctx.exception))
        shot.assert_called_once_with("mail_page_failed")

    def test_reopen_esc_menu_fails_with_evidence(self):
        task = FakeMail()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_esc_menu", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._reopen_esc_menu()
        self.assertEqual(send_key.call_count, 3)  # 有界，不会死循环
        shot.assert_called_once_with("mail_esc_menu_retry_failed")

    def test_is_mail_page_needs_markers_and_title(self):
        task = FakeMail()
        with mock.patch.object(task, "_mail_boxes", side_effect=lambda t: [make_box(t)]):
            self.assertTrue(task._is_mail_page())
        for missing in (MAIL_PAGE_MARKER_TEXTS[0], MAIL_TITLE_TEXT):
            with self.subTest(missing=missing):
                with mock.patch.object(
                        task, "_mail_boxes",
                        side_effect=lambda t, m=missing: [] if t == m else [make_box(t)]):
                    self.assertFalse(task._is_mail_page())


class ClaimAllTest(unittest.TestCase):
    def setUp(self):
        self.button = make_box(CLAIM_ALL_TEXT, 330, 966, 98, 34)

    def test_clicks_claim_all_and_accepts_notice(self):
        task = FakeMail()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "")), \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result", return_value="notice"), \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._claim_all_mails()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], self.button)
        self.assertTrue(any("notice" in line for line in task.logs))

    def test_default_mode_gray_precheck_skips_without_click_or_journal(self):
        # 2026-12-30：即使 Verify Mail Button State 默认关，灰置前置判定也会先于点击运行
        task = FakeMail({})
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
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(any("灰置" in line for line in task.logs))

    def test_confirmation_dialog_is_clicked(self):
        task = FakeMail({"Claim Wait Seconds": "0.01"})
        confirm = make_box("确认", 950, 700, 48, 32)
        state = {"seen": False}

        def boxes(text):
            if text == CLAIM_ALL_TEXT:
                return [self.button]
            if text in ("确认", "确定") and not state["seen"]:
                state["seen"] = True
                return [confirm]
            return []

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "")), \
                mock.patch.object(task, "_mail_boxes", side_effect=boxes), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._claim_all_mails()
        self.assertEqual(click.call_count, 2)  # 领取全部 + 确认
        self.assertIs(click.call_args_list[0][0][0], self.button)
        self.assertIs(click.call_args_list[1][0][0], confirm)

    def test_unconfirmed_claim_passes_by_default_with_warning(self):
        task = FakeMail()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "")), \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_claim_result", return_value=None), \
                mock.patch.object(task, "_wait_mail_page", return_value=True), \
                mock.patch.object(task, "screenshot") as shot:
            task._claim_all_mails()
        shot.assert_not_called()
        self.assertTrue(any("没有识别到确认框/结果提示" in line for line in task.logs))

    def test_unconfirmed_claim_fails_when_strict(self):
        task = FakeMail({"Require Claim Confirmation": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_LIT, self.button, "")), \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_claim_result", return_value=None), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_all_mails()
        self.assertIn(CLAIM_ALL_TEXT, str(ctx.exception))
        shot.assert_called_once_with("mail_claim_unconfirmed")

    def test_not_on_mail_page_fails_before_clicking(self):
        task = FakeMail()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=False), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._claim_all_mails()
        click.assert_not_called()
        shot.assert_called_once_with("mail_claim_not_mail_page")

    def test_leaving_mail_page_after_claim_fails_with_evidence(self):
        task = FakeMail()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "")), \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_claim_result", return_value="notice"), \
                mock.patch.object(task, "_wait_mail_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._claim_all_mails()
        shot.assert_called_once_with("mail_claim_left_page")

    def test_reward_overlay_is_closed_by_clicking_hint(self):
        # 2026-12-17 实机：领取全部 → 「已获得」浮层 → 点「点击空白区域关闭」回邮件页
        task = FakeMail()
        hint = make_box(CLAIM_REWARD_CLOSE_HINT, 868, 977, 182, 28)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_mail_page", return_value=True), \
                mock.patch.object(task, "_observe_mail_button_state",
                                  return_value=(MAIL_BUTTON_STATE_UNKNOWN, None, "")), \
                mock.patch.object(task, "_mail_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_claim_result", return_value="reward"), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[hint]) as containing, \
                mock.patch.object(task, "_wait_mail_page", return_value=True):
            task._claim_all_mails()
        self.assertEqual(click.call_count, 2)  # 领取全部 + 关闭浮层提示
        self.assertIs(click.call_args_list[0][0][0], self.button)
        self.assertIs(click.call_args_list[1][0][0], hint)
        containing.assert_called_once_with(CLAIM_REWARD_CLOSE_HINT)

    def test_close_reward_overlay_falls_back_to_blank_point(self):
        task = FakeMail()
        blank = make_box("mail_reward_blank", 900, 800, 80, 80)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[]), \
                mock.patch.object(task, "box_of_screen", return_value=blank) as box_of_screen, \
                mock.patch.object(task, "click") as click:
            task._close_reward_overlay()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], blank)
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, REWARD_CLOSE_BLANK_X, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, REWARD_CLOSE_BLANK_Y, places=4)


class ClaimResultTest(unittest.TestCase):
    def test_notice_text_stops_waiting(self):
        task = FakeMail()
        notice = make_box(CLAIM_NOTICE_TEXTS[0])
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[]), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[notice]), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_claim_result(timeout=0), "notice")

    def test_reward_overlay_reports_reward(self):
        task = FakeMail()
        reward = make_box(CLAIM_REWARD_TEXT)

        def containing(text):
            return [reward] if text == CLAIM_REWARD_TEXT else []

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[]), \
                mock.patch.object(task, "_mail_boxes_containing", side_effect=containing), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_claim_result(timeout=0), "reward")

    def test_nothing_happens_returns_none(self):
        task = FakeMail()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", return_value=[]), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[]), \
                mock.patch.object(task, "_safe_sleep") as sleep:
            self.assertIsNone(task._wait_claim_result(timeout=0))
        self.assertEqual(sleep.call_count, 0)

    def test_confirm_dialog_closed_reports_confirmed(self):
        task = FakeMail()
        confirm = make_box("确认", 950, 700)
        frames = [[confirm], []]

        def boxes(text):
            if text != "确认":
                return []
            return frames.pop(0) if frames else []

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_mail_boxes", side_effect=boxes), \
                mock.patch.object(task, "_mail_boxes_containing", return_value=[]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_claim_result(timeout=0), "confirm_dialog")
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], confirm)


class LeaveMailPageTest(unittest.TestCase):
    def test_already_in_main_world(self):
        task = FakeMail({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=True), \
                mock.patch.object(task, "send_key") as send_key:
            task._leave_mail_page_to_main_world()
        send_key.assert_not_called()

    def test_presses_esc_until_main_world(self):
        task = FakeMail({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", side_effect=[False, False, True]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key:
            task._leave_mail_page_to_main_world()
        self.assertEqual(send_key.call_count, 2)
        self.assertEqual(send_key.call_args[0][0], "esc")

    def test_fails_when_main_world_never_confirmed(self):
        task = FakeMail({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._leave_mail_page_to_main_world()
        shot.assert_called_once_with("mail_return_main_world_failed")

    def test_skips_when_features_empty(self):
        task = FakeMail({"Main World Features": ""})
        with mock.patch.object(task, "_wait_main_world") as wait, \
                mock.patch.object(task, "send_key") as send_key:
            task._leave_mail_page_to_main_world()
        wait.assert_not_called()
        send_key.assert_not_called()


class RunTest(unittest.TestCase):
    def test_run_requires_admin(self):
        task = FakeMail()
        with mock.patch("tasks.mail.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("管理员", str(ctx.exception))

    def test_run_order(self):
        task = FakeMail()
        with mock.patch("tasks.mail.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_ensure_main_world") as ensure_world, \
                mock.patch.object(task, "_open_esc_menu") as esc, \
                mock.patch.object(task, "_open_mail_page") as page, \
                mock.patch.object(task, "_claim_all_mails") as claim, \
                mock.patch.object(task, "_leave_mail_page_to_main_world") as back:
            task.run()
        attach.assert_called_once()
        ensure_world.assert_called_once()
        esc.assert_called_once()
        page.assert_called_once()
        claim.assert_called_once()
        back.assert_called_once()
        self.assertTrue(any("邮箱领取完成" in line for line in task.logs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
