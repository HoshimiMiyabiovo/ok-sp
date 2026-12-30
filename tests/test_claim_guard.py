"""领取/消耗操作接入 ActionJournal 的接线测试：mock 识别与输入，使用真实临时账本文件。"""

import json
import os
import shutil
import sys
import time
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.daily import CLAIM_TEXT, TodoDailyTask
from tasks.framework.evidence import ActionPlan
from tasks.framework.journal import ActionJournal
from tasks.mail import (
    CLAIM_ALL_TEXT, MAIL_BUTTON_STATE_GRAY, MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_UNKNOWN,
    MailDailyTask,
)
from tasks.stamina import COMBAT_MARKER_TEXT, ENTER_DUNGEON_TEXT, StaminaTask


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class _FakeTaskBase:
    def __init__(self, journal, config=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = journal

    def log_info(self, message):
        self.logs.append(str(message))


class FakeTodo(_FakeTaskBase, TodoDailyTask):
    pass


class FakeMail(_FakeTaskBase, MailDailyTask):
    pass


class FakeStamina(_FakeTaskBase, StaminaTask):
    pass


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def make_tmpdir():
    path = os.path.join(ROOT, ".temp", f"oksp_claim_guard_{os.getpid()}_{time.time_ns()}")
    os.makedirs(path, exist_ok=True)
    return path


class ClaimGuardBase(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir()
        self.path = os.path.join(self.tmp, "daily-pending.json")
        self.journal = ActionJournal(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read_pending(self):
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)


class TodoJournalTest(ClaimGuardBase):
    def test_pending_written_before_click_and_confirmed_after_count_drops(self):
        task = FakeTodo(self.journal)
        claim = make_box(CLAIM_TEXT, 1502, 338)
        remaining = [claim]

        def click(box, after_sleep=0):
            self.assertTrue(self.journal.has_pending(), "点击前必须已经写入 pending")
            record = self.read_pending()
            self.assertEqual(record["module_id"], "todo_daily")
            self.assertIn("城中漫游", record["expected_page"])
            remaining.remove(box)

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", side_effect=lambda t: list(remaining)), \
                mock.patch.object(task, "click", side_effect=click):
            claimed = task._claim_visible_rewards()
        self.assertEqual(claimed, 1)
        self.assertFalse(self.journal.has_pending())

    def test_unconfirmed_click_leaves_pending_and_blocks_next_run(self):
        task = FakeTodo(self.journal)
        claim = make_box(CLAIM_TEXT, 1502, 338)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", return_value=[claim]), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_ui_timeout", return_value=0), \
                mock.patch.object(task, "screenshot"), \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._claim_visible_rewards()
        self.assertTrue(self.journal.has_pending())
        record = self.read_pending()
        self.assertIn("未低于 1", record["uncertain"])

        # 下一次运行在 attach/点击之前就被 pending 拦住
        again = FakeTodo(ActionJournal(self.path))
        with mock.patch("tasks.daily.is_admin", return_value=True), \
                mock.patch.object(again, "_attach_game") as attach, \
                mock.patch.object(again, "click") as click:
            with self.assertRaises(TaskDisabledException) as ctx:
                again.run()
        self.assertIn("未核验", str(ctx.exception))
        attach.assert_not_called()
        click.assert_not_called()

    def test_corrupt_pending_file_blocks_run_before_any_input(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("not json")
        task = FakeTodo(ActionJournal(self.path))
        with mock.patch("tasks.daily.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("待核验", str(ctx.exception))
        attach.assert_not_called()

    def test_existing_pending_blocks_begin_without_click(self):
        self.journal.begin(ActionPlan("todo_daily", "old", "城中漫游", "x", "old effect", mutating=True))
        task = FakeTodo(self.journal)
        claim = make_box(CLAIM_TEXT, 1502, 338)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", return_value=[claim]), \
                mock.patch.object(task, "click") as click:
            with self.assertRaises(TaskDisabledException):
                task._claim_visible_rewards()
        click.assert_not_called()
        self.assertEqual(self.read_pending()["token"], "todo_daily:old:" + str(os.getpid()))

    def test_click_exception_keeps_pending_uncertain(self):
        task = FakeTodo(self.journal)
        claim = make_box(CLAIM_TEXT, 1502, 338)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", return_value=[claim]), \
                mock.patch.object(task, "click", side_effect=RuntimeError("click failed")):
            with self.assertRaises(RuntimeError):
                task._claim_visible_rewards()
        self.assertTrue(self.journal.has_pending())
        self.assertIn("抛出异常", self.read_pending()["uncertain"])


class StaminaJournalTest(ClaimGuardBase):
    def test_enter_dungeon_pending_confirmed_by_combat_hud(self):
        task = FakeStamina(self.journal)
        button = make_box(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34)

        def click(box, after_sleep=0):
            self.assertTrue(self.journal.has_pending())
            self.assertEqual(self.read_pending()["module_id"], "stamina")

        with mock.patch.object(task, "_find_boxes", return_value=[button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click", side_effect=click), \
                mock.patch.object(task, "_wait_combat_started", return_value=True):
            task._enter_dungeon()
        self.assertFalse(self.journal.has_pending())

    def test_enter_dungeon_missing_hud_keeps_pending_and_blocks(self):
        task = FakeStamina(self.journal)
        button = make_box(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34)
        with mock.patch.object(task, "_find_boxes", return_value=[button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_combat_started", return_value=False), \
                mock.patch.object(task, "screenshot"), \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._enter_dungeon()
        self.assertIn(COMBAT_MARKER_TEXT, str(ctx.exception))
        self.assertTrue(self.journal.has_pending())
        self.assertIn("击败所有敌人", self.read_pending()["uncertain"])
        again = FakeStamina(ActionJournal(self.path))
        with mock.patch("tasks.stamina.is_admin", return_value=True), \
                mock.patch.object(again, "_attach_game") as attach:
            with self.assertRaises(TaskDisabledException):
                again.run()
        attach.assert_not_called()


class MailJournalTest(ClaimGuardBase):
    button = make_box(CLAIM_ALL_TEXT, 330, 966, 98, 34)

    def _run_claim(self, task, result, page_ok, extra=None, state=None):
        if state is None:
            gated = (task._cfg_bool("Require Claim Confirmation", False)
                     or task._cfg_bool("Verify Mail Button State", False))
            state = ((MAIL_BUTTON_STATE_LIT, self.button, "") if gated
                     else (MAIL_BUTTON_STATE_UNKNOWN, None, ""))
        patches = [
            mock.patch.object(task, "_foreground_frame"),
            mock.patch.object(task, "_is_mail_page", return_value=True),
            mock.patch.object(task, "_observe_mail_button_state", return_value=state),
            mock.patch.object(task, "_mail_boxes", return_value=[self.button]),
            mock.patch.object(task, "_ensure_foreground"),
            mock.patch.object(task, "_wait_claim_result", return_value=result),
            mock.patch.object(task, "_wait_mail_page", return_value=page_ok),
        ]
        if extra:
            patches.extend(extra)
        with ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return task._claim_all_mails()

    def test_notice_confirms_pending(self):
        task = FakeMail(self.journal)
        seen = {}

        def click(box, after_sleep=0):
            seen["pending_at_click"] = self.journal.has_pending()
            seen["module"] = self.read_pending()["module_id"]

        self._run_claim(task, "notice", True, [mock.patch.object(task, "click", side_effect=click)])
        self.assertTrue(seen["pending_at_click"])
        self.assertEqual(seen["module"], "mail_daily")
        self.assertFalse(self.journal.has_pending())

    def test_strict_unconfirmed_keeps_pending_and_fails(self):
        task = FakeMail(self.journal, {"Require Claim Confirmation": True})
        with mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot"), \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                self._run_claim(task, None, True)
        self.assertTrue(self.journal.has_pending())
        self.assertIn("未识别到确认框", self.read_pending()["uncertain"])

    def test_strict_gray_skips_without_click_or_pending(self):
        # 2026-12-30：严格回执模式遇到灰置「领取全部」应直接按已领完跳过，不点击、不写账本
        task = FakeMail(self.journal, {"Require Claim Confirmation": True})
        with mock.patch.object(task, "click") as click:
            self._run_claim(task, None, True,
                            state=(MAIL_BUTTON_STATE_GRAY, self.button, ""))
        click.assert_not_called()
        self.assertFalse(self.journal.has_pending())
        self.assertTrue(any("灰置" in line for line in task.logs))

    def test_default_unconfirmed_on_mail_page_clears_with_legacy_note(self):
        task = FakeMail(self.journal)
        with mock.patch.object(task, "click"):
            self._run_claim(task, None, True)
        self.assertFalse(self.journal.has_pending())
        self.assertTrue(any("没有识别到确认框/结果提示" in line for line in task.logs))

    def test_default_unconfirmed_left_page_keeps_pending(self):
        task = FakeMail(self.journal)
        with mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot"), \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                self._run_claim(task, None, False)
        self.assertTrue(self.journal.has_pending())
        self.assertIn("未确认仍在邮件页", self.read_pending()["uncertain"])

    def test_pending_blocks_mail_claim_before_click(self):
        self.journal.begin(ActionPlan("mail_daily", "old", "邮件", "x", "old", mutating=True))
        task = FakeMail(self.journal)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "click") as click:
            with self.assertRaises(TaskDisabledException):
                task._claim_all_mails()
        click.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
