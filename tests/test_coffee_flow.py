"""咖啡工坊流程（tasks/coffee_flow.py）离线测试：假帧/假 OCR/脚本化识别结果，不连窗口、不发真实输入。

覆盖：
- 真实 _coffee_page_state 的文案分类（导航/菜单/F 提示/局内/评分/待领奖/已领奖/失败/主世界/未知）；
- 完整未领奖流程（大世界 → ESC → 城中动向 → 万能事务 → 咖啡工坊 → 快速移动 → F → 营业菜单 →
  开始制作 → step1 选目标点击 → Space 推进 → 结束 → 评分/待领奖 → 跳过并退出 + 确认 → 营业菜单 →
  ESC 回主世界）；
- 多局「重新挑战」、结算接手、失败页退出、领奖预算门控/ActionJournal/回执核验、
  跳过确认弹窗含消费语义拒点、step3 火候按住/松开、step4 打打发色块按 Space、
  目标点击不重复、步骤超时失败取证、任务壳默认关闭/管理员门控/元数据。
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from ok import BaseTask, TaskDisabledException

from tasks import coffee_flow, coffee_rules as rules
from tasks.coffee_flow import CoffeeFlowMixin, CoffeeWorkshopFlowTask
from tasks.game_base import GameTaskBase
from tasks.framework.journal import PendingOperationError
from third_party.spcoffee import coffee_core as core

CFG = core.default_config()
FRAME_SIZE = CFG.baseline  # (2730, 1536)


def B(name, x=100, y=100, width=120, height=32):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def entry_obs(index=0, title_ok=True, button_ok=True):
    names = ["entry.start_button", "entry.start_button_alternatives[0]"]
    return core.EntryObservation(
        title_matches=80 if title_ok else 0,
        button_matches=80 if button_ok else 0,
        title_ok=title_ok,
        button_ok=button_ok,
        button_index=index if button_ok else -1,
        button_name=names[index] if button_ok and index < len(names) else "",
    )


def match_for(step_name, candidate_index, slot_index=0, good=40, runner=2):
    step = CFG.step_by_name(step_name)
    return core.TargetMatch(
        slot_index=slot_index, candidate_index=candidate_index,
        candidate=step.candidates[candidate_index],
        good_matches=good, runner_up_matches=runner)


def obs_step(step_name, candidate_indices=(), slot_indices=None, markers=None):
    step = CFG.step_by_name(step_name)
    indices = list(candidate_indices)
    slot_indices = list(slot_indices or range(len(indices)))
    matches = tuple(
        match_for(step_name, candidate_index, slot_indices[pos])
        for pos, candidate_index in enumerate(indices))
    if markers is None:
        markers = [False] * len(step.candidates)
    return core.Observation(
        step=step, step_scores={step_name: 99}, end_score=0, is_end=False,
        target_matches=matches, marker_states=tuple(markers))


def obs_end():
    return core.Observation(step=None, step_scores={}, end_score=210, is_end=True)


def obs_none():
    return core.Observation(step=None, step_scores={}, end_score=0, is_end=False)


class FakeAnalyzer:
    """脚本化识别器：config 用真实 MIT 配置，其余按列表/可调用对象依次返回。"""

    def __init__(self, config=CFG, observations=None, entries=None, marker_lit_result=None):
        self.config = config
        self.observations = list(observations or [])
        self.entries = list(entries or [])
        self.marker_lit_result = marker_lit_result
        self.marker_lit_calls = 0
        self.analyze_calls = 0
        self.skip_actions = []
        self.recorded = []
        self.cleared = 0
        self.fire_targets = []
        self.fire_fills = []
        self.sig_scores = []
        self.color_blocks = []
        self.arrow_ys = []

    def _pop(self, name, default=None):
        items = getattr(self, name)
        if not items:
            return default
        item = items.pop(0)
        return item() if callable(item) else item

    def analyze(self, frame, skip_actions_for_step=None):
        self.analyze_calls += 1
        self.skip_actions.append(skip_actions_for_step)
        default = obs_none()
        return self._pop("observations", default)

    def detect_entry(self, frame):
        return self._pop("entries", entry_obs())

    def marker_rect(self, candidate):
        settings = self.config.marker_settings
        return core.Rect(
            candidate.rect.x + candidate.rect.w - settings.right_inset,
            candidate.rect.y + settings.top_offset,
            settings.width, settings.height)

    def marker_lit(self, gray_crop):
        self.marker_lit_calls += 1
        if self.marker_lit_result is not None:
            return bool(self.marker_lit_result)
        if gray_crop.size == 0:
            return False
        return float(np.percentile(gray_crop, 90)) >= self.config.marker_settings.min_p90

    def clear_recorded_order_row(self):
        self.cleared += 1

    def record_order_row(self, frame, source_step, slots):
        self.recorded.append((source_step, len(slots)))
        return len(slots)

    def match_next_row_targets(self, frame, step):
        return ()

    def detect_fire_target_y(self, frame, control):
        return self._pop("fire_targets", None)

    def detect_fire_fill_top(self, bar_frame, control):
        return self._pop("fire_fills", None)

    def step_signature_score(self, step, crop):
        return self._pop("sig_scores", 0)

    def detect_step4_color_block(self, bar_frame, control):
        return self._pop("color_blocks", None)

    def detect_step4_arrow_y(self, arrow_frame, control):
        return self._pop("arrow_ys", None)


class FakeJournal:
    """内存 ActionJournal：记录 begin/confirm/uncertain，不落盘。"""

    path = "memory"

    def __init__(self):
        self.pending = None
        self.calls = []
        self.plans = []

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
        self.plans.append(plan)
        self.calls.append(("begin", plan.module_id, plan.action_id))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", str(evidence)))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", str(reason)))


def make_page(page="unknown", boxes=(), prompt_box=None, entry=None, observation=None,
              size=FRAME_SIZE):
    boxes = list(boxes)
    texts = [box.name for box in boxes]
    return SimpleNamespace(
        page=page, boxes=boxes, texts=texts, size=size,
        settlement=page if page in ("score", "claim", "receipt", "failed") else "unknown",
        prompt_box=prompt_box, markers=rules.navigation_markers(texts),
        entry=entry, observation=observation)


def main_world_page():
    return make_page("main_world")


def esc_menu_page():
    return make_page("esc_menu", [B(rules.NAV_ESC_CITY, 300, 500, 160, 36)])


def city_page():
    return make_page("city", [B(rules.NAV_CITY_AFFAIRS, 900, 400, 160, 36)])


def affairs_page():
    return make_page("affairs", [B(rules.NAV_AFFAIRS_COFFEE, 600, 420, 160, 36)])


def map_page():
    return make_page("map", [B(rules.NAV_MAP_QUICK_TRAVEL, 1500, 900, 160, 36)])


def prompt_page():
    f_box = B("F", 1260, 830, 30, 30)
    text_box = B(rules.INTERACT_COFFEE_PROMPT, 1300, 828, 160, 32)
    return make_page("prompt", [f_box, text_box], prompt_box=text_box)


def menu_page(with_lesson=True, with_start=True):
    boxes = [
        B(rules.MODE_TAB_DAILY, 200, 120, 150, 36),
        B(rules.MODE_TAB_PEAK, 400, 120, 150, 36),
    ]
    if with_lesson:
        boxes.append(B(rules.DAILY_LESSON_TEXT, 1500, 900, 200, 36))
    if with_start:
        boxes.append(B(rules.START_BUTTON_TEXT, 1800, 1250, 220, 60))
    return make_page("menu", boxes)


def score_page():
    return make_page("score", [
        B(rules.SETTLEMENT_COMPLETE, 800, 200, 200, 50),
        B(rules.SETTLEMENT_SCORE_LABEL, 800, 320, 160, 36),
        B(rules.SETTLEMENT_SCORE_ORDERS, 800, 380, 200, 36),
        B(rules.SETTLEMENT_CLICK_CONTINUE, 1000, 1300, 300, 36),
    ])


def claim_page(extra_texts=()):
    boxes = [
        B(rules.SETTLEMENT_COMPLETE, 800, 180, 220, 50),
        B(rules.SETTLEMENT_CLAIM, 1600, 1340, 220, 60),
        B(rules.SETTLEMENT_SKIP_EXIT, 700, 1340, 220, 60),
        B(rules.SETTLEMENT_RETRY, 1150, 1340, 220, 60),
    ]
    boxes.extend(B(text, 1900, 60, 160, 36) for text in extra_texts)
    return make_page("claim", boxes)


def receipt_page():
    return make_page("receipt", [
        B(rules.SETTLEMENT_COMPLETE, 800, 180, 220, 50),
        B(rules.SETTLEMENT_OBTAINED, 1000, 600, 160, 36),
        B(rules.SETTLEMENT_EXIT, 700, 1340, 180, 60),
        B(rules.SETTLEMENT_RETRY, 1150, 1340, 220, 60),
    ])


def failed_page():
    return make_page("failed", [
        B(rules.SETTLEMENT_FAILED, 800, 180, 220, 50),
        B(rules.SETTLEMENT_OBTAINED, 1000, 600, 160, 36),
        B(rules.SETTLEMENT_EXIT, 700, 1340, 180, 60),
        B(rules.SETTLEMENT_RETRY, 1150, 1340, 220, 60),
    ])


def skip_dialog_page(question="确定要放弃本局奖励吗"):
    return make_page("unknown", [
        B(question, 500, 620, 800, 44),
        B("确认", 1150, 900, 160, 50),
    ])


class FakeCoffeeTask(CoffeeWorkshopFlowTask):
    """绕过 BaseTask.__init__：脚本化页面状态/识别器/时钟，记录全部输入调用。"""

    def __init__(self, config=None, analyzer=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(
            frame=np.zeros((FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8),
            check_enabled=lambda: None,
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False, current_task=None)
        self.logs = []
        self.clicks = []
        self.keys = []
        self.key_downs = []
        self.key_ups = []
        self.box_requests = []
        self.sleeps = []
        self.failures = []
        self.clock = 100.0
        self._claim_journal_override = FakeJournal()
        self._enabled = True
        self._coffee_analyzer_obj = analyzer if analyzer is not None else FakeAnalyzer()
        self.pages = []
        self._default_page = make_page("unknown")
        self._entries = []
        self._entry_default = entry_obs(0)
        self.main_world_wait_results = []
        self.main_world_default = True
        self.session_frame = np.zeros((FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8)

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_warning(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_error(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_debug(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    # ---- 时钟/等待 ----

    def _coffee_now(self):
        return self.clock

    def _coffee_sleep(self, seconds):
        seconds = max(0.0, float(seconds))
        self.sleeps.append(seconds)
        self.clock += seconds

    # ---- 页面/识别脚本 ----

    def queue(self, *pages):
        self.pages.extend(pages)
        return self

    def _coffee_page_state(self):
        if self.pages:
            page = self.pages.pop(0)
            if callable(page):
                page = page()
            return page
        return self._default_page

    def _coffee_entry_state(self):
        if self._entries:
            entry = self._entries.pop(0)
            if callable(entry):
                entry = entry()
            return entry
        return self._entry_default

    def _coffee_normalized_frame(self):
        return self.session_frame

    def _is_main_world(self):
        return False

    def _wait_main_world(self, timeout):
        if self.main_world_wait_results:
            return bool(self.main_world_wait_results.pop(0))
        return bool(self.main_world_default)

    def _ensure_foreground(self):
        pass

    def _foreground_frame(self):
        pass

    # ---- 输入记录（不碰真实鼠标键盘） ----

    def click(self, x=-1, y=-1, **kwargs):
        self.clicks.append({
            "name": getattr(x, "name", str(x)),
            "down_time": kwargs.get("down_time"),
            "after_sleep": kwargs.get("after_sleep"),
        })
        return True

    def send_key(self, key, **kwargs):
        self.keys.append(str(key))
        return True

    def send_key_down(self, key, **kwargs):
        self.key_downs.append(str(key))
        return True

    def send_key_up(self, key, **kwargs):
        self.key_ups.append(str(key))
        return True

    def box_of_screen(self, x, y, to_x=1.0, to_y=1.0, width=0.0, height=0.0, name=None,
                      **kwargs):
        item = SimpleNamespace(name=name, x=x, y=y, width=width, height=height)
        self.box_requests.append(item)
        return item

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.failures.append((str(reason), screenshot_name))
        raise TaskDisabledException(str(reason))

    # ---- 断言辅助 ----

    def clicked_names(self):
        return [item["name"] for item in self.clicks]

    def single_session_observations(self):
        return [obs_step("step1", [0]), obs_end()]


def queued_analyzer(*observations, **kwargs):
    kwargs.setdefault("marker_lit_result", True)
    return FakeAnalyzer(observations=list(observations), **kwargs)


class PageStateClassificationTest(unittest.TestCase):
    """真实 _coffee_page_state 的只读页面分类。"""

    class Harness(CoffeeFlowMixin, GameTaskBase):
        def __init__(self):
            self.config = {"Main World Features": "main_world_key_h", "UI Timeout": 5}
            self._executor = SimpleNamespace(
                frame=np.zeros((FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8),
                check_enabled=lambda: None,
                exit_event=SimpleNamespace(is_set=lambda: False),
                paused=False, current_task=None)
            self.logs = []
            self._boxes = []
            self._sift = (None, None)
            self._main_world = False
            self._enabled = True
            self.clock = 10.0
            self.failures = []
            self._coffee_analyzer_obj = FakeAnalyzer()

        def log_info(self, message, *args, **kwargs):
            self.logs.append(str(message))

        def log_error(self, message, *args, **kwargs):
            self.logs.append(str(message))

        @property
        def frame(self):
            return self._executor.frame

        def _foreground_frame(self):
            pass

        def ocr(self, **kwargs):
            return list(self._boxes)

        def _coffee_sift_observation(self, frame):
            return self._sift

        def _is_main_world(self):
            return self._main_world

        def _coffee_now(self):
            return self.clock

        def _coffee_sleep(self, seconds):
            self.safe_sleeps.append(seconds)
            self.clock += max(0.0, float(seconds))

        def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
            self.failures.append((str(reason), screenshot_name))
            raise TaskDisabledException(str(reason))

        def _configure(self, boxes=(), sift=(None, None), main_world=False):
            self.safe_sleeps = []
            self._boxes = [B(name) for name in boxes]
            self._sift = sift
            self._main_world = main_world
            return self._coffee_page_state()

    def test_settlement_pages(self):
        harness = self.Harness()
        self.assertEqual(harness._configure(["营业完成", "经营评分", "完成订单数量"]).page, "score")
        self.assertEqual(
            harness._configure(["营业完成", "领取奖励", "跳过并退出", "重新挑战"]).page, "claim")
        self.assertEqual(
            harness._configure(["营业完成", "退出", "重新挑战", "已获得"]).page, "receipt")
        self.assertEqual(
            harness._configure(["营业失败", "退出", "重新挑战", "已获得"]).page, "failed")
        self.assertEqual(harness._configure(["营业完成", "领取奖励"]).page, "unknown")

    def test_navigation_menu_prompt_pages(self):
        harness = self.Harness()
        self.assertEqual(harness._configure(["城中动向"]).page, "esc_menu")
        self.assertEqual(harness._configure(["万能事务"]).page, "city")
        self.assertEqual(harness._configure(["咖啡工坊"]).page, "affairs")
        self.assertEqual(harness._configure(["快速移动"]).page, "map")
        self.assertEqual(harness._configure(["开始制作"]).page, "menu")
        self.assertEqual(harness._configure(["日常营业", "峰值营业"]).page, "menu")
        prompt = harness._configure(["F", "咖啡工坊"], main_world=True)
        # F 提示框在有效位置时优先于主世界判定
        boxes = [B("F", 1260, 830, 30, 30), B("咖啡工坊", 1300, 828, 160, 32)]
        harness._boxes = boxes
        prompt = harness._coffee_page_state()
        self.assertEqual(prompt.page, "prompt")
        self.assertIs(prompt.prompt_box, boxes[1])

    def test_sift_pages(self):
        harness = self.Harness()
        state = harness._configure(sift=(obs_step("step1", [0]), None))
        self.assertEqual(state.page, "session")
        state = harness._configure(sift=(obs_end(), None))
        self.assertEqual(state.page, "end_unknown")
        state = harness._configure(sift=(obs_none(), entry_obs(0)))
        self.assertEqual(state.page, "menu")
        state = harness._configure(sift=(obs_none(), entry_obs(0, title_ok=False, button_ok=False)))
        self.assertEqual(state.page, "unknown")
        state = harness._configure(main_world=True)
        self.assertEqual(state.page, "main_world")

    def test_wait_page_timeout_fails_with_evidence(self):
        harness = self.Harness()
        harness._configure()
        with self.assertRaises(TaskDisabledException):
            harness._coffee_wait_page({"menu"}, 0.5, "未识别到营业菜单", "coffee_test_timeout")
        self.assertTrue(harness.failures)
        self.assertEqual(harness.failures[0][1], "coffee_test_timeout")
        self.assertIn("未识别到营业菜单", harness.failures[0][0])
        self.assertTrue(harness.safe_sleeps)


class CoffeeFlowTest(unittest.TestCase):
    def test_full_unpaid_run_from_main_world(self):
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Main World Features": "main_world_key_h", "Coffee Mode": "daily",
             "Max Coffee Rounds": 1},
            analyzer=analyzer)
        task.queue(
            main_world_page(), esc_menu_page(), city_page(), affairs_page(), map_page(),
            prompt_page(),
            menu_page(),                     # 导航结束后 _coffee_start_round 取营业菜单
            menu_page(),                     # 点开始制作后等待 session（会先查一次）
            make_page("session", observation=obs_step("step1", [0])),
            claim_page(),                    # 开局结束后的 _coffee_wait_settlement
            skip_dialog_page(),              # 点跳过并退出后弹确认框
            menu_page(),                     # 确认后回到营业菜单
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["claimed"], 0)
        self.assertEqual(result["spent"], 0)
        self.assertTrue(result["returned_home"])
        self.assertIn("日常营业", result["summary"])
        self.assertEqual(task.failures, [])
        names = task.clicked_names()
        self.assertEqual(names, [
            "城中动向", "万能事务", "咖啡工坊", "快速移动",
            "开始制作", "coffee_candidate_0_bean", "跳过并退出", "确认",
        ])
        self.assertEqual(task.keys, ["esc", "f", "space"])
        # 目标候选点击按 config.json 的 click 坐标换算屏幕比例
        candidate = CFG.step_by_name("step1").candidates[0]
        rel_x, rel_y = CFG.relative_point(candidate.click)
        candidate_boxes = [item for item in task.box_requests if item.name.startswith("coffee_candidate")]
        self.assertEqual(len(candidate_boxes), 1)
        self.assertAlmostEqual(candidate_boxes[0].x + candidate_boxes[0].width / 2, rel_x, places=6)
        self.assertAlmostEqual(candidate_boxes[0].y + candidate_boxes[0].height / 2, rel_y, places=6)
        self.assertEqual(analyzer.recorded[0][0], "step1")
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertIsNone(task._claim_journal_override.pending)

    def test_multi_round_replay_then_skip_exit(self):
        analyzer = queued_analyzer(
            obs_step("step1", [0]), obs_end(), obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask({"Coffee Mode": "daily", "Max Coffee Rounds": 2}, analyzer=analyzer)
        task.queue(
            menu_page(), menu_page(), make_page("session"),   # 第 1 局：菜单 → 开始制作 → 局内
            claim_page(),                                    # 第 1 局结算（待领奖）
            make_page("session"),                            # 点「重新挑战」后直接进第 2 局
            claim_page(),                                    # 第 2 局结算
            skip_dialog_page(), menu_page(),                 # 最后一局：跳过并退出 + 确认 + 菜单
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(result["claimed"], 0)
        self.assertTrue(result["returned_home"])
        names = task.clicked_names()
        self.assertEqual(names.count("开始制作"), 1)
        self.assertEqual(names.count("重新挑战"), 1)
        self.assertEqual(names.count("跳过并退出"), 1)
        self.assertEqual(names.count("确认"), 1)
        self.assertEqual(names.count("coffee_candidate_0_bean"), 2)
        self.assertGreater(names.index("重新挑战"), names.index("开始制作"))
        self.assertLess(names.index("重新挑战"), names.index("跳过并退出"))
        self.assertEqual(task.keys, ["space", "space"])

    def test_score_page_continue_then_claim_skip(self):
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask({"Coffee Mode": "daily", "Max Coffee Rounds": 1}, analyzer=analyzer)
        task.queue(
            menu_page(), menu_page(), make_page("session"),
            score_page(),            # 结束后先到评分页
            claim_page(),            # 点空白处后到待领奖页
            skip_dialog_page(), menu_page(),
        )
        result = task._run_coffee_workshop()
        names = task.clicked_names()
        self.assertEqual(result["rounds"], 1)
        self.assertIn(rules.SETTLEMENT_CLICK_CONTINUE, names)
        self.assertIn("跳过并退出", names)
        self.assertIn("确认", names)
        self.assertLess(names.index("点击空白处继续"), names.index("跳过并退出"))

    def test_claim_reward_with_budget_and_journal(self):
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 1,
             "Claim Coffee Reward": True, "Coffee Claim Budget": 40},
            analyzer=analyzer)
        task.queue(
            menu_page(), menu_page(), make_page("session"),
            claim_page(extra_texts=["120/300"]),      # 结束后待领奖页（带空闲行程余额）
            claim_page(extra_texts=["120/300"]),      # _coffee_claim_reward 重新取帧
            receipt_page(),                           # 领奖后核验回执页
            menu_page(),                              # 退出后回营业菜单
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["claimed"], 1)
        self.assertEqual(result["spent"], 20)
        self.assertTrue(result["returned_home"])
        journal = task._claim_journal_override
        self.assertIsNone(journal.pending)
        self.assertEqual([call[0] for call in journal.calls], ["begin", "confirm"])
        self.assertEqual(journal.plans[0].module_id, "coffee_workshop")
        self.assertEqual(journal.plans[0].action_id, "claim_reward")
        names = task.clicked_names()
        self.assertEqual(names.count("领取奖励"), 1)
        self.assertEqual(names.count("退出"), 1)
        self.assertNotIn("跳过并退出", names)

    def test_claim_budget_gate_stops_before_starting(self):
        analyzer = queued_analyzer()
        task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 1,
             "Claim Coffee Reward": True, "Coffee Claim Budget": 10},
            analyzer=analyzer)
        task.queue(menu_page())
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 0)
        self.assertEqual(result["claimed"], 0)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(task.has_log("预算门控停止"))

    def test_claim_gate_rejects_insufficient_balance(self):
        task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 1,
             "Claim Coffee Reward": True, "Coffee Claim Budget": 40},
            analyzer=queued_analyzer())
        task.queue(claim_page(extra_texts=["5/300"]), claim_page(extra_texts=["5/300"]))
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.failures[0][1], "coffee_claim_gate_rejected")
        self.assertEqual(task.clicks, [])
        self.assertEqual(task._claim_journal_override.calls, [])

    def test_claim_unverified_marks_uncertain_and_no_retry(self):
        task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 1,
             "Claim Coffee Reward": True, "Coffee Claim Budget": 40,
             "Coffee Exit Timeout": 2},
            analyzer=queued_analyzer())
        task.queue(claim_page(extra_texts=["120/300"]), claim_page(extra_texts=["120/300"]))
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.failures[0][1], "coffee_claim_unverified")
        journal = task._claim_journal_override
        self.assertIsNotNone(journal.pending)

        # 再跑一次：先模拟结果不明后 pending 保留，确认只点过一次「领取奖励」且没有重试
        pending_calls = [call[0] for call in journal.calls]
        self.assertEqual(pending_calls, ["begin", "uncertain"])
        self.assertEqual(task.clicked_names().count("领取奖励"), 1)

    def test_skip_exit_prompt_with_consumption_is_rejected(self):
        task = FakeCoffeeTask({"Max Coffee Rounds": 1}, analyzer=queued_analyzer())
        task.queue(
            claim_page(),
            skip_dialog_page("是否消耗20点跳过奖励"),
        )
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.failures[0][1], "coffee_skip_prompt_rejected")
        self.assertEqual(task.clicked_names(), ["跳过并退出"])
        self.assertEqual(task.keys, [])

    def test_takeover_session_then_failed_page_exits_and_returns(self):
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Max Coffee Rounds": 1, "Main World Features": "main_world_key_h"},
            analyzer=analyzer)
        task.main_world_wait_results = [False, True]
        task.queue(
            make_page("session", observation=obs_step("step1", [0])),
            failed_page(),
            main_world_page(),
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["failures"], 1)
        self.assertTrue(result["returned_home"])
        self.assertEqual(task.clicked_names(), ["coffee_candidate_0_bean", "退出"])
        self.assertEqual(task.keys, ["space", "esc"])

    def test_takeover_claim_page_more_rounds_replays(self):
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask({"Max Coffee Rounds": 2}, analyzer=analyzer)
        task.queue(
            claim_page(),            # 接手旧的待领奖结算页，计 1 局
            make_page("session"),    # 点重新挑战 → 第 2 局
            claim_page(),
            skip_dialog_page(), menu_page(),
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 2)
        names = task.clicked_names()
        self.assertEqual(names.count("重新挑战"), 1)
        self.assertEqual(names.count("跳过并退出"), 1)
        self.assertEqual(result["returned_home"], True)

    def test_leave_at_settlement_stops_without_skip(self):
        task = FakeCoffeeTask(
            {"Max Coffee Rounds": 1, "Coffee Leave At Settlement": True},
            analyzer=queued_analyzer())
        task.queue(claim_page())
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 1)
        self.assertFalse(result["returned_home"])
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])

    def test_unknown_page_fails_without_input(self):
        task = FakeCoffeeTask({}, analyzer=queued_analyzer())
        task.queue(make_page("unknown"))
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.failures[0][1], "coffee_page_unknown")
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])

    def test_pending_journal_blocks_before_any_input(self):
        task = FakeCoffeeTask({}, analyzer=queued_analyzer())
        task._claim_journal_override.pending = object()
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        self.assertEqual(task.pages, [])

    def test_start_round_mode_switch_and_daily_lesson_check(self):
        task = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        task._entries = [entry_obs(1), entry_obs(0)]  # 先识别到峰值按钮，切换后日常按钮
        task.queue(
            menu_page(),              # _coffee_start_round 起始取帧
            menu_page(),              # _coffee_switch_mode 取帧（含「日常营业」页签）
            menu_page(),              # 切换后复核页面（含「理论与实践」/「开始制作」）
            make_page("session"),     # 点开始制作后等待进入制作画面
        )
        settings = task._coffee_settings()
        state = task._coffee_start_round(settings)
        self.assertEqual(state.page, "session")
        names = task.clicked_names()
        self.assertEqual(names[0], "日常营业")
        self.assertEqual(names[1], "开始制作")
        self.assertTrue(task.has_log("切换到目标模式"))

        # 日常模式未识别到「理论与实践」→ 失败取证，不点「开始制作」
        task2 = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        task2._entries = [entry_obs(0)]
        task2.queue(menu_page(with_lesson=False), menu_page(with_lesson=False))
        with self.assertRaises(TaskDisabledException):
            task2._coffee_start_round(task2._coffee_settings())
        self.assertEqual(task2.failures[0][1], "coffee_daily_lesson_missing")
        self.assertEqual(task2.clicks, [])

    def test_start_round_entry_failures_and_timeout(self):
        task = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        task.queue(make_page("unknown"))
        with self.assertRaises(TaskDisabledException):
            task._coffee_start_round(task._coffee_settings())
        self.assertEqual(task.failures[0][1], "coffee_start_not_menu")

        no_title = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        no_title._entries = [entry_obs(0, title_ok=False, button_ok=False)]
        no_title.queue(menu_page())
        with self.assertRaises(TaskDisabledException):
            no_title._coffee_start_round(no_title._coffee_settings())
        self.assertEqual(no_title.failures[0][1], "coffee_menu_title_missing")

        no_button = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        no_button._entries = [entry_obs(0, title_ok=True, button_ok=False)]
        no_button.queue(menu_page())
        with self.assertRaises(TaskDisabledException):
            no_button._coffee_start_round(no_button._coffee_settings())
        self.assertEqual(no_button.failures[0][1], "coffee_menu_start_button_missing")
        self.assertEqual(no_button.clicked_names(), [])

        timeout_task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Coffee Start Timeout": 1.0}, analyzer=queued_analyzer())
        timeout_task._entries = [entry_obs(0)]
        timeout_task.queue(menu_page(), menu_page(with_start=False))
        timeout_task._default_page = make_page("unknown")
        with self.assertRaises(TaskDisabledException):
            timeout_task._coffee_start_round(timeout_task._coffee_settings())
        self.assertEqual(timeout_task.failures[0][1], "coffee_start_timeout")
        self.assertEqual(timeout_task.clicked_names(), ["开始制作"])

    def test_start_button_falls_back_to_upstream_coordinate(self):
        task = FakeCoffeeTask({"Coffee Mode": "daily"}, analyzer=queued_analyzer())
        task._entries = [entry_obs(0)]
        task.queue(menu_page(with_start=False), make_page("session"))
        state = task._coffee_start_round(task._coffee_settings())
        self.assertEqual(state.page, "session")
        self.assertEqual(task.clicks, [{"name": "coffee_start_button_fallback", "down_time": 0.05,
                                        "after_sleep": 1.0}])
        rel_x, rel_y = CFG.relative_point(CFG.entry.click)
        box = task.box_requests[-1]
        self.assertAlmostEqual(box.x + box.width / 2, rel_x, places=6)
        self.assertAlmostEqual(box.y + box.height / 2, rel_y, places=6)

    def test_session_does_not_reclick_same_candidate_and_requires_categories(self):
        analyzer = queued_analyzer(
            obs_step("step1", [], markers=[False] * 6),   # 缺少必需 bean：等待
            obs_step("step1", [1]),                       # 匹配到酒香型
            obs_step("step1", [1]),                       # 仍未确认点亮：本步骤不再重点
            obs_end(),
            marker_lit_result=False)
        task = FakeCoffeeTask(analyzer=analyzer)
        self.assertEqual(task._coffee_play_session(), "end")
        candidate_boxes = [b for b in task.box_requests if b.name.startswith("coffee_candidate")]
        self.assertEqual([b.name for b in candidate_boxes], ["coffee_candidate_1_bean"])
        self.assertEqual(task.keys, [])
        self.assertTrue(task.has_log("不重复点击同一候选"))
        self.assertTrue(all(value is None for value in analyzer.skip_actions))

    def test_session_start_and_transition_timeouts(self):
        analyzer = FakeAnalyzer(observations=[obs_none] * 500)
        task = FakeCoffeeTask({"Coffee Start Timeout": 1.0}, analyzer=analyzer)
        with self.assertRaises(TaskDisabledException):
            task._coffee_play_session()
        self.assertEqual(task.failures[0][1], "coffee_session_start_timeout")

        # 推进 step1 后目标步骤迟迟不切换 → 过渡超时
        analyzer2 = FakeAnalyzer(
            observations=[obs_step("step1", [0], markers=[True] + [False] * 5)] + [obs_step("step1", [0], markers=[True] + [False] * 5)] * 500,
            marker_lit_result=True)
        task2 = FakeCoffeeTask({"Coffee Start Timeout": 5.0}, analyzer=analyzer2)
        with self.assertRaises(TaskDisabledException):
            task2._coffee_play_session()
        self.assertEqual(task2.failures[0][1], "coffee_session_transition_timeout")
        self.assertEqual(task2.keys.count("space"), 1)
        self.assertIn("step1", analyzer2.skip_actions)

    def test_hold_step_presses_and_releases_space(self):
        step3 = CFG.step_by_name("step3")
        control = step3.fire_control
        analyzer = FakeAnalyzer()
        analyzer.fire_targets = [control.bar.y + 300]
        analyzer.fire_fills = [None, control.bar.y + 320, control.bar.y + 280]
        task = FakeCoffeeTask(analyzer=analyzer)
        frame = np.zeros((FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8)
        self.assertTrue(task._coffee_run_hold_step(step3, frame))
        self.assertEqual(task.key_downs, ["space"])
        self.assertEqual(task.key_ups, ["space"])
        self.assertEqual(len(analyzer.fire_fills), 0)
        self.assertTrue(task.has_log("松开"))

        # 无火候线时不按键，返回 False
        analyzer2 = FakeAnalyzer()
        analyzer2.fire_targets = [None]
        task2 = FakeCoffeeTask(analyzer=analyzer2)
        self.assertFalse(task2._coffee_run_hold_step(step3, frame))
        self.assertEqual(task2.key_downs, [])

        # 超时仍按上限松开
        analyzer3 = FakeAnalyzer()
        analyzer3.fire_targets = [control.bar.y + 300]
        analyzer3.fire_fills = [lambda: None] * 1000
        task3 = FakeCoffeeTask(analyzer=analyzer3)
        self.assertTrue(task3._coffee_run_hold_step(step3, frame))
        self.assertEqual(task3.key_downs, ["space"])
        self.assertEqual(task3.key_ups, ["space"])
        self.assertTrue(task3.has_log("按超时松开"))

    def test_timing_step_presses_space_when_arrow_inside_block(self):
        step4 = CFG.step_by_name("step4")
        control = step4.timing_control
        block = (control.bar.y + 200, control.bar.y + 260)
        analyzer = FakeAnalyzer()
        analyzer.sig_scores = [999, 999, 999, 0, 0]
        analyzer.color_blocks = [block, block, block, None, None]
        analyzer.arrow_ys = [control.bar.y + 230, control.bar.y + 230, control.bar.y + 230, None, None]
        task = FakeCoffeeTask(analyzer=analyzer)
        self.assertTrue(task._coffee_run_timing_step(step4))
        self.assertEqual(task.keys, ["space"])
        self.assertTrue(task.has_log("命中色块"))

        # 步骤特征未命中阈值达到 signature_miss_frames 后结束，不按键
        analyzer2 = FakeAnalyzer()
        analyzer2.sig_scores = [0, 0]
        task2 = FakeCoffeeTask(analyzer=analyzer2)
        self.assertTrue(task2._coffee_run_timing_step(step4))
        self.assertEqual(task2.keys, [])
        self.assertTrue(task2.has_log("牛奶打发结束"))

        # 长时间无箭头/色块 → 超时失败取证
        analyzer3 = FakeAnalyzer()
        analyzer3.sig_scores = [999] * 10000
        analyzer3.color_blocks = [None] * 10000
        analyzer3.arrow_ys = [None] * 10000
        task3 = FakeCoffeeTask(analyzer=analyzer3)
        with self.assertRaises(TaskDisabledException):
            task3._coffee_run_timing_step(step4)
        self.assertEqual(task3.failures[0][1], "coffee_timing_timeout")

    def test_arrival_walks_small_steps_then_fails(self):
        task = FakeCoffeeTask(
            {"Coffee Arrival Timeout": 2.0, "Coffee Arrival Settle Seconds": 0.001,
             "Coffee Approach Steps": 2, "Coffee Approach Step Seconds": 0.25},
            analyzer=queued_analyzer())
        task.queue(
            make_page("main_world"),   # 传送/加载阶段（Settle 内不按 W）
            make_page("main_world"),   # 第 1 次 W 靠近
            make_page("main_world"),   # 第 2 次 W 靠近
            prompt_page(),             # 出现「F 咖啡工坊」
            menu_page(),               # 按 F 后进入营业菜单
        )
        state = task._coffee_wait_arrival()
        self.assertEqual(state.page, "menu")
        # 两次小步 W（按下/松开）靠近后识别到 F 提示，按 F 进入营业菜单
        self.assertEqual(task.key_downs, ["w", "w"])
        self.assertEqual(task.key_ups, ["w", "w"])
        self.assertEqual(task.keys, ["f"])

        failing = FakeCoffeeTask(
            {"Coffee Arrival Timeout": 1.0, "Coffee Arrival Settle Seconds": 0.001,
             "Coffee Approach Steps": 1, "Coffee Approach Step Seconds": 0.25},
            analyzer=queued_analyzer())
        failing.queue(*([make_page("main_world")] * 4))
        with self.assertRaises(TaskDisabledException):
            failing._coffee_wait_arrival()
        self.assertEqual(failing.failures[0][1], "coffee_nav_arrival_failed")

    def test_leave_to_main_world_retries_escape_then_fails(self):
        features = {"Main World Features": "main_world_key_h"}
        task = FakeCoffeeTask(features, analyzer=queued_analyzer())
        task.main_world_wait_results = [False, False, True]
        self.assertTrue(task._coffee_leave_to_main_world())
        self.assertEqual(task.keys, ["esc", "esc"])

        failing = FakeCoffeeTask(features, analyzer=queued_analyzer())
        failing.main_world_wait_results = [False] * 10
        with self.assertRaises(TaskDisabledException):
            failing._coffee_leave_to_main_world()
        self.assertEqual(failing.failures[0][1], "coffee_return_main_world_failed")
        self.assertEqual(failing.keys, ["esc"] * 4)

    def test_score_target_15000_stops_early_and_max_tracks_best(self):
        score_16500 = make_page("score", [
            B(rules.SETTLEMENT_COMPLETE, 800, 200, 200, 50),
            B("经营评分：16,500", 800, 320, 240, 36),
            B("完成订单数量：5", 800, 380, 220, 36),
            B(rules.SETTLEMENT_CLICK_CONTINUE, 1000, 1300, 300, 36),
        ])
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 3, "Coffee Score Target": "15000"},
            analyzer=analyzer)
        task.queue(
            menu_page(), menu_page(), make_page("session"),
            score_16500,
            claim_page(),
            skip_dialog_page(), menu_page(),
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["last_score"], 16500)
        self.assertEqual(result["best_score"], 16500)
        self.assertEqual(result["orders_completed"], 5)
        self.assertTrue(result["target_reached"])
        self.assertIn("已达标", result["summary"])
        self.assertNotIn("重新挑战", task.clicked_names())
        self.assertIn("跳过并退出", task.clicked_names())

        # max（冲最高分）模式跑满局数并记录最高分
        score_12000 = make_page("score", [
            B(rules.SETTLEMENT_COMPLETE, 800, 200, 200, 50),
            B("经营评分：12000", 800, 320, 240, 36),
            B(rules.SETTLEMENT_CLICK_CONTINUE, 1000, 1300, 300, 36),
        ])
        score_26000 = make_page("score", [
            B(rules.SETTLEMENT_COMPLETE, 800, 200, 200, 50),
            B("经营评分：26000", 800, 320, 240, 36),
            B(rules.SETTLEMENT_CLICK_CONTINUE, 1000, 1300, 300, 36),
        ])
        analyzer_max = queued_analyzer(
            obs_step("step1", [0]), obs_end(), obs_step("step1", [0]), obs_end())
        task_max = FakeCoffeeTask(
            {"Coffee Mode": "daily", "Max Coffee Rounds": 2, "Coffee Score Target": "max"},
            analyzer=analyzer_max)
        task_max.queue(
            menu_page(), menu_page(), make_page("session"),
            score_12000, claim_page(),
            make_page("session"),
            score_26000, claim_page(),
            skip_dialog_page(), menu_page(),
        )
        result_max = task_max._run_coffee_workshop()
        self.assertEqual(result_max["rounds"], 2)
        self.assertEqual(result_max["scores"], [12000, 26000])
        self.assertEqual(result_max["best_score"], 26000)
        self.assertFalse(result_max["target_reached"])

    def test_claim_mode_three_states_skip_stay_and_claim_budget_fallback(self):
        # stay 三态：停在结算页不跳过
        task_stay = FakeCoffeeTask(
            {"Max Coffee Rounds": 1, "Coffee Claim Mode": "stay"},
            analyzer=queued_analyzer())
        task_stay.queue(claim_page())
        res_stay = task_stay._run_coffee_workshop()
        self.assertEqual(res_stay["claim_mode"], "stay")
        self.assertFalse(res_stay["returned_home"])
        self.assertEqual(task_stay.clicks, [])

        # claim 三态但预算为 0：降级到 skip，不点领取奖励
        task_zero = FakeCoffeeTask(
            {"Max Coffee Rounds": 1, "Coffee Claim Mode": "claim", "Coffee Claim Budget": 0},
            analyzer=queued_analyzer())
        task_zero.queue(claim_page(), skip_dialog_page(), menu_page())
        res_zero = task_zero._run_coffee_workshop()
        self.assertEqual(res_zero["claim_mode"], "skip")
        self.assertEqual(res_zero["claimed"], 0)
        self.assertIn("跳过并退出", task_zero.clicked_names())
        self.assertNotIn("领取奖励", task_zero.clicked_names())

    def test_milk_yellow_mash_and_latency_compensation(self):
        step4 = CFG.step_by_name("step4")
        control = step4.timing_control
        # 在黄区色块内放置纯黄色 HSV 像素（BGR=(0, 230, 255) → H=27, S=255, V=255）
        yellow_frame = np.zeros((FRAME_SIZE[1], FRAME_SIZE[0], 3), dtype=np.uint8)
        bar = control.bar
        yellow_frame[bar.y + 200:bar.y + 260, bar.x:bar.x + bar.w] = (0, 230, 255)
        analyzer_y = FakeAnalyzer()
        analyzer_y.sig_scores = [999, 999, 999, 0, 0]
        # 返回 None 证明走的是 HSV 黄区检测而非亮度回退
        analyzer_y.color_blocks = [None] * 10
        analyzer_y.arrow_ys = [bar.y + 230, bar.y + 230, bar.y + 230, None, None]
        task_mash = FakeCoffeeTask(
            {"Coffee Milk Mode": "yellow_mash", "Coffee Milk Mash Interval": 0.03},
            analyzer=analyzer_y)
        task_mash.session_frame = yellow_frame
        # 每帧步进 0.05s 让连打间隔满足
        orig_sleep = task_mash._coffee_sleep
        task_mash._coffee_sleep = lambda s: orig_sleep(max(s, 0.05))
        self.assertTrue(task_mash._coffee_run_timing_step(step4))
        self.assertEqual(len(task_mash.keys), 3)
        self.assertTrue(task_mash.has_log("yellow_mash"))

        # 延迟补偿：箭头从区外高速移向黄区 → 提前按 Space
        block = (bar.y + 200, bar.y + 260)
        analyzer_c = FakeAnalyzer()
        analyzer_c.sig_scores = [999, 999, 0, 0]
        analyzer_c.color_blocks = [block, block]
        # 第 1 帧 y=290，0.05s 后 y=275 → 速度 -300px/s，补偿 100ms 预测 y=245 进入 [196, 264]
        analyzer_c.arrow_ys = [bar.y + 290, bar.y + 275]
        task_comp = FakeCoffeeTask(
            {"Coffee Milk Mode": "yellow_tap_comp", "Coffee Milk Mash Interval": 0.05,
             "Coffee Milk Latency Ms": 100},
            analyzer=analyzer_c)
        orig_sleep_c = task_comp._coffee_sleep
        task_comp._coffee_sleep = lambda s: orig_sleep_c(max(s, 0.05))
        self.assertTrue(task_comp._coffee_run_timing_step(step4))
        self.assertEqual(task_comp.keys, ["space"])
        self.assertTrue(task_comp.has_log("yellow_tap_comp_pred"))

    def test_order_preread_caches_during_step4_and_hits_in_next_step1(self):
        step3 = CFG.step_by_name("step3")
        control = step3.fire_control
        preread_match = match_for("step1", 0, slot_index=0)
        analyzer = FakeAnalyzer(
            observations=[
                obs_step("step1", [0], markers=[True] + [False] * 5),  # 第 1 杯正常完成
                obs_step("step3"),                                     # step3 触发换单预读
                obs_step("step1", [], markers=[False] * 6),            # 第 2 杯过渡期正常槽缺失
                obs_end(),
            ],
            marker_lit_result=True,
        )
        analyzer.fire_targets = [control.bar.y + 300]
        analyzer.fire_fills = [control.bar.y + 280]
        next_row_calls = [0]

        def fake_next_row(frame, step):
            next_row_calls[0] += 1
            # 第 1 次（step3 预读）命中；第 2 次（step1 动画模糊）返回空，验证走缓存预读
            if next_row_calls[0] == 1:
                return (preread_match,)
            return ()

        analyzer.match_next_row_targets = fake_next_row
        task = FakeCoffeeTask(
            {"Coffee Order Preread": True, "Coffee Preread Window Seconds": 2.0},
            analyzer=analyzer)
        self.assertEqual(task._coffee_play_session(), "end")
        self.assertTrue(task.has_log("换单动画预读命中"))
        self.assertEqual(task._coffee_last_session_stats["preread_hits"], 1)
        self.assertEqual(task._coffee_last_session_stats["cups_attempted"], 2)

    def test_wrong_selection_redo_then_exhausted_counts_failed_cup(self):
        # 第 1 帧误选了索引 1（非目标 0）→ 取消重做；第 2 帧已纠正 → 正常推进
        analyzer = FakeAnalyzer(
            observations=[
                obs_step("step1", [0], markers=[True, True, False, False, False, False]),
                obs_step("step1", [0], markers=[True, False, False, False, False, False]),
                obs_end(),
            ],
            marker_lit_result=True,
        )
        task = FakeCoffeeTask({"Coffee Redo On Wrong": True, "Coffee Max Redo": 2}, analyzer=analyzer)
        self.assertEqual(task._coffee_play_session(), "end")
        self.assertEqual(task.clicked_names(), ["coffee_redo_deselect_1_bean"])
        self.assertEqual(task.keys, ["space"])
        self.assertEqual(task._coffee_last_session_stats["redos"], 1)
        self.assertEqual(task._coffee_last_session_stats["cups_failed"], 0)

        # 重做上限耗尽 → 计入失败杯数并推进
        analyzer_exhaust = FakeAnalyzer(
            observations=[
                obs_step("step1", [0], markers=[True, True, False, False, False, False]),
                obs_step("step1", [0], markers=[True, True, False, False, False, False]),
                obs_end(),
            ],
            marker_lit_result=True,
        )
        task_ex = FakeCoffeeTask(
            {"Coffee Redo On Wrong": True, "Coffee Max Redo": 1}, analyzer=analyzer_exhaust)
        self.assertEqual(task_ex._coffee_play_session(), "end")
        self.assertEqual(task_ex.clicked_names(), ["coffee_redo_deselect_1_bean"])
        self.assertEqual(task_ex._coffee_last_session_stats["redos"], 1)
        self.assertEqual(task_ex._coffee_last_session_stats["cups_failed"], 1)
        self.assertTrue(task_ex.has_log("计入失败杯数"))

    def test_wrong_order_ocr_page_clicks_redo_and_counts_failed_cup(self):
        wrong_page = make_page("unknown", [
            B("制作错误，请重做", 700, 420, 300, 40),
            B("重新制作", 900, 620, 160, 44),
        ])
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Max Coffee Rounds": 1, "Coffee Redo On Wrong": True, "Coffee Max Redo": 2},
            analyzer=analyzer)
        task.queue(
            wrong_page,
            make_page("session"),
            claim_page(),
            skip_dialog_page(), menu_page(),
        )
        result = task._run_coffee_workshop()
        self.assertIn("重新制作", task.clicked_names())
        self.assertEqual(result["redos"], 1)
        self.assertEqual(result["cups_failed"], 1)
        self.assertIn("失败杯数 1", result["summary"])

    def test_overflow_skips_early_at_city_trends_page(self):
        city_within = make_page("city", [
            B(rules.NAV_CITY_AFFAIRS, 900, 400, 160, 36),
            B("240/300", 2200, 50, 140, 36),
        ])
        task = FakeCoffeeTask({"Coffee Overflow Threshold": 240}, analyzer=queued_analyzer())
        task.queue(main_world_page(), esc_menu_page(), city_within)
        result = task._run_coffee_workshop()
        self.assertTrue(result["skipped"])
        self.assertEqual(result["skip_reason"], "overflow_threshold")
        self.assertEqual(result["overflow_threshold"], 240)
        self.assertEqual(result["balance"], 240)
        self.assertEqual(result["rounds"], 0)
        self.assertTrue(result["returned_home"])
        self.assertNotIn("万能事务", task.clicked_names())
        self.assertNotIn("开始制作", task.clicked_names())
        self.assertIn("空闲行程未超上限，已跳过", result["summary"])

    def test_overflow_continues_at_city_trends_when_above_threshold(self):
        city_above = make_page("city", [
            B(rules.NAV_CITY_AFFAIRS, 900, 400, 160, 36),
            B("260/300", 2200, 50, 140, 36),
        ])
        menu_above = menu_page()
        menu_above.boxes.append(B("260/300", 2200, 50, 140, 36))
        menu_above.texts.append("260/300")
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task = FakeCoffeeTask(
            {"Coffee Overflow Threshold": 240, "Max Coffee Rounds": 1},
            analyzer=analyzer)
        task.queue(
            main_world_page(), esc_menu_page(), city_above, affairs_page(), map_page(),
            prompt_page(), menu_above, menu_above, make_page("session"),
            claim_page(), skip_dialog_page(), menu_above,
        )
        result = task._run_coffee_workshop()
        self.assertFalse(result["skipped"])
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["balance"], 260)
        self.assertIn("开始制作", task.clicked_names())

    def test_overflow_skips_at_menu_and_stops_after_round_drops_to_limit(self):
        menu_low = menu_page()
        menu_low.boxes.append(B("200/300", 2200, 50, 140, 36))
        menu_low.texts.append("200/300")
        task_skip = FakeCoffeeTask(
            {"Coffee Overflow Threshold": 240, "Max Coffee Rounds": 2},
            analyzer=queued_analyzer())
        task_skip.queue(menu_low)
        res_skip = task_skip._run_coffee_workshop()
        self.assertTrue(res_skip["skipped"])
        self.assertEqual(res_skip["skip_reason"], "overflow_threshold")
        self.assertEqual(res_skip["balance"], 200)
        self.assertEqual(res_skip["rounds"], 0)
        self.assertNotIn("开始制作", task_skip.clicked_names())

        # 开局 260/300 > 240，打 1 局领奖后回到营业菜单 240/300 <= 240 → 自动停止
        menu_260 = menu_page()
        menu_260.boxes.append(B("260/300", 2200, 50, 140, 36))
        menu_260.texts.append("260/300")
        menu_240 = menu_page()
        menu_240.boxes.append(B("240/300", 2200, 50, 140, 36))
        menu_240.texts.append("240/300")
        analyzer = queued_analyzer(obs_step("step1", [0]), obs_end())
        task_stop = FakeCoffeeTask({
            "Coffee Overflow Threshold": 240,
            "Max Coffee Rounds": 3,
            "Claim Coffee Reward": True,
            "Coffee Claim Budget": 60,
        }, analyzer=analyzer)
        task_stop.queue(
            menu_260, menu_260, make_page("session"),
            claim_page(["260/300"]), claim_page(["260/300"]), receipt_page(),
            menu_240,
        )
        res_stop = task_stop._run_coffee_workshop()
        self.assertFalse(res_stop["skipped"])
        self.assertEqual(res_stop["skip_reason"], "overflow_threshold")
        self.assertEqual(res_stop["rounds"], 1)
        self.assertEqual(res_stop["claimed"], 1)
        self.assertEqual(res_stop["balance"], 240)
        self.assertIn("已降至防溢出上限内", res_stop["summary"])

    def test_overflow_menu_balance_unreadable_fails_without_start(self):
        task = FakeCoffeeTask(
            {"Coffee Overflow Threshold": 240, "Max Coffee Rounds": 1},
            analyzer=queued_analyzer())
        task.queue(menu_page())  # 菜单不含 N/300 读数
        with self.assertRaises(TaskDisabledException):
            task._run_coffee_workshop()
        self.assertEqual(task.failures[0][1], "coffee_overflow_balance_unreadable")
        self.assertNotIn("开始制作", task.clicked_names())

    def test_cup_failure_stats_from_hold_timeout_and_failed_page(self):
        step3 = CFG.step_by_name("step3")
        control = step3.fire_control
        analyzer = FakeAnalyzer(observations=[obs_step("step3"), obs_end()])
        analyzer.fire_targets = [control.bar.y + 300]
        analyzer.fire_fills = [lambda: None] * 1000
        task = FakeCoffeeTask({"Max Coffee Rounds": 1}, analyzer=analyzer)
        task.queue(
            make_page("session"),
            failed_page(),
            menu_page(),
        )
        result = task._run_coffee_workshop()
        self.assertEqual(result["failures"], 1)
        # step3 超时已记 1 个失败杯，结算页 failed 不重复计数
        self.assertEqual(result["cups_failed"], 1)
        self.assertIn("失败杯数 1", result["summary"])


class TaskShellTest(unittest.TestCase):
    @staticmethod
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

    def make_shell(self):
        with mock.patch.object(BaseTask, "__init__", self.fake_base_init):
            return CoffeeWorkshopFlowTask()

    def test_metadata_defaults_and_gates(self):
        task = self.make_shell()
        self.assertEqual(task.name, "咖啡工坊（流程）")
        self.assertNotIn("\n", task.description)
        columns = sum(1 if ord(char) < 128 else 2 for char in task.description)
        self.assertLessEqual(columns, 34)
        icon_path = Path(task.icon)
        self.assertTrue(icon_path.is_file(), task.icon)
        self.assertEqual(icon_path.suffix, ".svg")
        self.assertEqual(task.group_name, "活动")
        self.assertIs(task.visible, False)
        for key in ("启用咖啡工坊", "营业模式", "最多营业局数", "结算处理", "领奖行程预算",
                    "空闲行程防溢出上限", "牛奶打发模式"):
            self.assertIn(key, task.default_config)
            self.assertIn(key, task.config_description)
        self.assertIs(task.default_config["启用咖啡工坊"], False)
        self.assertEqual(task.default_config["结算处理"], "跳过不领奖")
        self.assertEqual(task.default_config["领奖行程预算"], 0)
        self.assertEqual(task.default_config["空闲行程防溢出上限"], 0)

    def test_run_admin_gate_and_disabled_switch(self):
        logs = []
        task = self.make_shell()
        task.config = {}
        task.log_info = lambda message, *args, **kwargs: logs.append(str(message))
        attach_calls = []
        task._attach_game = lambda: attach_calls.append("attach")
        with mock.patch.object(coffee_flow, "is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as raised:
                task.run()
        self.assertIn("管理员", str(raised.exception))
        self.assertEqual(attach_calls, [])

        logs.clear()
        with mock.patch.object(coffee_flow, "is_admin", return_value=True):
            self.assertIsNone(task.run())
        self.assertTrue(any("Run Coffee Workshop=False" in line for line in logs))
        self.assertEqual(attach_calls, [])

    def test_run_enabled_attaches_and_delegates(self):
        logs = []
        calls = []
        task = self.make_shell()
        task.config = {"Run Coffee Workshop": True}
        task.log_info = lambda message, *args, **kwargs: logs.append(str(message))
        task._assert_claim_journal_clear = lambda: calls.append("journal")
        task._attach_game = lambda: calls.append("attach")
        task._run_coffee_workshop = lambda: (calls.append("run"), {"summary": "咖啡工坊：完成"})[1]
        with mock.patch.object(coffee_flow, "is_admin", return_value=True):
            result = task.run()
        self.assertEqual(calls, ["journal", "attach", "run"])
        self.assertEqual(result["summary"], "咖啡工坊：完成")
        self.assertTrue(any("咖啡工坊流程结束" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
