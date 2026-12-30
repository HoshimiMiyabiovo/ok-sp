"""实战锻炼（历练）通关后领奖流程的离线测试（不连真实游戏窗口/OCR）。

覆盖：
- tasks/training_rules.py 的解析/选中态/回执核验（含 training_claim_dialog.png 真实夹具）；
- TrainingClaimFlowMixin：找沙漏（转镜头/对准/靠近）、F 弹窗、档位选中态、ActionJournal、
  「历练成功」回执核验、失败不重试不瞎点、退出历练回主世界、副本进度/倒计时只读解析。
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

from tasks import training_rules
from tasks.game_base import GameTaskBase
from tasks.training_claim import (
    CLAIM_MARKER_FEATURE,
    CLAIM_PROMPT_TEXT,
    EXIT_TRAINING_TEXT,
    OPEN_PROMPT_TEXT,
    TRAINING_CLAIM_CONFIG_DESCRIPTION,
    TRAINING_CLAIM_DEFAULT_CONFIG,
    TRAINING_SUCCESS_TEXT,
    TrainingClaimFlowMixin,
)

DIALOG_FIXTURE = ROOT / "ok_templates" / "training_claim_dialog.png"
DIALOG_IMAGE = cv2.imread(str(DIALOG_FIXTURE))
assert DIALOG_IMAGE is not None, DIALOG_FIXTURE


def B(name, x, y, w, h):
    return Box(x, y, w, h, 1.0, name)


def glow_frame(cx=960, cy=445, bw=280, bh=118):
    """合成主世界帧：只有一块横向白斑（模拟沙漏白光），黑底。"""
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    x1 = max(0, cx - bw // 2)
    y1 = max(0, cy - bh // 2)
    cv2.rectangle(img, (x1, y1), (x1 + bw, y1 + bh), (255, 255, 255), -1)
    return img


def black_frame():
    return np.zeros((1080, 1920, 3), dtype=np.uint8)


def prompt_boxes():
    return [
        B("F", 932, 549, 26, 26),
        B(CLAIM_PROMPT_TEXT, 1053, 549, 92, 28),
        B("3m", 932, 240, 31, 16),
    ]


def open_prompt_boxes():
    return [
        B("F", 940, 554, 22, 16),
        B(OPEN_PROMPT_TEXT, 1050, 550, 94, 28),
    ]


def dialog_boxes(stamina_text="120/240"):
    boxes = [
        B("领取奖励", 480, 270, 130, 41),
        B("可消耗精力领取对应奖励，请确认是否领取", 560, 359, 423, 32),
        B("消耗x30获取奖励", 698, 466, 208, 26),
        B("消耗x60获取2倍奖励", 690, 597, 254, 34),
        B("放弃奖励", 740, 746, 96, 33),
        B("领取奖励", 1079, 741, 101, 41),
    ]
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


def success_boxes_x2_1229():
    """2026-12-29 11:19:39 实机 x2 结算页 OCR 原样（消耗仍显示基础档 30，获得区 3 个「双倍」角标）。"""
    return [
        B(TRAINING_SUCCESS_TEXT, 889, 214, 135, 52),
        B("获得", 936, 272, 49, 28),
        B("双倍", 604, 292, 42, 22),
        B("双倍", 768, 292, 42, 22),
        B("双倍", 930, 292, 42, 22),
        B("3000", 768, 376, 47, 24),
        B("150", 930, 376, 35, 24),
        B("3", 604, 376, 15, 24),
        B("3000", 768, 376, 47, 24),
        B("150", 930, 376, 35, 24),
        B("消耗：30", 1149, 920, 130, 34),
        B(EXIT_TRAINING_TEXT, 656, 972, 98, 34),
        B("再来一次", 1165, 972, 96, 34),
    ]


def swapped_dialog_image():
    """把弹窗截图两行选项底色对调（模拟默认选中 x2/60 的弹窗）。"""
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


class FakeClaimTask(TrainingClaimFlowMixin, GameTaskBase):
    """绕过 BaseTask.__init__：脚本化帧队列模拟主世界→弹窗→结算页→回主世界。"""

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
        self.key_events = []
        self.clicks = []
        self.turns = []
        self.steps = []
        self.sleeps = []
        self.marker_matches = []
        self.marker_frames = None
        self.move_returns = True
        self.main_world_returns = True
        self.world_waits = []
        self._claim_journal_override = RecordingJournal()
        self._frames = list(frames or [])
        self._frame_index = -1
        self._boxes = []
        self._enabled = True

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_debug(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_warning(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_error(self, message, *args, **kwargs):
        self.logs.append(str(message))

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
        if feature_name != CLAIM_MARKER_FEATURE:
            return []
        if self.marker_frames is not None:
            index = min(max(self._frame_index, 0), len(self.marker_frames) - 1)
            return list(self.marker_frames[index])
        return list(self.marker_matches)

    def _ensure_foreground(self):
        pass

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)

    def screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
        self.shots.append(name)

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        self.keys.append((key, after_sleep))

    def send_key_down(self, key):
        self.key_events.append(("down", key))

    def send_key_up(self, key):
        self.key_events.append(("up", key))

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


def run_claim(task, run_index=1):
    with mock.patch("tasks.training_claim.time.time", FakeClock().time):
        return task._claim_training_reward(run_index)


class TrainingRulesTest(unittest.TestCase):
    def test_parse_progress_and_countdown(self):
        self.assertEqual(training_rules.parse_progress(["击败所有敌人：0/10"]),
                         {"kills": 0, "total": 10})
        self.assertEqual(training_rules.parse_progress(["击败所有敌人", "3/10"]),
                         {"kills": 3, "total": 10})
        self.assertEqual(training_rules.parse_progress(["击败所有敌人: 10/10"]),
                         {"kills": 10, "total": 10})
        self.assertIsNone(training_rules.parse_progress(["击败所有敌人：11/10"]))
        self.assertIsNone(training_rules.parse_progress(["3/10"]))
        self.assertIsNone(training_rules.parse_progress(["无文字"]))
        self.assertEqual(training_rules.parse_countdown(["02:27.35"]), 147)
        self.assertEqual(training_rules.parse_countdown(["01:05"]), 65)
        self.assertIsNone(training_rules.parse_countdown(["99:99"]))
        self.assertIsNone(training_rules.parse_countdown(["击败所有敌人：0/10"]))

    def test_parse_stamina_and_cost(self):
        self.assertEqual(training_rules.parse_stamina(["120/240"]), (120, 240))
        self.assertEqual(training_rules.parse_stamina(["12O/24O"]), (120, 240))
        self.assertIsNone(training_rules.parse_stamina(["120/240", "90/240"]))
        self.assertIsNone(training_rules.parse_stamina(["999/240"]))
        self.assertIsNone(training_rules.parse_stamina(["0/0"]))
        self.assertEqual(training_rules.parse_cost(["消耗：30"]), 30)
        self.assertEqual(training_rules.parse_cost(["消耗: 30"]), 30)
        self.assertEqual(training_rules.parse_cost(["消耗：.30"]), 30)
        self.assertIsNone(training_rules.parse_cost(["消耗：30", "消耗：60"]))
        self.assertIsNone(training_rules.parse_cost(["获得"]))

    def test_parse_option(self):
        self.assertEqual(training_rules.parse_option("消耗x30获取奖励"), (1, 30))
        self.assertEqual(training_rules.parse_option("消耗x60获取2倍奖励"), (2, 60))
        self.assertEqual(training_rules.parse_option("消耗 X 30 获取奖励"), (1, 30))
        self.assertIsNone(training_rules.parse_option("可消耗精力领取对应奖励，请确认是否领取"))
        self.assertIsNone(training_rules.parse_option("放弃奖励"))

    def test_option_highlight_scores_on_real_dialog_fixture(self):
        boxes = [B("消耗x30获取奖励", 698, 466, 208, 26),
                 B("消耗x60获取2倍奖励", 690, 597, 254, 34)]
        scores = training_rules.option_highlight_scores(DIALOG_IMAGE, boxes)
        self.assertGreater(scores[0], 0.8)
        self.assertLess(scores[1], 0.05)
        self.assertEqual(training_rules.selected_option(scores), 0)
        swapped = training_rules.option_highlight_scores(swapped_dialog_image(), boxes)
        self.assertLess(swapped[0], 0.05)
        self.assertGreater(swapped[1], 0.8)
        self.assertEqual(training_rules.selected_option(swapped), 1)
        self.assertEqual(training_rules.selected_option([0.0, 0.0]), -1)
        self.assertEqual(training_rules.selected_option([]), -1)
        self.assertEqual(training_rules.selected_option([0.4, 0.38]), -1)
        self.assertEqual(training_rules.option_highlight_scores(None, boxes), [0.0, 0.0])
        self.assertEqual(
            training_rules.option_highlight_scores(DIALOG_IMAGE, []), [])

    def test_verify_claim_receipt(self):
        self.assertTrue(training_rules.verify_claim_receipt(True, 30, 30, (120, 240))[0])
        ok, reason = training_rules.verify_claim_receipt(False, 30, 30, (120, 240))
        self.assertFalse(ok)
        self.assertIn("历练成功", reason)
        self.assertFalse(training_rules.verify_claim_receipt(True, None, 30, (120, 240))[0])
        self.assertFalse(training_rules.verify_claim_receipt(True, 60, 30, (120, 240))[0])
        self.assertFalse(training_rules.verify_claim_receipt(True, 30, 30, (20, 240))[0])
        self.assertFalse(training_rules.verify_claim_receipt(True, 30, 30, None)[0])
        self.assertFalse(training_rules.verify_claim_receipt(True, 30, None, (120, 240))[0])
        # 2026-12-29 实机 x2：结算页「消耗：30」= 基础档 + 获得区「双倍」角标 → 按 x2（60）采信
        self.assertTrue(training_rules.verify_claim_receipt(
            True, 30, 60, (240, 240), double_badges=3, base_cost=30)[0])
        # 2026-12-29 12:15 实机：弹窗 189/240 选 x2 → 结算页「消耗：30」+ 4 个「双倍」角标 → 下轮场景精力 129/240
        self.assertTrue(training_rules.verify_claim_receipt(
            True, 30, 60, (189, 240), double_badges=4, base_cost=30)[0])
        self.assertFalse(training_rules.verify_claim_receipt(
            True, 30, 60, (240, 240), double_badges=0, base_cost=30)[0])
        self.assertFalse(training_rules.verify_claim_receipt(
            True, 30, 60, (240, 240), double_badges=3, base_cost=None)[0])
        self.assertFalse(training_rules.verify_claim_receipt(
            True, 30, 60, (40, 240), double_badges=3, base_cost=30)[0])
        self.assertTrue(training_rules.verify_claim_receipt(
            True, 30, 30, (240, 240), double_badges=3, base_cost=30)[0])
        self.assertEqual(training_rules.count_double_badges(["获得", "双倍", "双倍", "双倍", "消耗：30"]), 3)
        self.assertEqual(training_rules.count_double_badges(["历练成功", "消耗：30"]), 0)

    def test_success_page_detection(self):
        self.assertTrue(training_rules.is_training_success_page(["历练成功", "退出历练"]))
        self.assertFalse(training_rules.is_training_success_page(["历练成功"]))
        self.assertFalse(training_rules.is_training_success_page(["退出历练"]))

    def test_config_description_covers_defaults(self):
        self.assertEqual(set(TRAINING_CLAIM_DEFAULT_CONFIG), set(TRAINING_CLAIM_CONFIG_DESCRIPTION))
        self.assertEqual(TRAINING_CLAIM_DEFAULT_CONFIG["Claim Reward Multiplier"], 1)


class TrainingClaimFlowTest(unittest.TestCase):
    def test_happy_path_claims_30_and_exits(self):
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        claim = run_claim(task, 1)
        self.assertEqual(claim, {
            "run": 1, "multiplier": 1, "cost": 30,
            "stamina_before": 120, "stamina_max": 240,
        })
        self.assertEqual(task.keys, [("f", 1.5)])
        self.assertEqual(task.clicks, [
            (CLAIM_PROMPT_TEXT, 1130, 762),
            (EXIT_TRAINING_TEXT, 705, 989),
        ])
        self.assertEqual(task.turns, [])
        self.assertEqual(task.steps, [])
        self.assertEqual(task.shots, [])
        self.assertEqual(task.world_waits, [30])
        journal = task._claim_journal_override
        self.assertEqual(len(journal.plans), 1)
        plan = journal.plans[0]
        self.assertEqual(plan.module_id, "stamina")
        self.assertEqual(plan.action_id, "claim_training_reward")
        self.assertEqual(plan.expected_page, CLAIM_PROMPT_TEXT)
        self.assertIn("历练成功", plan.expected_effect)
        self.assertIn("消耗：30", plan.expected_effect)
        self.assertTrue(plan.mutating)
        self.assertIsNone(journal.pending)
        self.assertEqual(journal.confirm_calls, 1)
        self.assertIn("消耗：30", journal.evidence[0])
        self.assertTrue(task.has_log("领奖成功并核验"))
        self.assertTrue(task.has_log("已退出历练并确认回到主世界"))

    def test_switches_to_x2_when_selection_differs(self):
        task = FakeClaimTask({"Claim Reward Multiplier": 2}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (swapped_dialog_image(), dialog_boxes()),
            (None, success_boxes(60)),
            (None, success_boxes(60)),
        ])
        claim = run_claim(task, 2)
        self.assertEqual(claim["multiplier"], 2)
        self.assertEqual(claim["cost"], 60)
        self.assertEqual(task.clicks[0], ("消耗x60获取2倍奖励", 817, 614))
        self.assertEqual(task.clicks[1], (CLAIM_PROMPT_TEXT, 1130, 762))
        self.assertIn("消耗：60", task._claim_journal_override.plans[0].expected_effect)
        self.assertTrue(task.has_log("改点目标档位 x2"))

    def test_x2_badge_receipt_accepts_base_cost_display(self):
        """2026-12-29 实机：选 x2（60）后结算页「消耗：30」+ 3 个「双倍」角标 → 按 x2 采信并记 60。"""
        task = FakeClaimTask({"Claim Reward Multiplier": 2}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("240/240")),
            (swapped_dialog_image(), dialog_boxes("240/240")),
            (None, success_boxes_x2_1229()),
            (None, success_boxes_x2_1229()),
        ])
        claim = run_claim(task, 1)
        self.assertEqual(claim, {
            "run": 1, "multiplier": 2, "cost": 60,
            "stamina_before": 240, "stamina_max": 240,
        })
        journal = task._claim_journal_override
        self.assertEqual(journal.confirm_calls, 1)
        self.assertIsNone(journal.pending)
        self.assertIn("双倍", journal.evidence[0])
        self.assertIn("消耗：30", journal.evidence[0])
        self.assertIn("双倍", journal.plans[0].expected_effect)
        self.assertEqual(task._training_ledger["spent"], 60)
        self.assertEqual(task._training_ledger["expected_stamina"], 180)
        self.assertTrue(task.has_log("领奖成功并核验"))
        self.assertTrue(task.has_log("已退出历练并确认回到主世界"))

    def test_x2_base_cost_display_without_badge_still_fails(self):
        task = FakeClaimTask({"Claim Reward Multiplier": 2}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("240/240")),
            (swapped_dialog_image(), dialog_boxes("240/240")),
            (None, success_boxes(30)),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("回执未通过", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_unverified"])
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_unknown_selection_fails_without_clicking_claim(self):
        black = np.zeros_like(DIALOG_IMAGE)
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (black, dialog_boxes()),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("无法判定领奖弹窗当前选中档位", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_option_unknown"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])
        self.assertEqual(task.keys, [("f", 1.5)])

    def test_option_click_not_reflected_fails_before_claim(self):
        task = FakeClaimTask({"Claim Reward Multiplier": 2}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("选中态仍未确认", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_option_verify_failed"])
        self.assertEqual(task.clicks, [("消耗x60获取2倍奖励", 817, 614)])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_insufficient_stamina_fails_before_journal(self):
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes("20/240")),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("精力不足", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_insufficient_stamina"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_unreadable_stamina_never_opens_claim(self):
        task = FakeClaimTask({"UI Timeout": 1}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes(stamina_text=None)),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("未识别到完整「领取奖励」弹窗", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_dialog_failed"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_success_page_cost_mismatch_keeps_pending_uncertain(self):
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(60)),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("回执未通过", str(ctx.exception))
        self.assertIn("不一致", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_unverified"])
        journal = task._claim_journal_override
        self.assertIsNotNone(journal.pending)
        self.assertEqual(len(journal.uncertain), 1)
        self.assertEqual(journal.confirm_calls, 0)
        self.assertEqual(task.clicks, [(CLAIM_PROMPT_TEXT, 1130, 762)])

    def test_missing_success_page_keeps_pending_uncertain(self):
        task = FakeClaimTask({"UI Timeout": 1}, frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, []),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("未识别到「历练成功」结算页", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_unverified"])
        journal = task._claim_journal_override
        self.assertIsNotNone(journal.pending)
        self.assertEqual(len(journal.uncertain), 1)
        self.assertEqual(task.clicks, [(CLAIM_PROMPT_TEXT, 1130, 762)])

    def test_missing_exit_button_does_not_click_repeat(self):
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, []),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("未识别到「退出历练」按钮", str(ctx.exception))
        self.assertIn("再来一次", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_exit_missing"])
        self.assertEqual(task.clicks, [(CLAIM_PROMPT_TEXT, 1130, 762)])
        self.assertIsNone(task._claim_journal_override.pending)

    def test_exit_not_back_to_main_world_fails_with_evidence(self):
        task = FakeClaimTask(frames=[
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.main_world_returns = False
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("未确认回到主世界", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_exit_failed"])
        self.assertEqual(task.world_waits, [30])
        self.assertIsNone(task._claim_journal_override.pending)

    def test_turns_camera_then_approaches_when_prompt_not_in_view(self):
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(frames=[
            (None, []),
            (None, []),
            (glow_frame(), [B("6m", 936, 327, 41, 14)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[], [], [marker], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [(1800, 0), (1800, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertTrue(task.has_log("转向 2 步，行走 1 步"))
        self.assertTrue(task.has_log("沙漏候选获取（source=template, 初始扫描 2 步"))

    def test_aligns_off_center_marker_before_walking(self):
        marker_off = B(CLAIM_MARKER_FEATURE, 1361, 290, 39, 27)  # 中心 x=1380.5 → err +420.5
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(cx=1380, cy=445), []),
            (glow_frame(), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_off], [marker_ok], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # 徽记中心 1380.5 - 960 = +420.5px（<25% 屏宽 480px 按比例）-> int(420.5 * 2.0) = 841
        self.assertEqual(task.turns, [(841, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertTrue(task.has_log("转向 1 步，行走 1 步"))

    def test_marker_template_hit_is_used_without_distance_text(self):
        marker = B(CLAIM_MARKER_FEATURE, 934, 290, 39, 27)
        task = FakeClaimTask(frames=[
            (None, []),
            (None, []),
            (glow_frame(), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[], [], [marker], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [(1800, 0), (1800, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])

    def test_open_prompt_means_not_cleared_and_fails_without_input(self):
        task = FakeClaimTask(frames=[(None, open_prompt_boxes())])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("只识别到「开启历练」", str(ctx.exception))
        self.assertIn("未通关", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_not_cleared"])
        self.assertEqual(task.keys, [])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_full_circle_without_prompt_fails_with_evidence(self):
        task = FakeClaimTask(frames=[(None, [])])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("仍未识别到「领取奖励」交互提示", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_prompt_not_found"])
        # 整圈 36 步 + 有界降级 12 步（无白光、无自由距离可采信）
        self.assertEqual(len(task.turns), 48)
        self.assertTrue(task.has_log("进入有界降级"))
        self.assertEqual(task.keys, [])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.plans, [])

    def test_relative_mouse_failure_fails_with_evidence(self):
        task = FakeClaimTask(frames=[(None, [])])
        task.move_returns = False
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("发送相对鼠标移动失败", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_turn_failed"])
        self.assertEqual(task.clicks, [])

    def test_progress_reading_tracks_kills_max_and_countdown(self):
        task = FakeClaimTask(frames=[
            (None, [B("击败所有敌人：3/10", 76, 260, 190, 20), B("02:27.35", 922, 163, 92, 26)]),
            (None, [B("击败所有敌人：7/10", 76, 260, 190, 20), B("00:09.00", 922, 163, 92, 26)]),
        ])
        task._foreground_frame()
        progress = task._update_dungeon_progress()
        self.assertEqual(progress, {"kills": 3, "total": 10, "max_kills": 3, "countdown": 147})
        self.assertEqual(task._dungeon_progress_text(), "击败所有敌人 3/10，倒计时 02:27")
        task._foreground_frame()
        progress = task._update_dungeon_progress()
        self.assertEqual(progress, {"kills": 7, "total": 10, "max_kills": 7, "countdown": 9})
        self.assertEqual(task._dungeon_progress_text(), "击败所有敌人 7/10，倒计时 00:09")
        self.assertTrue(task.has_log("副本进度：击败所有敌人 3/10"))
        self.assertTrue(task.has_log("副本进度：击败所有敌人 7/10"))
        task._reset_dungeon_progress()
        self.assertEqual(task._dungeon_progress_text(), "未读到副本进度")

    def test_progress_reading_failure_is_ignored(self):
        task = FakeClaimTask()
        task.ocr = mock.Mock(side_effect=RuntimeError("boom"))
        progress = task._update_dungeon_progress()
        self.assertEqual(progress["kills"], None)
        self.assertTrue(task.has_log("读取副本进度失败"))

    def test_aligns_174px_offset_before_walking(self):
        # 复现 2026-12-22 12:39：沙漏在 (1134, 314)，偏右 +174px（9.0%）——旧阈值 10% 会跳过对准直接走歪
        marker_off = B(CLAIM_MARKER_FEATURE, 1114, 301, 39, 27)
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(cx=1134, cy=445), []),
            (glow_frame(cx=960, cy=445), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_off], [marker_ok], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # error = 1133.5 - 960 = +173.5px -> int(173.5 * 2.0) = 347
        self.assertEqual(task.turns, [(347, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])

    def test_realigns_mid_approach_when_marker_drifts(self):
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        marker_drifted = B(CLAIM_MARKER_FEATURE, 1100, 301, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),
            (glow_frame(cx=1120, cy=445), []),
            (glow_frame(cx=960, cy=445), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_ok], [marker_drifted], [marker_ok], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # error = 1119.5 - 960 = +159.5px -> int(159.5 * 2.0) = 319
        self.assertEqual(task.turns, [(319, 0)])
        self.assertEqual(task.steps, [("w", 0.18), ("w", 0.18)])

    def test_edge_marker_uses_full_fast_turn(self):
        # 复现 2026-12-21 15:35：右缘离屏箭头标记 (1662, 482)，dx=+702px，应整步快转
        marker_edge = B(CLAIM_MARKER_FEATURE, 1642, 468, 39, 27)
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(cx=1640, cy=560, bw=280, bh=120), []),
            (glow_frame(), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_edge], [marker_ok], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [(1800, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])

    def test_small_offset_respects_min_align_dx_and_custom_turn_cap(self):
        task = FakeClaimTask()
        # 误差 +85px (>±77px)：85 * 2.0 = 170 < CLAIM_ALIGN_MIN_DX(200) -> 抬升到 200
        self.assertEqual(task._compute_align_dx(85, 1920, 1800), 200)
        self.assertEqual(task._compute_align_dx(-85, 1920, 1800), -200)
        # 用户自定义较小 turn_px=120 时，下限不超过 turn_px
        self.assertEqual(task._compute_align_dx(85, 1920, 120), 120)
        self.assertEqual(task._compute_align_dx(-85, 1920, 120), -120)

    def test_align_exhausted_never_blind_walks_w(self):
        # 标记始终偏右且无法对准：耗尽对准与恢复额度后直接失败取证，绝不盲走 W
        marker_edge = B(CLAIM_MARKER_FEATURE, 1642, 468, 39, 27)
        task = FakeClaimTask({"Claim Locate Timeout": 200},
                             frames=[(glow_frame(cx=1640, cy=620, bw=280, bh=120), [])])
        task.marker_frames = [[marker_edge]]
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertEqual(task.shots, ["training_claim_prompt_not_found"])
        self.assertIn("src=template", str(ctx.exception))
        self.assertIn("本次实际获取来源：template", str(ctx.exception))
        # 没有任何 W 盲走，只有恢复时的 S 后退
        self.assertFalse(any(key == "w" for key, _ in task.steps))

    def test_decreasing_distance_walks_past_12_steps_without_retreat(self):
        # 从 16m 连续缩短到 3m（14 步 W）：不应在 12 步处强制倒退 S
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        frames = [(glow_frame(), [B("16m", 940, 320, 40, 16)])]
        frames += [(None, [B(f"{d}m", 940, 320, 40, 16)]) for d in range(15, 2, -1)]
        frames += [
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ]
        task = FakeClaimTask({"Max Approach Steps": 12}, frames=frames)
        task.marker_frames = [[marker]] * len(frames)
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(len(task.steps), 14)
        self.assertTrue(all(key == "w" for key, _ in task.steps))

    def test_stalled_distance_triggers_short_recovery_and_strafe(self):
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        frames = [
            (glow_frame(), [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            # 恢复（后退 2 + 侧移 D 2）后重新看到更近距离
            (None, [B("6m", 940, 320, 40, 16)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ]
        task = FakeClaimTask(frames=frames)
        task.marker_frames = [[marker]] * len(frames)
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        keys = [k for k, _ in task.steps]
        self.assertEqual(keys, ["w", "w", "w", "s", "s", "d", "d", "w"])
        self.assertTrue(task.has_log("沙漏逼近恢复第 1 轮"))
        self.assertTrue(task.has_log("跳跃翻越脱困"))
        self.assertIn(("space", 0.12), task.keys)
        self.assertIn(("down", "w"), task.key_events)
        self.assertIn(("up", "w"), task.key_events)

    def test_stalled_jump_disabled_skips_space(self):
        frames = [
            (glow_frame(), [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            (None, [B("10m", 940, 320, 40, 16)]),
            (None, [B("6m", 940, 320, 40, 16)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ]
        task = FakeClaimTask({"Claim Unstuck Jump": False}, frames=frames)
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertFalse(any(key == "space" for key, _ in task.keys))
        self.assertEqual(task.key_events, [])

    def test_pixel_stall_without_distance_triggers_recovery_and_jump(self):
        marker_same = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),
            (None, []),
            (None, []),
            (None, []),
            (None, []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [
            [marker_same],
            [marker_same],
            [marker_same],
            [marker_same],
            [marker_same],
            [],
            [],
            [],
            [],
        ]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertIn(("space", 0.12), task.keys)
        self.assertTrue(task.has_log("跳跃翻越脱困"))

    def test_marker_lost_one_frame_while_walking_waits_before_turning(self):
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),
            (black_frame(), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_ok], [], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [])
        self.assertEqual(task.steps, [("w", 0.18)])

    def test_overhead_marker_relaxes_align_and_walks_to_prompt(self):
        # 高沙漏：徽记到画面上方后距离文字消失；-140px 偏差在常规容差外，
        # 但头顶近距放宽后不应再转镜头，直接前推等「领取奖励」提示。
        marker_high = B(CLAIM_MARKER_FEATURE, 800, 180, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_high], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [])
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertTrue(any("overhead" in line for line in task.logs))

    def test_walking_glow_lost_turns_around_and_finds_prompt(self):
        # 2026-12-27 14:55 实机：走近后白光+徽记一起从视野消失（走过/沙漏在背后）
        # → 不再盲推 3 步 / 恢复跳跃，转身半圈（18 步）找回提示
        marker_high = B(CLAIM_MARKER_FEATURE, 800, 180, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),        # 0 marker+white glow → 走 1 步
            (black_frame(), []),       # 1 丢失首帧 → 先等 0.25s 确认提示
            (black_frame(), []),       # 2 白光/徽记都没有 → 触发转身
            (None, prompt_boxes()),    # 3 转身第 1 步就看见「领取奖励」
            (None, prompt_boxes()),    # 4 主循环确认提示
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_high], [], [], [], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # 徽记 x=819.5 < 960 → last_scan_dir=-1 → 转身朝 -1800 转 1 步才发现提示
        self.assertEqual(task.turns, [(-1800, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertFalse(any(k == "s" for k, _ in task.steps))
        self.assertFalse(any(k == "space" for k, _ in task.keys))
        self.assertTrue(any("转身 18 步找回" in line for line in task.logs))
        self.assertTrue(any("转身 1 步后找回沙漏" in line for line in task.logs))

    def test_overhead_stall_recovery_skips_jump(self):
        # 2026-12-27 14:55 实机：头顶阶段恢复“侧移+跳跃”把角色甩到 8m 外且转镜头失灵；
        # 现在 overhead 阶段恢复只后退+侧移，不跳跃
        marker_high = B(CLAIM_MARKER_FEATURE, 940, 180, 39, 27)
        task = FakeClaimTask(frames=[
            (glow_frame(), []),
            (None, []),
            (None, []),
            (None, []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_high]] * 4 + [[], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertFalse(any(k == "space" for k, _ in task.keys))
        self.assertFalse(any("跳跃翻越脱困" in line for line in task.logs))
        self.assertTrue(any("近距不跳跃" in line for line in task.logs))
        self.assertEqual([k for k, _ in task.steps][:3], ["w", "w", "w"])
        self.assertIn("s", [k for k, _ in task.steps])

    def test_glow_growth_counts_as_progress_without_recovery(self):
        frames = []
        for bw in (220, 260, 300, 360):
            frames.append((glow_frame(bw=bw, bh=110), []))
        frames += [
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ]
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=frames)
        task.marker_frames = [[marker_ok]] * 4 + [[], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.steps, [("w", 0.18)] * 4)
        self.assertFalse(any("沙漏逼近恢复" in line for line in task.logs))

    def test_glow_only_aligns_and_walks_when_template_missing(self):
        # 获取后徽记移出视锥/缺失时，白光仍在画面里 → 用白光框对准并前推
        marker_off = B(CLAIM_MARKER_FEATURE, 1281, 290, 39, 27)  # 中心 1300.5，与白光 1300 对齐
        task = FakeClaimTask(frames=[
            (glow_frame(cx=1300, cy=445), []),
            (glow_frame(cx=960, cy=445), []),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_off], [], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # 徽记中心 1300.5 - 960 = +340.5px -> int(340.5 * 2.0) = 681
        self.assertEqual(task.turns, [(681, 0)])
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertTrue(any("src=glow" in line for line in task.logs))

    def test_loose_glow_does_not_hijack_initial_scan(self):
        # 17:48 第 3 轮失败签名：没有合法 template 候选时，独立白光/自由距离不得打断整圈扫描
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask({"Claim Scan Max Turns": 10}, frames=[
            (glow_frame(cx=1200, cy=445), []),
            (glow_frame(cx=1200, cy=445), []),
            (glow_frame(cx=1200, cy=445), []),
            (glow_frame(), [B("6m", 936, 327, 41, 14)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[], [], [], [marker], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        # 前 3 帧只有独立白光 → 继续扫 3 步；第 4 帧 template+正下方白光才获取
        self.assertEqual(task.turns, [(1800, 0)] * 3)
        self.assertEqual(task.steps, [("w", 0.18)])
        self.assertTrue(any("沙漏候选获取（source=template, 初始扫描 3 步" in line for line in task.logs))
        self.assertFalse(any("有界降级命中" in line for line in task.logs))

    def test_free_distance_ignored_before_acquire(self):
        task = FakeClaimTask({"Claim Scan Max Turns": 3, "Claim Locate Timeout": 200}, frames=[
            (None, [B("19m", 950, 500, 50, 20)]),
        ])
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("初始获取只认", str(ctx.exception))
        self.assertEqual(len(task.turns), 3 + 12)
        self.assertEqual(task.steps, [])
        self.assertEqual(task.clicks, [])
        self.assertFalse(any("src=distance" in line for line in task.logs))

    def test_acquire_consistency_rejects_glow_touching_marker(self):
        # 合成：白光压在徽记底边之上（top=406 < 徽记底 427）且读不到距离文字 → 获取前一致性校验仍拒绝
        marker_fake = B(CLAIM_MARKER_FEATURE, 600, 400, 39, 27)
        task = FakeClaimTask({"Claim Scan Max Turns": 2, "Claim Locate Timeout": 200}, frames=[
            (glow_frame(cx=620, cy=465, bw=280, bh=118), []),
        ])
        task.marker_frames = [[marker_fake]]
        with self.assertRaises(TaskDisabledException) as ctx:
            run_claim(task, 1)
        self.assertIn("初始获取只认", str(ctx.exception))
        self.assertTrue(any("候选未通过获取一致性校验" in line for line in task.logs))
        self.assertEqual(task.steps, [])
        self.assertEqual(task.clicks, [])

    def test_acquire_centerline_tolerance_strict_at_center(self):
        # 屏心徽记（0.50w）保持旧 ±6% 屏宽基线：偏 5.2%w 过、偏 7.8%w 拒（假阳性防线不放宽）
        marker = B(CLAIM_MARKER_FEATURE, 941, 400, 39, 27)  # mcx=960.5≈0.50w
        task = FakeClaimTask(frames=[(black_frame(), [])])
        task._foreground_frame()
        frame = task.frame
        inside = {"box": B("glow", 1030, 470, 157, 74), "cx": 1060.5}   # 偏 +100px=5.2%w
        outside = {"box": B("glow", 1130, 470, 157, 74), "cx": 1110.5}  # 偏 +150px=7.8%w
        ok, reason, _ = task._claim_candidate_consistent(frame, marker, inside)
        self.assertTrue(ok, reason)
        ok, reason, _ = task._claim_candidate_consistent(frame, marker, outside)
        self.assertFalse(ok)
        self.assertIn("白光中心偏离徽记中线", reason)
        self.assertIn("±6.0", reason)
        self.assertIn("@0.50w", reason)

    def test_acquire_centerline_tolerance_relaxed_near_edge_1936(self):
        # 2026-12-27 19:36 第 4 轮实机几何：徽记 (1490,286) 贴右缘 0.786w、白光中心偏 +141px（7.3%w）。
        # 旧固定 ±6%（115px）误杀；新容差 t=0.572 → ±8.9%（170px）采信。白光 top=470 只为过顶距门（隔离测中线规则）。
        marker = B(CLAIM_MARKER_FEATURE, 1490, 286, 39, 27)  # mcx=1509.5=0.786w
        task = FakeClaimTask(frames=[(black_frame(), [])])
        task._foreground_frame()
        frame = task.frame
        glow = {"box": B("glow", 1572, 470, 157, 74), "cx": 1650.5}   # 偏 +141px
        ok, reason, _ = task._claim_candidate_consistent(frame, marker, glow)
        self.assertTrue(ok, reason)
        glow_beyond = {"box": B("glow", 1631, 470, 157, 74), "cx": 1709.5}  # 偏 +200px=10.4%w
        ok, reason, _ = task._claim_candidate_consistent(frame, marker, glow_beyond)
        self.assertFalse(ok)
        self.assertIn("白光中心偏离徽记中线", reason)
        self.assertIn("±8.9", reason)

    def test_acquire_centerline_tolerance_caps_at_screen_edge(self):
        # 容差线性插值封顶屏缘 ±11%：0.88w 处 ±9.8%——偏 9.4%w 过、偏 11.5%w 拒；纯函数端点核对
        marker = B(CLAIM_MARKER_FEATURE, 1673, 400, 39, 27)  # mcx=1692.5=0.8815w
        task = FakeClaimTask(frames=[(black_frame(), [])])
        task._foreground_frame()
        frame = task.frame
        inside = {"box": B("glow", 1794, 470, 157, 74), "cx": 1872.5}   # 偏 +180px=9.4%w
        outside = {"box": B("glow", 1834, 470, 157, 74), "cx": 1912.5}  # 偏 +220px=11.5%w
        ok, reason, _ = task._claim_candidate_consistent(frame, marker, inside)
        self.assertTrue(ok, reason)
        ok, _, _ = task._claim_candidate_consistent(frame, marker, outside)
        self.assertFalse(ok)
        self.assertAlmostEqual(
            TrainingClaimFlowMixin._claim_acquire_x_tolerance(960, 1920), 0.06, places=3)
        self.assertAlmostEqual(
            TrainingClaimFlowMixin._claim_acquire_x_tolerance(1920, 1920), 0.11, places=3)

    def test_far19m_fixture_glow_cut_by_distance_label_bottom(self):
        # 2026-12-27 17:48:40 实机失败帧 ok_templates/training_claim_far19m.png：19m 处书页徽记是真的沙漏。
        # 原图白色连通域 = 103x68 / 2529px / 宽高比 1.51（「19m」OCR 框 (616,455)-(665,480) 压在光斑上 +
        # 向上星芒细条），过不了 1.6 门槛；按 OCR 底边 480 切掉上方像素后 = 103x43 / 2227px / 2.40。
        frame = cv2.imread(str(ROOT / "ok_templates" / "training_claim_far19m.png"))
        self.assertIsNotNone(frame)
        marker = B(CLAIM_MARKER_FEATURE, 624, 424, 39, 27)
        label = B("19m", 616, 455, 49, 25)  # 该帧实机 onnxocr 框
        task = FakeClaimTask(frames=[(frame, [label])])
        task.marker_frames = [[marker]]
        task._foreground_frame()
        # 未切前第一遍找不到合格白光（复现原 bug 触发条件）
        self.assertEqual(task._claim_glow_blobs(frame, marker), [])
        glow = task._find_claim_glow(frame, marker_box=marker)
        self.assertIsNotNone(glow)
        self.assertGreaterEqual(glow["area"], 2000)
        self.assertLessEqual(glow["area"], 2400)
        self.assertGreaterEqual(glow["width"], 96)
        self.assertGreater(glow["width"] / float(glow["height"]), 2.0)
        ok, reason, dist_m = task._claim_candidate_consistent(frame, marker, glow)
        self.assertTrue(ok, reason)
        self.assertEqual(dist_m, 19)

    def test_far19m_fixture_acquire_end_to_end(self):
        # 同一帧走 acquire：不再报「没有沙漏白光」，直接采信 template 候选（source=template, dist=19m）
        frame = cv2.imread(str(ROOT / "ok_templates" / "training_claim_far19m.png"))
        marker = B(CLAIM_MARKER_FEATURE, 624, 424, 39, 27)
        label = B("19m", 616, 455, 49, 25)
        task = FakeClaimTask(frames=[(frame, [label])])
        task.marker_frames = [[marker]]
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "marker")
        self.assertEqual(info["source"], "template")
        self.assertEqual(info["dist_m"], 19)
        self.assertFalse(any("没有沙漏白光" in line for line in task.logs))
        self.assertFalse(any("候选未通过获取一致性校验" in line for line in task.logs))

    def test_far_glow_rejected_without_marker_anchor(self):
        # 2026-12-28：纯白斑即使形状/位置/连续两帧都满足也不许置 acquired（13:21/14:24 两次被白斑骗）
        frame = glow_frame(cx=1650, cy=327, bw=100, bh=48)
        task = FakeClaimTask(frames=[(frame, []), (frame, [])])
        task.marker_frames = [[], []]
        task._foreground_frame()
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "none")
        self.assertTrue(any("远距白光候选正上方没有书页模板锚点" in line for line in task.logs))

    def test_far_glow_acquired_with_marker_anchor_above(self):
        # 19:36 实机几何：书页图标 (1490,286) 在白斑 (1650,327) 上方偏左 7.3%w，低/常规阈值锚点通过
        frame = glow_frame(cx=1650, cy=327, bw=100, bh=48)
        anchor = B(CLAIM_MARKER_FEATURE, 1490, 286, 39, 27)
        task = FakeClaimTask(frames=[(frame, []), (frame, [])])
        task.marker_frames = [[anchor], [anchor]]
        task._foreground_frame()
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "marker")
        self.assertEqual(info["source"], "glow_far")
        self.assertIsNotNone(info["glow"])

    def test_far_glow_rejects_anchor_below_or_far_side(self):
        # 书页在白斑下方或横向离太远（14:25 任务书页偏 44%w 且在白条下方）不算锚点
        frame = glow_frame(cx=1552, cy=332, bw=157, bh=74)
        for anchor in (B(CLAIM_MARKER_FEATURE, 687, 419, 39, 27),   # 14:25 任务书页：下方+偏 846px
                       B(CLAIM_MARKER_FEATURE, 1100, 244, 39, 27)):  # 正上方但横偏 432px=22.5%w
            task = FakeClaimTask(frames=[(frame, []), (frame, [])])
            task.marker_frames = [[anchor], [anchor]]
            task._foreground_frame()
            info = task._read_claim_world_info(need_distance=False, acquire=True)
            self.assertEqual(info["state"], "none", anchor)

    def test_1425_fixture_tracking_rejects_quest_marker_with_sunlit_strip(self):
        # 2026-12-28 14:25 实机失败帧：任务书页 (687,419) 模板 0.975 + 地面白条 351x33/3009px
        # 偏中线 251px（容差约 140px）→ 追踪阶段也不得采信为沙漏，且返回 acquire_invalid。
        frame = cv2.imread(str(ROOT / "ok_templates" / "training_claim_false_1425.png"))
        self.assertIsNotNone(frame)
        marker = B(CLAIM_MARKER_FEATURE, 687, 419, 39, 27)
        task = FakeClaimTask(frames=[(frame, [])])
        task.marker_frames = [[marker]]
        info = task._read_claim_world_info(need_distance=False)
        self.assertEqual(info["state"], "none")
        self.assertTrue(info.get("acquire_invalid"))
        self.assertIsNone(info["glow"])
        self.assertTrue(any("候选未通过获取一致性校验" in line for line in task.logs))
        # 获取阶段同帧同样不能采信
        task2 = FakeClaimTask(frames=[(frame, [])])
        task2.marker_frames = [[marker]]
        info2 = task2._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info2["state"], "none")

    def test_1322_fixture_relaxed_glow_acquires_strong_marker(self):
        # 2026-12-28 13:22 实机失败帧真回放：书页 (1048,458) 模板 0.958，下方真实 OCR 框
        # 「17m」@ (1042,492,47,20)（底边 515），下方 10px 是 92x47/1565px/宽高比 1.96 的亮斑。
        # 旧白光下限 1658px/96px 差 93px/4px 漏掉；新「高置信+距离文字」放宽规则在 acquire 阶段采信。
        frame = cv2.imread(str(ROOT / "ok_templates" / "training_claim_false_1322.png"))
        self.assertIsNotNone(frame)
        marker = Box(1048, 458, 39, 27, 0.958, CLAIM_MARKER_FEATURE)
        label = B("17m", 1042, 492, 47, 20)
        task = FakeClaimTask(frames=[(frame, [label])])
        task.marker_frames = [[marker]]
        task._foreground_frame()
        self.assertIsNone(task._find_claim_glow(frame, marker_box=marker))  # 旧门槛确实漏检
        task._frame_index = -1
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "marker")
        self.assertEqual(info["source"], "template")
        self.assertEqual(info["dist_m"], 17)
        self.assertAlmostEqual(info["glow"]["area"], 1565, delta=30)
        self.assertTrue(any("放宽白光尺寸采信" in line for line in task.logs))

    def test_relaxed_glow_requires_conf_label_and_proximity(self):
        # 放宽反例：模板分 <0.85、无距离文字、或亮斑离文字底边太远，一律不放宽
        clean = cv2.imread(str(ROOT / "ok_templates" / "training_claim_false_1322.png"))
        clean[505:640, 980:1150] = 0
        cv2.rectangle(clean, (1020, 525), (1112, 572), (255, 255, 255), -1)
        low_conf = Box(1048, 458, 39, 27, 0.80, CLAIM_MARKER_FEATURE)
        high_conf = Box(1048, 458, 39, 27, 0.95, CLAIM_MARKER_FEATURE)
        label = B("17m", 1042, 492, 47, 20)
        t1 = FakeClaimTask(frames=[(clean, [label])])
        t1.marker_frames = [[low_conf]]
        self.assertEqual(t1._read_claim_world_info(acquire=True)["state"], "none")
        t2 = FakeClaimTask(frames=[(clean, [])])
        t2.marker_frames = [[high_conf]]
        self.assertEqual(t2._read_claim_world_info(acquire=True)["state"], "none")
        far_glow = clean.copy()
        far_glow[505:640, 980:1150] = 0
        cv2.rectangle(far_glow, (1020, 575), (1112, 622), (255, 255, 255), -1)
        t3 = FakeClaimTask(frames=[(far_glow, [label])])
        t3.marker_frames = [[high_conf]]
        self.assertEqual(t3._read_claim_world_info(acquire=True)["state"], "none")

    def test_1425_fixture_still_rejected_with_real_label_box(self):
        # 14:25 原图 + 真实 18m 框 (686,453,42,21)：下方白光 top=644 离文字底边 474 有 170px，放宽也不救它
        frame = cv2.imread(str(ROOT / "ok_templates" / "training_claim_false_1425.png"))
        marker = Box(687, 419, 39, 27, 0.975, CLAIM_MARKER_FEATURE)
        label = B("18m", 686, 453, 42, 21)
        task = FakeClaimTask(frames=[(frame, [label]), (frame, [label])])
        task.marker_frames = [[marker], [marker]]
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "none")
        info_t = task._read_claim_world_info(need_distance=True, acquire=False)
        self.assertEqual(info_t["state"], "none")
        self.assertTrue(info_t.get("acquire_invalid"))

    def test_tracking_prefers_independent_glow_over_fake_marker(self):
        # P0-2：同时有假书页和真实独立白光时跟白光，不报 acquire_invalid
        frame = glow_frame(cx=960, cy=445, bw=280, bh=118)
        fake_marker = B(CLAIM_MARKER_FEATURE, 600, 400, 39, 27)
        task = FakeClaimTask(frames=[(frame, []), (frame, [])])
        task.marker_frames = [[fake_marker], [fake_marker]]
        info = task._read_claim_world_info(need_distance=False, acquire=False)
        self.assertEqual(info["state"], "marker")
        self.assertEqual(info["source"], "glow")
        self.assertFalse(info.get("acquire_invalid"))

    def test_independent_glow_rejects_stretched_ground_strip(self):
        # 独立白光宽高比上限 3.0：14:25 地面长条（351x33=10.64）不被当沙漏
        frame = glow_frame(cx=957, cy=658, bw=351, bh=33)
        task = FakeClaimTask(frames=[(frame, [])])
        info = task._read_claim_world_info(need_distance=False, acquire=False)
        self.assertEqual(info["state"], "none")

    def test_locate_loop_single_frame_invalid_does_not_reset(self):
        # 跑完整 _locate_claim_prompt 闭环：acquire 后仅 1 帧追踪无效，下一帧恢复 → 不清 acquired
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        marker_fake = B(CLAIM_MARKER_FEATURE, 600, 400, 39, 27)
        task = FakeClaimTask(config={"Claim Locate Timeout": 60}, frames=[
            (glow_frame(), []),                 # 0 真沙漏 acquire
            (black_frame(), [B("17m", 600, 445, 40, 16)]),  # 1 单帧无效（无白光，仅假书页+假距离）
            (glow_frame(cx=970, cy=445), []),   # 2 恢复有效
            (None, prompt_boxes()),             # 3 看到提示
        ])
        task.marker_frames = [[marker_ok], [marker_fake], [marker_ok], []]
        with mock.patch("tasks.training_claim.time.time", FakeClock().time):
            box = task._locate_claim_prompt(1)
        self.assertIsNotNone(box)
        self.assertFalse(any("清除已获取状态" in line for line in task.logs))
        self.assertEqual(task.turns, [])

    def test_tracking_invalid_consecutive_two_frames_resets_once_and_finds_prompt(self):
        # 连续 2 帧 acquire_invalid 才清 acquired，回到严格获取后重新找到真沙漏
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        marker_fake = B(CLAIM_MARKER_FEATURE, 600, 400, 39, 27)
        bad_frame = black_frame()
        bad_ocr = [B("17m", 600, 445, 40, 16)]
        task = FakeClaimTask(config={"Claim Locate Timeout": 60}, frames=[
            (glow_frame(), []),
            (bad_frame, bad_ocr),
            (bad_frame, bad_ocr),
            (glow_frame(), []),
            (None, prompt_boxes()),
        ])
        task.marker_frames = [[marker_ok], [marker_fake], [marker_fake], [marker_ok], []]
        with mock.patch("tasks.training_claim.time.time", FakeClock().time):
            box = task._locate_claim_prompt(1)
        self.assertIsNotNone(box)
        reset_logs = [line for line in task.logs if "清除已获取状态并回到严格获取" in line]
        self.assertEqual(len(reset_logs), 1)
        self.assertIn("第 1/3 次", reset_logs[0])

    def test_locate_loop_repeated_invalid_resets_bounded_and_terminates(self):
        # 闭环防死循环：反复「获取成功 → 连续 2 帧假书页失效」数百轮，
        # 清 acquired 最多 3 次，扫描/降级/超时预算不被清零，必然有界失败退出。
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        marker_fake = B(CLAIM_MARKER_FEATURE, 600, 400, 39, 27)
        bad_frame = black_frame()
        bad_ocr = [B("17m", 600, 445, 40, 16)]
        cycle_frames = [(glow_frame(), []), (bad_frame, bad_ocr), (bad_frame, bad_ocr), (bad_frame, [])]
        cycle_markers = [[marker_ok], [marker_fake], [marker_fake], []]
        task = FakeClaimTask(
            config={"Claim Locate Timeout": 600, "Claim Scan Max Turns": 6},
            frames=[cycle_frames[i % 4] for i in range(400)],
        )
        task.marker_frames = [cycle_markers[i % 4] for i in range(400)]
        with mock.patch("tasks.training_claim.time.time", FakeClock().time):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._locate_claim_prompt(1)
        self.assertEqual(task.shots, ["training_claim_prompt_not_found"])
        self.assertIn("追踪失效重置 3 次", str(ctx.exception))
        reset_logs = [line for line in task.logs if "清除已获取状态并回到严格获取" in line]
        self.assertEqual(len(reset_logs), 3)
        # 总转向步数受有界扫描+降级上限约束，不会原地无限空转到 600s
        self.assertLess(len(task.turns), 60)

    def test_far_glow_anchor_x_window_narrowed_and_two_frame_consistent(self):
        # 锚点横向容差收窄到 ±12%：偏 14%w（旧 ±18% 能过）拒绝；
        # 两帧锚点位置跳变 >2% 屏宽（左 7%w ↔ 右 7%w）也拒绝。
        frame = glow_frame(cx=1500, cy=327, bw=100, bh=48)
        # 偏 14%w = 269px
        anchor_far = B(CLAIM_MARKER_FEATURE, 1500 - 269 - 20, 270, 39, 27)
        t1 = FakeClaimTask(frames=[(frame, []), (frame, [])])
        t1.marker_frames = [[anchor_far], [anchor_far]]
        t1._foreground_frame()
        self.assertEqual(t1._read_claim_world_info(acquire=True)["state"], "none")
        # 两帧锚点一左一右（相差约 14%w > 2%w）
        a_left = B(CLAIM_MARKER_FEATURE, 1500 - 130 - 20, 270, 39, 27)
        a_right = B(CLAIM_MARKER_FEATURE, 1500 + 130 - 20, 270, 39, 27)
        t2 = FakeClaimTask(frames=[(frame, []), (frame, [])])
        t2.marker_frames = [[a_left], [a_right]]
        # 不预调 _foreground_frame()：_read_claim_world_info 内部会推进到帧 0，sleep 后推进到帧 1
        self.assertEqual(t2._read_claim_world_info(acquire=True)["state"], "none")

    def test_far_glow_rejects_large_false_blobs(self):
        # 17:48 失败帧里的假白斑（area 7169–20547 / aspect 1.50 或 3.54）不满足远距约束
        for kwargs in ({"cx": 1142, "cy": 253, "bw": 227, "bh": 91},
                       {"cx": 1622, "cy": 306, "bw": 138, "bh": 92}):
            frame = glow_frame(**kwargs)
            task = FakeClaimTask(frames=[(frame, []), (frame, [])])
            task.marker_frames = [[], []]
            task._foreground_frame()
            info = task._read_claim_world_info(need_distance=False, acquire=True)
            self.assertEqual(info["state"], "none", kwargs)

    def test_glow_blobs_on_real_reference_fixtures_grow_with_closeness(self):
        world = cv2.imread(str(ROOT / "ok_templates" / "training_claim_world.png"))
        prompt = cv2.imread(str(ROOT / "ok_templates" / "training_claim_prompt.png"))
        self.assertIsNotNone(world)
        self.assertIsNotNone(prompt)
        task = FakeClaimTask()
        g6 = task._find_claim_glow(world)
        g3 = task._find_claim_glow(prompt)
        self.assertIsNotNone(g6)
        self.assertIsNotNone(g3)
        # 6m: 5280px(217x110) / 3m: 25000px(551x199)（2026-12-27 实测）
        self.assertGreater(g6["area"], 4000)
        self.assertLess(g6["area"], 7000)
        self.assertGreater(g3["area"], 20000)
        self.assertGreater(g3["area"], g6["area"] * 3)
        # 模板书页徽记 (934,290,39,27) 正下方有光晕 → 采信
        marker6 = B(CLAIM_MARKER_FEATURE, 934, 290, 39, 27)
        self.assertIsNotNone(task._find_claim_glow(world, marker_box=marker6))

    def test_marker_without_glow_is_ignored_as_fake(self):
        # 复现 12-27 14:38：模板 0.912 命中同类书页图标，但正下方没有白光、没有距离文字
        world = cv2.imread(str(ROOT / "ok_templates" / "training_claim_world.png"))
        erased = world.copy()
        erased[340:640, 700:1220] = 0
        marker_fake = B(CLAIM_MARKER_FEATURE, 934, 290, 39, 27)
        task = FakeClaimTask(frames=[(erased, [])])
        task.marker_frames = [[marker_fake]]
        info = task._read_claim_world_info(need_distance=False)
        self.assertEqual(info["state"], "none")
        self.assertIsNone(info["glow"])
        self.assertTrue(any("没有沙漏白光" in line for line in task.logs))

    def test_fake_marker_ignored_then_glow_only_tracking(self):
        world = cv2.imread(str(ROOT / "ok_templates" / "training_claim_world.png"))
        erased = world.copy()
        erased[340:640, 700:1220] = 0
        prompt = cv2.imread(str(ROOT / "ok_templates" / "training_claim_prompt.png"))
        marker_fake = B(CLAIM_MARKER_FEATURE, 934, 290, 39, 27)
        task = FakeClaimTask(frames=[(erased, []), (prompt, [])])
        task.marker_frames = [[marker_fake], []]
        info0 = task._read_claim_world_info(need_distance=False)
        self.assertEqual(info0["state"], "none")
        info1 = task._read_claim_world_info(need_distance=False)
        self.assertEqual(info1["state"], "marker")
        self.assertEqual(info1["source"], "glow")
        self.assertIsNotNone(info1["glow"])
        self.assertGreater(info1["glow"]["area"], 20000)

    def test_region_ocr_skips_distance_when_template_hits_without_need_distance(self):
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 301, 39, 27)
        task = FakeClaimTask(frames=[(None, [])])
        task._executor.frame = glow_frame()
        task.marker_frames = [[marker_ok]]
        calls = []

        def fake_ocr(x=0, y=0, to_x=1, to_y=1, **kwargs):
            calls.append((round(x, 2), round(y, 2), round(to_x, 2), round(to_y, 2)))
            return []

        task.ocr = fake_ocr
        task._foreground_frame()
        info = task._read_claim_world_info(need_distance=False)
        self.assertEqual(info["state"], "marker")
        self.assertEqual(info["source"], "template")
        self.assertIsNone(info["dist_m"])
        # 交互提示 ROI 1 次 + 一致性校验读徽记下方距离 1 次（2026-12-28 起追踪阶段复用一致性）
        self.assertEqual(len(calls), 2)

        info2 = task._read_claim_world_info(need_distance=True)
        self.assertEqual(info2["state"], "marker")
        # 再 +提示 ROI 1 +一致性距离 1 +need_distance 兜底 1 = 5
        self.assertEqual(len(calls), 5)

    def test_read_world_info_reports_blocked_marker_when_glow_missing(self):
        # 模板命中但正下方白光未识别（被角色虚化遮挡/过小）时，获取阶段返回 blocked_marker
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(frames=[(black_frame(), [])])
        task.marker_frames = [[marker]]
        info = task._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info["state"], "none")
        self.assertIs(info.get("blocked_marker"), marker)
        # 白光可见并被采信时不带 blocked_marker
        task2 = FakeClaimTask(frames=[(glow_frame(), [])])
        task2.marker_frames = [[marker]]
        info2 = task2._read_claim_world_info(need_distance=False, acquire=True)
        self.assertEqual(info2["state"], "marker")
        self.assertNotIn("blocked_marker", info2)

    def test_blocked_marker_aligned_probes_two_steps_then_acquires(self):
        # 书页徽记已对准但白光被挡：先 W 2 步试探，白光恢复可见后正常获取并走到提示
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(frames=[
            (black_frame(), []),
            (glow_frame(), [B("16m", 940, 320, 40, 16)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker], [marker], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [])
        self.assertEqual([k for k, _ in task.steps], ["w", "w", "w"])
        self.assertTrue(any("前推 2 步试探（第 1/2 次）" in line for line in task.logs))
        self.assertTrue(any("沙漏候选获取（source=template" in line for line in task.logs))

    def test_blocked_marker_offcenter_aligns_before_probe_walk(self):
        # 徽记偏右 +420.5px：先转镜头对准（不走），对准后仍无白光才前推 2 步
        marker_off = B(CLAIM_MARKER_FEATURE, 1361, 290, 39, 27)
        marker_ok = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(frames=[
            (black_frame(), []),
            (black_frame(), []),
            (glow_frame(), [B("16m", 940, 320, 40, 16)]),
            (None, prompt_boxes()),
            (DIALOG_IMAGE, dialog_boxes()),
            (None, success_boxes(30)),
            (None, success_boxes(30)),
        ])
        task.marker_frames = [[marker_off], [marker_ok], [marker_ok], [], [], [], []]
        claim = run_claim(task, 1)
        self.assertEqual(claim["cost"], 30)
        self.assertEqual(task.turns, [(841, 0)])
        self.assertEqual([k for k, _ in task.steps], ["w", "w", "w"])

    def test_blocked_marker_probe_is_bounded_for_fake_marker(self):
        # 假书页图标始终没有白光：试探最多 2 次（4 步 W），之后回到正常扫描并有界失败
        marker = B(CLAIM_MARKER_FEATURE, 940, 290, 39, 27)
        task = FakeClaimTask(
            {"Claim Scan Max Turns": 4, "Claim Locate Timeout": 300},
            frames=[(black_frame(), [])] * 60,
        )
        task.marker_frames = [[marker]] * 60
        with mock.patch("tasks.training_claim.time.time", FakeClock().time):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._locate_claim_prompt(1)
        self.assertIn("仍未识别到", str(ctx.exception))
        self.assertEqual(task.shots, ["training_claim_prompt_not_found"])
        self.assertEqual([k for k, _ in task.steps], ["w", "w", "w", "w"])
        probe_logs = [line for line in task.logs if "前推 2 步试探" in line]
        self.assertEqual(len(probe_logs), 2)
        self.assertEqual(len(task.turns), 4 + 12)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
