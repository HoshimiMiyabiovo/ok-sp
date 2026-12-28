"""阶段计划奖励领取（stage_rules / stage_plan）的离线测试（offline/planned）。

不连真实窗口、不发输入：纯规则用合成观察/合成像素帧；流程 mock OCR/取帧/点击/账本。
页面/按钮/红点坐标与文案均为参考默认值且未实机取证，测试只验证「默认关闭、不会盲点、
两帧确认、ActionJournal、回执核验、失败取证」这些结构性约定。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import stage_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.framework.journal import PendingOperationError
from tasks.stage_plan import STAGE_PLAN_GATE_KEY, StagePlanDailyTask, StagePlanFlowMixin
from tasks.stage_rules import StageCandidate, StageObservation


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


class FakeStage(StagePlanDailyTask):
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


class StepClock:
    """可预测递增的 time.time 假时钟（每次调用 +0.1s）。"""

    def __init__(self, start=0.0, step=0.1):
        self.now = start
        self.step = step

    def __call__(self):
        value = self.now
        self.now += self.step
        return value


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def make_candidate(x=200.0, y=790.0, width=100.0, height=36.0, has_dot=True, text="领取"):
    return StageCandidate(x=x, y=y, width=width, height=height, has_dot=has_dot, text=text)


def make_frame(size=(1080, 1920), red_dot=None):
    frame = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    if red_dot is not None:
        cx, cy = int(round(red_dot[0])), int(round(red_dot[1]))
        frame[max(0, cy - 3):cy + 4, max(0, cx - 3):cx + 4] = (20, 20, 230)  # BGR 红
    return frame


class StageRulesTest(unittest.TestCase):
    def test_select_leftmost_picks_leftmost_dotted(self):
        left_nodot = make_candidate(120, 800, has_dot=False)
        mid = make_candidate(300, 800, has_dot=True)
        right = make_candidate(500, 800, has_dot=True)
        chosen, reason = stage_rules.select_leftmost([right, left_nodot, mid])
        self.assertIs(chosen, mid)
        self.assertEqual(reason, "")

    def test_select_leftmost_no_dot_and_conflict(self):
        self.assertEqual(stage_rules.select_leftmost([make_candidate(has_dot=False)]),
                         (None, ""))
        same_x_two_rows = [make_candidate(300, 790), make_candidate(302, 900)]
        chosen, reason = stage_rules.select_leftmost(same_x_two_rows)
        self.assertIsNone(chosen)
        self.assertIn("多个", reason)
        # 同一位置重复 OCR 框不算冲突
        duplicate = [make_candidate(300, 790), make_candidate(302, 792)]
        chosen, reason = stage_rules.select_leftmost(duplicate)
        self.assertIsNotNone(chosen)
        self.assertEqual(reason, "")
        self.assertEqual(stage_rules.select_leftmost([make_candidate(width=0)]), (None, ""))

    def test_stable_leftmost_requires_two_frames_same_position(self):
        obs1 = StageObservation(True, (make_candidate(300, 790),))
        obs2 = StageObservation(True, (make_candidate(303, 792),))
        obs_shift = StageObservation(True, (make_candidate(900, 790),))
        obs_nodot = StageObservation(True, (make_candidate(300, 790, has_dot=False),))
        obs_overlay = StageObservation(True, (make_candidate(300, 790),), reward_overlay=True)
        obs_off = StageObservation(False, (make_candidate(300, 790),))
        self.assertIsNotNone(stage_rules.stable_leftmost(obs1, obs2))
        self.assertIsNone(stage_rules.stable_leftmost(obs1, obs_shift))
        self.assertIsNone(stage_rules.stable_leftmost(obs1, obs_nodot))
        self.assertIsNone(stage_rules.stable_leftmost(obs1, obs_overlay))
        self.assertIsNone(stage_rules.stable_leftmost(obs1, obs_off))
        self.assertIsNone(stage_rules.stable_leftmost(None, obs1))
        self.assertIsNone(stage_rules.stable_leftmost(obs1, obs2, tolerance_px=1.0))

    def test_no_claimable_stable(self):
        empty = StageObservation(True, ())
        nodot = StageObservation(True, (make_candidate(has_dot=False),))
        dotted = StageObservation(True, (make_candidate(has_dot=True),))
        self.assertTrue(stage_rules.no_claimable_stable(empty, nodot))
        self.assertTrue(stage_rules.no_claimable_stable(nodot, nodot))
        self.assertFalse(stage_rules.no_claimable_stable(empty, dotted))
        self.assertFalse(stage_rules.no_claimable_stable(StageObservation(False, ()), empty))
        self.assertFalse(stage_rules.no_claimable_stable(
            StageObservation(True, (), reward_overlay=True), empty))

    def test_claim_receipt_reward_single_frame(self):
        before = make_candidate()
        frames = [StageObservation(True, (), reward_overlay=True)]
        status, detail = stage_rules.claim_receipt(before, frames)
        self.assertEqual(status, "reward")
        self.assertIn("已获得", detail)

    def test_claim_receipt_button_gone_needs_two_consecutive_frames(self):
        before = make_candidate()
        gone = StageObservation(True, ())
        still = StageObservation(True, (make_candidate(203, 792, has_dot=False),))
        status, _ = stage_rules.claim_receipt(before, [gone])
        self.assertIsNone(status)
        status, _ = stage_rules.claim_receipt(before, [gone, still, gone])
        self.assertIsNone(status)
        status, detail = stage_rules.claim_receipt(before, [gone, still, gone, gone])
        self.assertEqual(status, "button_gone")
        self.assertIn("2 帧", detail)

    def test_claim_receipt_resets_on_off_page_or_invalid_frame(self):
        before = make_candidate()
        gone = StageObservation(True, ())
        off = StageObservation(False, ())
        invalid = StageObservation(frame_valid=False)
        overlay = StageObservation(True, (), reward_overlay=True)
        self.assertIsNone(stage_rules.claim_receipt(before, [gone, off, gone])[0])
        self.assertIsNone(stage_rules.claim_receipt(before, [gone, invalid, gone])[0])
        self.assertEqual(stage_rules.claim_receipt(before, [gone, overlay])[0], "reward")
        self.assertEqual(stage_rules.claim_receipt(None, [gone, gone]), (None, ""))

    def test_button_present_and_center(self):
        before = make_candidate(300, 790)
        self.assertEqual(stage_rules.candidate_center(before), (350.0, 808.0))
        near = StageObservation(True, (make_candidate(305, 795, has_dot=False),))
        far = StageObservation(True, (make_candidate(400, 795, has_dot=False),))
        self.assertTrue(stage_rules.button_present(near, before))
        self.assertFalse(stage_rules.button_present(far, before))
        self.assertFalse(stage_rules.button_present(None, before))

    def test_red_dot_pixels(self):
        frame = make_frame(red_dot=(640, 300))
        self.assertTrue(stage_rules.has_red_dot(frame, (640, 300), 8, 8, min_red_pixels=8))
        self.assertFalse(stage_rules.has_red_dot(frame, (100, 100), 8, 8))
        self.assertFalse(stage_rules.has_red_dot(None, (640, 300), 8, 8))
        # 绿色/白色块不算红点
        green = np.zeros((100, 100, 3), dtype=np.uint8)
        green[40:60, 40:60] = (30, 220, 30)
        self.assertFalse(stage_rules.has_red_dot(green, (50, 50), 12, 12))
        # 红点像素阈值可调
        sparser = make_frame(red_dot=(640, 300))
        sparser[297:304, 637:644] = 0
        sparser[300, 640] = (20, 20, 230)
        self.assertFalse(stage_rules.has_red_dot(sparser, (640, 300), 8, 8, min_red_pixels=8))
        self.assertTrue(stage_rules.has_red_dot(sparser, (640, 300), 8, 8, min_red_pixels=1))
        self.assertFalse(stage_rules.has_red_dot(frame, (5000, 5000), 8, 8))


class ObservationTest(unittest.TestCase):
    def test_observation_detects_dot_and_overlay_and_filters_text_region(self):
        task = FakeStage()
        frame = make_frame()
        claim_box = make_box("领取", 300, 790, 100, 36)
        cx, cy = 350.0, 808.0
        dot_x = cx + 0.0789 * 1920
        dot_y = cy - 0.3736 * 1080
        frame = make_frame(red_dot=(dot_x, dot_y))
        boxes = [
            make_box("阶段计划", 100, 40, 160, 40),
            claim_box,
            make_box("领取", 50, 100, 100, 36),  # 不在领取区域
            make_box("返回", 300, 790, 100, 36),  # 不是领取文案
        ]
        obs = task._stage_observation(frame=frame, boxes=boxes)
        self.assertTrue(obs.on_page)
        self.assertTrue(obs.frame_valid)
        self.assertFalse(obs.reward_overlay)
        self.assertEqual(len(obs.candidates), 1)
        self.assertTrue(obs.candidates[0].has_dot)
        # 同位置去掉红点 → has_dot False，不盲点
        no_dot = task._stage_observation(frame=make_frame(), boxes=boxes)
        self.assertFalse(no_dot.candidates[0].has_dot)
        # 奖励浮层文本
        overlay_boxes = boxes + [make_box("已 获 得", 800, 300, 160, 50)]
        overlay = task._stage_observation(frame=frame, boxes=overlay_boxes)
        self.assertTrue(overlay.reward_overlay)

    def test_esc_menu_is_not_plan_page(self):
        task = FakeStage()
        frame = make_frame()
        menu_boxes = [make_box("城中大事"), make_box("待办事项"), make_box("阶段计划")]
        obs = task._stage_observation(frame=frame, boxes=menu_boxes)
        self.assertFalse(obs.on_page)
        self.assertFalse(task._is_stage_plan_page(menu_boxes))
        page_boxes = [make_box("阶段计划")]
        self.assertTrue(task._is_stage_plan_page(page_boxes))
        self.assertFalse(task._is_stage_plan_page([]))

    def test_config_overrides_claim_texts_region_and_reward_text(self):
        task = FakeStage({
            "Stage Plan Entry Text": "计划",
            "Stage Plan Claim Texts": "领取奖励,可领取",
            "Stage Plan Claim Region": "0.0,0.0,0.5,0.5",
            "Stage Plan Reward Text": "获得奖励",
            "Stage Plan Dot Offset X": 0.0,
            "Stage Plan Dot Offset Y": 0.0,
            "Stage Plan Dot Size X": 0.01,
            "Stage Plan Dot Size Y": 0.01,
        })
        frame = make_frame(red_dot=(60, 40))
        boxes = [make_box("计划"), make_box("领取奖励", 10, 22, 100, 36),
                 make_box("获得奖励", 10, 500, 120, 40),
                 make_box("领取", 900, 900, 100, 36)]
        obs = task._stage_observation(frame=frame, boxes=boxes)
        self.assertTrue(obs.on_page)
        self.assertTrue(obs.reward_overlay)
        self.assertEqual(len(obs.candidates), 1)
        self.assertTrue(obs.candidates[0].has_dot)
        self.assertEqual(obs.candidates[0].text, "领取奖励")
        self.assertEqual(task._stage_claim_region(), (0.0, 0.0, 0.5, 0.5))
        # 非法区域回退默认
        self.assertEqual(task._parse_region("0.9,0.9,0.1,0.1", "0.1,0.2,0.3,0.4"),
                         (0.1, 0.2, 0.3, 0.4))
        self.assertEqual(task._parse_region(None, "0.1,0.2,0.3,0.4"),
                         (0.1, 0.2, 0.3, 0.4))

    def test_invalid_frame_returns_invalid_observation(self):
        task = FakeStage()
        obs = task._stage_observation(frame=None, boxes=[])
        self.assertFalse(obs.frame_valid)
        self.assertFalse(obs.on_page)


class SituationFlowTest(unittest.TestCase):
    def test_two_frame_confirm_returns_claim(self):
        task = FakeStage({"Stage Plan Wait Timeout": 5.0})
        cand = make_candidate()
        obs = StageObservation(True, (cand,))
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", side_effect=[obs, obs]), \
                mock.patch.object(task, "_safe_sleep"):
            status, chosen = task._wait_stage_situation()
        self.assertEqual(status, "claim")
        self.assertEqual(chosen, cand)

    def test_single_frame_then_change_does_not_click(self):
        task = FakeStage({"Stage Plan Wait Timeout": 0.25, "Stage Plan Poll Seconds": 0})
        obs1 = StageObservation(True, (make_candidate(300, 790),))
        obs2 = StageObservation(True, (make_candidate(700, 790),))
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", side_effect=[obs1, obs2, obs2]), \
                mock.patch.object(task, "_safe_sleep"):
            status, detail = task._wait_stage_situation()
        self.assertEqual(status, "claim")  # obs2+obs2 连续两帧才成立
        self.assertEqual(detail, obs2.candidates[0])
        # 若每帧最左位置都不同，则超时 unknown，不会返回 claim
        obs3 = StageObservation(True, (make_candidate(900, 790),))
        with mock.patch("tasks.stage_plan.time.time", StepClock(step=0.2)), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", side_effect=[obs1, obs2, obs3, obs3]), \
                mock.patch.object(task, "_safe_sleep"):
            status, detail = task._wait_stage_situation()
        self.assertEqual(status, "unknown")
        self.assertIn("两帧", detail)

    def test_no_dot_two_frames_returns_done(self):
        task = FakeStage({"Stage Plan Wait Timeout": 5.0})
        empty = StageObservation(True, ())
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", side_effect=[empty, empty]), \
                mock.patch.object(task, "_safe_sleep"):
            status, detail = task._wait_stage_situation()
        self.assertEqual(status, "done")
        self.assertIsNone(detail)

    def test_ambiguous_dot_times_out_unknown(self):
        task = FakeStage({"Stage Plan Wait Timeout": 0.15, "Stage Plan Poll Seconds": 0})
        ambiguous = StageObservation(True, (make_candidate(300, 790), make_candidate(302, 900)))
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", return_value=ambiguous), \
                mock.patch.object(task, "_safe_sleep"):
            status, detail = task._wait_stage_situation()
        self.assertEqual(status, "unknown")
        self.assertIn("多个", detail)


class ClaimFlowTest(unittest.TestCase):
    def test_gate_closed_skips_without_input(self):
        task = FakeStage()
        with mock.patch.object(task, "_open_stage_plan_page") as open_page, \
                mock.patch.object(task, "click") as click:
            result = task._claim_stage_plan()
        self.assertEqual(result, "未启用")
        open_page.assert_not_called()
        click.assert_not_called()
        self.assertTrue(task.has_log("跳过阶段计划"))

    def test_gate_enabled_runs_open_claim_leave(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        order = []
        with mock.patch.object(task, "_open_stage_plan_page",
                               side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_claim_stage_rewards",
                                  side_effect=lambda: order.append("claim") or 2), \
                mock.patch.object(task, "_leave_stage_plan_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            result = task._claim_stage_plan()
        self.assertEqual(order, ["open", "claim", "leave"])
        self.assertIn("2", result)

    def test_claim_rewards_loops_until_done(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        cand = make_candidate()
        with mock.patch.object(task, "_wait_stage_situation",
                               side_effect=[("claim", cand), ("done", None)]), \
                mock.patch.object(task, "_claim_stage_reward") as claim_reward:
            claimed = task._claim_stage_rewards()
        self.assertEqual(claimed, 1)
        claim_reward.assert_called_once_with(1, cand)

    def test_claim_reward_writes_journal_and_confirms_reward_overlay(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        task._frame = make_frame()
        cand = make_candidate()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_wait_stage_claim_receipt",
                                  return_value=("reward", "识别到「已获得」奖励浮层")), \
                mock.patch.object(task, "_close_stage_reward_overlay") as close, \
                mock.patch.object(task, "click") as click:
            task._claim_stage_reward(1, cand)
        click.assert_called_once()
        args, kwargs = click.call_args
        self.assertEqual(args[0].name, "stage_plan_claim")
        self.assertAlmostEqual(kwargs["down_time"], 0.10)
        close.assert_called_once()
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "stage_plan", "claim_1"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)

    def test_button_gone_receipt_does_not_close_overlay(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        task._frame = make_frame()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_wait_stage_claim_receipt",
                                  return_value=("button_gone", "领取按钮连续 2 帧消失")), \
                mock.patch.object(task, "_close_stage_reward_overlay") as close, \
                mock.patch.object(task, "click"):
            task._claim_stage_reward(1, make_candidate())
        close.assert_not_called()
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("button_gone"))

    def test_claim_receipt_unverified_marks_uncertain_and_fails(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        task._frame = make_frame()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_wait_stage_claim_receipt", return_value=None), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_stage_reward(1, make_candidate())
        click.assert_called_once()
        shot.assert_called_once_with("stage_plan_receipt_unverified")
        self.assertIn("不重复点击", str(ctx.exception))
        self.assertEqual(task._claim_journal_override.calls[0][0], "begin")
        self.assertEqual(task._claim_journal_override.calls[1][0], "uncertain")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_click_exception_marks_uncertain(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        task._frame = make_frame()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                task._claim_stage_reward(1, make_candidate())
        self.assertEqual(task._claim_journal_override.calls[1][0], "uncertain")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_claim_limit_fails_when_still_claimable(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True, "Max Stage Claims": 1})
        cand = make_candidate()
        with mock.patch.object(task, "_wait_stage_situation",
                               return_value=("claim", cand)), \
                mock.patch.object(task, "_claim_stage_reward") as claim_reward, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_stage_rewards()
        claim_reward.assert_called_once()
        shot.assert_called_once_with("stage_plan_claim_limit")
        self.assertIn("上限", str(ctx.exception))

    def test_state_unknown_fails_before_click(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        with mock.patch.object(task, "_wait_stage_situation",
                               return_value=("unknown", "等待两帧确认")), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._claim_stage_rewards()
        click.assert_not_called()
        shot.assert_called_once_with("stage_plan_state_unknown")

    def test_wait_claim_receipt_two_absent_frames_returns_button_gone(self):
        task = FakeStage({"Stage Plan Receipt Timeout": 5.0})
        gone = StageObservation(True, ())
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", side_effect=[gone, gone]), \
                mock.patch.object(task, "_safe_sleep"):
            result = task._wait_stage_claim_receipt(make_candidate())
        self.assertEqual(result[0], "button_gone")

    def test_wait_claim_receipt_times_out_returns_none(self):
        task = FakeStage({"Stage Plan Receipt Timeout": 0.05, "Stage Plan Poll Seconds": 0})
        still = StageObservation(True, (make_candidate(has_dot=False),))
        with mock.patch("tasks.stage_plan.time.time", StepClock()), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_stage_observation", return_value=still), \
                mock.patch.object(task, "_safe_sleep"):
            result = task._wait_stage_claim_receipt(make_candidate())
        self.assertIsNone(result)

    def test_close_overlay_prefers_hint_then_blank(self):
        task = FakeStage()
        hint = make_box("点击空白区域关闭", 800, 980, 200, 30)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[hint]), \
                mock.patch.object(task, "_wait_stage_reward_overlay_closed", return_value=True), \
                mock.patch.object(task, "click") as click:
            task._close_stage_reward_overlay()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], hint)
        blank = make_box("stage_plan_reward_blank")
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[]), \
                mock.patch.object(task, "box_of_screen", return_value=blank) as box_of_screen, \
                mock.patch.object(task, "_wait_stage_reward_overlay_closed", return_value=True), \
                mock.patch.object(task, "click") as click:
            task._close_stage_reward_overlay()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], blank)
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, 0.50, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, 0.78, places=4)

    def test_close_overlay_stuck_fails_with_evidence(self):
        task = FakeStage()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[]), \
                mock.patch.object(task, "box_of_screen", return_value=make_box("blank")), \
                mock.patch.object(task, "_wait_stage_reward_overlay_closed", return_value=False), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._close_stage_reward_overlay()
        shot.assert_called_once_with("stage_plan_reward_overlay_stuck")


class EntryAndConfigTest(unittest.TestCase):
    def test_open_page_missing_entry_fails_with_evidence(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        with mock.patch.object(task, "_open_stage_plan_esc_menu"), \
                mock.patch.object(task, "_wait_text_box", return_value=None), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._open_stage_plan_page()
        shot.assert_called_once_with("stage_plan_entry_missing")

    def test_open_page_clicks_entry_and_waits(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True, "Stage Plan Settle Seconds": 0})
        entry = make_box("阶段计划", 100, 100, 120, 40)
        with mock.patch.object(task, "_open_stage_plan_esc_menu") as esc, \
                mock.patch.object(task, "_wait_text_box", return_value=entry), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_stage_plan_page", return_value=True):
            task._open_stage_plan_page()
        esc.assert_called_once()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], entry)

    def test_open_page_failure_fails_with_evidence(self):
        task = FakeStage({STAGE_PLAN_GATE_KEY: True})
        entry = make_box("阶段计划", 100, 100, 120, 40)
        with mock.patch.object(task, "_open_stage_plan_esc_menu"), \
                mock.patch.object(task, "_wait_text_box", return_value=entry), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_stage_plan_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._open_stage_plan_page()
        shot.assert_called_once_with("stage_plan_page_failed")

    def test_leave_to_main_world_retries_esc_then_fails(self):
        task = FakeStage({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", side_effect=[False, False, False, False, False]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._leave_stage_plan_to_main_world()
        self.assertEqual(send_key.call_count, 4)
        shot.assert_called_once_with("stage_plan_return_main_world_failed")
        task2 = FakeStage({"Main World Features": ""})
        with mock.patch.object(task2, "send_key") as send_key:
            task2._leave_stage_plan_to_main_world()
        send_key.assert_not_called()

    def test_run_requires_admin_and_gate(self):
        task = FakeStage()
        with mock.patch("tasks.stage_plan.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException):
                task.run()
        with mock.patch("tasks.stage_plan.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach:
            task.run()
        attach.assert_not_called()
        self.assertTrue(task.has_log("跳过阶段计划"))

    def test_default_config_gate_off_and_planned_evidence(self):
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
            task = StagePlanDailyTask()
        self.assertFalse(task.visible)
        self.assertEqual(task.evidence, EvidenceLevel.PLANNED)
        self.assertFalse(task.default_config[STAGE_PLAN_GATE_KEY])
        from tasks.stage_plan import STAGE_PLAN_CONFIG_DESCRIPTION
        for key in STAGE_PLAN_CONFIG_DESCRIPTION:
            self.assertIn(key, task.config_description, key)
        doc = sys.modules[StagePlanFlowMixin.__module__].__doc__ or ""
        self.assertIn("offline/planned", doc)
        self.assertIn("未实机验证", doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
