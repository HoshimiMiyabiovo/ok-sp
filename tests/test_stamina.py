"""清体力任务（StaminaTask）的纯逻辑测试：不连真实窗口，mock 识别与输入。

夹具里各元素的坐标/文案取自 2026-12-16 实机试跑（ok_templates/daily_training_*.png）。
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
from tasks.stamina import (
    APPROACH_STEP_SEC,
    COMBAT_MARKER_TEXT,
    ENTER_DUNGEON_TEXT,
    OPEN_PROMPT_HOLD_SEC,
    OPEN_PROMPT_TEXT,
    QUICK_MOVE_TEXT,
    StaminaTask,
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


class FakeStamina(StaminaTask):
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
    def test_open_prompt_pattern_tolerates_spacing(self):
        pattern = StaminaTask._text_pattern(OPEN_PROMPT_TEXT)
        self.assertTrue(pattern.search("开启历练"))
        self.assertTrue(pattern.search("开 启 历 练"))
        self.assertFalse(pattern.search("开启历练提示"))


class MainWorldTest(unittest.TestCase):
    def test_requires_all_features(self):
        task = FakeStamina({"Main World Features": "main_world_key_h,main_world_key_alt",
                            "Main World Threshold": "0.70"})
        with mock.patch.object(task, "find_one", side_effect=[object(), object()]) as find:
            self.assertTrue(task._is_main_world())
        self.assertEqual(find.call_count, 2)
        with mock.patch.object(task, "find_one", side_effect=[object(), None]):
            self.assertFalse(task._is_main_world())

    def test_ensure_main_world_fails_with_evidence(self):
        task = FakeStamina({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr") as ocr:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_main_world("清体力", "stamina_not_main_world")
        self.assertIn("必须从主世界开始", str(ctx.exception))
        self.assertIn("清体力", str(ctx.exception))
        shot.assert_called_once_with("stamina_not_main_world")
        ocr.assert_called_once_with(log=False)


class CardGoButtonTest(unittest.TestCase):
    def test_picks_go_button_under_the_dungeon_card(self):
        task = FakeStamina()
        card = make_box("实战锻炼", 796, 305, 104, 34)  # 实机卡片标题中心 x=848
        go_practice = make_box("前往", 842, 440, 56, 38)  # x 870，正下方
        go_motive = make_box("前往", 1223, 444, 52, 32)  # x 1249
        go_fund = make_box("前往", 1596, 443, 64, 32)  # x 1628
        with mock.patch.object(task, "_find_boxes",
                               return_value=[go_fund, go_practice, go_motive]):
            self.assertIs(task._find_card_go_button(card), go_practice)

    def test_ignores_go_boxes_above_card(self):
        task = FakeStamina()
        card = make_box("实战锻炼", 796, 305, 104, 34)
        above = make_box("前往", 840, 100, 56, 30)
        below = make_box("前往", 842, 440, 56, 38)
        with mock.patch.object(task, "_find_boxes", return_value=[above, below]):
            self.assertIs(task._find_card_go_button(card), below)

    def test_returns_none_without_go_buttons(self):
        task = FakeStamina()
        card = make_box("实战锻炼", 796, 305, 104, 34)
        with mock.patch.object(task, "_find_boxes", return_value=[]):
            self.assertIsNone(task._find_card_go_button(card))


class ApproachOpenPromptTest(unittest.TestCase):
    def test_prompt_already_visible_does_not_step(self):
        task = FakeStamina({"Max Approach Steps": "3"})
        with mock.patch.object(task, "_prompt_visible", return_value=True), \
                mock.patch.object(task, "_step_key") as step:
            task._approach_open_prompt()
        step.assert_not_called()

    def test_walks_forward_until_prompt_visible(self):
        task = FakeStamina({"Max Approach Steps": "3", "Approach Step Seconds": "0.18"})
        with mock.patch.object(task, "_prompt_visible", side_effect=[False, False, True]), \
                mock.patch.object(task, "_step_key") as step:
            task._approach_open_prompt()
        self.assertEqual([c.args for c in step.call_args_list],
                         [("w", 0.18), ("w", 0.18)])

    def test_walks_back_when_forward_overshoots(self):
        task = FakeStamina({"Max Approach Steps": "2", "Approach Step Seconds": "0.2"})
        # w 两步都看不到提示 → 后退一步看到（实机从 317m 走到 309m 再退回 315m 才出现）
        with mock.patch.object(task, "_prompt_visible", side_effect=[False, False, False, True]), \
                mock.patch.object(task, "_step_key") as step:
            task._approach_open_prompt()
        self.assertEqual([c.args for c in step.call_args_list],
                         [("w", 0.2), ("w", 0.2), ("s", 0.2)])

    def test_fails_with_evidence_when_prompt_never_shows(self):
        task = FakeStamina({"Max Approach Steps": "2"})
        with mock.patch.object(task, "_prompt_visible", return_value=False), \
                mock.patch.object(task, "_step_key") as step, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._approach_open_prompt()
        self.assertIn(OPEN_PROMPT_TEXT, str(ctx.exception))
        self.assertEqual(step.call_count, 4)  # 前进 2 步 + 后退 2 步，有界
        shot.assert_called_once_with("stamina_open_prompt_failed")

    def test_step_key_holds_and_releases_even_if_interrupted(self):
        task = FakeStamina({"Approach Step Seconds": str(APPROACH_STEP_SEC)})
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key_down") as down, \
                mock.patch.object(task, "send_key_up") as up, \
                mock.patch.object(task, "_safe_sleep", side_effect=[None, None]):
            task._step_key("w", 0.18)
        down.assert_called_once_with("w")
        up.assert_called_once_with("w")
        task2 = FakeStamina()
        with mock.patch.object(task2, "_ensure_foreground"), \
                mock.patch.object(task2, "send_key_down"), \
                mock.patch.object(task2, "send_key_up") as up2, \
                mock.patch.object(task2, "_safe_sleep",
                                  side_effect=[TaskDisabledException("stop"), None]):
            with self.assertRaises(TaskDisabledException):
                task2._step_key("w", 0.18)
        up2.assert_called_once_with("w")


class DialogTest(unittest.TestCase):
    def test_is_dungeon_dialog_needs_all_markers(self):
        task = FakeStamina()
        marker = make_box("实战锻炼·一阶")
        with mock.patch.object(task, "_find_boxes", side_effect=lambda t: [make_box(t)]), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[marker]):
            self.assertTrue(task._is_dungeon_dialog())
        with mock.patch.object(task, "_find_boxes",
                               side_effect=lambda t: [] if t == "敌方情报" else [make_box(t)]), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[marker]):
            self.assertFalse(task._is_dungeon_dialog())
        with mock.patch.object(task, "_find_boxes", side_effect=lambda t: [make_box(t)]), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[]):
            self.assertFalse(task._is_dungeon_dialog())

    def test_press_open_prompt_sends_f_and_waits_dialog(self):
        task = FakeStamina()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_dungeon_dialog", return_value=True):
            task._press_open_prompt()
        self.assertEqual(send_key.call_args[0][0], "f")
        self.assertEqual(send_key.call_args.kwargs["down_time"], OPEN_PROMPT_HOLD_SEC)

    def test_press_open_prompt_fails_with_evidence_when_dialog_missing(self):
        task = FakeStamina()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "_wait_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._press_open_prompt()
        self.assertIn(ENTER_DUNGEON_TEXT, str(ctx.exception))
        shot.assert_called_once_with("stamina_dialog_failed")

    def test_press_open_prompt_retries_f_once_when_prompt_still_visible(self):
        # 2026-12-27 实机：识别到「开启历练」后按 F 被吞，提示仍在但 18s 没进详情页 → 提示仍在时重按一次
        task = FakeStamina()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_dungeon_dialog", side_effect=[False, True]), \
                mock.patch.object(task, "_prompt_visible", return_value=True):
            task._press_open_prompt()
        self.assertEqual([call[0][0] for call in send_key.call_args_list], ["f", "f"])
        self.assertTrue(any("重按 F" in line for line in task.logs))

    def test_press_open_prompt_does_not_retry_after_prompt_gone(self):
        task = FakeStamina()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_prompt_visible", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._press_open_prompt()
        self.assertEqual([call[0][0] for call in send_key.call_args_list], ["f"])
        shot.assert_called_once_with("stamina_dialog_failed")


class WaitAtEntranceTest(unittest.TestCase):
    def test_direct_arrival_does_not_click_quick_move(self):
        task = FakeStamina()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_at_entrance", return_value=True), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._wait_at_entrance(timeout=0))
        click.assert_not_called()

    def test_map_page_clicks_quick_move_then_arrives(self):
        task = FakeStamina()
        quick = make_box(QUICK_MOVE_TEXT, 1579, 974, 94, 28)
        arrivals = {"n": 0, "flags": []}

        def at_entrance(quick_move_clicked=False):
            arrivals["n"] += 1
            arrivals["flags"].append(quick_move_clicked)
            return arrivals["n"] >= 2

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", return_value=[quick]), \
                mock.patch.object(task, "_at_entrance", side_effect=at_entrance), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._wait_at_entrance(timeout=5))
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], quick)
        self.assertEqual(arrivals["flags"], [True, True])

    def test_timeout_returns_false(self):
        task = FakeStamina()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_at_entrance", return_value=False):
            self.assertFalse(task._wait_at_entrance(timeout=0))


class AtEntranceTest(unittest.TestCase):
    def test_quick_move_arrival_accepts_main_world_without_map_text(self):
        # 2026-12-29 实机：快速移动后地图页关闭，主世界传送点不显示副本名/分类名
        task = FakeStamina()
        with mock.patch.object(task, "_is_main_world", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[]):
            self.assertTrue(task._at_entrance(quick_move_clicked=True))
            self.assertFalse(task._at_entrance())

    def test_quick_move_button_still_visible_is_not_arrival(self):
        task = FakeStamina()
        quick = make_box(QUICK_MOVE_TEXT, 1579, 974, 94, 28)

        def find_boxes(text):
            return [quick] if text == QUICK_MOVE_TEXT else []

        with mock.patch.object(task, "_is_main_world", return_value=True), \
                mock.patch.object(task, "_find_boxes", side_effect=find_boxes):
            self.assertFalse(task._at_entrance(quick_move_clicked=True))

    def test_map_page_closes_after_quick_move_arrives_without_dungeon_name(self):
        task = FakeStamina()
        quick = make_box(QUICK_MOVE_TEXT, 1579, 974, 94, 28)
        calls = {"n": 0}

        def find_boxes(text):
            if text == QUICK_MOVE_TEXT:
                calls["n"] += 1
                return [quick] if calls["n"] == 1 else []
            return []

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_main_world", return_value=True), \
                mock.patch.object(task, "_find_boxes", side_effect=find_boxes), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            self.assertEqual(task._wait_at_entrance_status(timeout=5), "arrived")
        click.assert_called_once()


class EnterDungeonTest(unittest.TestCase):
    def test_clicks_enter_button_and_waits_combat(self):
        task = FakeStamina()
        button = make_box(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34)
        with mock.patch.object(task, "_find_boxes", return_value=[button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_combat_started", return_value=True):
            task._enter_dungeon()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], button)

    def test_missing_enter_button_fails_with_evidence(self):
        task = FakeStamina()
        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException):
                task._enter_dungeon()
        shot.assert_called_once_with("stamina_enter_button_missing")

    def test_combat_hud_missing_fails_with_evidence(self):
        task = FakeStamina()
        button = make_box(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34)
        with mock.patch.object(task, "_find_boxes", return_value=[button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_combat_started", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._enter_dungeon()
        self.assertIn(COMBAT_MARKER_TEXT, str(ctx.exception))
        shot.assert_called_once_with("stamina_enter_failed")


class RunTest(unittest.TestCase):
    def test_run_requires_admin(self):
        task = FakeStamina()
        with mock.patch("tasks.stamina.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("管理员", str(ctx.exception))

    def test_run_happy_path_order(self):
        task = FakeStamina()
        with mock.patch("tasks.stamina.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_ensure_main_world") as ensure_world, \
                mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_select_training_category") as select_category, \
                mock.patch.object(task, "_open_dungeon_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt") as approach, \
                mock.patch.object(task, "_press_open_prompt") as press, \
                mock.patch.object(task, "_enter_dungeon") as enter:
            task.run()
        attach.assert_called_once()
        ensure_world.assert_called_once()
        open_tab.assert_called_once()
        select_category.assert_called_once()
        open_entry.assert_called_once()
        approach.assert_called_once()
        press.assert_called_once()
        enter.assert_called_once()
        self.assertTrue(any("实战锻炼" in line for line in task.logs))


class TrainingReturnToMainWorldTest(unittest.TestCase):
    def test_prefers_host_return_helper(self):
        task = FakeStamina()
        task._return_to_main_world = mock.Mock()
        with mock.patch.object(task, "send_key") as send:
            task._training_return_to_main_world()
        task._return_to_main_world.assert_called_once()
        send.assert_not_called()

    def test_escapes_until_main_world(self):
        task = FakeStamina()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_main_world", side_effect=[False, True]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send, \
                mock.patch.object(task, "_wait_main_world", return_value=True), \
                mock.patch.object(task, "_ui_timeout", return_value=1):
            task._training_return_to_main_world()
        send.assert_called_once_with("esc", after_sleep=1.5)

    def test_fails_with_evidence_when_never_main_world(self):
        task = FakeStamina()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_main_world", return_value=False), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send, \
                mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "_ui_timeout", return_value=1), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._training_return_to_main_world()
        self.assertIn("回到主世界", str(ctx.exception))
        self.assertEqual(send.call_count, 3)
        shot.assert_called_once_with("training_return_world_failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
