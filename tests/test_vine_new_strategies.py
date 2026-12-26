"""红藤秘弈新策略离线测试：68 位情报商词条、--kurati-flush、E_s 求解器与满槽换卡。"""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks import vine_rules as vr
from tasks.vine import advise, es_solver, informants, score, strategy


class Informants68Test(unittest.TestCase):
    def test_exact_68_informants_in_registry_and_cards_json(self):
        self.assertEqual(informants.informant_count(), 68)
        self.assertEqual(len(informants.all_informants()), 68)
        cards = json.loads((ROOT / "tasks" / "vine" / "cards.json").read_text(encoding="utf-8"))
        knowers = {k for k, v in cards.items() if v.get("knower")}
        self.assertEqual(len(knowers), 68)
        reg_names = {t.name for t in informants.all_informants()}
        self.assertEqual(knowers, reg_names)

    def test_alias_lookup_and_merged_weights(self):
        self.assertEqual(informants.canonical_name("The Deal"), "交易")
        self.assertEqual(informants.canonical_name("强盜"), "强盗")
        self.assertEqual(informants.canonical_name("Twin Crown"), "双射之冠")
        weights = vr.merge_shop_weights(None)
        for trait in informants.all_informants():
            self.assertIn(trait.name, weights)

    def test_tolerance_and_ensemble_and_new_crown_effects(self):
        st_tol = {"knowers": [{"id": "named", "name": "宽容"}], "levels": {}, "seals": []}
        res_flush4 = advise.evaluate(["AM", "KM", "QM", "9M"], st_tol)
        self.assertEqual(res_flush4["牌型"], "同族")
        res_sf4 = advise.evaluate(["AM", "KM", "QM", "JM"], st_tol)
        self.assertEqual(res_sf4["牌型"], "族中秘闻")
        res_str4 = advise.evaluate(["5M", "6R", "7S", "8F"], st_tol)
        self.assertEqual(res_str4["牌型"], "连环")

        st_ens = {
            "knowers": [{"id": "named", "name": "群像"}, {"id": "named", "name": "首秀"}],
            "levels": {},
            "seals": [],
        }
        res_ens = advise.evaluate(["2M", "2R"], st_ens)
        # 2 张 2 都被视为人物传闻，首秀 +6 可信度/张 → 基础 2 + 12 = 14
        self.assertEqual(res_ens["可信度"], 14)

        st_crowns = {
            "knowers": [
                {"id": "named", "name": "三位之冠"},
                {"id": "named", "name": "众者之冠"},
                {"id": "named", "name": "奇巧之冠"},
                {"id": "named", "name": "公信之冠"},
                {"id": "named", "name": "高等教育"},
            ],
            "levels": {},
            "hand_levels": {"三方": 2, "同族": 3},
            "seals": [],
        }
        res_c = advise.evaluate(["9M", "9R", "9S"], st_crowns)
        # 三方基础 40 + 3*9 + 三位之冠 80 + 3*31(奇巧) + 2*15(高教) = 270
        # 可信度基础 3 + 12(众者) + 2*5(公信) = 25
        self.assertEqual(res_c["牌型"], "三方")
        self.assertEqual(res_c["传闻"], 270)
        self.assertEqual(res_c["可信度"], 25)


class KuratiFlushStrategyTest(unittest.TestCase):
    def test_unseen_uses_52_card_mmff_deck_for_kurati(self):
        pool = strategy.unseen([], {"moon_feather": True})
        self.assertEqual(len(pool), 52)
        self.assertTrue(all(c[1] in "MF" for c in pool))
        self.assertEqual(pool.count("AM"), 2)
        self.assertEqual(pool.count("AF"), 2)

    def test_flush_plan_chases_4_card_flush_and_respects_kuxiu(self):
        cards = score.parse("AM KM QM 9M 2F 3F 5F 7F")
        st = vr.apply_role_to_state(
            {"plays": 3, "disc": 3, "knowers": []}, role_id="06", kurati_flush=True
        )
        choices = advise.solve(cards, st, discards=3)
        move = strategy.flush_plan(cards, st, 1500, choices[0])
        self.assertIsNotNone(move)
        self.assertEqual(move[0], "discard")
        self.assertEqual(move[1], [5, 6, 7, 8])

        # 持有苦修且弃牌=3、出牌>1 时保护成长不弃牌
        st_kuxiu = vr.apply_role_to_state(
            {"plays": 3, "disc": 3, "knowers": ["苦修"]}, role_id="06", kurati_flush=True
        )
        self.assertIsNone(strategy.flush_plan(cards, st_kuxiu, 1500, choices[0]))

    def test_decide_hand_kurati_flush_and_cli(self):
        hand = "AM KM QM 9M 2F 3F 5F 7F"
        d = vr.decide_hand(
            {"cards": hand, "plays": 3, "disc": 3, "knowers": []},
            role_id="06",
            need=1500,
            kurati_flush=True,
        )
        self.assertEqual(d.action, "discard")
        self.assertIn("--kurati-flush", d.reason)

        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools" / "vine_advise.py"),
                "--role",
                "06",
                "--kurati-flush",
                "--need",
                "1500",
                "--hand",
                hand,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["action"], "discard")
        self.assertTrue(out["kurati_flush"])


class EsSolverAndSellSwapTest(unittest.TestCase):
    def test_es_play_choose_deterministic_and_preserves_sure_win(self):
        win_cards = score.parse("AM KM QM JM 9M")
        st = vr.apply_role_to_state({"plays": 2, "disc": 2, "knowers": []}, strategy="e_s")
        action, idx, best = es_solver.es_play_choose(win_cards, st, 500, n_samples=16)
        self.assertEqual(action, "play")
        self.assertGreaterEqual(best["分数"], 500)

        tough_cards = score.parse("AM KR 3S 4F 7M 9R 2S 5F")
        r1 = es_solver.es_play_choose(tough_cards, st, 1500, n_samples=16)
        r2 = es_solver.es_play_choose(tough_cards, st, 1500, n_samples=16)
        self.assertEqual((r1[0], r1[1]), (r2[0], r2[1]))

    def test_refund_and_swap_score_safety(self):
        card_sellable = {"name": "偶合之冠", "paid": 7, "fated": False, "sellable": True}
        self.assertEqual(es_solver.refund_for_knower(card_sellable), 3)
        card_fated = {"name": "偶合之冠", "paid": 7, "fated": True, "sellable": False}
        self.assertIsNone(es_solver.refund_for_knower(card_fated))
        card_core = {"name": "苦修", "paid": 10, "fated": False, "sellable": True}
        weights = vr.merge_shop_weights(None)
        res_core = es_solver.es_shop_swap_score(
            {}, victim_card=card_core, target_name="双射之冠", target_cost=5, money=10, weights=weights
        )
        self.assertFalse(res_core["allowed"])
        res_ok = es_solver.es_shop_swap_score(
            {}, victim_card=card_sellable, target_name="双射之冠", target_cost=5, money=10, weights=weights
        )
        self.assertTrue(res_ok["allowed"])
        self.assertGreater(res_ok["net_score"], 0)

    def test_decide_shop_e_s_14_round_sell_uses_paid_half(self):
        state = {
            "role_id": "01",
            "strategy": "e_s",
            "slots": 1,
            "cur_round": "10/14",
            "knowers": [{"id": "named", "name": "稳定结构", "paid": 6, "fated": False, "sellable": True}],
        }
        offers = [vr.ShopOffer("双射之冠", cost=5, x=857, y=476)]
        # money=2 + refund(6//2=3) == 5 足够换卡
        d_sell = vr.decide_shop(state, offers=offers, money=2, allow_sell=True, count_known=True)
        self.assertEqual(d_sell.action, "sell")
        self.assertEqual(d_sell.offer, "稳定结构")
        self.assertEqual(d_sell.cost, 3)

        # 关闭 allow_sell 或非 14 回合绝不卖卡
        d_off = vr.decide_shop(state, offers=offers, money=2, allow_sell=False, count_known=True)
        self.assertEqual(d_off.action, "leave")
        state_12 = dict(state, cur_round="10/12")
        d_12 = vr.decide_shop(state_12, offers=offers, money=2, allow_sell=True, count_known=True)
        self.assertEqual(d_12.action, "leave")


if __name__ == "__main__":
    unittest.main(verbosity=2)
