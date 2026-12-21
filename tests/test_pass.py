"""侦探行令收取（DetectivePassDailyTask / DetectivePassFlowMixin）的离线测试。

不连真实窗口：像素判定用脱敏夹具 ok_templates/pass_tabs_chron.png / pass_tabs_track.png
（2026-12-19 使用者 1919x1079 实机截图的顶部页签条裁剪，只含标题与页签图标），
流程用 mock 替换 OCR/点击/取帧。

夹具与整帧的换算（夹具是 (660, 20) 起点的 450x90 裁剪）：
    页签中心 x = 比例 * 1919 - 660；页签中心 y = 0.0589 * 1079 - 20 ≈ 43
    金环取样半宽 = 0.020 * 1919 ≈ 38
实测：选中页签 0.2296 / 0.2194，未选中 0.0145 / 0.0000。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import pass_rules
from tasks.framework.journal import PendingOperationError
from tasks.detective_pass import (
    CHRON_TAB_TEXTS, PASS_CLAIM_TEXT, PASS_ENTRY_TEXT, PASS_NOTICE_TEXTS, PASS_PAGE_MARKERS,
    PASS_PAGE_ANCHOR_TEXT, PASS_REWARD_CLOSE_HINT,
    PASS_REWARD_TEXT, PASS_TAB_BOX_SIZE, DetectivePassDailyTask, DetectivePassFlowMixin,
)

FIXTURE_CHRON = os.path.join(ROOT, "ok_templates", "pass_tabs_chron.png")
FIXTURE_TRACK = os.path.join(ROOT, "ok_templates", "pass_tabs_track.png")
FIXTURE_OFFSET_X = 660
FIXTURE_OFFSET_Y = 20
FULL_WIDTH, FULL_HEIGHT = 1919, 1079
SAMPLE_HALF = 38


def fixture_center(tab):
    """夹具里某个页签的像素中心。"""

    ratio_x, ratio_y = pass_rules.TAB_RATIO[tab]
    return (int(ratio_x * FULL_WIDTH) - FIXTURE_OFFSET_X,
            int(ratio_y * FULL_HEIGHT) - FIXTURE_OFFSET_Y)


def fixture_frame(path):
    frame = cv2.imread(path, cv2.IMREAD_COLOR)  # BGR，与游戏帧同序
    if frame is None:
        raise RuntimeError(f"夹具缺失: {path}")
    return frame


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


class FakePass(DetectivePassDailyTask):
    """绕过 BaseTask.__init__（会拉起运行时），只保留被测方法要用的字段。"""

    def __init__(self, config=None, frame=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._frame = frame
        self._claim_journal_override = FakeJournal()

    @property
    def frame(self):
        # BaseTask.frame 是只读 property（读 executor.frame），单测里换成可控帧
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class PassRulesTest(unittest.TestCase):
    """金环判定：用两张实机夹具验证选中页签唯一可辨。"""

    def scores(self, path):
        frame = fixture_frame(path)
        return {
            tab: pass_rules.gold_ratio(frame, fixture_center(tab), SAMPLE_HALF,
                                      blue_index=pass_rules.BGR_BLUE_INDEX)
            for tab in (pass_rules.TRACK, pass_rules.CHRON, pass_rules.BOOK)
        }

    def test_chron_fixture_selects_chron_tab(self):
        scores = self.scores(FIXTURE_CHRON)
        self.assertGreater(scores[pass_rules.CHRON], 0.2)
        self.assertLess(scores[pass_rules.TRACK], 0.05)
        self.assertLess(scores[pass_rules.BOOK], 0.01)
        self.assertEqual(pass_rules.active_tab(scores), pass_rules.CHRON)

    def test_track_fixture_selects_track_tab(self):
        scores = self.scores(FIXTURE_TRACK)
        self.assertGreater(scores[pass_rules.TRACK], 0.2)
        self.assertLess(scores[pass_rules.CHRON], 0.01)
        self.assertEqual(pass_rules.active_tab(scores), pass_rules.TRACK)

    def test_rgb_channel_order_gives_same_result(self):
        bgr = fixture_frame(FIXTURE_CHRON)
        rgb = bgr[:, :, ::-1]
        bgr_score = pass_rules.gold_ratio(bgr, fixture_center(pass_rules.CHRON), SAMPLE_HALF,
                                          blue_index=pass_rules.BGR_BLUE_INDEX)
        rgb_score = pass_rules.gold_ratio(rgb, fixture_center(pass_rules.CHRON), SAMPLE_HALF,
                                          blue_index=pass_rules.RGB_BLUE_INDEX)
        self.assertAlmostEqual(bgr_score, rgb_score, places=6)

    def test_missing_frame_yields_no_scores(self):
        self.assertEqual(pass_rules.tab_gold_scores(None), {})
        self.assertEqual(pass_rules.active_tab({}), "")

    def test_tab_gold_scores_maps_all_tabs(self):
        frame = fixture_frame(FIXTURE_CHRON)
        half_ratio = SAMPLE_HALF / frame.shape[1]
        tab_ratio = {
            tab: ((ratio_x * FULL_WIDTH - FIXTURE_OFFSET_X) / frame.shape[1],
                  (ratio_y * FULL_HEIGHT - FIXTURE_OFFSET_Y) / frame.shape[0])
            for tab, (ratio_x, ratio_y) in pass_rules.TAB_RATIO.items()
        }
        scores = pass_rules.tab_gold_scores(frame, half_ratio=half_ratio, tab_ratio=tab_ratio)
        self.assertEqual(set(scores), set(pass_rules.TAB_RATIO))
        self.assertEqual(pass_rules.active_tab(scores), pass_rules.CHRON)

    def test_active_tab_needs_single_clear_winner(self):
        # 两个都高分 → 未知，不猜
        self.assertEqual(pass_rules.active_tab({"chron": 0.22, "track": 0.21}), "")
        # 两个都低分 → 未知
        self.assertEqual(pass_rules.active_tab({"chron": 0.02, "track": 0.01}), "")
        # 唯一高分但领先不足 → 未知
        self.assertEqual(pass_rules.active_tab({"chron": 0.09, "track": 0.06}), "")
        # 唯一高分且领先足够 → 命中
        self.assertEqual(pass_rules.active_tab({"chron": 0.22, "track": 0.01}), pass_rules.CHRON)

    def test_tab_centers_are_pixel_positions(self):
        centers = pass_rules.tab_centers(FULL_WIDTH, FULL_HEIGHT)
        self.assertEqual(centers[pass_rules.CHRON], (888, 63))
        self.assertEqual(centers[pass_rules.TRACK], (798, 63))
        self.assertEqual(centers[pass_rules.BOOK], (982, 63))


class RegistrationTest(unittest.TestCase):
    def test_registered_in_config_onetime_tasks(self):
        source = open(os.path.join(ROOT, "config.py"), encoding="utf-8").read()
        self.assertIn('"tasks.detective_pass", "DetectivePassDailyTask"', source)

    def test_class_name_differs_from_planned_skeleton(self):
        # 框架按类名落 configs/<类名>.json；同名会让未取证骨架和实机流程共用配置
        from tasks.flow_modules_extra import DetectivePassTask
        self.assertIsNot(DetectivePassTask, DetectivePassDailyTask)

    def test_defaults_cover_page_texts_and_tab_ratios(self):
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
            task = DetectivePassDailyTask()
        for key in ("Pass Entry Text", "Pass Claim Text", "Pass Chron Tab X", "Pass Chron Tab Y",
                    "Pass Track Tab X", "Pass Track Tab Y", "Pass Tab Gold Threshold",
                    "Claim Wait Seconds", "Require Claim Confirmation", "Main World Features",
                    "UI Timeout"):
            self.assertIn(key, task.default_config, key)
        self.assertEqual(task.default_config["Pass Entry Text"], PASS_ENTRY_TEXT)
        self.assertEqual(task.default_config["Pass Claim Text"], PASS_CLAIM_TEXT)
        self.assertEqual(task.default_config["Pass Chron Tab X"],
                         pass_rules.TAB_RATIO[pass_rules.CHRON][0])
        self.assertEqual(task.default_config["Pass Track Tab X"],
                         pass_rules.TAB_RATIO[pass_rules.TRACK][0])
        self.assertEqual(task.name, "侦探行令收取")
        self.assertIn("Require Claim Confirmation", task.config_description)


class FlowOrderTest(unittest.TestCase):
    def test_claims_chron_before_track_then_leaves(self):
        task = FakePass()
        order = []
        with mock.patch.object(task, "_open_pass_page",
                               side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_claim_pass_page",
                                  side_effect=lambda tab: order.append(tab) or True), \
                mock.patch.object(task, "_leave_pass_page_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            chron, track = task._claim_detective_pass()
        self.assertEqual(order, ["open", pass_rules.CHRON, pass_rules.TRACK, "leave"])
        self.assertEqual((chron, track), (True, True))

    def test_run_requires_admin(self):
        task = FakePass()
        with mock.patch("tasks.detective_pass.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException):
                task.run()

    def test_run_order_and_logs(self):
        task = FakePass()
        order = []
        with mock.patch("tasks.detective_pass.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear",
                                  side_effect=lambda: order.append("journal")), \
                mock.patch.object(task, "_attach_game", side_effect=lambda: order.append("attach")), \
                mock.patch.object(task, "_ensure_main_world",
                                  side_effect=lambda *a, **k: order.append("main_world")), \
                mock.patch.object(task, "_claim_detective_pass",
                                  side_effect=lambda: order.append("pass") or (True, False)):
            task.run()
        self.assertEqual(order, ["journal", "attach", "main_world", "pass"])
        self.assertTrue(task.has_log("无可收取项"))


class EscMenuTest(unittest.TestCase):
    def test_open_esc_menu_retries_once(self):
        task = FakePass()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "_wait_pass_esc_menu", side_effect=[False, True]):
            task._open_pass_esc_menu()
        self.assertEqual(send_key.call_count, 2)
        self.assertEqual(send_key.call_args[0][0], "esc")

    def test_open_esc_menu_fails_with_evidence(self):
        task = FakePass()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key"), \
                mock.patch.object(task, "_wait_pass_esc_menu", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_pass_esc_menu()
        self.assertIn("ESC 菜单", str(ctx.exception))
        shot.assert_called_once_with("pass_esc_menu_failed")

    def test_is_esc_menu_needs_both_markers(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes",
                               side_effect=lambda text: [make_box(text)]):
            self.assertTrue(task._is_pass_esc_menu())
        with mock.patch.object(task, "_find_boxes",
                               side_effect=lambda text: [make_box(text)] if text == "城中大事" else []):
            self.assertFalse(task._is_pass_esc_menu())


class OpenPassPageTest(unittest.TestCase):
    def test_clicks_entry_and_enters_page(self):
        task = FakePass()
        entry = make_box(PASS_ENTRY_TEXT, 1500, 700)
        with mock.patch.object(task, "_open_pass_esc_menu"), \
                mock.patch.object(task, "_wait_text_box", return_value=entry), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_pass_page", return_value=True):
            task._open_pass_page()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], entry)
        self.assertTrue(task.has_log("已进入侦探行令页"))

    def test_missing_entry_fails_with_evidence(self):
        task = FakePass()
        with mock.patch.object(task, "_open_pass_esc_menu"), \
                mock.patch.object(task, "_wait_text_box", return_value=None), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_pass_page()
        self.assertIn(PASS_ENTRY_TEXT, str(ctx.exception))
        click.assert_not_called()
        shot.assert_called_once_with("pass_entry_missing")

    def test_page_not_opened_fails_with_evidence(self):
        task = FakePass()
        with mock.patch.object(task, "_open_pass_esc_menu"), \
                mock.patch.object(task, "_wait_text_box", return_value=make_box(PASS_ENTRY_TEXT)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_pass_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._open_pass_page()
        self.assertIn(PASS_PAGE_MARKERS[1], str(ctx.exception))
        shot.assert_called_once_with("pass_page_failed")

    def test_is_pass_page_title_plus_claim_button_or_anchor(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes", side_effect=lambda text: [make_box(text)]):
            self.assertTrue(task._is_pass_page())
        # 2026-12-19 实机：收取后「一键收取」消失，但页面仍在（标题 + 常驻锚点）
        with mock.patch.object(
                task, "_find_boxes",
                side_effect=lambda text: [] if text == PASS_CLAIM_TEXT else [make_box(text)]), \
                mock.patch.object(task, "_find_boxes_containing",
                                  create=True, return_value=[make_box("解锁「真理的信标」")]):
            self.assertTrue(task._is_pass_page())
        # 只有标题（既无一键收取也无常驻锚点）不算在侦探行令页
        with mock.patch.object(
                task, "_find_boxes",
                side_effect=lambda text: [] if text == PASS_CLAIM_TEXT else [make_box(text)]), \
                mock.patch.object(task, "_find_boxes_containing", create=True, return_value=[]):
            self.assertFalse(task._is_pass_page())
        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_find_boxes_containing", create=True,
                                  return_value=[make_box("解锁「真理的信标」")]):
            self.assertFalse(task._is_pass_page())


class SelectTabTest(unittest.TestCase):
    def test_skips_click_when_already_active(self):
        task = FakePass()
        with mock.patch.object(task, "_wait_pass_tab", return_value=True), \
                mock.patch.object(task, "click") as click:
            task._select_pass_tab(pass_rules.CHRON)
        click.assert_not_called()
        self.assertTrue(task.has_log("已停在「纪事」页"))

    def test_clicks_tab_until_ring_matches(self):
        task = FakePass()
        with mock.patch.object(task, "_wait_pass_tab", side_effect=[False, True]), \
                mock.patch.object(task, "_pass_tab_box", return_value="tab-box"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_verify_pass_tab_texts") as verify:
            task._select_pass_tab(pass_rules.CHRON)
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], "tab-box")
        verify.assert_called_once_with(pass_rules.CHRON)
        self.assertTrue(task.has_log("已切到「纪事」页"))

    def test_fails_after_bounded_attempts(self):
        task = FakePass()
        with mock.patch.object(task, "_wait_pass_tab", return_value=False), \
                mock.patch.object(task, "_pass_tab_box", return_value="tab-box"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._select_pass_tab(pass_rules.TRACK)
        self.assertIn("行录", str(ctx.exception))
        self.assertEqual(click.call_count, 3)
        shot.assert_called_once_with("pass_tab_failed")

    def test_tab_box_uses_measured_ratio(self):
        task = FakePass()
        with mock.patch.object(task, "box_of_screen", return_value="box") as box_of_screen:
            self.assertEqual(task._pass_tab_box(pass_rules.CHRON), "box")
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2,
                              pass_rules.TAB_RATIO[pass_rules.CHRON][0], places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2,
                              pass_rules.TAB_RATIO[pass_rules.CHRON][1], places=4)
        self.assertEqual((kwargs["width"], kwargs["height"]), PASS_TAB_BOX_SIZE)

    def test_config_overrides_tab_ratio(self):
        task = FakePass({"Pass Chron Tab X": 0.5, "Pass Chron Tab Y": 0.1})
        with mock.patch.object(task, "box_of_screen", return_value="box") as box_of_screen:
            task._pass_tab_box(pass_rules.CHRON)
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, 0.5, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, 0.1, places=4)

    def test_active_tab_reads_frame(self):
        task = FakePass(frame=fixture_frame(FIXTURE_TRACK))
        half_ratio = SAMPLE_HALF / task.frame.shape[1]
        tab_ratio = {
            tab: ((rx * FULL_WIDTH - FIXTURE_OFFSET_X) / task.frame.shape[1],
                  (ry * FULL_HEIGHT - FIXTURE_OFFSET_Y) / task.frame.shape[0])
            for tab, (rx, ry) in pass_rules.TAB_RATIO.items()
        }
        with mock.patch.object(task, "_pass_tab_ratio", return_value=tab_ratio), \
                mock.patch.object(pass_rules, "TAB_SAMPLE_HALF_RATIO", half_ratio):
            self.assertEqual(task._active_pass_tab(), pass_rules.TRACK)

    def test_active_tab_without_frame_is_unknown(self):
        task = FakePass(frame=None)
        self.assertEqual(task._active_pass_tab(), "")

    def test_chron_tab_requires_chron_subtabs(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._verify_pass_tab_texts(pass_rules.CHRON)
        self.assertIn(CHRON_TAB_TEXTS[0], str(ctx.exception))
        shot.assert_called_once_with("pass_chron_tab_text_missing")

    def test_track_tab_rejects_chron_subtabs(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes",
                               side_effect=lambda text: [make_box(text)] if text == "当日记事" else []), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._verify_pass_tab_texts(pass_rules.TRACK)
        self.assertIn("自相矛盾", str(ctx.exception))
        shot.assert_called_once_with("pass_tab_conflict")

    def test_track_tab_accepts_clean_page(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes", return_value=[]):
            task._verify_pass_tab_texts(pass_rules.TRACK)
        self.assertTrue(task.has_log("页签状态自洽"))


class ClaimAllTest(unittest.TestCase):
    def setUp(self):
        self.button = make_box(PASS_CLAIM_TEXT, 1400, 990, 120, 40)

    def test_no_button_skips_without_journal(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "click") as click:
            self.assertFalse(task._claim_pass_all(pass_rules.CHRON))
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(task.has_log("没有可收取项"))

    def test_not_on_page_fails_before_clicking(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=False), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._claim_pass_all(pass_rules.CHRON)
        click.assert_not_called()
        shot.assert_called_once_with("pass_claim_not_page")

    def test_click_writes_journal_and_confirms_on_notice(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_pass_claim_result", return_value="notice"), \
                mock.patch.object(task, "_wait_pass_page", return_value=True):
            self.assertTrue(task._claim_pass_all(pass_rules.CHRON))
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], self.button)
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "detective_pass", "claim_all_chron"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)

    def test_reward_overlay_is_closed(self):
        task = FakePass()
        hint = make_box(PASS_REWARD_CLOSE_HINT, 868, 977, 182, 28)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_pass_claim_result", return_value="reward"), \
                mock.patch.object(task, "_wait_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[hint]):
            task._claim_pass_all(pass_rules.TRACK)
        self.assertEqual(click.call_count, 2)  # 一键收取 + 点提示关浮层
        self.assertIs(click.call_args_list[1][0][0], hint)

    def test_lenient_default_confirms_when_page_stable(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_pass_claim_result", return_value=None), \
                mock.patch.object(task, "_wait_pass_page", return_value=True), \
                mock.patch.object(task, "screenshot") as shot:
            self.assertTrue(task._claim_pass_all(pass_rules.CHRON))
        shot.assert_not_called()
        self.assertTrue(task.has_log("没有识别到确认框/结果提示"))
        self.assertIsNone(task._claim_journal_override.pending)

    def test_strict_mode_fails_without_receipt(self):
        task = FakePass({"Require Claim Confirmation": True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_pass_claim_result", return_value=None), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._claim_pass_all(pass_rules.CHRON)
        self.assertIn(PASS_CLAIM_TEXT, str(ctx.exception))
        shot.assert_called_once_with("pass_claim_unconfirmed")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_leaving_page_after_claim_fails_with_evidence(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "_wait_pass_claim_result", return_value="notice"), \
                mock.patch.object(task, "_wait_pass_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._claim_pass_all(pass_rules.CHRON)
        shot.assert_called_once_with("pass_claim_left_page")

    def test_claim_result_clicks_confirm_dialog(self):
        task = FakePass({"Claim Wait Seconds": "0.01"})
        confirm = make_box("确认", 950, 700, 48, 32)
        state = {"seen": False}

        def boxes(text):
            if text in ("确认", "确定") and not state["seen"]:
                state["seen"] = True
                return [confirm]
            return []

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", side_effect=boxes), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_pass_claim_result(), "confirm_dialog")
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], confirm)

    def test_reward_text_is_detected_from_containing_boxes(self):
        task = FakePass({"Claim Wait Seconds": "0.01"})
        reward = make_box(PASS_REWARD_TEXT, 960, 300, 120, 40)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_find_boxes_containing",
                                  side_effect=lambda text: [reward] if text == PASS_REWARD_TEXT else []), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_pass_claim_result(), "reward")

    def test_claim_button_gone_on_page_is_state_receipt(self):
        """2026-12-19 15:26 实机：纪事一键收取后按钮消失、任务行变「已领取」但仍在侦探行令页。"""
        task = FakePass({"Claim Wait Seconds": "0.01"})
        task._safe_sleep = lambda *a, **k: None
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(
                    task, "_find_boxes_containing",
                    side_effect=lambda text: (
                        [make_box("已领取", 700, 380)] if text == "已领取" else [])), \
                mock.patch.object(
                    task, "_find_boxes",
                    side_effect=lambda text: [] if text == PASS_CLAIM_TEXT else (
                        [make_box(PASS_ENTRY_TEXT, 100, 80)] if text == PASS_ENTRY_TEXT else [])), \
                mock.patch("tasks.detective_pass.time.time",
                           side_effect=[0.0, 0.0, 0.02, 0.02, 0.02]):
            self.assertEqual(task._wait_pass_claim_result(), "button_gone")
        self.assertTrue(task.has_log("按钮已消失"))
        # 「已领取」只是列表状态标签，不再被当成收取结果提示
        self.assertNotIn("已领取", PASS_NOTICE_TEXTS)


class LeaveToMainWorldTest(unittest.TestCase):
    def test_returns_when_already_in_main_world(self):
        task = FakePass({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=True), \
                mock.patch.object(task, "send_key") as send_key:
            task._leave_pass_page_to_main_world()
        send_key.assert_not_called()

    def test_skips_when_features_unconfigured(self):
        task = FakePass({"Main World Features": ""})
        with mock.patch.object(task, "send_key") as send_key:
            task._leave_pass_page_to_main_world()
        send_key.assert_not_called()
        self.assertTrue(task.has_log("跳过返回主世界确认"))

    def test_fails_with_evidence_after_bounded_escapes(self):
        task = FakePass({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "send_key") as send_key, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._leave_pass_page_to_main_world()
        self.assertEqual(send_key.call_count, 4)
        shot.assert_called_once_with("pass_return_main_world_failed")

    def test_mixin_is_reused_by_one_dragon(self):
        from tasks.one_dragon import OneDragonTask
        self.assertTrue(issubclass(OneDragonTask, DetectivePassFlowMixin))


if __name__ == "__main__":
    unittest.main(verbosity=2)
