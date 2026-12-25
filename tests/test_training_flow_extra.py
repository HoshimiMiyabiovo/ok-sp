"""历练增强流程离线测试：分类/副本/难度/周本入口、预算/倍率/预留/场次、周本领奖、
「再来一次」续战与增强会话编排（全部假帧/假 OCR/内存账本，不连真实窗口）。
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2
import numpy as np
from ok import Box, TaskDisabledException

from tasks.game_base import GameTaskBase
from tasks.stamina import (
    ENTER_DUNGEON_TEXT,
    GO_TEXT,
    StaminaFlowMixin,
)
from tasks.training_claim import (
    CLAIM_PROMPT_TEXT,
    EXIT_TRAINING_TEXT,
    TRAINING_SUCCESS_TEXT,
    TrainingClaimFlowMixin,
)
from tasks.training_flow import (
    TRAINING_SESSION_CONFIG_DESCRIPTION,
    TRAINING_SESSION_DEFAULT_CONFIG,
    TrainingFlowMixin,
)

DIALOG_FIXTURE = ROOT / "ok_templates" / "training_claim_dialog.png"
DIALOG_IMAGE = cv2.imread(str(DIALOG_FIXTURE))
assert DIALOG_IMAGE is not None, DIALOG_FIXTURE


def B(name, x=0, y=0, w=100, h=30):
    return Box(x, y, w, h, 1.0, name)


def prompt_boxes():
    return [B("F", 932, 549, 26, 26), B(CLAIM_PROMPT_TEXT, 1053, 549, 92, 28)]


def dialog_boxes(stamina_text="120/240", weekly=False):
    boxes = [
        B(CLAIM_PROMPT_TEXT, 480, 270, 130, 41),
        B("可消耗精力领取对应奖励，请确认是否领取", 560, 359, 423, 32),
    ]
    if weekly:
        boxes.append(B("消耗x60获取奖励", 698, 466, 208, 26))
    else:
        boxes.append(B("消耗x30获取奖励", 698, 466, 208, 26))
        boxes.append(B("消耗x60获取2倍奖励", 690, 597, 254, 34))
    boxes.extend([B("放弃奖励", 740, 746, 96, 33), B("领取奖励", 1079, 741, 101, 41)])
    if stamina_text is not None:
        boxes.insert(0, B(stamina_text, 1737, 40, 132, 39))
    return boxes


def success_boxes(cost=30):
    return [
        B(TRAINING_SUCCESS_TEXT, 889, 214, 135, 52),
        B("获得", 936, 272, 49, 28),
        B(f"消耗：{cost}", 1149, 920, 130, 34),
        B(EXIT_TRAINING_TEXT, 656, 972, 98, 34),
        B("再来一次", 1165, 972, 96, 34),
    ]


def swapped_dialog_image():
    frame = DIALOG_IMAGE.copy()
    row1 = frame[410:545].copy()
    row2 = frame[555:690].copy()
    frame[410:545] = row2[:135]
    frame[555:690] = row1[:135]
    return frame


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        self.now += 1.0
        return self.now


class RecordingJournal:
    path = "memory"

    def __init__(self):
        self.pending = None
        self.plans = []
        self.evidence = []
        self.uncertain = []
        self.confirm_calls = 0

    def has_pending(self):
        return self.pending is not None

    def pending_message(self):
        return "存在未核验记录" if self.pending is not None else ""

    def assert_clear(self):
        if self.pending is not None:
            raise AssertionError("pending")

    def begin(self, plan):
        self.assert_clear()
        self.pending = plan
        self.plans.append(plan)
        return "token"

    def confirm(self, token, evidence=""):
        if self.pending is None:
            raise AssertionError("no pending")
        if not str(evidence).strip():
            raise AssertionError("empty evidence")
        self.pending = None
        self.confirm_calls += 1
        self.evidence.append(str(evidence))

    def mark_uncertain(self, token, reason):
        self.uncertain.append(str(reason))


class FakeTrainingTask(TrainingFlowMixin, StaminaFlowMixin, TrainingClaimFlowMixin, GameTaskBase):
    """绕过 BaseTask.__init__：脚本化帧队列 + 记录点击/按键/账本。"""

    def __init__(self, config=None, frames=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(
            frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
            check_enabled=lambda: None,
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            current_task=None,
        )
        self.logs = []
        self.shots = []
        self.keys = []
        self.clicks = []
        self.turns = []
        self.steps = []
        self.sleeps = []
        self.world_waits = []
        self.move_returns = True
        self.main_world_returns = True
        self.main_world_now = True
        self._claim_journal_override = RecordingJournal()
        self._frames = list(frames or [])
        self._frame_index = -1
        self._boxes = []
        self._enabled = True
        self.marker_matches = []

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    log_debug = log_info
    log_warning = log_info
    log_error = log_info

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    # ---- 脚本化帧/OCR ----

    def _foreground_frame(self):
        if not self._frames:
            return
        if self._frame_index + 1 < len(self._frames):
            self._frame_index += 1
        item = self._frames[self._frame_index]
        if isinstance(item, tuple):
            image, boxes = item
            if image is not None:
                self._executor.frame = image
            self._boxes = list(boxes)
        else:
            self._boxes = list(item)

    def ocr(self, match=None, log=False, **kwargs):
        boxes = list(self._boxes)
        if match is None:
            return boxes
        patterns = list(match) if isinstance(match, (list, tuple)) else [match]
        matched = []
        for box in boxes:
            name = self._box_text(box)
            for pattern in patterns:
                if hasattr(pattern, "search") and pattern.search(name):
                    matched.append(box)
                    break
        return matched

    def find_feature(self, feature_name=None, **kwargs):
        return list(self.marker_matches)

    def _ensure_foreground(self):
        pass

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)

    def screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
        self.shots.append(name)

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        self.keys.append((key, after_sleep))

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
              down_time=0.02, after_sleep=0, key="left", hcenter=False, vcenter=False):
        if hasattr(x, "name"):
            self.clicks.append((self._box_text(x), round(x.x + x.width / 2),
                                round(x.y + x.height / 2)))
        else:
            self.clicks.append((name, x, y))

    def move_mouse_relative(self, dx, dy=0):
        self.turns.append((int(dx), int(dy)))
        return self.move_returns

    def _step_key(self, key, seconds):
        self.steps.append((key, seconds))

    def _wait_main_world(self, timeout):
        self.world_waits.append(timeout)
        return self.main_world_returns

    def _is_main_world(self):
        return self.main_world_now


def run_claim(task, run_index=1, repeat=False):
    with mock.patch("tasks.training_claim.time.time", FakeClock().time):
        return task._claim_training_reward(run_index, repeat=repeat)


class StaminaFlowConfigTest(unittest.TestCase):
    def test_category_selection_uses_config(self):
        task = FakeTrainingTask({"Training Category": "行装整顿", "Training Dungeon": "狼王的狩猎"})
        category_box = B("行装整顿", 100, 300, 120, 30)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes",
                                  side_effect=lambda text: [category_box] if text == "行装整顿"
                                  else [B(text, 400, 300, 100, 30)]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            task._select_training_category()
        click.assert_called_once_with(category_box, after_sleep=1.5)
        self.assertTrue(task.has_log("行装整顿"))

    def test_invalid_selection_fails_before_input(self):
        task = FakeTrainingTask({"Training Category": "日常筹备", "Training Dungeon": "狼王的狩猎"})
        with mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._select_training_category()
        self.assertIn("没有副本", str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("stamina_selection_invalid")

    def test_open_dungeon_entry_uses_configured_dungeon(self):
        task = FakeTrainingTask({"Training Dungeon": "动机分析"})
        card = B("动机分析", 1100, 305, 104, 34)
        go = B(GO_TEXT, 1140, 440, 56, 38)
        other_go = B(GO_TEXT, 842, 440, 56, 38)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes",
                                  side_effect=lambda text: [card] if text == "动机分析"
                                  else ([go, other_go] if text == GO_TEXT else [])), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_at_entrance", return_value=True):
            task._open_dungeon_entry()
        click.assert_called_once_with(go, after_sleep=1.5)
        self.assertTrue(task.has_log("动机分析"))

    def test_weekly_direct_detail_skips_entrance_and_prompt(self):
        task = FakeTrainingTask({"Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息"})
        card = B("永恒与瞬息", 500, 300, 140, 34)
        go = B(GO_TEXT, 540, 440, 56, 38)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes",
                                  side_effect=lambda text: [card] if text == "永恒与瞬息"
                                  else ([go] if text == GO_TEXT else [])), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=True), \
                mock.patch.object(task, "_wait_at_entrance") as wait_entrance:
            task._open_dungeon_entry()
        click.assert_called_once_with(go, after_sleep=1.5)
        wait_entrance.assert_not_called()
        self.assertTrue(task._training_detail_open)
        with mock.patch.object(task, "_prompt_visible") as prompt, \
                mock.patch.object(task, "_step_key") as step:
            task._approach_open_prompt()
        prompt.assert_not_called()
        step.assert_not_called()
        with mock.patch.object(task, "send_key") as send_key:
            task._press_open_prompt()
        send_key.assert_not_called()

    def test_difficulty_switch_clicks_configured_coords_and_verifies_title(self):
        task = FakeTrainingTask({
            "Training Select Difficulty": True,
            "Training Difficulty": 3,
            "Training Max Unlocked Tier": 6,
            "Training Difficulty Option X": 159,
            "Training Difficulty Option Y First": 174,
            "Training Difficulty Option Y Step": 81,
        }, frames=[
            (None, [B("实战锻炼·一阶", 950, 60, 240, 40)]),
            (None, [B("实战锻炼·三阶", 950, 60, 240, 40)]),
        ])
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            tier = task._select_training_difficulty()
        self.assertEqual(tier, 3)
        click.assert_called_once_with(159, 336, after_sleep=1.5)
        self.assertTrue(task.has_log("切换历练难度"))
        self.assertTrue(task.has_log("已切换到难度 三阶"))

    def test_difficulty_auto_uses_highest_unlocked(self):
        task = FakeTrainingTask({
            "Training Select Difficulty": True,
            "Training Difficulty": "auto",
            "Training Max Unlocked Tier": 5,
            "Training Difficulty Option X": 159,
            "Training Difficulty Option Y First": 174,
            "Training Difficulty Option Y Step": 81,
        }, frames=[
            (None, [B("实战锻炼·一阶", 950, 60, 240, 40)]),
            (None, [B("实战锻炼·五阶", 950, 60, 240, 40)]),
        ])
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            tier = task._select_training_difficulty()
        self.assertEqual(tier, 5)
        click.assert_called_once_with(159, 498, after_sleep=1.5)

    def test_difficulty_auto_without_max_unlocked_fails_without_click(self):
        task = FakeTrainingTask({
            "Training Select Difficulty": True,
            "Training Difficulty": "auto",
        }, frames=[(None, [B("实战锻炼·一阶", 950, 60, 240, 40)])])
        with mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[B("实战锻炼·一阶", 950, 60, 240, 40)]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._select_training_difficulty()
        self.assertIn("最高已解锁", str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("stamina_difficulty_unresolved")

    def test_difficulty_missing_coords_or_title_fails(self):
        task = FakeTrainingTask({
            "Training Select Difficulty": True, "Training Difficulty": 3,
            "Training Max Unlocked Tier": 6,
        })
        with mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[B("实战锻炼·一阶", 950, 60, 240, 40)]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._select_training_difficulty()
        self.assertIn("未配置难度选项坐标", str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("stamina_difficulty_coords_missing")
        task2 = FakeTrainingTask({"Training Select Difficulty": True, "Training Difficulty": 3})
        with mock.patch.object(task2, "ocr", return_value=[B("没有阶数", 950, 60, 240, 40)]), \
                mock.patch.object(task2, "screenshot") as shot2:
            with self.assertRaises(TaskDisabledException) as ctx2:
                task2._select_training_difficulty()
        self.assertIn("识别副本名与当前难度", str(ctx2.exception))
        shot2.assert_called_once_with("stamina_difficulty_title_unreadable")

    def test_difficulty_locked_explicit_fails(self):
        task = FakeTrainingTask({
            "Training Select Difficulty": True, "Training Difficulty": 5,
            "Training Max Unlocked Tier": 4,
        })
        with mock.patch.object(task, "ocr", return_value=[B("实战锻炼·一阶", 950, 60, 240, 40)]), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "click") as click:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._select_training_difficulty()
        self.assertIn("未解锁", str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("stamina_difficulty_unresolved")


class WeeklyEntryTest(unittest.TestCase):
    def test_weekly_quota_exhausted_confirms_then_starts_battle(self):
        dialog = [
            B("提示", 600, 260, 80, 32),
            B("可获得奖励次数已满，通过无法获得奖励，是否确认进入", 400, 330, 760, 32),
            B("取消", 500, 420, 80, 32),
            B("确认", 720, 420, 80, 32),
        ]
        party = [
            B("搭档", 60, 20, 100, 36),
            B("快速编队", 880, 640, 100, 34),
            B("开始战斗", 1110, 640, 120, 34),
        ]
        detail = [
            B("永恒与瞬息·一阶", 950, 60, 240, 40),
            B("本周可收取奖励次数:0/3", 40, 70, 260, 26),
            B(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34),
        ]
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
        }, frames=[
            (None, detail),
            (None, dialog),
            (None, party),
            (None, [B("击败所有敌人：0/10", 76, 260, 190, 20)]),
        ])
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            task._enter_dungeon()
        self.assertTrue(task._training_weekly_trial)
        self.assertEqual([c.args[0].name for c in click.call_args_list],
                         [ENTER_DUNGEON_TEXT, "确认", "开始战斗"])
        self.assertNotIn("快速编队", [c.args[0].name for c in click.call_args_list])
        self.assertTrue(task.has_log("本周奖励次数已满"))
        self.assertTrue(task.has_log("沿用当前编队"))
        journal = task._claim_journal_override
        self.assertIsNone(journal.pending)
        self.assertEqual(journal.plans[0].action_id, "enter_dungeon")
        self.assertEqual(journal.plans[0].expected_page, "永恒与瞬息")

    def test_weekly_with_quota_starts_battle_without_confirm(self):
        party = [B("搭档", 60, 20, 100, 36), B("开始战斗", 1110, 640, 120, 34)]
        detail = [
            B("永恒与瞬息·一阶", 950, 60, 240, 40),
            B("本周可收取奖励次数:2/3", 40, 70, 260, 26),
            B(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34),
        ]
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
        }, frames=[
            (None, detail),
            (None, party),
            (None, [B("击败所有敌人：0/10", 76, 260, 190, 20)]),
        ])
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            task._enter_dungeon()
        self.assertFalse(task._training_weekly_trial)
        self.assertEqual([c.args[0].name for c in click.call_args_list],
                         [ENTER_DUNGEON_TEXT, "开始战斗"])
        self.assertEqual(task._training_weekly_quota, 2)

    def test_weekly_quota_unreadable_fails_without_input(self):
        detail = [B("永恒与瞬息·一阶", 950, 60, 240, 40), B(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34)]
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
        }, frames=[(None, detail)])
        with mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=detail):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._enter_dungeon()
        self.assertIn("本周可收取奖励次数", str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("stamina_weekly_quota_unreadable")
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_weekly_confirm_dialog_missing_buttons_fails(self):
        detail = [
            B("永恒与瞬息·一阶", 950, 60, 240, 40),
            B("本周可收取奖励次数:0/3", 40, 70, 260, 26),
            B(ENTER_DUNGEON_TEXT, 1618, 971, 100, 34),
        ]
        dialog = [B("提示", 600, 260, 80, 32),
                  B("可获得奖励次数已满，通过无法获得奖励，是否确认进入", 400, 330, 760, 32)]
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
        }, frames=[(None, detail), (None, dialog)])
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._enter_dungeon()
        self.assertIn("未同时识别到提示", str(ctx.exception))
        self.assertEqual([c.args[0].name for c in click.call_args_list], [ENTER_DUNGEON_TEXT])
        shot.assert_called_once_with("stamina_weekly_confirm_missing")
        self.assertIsNotNone(task._claim_journal_override.pending)


class ClaimPlanTest(unittest.TestCase):
    def _claim_frames(self, stamina_text="120/240", cost=30, weekly=False):
        return [
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes(stamina_text, weekly=weekly)),
            (None, success_boxes(cost)),
            (None, success_boxes(cost)),
        ]

    def test_budget_stops_before_third_claim(self):
        frames = (self._claim_frames("120/240", 30) + self._claim_frames("90/240", 30)
                  + self._claim_frames("60/240", 30))
        task = FakeTrainingTask({
            "Training Stamina Budget": 60, "Training Max Runs": 2, "Training Multiplier": "single",
        }, frames=frames)
        first = run_claim(task, 1)
        second = run_claim(task, 2)
        self.assertEqual(first["cost"], 30)
        self.assertEqual(second["cost"], 30)
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 3)
        self.assertIn("预算不足", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_budget_stopped"])
        self.assertEqual(task._claim_journal_override.confirm_calls, 2)
        self.assertEqual(task._training_ledger["spent"], 60)
        self.assertEqual(task._training_ledger["expected_stamina"], 60)

    def test_claim_scene_stamina_mismatch_fails_without_claim_click(self):
        frames = self._claim_frames("120/240", 30) + [
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("80/240")),
        ]
        task = FakeTrainingTask({
            "Training Stamina Budget": 120, "Training Multiplier": "single",
        }, frames=frames)
        run_claim(task, 1)
        clicks_before = list(task.clicks)
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 2)
        self.assertIn("领奖前精力核对失败", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_stamina_mismatch"])
        self.assertEqual(task.clicks, clicks_before)
        self.assertEqual(task._claim_journal_override.confirm_calls, 1)

    def test_reserve_protected_before_claim(self):
        task = FakeTrainingTask({
            "Training Stamina Reserve": 100, "Training Reserve Stamina": 100,
            "Training Multiplier": "single",
        }, frames=[(None, prompt_boxes()), (DIALOG_IMAGE, dialog_boxes("120/240"))])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("预留精力", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_reserve_protected"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_auto_multiplier_double_then_single(self):
        frames = [
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("120/240")),
            (swapped_dialog_image(), dialog_boxes("120/240")),
            (None, success_boxes(60)),
            (None, success_boxes(60)),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("60/240")),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("30/240")),
        ]
        task = FakeTrainingTask({
            "Training Stamina Budget": 90, "Training Multiplier": "auto",
            "Training Max Runs": 3,
        }, frames=frames)
        first = run_claim(task, 1)
        second = run_claim(task, 2)
        self.assertEqual((first["multiplier"], first["cost"]), (2, 60))
        self.assertEqual((second["multiplier"], second["cost"]), (1, 30))
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 3)
        self.assertIn("预算不足", str(ctx.exception))
        self.assertEqual(task._training_ledger["spent"], 90)
        self.assertEqual(task._training_ledger["expected_stamina"], 30)
        self.assertEqual(task._claim_journal_override.confirm_calls, 2)
        self.assertIn("消耗：60", task._claim_journal_override.plans[0].expected_effect)
        self.assertIn("消耗：30", task._claim_journal_override.plans[1].expected_effect)

    def test_weekly_single_tier_claim_and_quota_decrement(self):
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
            "Training Stamina Budget": 60, "Training Max Runs": 1, "Training Multiplier": "single",
        }, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("180/240", weekly=True)),
            (None, success_boxes(60)),
            (None, success_boxes(60)),
        ])
        task._training_weekly_quota = 2
        claim = run_claim(task, 1)
        self.assertEqual((claim["multiplier"], claim["cost"]), (1, 60))
        self.assertEqual(task._training_ledger["weekly_quota"], 1)
        self.assertEqual(task._training_ledger["spent"], 60)
        self.assertIn("消耗：60", task._claim_journal_override.plans[0].expected_effect)
        self.assertEqual(task.clicks[0], (CLAIM_PROMPT_TEXT, 1130, 762))
        self.assertEqual(task.clicks[1], (EXIT_TRAINING_TEXT, 705, 989))

    def test_weekly_quota_exhausted_or_double_rejected(self):
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
            "Training Stamina Budget": 60, "Training Max Runs": 1, "Training Multiplier": "single",
        }, frames=[(None, prompt_boxes()),
                    (DIALOG_IMAGE, dialog_boxes("180/240", weekly=True))])
        task._training_weekly_quota = 0
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("本周奖励次数已用完", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_weekly_quota_exhausted"])
        self.assertEqual(task.clicks, [])
        task2 = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
            "Training Stamina Budget": 120, "Training Max Runs": 1, "Training Multiplier": "double",
        }, frames=[(None, prompt_boxes()),
                    (DIALOG_IMAGE, dialog_boxes("180/240", weekly=True))])
        task2._training_weekly_quota = 2
        with self.assertRaises(TaskDisabledException) as ctx2:
            run_claim(task2, 1)
        self.assertIn("只有单倍 x1", str(ctx2.exception))
        self.assertEqual(task2.shots, ["training_claim_weekly_double_unsupported"])
        self.assertEqual(task2.clicks, [])

    def test_repeat_in_place_clicks_repeat_and_waits_combat(self):
        task = FakeTrainingTask({"Training Repeat In Place": True}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("120/240")),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        with mock.patch.object(task, "_wait_combat_started", return_value=True) as wait_combat:
            claim = run_claim(task, 1, repeat=True)
        self.assertEqual(claim["cost"], 30)
        wait_combat.assert_called_once_with()
        self.assertEqual(task.clicks[0], (CLAIM_PROMPT_TEXT, 1130, 762))
        self.assertEqual(task.clicks[1], ("再来一次", 1213, 989))
        self.assertEqual(task.world_waits, [])
        self.assertTrue(task.has_log("直接续战"))
        self.assertTrue(task.has_log("进入下一场战斗"))
        self.assertIsNone(task._claim_journal_override.pending)

    def test_repeat_missing_button_fails_without_other_click(self):
        task = FakeTrainingTask({"Training Repeat In Place": True}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("120/240")),
            (None, success_boxes(30)),
            (None, []),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1, repeat=True)
        self.assertIn("未识别到「再来一次」按钮", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_repeat_missing"])
        self.assertEqual(task.clicks, [(CLAIM_PROMPT_TEXT, 1130, 762)])


class TrainingSessionTest(unittest.TestCase):
    def test_session_default_config_covers_all_parts(self):
        cfg = TRAINING_SESSION_DEFAULT_CONFIG
        self.assertEqual(set(TRAINING_SESSION_CONFIG_DESCRIPTION), set(cfg))
        for key in ("Training Category", "Training Dungeon", "Training Difficulty",
                    "Training Multiplier", "Training Drain All", "Training Max Runs",
                    "Training Stamina Budget",
                    "Training Reserve Stamina", "Training Queue", "Training Repeat In Place",
                    "Training Max Unlocked Tier", "Training Difficulty Option X",
                    "Weekly Start Text", "Claim Reward Multiplier"):
            self.assertIn(key, cfg)
        self.assertEqual(cfg["Training Category"], "日常筹备")
        self.assertEqual(cfg["Training Dungeon"], "实战锻炼")
        self.assertFalse(cfg["Training Repeat In Place"])
        self.assertFalse(cfg["Training Select Difficulty"])

    def test_legacy_config_runs_old_order(self):
        task = FakeTrainingTask()
        order = []
        names = ("_open_training_tab", "_select_training_category", "_open_dungeon_entry",
                 "_approach_open_prompt", "_press_open_prompt", "_enter_dungeon")
        patches = [mock.patch.object(task, name, side_effect=lambda n=name: order.append(n))
                   for name in names]
        patches.append(mock.patch.object(
            task, "_wait_training_dungeon_finished",
            side_effect=lambda idx, **kw: order.append(f"wait_{idx}") or "cleared"))
        patches.append(mock.patch.object(
            task, "_claim_training_reward",
            side_effect=lambda idx, repeat=False: order.append(f"claim_{idx}") or {"run": idx, "cost": 30}))
        patches.append(mock.patch.object(task, "_read_training_scene_stamina",
                                         side_effect=AssertionError("legacy 不应读历练页精力")))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        result = task.run_training_session()
        self.assertEqual(order, list(names) + ["wait_1", "claim_1"])
        self.assertTrue(result["legacy"])
        self.assertEqual(len(result["claims"]), 1)

    def test_invalid_queue_fails_without_any_input(self):
        task = FakeTrainingTask({"Training Queue": "不存在x2", "Training Stamina Budget": 60})
        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_training_session()
        self.assertIn("历练配置/队列非法", str(ctx.exception))
        self.assertIn("没有副本", str(ctx.exception))
        open_tab.assert_not_called()
        shot.assert_called_once_with("training_plan_invalid")

    def test_zero_round_plan_skips_without_enter_or_claim(self):
        task = FakeTrainingTask({
            "Training Stamina Budget": 30, "Training Max Runs": 2, "Training Multiplier": "single",
        })
        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(20, 240)), \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_claim_training_reward") as claim:
            result = task.run_training_session()
        open_tab.assert_called_once()
        select.assert_not_called()
        enter.assert_not_called()
        claim.assert_not_called()
        self.assertTrue(result["skipped"])
        self.assertEqual(result["plan"]["planned_rounds"], 0)
        self.assertIn("精力不足", result["reason"])
        self.assertTrue(task.has_log("历练计划 0 场"))

    def test_queue_multi_round_repeat_skips_reentry(self):
        task = FakeTrainingTask({
            "Training Queue": "实战锻炼x2", "Training Stamina Budget": 90,
            "Training Multiplier": "auto", "Training Repeat In Place": True,
        })
        claims = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 60 if run_index == 1 else 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 60 if run_index == 1 else 30
            claim = {"run": run_index, "multiplier": 2 if run_index == 1 else 1,
                     "cost": 60 if run_index == 1 else 30}
            claims.append((run_index, repeat))
            return claim

        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(120, 240)), \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "_open_dungeon_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt") as approach, \
                mock.patch.object(task, "_press_open_prompt") as press, \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished",
                                  return_value="cleared") as wait_done, \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(claims, [(1, True), (2, False)])
        open_tab.assert_called_once()
        select.assert_called_once()
        open_entry.assert_called_once()
        approach.assert_called_once()
        press.assert_called_once()
        enter.assert_called_once()
        self.assertEqual(wait_done.call_count, 2)
        back_home.assert_called_once()
        self.assertEqual(result["plan"]["planned_rounds"], 2)
        self.assertEqual([(r["multiplier"], r["cost"]) for r in result["plan"]["rounds"]],
                         [(2, 60), (1, 30)])
        self.assertEqual(len(result["claims"]), 2)
        self.assertFalse(result["skipped"])

    def test_multi_round_without_repeat_reads_scene_stamina_each_round(self):
        task = FakeTrainingTask({
            "Training Queue": "实战锻炼x2", "Training Stamina Budget": 60,
            "Training Multiplier": "single",
        })
        claims = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 30
            claims.append((run_index, repeat))
            return {"run": run_index, "multiplier": 1, "cost": 30}

        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(120, 240), (90, 240)]) as read_stamina, \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "_open_dungeon_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished",
                                  return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(claims, [(1, False), (2, False)])
        self.assertEqual(open_tab.call_count, 2)
        self.assertEqual(read_stamina.call_count, 2)
        self.assertEqual(select.call_count, 2)
        self.assertEqual(open_entry.call_count, 2)
        self.assertEqual(enter.call_count, 2)
        back_home.assert_called_once()
        self.assertEqual(len(result["claims"]), 2)

    def test_post_claim_stamina_mismatch_stops_before_next_enter(self):
        task = FakeTrainingTask({
            "Training Queue": "实战锻炼x2", "Training Stamina Budget": 60,
            "Training Multiplier": "single",
        })

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 30
            return {"run": run_index, "multiplier": 1, "cost": 30}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(120, 240), (80, 240)]), \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "_open_dungeon_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished",
                                  return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_training_session()
        self.assertIn("领奖后精力核对失败", str(ctx.exception))
        shot.assert_called_once_with("training_stamina_mismatch")
        select.assert_called_once()
        open_entry.assert_called_once()
        enter.assert_called_once()

    def test_weekly_trial_session_skips_claim(self):
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
            "Training Stamina Budget": 0, "Training Max Runs": 1, "Training Multiplier": "single",
        })
        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(180, 240)), \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "_open_dungeon_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=True), \
                mock.patch.object(task, "_read_weekly_quota", return_value=(0, 3)) as read_quota, \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished",
                                  return_value="complete") as wait_done, \
                mock.patch.object(task, "_leave_weekly_trial") as leave, \
                mock.patch.object(task, "_claim_training_reward") as claim, \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        select.assert_called_once()
        open_entry.assert_called_once()
        read_quota.assert_called_once()
        enter.assert_called_once()
        wait_done.assert_called_once_with(1, weekly=True, trial=True)
        leave.assert_called_once_with(1)
        claim.assert_not_called()
        back_home.assert_called_once()
        self.assertTrue(result["weekly_trial"])
        self.assertEqual(result["claims"], [])
        self.assertEqual(result["rounds"], 1)
        self.assertTrue(result["plan"]["weekly_trial"])
        self.assertEqual(result["plan"]["rounds"][0]["trial"], True)

    def test_weekly_reward_session_claims(self):
        task = FakeTrainingTask({
            "Training Category": "重案回顾", "Training Dungeon": "永恒与瞬息",
            "Training Stamina Budget": 60, "Training Max Runs": 1, "Training Multiplier": "single",
        })

        def fake_claim(run_index, repeat=False):
            return {"run": run_index, "multiplier": 1, "cost": 60}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(240, 240)), \
                mock.patch.object(task, "_select_training_category"), \
                mock.patch.object(task, "_open_dungeon_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=True), \
                mock.patch.object(task, "_read_weekly_quota", return_value=(2, 3)), \
                mock.patch.object(task, "_enter_dungeon"), \
                mock.patch.object(task, "_wait_training_dungeon_finished",
                                  return_value="complete"), \
                mock.patch.object(task, "_claim_training_reward",
                                  side_effect=fake_claim) as claim, \
                mock.patch.object(task, "_leave_weekly_trial") as leave, \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        claim.assert_called_once_with(1, repeat=False)
        leave.assert_not_called()
        self.assertFalse(result["weekly_trial"])
        self.assertEqual(len(result["claims"]), 1)
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["plan"]["rounds"][0]["cost"], 60)

    def test_weekly_item_not_first_rejected_without_input(self):
        task = FakeTrainingTask({
            "Training Queue": "实战锻炼x1;重案回顾/永恒与瞬息x1",
            "Training Stamina Budget": 120, "Training Multiplier": "single",
        })
        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_training_session()
        self.assertIn("周本放在第一项", str(ctx.exception))
        open_tab.assert_not_called()
        shot.assert_called_once_with("training_plan_invalid")

    def test_enhanced_session_requires_scene_stamina(self):
        task = FakeTrainingTask({
            "Training Stamina Budget": 60, "Training Max Runs": 2, "Training Multiplier": "single",
        })
        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=None), \
                mock.patch.object(task, "_select_training_category") as select, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_training_session()
        self.assertIn("未读到历练页右上角场景精力", str(ctx.exception))
        open_tab.assert_called_once()
        select.assert_not_called()
        shot.assert_called_once_with("training_stamina_unreadable")

    def test_drain_all_disables_legacy_and_runs_until_empty(self):
        task = FakeTrainingTask({
            "Training Drain All": True,
            "Training Multiplier": "auto",
            "Training Max Runs": 1,
            "Training Stamina Budget": 0,
        })
        self.assertFalse(task._is_legacy_training_config())
        claims = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            cost = 60 if run_index <= 2 else 30
            ledger["spent"] += cost
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= cost
            claims.append((run_index, cost))
            return {"run": run_index, "multiplier": 2 if cost == 60 else 1, "cost": cost}

        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(150, 240), (90, 240), (30, 240)]), \
                mock.patch.object(task, "_select_training_category"), \
                mock.patch.object(task, "_open_dungeon_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertFalse(result["legacy"])
        self.assertFalse(result["skipped"])
        self.assertTrue(result["plan"]["drain_all"])
        self.assertEqual(claims, [(1, 60), (2, 60), (3, 30)])
        self.assertEqual(open_tab.call_count, 3)
        self.assertEqual(enter.call_count, 3)
        back_home.assert_called_once()

    def test_drain_all_zero_round_returns_to_main_world_from_training_tab(self):
        task = FakeTrainingTask({"Training Drain All": True})
        task.main_world_now = False
        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(20, 240)), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        open_tab.assert_called_once()
        enter.assert_not_called()
        back_home.assert_called_once()
        self.assertTrue(result["skipped"])
        self.assertEqual(result["rounds"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
