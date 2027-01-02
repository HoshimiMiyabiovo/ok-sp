"""跟随「培养目标」刷本（tasks/training_goal.py + StaminaFlowMixin + TrainingFlowMixin）离线测试。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from ok import BaseTask, Box, TaskDisabledException

from tasks import stamina as stamina_mod
from tasks import training_goal as tg
from tasks.game_base import GameTaskBase
from tasks.stamina import StaminaFlowMixin, StaminaTask
from tasks.training_claim import TrainingClaimFlowMixin
from tasks.training_flow import (
    TRAINING_SESSION_CONFIG_DESCRIPTION,
    TRAINING_SESSION_DEFAULT_CONFIG,
    TrainingFlowMixin,
)


def B(name, x=0, y=0, w=100, h=30):
    return Box(x, y, w, h, 1.0, name)


class TrainingGoalRulesTest(unittest.TestCase):
    def test_default_config_and_descriptions_match(self):
        self.assertEqual(set(tg.TRAINING_GOAL_DEFAULT_CONFIG), set(tg.TRAINING_GOAL_CONFIG_DESCRIPTION))
        self.assertEqual(set(TRAINING_SESSION_DEFAULT_CONFIG), set(TRAINING_SESSION_CONFIG_DESCRIPTION))
        for key in tg.TRAINING_GOAL_DEFAULT_CONFIG:
            self.assertIn(key, TRAINING_SESSION_DEFAULT_CONFIG)
        self.assertFalse(tg.config_follow_goal({}))
        self.assertTrue(tg.config_follow_goal({"Training Follow Goal": True}))
        self.assertTrue(tg.config_follow_goal({"Training Category": "培养目标"}))
        self.assertTrue(tg.config_follow_goal({"历练分类": "培养目标"}))

    def test_parse_empty_state_ignores_left_sidebar_and_top_stamina(self):
        boxes = [
            B("培养目标", 260, 320, 120, 36),
            B("日常筹备", 260, 420, 120, 36),
            B("240/240", 1560, 60, 120, 36),
            B("当前暂无培养目标", 1000, 560, 260, 38),
        ]
        overview = tg.parse_goal_overview(boxes, (1920, 1080))
        self.assertEqual(overview.state, "empty")
        self.assertTrue(overview.empty_matched)
        self.assertEqual(overview.entries, ())
        self.assertEqual(overview.actionable, ())

    def test_parse_row_and_card_layouts_and_filter_completed(self):
        # 横向行布局：两条材料，第一条已达成，第二条未达成
        row_boxes = [
            B("日常筹备", 260, 420, 120, 36),  # 左侧栏应排除
            B("240/240", 1560, 60, 120, 36),  # 顶栏精力应排除
            B("潜质突破材料-燃烧", 680, 310, 220, 34),
            B("12/12", 1100, 310, 90, 34),
            B("已达成", 1300, 310, 90, 34),
            B("前往", 1520, 310, 80, 36),
            B("手法钻研材料-英雄", 680, 450, 220, 34),
            B("2/8", 1100, 450, 90, 34),
            B("前往", 1520, 450, 80, 36),
        ]
        overview = tg.parse_goal_overview(row_boxes, (1920, 1080))
        self.assertEqual(overview.state, "ready")
        self.assertEqual(len(overview.entries), 2)
        self.assertTrue(overview.entries[0].completed)
        self.assertEqual(overview.entries[0].dungeon, "燃烧实验")
        self.assertEqual((overview.entries[0].owned, overview.entries[0].needed), (12, 12))
        self.assertEqual(len(overview.actionable), 1)
        self.assertEqual(overview.actionable[0].category, "手法积累")
        self.assertEqual(overview.actionable[0].dungeon, "英雄的道路")
        self.assertEqual((overview.actionable[0].owned, overview.actionable[0].needed), (2, 8))

        # 卡片网格布局
        card_boxes = [
            B("瓶中小人胚胎", 700, 300, 160, 32),
            B("0/2", 740, 350, 80, 28),
            B("前往", 740, 420, 80, 34),
            B("狼王的狩猎", 1150, 300, 150, 32),
            B("3/10", 1185, 350, 80, 28),
            B("前往", 1185, 420, 80, 34),
        ]
        card_ov = tg.parse_goal_overview(card_boxes, (1920, 1080))
        self.assertEqual(card_ov.state, "ready")
        self.assertEqual(len(card_ov.actionable), 2)
        self.assertTrue(card_ov.actionable[0].weekly)
        self.assertEqual(card_ov.actionable[0].unit_cost, 60)
        self.assertEqual(card_ov.actionable[1].category, "行装整顿")
        self.assertEqual(card_ov.actionable[1].unit_cost, 30)

        # 范围筛选与双倍跳过周本
        entry, reason = tg.select_goal_entry(card_ov, scope="skip_weekly")
        self.assertEqual(reason, "")
        self.assertEqual(entry.dungeon, "狼王的狩猎")

        entry2, _ = tg.select_goal_entry(card_ov, scope="all", multiplier_mode="double")
        self.assertEqual(entry2.dungeon, "狼王的狩猎")

        entry3, _ = tg.select_goal_entry(card_ov, scope="潜质探索")
        self.assertIsNone(entry3)
        self.assertIn("潜质探索", _)

        # 全部已达成
        done_boxes = [
            B("燃烧实验", 700, 310, 150, 32),
            B("10/10", 1100, 310, 90, 32),
            B("前往", 1520, 310, 80, 34),
        ]
        done_ov = tg.parse_goal_overview(done_boxes, (1920, 1080))
        self.assertEqual(done_ov.state, "completed")
        self.assertEqual(done_ov.actionable, ())

    def test_top_nav_tab_bar_and_header_chrome_excluded_from_cards(self):
        """2027-01-01 实机截图布局：顶部「作战范式」等导航页签和表头说明不应混入卡片标签。"""
        boxes = [
            B("待办事项", 106, 36, 80, 27),
            B("240/240", 1563, 46, 132, 27),
            B("城中漫游", 350, 224, 94, 28),
            B("历练", 608, 220, 106, 36),
            B("假想实验", 924, 224, 97, 28),
            B("作战范式", 1213, 224, 96, 28),
            B("培养还需获取资源", 552, 301, 198, 30),
            B("仅显示当前危情等级所需材料", 1249, 300, 316, 31),
            B("于采集区获取", 602, 432, 162, 34),
            B("前往", 1487, 426, 74, 44),
            B("大世界击败【狼人】类敌人后获取", 602, 579, 290, 26),
            B("前往", 1487, 569, 72, 46),
            B("更换培养目标", 1397, 815, 150, 34),
        ]
        ov = tg.parse_goal_overview(boxes, (1919, 1079))
        self.assertEqual(ov.state, "ready")
        self.assertEqual(len(ov.entries), 2)
        self.assertEqual(ov.entries[0].label, "于采集区获取")
        self.assertTrue(ov.entries[0].non_stamina)
        self.assertEqual(ov.entries[1].label, "大世界击败【狼人】类敌人后获取")
        self.assertTrue(ov.entries[1].non_stamina)
        picked, reason = tg.select_goal_entry(ov, skip_non_stamina=True)
        self.assertIsNone(picked)
        self.assertIn("于采集区获取", reason)
        self.assertNotIn("作战范式", reason)

    def test_goal_fallback_normalization_and_config_builder(self):
        self.assertEqual(tg.normalize_goal_fallback(None), ("auto", ""))
        self.assertEqual(tg.normalize_goal_fallback(tg.GOAL_FALLBACK_AUTO_LABEL), ("auto", ""))
        self.assertEqual(tg.normalize_goal_fallback(tg.GOAL_FALLBACK_NONE_LABEL), ("none", ""))
        self.assertEqual(tg.normalize_goal_fallback(False), ("none", ""))
        self.assertEqual(tg.normalize_goal_fallback("手法积累 / 英雄的道路"), ("手法积累/英雄的道路", ""))
        self.assertEqual(tg.normalize_goal_fallback("英雄的道路"), ("手法积累/英雄的道路", ""))
        bad_val, bad_err = tg.normalize_goal_fallback("不存在/假本")
        self.assertEqual(bad_val, "")
        self.assertTrue(bad_err)

        none_cfg, none_err = tg.resolve_goal_fallback_config({tg.CONFIG_GOAL_FALLBACK: "none"})
        self.assertIsNone(none_cfg)
        self.assertEqual(none_err, "")

        custom_cfg, custom_err = tg.resolve_goal_fallback_config({
            "Training Follow Goal": True,
            "Training Category": "培养目标",
            "Training Queue": "实战锻炼x1",
            tg.CONFIG_GOAL_FALLBACK: "手法积累 / 英雄的道路",
            "Training Max Runs": 3,
            "Training Stamina Budget": 90,
        }, remaining_runs=2, remaining_budget=60)
        self.assertEqual(custom_err, "")
        self.assertFalse(custom_cfg["Training Follow Goal"])
        self.assertEqual(custom_cfg["Training Category"], "手法积累")
        self.assertEqual(custom_cfg["Training Dungeon"], "英雄的道路")
        self.assertEqual(custom_cfg["Training Queue"], "")
        self.assertEqual(custom_cfg["Training Max Runs"], 2)
        self.assertEqual(custom_cfg["Training Stamina Budget"], 60)

    def test_goal_fallback_auto_reads_chinese_base_dungeon_keys(self):
        """基础目标兜底：中文 StaminaTask 键（日常筹备副本等）直接传给 resolve 也能识别。"""
        zh_only, err = tg.resolve_goal_fallback_config({
            "历练分类": "培养目标",
            "日常筹备副本": "资金筹集",
            "清空体力": True,
        })
        self.assertEqual(err, "")
        self.assertEqual(zh_only["Training Category"], "日常筹备")
        self.assertEqual(zh_only["Training Dungeon"], "资金筹集")
        self.assertFalse(zh_only["Training Follow Goal"])

        # 非培养目标中文分类 + 对应副本键
        zh_cat, err2 = tg.resolve_goal_fallback_config({
            "历练分类": "行装整顿",
            "行装整顿副本": "狼王的狩猎",
        })
        self.assertEqual(err2, "")
        self.assertEqual(zh_cat["Training Category"], "行装整顿")
        self.assertEqual(zh_cat["Training Dungeon"], "狼王的狩猎")
        self.assertNotIn("历练分类", zh_cat)

        # 无按钮也无空态/完成词 -> unreadable
        bad_ov = tg.parse_goal_overview([B("加载中", 1000, 500, 120, 30)], (1920, 1080))
        self.assertEqual(bad_ov.state, "unreadable")

    def test_world_boss_and_region_goal_cards_are_non_stamina(self):
        # 2026-12-28 实机截图「培养目标 厄什栗」三条材料：燃烧实验 / 于采集区获取 / 大世界击败「狼人」类敌人后获取
        boxes = [
            B("燃烧实验", 620, 420, 160, 34),
            B("前往", 1500, 430, 80, 34),
            B("于采集区获取", 620, 600, 180, 34),
            B("前往", 1500, 610, 80, 34),
            B("大世界击败「狼人」类敌人后获取", 620, 760, 420, 34),
            B("前往", 1500, 770, 80, 34),
        ]
        ov = tg.parse_goal_overview(boxes, (1920, 1080))
        self.assertEqual(ov.state, "ready")
        self.assertEqual(len(ov.entries), 3)
        self.assertEqual(ov.entries[0].dungeon, "燃烧实验")
        self.assertFalse(ov.entries[0].non_stamina)
        self.assertTrue(ov.entries[1].non_stamina)
        self.assertEqual(ov.entries[2].category, "")
        self.assertEqual(ov.entries[2].dungeon, "")
        self.assertTrue(ov.entries[2].non_stamina)

        chosen, reason = tg.select_goal_entry(ov, skip_non_stamina=True)
        self.assertEqual(reason, "")
        self.assertEqual(chosen.dungeon, "燃烧实验")

        # 只剩大世界/采集途径时应跳过而不是选中后点前往卡住
        world_only = tg.parse_goal_overview([
            B("大世界击败「狼人」类敌人后获取", 620, 760, 420, 34),
            B("前往", 1500, 770, 80, 34),
        ], (1920, 1080))
        self.assertEqual(world_only.state, "ready")
        picked, skip_reason = tg.select_goal_entry(world_only, skip_non_stamina=True)
        self.assertIsNone(picked)
        self.assertIn("跳过不消耗体力", skip_reason)

    def test_infer_and_progress_conflict_handling(self):
        self.assertEqual(tg.infer_dungeon_from_texts(["实战锻炼"]), ("日常筹备", "实战锻炼", False))
        self.assertEqual(tg.infer_dungeon_from_texts(["潜质突破材料-电激"]), ("潜质探索", "电激实验", False))
        self.assertEqual(tg.infer_dungeon_from_texts(["手法钻研核心材料"]), ("重案回顾", "", True))
        self.assertEqual(tg.infer_dungeon_from_texts(["未知材料"]), ("", "", False))
        self.assertEqual(tg.parse_material_progress(["50,000／100,000"]), (50000, 100000))
        self.assertIsNone(tg.parse_material_progress(["1/5", "2/5"]))


class FakeGoalTrainingTask(TrainingFlowMixin, StaminaFlowMixin, TrainingClaimFlowMixin, GameTaskBase):
    def __init__(self, config=None):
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
        self.clicks = []
        self._enabled = True

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    log_debug = log_info
    log_warning = log_info
    log_error = log_info

    def _foreground_frame(self):
        pass

    def _ensure_foreground(self):
        pass

    def _safe_sleep(self, seconds):
        pass

    def screenshot(self, name=None, **kwargs):
        self.shots.append(name)

    def ocr(self, **kwargs):
        return []

    def click(self, x=-1, y=-1, **kwargs):
        self.clicks.append(getattr(x, "name", str(x)))


def _overview_ready(*entries):
    return tg.GoalOverview(state="ready", entries=tuple(entries), actionable=tuple(entries))


def _entry(idx, category, dungeon, weekly=False, owned=0, needed=5):
    return tg.GoalEntry(
        index=idx,
        go_box=B("前往", 1500, 260 + idx * 120, 80, 34),
        label=dungeon,
        category=category,
        dungeon=dungeon,
        owned=owned,
        needed=needed,
        completed=False,
        weekly=weekly,
        unit_cost=60 if weekly else 30,
        texts=(dungeon, f"{owned}/{needed}"),
    )


class GoalFarmingFlowTest(unittest.TestCase):
    def test_auto_loops_and_switches_targets_until_completed_with_opt_out_fallback(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
            "Training Max Runs": 4,
            "Training Stamina Budget": 120,
            "Training Multiplier": "single",
        })
        overviews = [
            _overview_ready(
                _entry(1, "潜质探索", "燃烧实验"),
                _entry(2, "手法积累", "英雄的道路"),
            ),
            _overview_ready(_entry(1, "手法积累", "英雄的道路")),
            tg.GoalOverview(state="completed", entries=(), actionable=(), reason="培养目标材料已全部达成"),
        ]
        claimed_targets = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += ledger["unit"]
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= ledger["unit"]
            claimed_targets.append((run_index, ledger["dungeon"]))
            return {"run": run_index, "cost": ledger["unit"], "dungeon": ledger["dungeon"]}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(120, 240), (90, 240), (60, 240)]), \
                mock.patch.object(task, "_select_goal_tab", side_effect=overviews), \
                mock.patch.object(task, "_open_goal_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  side_effect=[("潜质探索", "燃烧实验"), ("手法积累", "英雄的道路")]), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()

        self.assertTrue(result["follow_goal"])
        self.assertFalse(result["skipped"])
        self.assertFalse(result["fallback_used"])
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(result["targets"], ["燃烧实验", "英雄的道路"])
        self.assertEqual(claimed_targets, [(1, "燃烧实验"), (2, "英雄的道路")])
        self.assertEqual(enter.call_count, 2)
        back_home.assert_called_once()

    def test_empty_goal_skips_only_when_fallback_disabled_and_falls_back_by_default(self):
        skip_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
        })
        with mock.patch.object(skip_task, "_open_training_tab"), \
                mock.patch.object(skip_task, "_read_training_scene_stamina", return_value=(240, 240)), \
                mock.patch.object(skip_task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(skip_task, "_enter_dungeon") as enter_skip, \
                mock.patch.object(skip_task, "_training_return_to_main_world") as back_home_skip:
            res_skip = skip_task.run_training_session()
        self.assertTrue(res_skip["skipped"])
        self.assertFalse(res_skip["fallback_used"])
        self.assertEqual(res_skip["rounds"], 0)
        enter_skip.assert_not_called()
        back_home_skip.assert_called_once()

        fb_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Category": "日常筹备",
            "Training Dungeon": "资金筹集",
            "Training Drain All": True,
            "Training Multiplier": "auto",
            "Training Repeat In Place": True,
        })
        selected_targets = []

        def fake_claim(run_index, repeat=False):
            ledger = fb_task._training_ledger
            cost = 60
            ledger["spent"] += cost
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= cost
            return {"run": run_index, "multiplier": 2, "cost": cost}

        with mock.patch.object(fb_task, "_open_training_tab") as open_tab, \
                mock.patch.object(fb_task, "_read_training_scene_stamina", return_value=(120, 240)), \
                mock.patch.object(fb_task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(fb_task, "_select_training_category",
                                  side_effect=lambda: selected_targets.append((fb_task._training_category_name(), fb_task._training_dungeon_name()))), \
                mock.patch.object(fb_task, "_open_dungeon_entry"), \
                mock.patch.object(fb_task, "_approach_open_prompt"), \
                mock.patch.object(fb_task, "_press_open_prompt"), \
                mock.patch.object(fb_task, "_enter_dungeon") as enter_fb, \
                mock.patch.object(fb_task, "_wait_training_dungeon_finished", return_value="cleared") as wait_fb, \
                mock.patch.object(fb_task, "_claim_training_reward", side_effect=fake_claim) as claim_fb, \
                mock.patch.object(fb_task, "_training_return_to_main_world") as back_home_fb:
            res_fb = fb_task.run_training_session()
        self.assertTrue(res_fb["ok"])
        self.assertFalse(res_fb["skipped"])
        self.assertTrue(res_fb["fallback_used"])
        self.assertFalse(res_fb["stamina_incomplete"])
        self.assertEqual(res_fb["remaining_stamina"], 0)
        self.assertEqual(res_fb["rounds"], 2)
        self.assertEqual(res_fb["targets"], ["资金筹集", "资金筹集"])
        self.assertEqual(selected_targets, [("日常筹备", "资金筹集")])
        open_tab.assert_called_once()
        enter_fb.assert_called_once()
        self.assertEqual(wait_fb.call_count, 2)
        self.assertEqual([c.kwargs["repeat"] for c in claim_fb.call_args_list], [True, False])
        back_home_fb.assert_called_once()

    def test_skips_exhausted_weekly_and_farms_normal_material(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
            "Training Max Runs": 2,
            "Training Stamina Budget": 60,
            "Training Multiplier": "single",
        })
        ov = _overview_ready(
            _entry(1, "重案回顾", "永恒与瞬息", weekly=True),
            _entry(2, "潜质探索", "燃烧实验", weekly=False),
        )
        ov_done = tg.GoalOverview(state="completed", reason="培养目标材料已全部达成")

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 30
            return {"run": run_index, "cost": 30}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(120, 240), (120, 240), (90, 240)]), \
                mock.patch.object(task, "_select_goal_tab", side_effect=[ov, ov, ov_done]), \
                mock.patch.object(task, "_open_goal_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  side_effect=[("重案回顾", "永恒与瞬息"), ("潜质探索", "燃烧实验")]), \
                mock.patch.object(task, "_read_weekly_quota", return_value=(0, 3)), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["targets"], ["燃烧实验"])
        enter.assert_called_once()

    def test_goal_list_scrolls_to_reveal_folded_dungeon_rows(self):
        """2026-12-29 实机：厄什栗页顶部只剩两条不耗体力途径，可刷副本条折叠在下方需滚动。"""
        top_boxes = [
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ]
        folded_boxes = [
            B("大世界击败【狼人】类敌人后获取", 604, 343, 286, 34),
            B("前往", 1488, 339, 72, 44),
            B("凶手的执意", 598, 540, 136, 34),
            B("30", 1340, 544, 66, 30),
            B("前往", 1486, 536, 74, 46),
            B("告别与焚毁", 598, 683, 142, 40),
            B("60", 1338, 682, 68, 41),
            B("前往", 1486, 681, 74, 46),
        ]
        top_ov = tg.parse_goal_overview(top_boxes, (1920, 1080))
        self.assertEqual(top_ov.state, "ready")
        self.assertTrue(all(item.non_stamina for item in top_ov.actionable))
        folded_ov = tg.parse_goal_overview(folded_boxes, (1920, 1080))
        self.assertTrue(folded_ov.actionable[0].non_stamina)
        self.assertEqual([item.dungeon for item in folded_ov.actionable if not item.non_stamina],
                         ["凶手的执意", "告别与焚毁"])
        self.assertFalse(folded_ov.actionable[1].weekly)
        self.assertTrue(folded_ov.actionable[2].weekly)

        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Max Runs": 1,
            "Training Stamina Budget": 60,
            "Training Multiplier": "auto",
        })

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 60
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 60
            return {"run": run_index, "cost": 60, "dungeon": ledger["dungeon"]}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(186, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview", return_value=folded_ov), \
                mock.patch.object(task, "_open_goal_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "凶手的执意")), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        scroll.assert_called_once()
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["targets"], ["凶手的执意"])
        self.assertEqual(open_entry.call_args.args[0].dungeon, "凶手的执意")
        enter.assert_called_once()

    def test_goal_list_scroll_stops_unchanged_without_selectable_entry(self):
        """首次无变化时必须二次滚动复核；禁用兜底时两次仍无变化才停并如实给出跳过原因。"""
        top_ov = tg.parse_goal_overview([
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ], (1920, 1080))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
        })
        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(186, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview", return_value=top_ov), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(scroll.call_count, 2)
        self.assertEqual(scroll.call_args_list[1].kwargs["wheel"],
                         stamina_mod.GOAL_SCROLL_RETRY_WHEEL)
        enter.assert_not_called()
        back_home.assert_called_once()
        self.assertTrue(result["skipped"])
        self.assertTrue(result["scroll_unchanged"])
        self.assertFalse(result["stamina_incomplete"])
        self.assertEqual(result["rounds"], 0)
        self.assertIn("跳过不消耗体力", result["reason"])
        self.assertIn(stamina_mod.GOAL_SCROLL_UNCHANGED_TEXT, result["reason"])

    def test_goal_list_second_scroll_recovers_folded_entry(self):
        """首次滚动偶发未生效时，二次滚动复核滚出可刷条目后应正常进本。"""
        top_ov = tg.parse_goal_overview([
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ], (1920, 1080))
        folded_ov = tg.parse_goal_overview([
            B("凶手的执意", 598, 540, 136, 34),
            B("30", 1340, 544, 66, 30),
            B("前往", 1486, 536, 74, 46),
        ], (1920, 1080))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Max Runs": 1,
            "Training Stamina Budget": 60,
            "Training Multiplier": "auto",
        })

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 60
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 60
            return {"run": run_index, "cost": 60, "dungeon": ledger["dungeon"]}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(186, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview", side_effect=[top_ov, folded_ov]), \
                mock.patch.object(task, "_open_goal_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "凶手的执意")), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        self.assertEqual(scroll.call_count, 2)
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["targets"], ["凶手的执意"])
        self.assertEqual(open_entry.call_args.args[0].dungeon, "凶手的执意")
        self.assertFalse(result["scroll_unchanged"])
        enter.assert_called_once()

    def test_drain_all_fails_on_mid_session_scroll_unchanged_with_remaining_stamina(self):
        """禁用兜底时：清空体力第 1 轮刷完剩 180/240，第 2 轮二次滚动仍无变化必须失败取证。"""
        top_ov = tg.parse_goal_overview([
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ], (1920, 1080))
        folded_ov = tg.parse_goal_overview([
            B("凶手的执意", 598, 540, 136, 34),
            B("30", 1340, 544, 66, 30),
            B("前往", 1486, 536, 74, 46),
        ], (1920, 1080))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
            "Training Drain All": True,
            "Training Multiplier": "auto",
        })

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 60
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 60
            return {"run": run_index, "cost": 60, "dungeon": ledger["dungeon"]}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(240, 240), (180, 240)]), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview",
                                  side_effect=[folded_ov, top_ov, top_ov]), \
                mock.patch.object(task, "_open_goal_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "凶手的执意")), \
                mock.patch.object(task, "_enter_dungeon"), \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            with self.assertRaises(TaskDisabledException):
                task.run_training_session()
        self.assertEqual(scroll.call_count, 3)
        self.assertEqual(task.shots, ["training_goal_stamina_incomplete"])
        self.assertTrue(any("未清完" in msg for msg in task.logs))

    def test_drain_all_zero_rounds_scroll_unchanged_marks_incomplete(self):
        """禁用兜底且清空体力模式下 0 轮即无可选副本且滚动无变化时，标未清完并告警。"""
        top_ov = tg.parse_goal_overview([
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ], (1920, 1080))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
            "Training Drain All": True,
            "Training Multiplier": "auto",
        })
        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(180, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview", return_value=top_ov), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        self.assertEqual(scroll.call_count, 2)
        enter.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertTrue(result["stamina_incomplete"])
        self.assertTrue(result["scroll_unchanged"])
        self.assertEqual(result["remaining_stamina"], 180)
        self.assertTrue(any("未清完" in msg for msg in task.logs))

    def test_drain_all_non_stamina_goal_falls_back_to_fixed_dungeon_and_clears_stamina(self):
        """复现 2027-01-01：培养目标只剩于采集区获取/大世界狼人（240/240 精力），默认兜底改刷固定配置副本清光精力。"""
        top_ov = tg.parse_goal_overview([
            B("作战范式", 1213, 224, 96, 28),
            B("于采集区获取", 602, 432, 162, 34),
            B("前往", 1487, 426, 74, 44),
            B("大世界击败【狼人】类敌人后获取", 602, 579, 290, 26),
            B("前往", 1487, 569, 72, 46),
        ], (1919, 1079))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Category": "日常筹备",
            "Training Dungeon": "实战锻炼",
            "Training Goal Fallback": "手法积累 / 英雄的道路",
            "Training Drain All": True,
            "Training Multiplier": "auto",
            "Training Repeat In Place": True,
        })
        picked = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            cost = 60
            ledger["spent"] += cost
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= cost
            return {"run": run_index, "multiplier": 2, "cost": cost}

        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(240, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list") as scroll, \
                mock.patch.object(task, "_read_goal_overview", return_value=top_ov), \
                mock.patch.object(task, "_select_training_category",
                                  side_effect=lambda: picked.append((task._training_category_name(), task._training_dungeon_name()))), \
                mock.patch.object(task, "_open_dungeon_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared") as wait_done, \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim) as claim, \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(scroll.call_count, 2)
        open_tab.assert_called_once()
        self.assertEqual(picked, [("手法积累", "英雄的道路")])
        enter.assert_called_once()
        self.assertEqual(wait_done.call_count, 4)
        self.assertEqual(claim.call_count, 4)
        back_home.assert_called_once()
        self.assertTrue(result["ok"])
        self.assertFalse(result["skipped"])
        self.assertTrue(result["fallback_used"])
        self.assertFalse(result["stamina_incomplete"])
        self.assertEqual(result["remaining_stamina"], 0)
        self.assertEqual(result["rounds"], 4)
        self.assertEqual(result["targets"], ["英雄的道路"] * 4)

    def test_mid_session_goal_exhausted_falls_back_for_remaining_stamina(self):
        """第 1 轮刷完培养目标剩 180/240，后续只剩非体力途径时无缝切固定副本继续清完剩余精力。"""
        top_ov = tg.parse_goal_overview([
            B("于采集区获取", 600, 433, 162, 34),
            B("前往", 1486, 425, 74, 46),
            B("大世界击败【狼人】类敌人后获取", 602, 580, 290, 26),
            B("前往", 1488, 570, 72, 43),
        ], (1920, 1080))
        folded_ov = tg.parse_goal_overview([
            B("凶手的执意", 598, 540, 136, 34),
            B("30", 1340, 544, 66, 30),
            B("前往", 1486, 536, 74, 46),
        ], (1920, 1080))
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Category": "日常筹备",
            "Training Dungeon": "实战锻炼",
            "Training Drain All": True,
            "Training Multiplier": "auto",
        })

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            cost = 60
            ledger["spent"] += cost
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= cost
            return {"run": run_index, "multiplier": 2, "cost": cost}

        with mock.patch.object(task, "_open_training_tab") as open_tab, \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(240, 240), (180, 240), (120, 240), (60, 240)]), \
                mock.patch.object(task, "_select_goal_tab", return_value=top_ov), \
                mock.patch.object(task, "_scroll_goal_list"), \
                mock.patch.object(task, "_read_goal_overview",
                                  side_effect=[folded_ov, top_ov, top_ov]), \
                mock.patch.object(task, "_open_goal_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "凶手的执意")), \
                mock.patch.object(task, "_select_training_category"), \
                mock.patch.object(task, "_open_dungeon_entry"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertTrue(result["ok"])
        self.assertTrue(result["fallback_used"])
        self.assertFalse(result["stamina_incomplete"])
        self.assertEqual(result["remaining_stamina"], 0)
        self.assertEqual(result["rounds"], 4)
        self.assertEqual(result["targets"], ["凶手的执意", "实战锻炼", "实战锻炼", "实战锻炼"])
        self.assertEqual(enter.call_count, 4)
        self.assertEqual(open_tab.call_count, 4)
        back_home.assert_called_once()

    def test_invalid_multirun_zero_budget_and_unreadable_and_mismatch_fail(self):
        invalid_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Max Runs": 3,
            "Training Stamina Budget": 0,
        })
        with mock.patch.object(invalid_task, "_open_training_tab") as open_tab:
            with self.assertRaises(TaskDisabledException):
                invalid_task.run_training_session()
        open_tab.assert_not_called()
        self.assertEqual(invalid_task.shots, ["training_plan_invalid"])

        bad_ov_task = FakeGoalTrainingTask({"Training Follow Goal": True})
        with mock.patch.object(bad_ov_task, "_open_training_tab"), \
                mock.patch.object(bad_ov_task, "_read_training_scene_stamina", return_value=(120, 240)), \
                mock.patch.object(bad_ov_task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="unreadable", reason="无按钮")):
            with self.assertRaises(TaskDisabledException):
                bad_ov_task.run_training_session()
        self.assertEqual(bad_ov_task.shots, ["training_goal_unreadable"])

        mismatch_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Max Runs": 2,
            "Training Stamina Budget": 60,
        })
        ov = _overview_ready(_entry(1, "潜质探索", "燃烧实验"))

        def fake_claim(run_index, repeat=False):
            ledger = mismatch_task._training_ledger
            ledger["spent"] += 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 30
            return {"run": run_index, "cost": 30}

        with mock.patch.object(mismatch_task, "_open_training_tab"), \
                mock.patch.object(mismatch_task, "_read_training_scene_stamina",
                                  side_effect=[(120, 240), (70, 240)]), \
                mock.patch.object(mismatch_task, "_select_goal_tab", return_value=ov), \
                mock.patch.object(mismatch_task, "_open_goal_entry"), \
                mock.patch.object(mismatch_task, "_approach_open_prompt"), \
                mock.patch.object(mismatch_task, "_press_open_prompt"), \
                mock.patch.object(mismatch_task, "_resolve_dungeon_from_dialog",
                                  return_value=("潜质探索", "燃烧实验")), \
                mock.patch.object(mismatch_task, "_enter_dungeon"), \
                mock.patch.object(mismatch_task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(mismatch_task, "_claim_training_reward", side_effect=fake_claim):
            with self.assertRaises(TaskDisabledException):
                mismatch_task.run_training_session()
        self.assertEqual(mismatch_task.shots, ["training_stamina_mismatch"])

    def test_drain_all_and_budget_stop(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Drain All": True,
            "Training Multiplier": "auto",
        })
        ov = _overview_ready(_entry(1, "潜质探索", "燃烧实验"))

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            cost = 60 if run_index == 1 else 30
            ledger["spent"] += cost
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= cost
            return {"run": run_index, "cost": cost}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(90, 240), (30, 240), (0, 240)]), \
                mock.patch.object(task, "_select_goal_tab", return_value=ov), \
                mock.patch.object(task, "_open_goal_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("潜质探索", "燃烧实验")), \
                mock.patch.object(task, "_enter_dungeon"), \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        self.assertEqual(result["rounds"], 2)
        self.assertIn("精力不足", result["reason"])

    def test_stamina_task_run_follow_goal_enter_and_empty_skip(self):
        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = True
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            task = StaminaTask()
        task.config = dict(task.default_config)
        task.config["历练分类"] = "培养目标"
        entry = _entry(1, "潜质探索", "燃烧实验")

        with mock.patch.object(stamina_mod, "is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_select_goal_tab", return_value=_overview_ready(entry)), \
                mock.patch.object(task, "_open_goal_entry") as open_entry, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("潜质探索", "燃烧实验")), \
                mock.patch.object(task, "_enter_dungeon") as enter:
            task.run()
        open_entry.assert_called_once_with(entry)
        enter.assert_called_once()

        with mock.patch.object(stamina_mod, "is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_open_training_tab") as open_tab2, \
                mock.patch.object(task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(task, "_select_training_category") as select_cat, \
                mock.patch.object(task, "_open_dungeon_entry_with_fallback") as open_fb, \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter2:
            task.run()
        open_tab2.assert_called_once()
        select_cat.assert_called_once()
        open_fb.assert_called_once()
        enter2.assert_called_once()

        task.config["无目标兜底副本"] = tg.GOAL_FALLBACK_NONE_LABEL
        with mock.patch.object(stamina_mod, "is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(task, "_enter_dungeon") as enter3:
            task.run()
        enter3.assert_not_called()

    def test_open_goal_entry_handles_secondary_category_go_and_quick_move(self):
        task = FakeGoalTrainingTask()
        entry = _entry(1, "潜质探索", "燃烧实验")
        # 模拟：点培养目标前往 → 进入分类卡片页（燃烧实验 + 不同位置的「前往」）→ 地图页「快速移动」→ 传送点
        card = B("燃烧实验", 760, 300, 120, 34)
        card_go = B("前往", 780, 440, 80, 34)
        quick = B("快速移动", 1500, 960, 110, 34)
        step = {"n": 0}

        def fake_find_boxes(text):
            n = step["n"]
            if n == 1:
                if text == "燃烧实验":
                    return [card]
                if text == "前往":
                    return [card_go]
            if n == 2 and text == "快速移动":
                return [quick]
            return []

        def advance_step():
            step["n"] += 1

        with mock.patch.object(task, "_foreground_frame", side_effect=advance_step), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_find_boxes", side_effect=fake_find_boxes), \
                mock.patch.object(task, "_at_entrance",
                                  side_effect=lambda quick_move_clicked=False: step["n"] >= 3):
            result = task._open_goal_entry(entry)
        self.assertEqual(result, "entrance")
        self.assertEqual(len(task.clicks), 3)

    def test_goal_entry_quick_move_arrival_accepts_main_world_without_map_text(self):
        # 2026-12-29 实机（第 5 轮）：快速移动后主世界不显示副本/分类名，旧判定在沙漏 4m 前报未到达
        task = FakeGoalTrainingTask()
        entry = _entry(1, "潜质探索", "燃烧实验")
        quick = B("快速移动", 1500, 960, 110, 34)
        state = {"clicked": False}

        def find_boxes(text):
            if text == "快速移动":
                return [] if state["clicked"] else [quick]
            return []

        def click_box(box, **kwargs):
            state["clicked"] = True

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_is_main_world", return_value=True), \
                mock.patch.object(task, "_find_boxes", side_effect=find_boxes), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click", side_effect=click_box):
            result = task._wait_goal_entry_arrival(entry, timeout=5)
        self.assertEqual(result, "entrance")
        self.assertTrue(state["clicked"])

    def test_non_stamina_source_is_filtered_and_locked_goal_skips_to_next(self):
        boxes = [
            B("神秘商店兑换", 700, 300, 180, 32),
            B("0/1", 740, 350, 80, 28),
            B("前往", 740, 420, 80, 34),
            B("狼王的狩猎", 1150, 300, 150, 32),
            B("3/10", 1185, 350, 80, 28),
            B("前往", 1185, 420, 80, 34),
        ]
        ov = tg.parse_goal_overview(boxes, (1920, 1080))
        self.assertEqual(ov.state, "ready")
        self.assertTrue(ov.entries[0].non_stamina)
        self.assertFalse(ov.entries[1].non_stamina)
        chosen, reason = tg.select_goal_entry(ov, skip_non_stamina=True)
        self.assertEqual(reason, "")
        self.assertEqual(chosen.dungeon, "狼王的狩猎")

        # 未解锁传送点在 _wait_goal_entry_arrival 中连续 2 帧后抛 LockedWaypointError
        task = FakeGoalTrainingTask()
        locked_entry = _entry(1, "潜质探索", "燃烧实验")
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_dungeon_dialog", return_value=False), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_at_entrance", return_value=False), \
                mock.patch.object(task, "_is_waypoint_locked", return_value=True), \
                mock.patch.object(task, "_dismiss_locked_map_to_training", return_value=True):
            with self.assertRaises(stamina_mod.LockedWaypointError):
                task._wait_goal_entry_arrival(locked_entry, timeout=5)

        # StaminaTask.run() 跟随培养目标遇到未解锁副本时自动跳过并进入下一个
        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = True
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            stask = StaminaTask()
        stask.config = dict(stask.default_config)
        stask.config["历练分类"] = "培养目标"
        entry1 = _entry(1, "潜质探索", "燃烧实验")
        entry2 = _entry(2, "手法积累", "英雄的道路")
        both_ov = _overview_ready(entry1, entry2)
        events = []
        opened_entries = []

        def record_open(entry):
            events.append(("open_goal_entry", entry.dungeon))
            opened_entries.append(entry)
            if entry is entry1:
                raise stamina_mod.LockedWaypointError("潜质探索", "燃烧实验")

        with mock.patch.object(stamina_mod, "is_admin", return_value=True), \
                mock.patch.object(stask, "_assert_claim_journal_clear"), \
                mock.patch.object(stask, "_attach_game"), \
                mock.patch.object(stask, "_ensure_main_world"), \
                mock.patch.object(stask, "_open_training_tab",
                                  side_effect=lambda: events.append(("open_training_tab",))), \
                mock.patch.object(stask, "_select_goal_tab", return_value=both_ov), \
                mock.patch.object(stask, "_open_goal_entry", side_effect=record_open), \
                mock.patch.object(stask, "_training_return_to_main_world",
                                  side_effect=lambda: events.append(("return_main_world",))), \
                mock.patch.object(stask, "_approach_open_prompt"), \
                mock.patch.object(stask, "_press_open_prompt"), \
                mock.patch.object(stask, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "英雄的道路")), \
                mock.patch.object(stask, "_enter_dungeon") as enter:
            stask.run()
        self.assertEqual(opened_entries, [entry1, entry2])
        # 跳过未解锁传送点后必须先回主世界，再重新进历练页开下一页
        self.assertEqual(events, [
            ("open_training_tab",),
            ("open_goal_entry", "燃烧实验"),
            ("return_main_world",),
            ("open_training_tab",),
            ("open_goal_entry", "英雄的道路"),
        ])
        enter.assert_called_once()

    def test_goal_loop_locked_waypoint_returns_main_world_and_continues(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Max Runs": 1,
            "Training Stamina Budget": 30,
            "Training Multiplier": "single",
        })
        ov = _overview_ready(
            _entry(1, "潜质探索", "燃烧实验"),
            _entry(2, "手法积累", "英雄的道路"),
        )
        opened = []

        def fake_open(entry):
            opened.append(entry.dungeon)
            if entry.dungeon == "燃烧实验":
                raise stamina_mod.LockedWaypointError("潜质探索", "燃烧实验", "未解锁")

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(120, 240)), \
                mock.patch.object(task, "_select_goal_tab", return_value=ov), \
                mock.patch.object(task, "_open_goal_entry", side_effect=fake_open), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_resolve_dungeon_from_dialog",
                                  return_value=("手法积累", "英雄的道路")), \
                mock.patch.object(task, "_enter_dungeon"), \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward",
                                  return_value={"run": 1, "cost": 30}), \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(opened, ["燃烧实验", "英雄的道路"])
        self.assertEqual(result["targets"], ["英雄的道路"])
        self.assertEqual(result["rounds"], 1)
        # 跳过未解锁目标时回主世界一次，收尾再回主世界一次
        self.assertEqual(back_home.call_count, 2)

    def test_goal_skip_limit_stops_without_counting_round(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "none",
            "Training Max Runs": 1,
            "Training Stamina Budget": 30,
            "Training Multiplier": "single",
        })
        ov = _overview_ready(*[_entry(i, "潜质探索", f"副本{i}") for i in range(1, 21)])
        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina", return_value=(999, 999)), \
                mock.patch.object(task, "_select_goal_tab", return_value=ov), \
                mock.patch.object(task, "_open_goal_entry",
                                  side_effect=stamina_mod.LockedWaypointError(
                                      "潜质探索", "副本", "未解锁")), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon") as enter, \
                mock.patch.object(task, "_training_return_to_main_world") as back_home:
            result = task.run_training_session()
        self.assertEqual(result["reason"], "跳过不可用培养目标次数达到上限")
        self.assertEqual(result["rounds"], 0)
        self.assertTrue(result["skipped"])
        enter.assert_not_called()
        # 每次跳过都回主世界（16 次）+ 收尾 1 次
        self.assertEqual(back_home.call_count, 17)

    def test_goal_fallback_uses_queue_when_configured(self):
        task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Queue": "实战锻炼x1;潜质探索/燃烧实验x1",
            "Training Drain All": True,
            "Training Multiplier": "single",
        })
        visited = []

        def fake_claim(run_index, repeat=False):
            ledger = task._training_ledger
            ledger["spent"] += 30
            ledger["rounds_claimed"] += 1
            ledger["expected_stamina"] -= 30
            return {"run": run_index, "multiplier": 1, "cost": 30}

        with mock.patch.object(task, "_open_training_tab"), \
                mock.patch.object(task, "_read_training_scene_stamina",
                                  side_effect=[(90, 240), (60, 240), (30, 240)]), \
                mock.patch.object(task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(task, "_select_training_category",
                                  side_effect=lambda: visited.append((task._training_category_name(), task._training_dungeon_name()))), \
                mock.patch.object(task, "_open_dungeon_entry"), \
                mock.patch.object(task, "_approach_open_prompt"), \
                mock.patch.object(task, "_press_open_prompt"), \
                mock.patch.object(task, "_enter_dungeon"), \
                mock.patch.object(task, "_wait_training_dungeon_finished", return_value="cleared"), \
                mock.patch.object(task, "_claim_training_reward", side_effect=fake_claim), \
                mock.patch.object(task, "_training_return_to_main_world"):
            result = task.run_training_session()
        self.assertTrue(result["ok"])
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["rounds"], 3)
        self.assertEqual(result["targets"], ["实战锻炼", "燃烧实验", "燃烧实验"])
        self.assertEqual(visited, [("日常筹备", "实战锻炼"), ("潜质探索", "燃烧实验"), ("潜质探索", "燃烧实验")])

    def test_goal_revive_or_low_stamina_does_not_trigger_fallback(self):
        revived_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Drain All": True,
        })
        ov = _overview_ready(_entry(1, "潜质探索", "燃烧实验"))
        with mock.patch.object(revived_task, "_open_training_tab"), \
                mock.patch.object(revived_task, "_read_training_scene_stamina", return_value=(180, 240)), \
                mock.patch.object(revived_task, "_select_goal_tab", return_value=ov), \
                mock.patch.object(revived_task, "_open_goal_entry"), \
                mock.patch.object(revived_task, "_approach_open_prompt"), \
                mock.patch.object(revived_task, "_press_open_prompt"), \
                mock.patch.object(revived_task, "_resolve_dungeon_from_dialog",
                                  return_value=("潜质探索", "燃烧实验")), \
                mock.patch.object(revived_task, "_enter_dungeon"), \
                mock.patch.object(revived_task, "_wait_training_dungeon_finished", return_value="revived"), \
                mock.patch.object(revived_task, "_select_training_category") as fb_select, \
                mock.patch.object(revived_task, "_training_return_to_main_world"):
            res = revived_task.run_training_session()
        fb_select.assert_not_called()
        self.assertFalse(res["fallback_used"])
        self.assertEqual(res["revives"], [1])

        low_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Reserve Stamina": 220,
            "Training Drain All": True,
        })
        with mock.patch.object(low_task, "_open_training_tab"), \
                mock.patch.object(low_task, "_read_training_scene_stamina", return_value=(240, 240)), \
                mock.patch.object(low_task, "_select_goal_tab",
                                  return_value=tg.GoalOverview(state="empty", empty_matched=True, reason="当前暂无培养目标")), \
                mock.patch.object(low_task, "_select_training_category") as fb_select2, \
                mock.patch.object(low_task, "_training_return_to_main_world"):
            res_low = low_task.run_training_session()
        fb_select2.assert_not_called()
        self.assertFalse(res_low["fallback_used"])
        self.assertTrue(res_low["skipped"])

    def test_invalid_goal_fallback_rejected_before_any_input(self):
        bad_task = FakeGoalTrainingTask({
            "Training Follow Goal": True,
            "Training Goal Fallback": "不存在/假本",
        })
        with mock.patch.object(bad_task, "_open_training_tab") as open_tab:
            with self.assertRaises(TaskDisabledException):
                bad_task.run_training_session()
        open_tab.assert_not_called()
        self.assertEqual(bad_task.shots, ["training_plan_invalid"])

    def test_stamina_task_skip_limit_falls_back_and_reopens_training_tab(self):
        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = True
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            stask = StaminaTask()
        stask.config = dict(stask.default_config)
        stask.config["历练分类"] = "培养目标"
        stask.config["无目标兜底副本"] = "手法积累 / 英雄的道路"
        ov = _overview_ready(*[_entry(i, "潜质探索", f"副本{i}") for i in range(1, 21)])
        events = []

        with mock.patch.object(stamina_mod, "is_admin", return_value=True), \
                mock.patch.object(stask, "_assert_claim_journal_clear"), \
                mock.patch.object(stask, "_attach_game"), \
                mock.patch.object(stask, "_ensure_main_world"), \
                mock.patch.object(stask, "_open_training_tab",
                                  side_effect=lambda: events.append("open_training_tab")), \
                mock.patch.object(stask, "_select_goal_tab", return_value=ov), \
                mock.patch.object(stask, "_open_goal_entry",
                                  side_effect=stamina_mod.LockedWaypointError("潜质探索", "副本", "未解锁")), \
                mock.patch.object(stask, "_training_return_to_main_world"), \
                mock.patch.object(stask, "_select_training_category",
                                  side_effect=lambda: events.append(("fallback_cat", stask._training_category_name(), stask._training_dungeon_name()))), \
                mock.patch.object(stask, "_open_dungeon_entry_with_fallback") as open_fb, \
                mock.patch.object(stask, "_approach_open_prompt"), \
                mock.patch.object(stask, "_press_open_prompt"), \
                mock.patch.object(stask, "_enter_dungeon") as enter:
            stask.run()
        self.assertEqual(events.count("open_training_tab"), 17)
        self.assertEqual(events[-1], ("fallback_cat", "手法积累", "英雄的道路"))
        open_fb.assert_called_once()
        enter.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
