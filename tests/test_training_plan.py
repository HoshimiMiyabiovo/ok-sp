"""历练增强纯逻辑测试：副本清单/查询、预算/倍率/预留/场次/难度/周本/队列/余额核对。

全部离线：不抓帧、不点击、不依赖任务运行时。语义对照参考实现（Els00Qan/ok-sp daily.py、
Xicheng-Z/ok-sp docs/daily.md）与任务要求；夹具均为假数据。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks import training_dungeons, training_plan, training_rules


class TrainingDungeonsTest(unittest.TestCase):
    def test_five_categories_and_xingzhuang_entries(self):
        self.assertEqual(training_dungeons.category_names(),
                         ("日常筹备", "潜质探索", "行装整顿", "手法积累", "重案回顾"))
        self.assertEqual(set(training_dungeons.TRAINING_CATEGORIES),
                         set(training_dungeons.category_names()))
        names = training_dungeons.dungeon_names("行装整顿")
        self.assertEqual(names, ("狼王的狩猎", "督察的管制", "乱党的骚动", "滚石的炮火", "异国的挑战", "骑士的决斗"))
        for name in names:
            item = training_dungeons.find_dungeon("行装整顿", name)
            self.assertIsNotNone(item)
            self.assertEqual(item["stamina"], 30)
            self.assertEqual(training_dungeons.training_cost("行装整顿", name), 30)
            self.assertEqual(training_dungeons.category_of(name), "行装整顿")

    def test_existing_entries_remain_compatible(self):
        practice = training_dungeons.find_dungeon("日常筹备", "实战锻炼")
        self.assertEqual(practice, {"name": "实战锻炼", "subtitle": "阅历提升材料",
                                    "stamina": 30, "row": 1, "col": 1})
        self.assertEqual(training_dungeons.dungeon_names("日常筹备"),
                         ("实战锻炼", "动机分析", "资金筹集"))
        self.assertEqual(len(training_dungeons.dungeon_names("潜质探索")), 7)
        self.assertEqual(training_dungeons.dungeon_names("手法积累"),
                         ("英雄的道路", "护卫的刚韧", "凶手的执意",
                          "亡者的谕示", "救星的援手", "证人的裁决"))
        self.assertEqual(training_dungeons.dungeon_names("重案回顾"), ("永恒与瞬息", "告别与焚毁"))
        self.assertEqual(training_dungeons.training_cost("重案回顾", "永恒与瞬息"), 60)
        self.assertEqual(training_dungeons.training_cost("重案回顾", "告别与焚毁"), 60)
        # 腐化实验旧截图被裁切（stamina=None），按分类默认 30。
        self.assertEqual(training_dungeons.training_cost("潜质探索", "腐化实验"), 30)

    def test_query_helpers_and_validation(self):
        self.assertIsNone(training_dungeons.get_category("不存在"))
        self.assertEqual(training_dungeons.dungeons_in("不存在"), ())
        self.assertIsNone(training_dungeons.find_dungeon("日常筹备", "狼王的狩猎"))
        self.assertIsNone(training_dungeons.category_of("不存在"))
        self.assertEqual(training_dungeons.validate_selection("日常筹备", "实战锻炼"), "")
        self.assertIn("未知历练分类", training_dungeons.validate_selection("不存在", "实战锻炼"))
        self.assertIn("没有副本", training_dungeons.validate_selection("日常筹备", "狼王的狩猎"))
        self.assertTrue(training_dungeons.is_weekly("重案回顾"))
        self.assertFalse(training_dungeons.is_weekly("日常筹备"))


class PlanDefaultsAndConfigTest(unittest.TestCase):
    def test_default_config_matches_old_behavior(self):
        cfg = training_plan.TRAINING_PLAN_DEFAULT_CONFIG
        self.assertEqual(cfg["Training Category"], "日常筹备")
        self.assertEqual(cfg["Training Dungeon"], "实战锻炼")
        self.assertEqual(cfg["Training Difficulty"], "auto")
        self.assertFalse(cfg["Training Select Difficulty"])
        self.assertEqual(cfg["Training Multiplier"], "single")
        self.assertFalse(cfg["Training Drain All"])
        self.assertEqual(cfg["Training Max Runs"], 1)
        self.assertEqual(cfg["Training Stamina Budget"], 0)
        self.assertEqual(cfg["Training Reserve Stamina"], 0)
        self.assertEqual(cfg["Training Queue"], "")
        self.assertEqual(set(training_plan.TRAINING_PLAN_CONFIG_DESCRIPTION), set(cfg))

    def test_default_plan_is_one_single_round(self):
        plan = training_plan.plan_rounds(stamina=120)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.reason, "")
        self.assertEqual(plan.stop_code, "")
        self.assertEqual(plan.category, "日常筹备")
        self.assertEqual(plan.dungeon, "实战锻炼")
        self.assertEqual(plan.unit, 30)
        self.assertEqual(plan.planned_rounds, 1)
        self.assertIsNone(plan.difficulty)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30)])
        self.assertEqual(plan.rounds[0].stamina_before, 120)
        self.assertEqual(plan.rounds[0].stamina_after, 90)
        self.assertEqual(plan.total_cost, 30)
        self.assertEqual(plan.stamina_after, 90)
        self.assertIsNone(plan.effective_budget)
        self.assertIsNone(plan.remaining_budget)

    def test_config_mapping_keys(self):
        plan = training_plan.plan_rounds(stamina=120, config={
            "Training Category": "行装整顿", "Training Dungeon": "狼王的狩猎",
            "Training Max Runs": "2", "Training Stamina Budget": "60",
            "Training Multiplier": "single", "Training Reserve Stamina": "0",
        })
        self.assertTrue(plan.ok)
        self.assertEqual(plan.category, "行装整顿")
        self.assertEqual(plan.dungeon, "狼王的狩猎")
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30), (1, 30)])
        self.assertEqual(plan.remaining_budget, 0)

    def test_invalid_config_values(self):
        cases = [
            ({"Training Category": "不存在"}, "未知历练分类"),
            ({"Training Dungeon": "不存在"}, "没有副本"),
            ({"Training Multiplier": "triple"}, "Training Multiplier"),
            ({"Training Max Runs": 0}, "Training Max Runs"),
            ({"Training Max Runs": 9}, "Training Max Runs"),
            ({"Training Max Runs": True}, "Training Max Runs"),
            ({"Training Stamina Budget": -1}, "Training Stamina Budget"),
            ({"Training Stamina Budget": 241}, "Training Stamina Budget"),
            ({"Training Reserve Stamina": -1}, "Training Reserve Stamina"),
            ({"Training Reserve Stamina": 241}, "Training Reserve Stamina"),
            ({"Training Difficulty": "7"}, "Training Difficulty"),
            ({"Training Difficulty": "三阶", "Training Select Difficulty": False}, "未开启 Training Select Difficulty"),
            ({"Training Queue": "不存在x2", "Training Stamina Budget": 60}, "没有副本"),
        ]
        for config, fragment in cases:
            with self.subTest(config=config):
                plan = training_plan.plan_from_config(stamina=120, config=config)
                self.assertFalse(plan.ok)
                self.assertEqual(plan.rounds, ())
                self.assertIn(fragment, plan.reason)

    def test_missing_scene_stamina_is_rejected(self):
        for stamina in (None, -1, "120", True):
            plan = training_plan.plan_rounds(stamina=stamina)
            self.assertFalse(plan.ok)
            self.assertIn("场景精力", plan.reason)


class BudgetAndRoundsTest(unittest.TestCase):
    def test_budget_includes_first_round(self):
        plan = training_plan.plan_rounds(stamina=240, budget=30, max_runs=2, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30)])
        self.assertEqual(plan.stop_code, "budget_exhausted")
        self.assertIn("预算不足", plan.reason)
        self.assertEqual(plan.remaining_budget, 0)

    def test_multi_round_requires_budget(self):
        plan = training_plan.plan_rounds(stamina=240, budget=0, max_runs=2)
        self.assertFalse(plan.ok)
        self.assertIn("必须填写本轮精力预算", plan.reason)
        self.assertEqual(plan.rounds, ())
        # 总场次=1 时预算 0 合法（不设预算上限，只打这一场）
        plan1 = training_plan.plan_rounds(stamina=240, budget=0, max_runs=1)
        self.assertTrue(plan1.ok)
        self.assertEqual(plan1.planned_rounds, 1)
        self.assertIsNone(plan1.effective_budget)

    def test_budget_max_runs_and_balance_take_strictest(self):
        # 余额最严：60 点只够 2 场单倍
        plan = training_plan.plan_rounds(stamina=60, budget=240, max_runs=3, multiplier="single")
        self.assertEqual(plan.planned_rounds, 2)
        self.assertEqual(plan.stop_code, "insufficient_stamina")
        self.assertEqual(plan.stamina_after, 0)
        # 场次最严
        plan = training_plan.plan_rounds(stamina=240, budget=240, max_runs=2, multiplier="single")
        self.assertEqual(plan.planned_rounds, 2)
        self.assertEqual(plan.stop_code, "")
        self.assertEqual(plan.reason, "")
        # 预算最严（90 点 3 场单倍 → 3 场正好用完）
        plan = training_plan.plan_rounds(stamina=240, budget=90, max_runs=4, multiplier="single")
        self.assertEqual(plan.planned_rounds, 3)
        self.assertEqual(plan.total_cost, 90)
        self.assertEqual(plan.stop_code, "budget_exhausted")

    def test_budget_not_multiple_of_unit_stops_cleanly(self):
        plan = training_plan.plan_rounds(stamina=240, budget=50, max_runs=2, multiplier="single")
        self.assertEqual(plan.planned_rounds, 1)
        self.assertEqual(plan.remaining_budget, 20)
        self.assertEqual(plan.stop_code, "budget_exhausted")


class MultiplierTest(unittest.TestCase):
    def test_double_never_downgrades(self):
        plan = training_plan.plan_rounds(stamina=50, budget=120, max_runs=2, multiplier="double")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.rounds, ())
        self.assertEqual(plan.stop_code, "insufficient_stamina")
        self.assertIn("精力不足", plan.reason)
        plan = training_plan.plan_rounds(stamina=240, budget=30, max_runs=2, multiplier="double")
        self.assertEqual(plan.rounds, ())
        self.assertEqual(plan.stop_code, "budget_exhausted")
        # 90 预算 double 只能打 1 场（60），剩 30 不够双倍就停，不降级成单倍
        plan = training_plan.plan_rounds(stamina=240, budget=90, max_runs=3, multiplier="double")
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60)])
        self.assertEqual(plan.remaining_budget, 30)
        self.assertEqual(plan.stop_code, "budget_exhausted")

    def test_auto_prefers_double_when_budget_and_balance_allow(self):
        # 预算 90、每份 30、余额充足：先领 60 再领 30（参考实现使用说明.md）
        plan = training_plan.plan_rounds(stamina=240, budget=90, max_runs=3, multiplier="auto")
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60), (1, 30)])
        self.assertEqual(plan.total_cost, 90)
        self.assertEqual(plan.remaining_budget, 0)
        self.assertEqual(plan.stop_code, "budget_exhausted")

    def test_auto_downgrades_to_single_when_double_not_affordable(self):
        plan = training_plan.plan_rounds(stamina=80, budget=90, max_runs=2, multiplier="auto")
        # 80 够双倍 60，剩 20 不够单倍 30 → 1 场双倍
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60)])
        self.assertEqual(plan.stop_code, "insufficient_stamina")
        plan = training_plan.plan_rounds(stamina=240, budget=45, max_runs=2, multiplier="auto")
        # 45 不够双倍 60，够单倍 30 → 单倍
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30)])
        self.assertEqual(plan.stop_code, "budget_exhausted")

    def test_auto_with_zero_budget_single_round_can_double(self):
        plan = training_plan.plan_rounds(stamina=120, budget=0, max_runs=1, multiplier="auto")
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60)])
        plan = training_plan.plan_rounds(stamina=50, budget=0, max_runs=1, multiplier="auto")
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30)])

    def test_reserve_kept_after_each_claim(self):
        # 余额 120、预留 60：第一场双倍后剩 60 >= 60；第二场单倍后剩 30 < 60 → 停
        plan = training_plan.plan_rounds(stamina=120, budget=90, max_runs=3,
                                         multiplier="auto", reserve=60)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60)])
        self.assertEqual(plan.stamina_after, 60)
        self.assertEqual(plan.stop_code, "reserve_protected")
        self.assertIn("预留精力", plan.reason)
        # double 遇到预留不足不降级
        plan = training_plan.plan_rounds(stamina=90, budget=120, max_runs=2,
                                         multiplier="double", reserve=60)
        self.assertEqual(plan.rounds, ())
        self.assertEqual(plan.stop_code, "reserve_protected")
        # auto 余额不够双倍但够单倍且守预留 → 单倍
        plan = training_plan.plan_rounds(stamina=110, budget=120, max_runs=2,
                                         multiplier="auto", reserve=60)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 30)])
        self.assertEqual(plan.stop_code, "reserve_protected")
        # 预留 0 不限制
        plan = training_plan.plan_rounds(stamina=120, budget=120, max_runs=2,
                                         multiplier="single", reserve=0)
        self.assertEqual(plan.planned_rounds, 2)


class DifficultyTest(unittest.TestCase):
    def test_auto_uses_highest_unlocked(self):
        plan = training_plan.plan_rounds(stamina=120, difficulty="auto",
                                         select_difficulty=True, max_unlocked=4)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.difficulty, 4)
        self.assertEqual(plan.rounds[0].difficulty, 4)

    def test_auto_requires_max_unlocked(self):
        plan = training_plan.plan_rounds(stamina=120, difficulty="auto",
                                         select_difficulty=True, max_unlocked=None)
        self.assertFalse(plan.ok)
        self.assertIn("最高已解锁", plan.reason)

    def test_explicit_difficulty_and_lock_check(self):
        plan = training_plan.plan_rounds(stamina=120, difficulty="三阶",
                                         select_difficulty=True, max_unlocked=6)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.difficulty, 3)
        plan = training_plan.plan_rounds(stamina=120, difficulty=5,
                                         select_difficulty=True, max_unlocked=4)
        self.assertFalse(plan.ok)
        self.assertIn("未解锁", plan.reason)
        plan = training_plan.plan_rounds(stamina=120, difficulty=5,
                                         select_difficulty=True, max_unlocked=None)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.difficulty, 5)

    def test_select_difficulty_disabled_keeps_current(self):
        plan = training_plan.plan_rounds(stamina=120, difficulty="auto",
                                         select_difficulty=False, max_unlocked=6)
        self.assertTrue(plan.ok)
        self.assertIsNone(plan.difficulty)
        self.assertEqual(plan.difficulty_requested, "auto")
        plan = training_plan.plan_rounds(stamina=120, difficulty=3,
                                         select_difficulty=False, max_unlocked=6)
        self.assertFalse(plan.ok)
        self.assertIn("未开启 Training Select Difficulty", plan.reason)

    def test_normalize_difficulty_and_labels(self):
        self.assertEqual(training_plan.normalize_difficulty("AUTO"), ("auto", ""))
        self.assertEqual(training_plan.normalize_difficulty("1"), (1, ""))
        self.assertEqual(training_plan.normalize_difficulty("六阶"), (6, ""))
        self.assertEqual(training_plan.normalize_difficulty(4), (4, ""))
        self.assertIsNone(training_plan.normalize_difficulty(0)[0])
        self.assertEqual(training_plan.difficulty_label("auto"), "自动（最高已解锁）")
        self.assertEqual(training_plan.difficulty_label(2), "二阶")
        self.assertEqual(training_plan.difficulty_label(None), "沿用当前所选")


class WeeklyTest(unittest.TestCase):
    def test_weekly_unit_is_60_and_single_only(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=120, max_runs=2, multiplier="single", weekly_reward_remaining=3)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.unit, 60)
        self.assertEqual([(r.multiplier, r.cost, r.weekly) for r in plan.rounds],
                         [(1, 60, True), (1, 60, True)])
        self.assertEqual(plan.total_cost, 120)
        self.assertEqual(plan.weekly_reward_remaining, 3)
        self.assertFalse(plan.weekly_trial)

    def test_weekly_double_is_rejected_without_downgrade(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=120, max_runs=1, multiplier="double", weekly_reward_remaining=1)
        self.assertFalse(plan.ok)
        self.assertIn("不降级", plan.reason)
        self.assertEqual(plan.rounds, ())

    def test_weekly_auto_uses_single_tier(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=120, max_runs=2, multiplier="auto", weekly_reward_remaining=2)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(1, 60), (1, 60)])

    def test_weekly_quota_exhausted_plans_one_trial_round(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=0, max_runs=1, multiplier="single", weekly_reward_remaining=0)
        self.assertTrue(plan.ok)
        self.assertTrue(plan.weekly_trial)
        self.assertEqual(plan.stop_code, "weekly_trial")
        self.assertEqual(plan.planned_rounds, 1)
        rnd = plan.rounds[0]
        self.assertTrue(rnd.trial)
        self.assertEqual((rnd.multiplier, rnd.cost), (1, 0))
        self.assertEqual(plan.total_cost, 0)
        self.assertEqual(plan.stamina_after, 240)
        # 余额不足 60 时无奖励试炼也不进（参考实现：自动清体力不足 60 跳过）
        plan = training_plan.plan_rounds(
            stamina=59, category="重案回顾", dungeon="永恒与瞬息",
            budget=0, max_runs=1, multiplier="single", weekly_reward_remaining=0)
        self.assertEqual(plan.rounds, ())
        self.assertEqual(plan.stop_code, "insufficient_stamina")
        self.assertIn("无奖励试炼", plan.reason)

    def test_weekly_quota_runs_out_mid_plan_then_trial(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=180, max_runs=3, multiplier="single", weekly_reward_remaining=1)
        self.assertEqual([(r.cost, r.trial) for r in plan.rounds], [(60, False), (0, True)])
        self.assertTrue(plan.weekly_trial)
        self.assertEqual(plan.stop_code, "weekly_trial")
        self.assertEqual(plan.total_cost, 60)
        self.assertEqual(plan.stamina_after, 180)

    def test_weekly_requires_quota_and_respects_budget_reserve(self):
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=120, max_runs=1, multiplier="single", weekly_reward_remaining=None)
        self.assertFalse(plan.ok)
        self.assertIn("本周剩余奖励次数", plan.reason)
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            budget=60, max_runs=1, multiplier="single", reserve=200, weekly_reward_remaining=1)
        self.assertEqual(plan.rounds, ())
        self.assertEqual(plan.stop_code, "reserve_protected")


class QueueTest(unittest.TestCase):
    def test_queue_shares_budget_multiplier_reserve(self):
        plan = training_plan.plan_queue(
            "实战锻炼x2;动机分析x1", stamina=240, budget=120, multiplier="auto", reserve=0)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.dungeon, r.multiplier, r.cost) for r in plan.rounds],
                         [("实战锻炼", 2, 60), ("实战锻炼", 2, 60)])
        self.assertEqual(plan.total_cost, 120)
        self.assertEqual(plan.stop_code, "budget_exhausted")
        self.assertEqual(plan.max_runs, 3)
        self.assertEqual(len(plan.items), 2)

    def test_queue_accepts_category_prefix_and_repeats(self):
        plan = training_plan.plan_queue(
            "行装整顿/狼王的狩猎x2;日常筹备/实战锻炼x1;行装整顿/狼王的狩猎x1",
            stamina=240, budget=120, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.category, r.dungeon) for r in plan.rounds],
                         [("行装整顿", "狼王的狩猎"), ("行装整顿", "狼王的狩猎"),
                          ("日常筹备", "实战锻炼"), ("行装整顿", "狼王的狩猎")])
        self.assertEqual(plan.total_cost, 120)

    def test_queue_json_and_sequence_forms(self):
        plan = training_plan.plan_queue(
            '[{"category": "日常筹备", "dungeon": "实战锻炼", "runs": 2}, '
            '{"dungeon": "资金筹集", "runs": 1}]',
            stamina=120, budget=90, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.dungeon, r.cost) for r in plan.rounds],
                         [("实战锻炼", 30), ("实战锻炼", 30), ("资金筹集", 30)])
        plan = training_plan.plan_queue(
            [("行装整顿", "滚石的炮火", 2)], stamina=120, budget=60, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.category, r.dungeon) for r in plan.rounds],
                         [("行装整顿", "滚石的炮火"), ("行装整顿", "滚石的炮火")])
        plan = training_plan.plan_queue(
            [("督察的管制", 1)], stamina=120, budget=30, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.rounds[0].category, "行装整顿")

    def test_invalid_queue_reports_reason_without_rounds(self):
        cases = [
            ("", "队列为空"),
            (";；", "队列为空"),
            ("实战锻炼x0", "场次"),
            ("实战锻炼x9", "场次"),
            ("实战锻炼x2;动机分析x1;资金筹集x1;实战锻炼x1;动机分析x1;资金筹集x1;实战锻炼x1;动机分析x1;资金筹集x1", "最多 8 项"),
            ("日常筹备/狼王的狩猎x1", "没有副本"),
            ("不存在x1", "没有副本"),
            ("实战锻炼x2", "必须填写本轮精力预算"),
            ("[1, 2, 3, 4]", "类型不支持"),
        ]
        for raw, fragment in cases:
            with self.subTest(raw=raw):
                budget = 0 if "必须填写" in fragment else 120
                plan = training_plan.plan_queue(raw, stamina=240, budget=budget, multiplier="single")
                self.assertFalse(plan.ok)
                self.assertEqual(plan.rounds, ())
                self.assertIn(fragment, plan.reason)

    def test_queue_with_weekly_item(self):
        plan = training_plan.plan_queue(
            "重案回顾/永恒与瞬息x1;实战锻炼x1", stamina=240, budget=120,
            multiplier="single", weekly_reward_remaining=1)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.category, r.dungeon, r.cost, r.weekly) for r in plan.rounds],
                         [("重案回顾", "永恒与瞬息", 60, True), ("日常筹备", "实战锻炼", 30, False)])
        self.assertEqual(plan.total_cost, 90)
        # 周本次数 0：只打一场无奖励试炼并停止后续队列
        plan = training_plan.plan_queue(
            "重案回顾/永恒与瞬息x1;实战锻炼x1", stamina=240, budget=120,
            multiplier="single", weekly_reward_remaining=0)
        self.assertTrue(plan.ok)
        self.assertTrue(plan.weekly_trial)
        self.assertEqual([(r.trial, r.cost) for r in plan.rounds], [(True, 0)])
        self.assertEqual(plan.stop_code, "weekly_trial")

    def test_plan_from_config_prefers_queue(self):
        config = dict(training_plan.TRAINING_PLAN_DEFAULT_CONFIG)
        config.update({"Training Queue": "实战锻炼x2;动机分析x1",
                       "Training Stamina Budget": 90, "Training Multiplier": "auto"})
        plan = training_plan.plan_from_config(config, stamina=240)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.dungeon, r.multiplier) for r in plan.rounds],
                         [("实战锻炼", 2), ("实战锻炼", 1)])
        config["Training Queue"] = ""
        plan = training_plan.plan_from_config(config, stamina=240)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.category, "日常筹备")
        self.assertEqual(plan.dungeon, "实战锻炼")


class VerifyAndSummaryTest(unittest.TestCase):
    def test_verify_scene_stamina(self):
        self.assertEqual(training_plan.verify_scene_stamina(90, 90), (True, ""))
        ok, reason = training_plan.verify_scene_stamina(90, 80)
        self.assertFalse(ok)
        self.assertIn("低于预期", reason)
        ok, reason = training_plan.verify_scene_stamina(90, 91)
        self.assertFalse(ok)
        self.assertIn("高于预期", reason)
        self.assertEqual(training_plan.verify_scene_stamina(90, 93, tolerance=3), (True, ""))
        # 2026-12-27 实机：允许多轮间的自然恢复（向上 ≤ tolerance），向下即使带容差也不放宽
        self.assertEqual(training_plan.verify_scene_stamina(162, 163, tolerance=3), (True, ""))
        self.assertFalse(training_plan.verify_scene_stamina(90, 89, tolerance=3)[0])
        self.assertFalse(training_plan.verify_scene_stamina(90, 94, tolerance=3)[0])
        ok, reason = training_plan.verify_scene_stamina(90, None)
        self.assertFalse(ok)
        self.assertIn("未读到场景精力", reason)
        self.assertFalse(training_plan.verify_scene_stamina(None, 90)[0])

    def test_verify_stamina_after_claim(self):
        self.assertEqual(training_plan.verify_stamina_after_claim(120, 30, 90), (True, ""))
        ok, reason = training_plan.verify_stamina_after_claim(120, 30, 80)
        self.assertFalse(ok)
        self.assertIn("低于预期", reason)
        ok, reason = training_plan.verify_stamina_after_claim(20, 30, 0)
        self.assertFalse(ok)
        self.assertIn("不足以扣除", reason)
        self.assertTrue(training_plan.verify_stamina_after_claim(120, 30, 93, tolerance=3)[0])

    def test_choose_claim_multiplier(self):
        self.assertEqual(training_plan.choose_claim_multiplier(
            "single", unit=30, stamina=120), (1, 30, "", ""))
        self.assertEqual(training_plan.choose_claim_multiplier(
            "double", unit=30, stamina=120), (2, 60, "", ""))
        self.assertEqual(training_plan.choose_claim_multiplier(
            "double", unit=30, stamina=50)[0], 0)
        self.assertEqual(training_plan.choose_claim_multiplier(
            "auto", unit=30, stamina=120, remaining_budget=90)[:2], (2, 60))
        self.assertEqual(training_plan.choose_claim_multiplier(
            "auto", unit=30, stamina=120, remaining_budget=30)[:2], (1, 30))
        self.assertEqual(training_plan.choose_claim_multiplier(
            "auto", unit=30, stamina=120, remaining_budget=0)[0], 0)
        self.assertEqual(training_plan.choose_claim_multiplier(
            "auto", unit=30, stamina=120, reserve=100)[2], "reserve_protected")
        self.assertEqual(training_plan.choose_claim_multiplier(
            "auto", unit=60, stamina=240, weekly=True)[:2], (1, 60))
        self.assertEqual(training_plan.choose_claim_multiplier(
            "double", unit=60, stamina=240, weekly=True)[2], "weekly_double_unsupported")

    def test_plan_summary_mentions_key_facts(self):
        plan = training_plan.plan_rounds(stamina=120, budget=90, max_runs=3, multiplier="auto")
        summary = training_plan.plan_summary(plan)
        self.assertIn("历练计划 2 场", summary)
        self.assertIn("倍率=auto", summary)
        self.assertIn("共消耗 90 精力", summary)
        self.assertIn("预算 90", summary)
        self.assertIn("提前停止", summary)
        invalid = training_plan.plan_rounds(stamina=120, budget=0, max_runs=2)
        self.assertIn("历练计划非法", training_plan.plan_summary(invalid))
        self.assertEqual(training_plan.plan_summary(None), "无历练计划")


class DrainAllTest(unittest.TestCase):
    def test_drain_all_single_double_and_auto_until_unaffordable(self):
        # 单倍：240 精力打满 8 场
        plan = training_plan.plan_rounds(stamina=240, drain_all=True, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertTrue(plan.drain_all)
        self.assertEqual(plan.max_runs, 0)
        self.assertIsNone(plan.effective_budget)
        self.assertEqual(plan.planned_rounds, 8)
        self.assertEqual(plan.total_cost, 240)
        self.assertEqual(plan.stamina_after, 0)
        self.assertEqual(plan.stop_code, "insufficient_stamina")

        # 溢出体力（>240）：不受 8 场 / 240 预算限制，打到不能打为止
        plan = training_plan.plan_rounds(stamina=350, drain_all=True, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.planned_rounds, 11)
        self.assertEqual(plan.total_cost, 330)
        self.assertEqual(plan.stamina_after, 20)
        self.assertEqual(plan.stop_code, "insufficient_stamina")

        # 双倍：不降级，150 精力只打 2 场 x2，剩 30 停止
        plan = training_plan.plan_rounds(stamina=150, drain_all=True, multiplier="double")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60), (2, 60)])
        self.assertEqual(plan.stamina_after, 30)
        self.assertEqual(plan.stop_code, "insufficient_stamina")

        # 自动：优先双倍，剩余 30 自动降单倍清零
        plan = training_plan.plan_rounds(stamina=150, drain_all=True, multiplier="auto")
        self.assertTrue(plan.ok)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds], [(2, 60), (2, 60), (1, 30)])
        self.assertEqual(plan.stamina_after, 0)
        self.assertEqual(plan.stop_code, "insufficient_stamina")

    def test_drain_all_ignores_max_runs_and_budget_but_respects_reserve(self):
        # 即使配置了 max_runs=1、budget=30（或 budget=0），清空体力仍忽略两者
        plan = training_plan.plan_rounds(
            stamina=240, drain_all=True, max_runs=1, budget=30, multiplier="auto", reserve=30)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.multiplier, r.cost) for r in plan.rounds],
                         [(2, 60), (2, 60), (2, 60), (1, 30)])
        self.assertEqual(plan.total_cost, 210)
        self.assertEqual(plan.stamina_after, 30)
        self.assertEqual(plan.stop_code, "reserve_protected")

        # 余额本来就不够打一场时返回 0 场且 ok=True
        plan0 = training_plan.plan_rounds(stamina=20, drain_all=True, multiplier="single")
        self.assertTrue(plan0.ok)
        self.assertEqual(plan0.rounds, ())
        self.assertEqual(plan0.stop_code, "insufficient_stamina")

    def test_drain_all_weekly_stops_when_quota_exhausted(self):
        # 周本清空体力：最多打满本周剩余次数，不追加 0 消耗无奖励试炼
        plan = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            drain_all=True, multiplier="single", weekly_reward_remaining=3)
        self.assertTrue(plan.ok)
        self.assertEqual([(r.cost, r.trial) for r in plan.rounds],
                         [(60, False), (60, False), (60, False)])
        self.assertFalse(plan.weekly_trial)
        self.assertEqual(plan.stamina_after, 60)
        self.assertEqual(plan.stop_code, "weekly_quota_exhausted")

        # 周本次数已用完：返回 0 场直接跳过
        plan0 = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            drain_all=True, multiplier="single", weekly_reward_remaining=0)
        self.assertTrue(plan0.ok)
        self.assertEqual(plan0.rounds, ())
        self.assertFalse(plan0.weekly_trial)
        self.assertEqual(plan0.stop_code, "weekly_quota_exhausted")

        # 周本 double 仍判非法
        bad = training_plan.plan_rounds(
            stamina=240, category="重案回顾", dungeon="永恒与瞬息",
            drain_all=True, multiplier="double", weekly_reward_remaining=2)
        self.assertFalse(bad.ok)
        self.assertIn("不降级", bad.reason)

    def test_drain_all_queue_and_summary(self):
        # 队列开启清空体力：先刷前序项，剩下精力用最后一项刷完，且不要求填预算
        plan = training_plan.plan_queue(
            "实战锻炼x2;动机分析x1", stamina=150, drain_all=True, budget=0, multiplier="single")
        self.assertTrue(plan.ok)
        self.assertEqual([r.dungeon for r in plan.rounds],
                         ["实战锻炼", "实战锻炼", "动机分析", "动机分析", "动机分析"])
        self.assertEqual(plan.stamina_after, 0)

        # plan_from_config 走配置键 Training Drain All
        plan_cfg = training_plan.plan_from_config(
            {"Training Drain All": True, "Training Multiplier": "auto"}, stamina=150)
        self.assertTrue(plan_cfg.ok)
        self.assertTrue(plan_cfg.drain_all)
        self.assertEqual(plan_cfg.planned_rounds, 3)
        summary = training_plan.plan_summary(plan_cfg)
        self.assertIn("清空体力模式", summary)
        self.assertIn("实战锻炼×清空", summary)


class RulesParsingTest(unittest.TestCase):
    def test_parse_difficulty_title(self):
        self.assertEqual(training_rules.parse_difficulty_title(["实战锻炼·三阶"]), ("实战锻炼", 3))
        self.assertEqual(training_rules.parse_difficulty_title(["狼王的狩猎 五阶"]), ("狼王的狩猎", 5))
        self.assertEqual(training_rules.parse_difficulty_title(["永恒与瞬息", "二阶"]), ("永恒与瞬息", 2))
        self.assertIsNone(training_rules.parse_difficulty_title(["实战锻炼"]))
        self.assertIsNone(training_rules.parse_difficulty_title(["实战锻炼·七阶"]))
        self.assertIsNone(training_rules.parse_difficulty_title([]))
        self.assertEqual(training_rules.parse_tier_label("四阶"), 4)
        self.assertIsNone(training_rules.parse_tier_label("七阶"))

    def test_parse_weekly_quota(self):
        self.assertEqual(training_rules.parse_weekly_quota(["本周可收取奖励次数:0/3"]), (0, 3))
        self.assertEqual(training_rules.parse_weekly_quota(["本周可收取奖励次数：2/3"]), (2, 3))
        self.assertEqual(training_rules.parse_weekly_quota(["本周可收取奖励次数", "1/3"]), (1, 3))
        self.assertIsNone(training_rules.parse_weekly_quota(["120/240"]))
        self.assertIsNone(training_rules.parse_weekly_quota(["本周可收取奖励次数:4/3"]))
        self.assertIsNone(training_rules.parse_weekly_quota(["本周可收取奖励次数:1/3", "本周可收取奖励次数:2/3"]))
        self.assertIsNone(training_rules.parse_weekly_quota([]))

    def test_weekly_no_reward_prompt(self):
        self.assertTrue(training_rules.weekly_no_reward_prompt(["提示", "可获得奖励次数已满，通过无法获得奖励，是否确认进入"]))
        self.assertFalse(training_rules.weekly_no_reward_prompt(["搭档", "开始战斗"]))
        self.assertTrue(training_rules.weekly_no_reward_prompt(["自定义提示：次数已满"], hint_text="次数已满"))
        self.assertFalse(training_rules.weekly_no_reward_prompt(["次数已满"], hint_text="其他"))

    def test_success_page_accepts_configured_texts(self):
        self.assertTrue(training_rules.is_training_success_page(["历练成功", "退出历练"]))
        self.assertTrue(training_rules.is_training_success_page(
            ["挑战成功", "离开"], success_text="挑战成功", exit_text="离开"))
        self.assertFalse(training_rules.is_training_success_page(["挑战成功", "离开"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
