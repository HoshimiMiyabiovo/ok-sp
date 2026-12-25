"""红藤秘弈流程层（tasks/vine_flow.py）离线测试：合成帧 + 假 OCR + 假点击状态机。

不连真实窗口、不向真实游戏发输入；所有帧是 1920x1080 合成牌桌，点击/按键只进 FakeVineTask 记录。
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask, Box, TaskDisabledException

from tasks import vine_rules
from tasks.vine_flow import (
    VINE_CONFIG_DESCRIPTION,
    VINE_DEFAULT_CONFIG,
    ScarletGambitFlowTask,
    VineFlowMixin,
    VineStop,
)

SUIT_COLORS = {"M": (0, 255, 255), "R": (0, 0, 255), "S": (255, 0, 0), "F": (0, 255, 0)}
_ACTIVE_PATCHES = []


def B(name, x, y, w=40, h=20):
    return Box(x, y, w, h, 1.0, name)


def load_raw_templates():
    out = {}
    for path in sorted(vine_rules.VINE_TEMPLATES_DIR.glob("*.png")):
        rank = path.stem.split("_")[0].upper()
        image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if image is not None:
            out.setdefault(rank, []).append(image)
    return out


TEMPLATES = load_raw_templates()


def build_frame(cards, pitch=110, left0=400, top=800, raised=()):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    lefts = [left0 + round(i * pitch) for i in range(len(cards))]
    tops = [top - (40 if i in raised else 0) for i in range(len(cards))]
    for left, card_top in zip(lefts, tops):
        frame[card_top:card_top + 260, left:left + 110] = 255
    for i, (card, left, card_top) in enumerate(zip(cards, lefts, tops)):
        glyph = TEMPLATES[card[0]][i % len(TEMPLATES[card[0]])]
        region = frame[card_top + 6:card_top + 46, left + 6:left + 42]
        region[glyph > 0] = 0
    for card, left, card_top in zip(cards, lefts, tops):
        frame[card_top + 55:card_top + 130, left + 20:left + 90] = SUIT_COLORS[card[1]]
    return frame


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.05, float(seconds or 0.05))


class RecordingJournal:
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
        if self.pending is not None:
            self.pending.uncertain = str(reason)


class FakeVineTask(VineFlowMixin):
    """绕过 BaseTask.__init__：靠回调脚本化页面/点击/按键/帧。"""

    def __init__(self, config=None, frame=None, boxes=None, state_file=None):
        self.config = dict(config or {})
        if state_file:
            self.config["State File"] = state_file
        self.logs = []
        self.calls = []
        self.clicks = []
        self.keys = []
        self.steps = []
        self.sleeps = []
        self.turns = []
        self.shots = []
        self.find_one_calls = []
        self.features = {}
        self.feature_boxes = {}
        self._frame = frame
        self._boxes = list(boxes or [])
        self.main_world = True
        self.on_frame = None
        self.on_click = None
        self.on_key = None
        self.on_step = None
        self.journal = RecordingJournal()
        self._claim_journal_override = self.journal
        self.clock = FakeClock()
        self._clock_patch = mock.patch("tasks.vine_flow.time.time", self.clock.time)
        self._clock_patch.start()
        _ACTIVE_PATCHES.append(self._clock_patch)

    # ---- 基础工具 ----

    def _cfg_bool(self, key, default):
        value = self.config.get(key)
        if isinstance(value, bool):
            return value
        if value is None or value == "":
            return default
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")

    def _cfg_int(self, key, default):
        try:
            return int(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key, default):
        try:
            return float(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        try:
            self.logs.append(str(message) % args if args else str(message))
        except (TypeError, ValueError):
            self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    def _foreground_frame(self):
        if self.on_frame is not None:
            self.on_frame(self)

    def ocr(self, match=None, log=False, frame=None, **kwargs):
        if match is not None:
            return []
        return list(self._boxes)

    def find_one(self, feature_name=None, threshold=0.0, frame=None, template=None, **kwargs):
        self.find_one_calls.append(feature_name)
        if template is not None and frame is not None:
            result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
            result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
            _, best, _, loc = cv2.minMaxLoc(result)
            if best >= max(float(threshold), 0.0):
                return Box(loc[0], loc[1], template.shape[1], template.shape[0],
                           float(best), feature_name or "")
            return None
        return self.feature_boxes.get(feature_name)

    def feature_exists(self, feature_name):
        return feature_name in self.features

    def box_of_screen(self, x, y, width=0.0, height=0.0, name=None, **kwargs):
        frame = self._frame
        if frame is not None:
            screen_h, screen_w = frame.shape[:2]
        else:
            screen_w, screen_h = 1920, 1080
        w = max(2, int(round(width * screen_w)))
        h = max(2, int(round(height * screen_h)))
        cx, cy = int(round(x * screen_w)), int(round(y * screen_h))
        return Box(cx - w // 2, cy - h // 2, w, h, 1.0, name or "")

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
              down_time=0.02, after_sleep=0, key="left", hcenter=False, vcenter=False):
        if hasattr(x, "name") and hasattr(x, "x"):
            box = x
            name = box.name
            cx = round(box.x + box.width / 2)
            cy = round(box.y + box.height / 2)
        else:
            cx, cy = x, y
        self.clicks.append((name, cx, cy))
        if self.on_click is not None:
            self.on_click(self, name, cx, cy)

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        self.keys.append(key)
        if self.on_key is not None:
            self.on_key(self, key)

    def _vine_step_key(self, key, seconds):
        self.steps.append(key)
        if self.on_step is not None:
            self.on_step(self, key)

    def _ensure_foreground(self):
        return None

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)
        self.clock.sleep(seconds)

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", 15)

    def _attach_game(self):
        self.calls.append(("attach",))

    def _ensure_main_world(self, task_label="任务", screenshot_name="not_main_world"):
        if not self.main_world:
            self._fail_with_evidence(f"{task_label}不在主世界", screenshot_name)

    def _is_main_world(self):
        return self.main_world

    def _main_world_features(self):
        return ["hud"] if self.main_world else []

    def _wait_main_world(self, timeout):
        return self.main_world

    def _assert_claim_journal_clear(self):
        self.journal.assert_clear()

    def _begin_claim(self, module_id, action_id, expected_page, target_key, expected_effect):
        plan = SimpleNamespace(module_id=module_id, action_id=action_id,
                               expected_page=expected_page, target_key=target_key,
                               expected_effect=expected_effect, mutating=True)
        self.calls.append(("begin", module_id, action_id))
        return self.journal.begin(plan)

    def _confirm_claim(self, token, evidence):
        self.calls.append(("confirm", evidence))
        self.journal.confirm(token, evidence)

    def _mark_claim_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))
        self.journal.mark_uncertain(token, reason)

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.calls.append(("fail", reason, screenshot_name))
        raise TaskDisabledException(reason)

    def screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
        self.shots.append(name)

    def move_mouse_relative(self, dx, dy=0):
        self.turns.append((int(dx), int(dy)))
        return True


def table_boxes(round_text="1/4", me=0, opp=500, plays=3, discards=3, hand="8/8",
                sort_text="点数"):
    return [
        B(f"回合 {round_text}", 900, 40, 100, 24),
        B(f"我方 {me}", 1000, 90, 90, 24),
        B(f"对方 {opp}", 1500, 90, 100, 24),
        B(f"剩余出牌次数 {plays}", 700, 450, 150, 24),
        B(f"弃牌次数 {discards}", 420, 450, 130, 24),
        B(sort_text, 60, 400, 50, 24),
        B("出牌", 900, 930, 90, 40),
        B("弃牌", 500, 930, 90, 40),
        B(hand, 930, 1000, 50, 24),
    ]


SHOP_GRID = ((857, 476), (1397, 476), (857, 698), (1397, 698))


def shop_boxes(money=37, knower="1/5", seal="0/2", offers=(), include_next=True,
               include_refresh=True, include_money=True):
    boxes = [B("桌边服务", 900, 40, 120, 30),
             B(f"知情者{knower}", 100, 600, 140, 30),
             B(f"火漆印章{seal}", 100, 650, 160, 30)]
    if include_money:
        boxes.append(B(f"秘密线索 {money}", 200, 40, 160, 30))
    if include_refresh:
        boxes.append(B("更换", 720, 950, 60, 40))
    if include_next:
        boxes.append(B("下一回合", 1180, 950, 100, 40))
    for name, cost, slot, desc in offers:
        gx, gy = SHOP_GRID[slot]
        boxes += [B(name, gx - 211 - 20, gy - 167 - 10, 40, 20),
                  B(desc, gx - 250, gy - 100, 160, 20),
                  B(f"{cost}|购买", gx - 30, gy - 10, 60, 20)]
    return boxes


class VineFlowTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.join(tempfile.gettempdir(),
                                f"oksp_vine_flow_{os.getpid()}_{time.time_ns()}")
        os.makedirs(self.tmp)
        self.state_file = os.path.join(self.tmp, "vine-state.json")

    def tearDown(self):
        while _ACTIVE_PATCHES:
            _ACTIVE_PATCHES.pop().stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_task(self, config=None, **kwargs):
        merged = {"State File": self.state_file}
        merged.update(config or {})
        return FakeVineTask(merged, **kwargs)

    def load_state(self):
        with open(self.state_file, encoding="utf-8") as handle:
            return json.load(handle)

    def assert_failed(self, task, name):
        self.assertTrue(any(call[0] == "fail" and call[2] == name for call in task.calls),
                        f"未记录失败取证 {name}: {task.calls}")

    @staticmethod
    def _card_click_handler(task, cards):
        def on_click(t, name, cx, cy):
            if name.startswith("vine_card_"):
                index = int(name.split("_")[-1])
                if index in t.raised:
                    t.raised.remove(index)
                else:
                    t.raised.add(index)
                t._frame = build_frame(cards, raised=[i - 1 for i in t.raised])
            elif name in ("出牌", "弃牌"):
                t.action_clicked = (name, cx, cy)
        return on_click


class ConfigAndTaskUiTest(VineFlowTestBase):
    def test_config_defaults_and_description_coverage(self):
        self.assertEqual(set(VINE_DEFAULT_CONFIG), set(VINE_CONFIG_DESCRIPTION))
        self.assertFalse(VINE_DEFAULT_CONFIG["Run Vine Gambit"])
        self.assertFalse(VINE_DEFAULT_CONFIG["Claim Rewards"])
        self.assertEqual(VINE_DEFAULT_CONFIG["Max Claim Count"], 0)
        self.assertEqual(VINE_DEFAULT_CONFIG["Max Games"], 1)
        self.assertEqual(VINE_DEFAULT_CONFIG["Strategy"], "classic")
        self.assertEqual(VINE_DEFAULT_CONFIG["Progress Mode"], "advance")
        self.assertFalse(VINE_DEFAULT_CONFIG["Only Advise"])
        self.assertTrue(VINE_DEFAULT_CONFIG["Auto Navigate"])
        self.assertTrue(VINE_DEFAULT_CONFIG["Auto Retry On Fail"])
        self.assertIn("不刷新", VINE_CONFIG_DESCRIPTION["Strategy"] + "".join(
            VINE_CONFIG_DESCRIPTION.values()))

    def test_task_class_metadata_and_gate(self):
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
            task = ScarletGambitFlowTask()
        self.assertEqual(task.name, "红藤秘弈")
        self.assertLessEqual(sum(2 if ord(ch) > 127 else 1 for ch in task.description), 34)
        self.assertEqual(task.icon, "layers")
        self.assertEqual(task.group_name, "活动")
        self.assertFalse(task.visible)
        self.assertFalse(task.live_verified)
        for key in ("启用红藤秘弈", "打牌策略", "关卡模式", "最多局数", "仅输出建议（不操作）",
                    "失败自动重开", "领取奖励", "最多领取份数", "领奖倍率", "预留行程"):
            self.assertIn(key, task.default_config)
            self.assertIn(key, task.config_description)
        self.assertFalse(task.default_config["启用红藤秘弈"])
        self.assertFalse(task.default_config["领取奖励"])

    def test_run_disabled_skips_without_input(self):
        task = self.make_task({"State File": self.state_file})
        with mock.patch("tasks.vine_flow.is_admin", return_value=True):
            task.run()
        self.assertTrue(task.has_log("Run Vine Gambit=False"))
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        self.assertFalse(any(call[0] == "attach" for call in task.calls))

    def test_configured_point_parses_only_valid_fractions(self):
        task = self.make_task({"Role Next Arrow Point": "0.96, 0.49"})
        self.assertEqual(task._configured_point("Role Next Arrow Point"), (0.96, 0.49))
        task.config["Role Next Arrow Point"] = "1.2,0.5"
        self.assertIsNone(task._configured_point("Role Next Arrow Point"))
        task.config["Role Next Arrow Point"] = "bad"
        self.assertIsNone(task._configured_point("Role Next Arrow Point"))
        task.config["Role Next Arrow Point"] = ""
        self.assertIsNone(task._configured_point("Role Next Arrow Point"))


class NavigationTest(VineFlowTestBase):
    def _nav_task(self, start_state="world"):
        task = self.make_task(frame=np.zeros((1080, 1920, 3), dtype=np.uint8))
        task.state = start_state
        task.nav_steps = 0

        def set_page(t, state):
            t.state = state
            if state == "esc_menu":
                t._boxes = [B("城中大事", 400, 470), B("城中动向", 470, 330, 80, 24)]
            elif state == "city":
                t._boxes = [B("万能事务", 540, 200, 90, 26)]
            elif state == "affairs":
                t._boxes = [B("红藤秘弈", 410, 450, 90, 26)]
            elif state == "map":
                t._boxes = [B("快速移动", 950, 590, 100, 28)]
            elif state == "travel":
                t._boxes = []
                t.main_world = False
            elif state == "near":
                t._boxes = []
                t.main_world = True
            elif state == "prompt":
                t._boxes = [B("F", 932, 549, 26, 26),
                            B("红藤秘弈", 1053, 549, 92, 28)]
            elif state == "character":
                t._boxes = [B("已通关 1/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
                            B("挑战", 1650, 930, 80, 36)]

        def on_frame(t):
            if t.state == "travel":
                set_page(t, "near")

        def on_key(t, key):
            if key == "esc" and t.state == "world":
                set_page(t, "esc_menu")
            elif key == "f" and t.state == "prompt":
                set_page(t, "character")

        def on_click(t, name, cx, cy):
            if name == "城中动向":
                set_page(t, "city")
            elif name == "万能事务":
                set_page(t, "affairs")
            elif name == "红藤秘弈":
                set_page(t, "map")
            elif name == "快速移动":
                set_page(t, "travel")

        def on_step(t, key):
            if t.state == "near":
                t.nav_steps += 1
                if t.nav_steps >= 2:
                    set_page(t, "prompt")

        task._set_page = set_page
        task.on_frame = on_frame
        task.on_key = on_key
        task.on_click = on_click
        task.on_step = on_step
        set_page(task, start_state)
        return task

    def test_navigation_happy_path(self):
        task = self._nav_task()
        task._navigate_to_vine_table()
        self.assertEqual(task.keys, ["esc", "f"])
        self.assertEqual([name for name, _, _ in task.clicks],
                         ["城中动向", "万能事务", "红藤秘弈", "快速移动"])
        self.assertEqual(task.steps, ["w", "w"])
        self.assertEqual(task.state, "character")
        self.assertEqual(task.logs[0], "按 ESC 打开游戏菜单（第 1 次）")

    def test_esc_menu_missing_fails_with_evidence(self):
        task = self.make_task()
        task.on_key = lambda t, key: None
        with self.assertRaises(TaskDisabledException) as ctx:
            task._navigate_to_vine_table()
        self.assertIn("城中动向", str(ctx.exception))
        self.assert_failed(task, "vine_esc_menu_missing")
        self.assertEqual(task.keys, ["esc", "esc"])
        self.assertEqual(task.clicks, [])

    def test_missing_affairs_entry_fails_without_further_clicks(self):
        task = self._nav_task()
        task.on_key = lambda t, key: task._set_page(t, "esc_menu") if key == "esc" else None

        def on_click(t, name, cx, cy):
            if name == "城中动向":
                t.state = "city"
                t._boxes = []

        task.on_click = on_click
        with self.assertRaises(TaskDisabledException):
            task._navigate_to_vine_table()
        self.assert_failed(task, "vine_affairs_missing")
        self.assertEqual([name for name, _, _ in task.clicks], ["城中动向"])

    def test_approach_prompt_missing_fails_without_f_key(self):
        task = self._nav_task("near")
        task.config["Max Approach Steps"] = 2
        task.on_step = lambda t, key: None  # 一直走也没提示
        with self.assertRaises(TaskDisabledException):
            task._approach_vine_table()
        self.assert_failed(task, "vine_table_prompt_missing")
        self.assertEqual(task.steps, ["w", "w"])
        self.assertEqual(task.keys, [])


class CharacterSelectionTest(VineFlowTestBase):
    def _character_task(self, boxes, config=None):
        task = self.make_task(config)
        task._boxes = list(boxes)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task._load_or_init_state("")
        return task

    def test_partial_progress_challenges_and_starts(self):
        task = self._character_task([
            B("已通关 1/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)])

        def on_click(t, name, cx, cy):
            if name == "挑战":
                t._boxes = [B("开始竞秘", 1620, 960, 100, 36)]
            elif name == "开始竞秘":
                t._boxes = table_boxes()

        task.on_click = on_click
        task._select_character_page()
        self.assertEqual([name for name, _, _ in task.clicks], ["挑战", "开始竞秘"])
        self.assertEqual(task._role_id, "01")
        state = self.load_state()
        self.assertTrue(state["in_progress"])
        self.assertEqual(state["role_id"], "01")

    def test_full_progress_switches_role_skipping_full_roles(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)], {"Role Next Arrow Point": "0.96,0.49"})
        task.role2 = 0

        def on_click(t, name, cx, cy):
            if name == "vine_role_arrow_point":
                t.role2 += 1
                if t.role2 == 1:
                    t._boxes = [B("已通关 3/3", 180, 150, 140, 28),
                                B("02", 120, 200, 30, 30), B("挑战", 1650, 930, 80, 36)]
                else:
                    t._boxes = [B("已通关 0/3", 180, 150, 140, 28),
                                B("03", 120, 200, 30, 30), B("挑战", 1650, 930, 80, 36)]
            elif name == "挑战":
                t._boxes = [B("开始竞秘", 1620, 960, 100, 36)]
            elif name == "开始竞秘":
                t._boxes = table_boxes()

        task.on_click = on_click
        task._select_character_page()
        self.assertEqual([name for name, _, _ in task.clicks],
                         ["vine_role_arrow_point", "vine_role_arrow_point",
                          "挑战", "开始竞秘"])
        self.assertEqual(task.role2, 2)
        self.assertEqual(task._role_id, "03")
        self.assertEqual(task.clicks[0][1:], (1843, 529))

    def test_switching_into_locked_role_stops(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)], {"Role Next Arrow Point": "0.96,0.49"})
        task.on_click = lambda t, name, cx, cy: (
            setattr(t, "_boxes", [B("未解锁", 300, 400, 80, 30),
                                  B("解锁条件", 300, 440, 120, 30),
                                  B("已通关 0/3", 180, 150, 140, 28),
                                  B("02", 120, 200, 30, 30)])
            if name == "vine_role_arrow_point" else None)
        with self.assertRaises(VineStop) as ctx:
            task._select_character_page()
        self.assertIn("未解锁", ctx.exception.reason)
        self.assertEqual([name for name, _, _ in task.clicks], ["vine_role_arrow_point"])

    def test_repeat_mode_never_switches_role(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)], {"Progress Mode": "repeat"})

        def on_click(t, name, cx, cy):
            if name == "挑战":
                t._boxes = [B("开始竞秘", 1620, 960, 100, 36)]
            elif name == "开始竞秘":
                t._boxes = table_boxes()

        task.on_click = on_click
        task._select_character_page()
        self.assertEqual([name for name, _, _ in task.clicks], ["挑战", "开始竞秘"])
        self.assertTrue(task.has_log("重复当前关卡"))

    def test_missing_arrow_config_refuses_to_guess(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)])
        with self.assertRaises(TaskDisabledException):
            task._select_character_page()
        self.assert_failed(task, "vine_role_arrow_missing")
        self.assertEqual(task.clicks, [])

    def test_arrow_click_ineffective_retries_once_then_fails(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)], {"Role Next Arrow Point": "0.96,0.49"})
        task.on_click = lambda t, name, cx, cy: None
        with self.assertRaises(TaskDisabledException):
            task._select_character_page()
        self.assert_failed(task, "vine_role_switch_failed")
        self.assertEqual([name for name, _, _ in task.clicks],
                         ["vine_role_arrow_point", "vine_role_arrow_point"])

    def test_unreadable_progress_fails_without_click(self):
        task = self._character_task([
            B("挑战", 1650, 930, 80, 36), B("角色 01", 100, 100, 100, 30)])
        with self.assertRaises(TaskDisabledException):
            task._select_character_page()
        self.assert_failed(task, "vine_progress_unreadable")
        self.assertEqual(task.clicks, [])

    def test_advance_switches_past_target_role_and_stops_on_full_cycle(self):
        task = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)],
            {"Target Role": "01", "Progress Mode": "advance", "Role Next Arrow Point": "0.96,0.49"})

        def on_click(t, name, cx, cy):
            if name == "vine_role_arrow_point":
                t._boxes = [B("已通关 0/3", 180, 150, 140, 28),
                            B("02", 120, 200, 30, 30), B("挑战", 1650, 930, 80, 36)]
            elif name == "挑战":
                t._boxes = [B("开始竞秘", 1620, 960, 100, 36)]
            elif name == "开始竞秘":
                t._boxes = table_boxes()

        task.on_click = on_click
        task._select_character_page()
        # 切换后不能再被 Target Role="01" 锁死
        self.assertEqual(task._role_id, "02")
        self.assertEqual(task._roles_switched, 1)

        # 全角色遍历满一圈：优雅 VineStop 而非 loop 报错
        cycle = self._character_task([
            B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
            B("挑战", 1650, 930, 80, 36)],
            {"Progress Mode": "advance", "Role Next Arrow Point": "0.96,0.49"})
        seq = iter([
            [B("已通关 3/3", 180, 150, 140, 28), B("02", 120, 200, 30, 30), B("挑战", 1650, 930, 80, 36)],
            [B("已通关 3/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30), B("挑战", 1650, 930, 80, 36)],
        ])
        cycle.on_click = lambda t, name, cx, cy: setattr(t, "_boxes", next(seq)) \
            if name == "vine_role_arrow_point" else None
        with self.assertRaises(VineStop) as ctx:
            cycle._select_character_page()
        self.assertIn("所有可见角色", ctx.exception.reason)


class TablePlayTest(VineFlowTestBase):
    def _table_task(self, cards, boxes, config=None, pitch=110):
        task = self.make_task(config)
        task._frame = build_frame(cards, pitch=pitch)
        task._boxes = list(boxes)
        task.hand = tuple(cards)
        task.raised = set()
        task.table_state = "table"
        task._load_or_init_state("01")
        task._role_id = "01"
        task._state["in_progress"] = True
        task._state["role_id"] = "01"

        def on_click(t, name, cx, cy):
            if name.startswith("vine_card_"):
                index = int(name.split("_")[-1])
                if index in t.raised:
                    t.raised.remove(index)
                else:
                    t.raised.add(index)
                t._frame = build_frame(t.hand, pitch=t.pitch,
                                       raised=[i - 1 for i in t.raised])
            elif name in ("出牌", "弃牌"):
                t.action_clicked = (name, cx, cy)

        task.pitch = pitch
        task.params = None
        task.on_click = on_click
        return task

    def test_play_8_cards_happy_path(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names, [f"vine_card_{i}" for i in range(1, 6)] + ["出牌"])
        self.assertEqual(task.raised, {1, 2, 3, 4, 5})
        self.assertEqual(task.clicks[-1][0], "出牌")
        self.assertEqual(task.clicks[-1][1:], (945, 950))
        # 牌位点击点 = 牌左缘+55, 牌顶+90（未抬起前 top=800）
        self.assertEqual(task.clicks[0][1:], (455, 890))
        state = self.load_state()
        self.assertEqual(state["plays"], 2)
        self.assertEqual(state["played"], {"族中秘闻": 1})
        self.assertEqual(len(state["seen"]), 5)
        self.assertTrue(state["in_progress"])
        self.assertTrue(task.has_log("建议 play"))
        self.assertTrue(task.has_log("回合 1/4"))

    def test_discard_8_cards_happy_path(self):
        cards = ["AM", "KR", "3S", "4F", "7M", "9R", "2S", "5F"]
        boxes = table_boxes(me=0, opp=5000, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names, [f"vine_card_{i}" for i in (3, 4, 5, 7, 8)] + ["弃牌"])
        state = self.load_state()
        self.assertEqual(state["disc"], 2)
        self.assertEqual(state["played"], {})
        self.assertEqual(len(state["seen"]), 5)

    def test_selected_takeover_cards_are_cleared_first(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        task.raised = {1}
        task._frame = build_frame(cards, raised=[0])
        task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names[0], "vine_card_1")
        self.assertEqual(names[1:], ["vine_card_1", "vine_card_2", "vine_card_3",
                                     "vine_card_4", "vine_card_5", "出牌"])
        self.assertTrue(task.has_log("取消"))

    def test_only_advise_logs_suggestion_without_click(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        with self.assertRaises(VineStop) as ctx:
            task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertIn("只看建议", ctx.exception.reason)
        self.assertEqual(task.clicks, [])
        self.assertTrue(task.has_log("只看建议"))

    def test_hand_unreadable_fails_without_click(self):
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3)
        task = self._table_task(["AM"] * 8, boxes)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with self.assertRaises(TaskDisabledException):
            task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_hand_unreadable")
        self.assertEqual(task.clicks, [])

    def test_hand_count_mismatch_fails_without_click(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3, hand="9/9")
        task = self._table_task(cards, boxes)
        task._boxes = list(boxes)
        task._frame = build_frame(cards, pitch=110)
        with self.assertRaises(TaskDisabledException):
            task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_hand_count_mismatch")
        self.assertEqual(task.clicks, [])

    def test_status_unreadable_fails_without_click(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = [B("回合 1/4", 900, 40, 100, 24), B("出牌", 900, 930, 90, 40)]
        task = self._table_task(cards, boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_board_status_unreadable")
        self.assertEqual(task.clicks, [])

    def test_ten_card_hand_role_05_plays_flush(self):
        cards = ["AM", "KM", "3M", "4M", "6M", "2R", "5F", "8S", "9R", "7R"]
        boxes = table_boxes(me=0, opp=400, plays=3, discards=3, hand="10/10")
        task = self._table_task(cards, boxes, {"Target Role": "05"}, pitch=90)
        task._role_id = "05"
        task._state["role_id"] = "05"
        task._state["hand_size"] = 10
        task._handle_table_page(boxes, [task._compact(b.name) for b in boxes], False)
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names, [f"vine_card_{i}" for i in range(1, 6)] + ["出牌"])
        self.assertEqual(task._state["played"], {"同族": 1})
        self.assertEqual(task._state["plays"], 2)

    def test_win_wait_stuck_fails_with_evidence(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=500, opp=300, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        texts = [task._compact(b.name) for b in boxes]
        task._won_wait = 10
        with self.assertRaises(TaskDisabledException):
            task._handle_table_page(boxes, texts, False)
        self.assert_failed(task, "vine_win_stuck")
        self.assertEqual(task.clicks, [])

    def test_action_click_swallowed_detected_without_double_click(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        boxes = table_boxes(me=0, opp=500, plays=3, discards=3)
        task = self._table_task(cards, boxes)
        texts = [task._compact(b.name) for b in boxes]
        task._handle_table_page(boxes, texts, False)
        self.assertEqual(sum(1 for name, _, _ in task.clicks if name == "出牌"), 1)
        # 点击被吞：画面读数完全没变；再调用应等待后失败，不重复点出牌
        task._frame = build_frame(cards, pitch=110, raised=list(range(5)))
        task._boxes = list(boxes)
        task.on_click = lambda t, name, cx, cy: None
        with self.assertRaises(TaskDisabledException):
            task._handle_table_page(boxes, texts, False)
        self.assert_failed(task, "vine_action_no_effect")
        self.assertEqual(sum(1 for name, _, _ in task.clicks if name == "出牌"), 1)


class ShopTest(VineFlowTestBase):
    def _shop_task(self, boxes, config=None):
        task = self.make_task(config)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task._boxes = list(boxes)
        task._load_or_init_state("01")
        task._role_id = "01"
        task._state["role_id"] = "01"
        return task

    def test_shop_buys_then_next_round_without_refresh(self):
        boxes = shop_boxes(money=37, offers=[("苦修", 5, 0, "恐惧：传闻+50"),
                                             ("未知卡", 2, 1, "")])
        task = self._shop_task(boxes)
        task.bought = False

        def on_click(t, name, cx, cy):
            if name == "vine_buy_苦修":
                t.bought = True
                t._boxes = shop_boxes(money=32, knower="2/5",
                                      offers=[("未知卡", 2, 1, "")])
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 200", 900, 340, 160, 30), B("继续", 900, 600, 80, 30)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["vine_buy_苦修", "下一回合"])
        self.assertEqual(task.clicks[0][1:], (857, 476))
        self.assertFalse(any(name == "更换" for name, _, _ in task.clicks))
        state = self.load_state()
        self.assertEqual(state["owned"], ["苦修"])
        self.assertEqual(state["knowers"][-1]["name"], "苦修")
        self.assertEqual(state["knowers"][-1]["id"], "kuxiu")
        self.assertEqual(state["knowers"][-1]["blue"], 50)
        self.assertTrue(task.has_log("已核实购买"))
        self.assertEqual(task._boxes[0].name, "回合开始")

    def test_shop_unreadable_money_skips_buy(self):
        boxes = shop_boxes(money=0, offers=[("苦修", 5, 0, "恐惧：传闻+50")],
                           include_money=False)
        task = self._shop_task(boxes)
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("回合开始", 900, 300, 100, 30),
                          B("对手得分 200", 900, 340, 160, 30)]) \
            if name == "下一回合" else None
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["下一回合"])
        self.assertTrue(task.has_log("余额未识别"))
        self.assertEqual(task._state["owned"], [])

    def test_shop_balance_mismatch_stops_buying(self):
        boxes = shop_boxes(money=37, offers=[("苦修", 5, 0, "恐惧：传闻+50")])
        reward_boxes = [B("领取奖励", 480, 280, 120, 36),
                        B("跳过并退出", 700, 930, 120, 36)]
        task = self._shop_task(boxes)

        def on_click(t, name, cx, cy):
            if name == "下一回合":
                t._boxes = list(reward_boxes)

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks][0], "vine_buy_苦修")
        self.assertTrue(task.has_log("未确认"))
        self.assertEqual(task._state["owned"], [])
        self.assertIn("下一回合", [name for name, _, _ in task.clicks])

    def test_shop_seal_purchase(self):
        boxes = shop_boxes(money=20, knower="0/5", seal="0/2",
                           offers=[("趋光", 5, 0, "转换花色")])
        task = self._shop_task(boxes, {"Max Games": 1})

        def on_click(t, name, cx, cy):
            if name == "vine_buy_趋光":
                t._boxes = shop_boxes(money=15, knower="0/5", seal="1/2", offers=[])
            elif name == "下一回合":
                t._boxes = [B("回合 2/4", 900, 40), B("我方 0", 1000, 90),
                            B("对方 300", 1500, 90), B("出牌", 900, 930, 90, 40),
                            B("弃牌", 500, 930, 90, 40)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["vine_buy_趋光", "下一回合"])
        state = self.load_state()
        self.assertEqual(state["seals"], ["趋光"])
        self.assertEqual(state["owned"], ["趋光"])

    def test_shop_only_advise_does_not_click(self):
        boxes = shop_boxes(money=37, offers=[("苦修", 5, 0, "恐惧：传闻+50")])
        task = self._shop_task(boxes)
        with self.assertRaises(VineStop):
            task._handle_shop(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertEqual(task.clicks, [])
        self.assertTrue(task.has_log("只看建议"))

    def test_shop_missing_next_round_button_fails(self):
        boxes = shop_boxes(money=37, offers=[("未知卡", 2, 0, "")], include_next=False)
        task = self._shop_task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_shop_next_missing")
        self.assertEqual(task.clicks, [])

    def _full_e_s_shop_task(self, config=None):
        cfg = {"Strategy": "e_s", "Allow Sell Knower": True, "Sell Knower Min Gain": 4,
               "Max Sells Per Run": 2}
        cfg.update(config or {})
        boxes = shop_boxes(money=12, knower="5/5", offers=[("双射之冠", 8, 0, "")])
        boxes.append(B("偶合之冠", 200, 750, 80, 26))  # 位于商品网格之外的已持有栏
        task = self._shop_task(boxes, cfg)
        task._state["cur_round"] = "5/14"
        task._state["slots"] = 5
        task._state["knowers"] = [
            {"id": "named", "name": "偶合之冠", "sellable": True},
            {"id": "named", "name": "金月之冠", "sellable": False, "fated": True},
            {"id": "named", "name": "霜雪之冠"},
            {"id": "named", "name": "血蔷之冠", "sellable": False},
            {"id": "named", "name": "长风之冠", "sellable": False},
        ]
        return task, boxes

    def test_e_s_sell_verify_then_buy_replacement(self):
        task, boxes = self._full_e_s_shop_task()
        stage = {"step": "shop"}

        def on_click(t, name, cx, cy):
            if name == "偶合之冠":
                stage["step"] = "dialog"
                t._boxes = [B("偶合之冠", 900, 300), B("偶数传闻+4可信度", 900, 360),
                            B("出售 3", 860, 700, 80, 30), B("取消", 1040, 700, 60, 30)]
            elif name == "出售 3":
                stage["step"] = "after_sell"
                t._boxes = shop_boxes(money=15, knower="4/5", offers=[("双射之冠", 8, 0, "")])
            elif name == "vine_buy_双射之冠":
                stage["step"] = "after_buy"
                t._boxes = shop_boxes(money=7, knower="5/5", offers=[])
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 400", 900, 340, 160, 30), B("继续", 900, 600, 80, 30)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks],
                         ["偶合之冠", "出售 3", "vine_buy_双射之冠", "下一回合"])
        state = self.load_state()
        self.assertEqual(state["sold"], ["偶合之冠"])
        self.assertEqual(state["sells_done"], 1)
        self.assertIn("双射之冠", [k["name"] for k in state["knowers"]])
        self.assertNotIn("偶合之冠", [k["name"] for k in state["knowers"]])

    def test_e_s_sell_fated_dialog_cancels_and_marks_unsellable(self):
        task, boxes = self._full_e_s_shop_task()

        def on_click(t, name, cx, cy):
            if name == "偶合之冠":
                t._boxes = [B("偶合之冠", 900, 300), B("宿命：无法卖出", 900, 360),
                            B("出售", 860, 700, 80, 30), B("取消", 1040, 700, 60, 30)]
            elif name == "取消":
                t._boxes = list(boxes)
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 400", 900, 340, 160, 30)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks], ["偶合之冠", "取消", "下一回合"])
        self.assertEqual(task._state["sold"], [])
        self.assertFalse(task._state["knowers"][0]["sellable"])
        self.assertTrue(task._sell_aborted)

    def test_e_s_sell_receipt_mismatch_aborts_without_double_sell(self):
        task, boxes = self._full_e_s_shop_task()

        def on_click(t, name, cx, cy):
            if name == "偶合之冠":
                t._boxes = [B("偶合之冠", 900, 300), B("普通说明", 900, 360),
                            B("出售 3", 860, 700, 80, 30), B("取消", 1040, 700, 60, 30)]
            elif name == "出售 3":
                # 数量没减少、钱没增加 → 回执失败，绝不重卖
                t._boxes = list(boxes)
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 400", 900, 340, 160, 30)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(sum(1 for n, _, _ in task.clicks if n == "出售 3"), 1)
        self.assertEqual(task._state["sold"], [])
        self.assertTrue(task._sell_aborted)

    def test_e_s_sell_disabled_by_default_never_clicks_knower(self):
        task, boxes = self._full_e_s_shop_task({"Allow Sell Knower": False})
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("回合开始", 900, 300, 100, 30),
                          B("对手得分 400", 900, 340, 160, 30)]) \
            if name == "下一回合" else None
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks], ["下一回合"])

    def test_e_s_sell_secondary_confirm_happy_and_fated_abort(self):
        # 二次确认含卡名且非宿命 → 确认后完成出售
        task, boxes = self._full_e_s_shop_task()

        def on_click(t, name, cx, cy):
            if name == "偶合之冠":
                t._boxes = [B("偶合之冠", 900, 300), B("偶数传闻+4可信度", 900, 360),
                            B("出售 3", 860, 700, 80, 30), B("取消", 1040, 700, 60, 30)]
            elif name == "出售 3":
                t._boxes = [B("是否出售偶合之冠", 900, 420),
                            B("确定", 860, 620, 80, 30), B("取消", 1040, 620, 60, 30)]
            elif name == "确定":
                t._boxes = shop_boxes(money=15, knower="4/5", offers=[("双射之冠", 8, 0, "")])
            elif name == "vine_buy_双射之冠":
                t._boxes = shop_boxes(money=7, knower="5/5", offers=[])
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 400", 900, 340, 160, 30)]

        task.on_click = on_click
        task._handle_shop(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks],
                         ["偶合之冠", "出售 3", "确定", "vine_buy_双射之冠", "下一回合"])
        self.assertEqual(self.load_state()["sold"], ["偶合之冠"])

        # 二次确认卡名不符 → 点取消不确认（使用独立状态文件避免复用上一断言结果）
        state_file2 = os.path.join(self.tmp, "vine-state-2.json")
        task2, boxes2 = self._full_e_s_shop_task({"State File": state_file2})

        def on_click2(t, name, cx, cy):
            if name == "偶合之冠":
                t._boxes = [B("偶合之冠", 900, 300), B("普通说明", 900, 360),
                            B("出售 3", 860, 700, 80, 30), B("取消", 1040, 700, 60, 30)]
            elif name == "出售 3":
                t._boxes = [B("是否出售金月之冠", 900, 420),
                            B("确定", 860, 620, 80, 30), B("取消", 1040, 620, 60, 30)]
            elif name == "取消":
                t._boxes = list(boxes2)
            elif name == "下一回合":
                t._boxes = [B("回合开始", 900, 300, 100, 30),
                            B("对手得分 400", 900, 340, 160, 30)]

        task2.on_click = on_click2
        task2._handle_shop(boxes2, [task2._compact(b.name) for b in boxes2], False)
        self.assertEqual([n for n, _, _ in task2.clicks], ["偶合之冠", "出售 3", "取消", "下一回合"])
        self.assertEqual(task2._state["sold"], [])
        self.assertTrue(task2._sell_aborted)


class SettlementTest(VineFlowTestBase):
    def _settle_task(self, boxes, config=None):
        task = self.make_task(config)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task._boxes = list(boxes)
        task._load_or_init_state("01")
        task._role_id = "01"
        task._state["role_id"] = "01"
        task._state["in_progress"] = True
        return task

    def final_boxes(self, round_text="4/4", with_settle=True, with_end=True, swapped=False):
        boxes = [B(f"回合 {round_text}", 900, 40, 100, 24), B("我方 500", 1000, 90, 90, 24),
                 B("对方 300", 1500, 90, 100, 24)]
        settle = B("结算", 650, 950, 80, 40)
        end = B("红藤尽头", 780, 950, 120, 40)
        buttons = []
        if with_settle:
            buttons.append(settle)
        if with_end:
            buttons.append(end)
        if swapped:
            buttons = list(reversed(buttons))
        return boxes + buttons

    def test_final_round_clicks_only_settle_not_end(self):
        boxes = self.final_boxes()
        task = self._settle_task(boxes)
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36)]) \
            if name == "结算" else None
        task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(task.clicks, [("结算", 690, 970)])
        self.assertFalse(any(name == "红藤尽头" for name, _, _ in task.clicks))
        self.assertTrue(task.has_log("不点「红藤尽头」"))

    def test_final_round_not_last_round_fails_without_click(self):
        boxes = self.final_boxes(round_text="3/4")
        task = self._settle_task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_final_round_unverified")
        self.assertEqual(task.clicks, [])

    def test_final_round_missing_settle_fails_without_click(self):
        boxes = self.final_boxes(with_settle=False)
        task = self._settle_task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_final_round_unverified")
        self.assertEqual(task.clicks, [])

    def test_final_round_swapped_buttons_fail_without_click(self):
        boxes = (self.final_boxes(with_settle=False, with_end=False)
                 + [B("红藤尽头", 650, 950, 120, 40), B("结算", 780, 950, 80, 40)])
        task = self._settle_task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_final_round_buttons_order")
        self.assertEqual(task.clicks, [])

    def test_final_round_settle_swallowed_no_double_click(self):
        boxes = self.final_boxes()
        task = self._settle_task(boxes)
        task.on_click = lambda t, name, cx, cy: None
        with self.assertRaises(TaskDisabledException):
            task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_settle_no_change")
        self.assertEqual([name for name, _, _ in task.clicks], ["结算"])

    def test_final_round_only_advise_no_click(self):
        boxes = self.final_boxes()
        task = self._settle_task(boxes)
        with self.assertRaises(VineStop):
            task._handle_final_round(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertEqual(task.clicks, [])

    def test_reward_default_skips_and_marks_match_finished(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("退出", 900, 930, 60, 36), B("120/300", 1730, 40, 100, 28)]
        task = self._settle_task(boxes)
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(task.clicks, [("跳过并退出", 760, 948)])
        self.assertEqual(task._games_finished, 1)
        self.assertEqual(task._claims_done, 0)
        self.assertIsNone(task.journal.pending)
        self.assertEqual(task.journal.plans, [])
        state = self.load_state()
        self.assertFalse(state["in_progress"])

    def test_reward_claims_with_journal_and_receipt(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("120/300", 1730, 40, 100, 28)]
        task = self._settle_task(boxes, {"Claim Rewards": True, "Max Claim Count": 2})
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("已获得", 900, 210, 110, 40),
                          B("点击空白区域关闭", 860, 980, 190, 28),
                          B("115/300", 1730, 40, 100, 28)]) if name == "领取奖励" else None
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(task.clicks, [("领取奖励", 540, 298)])
        self.assertEqual(task.journal.confirm_calls, 1)
        self.assertIsNone(task.journal.pending)
        self.assertEqual(len(task.journal.plans), 1)
        plan = task.journal.plans[0]
        self.assertEqual((plan.module_id, plan.action_id), ("vine", "claim_vine_reward"))
        self.assertIn("5 行程", plan.expected_effect)
        self.assertIn("已获得", task.journal.evidence[0])
        self.assertEqual(task._claims_done, 1)
        self.assertEqual(task._games_finished, 1)
        self.assertFalse(self.load_state()["in_progress"])

    def test_reward_claim_skips_when_stamina_insufficient(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("3/300", 1730, 40, 100, 28)]
        task = self._settle_task(boxes, {"Claim Rewards": True, "Max Claim Count": 2})
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["跳过并退出"])
        self.assertEqual(task.journal.plans, [])
        self.assertEqual(task._claims_done, 0)

    def test_reward_claim_limit_reached_skips(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("120/300", 1730, 40, 100, 28)]
        task = self._settle_task(boxes, {"Claim Rewards": True, "Max Claim Count": 1})
        task._claims_done = 1
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["跳过并退出"])
        self.assertEqual(task.journal.plans, [])

    def test_reward_claim_unverified_keeps_journal_and_fails(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("120/300", 1730, 40, 100, 28)]
        task = self._settle_task(boxes, {"Claim Rewards": True, "Max Claim Count": 2})
        task.on_click = lambda t, name, cx, cy: None
        with self.assertRaises(TaskDisabledException):
            task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_claim_unverified")
        self.assertEqual(len(task.journal.plans), 1)
        self.assertEqual(task.journal.confirm_calls, 0)
        self.assertIsNotNone(task.journal.pending)
        self.assertEqual(task._claims_done, 0)
        self.assertEqual(task._games_finished, 0)
        self.assertEqual([name for name, _, _ in task.clicks], ["领取奖励"])

    def test_fail_page_retries_then_exits(self):
        boxes = [B("竞秘失败", 800, 200, 160, 40), B("重新挑战", 600, 930, 120, 36),
                 B("退出", 900, 930, 60, 36)]
        task = self._settle_task(boxes, {"Auto Retry On Fail": True, "Max Retries": 2})
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", table_boxes()) if name == "重新挑战" else None
        outcome = task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(outcome, "retry")
        self.assertEqual([name for name, _, _ in task.clicks], ["重新挑战"])
        self.assertEqual(task._retries, 1)
        self.assertTrue(self.load_state()["in_progress"])
        task._retries = 2
        task._boxes = list(boxes)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task.on_click = lambda t, name, cx, cy: None
        outcome = task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(outcome, "done")
        self.assertEqual(task.clicks[-1][0], "退出")
        self.assertEqual(task._games_finished, 1)
        self.assertEqual(task._retries, 0)

    def test_fail_page_auto_retry_off_exits(self):
        boxes = [B("竞秘失败", 800, 200, 160, 40), B("重新挑战", 600, 930, 120, 36),
                 B("退出", 900, 930, 60, 36)]
        task = self._settle_task(boxes, {"Auto Retry On Fail": False})
        outcome = task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(outcome, "done")
        self.assertEqual([name for name, _, _ in task.clicks], ["退出"])
        self.assertEqual(task._games_finished, 1)

    def test_fail_stats_page_continues_to_options(self):
        boxes = [B("竞秘失败", 800, 200, 160, 40), B("点击空白处继续", 860, 900, 200, 30)]
        task = self._settle_task(boxes)
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("竞秘失败", 800, 200, 160, 40),
                          B("重新挑战", 600, 930, 120, 36), B("退出", 900, 930, 60, 36)]) \
            if name == "点击空白处继续" else None
        outcome = task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(outcome, "continue")
        self.assertEqual([name for name, _, _ in task.clicks], ["点击空白处继续"])

    def test_only_advise_result_page_does_not_click(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36)]
        task = self._settle_task(boxes, {"Claim Rewards": True, "Max Claim Count": 2})
        with self.assertRaises(VineStop):
            task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertEqual(task.clicks, [])

    def test_fail_retry_resets_sell_and_wait_and_accepts_tutorial(self):
        boxes = [B("竞秘失败", 800, 200, 160, 40), B("重新挑战", 600, 930, 120, 36),
                 B("退出", 900, 930, 60, 36)]
        task = self._settle_task(boxes, {"Auto Retry On Fail": True, "Max Retries": 2})
        task._won_wait = 5
        task._sells_done = 2
        task._sell_aborted = True
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("红藤秘弈-内幕交换", 700, 220, 240, 40),
                          B("确定", 900, 700, 80, 36)]) if name == "重新挑战" else None
        outcome = task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(outcome, "retry")
        self.assertEqual((task._won_wait, task._sells_done, task._sell_aborted), (0, 0, False))
        self.assertEqual(task._total_retries, 1)

    def test_reward_auto_multiplier_selects_and_verifies_cost(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("120/300", 1730, 40, 100, 28),
                 B("x1", 400, 220, 40, 24), B("x2", 460, 220, 40, 24), B("x3", 520, 220, 40, 24)]
        task = self._settle_task(boxes, {
            "Claim Rewards": True, "Max Claim Count": 3,
            "Claim Reward Multiplier": "auto", "Adjust Multiplier By Balance": True,
        })

        def on_click(t, name, cx, cy):
            if name == "x3":
                t._boxes = [B("领取奖励", 480, 280, 120, 36),
                            B("跳过并退出", 700, 930, 120, 36),
                            B("消耗 15", 480, 330, 90, 24),
                            B("120/300", 1730, 40, 100, 28)]
            elif name == "领取奖励":
                t._boxes = [B("已获得", 900, 210, 110, 40),
                            B("105/300", 1730, 40, 100, 28)]

        task.on_click = on_click
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks], ["x3", "领取奖励"])
        self.assertEqual(task._claims_done, 3)
        self.assertEqual(task._stamina_spent, 15)
        self.assertEqual(task.journal.confirm_calls, 1)
        self.assertIn("x3", task.journal.plans[0].expected_effect)

    def test_reward_auto_multiplier_respects_balance_and_reserve(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("12/300", 1730, 40, 100, 28),
                 B("x1", 400, 220, 40, 24), B("x2", 460, 220, 40, 24), B("x3", 520, 220, 40, 24)]
        # 余额 12 预留 5 → 可用 7 → 自动降为 x1
        task = self._settle_task(boxes, {
            "Claim Rewards": True, "Max Claim Count": 3,
            "Claim Reward Multiplier": "auto", "Claim Reserve Stamina": 5,
        })
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("已获得", 900, 210, 110, 40),
                          B("7/300", 1730, 40, 100, 28)]) if name == "领取奖励" else None
        task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([n for n, _, _ in task.clicks], ["领取奖励"])
        self.assertEqual((task._claims_done, task._stamina_spent), (1, 5))

    def test_reward_multiplier_cost_mismatch_aborts_before_journal(self):
        boxes = [B("领取奖励", 480, 280, 120, 36), B("跳过并退出", 700, 930, 120, 36),
                 B("120/300", 1730, 40, 100, 28),
                 B("x1", 400, 220, 40, 24), B("x2", 460, 220, 40, 24)]
        task = self._settle_task(boxes, {
            "Claim Rewards": True, "Max Claim Count": 2,
            "Claim Reward Multiplier": "2",
        })
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("领取奖励", 480, 280, 120, 36),
                          B("消耗 15", 480, 330, 90, 24),
                          B("120/300", 1730, 40, 100, 28)]) if name == "x2" else None
        with self.assertRaises(TaskDisabledException):
            task._handle_result_page(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_claim_cost_mismatch")
        self.assertEqual(task.journal.plans, [])
        self.assertEqual([n for n, _, _ in task.clicks], ["x2"])


class TutorialRefillContinueTest(VineFlowTestBase):
    def _task(self, boxes, config=None):
        task = self.make_task(config)
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task._boxes = list(boxes)
        task._load_or_init_state("01")
        task._role_id = "01"
        task._state["role_id"] = "01"
        task._state["in_progress"] = True
        return task

    def test_tutorial_dismissed_once(self):
        boxes = [B("红藤秘弈-内幕交换", 700, 220, 240, 40), B("确定", 900, 700, 80, 36),
                 B("可以前往内幕交换", 700, 300, 240, 28)]
        task = self._task(boxes)
        task.on_click = lambda t, name, cx, cy: setattr(t, "_boxes", table_boxes()) \
            if name == "确定" else None
        task._handle_tutorial(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual([name for name, _, _ in task.clicks], ["确定"])
        self.assertTrue(task.has_log("教学弹窗"))

    def test_tutorial_only_advise_does_not_click(self):
        boxes = [B("红藤秘弈-内幕交换", 700, 220, 240, 40), B("确定", 900, 700, 80, 36)]
        task = self._task(boxes)
        with self.assertRaises(VineStop):
            task._handle_tutorial(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertEqual(task.clicks, [])

    def test_tutorial_missing_confirm_fails(self):
        boxes = [B("红藤秘弈-内幕交换", 700, 220, 240, 40), B("说明", 700, 300, 240, 28)]
        task = self._task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_tutorial(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_tutorial_button_missing")
        self.assertEqual(task.clicks, [])

    def test_refill_popup_cancels_and_stops_without_buying(self):
        boxes = [B("行程不足", 900, 300, 120, 34), B("购买铁币", 760, 700, 100, 34),
                 B("取消", 780, 760, 60, 36), B("确认", 1080, 760, 60, 36)]
        task = self._task(boxes)
        with self.assertRaises(VineStop) as ctx:
            task._handle_refill(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertIn("取消", ctx.exception.reason)
        self.assertEqual([name for name, _, _ in task.clicks], ["取消"])
        self.assertNotIn("确认", [name for name, _, _ in task.clicks])

    def test_refill_popup_only_advise_no_click(self):
        boxes = [B("行程不足", 900, 300, 120, 34), B("取消", 780, 760, 60, 36)]
        task = self._task(boxes)
        with self.assertRaises(VineStop):
            task._handle_refill(boxes, [task._compact(b.name) for b in boxes], True)
        self.assertEqual(task.clicks, [])

    def test_refill_popup_missing_cancel_fails(self):
        boxes = [B("行程不足", 900, 300, 120, 34), B("确认", 1080, 760, 60, 36)]
        task = self._task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_refill(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_refill_cancel_missing")
        self.assertEqual(task.clicks, [])

    def test_round_start_records_target_and_continues(self):
        boxes = [B("回合开始", 880, 300, 120, 34), B("对手得分 300", 860, 360, 170, 34),
                 B("继续", 900, 600, 80, 36)]
        task = self._task(boxes)
        task.on_click = lambda t, name, cx, cy: setattr(t, "_boxes", table_boxes()) \
            if name == "继续" else None
        task._handle_round_start(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertEqual(task._state["pending_target"], 300)
        self.assertEqual([name for name, _, _ in task.clicks], ["继续"])

    def test_continue_missing_text_uses_configured_point_or_fails(self):
        boxes = [B("回合开始", 880, 300, 120, 34), B("对手得分 300", 860, 360, 170, 34)]
        task = self._task(boxes)
        with self.assertRaises(TaskDisabledException):
            task._handle_round_start(boxes, [task._compact(b.name) for b in boxes], False)
        self.assert_failed(task, "vine_continue_missing")
        self.assertEqual(task.clicks, [])
        task2 = self._task(boxes, {"Continue Point": "0.5,0.5"})
        task2.on_click = lambda t, name, cx, cy: setattr(t, "_boxes", table_boxes()) \
            if name == "vine_continue_point" else None
        task2._handle_round_start(boxes, [task2._compact(b.name) for b in boxes], False)
        self.assertEqual(task2.clicks, [("vine_continue_point", 960, 540)])

    def test_round_win_updates_kuxiu_mult_and_saves(self):
        boxes = [B("胜利奖励", 880, 200, 120, 34), B("秘密线索", 880, 250, 100, 28),
                 B("继续", 900, 600, 80, 36)]
        task = self._task(boxes)
        task._state["knowers"] = [{"id": "kuxiu", "name": "苦修"}]
        task._state["disc"] = 3
        task.on_click = lambda t, name, cx, cy: setattr(
            t, "_boxes", [B("桌边服务", 900, 40, 120, 30),
                          B("下一回合", 1180, 950, 100, 40)]) \
            if name == "继续" else None
        task._handle_round_win(boxes, [task._compact(b.name) for b in boxes], False)
        self.assertAlmostEqual(task._state["knowers"][0]["mult"], 1.3)
        self.assertAlmostEqual(self.load_state()["knowers"][0]["mult"], 1.3)
        self.assertEqual([name for name, _, _ in task.clicks], ["继续"])


class RunFlowTest(VineFlowTestBase):
    def test_run_only_advise_on_table_reads_without_any_input(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        task = self.make_task({"Run Vine Gambit": True, "Only Advise": True})
        task._frame = build_frame(cards)
        task._boxes = table_boxes(me=0, opp=500)
        with mock.patch("tasks.vine_flow.is_admin", return_value=True):
            task.run()
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        self.assertEqual(task.steps, [])
        self.assertTrue(task.has_log("只看建议"))
        self.assertTrue(task.has_log("建议"))
        self.assertEqual(task.journal.plans, [])

    def test_run_character_to_reward_integration(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        state = {"stage": "character"}
        task = self.make_task({"Run Vine Gambit": True, "Auto Navigate": False,
                               "Max Games": 1})
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task._boxes = [B("已通关 0/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
                       B("挑战", 1650, 930, 80, 36)]
        task._load_or_init_state("01")
        task.raised = set()

        def on_frame(t):
            if state["stage"] == "start":
                t._boxes = [B("开始竞秘", 1620, 960, 100, 36)]
            elif state["stage"] == "table":
                t._boxes = table_boxes(me=0, opp=500)
            elif state["stage"] == "reward":
                t._boxes = [B("领取奖励", 480, 280, 120, 36),
                            B("跳过并退出", 700, 930, 120, 36), B("120/300", 1730, 40, 100, 28)]
            elif state["stage"] == "character2":
                t._boxes = [B("已通关 1/3", 180, 150, 140, 28), B("01", 120, 200, 30, 30),
                            B("挑战", 1650, 930, 80, 36)]

        def on_click(t, name, cx, cy):
            if name == "挑战":
                state["stage"] = "start"
            elif name == "开始竞秘":
                state["stage"] = "table"
                t._frame = build_frame(cards)
            elif name.startswith("vine_card_"):
                index = int(name.split("_")[-1])
                if index in t.raised:
                    t.raised.remove(index)
                else:
                    t.raised.add(index)
                t._frame = build_frame(cards, raised=[i - 1 for i in t.raised])
            elif name == "出牌":
                state["stage"] = "reward"
            elif name == "跳过并退出":
                state["stage"] = "character2"
                t._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
                t.raised = set()

        task.on_frame = on_frame
        task.on_click = on_click
        with mock.patch("tasks.vine_flow.is_admin", return_value=True):
            task.run()
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names[:2], ["挑战", "开始竞秘"])
        self.assertEqual(names[2:7], [f"vine_card_{i}" for i in range(1, 6)])
        self.assertEqual(names[7:], ["出牌", "跳过并退出"])
        self.assertEqual(task._games_finished, 1)
        self.assertEqual(task._claims_done, 0)
        self.assertTrue(task.has_log("红藤秘弈完成"))
        self.assertEqual(task.keys, [])

    def test_run_takeover_mid_match_resumes_saved_state(self):
        cards = ["AM", "KM", "QM", "JM", "TM", "2R", "3S", "4F"]
        saved = vine_rules.default_state("01")
        saved.update(in_progress=True, seen=["2R"], knowers=[{"id": "named", "name": "同乐之冠"}],
                     targets={"1/4": {"1": 500}})
        vine_rules.save_state_file(self.state_file, saved)
        task = self.make_task({"Run Vine Gambit": True, "Auto Navigate": False,
                               "Max Games": 1})
        task._frame = build_frame(cards)
        task._boxes = table_boxes(me=0, opp=500)
        task._load_or_init_state("")
        task._role_id = "01"
        task._state["in_progress"] = True
        task.raised = set()
        task.on_click = self._card_click_handler(task, cards)
        texts = [task._compact(b.name) for b in task._boxes]
        task._handle_table_page(task._boxes, texts, False)
        self.assertEqual(task._state["knowers"][0]["name"], "同乐之冠")
        self.assertIn("2R", self.load_state()["seen"])
        names = [name for name, _, _ in task.clicks]
        self.assertEqual(names[-1], "出牌")


if __name__ == "__main__":
    unittest.main()
