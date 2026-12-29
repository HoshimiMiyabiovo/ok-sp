"""GameTaskBase 公共工具的离线测试（2026-12-27 实机验收后补）：不连真实游戏窗口。

- `_wait_main_world(stop_on_esc_menu=True)`：逐级 ESC 退回主世界时，ESC 菜单已打开就提前返回，
  不再干等 UI Timeout（实机：待办/漫游等二级页面回主世界要按两次 ESC，旧实现每次等满 15s）；
- `scroll`：鼠标滚轮也是真实输入，必须过输入守卫。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, Box, TaskDisabledException
from ok.device.interaction import PynputInteraction
from tasks.game_base import ESC_MENU_MARKER_TEXTS, GAME_DIALOG_HOLD_SEC, GameTaskBase


class WaitTask(GameTaskBase):
    """只驱动 _wait_main_world 所需的三个钩子。"""

    def __init__(self, main_world_results, ocr_boxes, step_seconds=1.0):
        self.config = {}
        self.logs = []
        self.main_world_results = iter(main_world_results)
        self.ocr_boxes = ocr_boxes
        self.step = step_seconds
        self.clock = [0.0]
        self.ocr_calls = 0

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _foreground_frame(self):
        self.clock[0] += self.step

    def _is_main_world(self):
        try:
            return bool(next(self.main_world_results))
        except StopIteration:
            return False

    def ocr(self, *args, **kwargs):
        self.ocr_calls += 1
        return [SimpleNamespace(name=name, x=0, y=0, width=10, height=10) for name in self.ocr_boxes]

    def _safe_sleep(self, seconds):
        self.clock[0] += seconds


class WaitMainWorldEscMenuTest(unittest.TestCase):
    def _run(self, task, timeout, **kwargs):
        with mock.patch("tasks.game_base.time.time", side_effect=lambda: task.clock[0]):
            return task._wait_main_world(timeout, **kwargs)

    def test_esc_menu_open_returns_immediately_for_next_esc(self):
        task = WaitTask([False, False, False], ["城中大事", "待办事项", "商城"])
        with mock.patch("tasks.game_base.time.time", side_effect=lambda: task.clock[0]):
            started = task.clock[0]
            result = task._wait_main_world(15, stop_on_esc_menu=True)
        self.assertFalse(result)
        self.assertLessEqual(task.clock[0] - started, 2.5, "ESC 菜单已开就应立刻返回，不等满 15s")
        self.assertTrue(any("ESC 菜单已打开" in line for line in task.logs))

    def test_without_flag_behaviour_is_unchanged(self):
        task = WaitTask([False] * 5, ["城中大事", "待办事项"])
        self.assertFalse(self._run(task, 3))
        self.assertGreaterEqual(task.clock[0], 3)

    def test_partial_menu_text_is_not_treated_as_menu(self):
        task = WaitTask([False] * 5, ["城中大事", "拾星入夜"])
        self.assertFalse(self._run(task, 3, stop_on_esc_menu=True))
        self.assertGreaterEqual(task.clock[0], 3)
        self.assertFalse(any("ESC 菜单已打开" in line for line in task.logs))

    def test_main_world_wins_over_menu(self):
        # 已经在主世界时根本不看菜单（每轮先判主世界）
        task = WaitTask([True], ["城中大事", "待办事项"])
        self.assertTrue(self._run(task, 15, stop_on_esc_menu=True))
        self.assertEqual(task.ocr_calls, 0)
        # 菜单先出现、随后才回主世界：调用方按下一次 ESC 后再等，照样能确认主世界
        task = WaitTask([False, True], ["城中大事", "待办事项"])
        self.assertFalse(self._run(task, 15, stop_on_esc_menu=True))
        task.main_world_results = iter([True])
        self.assertTrue(self._run(task, 15, stop_on_esc_menu=True))

    def test_marker_texts_match_live_esc_menu(self):
        self.assertEqual(ESC_MENU_MARKER_TEXTS, ("城中大事", "待办事项"))


class GuardedScrollTest(unittest.TestCase):
    def test_scroll_is_rejected_by_input_guard(self):
        task = GameTaskBase.__new__(GameTaskBase)
        task.config = {}
        with mock.patch.object(task, "_authorize_input",
                               side_effect=TaskDisabledException("stopped")), \
                mock.patch.object(BaseTask, "scroll") as base_scroll:
            with self.assertRaises(TaskDisabledException):
                task.scroll(185, 600, -6)
        base_scroll.assert_not_called()

    def test_scroll_passes_through_when_authorized(self):
        task = GameTaskBase.__new__(GameTaskBase)
        task.config = {}
        with mock.patch.object(task, "_authorize_input", return_value=None), \
                mock.patch.object(BaseTask, "scroll", return_value="sent") as base_scroll:
            self.assertEqual(task.scroll(185, 600, 6), "sent")
        base_scroll.assert_called_once_with(185, 600, 6)


class _FakePynputInteraction(PynputInteraction):
    """不调用父类 __init__ 的 Pynput 交互桩：只为让 isinstance 分支成立并给出绝对坐标映射。"""

    def __init__(self):
        self.capture = SimpleNamespace(get_abs_cords=lambda x, y: (x + 10, y + 20))


class CursorClickBoxTest(unittest.TestCase):
    def _task(self, interaction):
        task = GameTaskBase.__new__(GameTaskBase)
        task.config = {}
        task._executor = SimpleNamespace(interaction=interaction)
        task._ensure_foreground = lambda: None
        task._authorize_input = lambda: None
        task.send_key_down = mock.Mock()
        task.send_key_up = mock.Mock()
        task.click = mock.Mock(return_value="clicked")
        return task

    def test_alt_cursor_click_holds_alt_then_pynput_clicks(self):
        task = self._task(_FakePynputInteraction())
        with mock.patch("tasks.game_base.pynput_slow_click") as slow, \
                mock.patch("tasks.game_base.time.sleep"):
            result = task.cursor_click_box(Box(100, 200, 40, 20, 1.0, "talk"))
        self.assertTrue(result)
        task.send_key_down.assert_called_once_with("alt")
        task.send_key_up.assert_called_once_with("alt")
        slow.assert_called_once_with(130, 230, hold=GAME_DIALOG_HOLD_SEC)
        task.click.assert_not_called()

    def test_alt_is_released_even_if_click_raises(self):
        task = self._task(_FakePynputInteraction())
        with mock.patch("tasks.game_base.pynput_slow_click", side_effect=RuntimeError("boom")), \
                mock.patch("tasks.game_base.time.sleep"):
            with self.assertRaises(RuntimeError):
                task.cursor_click_box(Box(100, 200, 40, 20, 1.0, "talk"))
        task.send_key_up.assert_called_once_with("alt")

    def test_non_pynput_falls_back_to_framework_click(self):
        task = self._task(object())
        self.assertEqual(task.cursor_click_box(Box(100, 200, 40, 20, 1.0, "talk")), "clicked")
        task.click.assert_called_once_with(120, 210, down_time=GAME_DIALOG_HOLD_SEC, after_sleep=1)
        task.send_key_down.assert_not_called()


class ClaimJournalGuardLogTest(unittest.TestCase):
    def test_pending_journal_logs_reason_before_raising(self):
        # 2026-12-29 11:31 实机：LauncherTask 撞上 daily-pending.json 只抛异常、不落日志，
        # runner 取上一行界面日志误报成「标题页已消失，游戏进入加载」；先在日志里写明原因。
        from tasks.framework.journal import PendingOperationError

        class PendingJournal:
            path = "configs/daily-pending.json"

            def assert_clear(self):
                raise PendingOperationError("存在未核验记录 stamina:claim_training_reward")

        task = WaitTask([True], [])
        task._claim_journal_override = PendingJournal()
        with self.assertRaises(TaskDisabledException) as ctx:
            task._assert_claim_journal_clear()
        self.assertIn("daily-pending.json", str(ctx.exception))
        self.assertIn("人工核对", str(ctx.exception))
        self.assertEqual(len(task.logs), 1)
        self.assertIn("待核验记录阻止操作", task.logs[0])
        self.assertIn("daily-pending.json", task.logs[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
