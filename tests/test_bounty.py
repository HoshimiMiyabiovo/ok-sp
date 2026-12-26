"""自动悬赏（tasks/bounty_rules.py + tasks/bounty.py）离线测试。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask, Box, TaskDisabledException

from tasks import bounty_rules as br
from tasks.bounty import AutoBountyTask, BountyFlowMixin
from tasks.game_base import GameTaskBase


def B(name, x=0, y=0, w=100, h=34):
    return Box(x, y, w, h, 1.0, name)


class BountyRulesTest(unittest.TestCase):
    def test_star_category_quota_and_evidence_screen(self):
        self.assertEqual(br.parse_star_rating(["★★★"]), 3)
        self.assertEqual(br.parse_star_rating(["四星"]), 4)
        self.assertIsNone(br.parse_star_rating(["巡街清剿"]))
        self.assertEqual(br.classify_bounty_category(["巡街清剿：旧街区"]), br.BOUNTY_CAT_PATROL)
        self.assertEqual(br.classify_bounty_category(["首领讨伐：钟楼"]), br.BOUNTY_CAT_BOSS)
        self.assertEqual(br.classify_bounty_category(["证物追回：失窃怀表"]), br.BOUNTY_CAT_EVIDENCE)
        self.assertEqual(br.parse_bounty_quota(["今日悬赏次数 2/3"]), (2, 3))
        self.assertTrue(br.is_evidence_submission_screen(["请提交证物并完善逻辑链"]))
        self.assertFalse(br.is_evidence_submission_screen(["击败所有敌人"]))

    def test_parse_board_and_decision_priority(self):
        boxes = [
            B("悬赏令", 160, 80, 140, 40),
            B("今日悬赏次数 2/3", 1500, 80, 200, 36),
            # 卡片 1: 证物追回（默认跳过）
            B("证物追回：档案室", 300, 280, 220, 34),
            B("2星", 300, 320, 80, 30),
            B("接取", 520, 300, 80, 36),
            # 卡片 2: 巡街清剿 3星 处决值不足（默认跳过）
            B("巡街清剿：西区", 300, 460, 220, 34),
            B("★★★", 300, 500, 100, 30),
            B("处决值不足", 300, 540, 140, 30),
            B("接取", 520, 500, 80, 36),
            # 卡片 3: 巡街清剿 2星 合法
            B("巡街清剿：河岸", 300, 680, 220, 34),
            B("★★", 300, 720, 80, 30),
            B("接取", 520, 700, 80, 36),
        ]
        view = br.parse_bounty_board(boxes, (1920, 1080))
        self.assertTrue(view.on_page)
        self.assertEqual(view.remaining_quota, 2)
        self.assertEqual(len(view.cards), 3)

        decision = br.decide_bounty_action(view, max_stars=3, allowed_categories=("patrol",))
        self.assertEqual(decision.action, "accept")
        self.assertEqual(decision.card.title, "巡街清剿：河岸")

        # 有可领奖时优先级高于接取
        claim_view = br.BountyBoardView(
            on_page=True,
            remaining_quota=0,
            cards=(br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "claimable", B("领取", 100, 100)),),
            frame_valid=True,
        )
        self.assertEqual(br.decide_bounty_action(claim_view).action, "claim")

        # 有风险词时直接拦截
        risk_view = br.BountyBoardView(on_page=True, risk_hits=("付费刷新",), frame_valid=True)
        self.assertEqual(br.decide_bounty_action(risk_view).action, "block_risk")

        # 次数为 0 且无可领/进行中 -> done
        done_view = br.BountyBoardView(on_page=True, remaining_quota=0, cards=(), frame_valid=True)
        self.assertEqual(br.decide_bounty_action(done_view).action, "done")


class RecordingJournal:
    def __init__(self):
        self.events = []
        self.pending = False

    def assert_clear(self):
        if self.pending:
            raise RuntimeError("pending")

    def begin(self, plan):
        self.pending = True
        self.events.append(("begin", plan.module_id, plan.action_id))
        return "tok"

    def confirm(self, token, evidence):
        self.pending = False
        self.events.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.pending = True
        self.events.append(("uncertain", reason))


class FakeBountyTask(BountyFlowMixin, GameTaskBase):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(
            frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
            check_enabled=lambda: None,
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            current_task=None,
        )
        self._claim_journal_override = RecordingJournal()
        self.clicks = []
        self.shots = []
        self.logs = []
        self.ocr_texts = []
        self.fake_in_combat = False
        self.combat_round_calls = []
        self.combat_round_effects = []

    def log_info(self, msg, *args, **kwargs):
        self.logs.append(str(msg))

    def _foreground_frame(self):
        pass

    def _ensure_foreground(self):
        pass

    def _safe_sleep(self, seconds):
        pass

    def _main_world_features(self):
        return []

    def box_of_screen(self, x, y, width=0.04, height=0.04, name=""):
        return Box(int(x * 1920), int(y * 1080), int(width * 1920), int(height * 1080), 1.0, name)

    def screenshot(self, name=None, **kwargs):
        self.shots.append(name)

    def ocr(self, **kwargs):
        return [B(text) for text in self.ocr_texts]

    def click(self, x=-1, y=-1, **kwargs):
        self.clicks.append(getattr(x, "name", str(x)))

    def in_combat(self):
        return self.fake_in_combat

    def run_combat_round(self, max_seconds=None):
        self.combat_round_calls.append(max_seconds)
        if self.combat_round_effects:
            effect = self.combat_round_effects.pop(0)
            effect(self)
        return True


class FakeClock:
    """每次读取前进固定秒数，让战斗超时/会话超时在离线测试里立即可达。"""

    def __init__(self, step=50.0, start=1_000_000.0):
        self.now = float(start)
        self.step = float(step)

    def time(self):
        self.now += self.step
        return self.now


class BountyFlowTest(unittest.TestCase):
    def test_gate_off_does_nothing(self):
        task = FakeBountyTask({"Run Auto Bounty": False})
        self.assertEqual(task._run_auto_bounty(), "未启用")
        self.assertEqual(task.clicks, [])

    def test_full_accept_track_claim_cycle_with_journal(self):
        task = FakeBountyTask({"Run Auto Bounty": True, "Bounty Max Rounds": 1})
        c_avail = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "available", B("接取", 500, 500))
        c_prog = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        c_claim = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "claimable", B("领取", 500, 500))

        v_avail = br.BountyBoardView(on_page=True, remaining_quota=2, cards=(c_avail,), frame_valid=True)
        v_prog = br.BountyBoardView(on_page=True, remaining_quota=1, cards=(c_prog,), frame_valid=True)
        v_claim = br.BountyBoardView(on_page=True, remaining_quota=1, cards=(c_claim,), frame_valid=True)
        v_reward = br.BountyBoardView(on_page=True, reward_overlay=True, frame_valid=True)
        v_done = br.BountyBoardView(on_page=True, remaining_quota=0, cards=(), frame_valid=True)

        with mock.patch.object(task, "_bounty_open_board", side_effect=[v_avail, v_prog, v_claim, v_done]), \
                mock.patch.object(task, "_bounty_read_view", side_effect=[v_prog, v_reward, v_done]), \
                mock.patch.object(task, "_bounty_execute_track_and_fight", return_value="completed"):
            # 设置 2 轮以便接取 -> 追踪 -> 领奖
            task.config["Bounty Max Rounds"] = 2
            result = task._run_auto_bounty()

        self.assertIn("接取 1 张", result)
        self.assertIn("执行 1 轮", result)
        self.assertIn("领奖 1 次", result)
        self.assertFalse(task._claim_journal_override.pending)
        actions = [e[2] for e in task._claim_journal_override.events if e[0] == "begin"]
        self.assertEqual(actions, ["accept_bounty", "claim_bounty"])

    def test_manual_evidence_stop_and_risk_block(self):
        task_ev = FakeBountyTask({"Run Auto Bounty": True, "Bounty Max Rounds": 2})
        c_prog = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        v_prog = br.BountyBoardView(on_page=True, remaining_quota=1, cards=(c_prog,), frame_valid=True)
        with mock.patch.object(task_ev, "_bounty_open_board", return_value=v_prog), \
                mock.patch.object(task_ev, "_bounty_execute_track_and_fight", return_value="manual_evidence"):
            result = task_ev._run_auto_bounty()
        self.assertIn("证物提交", result)

        task_risk = FakeBountyTask({"Run Auto Bounty": True})
        v_risk = br.BountyBoardView(on_page=True, risk_hits=("付费刷新",), frame_valid=True)
        with mock.patch.object(task_risk, "_bounty_open_board", return_value=v_risk):
            with self.assertRaises(TaskDisabledException):
                task_risk._run_auto_bounty()
        self.assertIn("bounty_risk_blocked", task_risk.shots)

        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = False
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            shell = AutoBountyTask()
        self.assertFalse(shell.visible)
        self.assertFalse(shell.default_config["启用自动悬赏"])

    def test_combat_round_without_receipt_times_out_as_failure(self):
        """打一轮战斗后未观察到通关回执：超时必须失败取证，不能冒充 completed。"""
        task = FakeBountyTask({
            "Run Auto Bounty": True,
            "Bounty Auto Combat": True,
            "Max Combat Seconds": 10,
        })
        task.fake_in_combat = True
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        decision = br.BountyDecision(action="track", card=card, box=B("追踪", 500, 500))
        clock = FakeClock(step=5.0)
        with mock.patch("tasks.bounty.time.time", side_effect=clock.time):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._bounty_execute_track_and_fight(decision)
        self.assertIn("通关回执", str(ctx.exception))
        self.assertIn("bounty_combat_unverified", task.shots)
        self.assertGreaterEqual(len(task.combat_round_calls), 1)

    def test_timeout_without_combat_never_claims_completed(self):
        """战斗模板始终未命中（in_combat False）时，超时同样失败取证而不是 completed。"""
        task = FakeBountyTask({
            "Run Auto Bounty": True,
            "Bounty Auto Combat": True,
            "Max Combat Seconds": 10,
        })
        task.fake_in_combat = False
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        decision = br.BountyDecision(action="track", card=card, box=B("追踪", 500, 500))
        clock = FakeClock(step=20.0)
        with mock.patch("tasks.bounty.time.time", side_effect=clock.time):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._bounty_execute_track_and_fight(decision)
        self.assertIn("通关回执", str(ctx.exception))
        self.assertEqual(task.combat_round_calls, [])
        self.assertIn("bounty_combat_unverified", task.shots)

    def test_combat_completion_requires_receipt_text(self):
        """战斗回合结束后观察到「悬赏完成」回执，才返回 completed。"""
        task = FakeBountyTask({"Run Auto Bounty": True, "Bounty Auto Combat": True})
        task.fake_in_combat = True
        task.combat_round_effects = [
            lambda t: (setattr(t, "fake_in_combat", False), setattr(t, "ocr_texts", ["悬赏完成"])),
        ]
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        decision = br.BountyDecision(action="track", card=card, box=B("追踪", 500, 500))
        self.assertEqual(task._bounty_execute_track_and_fight(decision), "completed")
        self.assertEqual(len(task.combat_round_calls), 1)
        self.assertEqual(task.shots, [])

    def test_auto_combat_disabled_tracks_without_counting_completed(self):
        """关闭自动战斗时只追踪、不计完成；外层摘要不能写成「执行 1 轮」。"""
        task = FakeBountyTask({
            "Run Auto Bounty": True,
            "Bounty Auto Combat": False,
            "Bounty Max Rounds": 1,
        })
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        view = br.BountyBoardView(on_page=True, remaining_quota=1, cards=(card,), frame_valid=True)
        decision = br.BountyDecision(action="track", card=card, box=B("追踪", 500, 500))
        self.assertEqual(task._bounty_execute_track_and_fight(decision), "tracked")
        with mock.patch.object(task, "_bounty_open_board", return_value=view), \
                mock.patch.object(task, "_bounty_execute_track_and_fight", return_value="tracked"):
            result = task._run_auto_bounty()
        self.assertNotIn("执行 1 轮", result)
        self.assertIn("未判定完成", result)

    def test_custom_runner_empty_result_is_not_completed(self):
        """自定义战斗回调返回空/未知结果时不能默认成 completed。"""
        task = FakeBountyTask({"Run Auto Bounty": True, "Bounty Auto Combat": True})
        task._bounty_combat_runner = lambda card: None
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        decision = br.BountyDecision(action="track", card=card, box=B("追踪", 500, 500))
        with self.assertRaises(TaskDisabledException) as ctx:
            task._bounty_execute_track_and_fight(decision)
        self.assertIn("未识别结果", str(ctx.exception))
        self.assertIn("bounty_combat_unverified", task.shots)

    def test_unknown_track_outcome_is_not_counted_completed(self):
        """追踪流程返回非约定结果时失败取证，不累加「执行 N 轮」。"""
        task = FakeBountyTask({"Run Auto Bounty": True, "Bounty Max Rounds": 1})
        card = br.BountyCard(1, "巡街清剿：河岸", "patrol", 2, "in_progress", B("追踪", 500, 500))
        view = br.BountyBoardView(on_page=True, remaining_quota=1, cards=(card,), frame_valid=True)
        with mock.patch.object(task, "_bounty_open_board", return_value=view), \
                mock.patch.object(task, "_bounty_execute_track_and_fight", return_value="mystery"):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._run_auto_bounty()
        self.assertIn("未识别结果", str(ctx.exception))
        self.assertIn("bounty_outcome_unverified", task.shots)


if __name__ == "__main__":
    unittest.main(verbosity=2)
