"""剧情推进/跳过（tasks/quest_rules.py + tasks/quest_flow.py）离线测试。

全部离线：规则用纯逻辑/ok.Box 夹具；流程用 FakeQuestTask 模拟帧、OCR、点击、按键、鼠标指针。
没有实机截图夹具，合成帧/假 OCR 只验证流程与判定，不代表实机已验证。
"""

import os
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, Box, TaskDisabledException

from tasks import quest_rules
from tasks.game_base import GameTaskBase
from tasks.quest_flow import QUEST_DEFAULT_CONFIG, QuestFlowMixin, QuestFlowTask


def box(x, y, w, h, name, confidence=0.99):
    return Box(x, y, w, h, confidence, name)


def dark_frame(width=640, height=360):
    return np.zeros((height, width, 3), dtype=np.uint8)


def gold_frame(blobs=((560, 320, 20, 20),), width=640, height=360):
    """BGR 画亮金色块（HSV H≈22、S≈222、V≈240，命中亮暖掩码）。"""

    frame = dark_frame(width, height)
    for x, y, w, h in blobs:
        frame[y:y + h, x:x + w] = (30, 190, 240)
    return frame


def subtitle_boxes():
    return [box(120, 300, 220, 20, "这是一句剧情字幕")]


def skip_boxes():
    return [box(560, 20, 50, 18, "跳过")]


def confirm_dialog_boxes(prompt="是否跳过剧情", confirm="确认", risk=None):
    boxes = [box(200, 140, 240, 24, prompt), box(390, 240, 60, 24, confirm)]
    if risk:
        boxes.append(box(200, 190, 240, 20, risk))
    return boxes


def summary_boxes(title="剧情梗概", watch="继续观看", skip="跳过剧情", risk=None):
    boxes = [box(260, 100, 110, 24, title),
             box(180, 220, 80, 24, watch),
             box(400, 220, 80, 24, skip)]
    if risk:
        boxes.append(box(250, 280, 140, 20, risk))
    return boxes


class FakeQuestTask(QuestFlowMixin, GameTaskBase):
    """绕过 BaseTask 运行时初始化，只保留被测 mixin 需要的字段与工具。"""

    def __init__(self, config=None):
        self.config = dict(QUEST_DEFAULT_CONFIG)
        self.config.update(config or {})
        self.logs = []
        self.clicks = []
        self.keys = []
        self.relative_moves = []
        self.sleeps = []
        self.ocr_frames = []
        self.ocr_boxes = []
        self.feature_boxes = {}
        self.pointer = [500, 400]
        self.foreground = True
        self.exploration = False
        self.fail_click = False
        self.fail_key = False
        self._frame = dark_frame()

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _is_window_foreground(self):
        return self.foreground

    def _quest_in_exploration(self, frame):
        return self.exploration

    def _read_pointer_position(self):
        return tuple(self.pointer)

    def move_mouse_relative(self, dx, dy=0):
        if self.fail_click:
            raise TaskDisabledException("输入守卫拒绝（测试）")
        self.relative_moves.append((int(dx), int(dy)))
        self.pointer[0] += int(dx)
        self.pointer[1] += int(dy)
        return True

    def click(self, x=-1, y=-1, after_sleep=0, **kwargs):
        if self.fail_click:
            raise TaskDisabledException("输入守卫拒绝（测试）")
        if isinstance(x, Box):
            cx = x.x + x.width / 2.0
            cy = x.y + x.height / 2.0
            self.clicks.append((x.name, cx, cy))
            self.pointer = [int(round(cx)), int(round(cy))]
        else:
            self.clicks.append((str(x), x, y))
        return True

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        if self.fail_key:
            raise TaskDisabledException("输入守卫拒绝（测试）")
        self.keys.append(key)
        return True

    def ocr(self, frame=None, log=False, **kwargs):
        self.ocr_frames.append(frame)
        return list(self.ocr_boxes)

    def feature_exists(self, name):
        return name in self.feature_boxes

    def find_one(self, name, threshold=0, frame=None, **kwargs):
        value = self.feature_boxes.get(name)
        if isinstance(value, list):
            return value[0] if value else None
        return value

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)


class QuestRulesTest(unittest.TestCase):
    def test_format_helpers(self):
        self.assertEqual(quest_rules.compact(" 跳过 剧情 "), "跳过剧情")
        self.assertEqual(quest_rules.parse_region("0.1, 0.2, 0.3, 0.4"), (0.1, 0.2, 0.3, 0.4))
        self.assertIsNone(quest_rules.parse_region("bad"))
        self.assertEqual(quest_rules.parse_region("0.5,0.5,0.4,0.6", (0, 0, 1, 1)), (0, 0, 1, 1))
        self.assertEqual(quest_rules.split_keywords("", ("奖励",)), ["奖励"])
        self.assertEqual(quest_rules.split_keywords("跳过，跳过剧情"), ["跳过", "跳过剧情"])
        self.assertEqual(quest_rules.clamp_confirm_observe_seconds(1.0), 4.0)
        self.assertEqual(quest_rules.clamp_confirm_observe_seconds("6"), 6.0)
        self.assertEqual(quest_rules.clamp_confirm_observe_seconds("bad"), 4.0)

    def test_risk_keywords_detection(self):
        for word in ("奖励", "支付", "消耗", "购买", "充值", "解锁", "兑换", "花费", "扣除", "扣费"):
            self.assertTrue(quest_rules.contains_risk("跳过将%s" % word, quest_rules.DEFAULT_RISK_KEYWORDS))
        self.assertFalse(quest_rules.contains_risk("是否跳过剧情？", quest_rules.DEFAULT_RISK_KEYWORDS))

    def test_confirm_dialog_requires_prompt_unique_confirm_and_no_risk(self):
        size = (640, 360)
        ok = quest_rules.find_confirm_dialog(
            confirm_dialog_boxes(), size, dialog_region=quest_rules.DEFAULT_DIALOG_REGION)
        self.assertIsNotNone(ok)
        self.assertTrue(ok.accepted)
        self.assertEqual(ok.confirm_box.name, "确认")

        risk = quest_rules.find_confirm_dialog(
            confirm_dialog_boxes(risk="跳过剧情将无法获得奖励"), size,
            dialog_region=quest_rules.DEFAULT_DIALOG_REGION)
        self.assertIsNotNone(risk)
        self.assertFalse(risk.accepted)
        self.assertTrue(risk.risk_boxes)
        self.assertIn("风险文案", risk.reason)

        for risk_text in ("跳过需支付费用", "跳过将消耗道具"):
            with self.subTest(risk=risk_text):
                blocked = quest_rules.find_confirm_dialog(
                    confirm_dialog_boxes(risk=risk_text), size,
                    dialog_region=quest_rules.DEFAULT_DIALOG_REGION)
                self.assertFalse(blocked.accepted)

        two_buttons = confirm_dialog_boxes() + [box(460, 240, 60, 24, "确定")]
        ambiguous = quest_rules.find_confirm_dialog(
            two_buttons, size, dialog_region=quest_rules.DEFAULT_DIALOG_REGION)
        self.assertFalse(ambiguous.accepted)
        self.assertIn("唯一", ambiguous.reason)

        self.assertIsNone(quest_rules.find_confirm_dialog(
            [box(390, 240, 60, 24, "确认")], size, dialog_region=quest_rules.DEFAULT_DIALOG_REGION))
        no_confirm = quest_rules.find_confirm_dialog(
            [box(200, 140, 240, 24, "是否跳过剧情"), box(200, 240, 60, 24, "取消")], size,
            dialog_region=quest_rules.DEFAULT_DIALOG_REGION)
        self.assertFalse(no_confirm.accepted)

    def test_summary_detection_layout_and_risk(self):
        size = (640, 360)
        view = quest_rules.find_summary(summary_boxes(), size,
                                        summary_region=quest_rules.DEFAULT_SUMMARY_REGION)
        self.assertTrue(view.present)
        self.assertTrue(view.complete)
        self.assertTrue(view.layout_ok)
        self.assertEqual(view.watch_box.name, "继续观看")
        self.assertEqual(view.skip_box.name, "跳过剧情")
        self.assertFalse(view.risk_boxes)

        risk = quest_rules.find_summary(summary_boxes(risk="跳过需消耗"), size,
                                        summary_region=quest_rules.DEFAULT_SUMMARY_REGION)
        self.assertTrue(risk.risk_boxes)

        swapped = [box(260, 100, 110, 24, "剧情梗概"),
                   box(400, 220, 80, 24, "继续观看"),
                   box(180, 220, 80, 24, "跳过剧情")]
        bad = quest_rules.find_summary(swapped, size,
                                       summary_region=quest_rules.DEFAULT_SUMMARY_REGION)
        self.assertFalse(bad.layout_ok)
        self.assertTrue(bad.complete)

        missing = [box(260, 100, 110, 24, "剧情梗概"), box(180, 220, 80, 24, "继续观看")]
        partial = quest_rules.find_summary(missing, size,
                                           summary_region=quest_rules.DEFAULT_SUMMARY_REGION)
        self.assertTrue(partial.present)
        self.assertFalse(partial.complete)
        self.assertIsNone(quest_rules.find_summary(
            [box(180, 220, 80, 24, "继续观看")], size,
            summary_region=quest_rules.DEFAULT_SUMMARY_REGION))

    def test_classify_story_view_collects_signals(self):
        size = (640, 360)
        boxes = subtitle_boxes() + skip_boxes() + [box(560, 60, 50, 18, "自动")]
        view = quest_rules.classify_story_view(
            boxes, size, skip_texts=quest_rules.DEFAULT_SKIP_TEXTS,
            advance_texts=quest_rules.DEFAULT_ADVANCE_TEXTS,
            confirm_texts=quest_rules.DEFAULT_CONFIRM_TEXTS,
            risk_keywords=quest_rules.DEFAULT_RISK_KEYWORDS)
        self.assertTrue(view.has_subtitle)
        self.assertEqual(len(view.skip_boxes), 1)
        self.assertEqual(len(view.top_control_boxes), 1)
        self.assertTrue(view.story_context)
        self.assertFalse(view.exploration)
        explored = quest_rules.classify_story_view(
            boxes, size, skip_texts=quest_rules.DEFAULT_SKIP_TEXTS,
            advance_texts=quest_rules.DEFAULT_ADVANCE_TEXTS,
            confirm_texts=quest_rules.DEFAULT_CONFIRM_TEXTS,
            risk_keywords=quest_rules.DEFAULT_RISK_KEYWORDS, exploration=True)
        self.assertTrue(explored.exploration)
        self.assertEqual(explored.subtitle_boxes, ())

    def test_decide_advance_click_space_and_options(self):
        sub = (quest_rules.TextBox(120, 300, 220, 20, "台词"),)
        adv = (quest_rules.TextBox(560, 320, 20, 20, "prompt"),)
        opt = (quest_rules.TextBox(450, 160, 90, 20, "选项一"),)
        click = quest_rules.decide_quest_action(
            quest_rules.StoryView(subtitle_boxes=sub, advance_boxes=adv),
            skip_story=False, auto_advance=True)
        self.assertEqual(click.kind, quest_rules.ACTION_ADVANCE_CLICK)
        self.assertIs(click.box, adv[0])
        space = quest_rules.decide_quest_action(
            quest_rules.StoryView(subtitle_boxes=sub), skip_story=False, auto_advance=True)
        self.assertEqual(space.kind, quest_rules.ACTION_ADVANCE_SPACE)
        options = quest_rules.decide_quest_action(
            quest_rules.StoryView(subtitle_boxes=sub, advance_boxes=adv, option_boxes=opt),
            skip_story=False, auto_advance=True)
        self.assertEqual(options.kind, quest_rules.ACTION_WAIT_OPTIONS)
        self.assertFalse(options.is_input)
        off = quest_rules.decide_quest_action(
            quest_rules.StoryView(subtitle_boxes=sub, advance_boxes=adv),
            skip_story=False, auto_advance=False)
        self.assertEqual(off.kind, quest_rules.ACTION_IDLE)

    def test_decide_skip_disabled_never_clicks_skip(self):
        sub = (quest_rules.TextBox(120, 300, 220, 20, "台词"),)
        skip = (quest_rules.TextBox(560, 20, 50, 18, "跳过"),)
        action = quest_rules.decide_quest_action(
            quest_rules.StoryView(subtitle_boxes=sub, skip_boxes=skip),
            skip_story=False, auto_advance=True)
        self.assertEqual(action.kind, quest_rules.ACTION_ADVANCE_SPACE)
        idle = quest_rules.decide_quest_action(
            quest_rules.StoryView(skip_boxes=skip), skip_story=False, auto_advance=True)
        self.assertEqual(idle.kind, quest_rules.ACTION_IDLE)

    def test_decide_skip_enabled_and_confirm_phase(self):
        sub = (quest_rules.TextBox(120, 300, 220, 20, "台词"),)
        skip = (quest_rules.TextBox(560, 20, 50, 18, "跳过"),)
        confirm_box = quest_rules.TextBox(390, 240, 60, 24, "确认")
        dialog = quest_rules.ConfirmDialog(
            prompt_box=quest_rules.TextBox(200, 140, 240, 24, "是否跳过剧情"),
            confirm_box=confirm_box)
        risk_dialog = quest_rules.ConfirmDialog(
            prompt_box=quest_rules.TextBox(200, 140, 240, 24, "是否跳过剧情"),
            risk_boxes=(quest_rules.TextBox(200, 190, 240, 20, "将消耗道具"),),
            reason="确认框含风险文案，未确认")
        view = quest_rules.StoryView(subtitle_boxes=sub, skip_boxes=skip)
        action = quest_rules.decide_quest_action(view, skip_story=True, auto_advance=True)
        self.assertEqual(action.kind, quest_rules.ACTION_SKIP)
        self.assertTrue(action.enters_confirm_phase)

        waiting = quest_rules.decide_quest_action(
            view, skip_story=True, auto_advance=True, confirm_pending=True)
        self.assertEqual(waiting.kind, quest_rules.ACTION_WAIT_CONFIRM)
        self.assertFalse(waiting.is_input, "确认阶段不得再点首次跳过按钮/发空格")

        confirm = quest_rules.decide_quest_action(
            quest_rules.StoryView(confirm_dialog=dialog), skip_story=True, auto_advance=True,
            confirm_pending=True)
        self.assertEqual(confirm.kind, quest_rules.ACTION_CONFIRM_SKIP)
        self.assertIs(confirm.box, confirm_box)
        blocked = quest_rules.decide_quest_action(
            quest_rules.StoryView(confirm_dialog=risk_dialog), skip_story=True,
            auto_advance=True, confirm_pending=True)
        self.assertEqual(blocked.kind, quest_rules.ACTION_CONFIRM_BLOCKED_RISK)
        self.assertFalse(blocked.is_input)
        exhausted = quest_rules.decide_quest_action(
            quest_rules.StoryView(confirm_dialog=dialog), skip_story=True, auto_advance=True,
            confirm_pending=True, confirm_clicks=3, max_confirm_clicks=3)
        self.assertEqual(exhausted.kind, quest_rules.ACTION_WAIT_CONFIRM)

        summary = quest_rules.SummaryView(
            title_box=quest_rules.TextBox(260, 100, 110, 24, "剧情梗概"),
            watch_box=quest_rules.TextBox(180, 220, 80, 24, "继续观看"),
            skip_box=quest_rules.TextBox(400, 220, 80, 24, "跳过剧情"),
            layout_ok=True, title_found=True)
        phase_summary = quest_rules.decide_quest_action(
            quest_rules.StoryView(summary=summary), skip_story=True, auto_advance=True,
            confirm_pending=True)
        self.assertEqual(phase_summary.kind, quest_rules.ACTION_SUMMARY_SKIP)
        phase_no_skip = quest_rules.decide_quest_action(
            quest_rules.StoryView(summary=summary), skip_story=False, auto_advance=True,
            confirm_pending=True)
        self.assertEqual(phase_no_skip.kind, quest_rules.ACTION_WAIT_CONFIRM)

    def test_decide_summary_watch_and_dialog_without_pending(self):
        watch = quest_rules.TextBox(180, 220, 80, 24, "继续观看")
        skip = quest_rules.TextBox(400, 220, 80, 24, "跳过剧情")
        summary = quest_rules.SummaryView(
            title_box=quest_rules.TextBox(260, 100, 110, 24, "剧情梗概"),
            watch_box=watch, skip_box=skip, layout_ok=True, title_found=True)
        action = quest_rules.decide_quest_action(
            quest_rules.StoryView(summary=summary), skip_story=False, auto_advance=True)
        self.assertEqual(action.kind, quest_rules.ACTION_SUMMARY_WATCH)
        self.assertIs(action.box, watch)
        skip_action = quest_rules.decide_quest_action(
            quest_rules.StoryView(summary=summary), skip_story=True, auto_advance=True)
        self.assertEqual(skip_action.kind, quest_rules.ACTION_SUMMARY_SKIP)
        self.assertIs(skip_action.box, skip)
        self.assertTrue(skip_action.enters_confirm_phase)
        risky = quest_rules.SummaryView(
            title_box=quest_rules.TextBox(260, 100, 110, 24, "剧情梗概"),
            watch_box=watch, skip_box=skip, risk_boxes=(quest_rules.TextBox(200, 280, 100, 20, "支付"),),
            layout_ok=True, title_found=True)
        for skip_story in (True, False):
            blocked = quest_rules.decide_quest_action(
                quest_rules.StoryView(summary=risky), skip_story=skip_story, auto_advance=True)
            self.assertEqual(blocked.kind, quest_rules.ACTION_SUMMARY_BLOCKED_RISK)
            self.assertFalse(blocked.is_input)
        dialog = quest_rules.ConfirmDialog(
            prompt_box=quest_rules.TextBox(200, 140, 240, 24, "是否跳过剧情"),
            confirm_box=quest_rules.TextBox(390, 240, 60, 24, "确认"))
        no_pending = quest_rules.decide_quest_action(
            quest_rules.StoryView(confirm_dialog=dialog), skip_story=True, auto_advance=True)
        self.assertEqual(no_pending.kind, quest_rules.ACTION_WAIT_CONFIRM)
        self.assertFalse(no_pending.is_input, "没有本任务触发跳过时绝不点确认")

    def test_confirm_phase_hold_helper(self):
        dialog = quest_rules.ConfirmDialog(
            prompt_box=quest_rules.TextBox(200, 140, 240, 24, "是否跳过剧情"),
            confirm_box=quest_rules.TextBox(390, 240, 60, 24, "确认"))
        view = quest_rules.StoryView(confirm_dialog=dialog)
        self.assertTrue(quest_rules.confirm_phase_should_hold(
            view, skip_story=True, confirm_clicks=0, max_confirm_clicks=3))
        self.assertFalse(quest_rules.confirm_phase_should_hold(
            view, skip_story=True, confirm_clicks=3, max_confirm_clicks=3))
        self.assertFalse(quest_rules.confirm_phase_should_hold(
            quest_rules.StoryView(subtitle_boxes=(quest_rules.TextBox(1, 1, 2, 2, "台词"),)),
            skip_story=True, confirm_clicks=0, max_confirm_clicks=3))


class QuestShapeHeuristicTest(unittest.TestCase):
    def test_detects_gold_blob_in_bottom_right_region(self):
        detected = quest_rules.find_advance_prompt_shape(gold_frame())
        self.assertIsNotNone(detected)
        self.assertAlmostEqual(detected.cx, 570.0, delta=2.0)
        self.assertAlmostEqual(detected.cy, 330.0, delta=2.0)
        self.assertEqual(detected.name, "quest_advance_prompt_heuristic")

    def test_ignores_dark_frame_and_blob_outside_region(self):
        self.assertIsNone(quest_rules.find_advance_prompt_shape(dark_frame()))
        outside = gold_frame(blobs=((40, 40, 20, 20),))
        self.assertIsNone(quest_rules.find_advance_prompt_shape(outside))

    def test_ignores_oversized_edge_and_white_background(self):
        oversized = gold_frame(blobs=((500, 300, 100, 55),))
        self.assertIsNone(quest_rules.find_advance_prompt_shape(oversized))
        edge = gold_frame(blobs=((490, 310, 20, 20),))
        self.assertIsNone(quest_rules.find_advance_prompt_shape(edge))
        plain = np.full((360, 640, 3), 220, dtype=np.uint8)
        # 整帧高亮白会被连通域合并成大块，尺寸超限不采信
        self.assertIsNone(quest_rules.find_advance_prompt_shape(plain))


class QuestFlowTest(unittest.TestCase):
    def make_task(self, config=None):
        return FakeQuestTask(config)

    def test_advance_click_wakes_pointer_and_restores_origin(self):
        task = self.make_task()
        task._frame = gold_frame()
        task.ocr_boxes = subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_ADVANCE_CLICK)
        self.assertEqual(len(task.clicks), 1)
        name, cx, cy = task.clicks[0]
        self.assertAlmostEqual(cx, 570.0, delta=3.0)
        self.assertAlmostEqual(cy, 330.0, delta=3.0)
        # 点击前唤醒指针：先 +8px，再点击把指针设到目标，最后相对位移恢复 (500,400)
        self.assertEqual(task.relative_moves[0], (8, 0))
        self.assertEqual(len(task.relative_moves), 2)
        self.assertEqual(task.relative_moves[1],
                         (int(round(500 - cx)), int(round(400 - cy))))
        self.assertEqual(task.pointer, [500, 400], "点击后必须恢复原指针位置")
        self.assertEqual(task.keys, [])

    def test_subtitle_without_prompt_sends_space_only(self):
        task = self.make_task()
        task.ocr_boxes = subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_ADVANCE_SPACE)
        self.assertEqual(task.keys, ["space"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.relative_moves, [])

    def test_options_preserve_manual_choice_no_space_no_click(self):
        task = self.make_task({"Use Prompt Shape Heuristic": False})
        task._frame = gold_frame()
        task.feature_boxes = {
            "quest_advance_prompt": box(560, 320, 20, 20, "quest_advance_prompt"),
        }
        task.ocr_boxes = subtitle_boxes() + [box(450, 160, 90, 20, "选择选项一")]
        step = task.quest_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_WAIT_OPTIONS)
        self.assertEqual(task.keys, [])
        self.assertEqual(task.clicks, [])
        self.assertTrue(any("保留手动选择" in line for line in task.logs))

    def test_skip_disabled_ignores_skip_button(self):
        task = self.make_task()
        task.ocr_boxes = skip_boxes() + subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertEqual(step.action.kind, quest_rules.ACTION_ADVANCE_SPACE)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, ["space"])
        task2 = self.make_task()
        task2.ocr_boxes = skip_boxes()
        idle = task2.quest_step(now=1000.0)
        self.assertFalse(idle.performed)
        self.assertEqual(task2.clicks, [])
        self.assertEqual(task2.keys, [])

    def test_skip_enabled_confirm_observation_phase_sequence(self):
        task = self.make_task({"Skip Story": True})
        task.ocr_boxes = skip_boxes()
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_SKIP)
        self.assertEqual(len(task.clicks), 1)
        self.assertAlmostEqual(task.clicks[0][1], 585.0, delta=2.0)
        self.assertTrue(any("确认观察阶段" in line for line in task.logs))

        # 阶段内：即使仍看到跳过按钮/字幕，也只等待，不点跳过、不发空格
        task.ocr_boxes = skip_boxes() + subtitle_boxes()
        waiting = task.quest_step(now=1001.5)
        self.assertFalse(waiting.performed)
        self.assertEqual(waiting.action.kind, quest_rules.ACTION_WAIT_CONFIRM)
        self.assertEqual(len(task.clicks), 1)
        self.assertEqual(task.keys, [])

        # 阶段内短暂确认框出现：只点确认按钮
        task.ocr_boxes = confirm_dialog_boxes()
        confirm = task.quest_step(now=1002.0)
        self.assertTrue(confirm.performed)
        self.assertEqual(confirm.action.kind, quest_rules.ACTION_CONFIRM_SKIP)
        self.assertEqual(len(task.clicks), 2)
        self.assertAlmostEqual(task.clicks[1][1], 420.0, delta=2.0)
        self.assertAlmostEqual(task.clicks[1][2], 252.0, delta=2.0)

        # 未满 4 秒：确认框消失后只剩字幕也不发空格
        task.ocr_boxes = subtitle_boxes()
        hold = task.quest_step(now=1003.9)
        self.assertFalse(hold.performed)
        self.assertEqual(hold.action.kind, quest_rules.ACTION_WAIT_CONFIRM)
        self.assertEqual(task.keys, [])

        # 满 4 秒且无待确认弹窗：阶段结束，恢复正常推进（字幕 → 空格）
        resumed = task.quest_step(now=1004.0)
        self.assertTrue(resumed.performed)
        self.assertEqual(resumed.action.kind, quest_rules.ACTION_ADVANCE_SPACE)
        self.assertEqual(task.keys, ["space"])
        self.assertTrue(any("确认观察阶段结束" in line for line in task.logs))

    def test_confirm_observe_seconds_forced_to_minimum_four(self):
        task = self.make_task({"Skip Story": True, "Confirm Observe Seconds": 1.0})
        task.ocr_boxes = skip_boxes()
        self.assertTrue(task.quest_step(now=1000.0).performed)
        task.ocr_boxes = subtitle_boxes()
        self.assertFalse(task.quest_step(now=1002.0).performed)
        self.assertEqual(task.quest_step(now=1002.0).action.kind, quest_rules.ACTION_WAIT_CONFIRM)
        self.assertFalse(task.quest_step(now=1003.9).performed)
        resumed = task.quest_step(now=1004.0)
        self.assertTrue(resumed.performed)
        self.assertEqual(resumed.action.kind, quest_rules.ACTION_ADVANCE_SPACE)

    def test_risky_confirm_dialog_never_confirmed(self):
        for risk_text in ("跳过将无法获得奖励", "跳过需支付费用", "跳过将消耗道具"):
            with self.subTest(risk=risk_text):
                task = self.make_task({"Skip Story": True})
                task.ocr_boxes = skip_boxes()
                self.assertTrue(task.quest_step(now=1000.0).performed)
                task.ocr_boxes = confirm_dialog_boxes(risk=risk_text)
                blocked = task.quest_step(now=1002.0)
                self.assertFalse(blocked.performed)
                self.assertEqual(blocked.action.kind, quest_rules.ACTION_CONFIRM_BLOCKED_RISK)
                self.assertEqual(len(task.clicks), 1, "风险确认框只能有点跳过那一次点击")
                self.assertEqual(task.keys, [])
                # 4 秒后风险弹窗仍在：正常阶段也不会去点确认或发空格
                after = task.quest_step(now=1005.0)
                self.assertFalse(after.performed)
                self.assertEqual(after.action.kind, quest_rules.ACTION_WAIT_CONFIRM)
                self.assertEqual(len(task.clicks), 1)
                self.assertEqual(task.keys, [])

    def test_summary_page_skip_enabled_clicks_right_skip_button(self):
        task = self.make_task({"Skip Story": True})
        task.ocr_boxes = summary_boxes()
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_SUMMARY_SKIP)
        self.assertEqual(len(task.clicks), 1)
        self.assertAlmostEqual(task.clicks[0][1], 440.0, delta=2.0)
        self.assertAlmostEqual(task.clicks[0][2], 232.0, delta=2.0)
        self.assertNotAlmostEqual(task.clicks[0][1], 220.0, delta=10.0)

    def test_summary_page_skip_disabled_clicks_watch_left_button(self):
        task = self.make_task({"Skip Story": False})
        task.ocr_boxes = summary_boxes()
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_SUMMARY_WATCH)
        self.assertAlmostEqual(task.clicks[0][1], 220.0, delta=2.0)
        self.assertAlmostEqual(task.clicks[0][2], 232.0, delta=2.0)

    def test_summary_risk_and_bad_layout_do_not_click(self):
        task = self.make_task({"Skip Story": True})
        task.ocr_boxes = summary_boxes(risk="跳过将消耗道具")
        step = task.quest_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_SUMMARY_BLOCKED_RISK)
        self.assertEqual(task.clicks, [])
        task2 = self.make_task({"Skip Story": True})
        task2.ocr_boxes = [box(260, 100, 110, 24, "剧情梗概"),
                           box(400, 220, 80, 24, "继续观看"),
                           box(180, 220, 80, 24, "跳过剧情")]
        step2 = task2.quest_step(now=1000.0)
        self.assertFalse(step2.performed)
        self.assertEqual(step2.action.kind, quest_rules.ACTION_WAIT)
        self.assertEqual(task2.clicks, [])

    def test_advance_template_feature_used_when_available(self):
        task = self.make_task({"Use Prompt Shape Heuristic": False,
                               "Advance Prompt Feature": "quest_advance_prompt"})
        task.feature_boxes = {
            "quest_advance_prompt": box(540, 300, 24, 24, "quest_advance_prompt"),
        }
        step = task.quest_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_ADVANCE_CLICK)
        self.assertEqual(len(task.clicks), 1)
        self.assertAlmostEqual(task.clicks[0][1], 552.0, delta=2.0)

    def test_exploration_interface_never_triggers(self):
        task = self.make_task({"Skip Story": True})
        task.exploration = True
        task._frame = gold_frame()
        task.ocr_boxes = skip_boxes() + subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(step.action.kind, quest_rules.ACTION_IDLE)
        self.assertEqual(task.ocr_frames, [])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])

    def test_not_foreground_abandons_cycle_without_input(self):
        task = self.make_task()
        task.foreground = False
        task._frame = gold_frame()
        task.ocr_boxes = subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(task.ocr_frames, [])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        task.foreground = True
        self.assertTrue(task.quest_step(now=1000.0).performed)

    def test_click_cooldown_prevents_repeat_click(self):
        task = self.make_task()
        task._frame = gold_frame()
        task.ocr_boxes = subtitle_boxes()
        self.assertTrue(task.quest_step(now=1000.0).performed)
        throttled = task.quest_step(now=1000.5)
        self.assertFalse(throttled.performed)
        self.assertEqual(throttled.action.kind, quest_rules.ACTION_ADVANCE_CLICK)
        self.assertEqual(len(task.clicks), 1)
        again = task.quest_step(now=1001.0)
        self.assertTrue(again.performed)
        self.assertEqual(len(task.clicks), 2)

    def test_input_guard_rejection_abandons_without_phase_or_cooldown(self):
        task = self.make_task({"Skip Story": True})
        task.ocr_boxes = skip_boxes()
        task.fail_click = True
        failed = task.quest_step(now=1000.0)
        self.assertFalse(failed.performed)
        self.assertFalse(task._quest_state()["confirm_pending"])
        task.fail_click = False
        ok = task.quest_step(now=1000.0)
        self.assertTrue(ok.performed)
        self.assertEqual(ok.action.kind, quest_rules.ACTION_SKIP)
        self.assertTrue(task._quest_state()["confirm_pending"])

    def test_disabled_switches_no_input(self):
        task = self.make_task({"Auto Advance": False, "Skip Story": False})
        task._frame = gold_frame()
        task.ocr_boxes = skip_boxes() + subtitle_boxes()
        step = task.quest_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(task.ocr_frames, [])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])


class QuestTaskMetadataTest(unittest.TestCase):
    def test_task_ui_defaults_and_config_gate(self):
        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.icon = None
            self.group_name = None
            self.group_icon = None
            self.visible = True
            self.trigger_interval = 0
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = QuestFlowTask()
        self.assertEqual(task.name, "自动推进剧情")
        self.assertLessEqual(sum(2 if ord(c) > 127 else 1 for c in task.description), 34)
        self.assertEqual(task.icon, "chat")
        self.assertEqual(task.group_name, "日常")
        # 2026-12-21：任务页可见（常驻触发任务/手动赛前页任务），默认开关仍关闭且未实机验证
        self.assertTrue(task.visible)
        self.assertEqual(task.trigger_interval, 0.4)
        self.assertFalse(task.default_config["_enabled"])
        self.assertFalse(task.default_config["Skip Story"])
        self.assertTrue(task.default_config["Auto Advance"])
        self.assertEqual(task.default_config["Click Cooldown (s)"], 1.0)
        self.assertEqual(task.default_config["Match Threshold"], 0.8)
        self.assertGreaterEqual(task.default_config["Confirm Observe Seconds"], 4.0)
        for key in ("Skip Story", "Auto Advance", "Click Cooldown (s)", "Match Threshold",
                    "Confirm Observe Seconds"):
            self.assertIn(key, task.config_description)
        self.assertEqual(task.evidence.value, "offline")
        self.assertIn("未实机", task.evidence_note)


if __name__ == "__main__":
    unittest.main(verbosity=2)
