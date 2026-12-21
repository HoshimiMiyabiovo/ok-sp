"""自动收集线索（tasks/clues_rules.py + tasks/clues_flow.py）离线测试。

全部离线：流程用合成帧 + 假 OCR（按哨兵颜色识别文本块并输出 ok.Box，裁剪区域坐标同样适用），
不连接真实窗口。没有线索界面实机截图夹具，合成帧通过只验证流程/判定，不代表实机已验证。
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

from tasks import clues_rules
from tasks.clues_flow import CLUES_DEFAULT_CONFIG, CluesFlowMixin, CluesFlowTask
from tasks.game_base import GameTaskBase

# 哨兵颜色（BGR）：故意避开亮暖色（金）掩码，避免假 OCR 标记被启发式当成线索图标
TITLE_COLOR = (255, 0, 0)      # "线索"
HINT_COLOR = (0, 0, 255)       # "寻找线索"
END_COLOR = (0, 255, 0)        # "结束观察"
CONTINUE_COLOR = (255, 0, 255)  # "继续观察"
RISK_COLOR = (128, 0, 128)     # "续订"
GOLD_COLOR = (30, 190, 240)    # 亮暖色块（线索图标启发式正样本）
SENTINELS = (
    (TITLE_COLOR, "线索"),
    (HINT_COLOR, "寻找线索"),
    (END_COLOR, "结束观察"),
    (CONTINUE_COLOR, "继续观察"),
    (RISK_COLOR, "续订"),
)

TITLE_MARKER = (560, 20, 40, 14)
HINT_MARKER = (470, 318, 42, 16)
CONTINUE_MARKER = (458, 318, 54, 16)
END_MARKER = (550, 318, 56, 16)
RISK_MARKER = (412, 318, 38, 16)


def paint(frame, x, y, w, h, color):
    frame[y:y + h, x:x + w] = color


def clue_frame(width=640, height=360, *, title=False, hint=False, end=False,
               continue_=False, risk=False, blobs=()):
    """合成一帧线索界面：哨兵色块代表 OCR 文本，亮金色块代表线索图标。"""

    frame = np.zeros((height, width, 3), dtype=np.uint8)
    if width == 640 and height == 360:
        markers = {
            "title": (TITLE_MARKER, TITLE_COLOR),
            "hint": (HINT_MARKER, HINT_COLOR),
            "end": (END_MARKER, END_COLOR),
            "continue": (CONTINUE_MARKER, CONTINUE_COLOR),
            "risk": (RISK_MARKER, RISK_COLOR),
        }
    else:
        # 16:10 夹具：标题故意放在左上（验证全帧查找兼容），控件仍在右下
        markers = {
            "title": ((100, 24, 44, 16), TITLE_COLOR),
            "hint": ((470, height - 46, 42, 16), HINT_COLOR),
            "end": ((550, height - 42, 56, 16), END_COLOR),
            "continue": ((458, height - 42, 54, 16), CONTINUE_COLOR),
            "risk": ((412, height - 42, 38, 16), RISK_COLOR),
        }
    flags = {"title": title, "hint": hint, "end": end, "continue": continue_, "risk": risk}
    for name, enabled in flags.items():
        if enabled:
            rect, color = markers[name]
            paint(frame, *rect, color)
    for x, y, w, h in blobs:
        paint(frame, x, y, w, h, GOLD_COLOR)
    return frame


class FakeCluesTask(CluesFlowMixin, GameTaskBase):
    """用哨兵色块模拟 OCR 文本、按真实裁剪帧返回框的离线宿主。"""

    def __init__(self, config=None, frame=None):
        self.config = dict(CLUES_DEFAULT_CONFIG)
        self.config.update(config or {})
        self.logs = []
        self.clicks = []
        self.key_events = []
        self.ocr_calls = []
        self.feature_boxes = {}
        self.foreground = True
        self.fail_click = False
        self.fail_key = False
        self._frame = clue_frame() if frame is None else frame

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _is_window_foreground(self):
        return self.foreground

    def click(self, x=-1, y=-1, after_sleep=0, **kwargs):
        if self.fail_click:
            raise TaskDisabledException("输入守卫拒绝（测试）")
        if isinstance(x, Box):
            self.clicks.append((x.name, x.x + x.width / 2.0, x.y + x.height / 2.0))
        else:
            self.clicks.append((str(x), x, y))
        return True

    def send_key_down(self, key, after_sleep=0):
        if self.fail_key:
            raise TaskDisabledException("输入守卫拒绝（测试）")
        self.key_events.append(("down", key))
        return True

    def send_key_up(self, key, after_sleep=0):
        self.key_events.append(("up", key))
        return True

    def _safe_sleep(self, seconds):
        self.key_events.append(("sleep", seconds))

    def find_feature(self, name=None, threshold=0, frame=None, limit=0, **kwargs):
        value = self.feature_boxes.get(name, [])
        if isinstance(value, Box):
            value = [value]
        found = list(value)
        return found[:limit] if limit else found

    def feature_exists(self, name):
        return name in self.feature_boxes

    def ocr(self, frame=None, log=False, **kwargs):
        height, width = frame.shape[:2]
        self.ocr_calls.append(tuple(frame.shape))
        boxes = []
        for color, text in SENTINELS:
            target = np.array(color, dtype=np.int16)
            mask = np.max(np.abs(frame.astype(np.int16) - target), axis=-1) <= 20
            if not mask.any():
                continue
            ys, xs = np.where(mask)
            x1, x2 = int(xs.min()), int(xs.max()) + 1
            y1, y2 = int(ys.min()), int(ys.max()) + 1
            boxes.append(Box(x1, y1, x2 - x1, y2 - y1, 0.99, text))
        return sorted(boxes, key=lambda item: (item.y, item.x))


class CluesRulesTest(unittest.TestCase):
    def test_format_helpers(self):
        self.assertEqual(clues_rules.compact(" 结束 观察 "), "结束观察")
        self.assertEqual(clues_rules.parse_region("0.6,0.76,1,1"), (0.6, 0.76, 1.0, 1.0))
        self.assertIsNone(clues_rules.parse_region("nope"))
        self.assertEqual(clues_rules.split_keywords("", ("完",)), ["完"])
        self.assertEqual(clues_rules.split_keywords("a，b"), ["a", "b"])

    def test_classify_scene_title_hint_end_and_risk(self):
        size = (640, 360)
        title = clues_rules.TextBox(560, 20, 40, 14, "线索")
        continue_box = clues_rules.TextBox(458, 318, 54, 16, "继续观察")
        end_box = clues_rules.TextBox(550, 318, 56, 16, "结束观察")
        hint = clues_rules.TextBox(470, 318, 42, 16, "寻找线索")
        risk = clues_rules.TextBox(412, 318, 38, 16, "续订")
        scene = clues_rules.classify_clue_scene(
            [title], [continue_box, end_box, risk], size)
        self.assertTrue(scene.title_found)
        self.assertTrue(scene.page_confirmed)
        self.assertIsNotNone(scene.end_box)
        self.assertIs(scene.end_box, end_box, "双按钮时取右侧结束观察，不点左侧继续观察")
        self.assertTrue(scene.end_text_verified)
        self.assertTrue(scene.continue_boxes)
        self.assertTrue(scene.risk_boxes)

        hint_only = clues_rules.classify_clue_scene([], [hint], size)
        self.assertFalse(hint_only.title_found)
        self.assertTrue(hint_only.hint_found)
        self.assertTrue(hint_only.page_confirmed)

        continue_only = clues_rules.classify_clue_scene([title], [continue_box], size)
        self.assertIsNone(continue_only.end_box)
        self.assertTrue(continue_only.continue_boxes)

        risky_end = clues_rules.TextBox(550, 318, 90, 16, "结束观察需消耗")
        blocked = clues_rules.classify_clue_scene([title], [risky_end], size)
        self.assertIsNone(blocked.end_box, "按钮文案带风险词不当作结束观察")
        self.assertFalse(blocked.end_text_verified)

        relabelled = clues_rules.classify_clue_scene(
            [clues_rules.TextBox(560, 20, 40, 14, "线索收集")], [], size)
        self.assertTrue(relabelled.title_found)
        not_title = clues_rules.classify_clue_scene(
            [clues_rules.TextBox(560, 20, 60, 14, "线索数量")], [], size)
        self.assertFalse(not_title.title_found)

        outside = clues_rules.TextBox(100, 24, 44, 16, "线索")
        strict = clues_rules.classify_clue_scene([outside], [], (640, 400))
        self.assertFalse(strict.title_found)
        loose = clues_rules.classify_clue_scene(
            [outside], [], (640, 400), restrict_title_region=False)
        self.assertTrue(loose.title_found, "非 16:9 全帧查找兼容")

    def test_decide_priorities_cooldowns_and_stops(self):
        clue = clues_rules.TextBox(200, 150, 22, 22, "clue_icon_heuristic")
        end_box = clues_rules.TextBox(550, 318, 56, 16, "结束观察")
        scene_with_clue = clues_rules.ClueScene(
            title_boxes=(clues_rules.TextBox(560, 20, 40, 14, "线索"),),
            clue_targets=(clue,), end_box=end_box, end_text_verified=True)
        action = clues_rules.decide_clues_action(scene_with_clue, now=1000.0)
        self.assertEqual(action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertIs(action.box, clue)
        cooldown = clues_rules.decide_clues_action(
            scene_with_clue, now=1000.5, last_any_click_at=1000.0, last_clue_click_at=1000.0,
            click_cooldown=1.0, clue_click_interval=1.0)
        self.assertEqual(cooldown.kind, clues_rules.ACTION_WAIT)
        interval = clues_rules.decide_clues_action(
            scene_with_clue, now=1001.0, last_any_click_at=1000.0, last_clue_click_at=1000.0,
            click_cooldown=0.5, clue_click_interval=2.0)
        self.assertEqual(interval.kind, clues_rules.ACTION_WAIT)
        ready = clues_rules.decide_clues_action(
            scene_with_clue, now=1002.0, last_any_click_at=1000.0, last_clue_click_at=1000.0,
            click_cooldown=0.5, clue_click_interval=2.0)
        self.assertEqual(ready.kind, clues_rules.ACTION_CLICK_CLUE)

        scene_end = clues_rules.ClueScene(
            title_boxes=(clues_rules.TextBox(560, 20, 40, 14, "线索"),),
            end_box=end_box, end_text_verified=True)
        end_action = clues_rules.decide_clues_action(
            scene_end, now=1001.0, last_any_click_at=1000.0, last_clue_click_at=1000.0,
            click_cooldown=1.0, clue_click_interval=5.0)
        self.assertEqual(end_action.kind, clues_rules.ACTION_END_OBSERVATION,
                         "结束观察只受全局点击冷却约束，不受线索点击间隔约束")
        retry_wait = clues_rules.decide_clues_action(
            scene_end, now=1004.9, end_clicked_at=1000.0, end_retry_interval=5.0)
        self.assertEqual(retry_wait.kind, clues_rules.ACTION_WAIT)
        retry_ok = clues_rules.decide_clues_action(
            scene_end, now=1005.0, end_clicked_at=1000.0, end_retry_interval=5.0)
        self.assertEqual(retry_ok.kind, clues_rules.ACTION_END_OBSERVATION)
        unverified = clues_rules.ClueScene(
            title_boxes=(clues_rules.TextBox(560, 20, 40, 14, "线索"),),
            end_box=end_box, end_text_verified=False)
        self.assertEqual(
            clues_rules.decide_clues_action(unverified, now=1000.0).kind,
            clues_rules.ACTION_WAIT)

        scene_search = clues_rules.ClueScene(
            title_boxes=(clues_rules.TextBox(560, 20, 40, 14, "线索"),))
        scan = clues_rules.decide_clues_action(scene_search, now=1000.0)
        self.assertEqual(scan.kind, clues_rules.ACTION_SCAN_MOVE)
        wait = clues_rules.decide_clues_action(
            scene_search, now=1000.5, last_any_click_at=1000.0, click_cooldown=1.0)
        self.assertEqual(wait.kind, clues_rules.ACTION_WAIT)
        exhausted = clues_rules.decide_clues_action(
            scene_search, now=1000.0, scan_moves=2, max_scan_moves=2)
        self.assertEqual(exhausted.kind, clues_rules.ACTION_STOP_MAX_SCAN)
        still_end = clues_rules.decide_clues_action(
            scene_end, now=1000.0, scan_moves=2, max_scan_moves=2)
        self.assertEqual(still_end.kind, clues_rules.ACTION_END_OBSERVATION,
                         "达到最大搜索次数时已出现结束观察仍优先结束")
        timeout = clues_rules.decide_clues_action(
            scene_with_clue, now=1005.0, session_started_at=1000.0, session_timeout=5.0)
        self.assertEqual(timeout.kind, clues_rules.ACTION_STOP_TIMEOUT)
        idle = clues_rules.decide_clues_action(clues_rules.ClueScene(), now=1000.0)
        self.assertEqual(idle.kind, clues_rules.ACTION_IDLE)
        self.assertFalse(idle.is_input)

    def test_merge_clue_targets_dedupes_same_position(self):
        template = [Box(200, 150, 22, 22, 0.95, "clue_core")]
        heuristic = [clues_rules.TextBox(202, 151, 22, 22, "clue_icon_heuristic", 0.8),
                     clues_rules.TextBox(320, 180, 22, 22, "clue_icon_heuristic", 0.8)]
        merged = clues_rules.merge_clue_targets(template, heuristic, (640, 360))
        self.assertEqual(len(merged), 2, "同一位置被模板和启发式命中只收集一次")
        self.assertEqual(merged[0].name, "clue_core", "模板命中优先保留")
        self.assertAlmostEqual(merged[0].cx, 211.0, delta=1.0)
        limited = clues_rules.merge_clue_targets(template, heuristic, (640, 360), max_targets=1)
        self.assertEqual(len(limited), 1)

    def test_color_heuristic_targets_and_exclusions(self):
        frame = clue_frame(blobs=[(200, 150, 22, 22), (320, 180, 22, 22)])
        targets = clues_rules.find_clue_color_targets(
            frame, ignore_regions=(clues_rules.DEFAULT_TITLE_REGION, clues_rules.DEFAULT_CONTROL_REGION))
        self.assertEqual(len(targets), 2)
        self.assertAlmostEqual(targets[0].cx, 211.0, delta=1.0)
        self.assertAlmostEqual(targets[1].cx, 331.0, delta=1.0)

        self.assertEqual(clues_rules.find_clue_color_targets(np.zeros((360, 640, 3), dtype=np.uint8)), [])
        ignored = clue_frame(blobs=[(560, 318, 22, 22)])
        self.assertEqual(clues_rules.find_clue_color_targets(
            ignored, ignore_regions=(clues_rules.DEFAULT_TITLE_REGION,
                                     clues_rules.DEFAULT_CONTROL_REGION)), [],
            "标题/控件区域内的金色块不当线索图标")
        oversized = clue_frame(blobs=[(150, 100, 100, 60)])
        self.assertEqual(clues_rules.find_clue_color_targets(oversized), [])
        border = clue_frame(blobs=[(0, 150, 22, 22)])
        self.assertEqual(clues_rules.find_clue_color_targets(border), [])
        white = np.full((360, 640, 3), 230, dtype=np.uint8)
        self.assertEqual(clues_rules.find_clue_color_targets(white), [])


class CluesFlowTest(unittest.TestCase):
    def test_16_9_scans_only_title_and_control_regions_then_clicks_clue(self):
        frame = clue_frame(title=True, blobs=[(200, 150, 22, 22)])
        task = FakeCluesTask(frame=frame)
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertEqual(task.ocr_calls, [(116, 358, 3), (172, 512, 3)],
                         "16:9 只 OCR 右上角标题与右下角控件两个放大裁剪区")
        self.assertEqual(len(task.clicks), 1)
        self.assertAlmostEqual(task.clicks[0][1], 211.0, delta=3.0)
        self.assertAlmostEqual(task.clicks[0][2], 161.0, delta=3.0)
        self.assertTrue(any("标题=True" in line for line in task.logs))

    def test_16_9_end_button_box_mapped_back_to_full_frame(self):
        task = FakeCluesTask(frame=clue_frame(title=True, continue_=True, end=True))
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_END_OBSERVATION)
        self.assertEqual(len(task.clicks), 1)
        self.assertAlmostEqual(task.clicks[0][1], 578.0, delta=3.0)
        self.assertAlmostEqual(task.clicks[0][2], 326.0, delta=3.0)
        self.assertEqual(task.clicks[0][0], "结束观察")
        self.assertTrue(any("已核对按钮文字「结束观察」" in line for line in task.logs))

    def test_title_missing_falls_back_to_hint(self):
        frame = clue_frame(hint=True, blobs=[(200, 150, 22, 22)])
        task = FakeCluesTask(frame=frame)
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertTrue(any("提示=True" in line for line in task.logs))

    def test_16_10_uses_full_frame_ocr_and_finds_title_anywhere(self):
        frame = clue_frame(640, 400, title=True, blobs=[(200, 180, 22, 22)])
        task = FakeCluesTask(frame=frame)
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertEqual(task.ocr_calls, [(400, 640, 3)], "非 16:9 走全帧 OCR 兼容")
        self.assertTrue(any("标题=True" in line for line in task.logs))
        self.assertAlmostEqual(task.clicks[0][1], 211.0, delta=3.0)
        self.assertAlmostEqual(task.clicks[0][2], 191.0, delta=3.0)

    def test_no_clues_moves_camera_with_hold_s_then_settle(self):
        task = FakeCluesTask(frame=clue_frame(title=True))
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_SCAN_MOVE)
        self.assertEqual(task.key_events, [
            ("down", "s"), ("sleep", 0.8), ("up", "s"), ("sleep", 0.2)])
        self.assertEqual(task.clicks, [])
        task._frame = clue_frame(title=True, blobs=[(200, 150, 22, 22)])
        found = task.clues_step(now=1001.5)
        self.assertTrue(found.performed)
        self.assertEqual(found.action.kind, clues_rules.ACTION_CLICK_CLUE)

    def test_end_button_priority_over_scan_and_continue_not_clicked(self):
        end_task = FakeCluesTask(frame=clue_frame(title=True, end=True))
        end_step = end_task.clues_step(now=1000.0)
        self.assertEqual(end_step.action.kind, clues_rules.ACTION_END_OBSERVATION)
        self.assertTrue(all(event[0] != "down" for event in end_task.key_events),
                        "已出现结束观察时不得按 S")
        cont_task = FakeCluesTask(frame=clue_frame(title=True, continue_=True))
        cont_step = cont_task.clues_step(now=1000.0)
        self.assertEqual(cont_step.action.kind, clues_rules.ACTION_SCAN_MOVE,
                         "只有继续观察、没有结束观察时不点继续观察")
        self.assertEqual(cont_task.clicks, [])

    def test_golden_button_without_end_text_not_clicked(self):
        # 月卡金色「续订」类按钮：外形亮金 + 位于右下区域，但 OCR 没有「结束观察」文字
        frame = clue_frame(title=True, blobs=[(500, 300, 70, 30)])
        task = FakeCluesTask(frame=frame)
        step = task.clues_step(now=1000.0)
        self.assertEqual(step.action.kind, clues_rules.ACTION_SCAN_MOVE)
        self.assertNotEqual(step.action.kind, clues_rules.ACTION_END_OBSERVATION)
        self.assertEqual(task.clicks, [], "金色按钮没有「结束观察」文字就不能点")
        unknown = FakeCluesTask(frame=clue_frame(blobs=[(500, 300, 70, 30)]))
        idle = unknown.clues_step(now=1000.0)
        self.assertFalse(idle.performed)
        self.assertEqual(idle.action.kind, clues_rules.ACTION_IDLE)
        self.assertEqual(unknown.clicks, [])
        self.assertEqual(unknown.key_events, [])

    def test_clue_click_interval_retries_until_icon_disappears(self):
        task = FakeCluesTask(frame=clue_frame(title=True, blobs=[(200, 150, 22, 22)]))
        self.assertTrue(task.clues_step(now=1000.0).performed)
        waiting = task.clues_step(now=1000.5)
        self.assertFalse(waiting.performed)
        self.assertEqual(waiting.action.kind, clues_rules.ACTION_WAIT)
        self.assertEqual(len(task.clicks), 1)
        retried = task.clues_step(now=1001.0)
        self.assertTrue(retried.performed)
        self.assertEqual(retried.action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertEqual(len(task.clicks), 2)

    def test_end_click_uses_global_cooldown_not_clue_interval(self):
        config = {"Clue Click Interval (s)": 5.0, "Click Cooldown (s)": 1.0}
        task = FakeCluesTask(config, frame=clue_frame(title=True, blobs=[(200, 150, 22, 22)]))
        self.assertTrue(task.clues_step(now=1000.0).performed)
        task._frame = clue_frame(title=True, end=True)
        self.assertFalse(task.clues_step(now=1000.5).performed)
        end_step = task.clues_step(now=1001.0)
        self.assertTrue(end_step.performed)
        self.assertEqual(end_step.action.kind, clues_rules.ACTION_END_OBSERVATION)

    def test_end_retry_waits_five_seconds_after_click(self):
        task = FakeCluesTask(frame=clue_frame(title=True, end=True))
        self.assertTrue(task.clues_step(now=1000.0).performed)
        waiting = task.clues_step(now=1004.0)
        self.assertFalse(waiting.performed)
        self.assertEqual(waiting.action.kind, clues_rules.ACTION_WAIT)
        self.assertEqual(len(task.clicks), 1)
        retried = task.clues_step(now=1005.0)
        self.assertTrue(retried.performed)
        self.assertEqual(len(task.clicks), 2)

    def test_scan_limit_and_session_timeout_stop_inputs(self):
        scan_task = FakeCluesTask({"Max Scan Moves": 2, "Session Timeout (s)": 1000},
                                  frame=clue_frame(title=True))
        self.assertTrue(scan_task.clues_step(now=1000.0).performed)
        self.assertTrue(scan_task.clues_step(now=1001.0).performed)
        stopped = scan_task.clues_step(now=1002.0)
        self.assertFalse(stopped.performed)
        self.assertEqual(stopped.action.kind, clues_rules.ACTION_STOP_MAX_SCAN)
        self.assertEqual(len([e for e in scan_task.key_events if e[0] == "down"]), 2)
        # 达到搜索上限后若出现线索仍可点击收集
        scan_task._frame = clue_frame(title=True, blobs=[(200, 150, 22, 22)])
        self.assertTrue(scan_task.clues_step(now=1003.0).performed)

        timeout_task = FakeCluesTask({"Session Timeout (s)": 5},
                                     frame=clue_frame(title=True, blobs=[(200, 150, 22, 22)]))
        self.assertTrue(timeout_task.clues_step(now=1000.0).performed)
        timed_out = timeout_task.clues_step(now=1005.0)
        self.assertFalse(timed_out.performed)
        self.assertEqual(timed_out.action.kind, clues_rules.ACTION_STOP_TIMEOUT)
        self.assertEqual(len(timeout_task.clicks), 1)
        # 离开线索界面后重置会话：再次进入可重新开始
        timeout_task._frame = clue_frame()
        self.assertFalse(timeout_task.clues_step(now=1006.0).performed)
        timeout_task._frame = clue_frame(title=True, blobs=[(200, 150, 22, 22)])
        restarted = timeout_task.clues_step(now=1007.0)
        self.assertTrue(restarted.performed)
        self.assertEqual(len(timeout_task.clicks), 2)
        self.assertTrue(any("重置会话" in line for line in timeout_task.logs))

    def test_unknown_page_and_focus_loss_stop_input(self):
        unknown = FakeCluesTask(frame=clue_frame(blobs=[(200, 150, 22, 22)]))
        idle = unknown.clues_step(now=1000.0)
        self.assertFalse(idle.performed)
        self.assertEqual(idle.action.kind, clues_rules.ACTION_IDLE)
        self.assertEqual(unknown.clicks, [])
        self.assertEqual(unknown.key_events, [])

        lost = FakeCluesTask(frame=clue_frame(title=True, end=True, blobs=[(200, 150, 22, 22)]))
        lost.foreground = False
        step = lost.clues_step(now=1000.0)
        self.assertFalse(step.performed)
        self.assertEqual(lost.ocr_calls, [])
        self.assertEqual(lost.clicks, [])
        self.assertEqual(lost.key_events, [])

    def test_template_and_heuristic_merge_then_click_two_locations(self):
        config = {"Clue Icon Features": "clue_core", "Use Clue Color Heuristic": True}
        task = FakeCluesTask(config, frame=clue_frame(
            title=True, blobs=[(242, 150, 20, 20), (320, 180, 22, 22)]))
        task.feature_boxes = {"clue_core": [Box(240, 150, 20, 20, 0.95, "clue_core")]}
        first = task.clues_step(now=1000.0)
        self.assertTrue(first.performed)
        self.assertEqual(len(task.clicks), 1)
        self.assertEqual(task.clicks[0][0], "clue_core")
        self.assertAlmostEqual(task.clicks[0][1], 250.0, delta=1.0)
        self.assertAlmostEqual(task.clicks[0][2], 160.0, delta=1.0)
        # 模拟第一处线索点击后消失（模板不再命中），还剩第二处线索
        task._frame = clue_frame(title=True, blobs=[(320, 180, 22, 22)])
        task.feature_boxes = {}
        second = task.clues_step(now=1001.0)
        self.assertTrue(second.performed)
        self.assertEqual(len(task.clicks), 2)
        self.assertEqual(task.clicks[1][0], "clue_icon_heuristic")
        self.assertAlmostEqual(task.clicks[1][1], 331.0, delta=3.0)
        self.assertAlmostEqual(task.clicks[1][2], 191.0, delta=3.0)

    def test_round_robin_skips_stuck_icon_and_retries_later(self):
        frame = clue_frame(title=True, blobs=[(200, 150, 22, 22), (320, 180, 22, 22)])
        task = FakeCluesTask(frame=frame)
        self.assertTrue(task.clues_step(now=1000.0).performed)
        first_center = task.clicks[0][1:]
        # 第一处图标点击后仍在：下一个可点时刻优先处理第二处，而不是一直点第一处
        self.assertTrue(task.clues_step(now=1001.0).performed)
        self.assertEqual(len(task.clicks), 2)
        self.assertGreater(abs(task.clicks[1][1] - first_center[0]), 50.0)
        # 只剩一处（或轮转回来）时再重试第一处
        task._frame = clue_frame(title=True, blobs=[(200, 150, 22, 22)])
        self.assertTrue(task.clues_step(now=1002.0).performed)
        self.assertAlmostEqual(task.clicks[2][1], first_center[0], delta=3.0)
        self.assertAlmostEqual(task.clicks[2][2], first_center[1], delta=3.0)

    def test_missing_templates_fall_back_to_heuristic_without_error(self):
        task = FakeCluesTask(frame=clue_frame(title=True, blobs=[(200, 150, 22, 22)]))
        step = task.clues_step(now=1000.0)
        self.assertTrue(step.performed)
        self.assertEqual(step.action.kind, clues_rules.ACTION_CLICK_CLUE)
        self.assertFalse(any("模板匹配" in line for line in task.logs),
                         "模板特征不存在应静默跳过（不刷错误日志）")

    def test_guard_rejection_abandons_without_consuming_cooldown(self):
        task = FakeCluesTask(frame=clue_frame(title=True, blobs=[(200, 150, 22, 22)]))
        task.fail_click = True
        failed = task.clues_step(now=1000.0)
        self.assertFalse(failed.performed)
        self.assertEqual(task.clicks, [])
        task.fail_click = False
        ok = task.clues_step(now=1000.0)
        self.assertTrue(ok.performed)
        self.assertEqual(len(task.clicks), 1)
        scan = FakeCluesTask(frame=clue_frame(title=True))
        scan.fail_key = True
        scan_failed = scan.clues_step(now=1000.0)
        self.assertFalse(scan_failed.performed)
        self.assertEqual(scan.key_events, [])
        self.assertEqual(scan._clues_state()["scan_moves"], 0)


class CluesTaskMetadataTest(unittest.TestCase):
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
            task = CluesFlowTask()
        self.assertEqual(task.name, "自动收集线索")
        self.assertLessEqual(sum(2 if ord(c) > 127 else 1 for c in task.description), 34)
        self.assertEqual(task.icon, "search")
        self.assertEqual(task.group_name, "日常")
        # 2026-12-21：任务页可见（常驻触发任务/手动赛前页任务），默认开关仍关闭且未实机验证
        self.assertTrue(task.visible)
        self.assertEqual(task.trigger_interval, 0.5)
        self.assertFalse(task.default_config["_enabled"])
        self.assertTrue(task.default_config["Use Clue Color Heuristic"],
                        "默认启用启发式兜底")
        self.assertEqual(task.default_config["Clue Click Interval (s)"], 1.0)
        self.assertEqual(task.default_config["Click Cooldown (s)"], 1.0)
        self.assertEqual(task.default_config["Scan Key"], "s")
        self.assertEqual(task.default_config["Scan Hold Seconds"], 0.8)
        for key in ("Clue Icon Features", "Clue Click Interval (s)", "Click Cooldown (s)",
                    "Session Timeout (s)", "End Retry Wait (s)", "Title Region",
                    "Control Region", "End Texts"):
            self.assertIn(key, task.config_description)
        self.assertEqual(task.evidence.value, "offline")
        self.assertIn("未实机", task.evidence_note)


if __name__ == "__main__":
    unittest.main(verbosity=2)
