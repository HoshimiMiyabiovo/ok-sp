"""待办事项日常的纯逻辑测试（不连真实游戏窗口，mock 识别与输入）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.daily import (
    CITY_TAB_TEXT, CLAIM_TEXT, ESC_MENU_ENTRY_TEXT, TodoDailyTask,
)
from tasks.framework.journal import PendingOperationError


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


class FakeDaily(TodoDailyTask):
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
    def test_claim_pattern_tolerates_spacing(self):
        pattern = TodoDailyTask._text_pattern(CLAIM_TEXT)
        self.assertTrue(pattern.search("领取"))
        self.assertTrue(pattern.search("领 取"))
        self.assertFalse(pattern.search("领取说明"))

    def test_esc_menu_entry_pattern(self):
        pattern = TodoDailyTask._text_pattern(ESC_MENU_ENTRY_TEXT)
        self.assertTrue(pattern.search("待办事项"))
        self.assertTrue(pattern.search("待 办 事 项"))
        self.assertFalse(pattern.search("待办事项说明"))


class MainWorldTest(unittest.TestCase):
    def test_requires_all_features(self):
        task = FakeDaily({"Main World Features": "main_world_key_h,main_world_key_alt",
                          "Main World Threshold": "0.70"})
        with mock.patch.object(task, "find_one", side_effect=[object(), object()]) as find:
            self.assertTrue(task._is_main_world())
        self.assertEqual(find.call_count, 2)
        with mock.patch.object(task, "find_one", side_effect=[object(), None]):
            self.assertFalse(task._is_main_world())

    def test_ensure_main_world_fails_with_evidence(self):
        task = FakeDaily({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr") as ocr:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_main_world()
        self.assertIn("必须从主世界开始", str(ctx.exception))
        shot.assert_called_once_with("daily_not_main_world")
        ocr.assert_called_once_with(log=False)

    def test_ensure_main_world_skips_when_features_empty(self):
        task = FakeDaily({"Main World Features": ""})
        with mock.patch.object(task, "_wait_main_world") as wait:
            task._ensure_main_world()
        wait.assert_not_called()


class OpenTodoPageTest(unittest.TestCase):
    def test_open_todo_page_clicks_esc_menu_entry(self):
        task = FakeDaily()
        entry = make_box(ESC_MENU_ENTRY_TEXT, 518, 470, 78, 22)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_text_box", return_value=entry), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_todo_page", return_value=True):
            task._open_todo_page()
        self.assertEqual(send_key.call_args[0][0], "esc")
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], entry)

    def test_open_todo_page_fails_without_esc_menu_entry(self):
        task = FakeDaily()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "_wait_text_box", return_value=None), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"), \
                mock.patch.object(task, "click") as click:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_todo_page()
        self.assertIn(ESC_MENU_ENTRY_TEXT, str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("daily_esc_menu_failed")

    def test_open_todo_page_fails_when_page_not_confirmed(self):
        task = FakeDaily()
        entry = make_box(ESC_MENU_ENTRY_TEXT)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "_wait_text_box", return_value=entry), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_todo_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_todo_page()
        self.assertIn("待办事项页", str(ctx.exception))
        shot.assert_called_once_with("daily_todo_page_failed")

    def test_is_todo_page_requires_all_markers(self):
        task = FakeDaily()
        with mock.patch.object(task, "_find_boxes", side_effect=lambda t: [make_box(t)]):
            self.assertTrue(task._is_todo_page())
        with mock.patch.object(task, "_find_boxes", side_effect=lambda t: [make_box(t)] if t == "待办事项" else []):
            self.assertFalse(task._is_todo_page())


class SelectTabTest(unittest.TestCase):
    def test_selects_bottommost_city_tab(self):
        task = FakeDaily()
        subtitle = make_box(CITY_TAB_TEXT, 106, 60)
        tab = make_box(CITY_TAB_TEXT, 300, 218)
        with mock.patch.object(task, "_find_boxes", return_value=[subtitle, tab]) as find, \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_todo_page", return_value=True):
            task._select_city_tab()
        find.assert_called_once_with(CITY_TAB_TEXT)
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], tab)

    def test_missing_tab_fails_with_evidence(self):
        task = FakeDaily()
        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._select_city_tab()
        shot.assert_called_once_with("daily_tab_missing")


class ClaimTest(unittest.TestCase):
    def test_claims_until_no_claim_buttons(self):
        task = FakeDaily()
        claim_top = make_box(CLAIM_TEXT, 1502, 338)
        claim_bottom = make_box(CLAIM_TEXT, 1502, 600)
        remaining = [claim_top, claim_bottom]

        def click(box, after_sleep=0):
            remaining.remove(box)

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", side_effect=lambda t: list(remaining)) as find, \
                mock.patch.object(task, "click", side_effect=click) as click_mock:
            claimed = task._claim_visible_rewards()
        self.assertEqual(claimed, 2)
        self.assertEqual(click_mock.call_count, 2)
        # 从最下面一行开始点
        self.assertIs(click_mock.call_args_list[0][0][0], claim_bottom)
        self.assertTrue(all(call.args[0] == CLAIM_TEXT for call in find.call_args_list))

    def test_no_claim_buttons_returns_zero(self):
        task = FakeDaily()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "click") as click:
            self.assertEqual(task._claim_visible_rewards(), 0)
        click.assert_not_called()

    def test_claim_button_not_removed_fails_with_evidence(self):
        task = FakeDaily()
        claim = make_box(CLAIM_TEXT, 1502, 338)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", return_value=[claim]), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_ui_timeout", return_value=0), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_visible_rewards()
        self.assertIn("按钮没有消失", str(ctx.exception))
        shot.assert_called_once_with("daily_claim_failed")

    def test_claim_limit_fails(self):
        task = FakeDaily({"Max Claims": 1})
        claim1 = make_box(CLAIM_TEXT, 1502, 338)
        claim2 = make_box(CLAIM_TEXT, 1502, 600)
        remaining = [claim1, claim2]

        def click(box, after_sleep=0):
            remaining.remove(box)

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes", side_effect=lambda t: list(remaining)), \
                mock.patch.object(task, "click", side_effect=click), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_visible_rewards()
        self.assertIn("上限", str(ctx.exception))
        shot.assert_called_once_with("daily_claim_limit")


class ReturnMainWorldTest(unittest.TestCase):
    def test_already_in_main_world_does_not_press_esc(self):
        task = FakeDaily({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=True), \
                mock.patch.object(task, "send_key") as send_key:
            task._return_to_main_world()
        send_key.assert_not_called()

    def test_presses_esc_until_main_world(self):
        task = FakeDaily({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world",
                               side_effect=[False, False, False, True]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key:
            task._return_to_main_world()
        self.assertEqual(send_key.call_count, 3)
        self.assertEqual(send_key.call_args[0][0], "esc")
        # 2026-12-27：20ms 短按会被游戏吞掉，每次按住 70ms
        self.assertEqual(send_key.call_args.kwargs.get("down_time"), 0.07)
        self.assertTrue(any("第 3/4 次" in line for line in task.logs))

    def test_four_esc_attempts_before_failing(self):
        # 2026-12-27 15:31 实机：旧实现只按 2 次 ESC、第 2 次没生效就报红；现在最多 4 次
        task = FakeDaily({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", side_effect=[False] * 9), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._return_to_main_world()
        self.assertEqual(send_key.call_count, 4)
        self.assertTrue(all(call.kwargs.get("down_time") == 0.07 for call in send_key.call_args_list))
        self.assertIn("连续 4 次 ESC 后仍停留在 ESC 菜单", str(ctx.exception))
        self.assertIn("主世界 HUD 未命中", str(ctx.exception))
        shot.assert_called_once_with("daily_return_main_world_failed")

    def test_recovers_on_third_esc_after_two_swallowed(self):
        # 前两次 ESC 后仍见菜单，第 3 次才回主世界 → 成功，不再按第 4 次
        task = FakeDaily({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world",
                               side_effect=[False, False, False, True]), \
                mock.patch.object(task, "_ensure_foreground") as fg, \
                mock.patch.object(task, "send_key") as send_key:
            task._return_to_main_world()
        self.assertEqual(send_key.call_count, 3)
        self.assertEqual(fg.call_count, 3)
        self.assertTrue(any("已确认回到主世界" in line for line in task.logs))

    def test_skips_when_features_empty(self):
        task = FakeDaily({"Main World Features": ""})
        with mock.patch.object(task, "_wait_main_world") as wait, \
                mock.patch.object(task, "send_key") as send_key:
            task._return_to_main_world()
        wait.assert_not_called()
        send_key.assert_not_called()


class RunTest(unittest.TestCase):
    def test_run_requires_admin(self):
        task = FakeDaily()
        with mock.patch("tasks.daily.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("管理员", str(ctx.exception))

    def test_run_happy_path_order(self):
        task = FakeDaily()
        with mock.patch("tasks.daily.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_ensure_main_world") as ensure_world, \
                mock.patch.object(task, "_open_todo_page") as open_page, \
                mock.patch.object(task, "_select_city_tab") as select_tab, \
                mock.patch.object(task, "_claim_visible_rewards", return_value=2) as claim, \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_claim_mail_rewards") as mail:
            task.run()
        attach.assert_called_once()
        ensure_world.assert_called_once()
        open_page.assert_called_once()
        select_tab.assert_called_once()
        claim.assert_called_once()
        back.assert_called_once()
        mail.assert_called_once()
        self.assertTrue(any("本次领取 2 项" in line for line in task.logs))

    def test_run_skips_mail_when_claim_mail_disabled(self):
        task = FakeDaily({"Claim Mail": False})
        with mock.patch("tasks.daily.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_open_todo_page"), \
                mock.patch.object(task, "_select_city_tab"), \
                mock.patch.object(task, "_claim_visible_rewards", return_value=0), \
                mock.patch.object(task, "_return_to_main_world"), \
                mock.patch.object(task, "_claim_mail_rewards") as mail:
            task.run()
        mail.assert_not_called()
        self.assertTrue(any("Claim Mail 已关闭" in line for line in task.logs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
