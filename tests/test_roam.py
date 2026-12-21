"""漫游足迹礼盒（tasks/roam.py）离线测试：假 OCR / 假帧 / 内存账本 / 假主世界。

覆盖：导航（ESC→待办事项→城中漫游页签）、五档+积分读数（合并文案/区域/自定义标签）、
亮档/已领取标记与模板特征、只领最高亮档、两帧回执（ready→checked/积分与其他档不变）、
ActionJournal、skip/unknown、失败取证、回主世界，以及与 TodoDailyTask 的边界。
全部离线，不连真实窗口，不发真实输入。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from tasks import roam as roam_module
from tasks import sign_rules
from tasks.framework.evidence import EvidenceLevel, ModuleStatus
from tasks.framework.journal import PendingOperationError
from tasks.roam import RoamGiftTask, RoamFootprintTask

TIERS = sign_rules.TIERS


def make_box(name, x, y, width=100, height=36):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def tier_y(index):
    return 200 + index * 110


def roam_page_boxes(ready=(), checked=(), points=40, points_mode="combined", extra=()):
    boxes = [make_box("城中漫游", 820, 80, 160, 40)]
    for index, tier in enumerate(TIERS):
        boxes.append(make_box(str(tier), 260, tier_y(index), 70, 36))
    for tier in ready:
        boxes.append(make_box("可领取", 360, tier_y(TIERS.index(tier)), 100, 36))
    for tier in checked:
        boxes.append(make_box("已领取", 360, tier_y(TIERS.index(tier)), 100, 36))
    if points is not None:
        if points_mode == "combined":
            boxes.append(make_box("足迹%s/150" % points, 820, 480, 160, 40))
        elif points_mode == "region":
            boxes.append(make_box("足迹", 100, 140, 60, 30))
            boxes.append(make_box("%s/150" % points, 160, 160, 90, 30))
        elif points_mode == "bare":
            boxes.append(make_box(str(points), 820, 480, 60, 30))
    boxes.extend(extra)
    return boxes


def tier_cells_text(swap_first_two=False):
    rects = []
    for index in range(len(TIERS)):
        rects.append((250 / 1920.0, (190 + 110 * index) / 1080.0,
                      520 / 1920.0, (250 + 110 * index) / 1080.0))
    if swap_first_two:
        rects[0], rects[1] = rects[1], rects[0]
    return ";".join("%.6f,%.6f,%.6f,%.6f" % rect for rect in rects)


TIER_CARD_EXTRA = (
    make_box("领取", 1200, 300, 80, 36),
    make_box("前往", 1200, 420, 80, 36),
    make_box("足迹+20", 1120, 520, 130, 30),
)


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0
        self._last_frame_time = 0.0
        self.frame = SimpleNamespace(shape=(1080, 1920, 3))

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
        self.calls.append(("begin", plan))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeRoamTask(RoamGiftTask):
    def __init__(self, config=None, ocr_provider=None, journal=None, on_click=None, on_key=None):
        base_config = {
            "Main World Features": "main_world_key_h",
            "Main World Threshold": 0.70,
            "UI Timeout": 0,
            "Claim Settle Seconds": 0.0,
            "启用漫游足迹": True,
            "Roam Ready Marker Texts": "可领取",
            "Roam Checked Marker Texts": "已领取",
            "Roam Verify Poll Seconds": 0.0001,
            "Roam Verify Timeout": 5.0,
            "Roam Esc Settle Seconds": 0.0,
            "Roam Max Exit Escapes": 2,
        }
        base_config.update(config or {})
        self.config = base_config
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = journal or FakeJournal()
        self._ocr_provider = ocr_provider or (lambda: [])
        self.on_click = on_click
        self.on_key = on_key
        self.clicks = []
        self.click_journal_states = []
        self.keys = []
        self.failures = []
        self.attach_calls = 0
        self.foreground_calls = 0
        self.advance_stamp = True
        self.main_world_results = None
        self.main_world_calls = 0
        self.main_world_features = ["main_world_key_h"]
        self.feature_results = {}
        self.feature_calls = []

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def _attach_game(self):
        self.attach_calls += 1

    def _ensure_foreground(self):
        pass

    def _foreground_frame(self):
        self.foreground_calls += 1
        if self.advance_stamp:
            self._executor._last_frame_time += 1.0

    def ocr(self, *args, **kwargs):
        return list(self._ocr_provider())

    def find_feature(self, feature_name=None, **kwargs):
        self.feature_calls.append((feature_name, kwargs))
        value = self.feature_results.get(feature_name, [])
        if isinstance(value, Exception):
            raise value
        return list(value)

    def box_of_screen(self, x, y, width=0.0, height=0.0, name=None, **kwargs):
        return SimpleNamespace(x=x, y=y, width=width, height=height, name=name)

    def click(self, box, after_sleep=0, **kwargs):
        self.clicks.append(box)
        self.click_journal_states.append(self._claim_journal_override.has_pending())
        if self.on_click is not None:
            self.on_click(box)
        return True

    def send_key(self, key, after_sleep=0, **kwargs):
        self.keys.append(key)
        if self.on_key is not None:
            self.on_key(key)
        return True

    def _ui_timeout(self):
        return int(self.config.get("UI Timeout", 0) or 0)

    def _main_world_features(self):
        return list(self.main_world_features)

    def _wait_main_world(self, timeout):
        self.main_world_calls += 1
        if self.main_world_results is None:
            return True
        try:
            return bool(next(self.main_world_results))
        except StopIteration:
            return False

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((str(reason), screenshot_name))
        raise TaskDisabledException(str(reason))


def run_task(task):
    with mock.patch("tasks.roam.is_admin", return_value=True):
        return task.run_module()


def make_roam_scene(ready=(20, 40, 60), checked=(), points=85, points_mode="combined",
                    after_old_frames=0, claim_points=None, claim_keeps_ready=False, extra=()):
    state = {
        "phase": "main",
        "ready": set(ready),
        "checked": set(checked),
        "points": points,
        "old_remaining": after_old_frames,
        "pre_ready": set(ready),
        "pre_checked": set(checked),
        "extra": tuple(extra),
    }

    def provider():
        phase = state["phase"]
        if phase == "esc_menu":
            return [make_box("城中大事", 1150, 280, 120, 36),
                    make_box("待办事项", 1150, 400, 120, 36)]
        if phase == "todo":
            return [make_box("待办事项", 200, 100, 140, 40),
                    make_box("城中漫游", 300, 150, 140, 40),
                    make_box("城中漫游", 820, 950, 160, 40)]
        if phase in ("roam", "claimed"):
            if phase == "claimed" and state["old_remaining"] > 0:
                state["old_remaining"] -= 1
                return roam_page_boxes(state["pre_ready"], state["pre_checked"],
                                       state["points"], points_mode, state["extra"])
            return roam_page_boxes(state["ready"], state["checked"], state["points"],
                                   points_mode, state["extra"])
        return []

    def on_click(box):
        phase = state["phase"]
        if phase == "esc_menu" and box.name == "待办事项":
            state["phase"] = "todo"
        elif phase == "todo" and box.name == "城中漫游" and box.y > 800:
            state["phase"] = "roam"
        elif phase == "roam" and box.name == "roam_claim":
            state["phase"] = "claimed"
            if state["ready"] and not claim_keeps_ready:
                top = max(state["ready"])
                state["ready"].discard(top)
                state["checked"].add(top)
            if claim_points is not None:
                state["points"] = claim_points

    def on_key(key):
        if key == "esc" and state["phase"] == "main":
            state["phase"] = "esc_menu"

    return state, provider, on_click, on_key


class RoamTaskDefaultsTest(unittest.TestCase):
    @staticmethod
    def _columns(text):
        return sum(1 if ord(char) < 128 else 2 for char in text)

    def test_defaults_are_disabled_hidden_and_do_not_guess_markers(self):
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
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = RoamGiftTask()
        self.assertTrue(issubclass(RoamGiftTask, RoamFootprintTask))
        self.assertEqual(task.name, "漫游足迹礼盒")
        self.assertFalse(task.visible)
        self.assertFalse(task.default_config["启用漫游足迹"])
        self.assertEqual(task.default_config["Roam Ready Marker Texts"], "")
        self.assertEqual(task.default_config["Roam Checked Marker Texts"], "")
        self.assertEqual(task.default_config["Roam Ready Feature"], "")
        self.assertEqual(task.default_config["Roam Gift Point"], "")
        self.assertEqual(task.evidence, EvidenceLevel.OFFLINE_VERIFIED)
        self.assertLessEqual(self._columns(task.description), 34)
        self.assertTrue(str(task.page_unavailable_reason).strip())
        for key in ("Roam Tier Cells", "Roam Points Region", "Roam Points Pattern",
                    "Roam Ready Marker Texts", "Roam Checked Marker Texts", "Roam Ready Feature",
                    "Roam Checked Feature", "Roam Gift Point", "Roam Verify Timeout"):
            self.assertIn(key, task.config_description)

    def test_distinct_from_todo_daily_task_is_documented(self):
        self.assertIn("TodoDailyTask", roam_module.__doc__)
        self.assertIn("不点任何任务卡片", roam_module.__doc__)

    def test_rule_mapping_reuses_sign_rules(self):
        task = FakeRoamTask()
        before = sign_rules.RoamView(page="城中漫游", points=85,
                                     ready_gifts=frozenset({20, 40, 60}),
                                     gift_point=(0.8, 0.4))
        after = sign_rules.RoamView(page="城中漫游", points=85,
                                    ready_gifts=frozenset({20, 40}),
                                    checked_gifts=frozenset({60}))
        self.assertEqual(task.decide(before), "gift:60")
        self.assertEqual(task.decide(None), "unknown")
        self.assertEqual(task.point_key_for("gift:60"), "Roam Gift Point")
        self.assertIsNone(task.point_key_for("claim"))
        self.assertTrue(task.verify(before, after, "gift:60"))
        self.assertFalse(task.verify(before, after, "gift:100"))
        self.assertEqual(task.action_effect("gift:60"),
                         "该档礼盒（60）从 ready 变 checked，积分与其他档不变")


class RoamReadViewTest(unittest.TestCase):
    def test_reads_points_tiers_and_highest_ready_gift_point(self):
        task = FakeRoamTask(ocr_provider=lambda: roam_page_boxes(
            ready={20, 40, 60}, checked=set(), points=85, extra=TIER_CARD_EXTRA))
        view = task.read_view()
        self.assertEqual(view.page, "城中漫游")
        self.assertEqual(view.points, 85)
        self.assertEqual(view.ready_gifts, frozenset({20, 40, 60}))
        self.assertEqual(view.checked_gifts, frozenset())
        self.assertEqual(task.decide(view), "gift:60")
        self.assertAlmostEqual(view.gift_point[0], 410 / 1920.0, places=5)
        self.assertAlmostEqual(view.gift_point[1], (tier_y(2) + 18) / 1080.0, places=5)
        after = sign_rules.RoamView(page="城中漫游", points=85, ready_gifts=frozenset({20, 40}),
                                    checked_gifts=frozenset({60}))
        self.assertTrue(task.verify(view, after, "gift:60"))

    def test_higher_tier_ready_ignores_checked_and_lower_tiers(self):
        task = FakeRoamTask(ocr_provider=lambda: roam_page_boxes(
            ready={40, 100}, checked={20}, points=100))
        view = task.read_view()
        self.assertEqual(view.ready_gifts, frozenset({40, 100}))
        self.assertEqual(view.checked_gifts, frozenset({20}))
        self.assertEqual(task.decide(view), "gift:100")
        self.assertAlmostEqual(view.gift_point[1], (tier_y(4) + 18) / 1080.0, places=5)
        after = sign_rules.RoamView(page="城中漫游", points=100, ready_gifts=frozenset({40}),
                                    checked_gifts=frozenset({20, 100}))
        self.assertTrue(task.verify(view, after, "gift:100"))
        self.assertFalse(task.verify(view, after, "gift:40"))

    def test_points_from_region_mode(self):
        task = FakeRoamTask(config={"Roam Points Region": "0.02,0.08,0.14,0.22"},
                            ocr_provider=lambda: roam_page_boxes(
                                ready={40}, points=85, points_mode="region"))
        view = task.read_view()
        self.assertEqual(view.points, 85)
        self.assertEqual(view.ready_gifts, frozenset({40}))

    def test_points_region_ignores_task_card_footprint_text(self):
        extra = TIER_CARD_EXTRA + (make_box("足迹999/999", 1100, 650, 140, 32),)
        task = FakeRoamTask(config={"Roam Points Region": "0.02,0.08,0.14,0.22"},
                            ocr_provider=lambda: roam_page_boxes(
                                ready={40}, points=85, points_mode="region", extra=extra))
        self.assertEqual(task.read_view().points, 85)

    def test_points_combined_label_and_custom_label(self):
        boxes = roam_page_boxes(ready={40}, points=None) + [make_box("总计85/150", 820, 480, 160, 40)]
        task = FakeRoamTask(config={"Roam Points Label": "总计"}, ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.points, 85)
        self.assertEqual(task.decide(view), "gift:40")

    def test_task_card_footprint_plus_is_not_parsed_and_missing_points_is_unknown(self):
        boxes = roam_page_boxes(ready={40}, points=None, extra=TIER_CARD_EXTRA)
        task = FakeRoamTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertIsNone(view.points)
        self.assertEqual(task.decide(view), "unknown")
        bare = roam_page_boxes(ready={40}, points=85, points_mode="bare")
        task = FakeRoamTask(ocr_provider=lambda: bare)
        self.assertEqual(task.decide(task.read_view()), "unknown")
        conflict = roam_page_boxes(ready={40}, points=None) + [
            make_box("足迹40/150", 820, 480, 160, 40),
            make_box("足迹60/150", 820, 540, 160, 40),
        ]
        task = FakeRoamTask(ocr_provider=lambda: conflict)
        self.assertEqual(task.decide(task.read_view()), "unknown")

    def test_conflicting_ready_and_checked_markers_is_unknown(self):
        boxes = roam_page_boxes(ready={60}, checked={60}, points=85)
        task = FakeRoamTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.ready_gifts, frozenset({60}))
        self.assertEqual(view.checked_gifts, frozenset({60}))
        self.assertEqual(task.decide(view), "unknown")

    def test_far_marker_is_ignored_and_not_claimed(self):
        far = make_box("可领取", 1500, 800, 120, 36)
        task = FakeRoamTask(ocr_provider=lambda: roam_page_boxes(
            ready=set(), checked=set(), points=40, extra=(far,)))
        view = task.read_view()
        self.assertEqual(view.ready_gifts, frozenset())
        self.assertEqual(task.decide(view), "skip")

    def test_two_ready_markers_near_one_tier_is_ambiguous(self):
        first = make_box("可领取", 360, tier_y(2), 100, 36)
        second = make_box("可领取", 300, tier_y(2), 60, 36)
        task = FakeRoamTask(ocr_provider=lambda: roam_page_boxes(
            ready=set(), checked=set(), points=40, extra=(first, second)))
        self.assertIsNone(task.read_view())

    def test_missing_or_duplicate_tier_label_is_unreadable(self):
        boxes = [box for box in roam_page_boxes(ready={40}, points=40) if box.name != "60"]
        self.assertIsNone(FakeRoamTask(ocr_provider=lambda: boxes).read_view())
        duplicate = roam_page_boxes(ready={40}, points=40) + [make_box("80", 900, 900, 60, 30)]
        self.assertIsNone(FakeRoamTask(ocr_provider=lambda: duplicate).read_view())

    def test_cells_mode_assigns_by_cell_and_validates_tier_order(self):
        task = FakeRoamTask(config={"Roam Tier Cells": tier_cells_text()},
                            ocr_provider=lambda: roam_page_boxes(ready={40}, checked={20}, points=40))
        view = task.read_view()
        self.assertEqual(view.ready_gifts, frozenset({40}))
        self.assertEqual(view.checked_gifts, frozenset({20}))
        self.assertAlmostEqual(view.gift_point[1], (tier_y(1) + 18) / 1080.0, places=5)
        swapped = FakeRoamTask(config={"Roam Tier Cells": tier_cells_text(swap_first_two=True)},
                               ocr_provider=lambda: roam_page_boxes(ready={40}, points=40))
        self.assertIsNone(swapped.read_view())

    def test_template_feature_mode_reads_ready_and_checked(self):
        ready_box = make_box("", 360, tier_y(1), 100, 36)
        checked_box = make_box("", 360, tier_y(0), 100, 36)
        task = FakeRoamTask(config={
            "Roam Ready Marker Texts": "", "Roam Checked Marker Texts": "",
            "Roam Ready Feature": "roam_ready", "Roam Checked Feature": "roam_checked",
        }, ocr_provider=lambda: roam_page_boxes(ready=set(), checked=set(), points=85))
        task.feature_results = {"roam_ready": [ready_box], "roam_checked": [checked_box]}
        view = task.read_view()
        self.assertEqual(view.ready_gifts, frozenset({40}))
        self.assertEqual(view.checked_gifts, frozenset({20}))
        self.assertEqual(task.decide(view), "gift:40")
        self.assertAlmostEqual(view.gift_point[0], 410 / 1920.0, places=5)
        self.assertAlmostEqual(view.gift_point[1], (tier_y(1) + 18) / 1080.0, places=5)
        self.assertEqual(task.feature_calls[0][0], "roam_ready")
        self.assertIs(task.feature_calls[0][1].get("robust_fallback"), False)
        self.assertIn("threshold", task.feature_calls[0][1])

    def test_template_feature_failure_returns_none(self):
        task = FakeRoamTask(config={
            "Roam Ready Marker Texts": "", "Roam Checked Marker Texts": "",
            "Roam Ready Feature": "roam_ready", "Roam Checked Feature": "roam_checked",
        }, ocr_provider=lambda: roam_page_boxes(ready=set(), checked=set(), points=85))
        task.feature_results = {
            "roam_ready": [make_box("", 360, tier_y(1), 100, 36)],
            "roam_checked": RuntimeError("template missing"),
        }
        self.assertIsNone(task.read_view())
        self.assertTrue(any("template missing" in line for line in task.logs))

    def test_missing_title_or_frame_size_is_unreadable(self):
        boxes = [box for box in roam_page_boxes(ready={40}, points=40) if box.name != "城中漫游"]
        task = FakeRoamTask(ocr_provider=lambda: boxes)
        view = task.read_view()
        self.assertEqual(view.page, "")
        self.assertEqual(task.decide(view), "unknown")
        task = FakeRoamTask(ocr_provider=lambda: roam_page_boxes(ready={40}, points=40))
        task._executor.frame = None
        self.assertIsNone(task.read_view())


class RoamFlowTest(unittest.TestCase):
    def test_happy_path_claims_highest_ready_tier_only_and_confirms(self):
        state, provider, on_click, on_key = make_roam_scene(
            ready={20, 40, 60}, checked=set(), points=85, extra=TIER_CARD_EXTRA)
        journal = FakeJournal()
        task = FakeRoamTask(ocr_provider=provider, journal=journal,
                            on_click=on_click, on_key=on_key)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual((result.actions, result.verified_actions), (1, 1))
        self.assertTrue(result.returned_home)
        self.assertEqual([box.name for box in task.clicks], ["待办事项", "城中漫游", "roam_claim"])
        claim_box = task.clicks[-1]
        self.assertAlmostEqual(claim_box.x + claim_box.width / 2.0, 410 / 1920.0, places=5)
        self.assertAlmostEqual(claim_box.y + claim_box.height / 2.0,
                               (tier_y(2) + 18) / 1080.0, places=5)
        clicked_names = {box.name for box in task.clicks}
        self.assertNotIn("领取", clicked_names, "不点任务卡片的「领取」")
        self.assertNotIn("前往", clicked_names, "不点任务卡片的「前往」")
        self.assertEqual(task.click_journal_states, [False, False, True])
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        plan = journal.calls[0][1]
        self.assertEqual(plan.module_id, "roam")
        self.assertEqual(plan.action_id, "gift:60")
        self.assertEqual(plan.expected_page, "城中漫游")
        self.assertTrue(plan.target_key.startswith("roam_gift_60@"))
        self.assertIn("从 ready 变 checked", plan.expected_effect)
        self.assertEqual(task.keys, ["esc"])
        self.assertFalse(journal.has_pending())
        self.assertEqual(state["ready"], {20, 40})
        self.assertEqual(state["checked"], {60})

    def test_static_gift_point_override_is_used_for_click(self):
        _state, provider, on_click, on_key = make_roam_scene(ready={60}, checked=set(), points=60)
        task = FakeRoamTask(config={"Roam Gift Point": "0.8,0.4"},
                            ocr_provider=provider, on_click=on_click, on_key=on_key)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        claim_box = task.clicks[-1]
        self.assertEqual(claim_box.name, "roam_claim")
        self.assertAlmostEqual(claim_box.x + claim_box.width / 2.0, 0.8, places=5)
        self.assertAlmostEqual(claim_box.y + claim_box.height / 2.0, 0.4, places=5)

    def test_no_ready_gift_skips_without_claim(self):
        _state, provider, on_click, on_key = make_roam_scene(
            ready=set(), checked={20, 40}, points=40)
        journal = FakeJournal()
        task = FakeRoamTask(ocr_provider=provider, journal=journal,
                            on_click=on_click, on_key=on_key)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertTrue(result.returned_home)
        self.assertEqual([box.name for box in task.clicks], ["待办事项", "城中漫游"])
        self.assertEqual(journal.calls, [])

    def test_disabled_returns_skipped_without_attach_or_input(self):
        task = FakeRoamTask(config={"启用漫游足迹": False})
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])

    def test_missing_state_reader_config_refuses_before_attach(self):
        cases = [
            ({"Roam Ready Marker Texts": "", "Roam Ready Feature": ""}, "Roam Ready"),
            ({"Roam Ready Marker Texts": "可领取", "Roam Checked Marker Texts": "",
              "Roam Checked Feature": ""}, "Roam Checked"),
        ]
        for overrides, marker in cases:
            with self.subTest(overrides=overrides):
                task = FakeRoamTask(config=overrides)
                result = run_task(task)
                self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
                self.assertIn(marker, result.note)
                self.assertEqual(task.attach_calls, 0)

    def test_invalid_config_refuses_before_attach(self):
        cases = [
            ({"Roam Tier Cells": "0.1,0.1,0.2;bad"}, "Roam Tier Cells"),
            ({"Roam Points Region": "0.1,0.1"}, "Roam Points Region"),
            ({"Roam Points Pattern": "("}, "Roam Points Pattern"),
            ({"Roam Gift Point": "x"}, "Roam Gift Point"),
        ]
        for overrides, marker in cases:
            with self.subTest(overrides=overrides):
                task = FakeRoamTask(config=overrides)
                result = run_task(task)
                self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
                self.assertIn(marker, result.note)
                self.assertEqual(task.attach_calls, 0)

    def test_pending_journal_blocks_before_attach(self):
        journal = FakeJournal()
        journal.pending = "stale"
        task = FakeRoamTask(journal=journal)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.attach_calls, 0)
        self.assertEqual(task.clicks, [])

    def test_esc_menu_not_found_fails_with_evidence(self):
        task = FakeRoamTask(ocr_provider=lambda: [])
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "roam_esc_menu_failed")
        self.assertEqual(task.clicks, [])

    def test_verify_failure_when_points_changed_keeps_pending(self):
        _state, provider, on_click, on_key = make_roam_scene(
            ready={60}, checked=set(), points=40, claim_points=60)
        journal = FakeJournal()
        task = FakeRoamTask(config={"Roam Verify Timeout": 0.001}, ocr_provider=provider,
                            journal=journal, on_click=on_click, on_key=on_key)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "roam_verify_failed")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending())
        self.assertEqual([box.name for box in task.clicks], ["待办事项", "城中漫游", "roam_claim"])

    def test_verify_failure_when_ready_not_checked_keeps_pending(self):
        _state, provider, on_click, on_key = make_roam_scene(
            ready={60}, checked=set(), points=40, claim_keeps_ready=True)
        journal = FakeJournal()
        task = FakeRoamTask(config={"Roam Verify Timeout": 0.001}, ocr_provider=provider,
                            journal=journal, on_click=on_click, on_key=on_key)
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "roam_verify_failed")
        self.assertTrue(journal.has_pending())

    def test_stale_after_frame_marks_uncertain(self):
        _state, provider, on_click, on_key = make_roam_scene(ready={60}, checked=set(), points=40)
        journal = FakeJournal()
        task = FakeRoamTask(config={"Roam Verify Timeout": 0.001}, ocr_provider=provider,
                            journal=journal, on_click=on_click, on_key=on_key)
        task.advance_stamp = False
        task._executor._last_frame_time = 5.0
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "roam_stale_frame")
        self.assertEqual([call[0] for call in journal.calls], ["begin", "uncertain"])
        self.assertTrue(journal.has_pending())

    def test_verify_requires_two_consecutive_good_frames(self):
        _state, provider, on_click, on_key = make_roam_scene(
            ready={60}, checked=set(), points=40, after_old_frames=1)
        journal = FakeJournal()
        task = FakeRoamTask(ocr_provider=provider, journal=journal,
                            on_click=on_click, on_key=on_key)
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])

    def test_leave_to_main_world_uses_esc_and_failure_uses_evidence(self):
        _state, provider, on_click, on_key = make_roam_scene(ready=set(), checked={20}, points=40)
        task = FakeRoamTask(ocr_provider=provider, on_click=on_click, on_key=on_key)
        task.main_world_results = iter([True, False, True])
        result = run_task(task)
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertEqual(task.keys, ["esc", "esc"])
        self.assertTrue(result.returned_home)
        _state, provider, on_click, on_key = make_roam_scene(ready=set(), checked={20}, points=40)
        task = FakeRoamTask(ocr_provider=provider, on_click=on_click, on_key=on_key)
        task.main_world_results = iter([True, False, False, False, False])
        with self.assertRaises(TaskDisabledException):
            run_task(task)
        self.assertEqual(task.failures[-1][1], "roam_return_main_world_failed")
        self.assertEqual(task.keys, ["esc", "esc", "esc"])

    def test_run_wrapper_logs_result_when_disabled(self):
        task = FakeRoamTask(config={"启用漫游足迹": False})
        with mock.patch("tasks.roam.is_admin", return_value=True):
            result = task.run()
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertTrue(any("执行结果" in line for line in task.logs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
