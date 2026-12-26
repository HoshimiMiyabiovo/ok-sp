"""历练细节增强离线测试：24 座副本清单、未解锁传送点自动换本、接近障碍跳跃脱困。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException

from tasks import training_dungeons
from tasks.stamina import LockedWaypointError, StaminaTask
from tasks.training_flow import TrainingFlowMixin


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class FakeStamina(StaminaTask):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(check_enabled=lambda: None)
        self.logs = []
        self.shots = []
        self.keys = []
        self.key_events = []
        self.clicks = []

    def log_info(self, message, *args):
        self.logs.append(str(message % args if args else message))

    def screenshot(self, name=None, **_kwargs):
        self.shots.append(name)

    def ocr(self, **_kwargs):
        return []

    def _ensure_foreground(self):
        pass

    def _foreground_frame(self):
        pass

    def _safe_sleep(self, _seconds):
        pass

    def send_key(self, key, after_sleep=0, **_kwargs):
        self.keys.append((key, after_sleep))

    def send_key_down(self, key):
        self.key_events.append(("down", key))

    def send_key_up(self, key):
        self.key_events.append(("up", key))

    def click(self, target, **_kwargs):
        self.clicks.append(target)


class TwentyFourDungeonsTest(unittest.TestCase):
    def test_dungeon_count_is_24_with_new_dungeons(self):
        self.assertEqual(training_dungeons.dungeon_count(), 24)
        self.assertEqual(len(training_dungeons.all_dungeons()), 24)
        self.assertEqual(len(training_dungeons.dungeon_names("日常筹备")), 3)
        self.assertEqual(len(training_dungeons.dungeon_names("潜质探索")), 7)
        self.assertEqual(len(training_dungeons.dungeon_names("行装整顿")), 6)
        self.assertEqual(len(training_dungeons.dungeon_names("手法积累")), 6)
        self.assertEqual(len(training_dungeons.dungeon_names("重案回顾")), 2)

        for cat, name, cost in (
            ("行装整顿", "异国的挑战", 30),
            ("行装整顿", "骑士的决斗", 30),
            ("重案回顾", "告别与焚毁", 60),
        ):
            self.assertEqual(training_dungeons.validate_selection(cat, name), "")
            self.assertEqual(training_dungeons.training_cost(cat, name), cost)

        corrupt = training_dungeons.find_dungeon("潜质探索", "腐化实验")
        self.assertTrue(corrupt.get("needs_scroll"))

    def test_fallback_dungeons_excludes_current(self):
        fb = training_dungeons.fallback_dungeons("日常筹备", "实战锻炼")
        self.assertEqual(fb, ("动机分析", "资金筹集"))
        fb_weekly = training_dungeons.fallback_dungeons("重案回顾", "永恒与瞬息")
        self.assertEqual(fb_weekly, ("告别与焚毁",))


class LockedWaypointFallbackTest(unittest.TestCase):
    def test_is_waypoint_locked_requires_no_quick_move(self):
        task = FakeStamina()
        with mock.patch.object(task, "_at_entrance", return_value=False), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_find_boxes_containing",
                                  side_effect=lambda t: [make_box("追踪")] if t == "追踪" else []):
            self.assertTrue(task._is_waypoint_locked())

        with mock.patch.object(task, "_at_entrance", return_value=False), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_find_boxes", return_value=[make_box("快速移动")]):
            self.assertFalse(task._is_waypoint_locked())

    def test_wait_at_entrance_detects_locked_after_two_frames(self):
        task = FakeStamina()
        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_at_entrance", return_value=False), \
                mock.patch.object(task, "_is_waypoint_locked", return_value=True):
            status = task._wait_at_entrance_status(timeout=5)
        self.assertEqual(status, "locked")
        self.assertEqual(task._last_entrance_status, "locked")

    def test_open_dungeon_entry_with_fallback_switches_to_next(self):
        task = FakeStamina({
            "Training Category": "日常筹备",
            "Training Dungeon": "实战锻炼",
            "Auto Skip Locked Dungeon": True,
        })
        tried = []

        def fake_open():
            name = task._training_dungeon_name()
            tried.append(name)
            if name == "实战锻炼":
                raise LockedWaypointError("日常筹备", name, "未解锁")
            return None

        with mock.patch.object(task, "_open_dungeon_entry", side_effect=fake_open), \
                mock.patch.object(task, "_training_cards_visible", return_value=True):
            picked = task._open_dungeon_entry_with_fallback()
        self.assertEqual(picked, "动机分析")
        self.assertEqual(tried, ["实战锻炼", "动机分析"])
        self.assertTrue(any("未解锁自动换本" in line for line in task.logs))

    def test_all_locked_fails_with_evidence(self):
        task = FakeStamina({
            "Training Category": "重案回顾",
            "Training Dungeon": "永恒与瞬息",
            "Auto Skip Locked Dungeon": True,
        })
        with mock.patch.object(task, "_open_dungeon_entry",
                               side_effect=LockedWaypointError("重案回顾", "x", "未解锁")), \
                mock.patch.object(task, "_training_cards_visible", return_value=True):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_dungeon_entry_with_fallback()
        self.assertIn("所有候选副本传送点均未解锁", str(ctx.exception))
        self.assertEqual(task.shots, ["stamina_all_waypoints_locked"])

    def test_disabled_auto_skip_fails_immediately(self):
        task = FakeStamina({
            "Training Category": "日常筹备",
            "Training Dungeon": "实战锻炼",
            "Auto Skip Locked Dungeon": False,
        })
        with mock.patch.object(task, "_open_dungeon_entry",
                               side_effect=LockedWaypointError("日常筹备", "实战锻炼", "未解锁")):
            with self.assertRaises(TaskDisabledException):
                task._open_dungeon_entry_with_fallback()
        self.assertEqual(task.shots, ["stamina_waypoint_locked"])

    def test_approach_obstacle_unstuck_jumps_when_enabled(self):
        task = FakeStamina({"Max Approach Steps": 1, "Approach Obstacle Unstuck": True})
        with mock.patch.object(task, "_prompt_visible", side_effect=[False, False, False, False, True]), \
                mock.patch.object(task, "_step_key") as step:
            task._approach_open_prompt()
        self.assertIn(("space", 0.12), task.keys)
        self.assertIn(("down", "w"), task.key_events)
        self.assertIn(("up", "w"), task.key_events)
        self.assertTrue(any("d" == c.args[0] for c in step.call_args_list))


class FakeFlowHost(TrainingFlowMixin):
    def __init__(self):
        self.config = {
            "Training Queue": "实战锻炼x1;动机分析x1",
            "Training Stamina Budget": 60,
            "Training Multiplier": "single",
            "Training Reserve Stamina": 0,
            "Training Category": "日常筹备",
            "Training Dungeon": "实战锻炼",
        }
        self.logs = []
        self.opened = []
        self.claimed = []

    def log_info(self, msg, *args):
        self.logs.append(str(msg % args if args else msg))

    def _training_max_unlocked_tier(self):
        return None

    def _reset_training_ledger(self):
        self._training_ledger = None

    def _open_training_tab(self):
        pass

    def _read_training_scene_stamina(self):
        return (120, 240)

    def _select_training_category(self):
        pass

    def _open_dungeon_entry(self):
        name = self._training_ledger["dungeon"]
        self.opened.append(name)
        if name == "实战锻炼":
            raise LockedWaypointError("日常筹备", name, "未解锁")

    def _approach_open_prompt(self):
        pass

    def _press_open_prompt(self):
        pass

    def _enter_dungeon(self):
        pass

    def _wait_training_dungeon_finished(self, _idx, weekly=False, trial=False):
        return "cleared"

    def _claim_training_reward(self, idx, repeat=False):
        name = self._training_ledger["dungeon"]
        self.claimed.append(name)
        return {"run": idx, "dungeon": name, "cost": 30}

    def _training_return_to_main_world(self):
        pass

    def _training_multiplier_mode(self):
        return "single"

    def _cfg_int(self, key, default=0):
        return int(self.config.get(key, default))

    def _cfg_bool(self, key, default=False):
        return bool(self.config.get(key, default))

    def _cfg_float(self, key, default=0.0):
        return float(self.config.get(key, default))

    def _training_repeat_in_place(self):
        return False


class QueueLockedSkipTest(unittest.TestCase):
    def test_queue_skips_locked_dungeon_and_runs_next(self):
        host = FakeFlowHost()
        res = host.run_training_session()
        self.assertTrue(res["ok"])
        self.assertEqual(host.opened, ["实战锻炼", "动机分析"])
        self.assertEqual(host.claimed, ["动机分析"])
        self.assertTrue(any("跳过该项并继续下一项" in line for line in host.logs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
