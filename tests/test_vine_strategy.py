"""红藤秘弈策略层（tasks/vine，MIT 移植）离线测试：不连真实窗口/OCR，全纯逻辑。"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks.vine import advise, cards, market, score, strategy


def state(*knowers, **extra):
    st = advise.default_state()
    st["knowers"] = [
        {"id": {"同盟": "alliance", "辐射": "radiate", "苦修": "kuxiu",
                "穷途之冠": "qiongtu"}.get(name, "named"), "name": name}
        for name in knowers
    ]
    st.update(extra)
    return st


class ScoreTest(unittest.TestCase):
    def test_parse_hand_text_and_invalid(self):
        self.assertEqual(score.parse("AM AR KM KR 10M 9R 8M 7R"),
                         ["AM", "AR", "KM", "KR", "TM", "9R", "8M", "7R"])
        for bad in ("", "AM XX", "AM KR 3Z", "1M", "AM KR 2M 3M 4M 5M 6M 7M 8M 9M TM JM QM"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    score.parse(bad)

    def test_classify_all_hand_types(self):
        cases = {
            "2M 3M 4M 5M 6M": "族中秘闻",
            "AM AR AS AF 2M": "四家族",
            "AM AR AS KM KR": "三二互证",
            "AM KM QM JM 9M": "同族",
            "5M 6R 7S 8F 9M": "连环",
            "AM AR AS 3M 4R": "三方",
            "AM AR KM KR 2M": "双发",
            "AM AR 3M 4R 5S": "成对",
            "AM KR QS JF 2M": "散证",
        }
        for hand, expected in cases.items():
            with self.subTest(hand=hand):
                self.assertEqual(score.classify(score.parse(hand)), expected)

    def test_evaluate_recorded_hands_with_base_override(self):
        lv = {"双发": (60, 4)}
        cases = [
            ("AM KM QM JM 9M", (), 600),
            ("AM AR KM KR", ("pair", "moon"), 4050),
            ("AM AR KM KR", ("moon", "pair"), 4860),
            ("10M 3M JR KS 8S", ("moon", "pair"), 330),
            ("JF 10F 9F 8R 7M", ("moon", "pair"), 2142),
        ]
        for hand, order, expected in cases:
            with self.subTest(hand=hand, order=order):
                result = score.evaluate(score.parse(hand), order, lv)
                self.assertEqual(result["分数"], expected)
        best = score.solve("AM KM QM JM 10M 9M 8M 7M")[0]
        self.assertEqual((best["牌型"], best["分数"]), ("族中秘闻", 1510))
        with self.assertRaises(ValueError):
            score.evaluate(score.parse("AM AR"), ("bogus",))


class AdviseTest(unittest.TestCase):
    def evaluate(self, hand, *knowers, **extra):
        st = state(*knowers, **extra)
        return advise.evaluate(score.parse(hand), st, discards=extra.get("disc", 4))

    def test_default_state_is_isolated_copy(self):
        first = advise.default_state()
        first["levels"]["同族"] = [999, 9]
        first["knowers"].append({"id": "named", "name": "苦修"})
        second = advise.default_state()
        self.assertEqual(second["levels"], {})
        self.assertEqual(second["knowers"], [])

    def test_known_knower_effects_match_mit_reference(self):
        cases = [
            ("AM AR KM KR", (), (82, 2, 164)),
            ("AM AR KM KR", ("双射之冠",), (82, 10, 820)),
            ("AM AR KM KR 2M 3M 4M 5R", ("双射之冠", "默契之冠"), (142, 10, 1420)),
            ("KM KR 3M 4M 5R", ("加冕",), (50, 8, 400)),
            ("TM TR 3M 4M 5R", ("偶合之冠",), (50, 10, 500)),
            ("5M 6R 7S 9F TM", (), (20, 1, 20)),
            ("AM AR KM KR QM", (), (82, 2, 164)),
            ("AM KM QM JM 9M", (), (100, 6, 600)),
            ("AM KM QM JM 9M", ("金月之冠",), (100, 21, 2100)),
        ]
        for hand, knowers, expected in cases:
            with self.subTest(hand=hand, knowers=knowers):
                result = self.evaluate(hand, *knowers)
                self.assertEqual((result["传闻"], result["可信度"], result["分数"]), expected)

    def test_special_knowers(self):
        self.assertEqual(self.evaluate("5M 6R 7S 9F TM", "跳跃")["牌型"], "连环")
        self.assertEqual(self.evaluate("5M 6R 7S 9F TM", "跳跃")["分数"], 308)
        self.assertEqual(self.evaluate("AM AR KM KR QM", "同盟")["牌型"], "同族")
        self.assertEqual(self.evaluate("AM AR KM KR QM", "同盟")["分数"], 612)
        self.assertEqual(self.evaluate("AM KM QM JM 9M", "互斥集")["分数"], 960)
        self.assertEqual(self.evaluate("AM AR KM KR", "最后一战", last_play=True)["分数"], 492)
        self.assertEqual(self.evaluate("AM AR KM KR", "穷途之冠", disc=2)["分数"], 1394)
        self.assertEqual(self.evaluate("AM AR KM KR", "节俭", disc=3)["分数"], 314)
        self.assertEqual(self.evaluate("AM KM QM JM 9M", "饱和集")["分数"], 1000)
        self.assertEqual(self.evaluate("JM JR 3M 4M 5R", "上流阶层")["分数"], 220)
        self.assertEqual(self.evaluate("JM JR 3M 4M 5R", "首秀")["分数"], 700)
        self.assertEqual(self.evaluate("JM JR 3M 4M 5R", "安可")["分数"], 140)

    def test_solve_sorted_and_complete(self):
        st = state()
        solved = advise.solve("AM AR KM KR", st)
        self.assertEqual(solved[0]["位置"], [1, 2, 3, 4])
        self.assertEqual(solved[0]["牌型"], "双发")
        self.assertEqual(solved[0]["分数"], 164)
        self.assertEqual(len(solved), 15)  # C(4,1)+C(4,2)+C(4,3)+C(4,4)
        scores = [item["分数"] for item in solved]
        self.assertEqual(scores, sorted(scores, reverse=True))


class StrategyTest(unittest.TestCase):
    def st(self, **extra):
        st = advise.default_state()
        st.update(disc=3, plays=3, seen=[])
        st.update(extra)
        return st

    def test_plan_plays_best_when_target_met(self):
        action, idx, best = strategy.plan(score.parse("AM KM QM JM 9M"), self.st(), 500)
        self.assertEqual((action, idx, best["牌型"]), ("play", [1, 2, 3, 4, 5], "同族"))

    def test_plan_discards_when_below_target_and_has_discards(self):
        action, idx, best = strategy.plan(score.parse("AM KR 3S 4F 7M 9R 2S 5F"), self.st(), 5000)
        self.assertEqual(action, "discard")
        self.assertTrue(all(1 <= i <= 8 for i in idx))
        self.assertEqual(best["牌型"], "散证")

    def test_plan_plays_without_discards_or_on_last_play_exhaustion(self):
        cards = score.parse("AM KR 3S 4F 7M 9R 2S 5F")
        action, idx, _ = strategy.plan(cards, self.st(disc=0), 5000)
        self.assertEqual(action, "play")
        self.assertTrue(1 <= len(idx) <= 5)
        action, _, _ = strategy.plan(cards, self.st(plays=1, disc=3), 5000)
        self.assertEqual(action, "discard")

    def test_draw_uses_allowed_suits_and_no_face(self):
        captured = []

        class RecordingRandom:
            def __init__(self, seed=None):
                self.seed = seed

            def sample(self, population, k):
                captured.append(list(population))
                return list(population[:k])

        with mock.patch.object(strategy.random, "Random", RecordingRandom):
            strategy.draw(score.parse("2M 3R 4S 5F 2R 3M 4F 5S"),
                          self.st(plays=1, disc=1), 5000, 20)
            strategy.draw(score.parse("2M 3R 4S 5F 2R 3M 4F 5S"),
                          self.st(plays=1, disc=1, no_face=True), 5000, 20)
            strategy.draw(score.parse("2M 3R 4S 5F 2R 3M 4F 5S"),
                          self.st(plays=1, disc=1, allowed_suits="MF"), 5000, 20)
        self.assertTrue(captured)
        default_deck = captured[0]
        no_face_deck = captured[16]
        allowed_deck = captured[32]
        self.assertTrue(any(card[0] in "JQK" for card in default_deck))
        self.assertFalse(any(card[0] in "JQK" for card in no_face_deck))
        self.assertTrue(all(card[1] in "MF" for card in allowed_deck))

    def test_enhanced_two_play_finish_without_discards(self):
        st = self.st(disc=0, plays=2, enhanced=True, offline_eval=True,
                     knowers=[{"id": "named", "name": "双射之冠"}])
        action, _idx, best = strategy.plan(score.parse("AM AR KM KR QM QR JM JR"), st, 2000)
        self.assertEqual(action, "play")
        self.assertEqual(best["牌型"], "双发")
        self.assertEqual(best["分数"], 820)

    def test_e_s_prefers_guaranteed_two_play_finish_over_discard(self):
        st = self.st(disc=3, plays=2, enhanced=True, offline_eval=True, e_s=True,
                     knowers=[{"id": "named", "name": "双射之冠"}])
        action, idx, best = strategy.plan(score.parse("AM AR KM KR 2M 3M 4M 5R"), st, 1400)
        self.assertEqual(action, "play")
        self.assertEqual(idx, [1, 2])
        self.assertEqual(best["牌型"], "成对")

    def test_two_play_finish_uses_disjoint_cards(self):
        st = self.st(disc=3, plays=2, knowers=[{"id": "named", "name": "双射之冠"}])
        cards_list = score.parse("AM AR KM KR 2M 3M 4M 5R")
        choices = advise.solve(cards_list, st, discards=3)
        finish = strategy.two_play_finish(choices, st, 1400, choices[0])
        self.assertIsNotNone(finish)
        self.assertEqual(finish["牌型"], "成对")
        self.assertEqual(finish["位置"], [1, 2])
        self.assertIsNone(strategy.two_play_finish(choices, st, 99999, choices[0]))

    def test_names_returns_knower_names(self):
        self.assertEqual(strategy.names(state("苦修", "同盟")), {"苦修", "同盟"})


class MarketTest(unittest.TestCase):
    def lines(self):
        return [
            {"t": "苦修", "cx": 857 - 211, "cy": 476 - 167},
            {"t": "恐惧：传闻 + 50", "cx": 857 - 150, "cy": 476 - 100},
            {"t": "同心拉格", "cx": 1397 - 211, "cy": 476 - 167},
            {"t": "提升 同族 等级 + 15 传闻 + 3 可信度", "cx": 1397 - 150, "cy": 476 - 100},
            {"t": "未知卡", "cx": 857 - 211, "cy": 698 - 167},
            {"t": "加冕", "cx": 1397 - 211, "cy": 698 - 167},
        ]

    def test_offers_extract_whitelist_candidates(self):
        st = advise.default_state()
        st.update(disc=3, plays=3, seen=[], cur_round="1/14", slots=5, played={})
        rows = market.offers(st, self.lines())
        self.assertEqual([row[1] for row in rows], ["苦修", "加冕"])
        weight, _name, x, y, rec = rows[0]
        self.assertEqual((weight, x, y), (18, 857, 476))
        self.assertEqual(rec["id"], "kuxiu")
        self.assertEqual(rec["blue"], 50)
        with_noface = market.offers(dict(st, no_face=True), self.lines())
        self.assertEqual([row[1] for row in with_noface], ["苦修"])

    def test_offers_lager_requires_matching_description_and_slot(self):
        st = advise.default_state()
        st.update(cur_round="1/14", slots=5, played={"同族": 1})
        base = self.lines()[:4]
        rows = market.offers(st, base)
        self.assertEqual([row[1] for row in rows], ["苦修", "同心拉格"])
        broken = [dict(line) for line in base]
        broken[3]["t"] = "提升 成对 等级"
        self.assertEqual([row[1] for row in market.offers(st, broken)], ["苦修"])
        full = dict(st, slots=0)
        self.assertEqual([row[1] for row in market.offers(full, base)], ["同心拉格"])

    def test_affordable_rules(self):
        self.assertTrue(market.affordable(10, 5, 20, None))
        self.assertFalse(market.affordable(9, 5, 8, None))  # 余额不足 5 且强度 <10
        self.assertTrue(market.affordable(10, 5, 8, None))
        self.assertFalse(market.affordable(10, 99, 100, None))
        self.assertFalse(market.affordable(10, 5, 20, {"name": "x"}, False))
        self.assertTrue(market.affordable(10, 5, 20, {"name": "x"}, True))

    def test_sale_status_and_reroll(self):
        self.assertFalse(market.sale_status({"desc": "宿命：无法卖出或摧毁"}))
        self.assertFalse(market.sale_status({"desc": "无法卖出"}))
        self.assertFalse(market.sale_status({"fated": True, "desc": "普通"}))
        self.assertTrue(market.sale_status({"desc": "普通", "sellable": True}))
        self.assertIsNone(market.sale_status({"desc": "普通"}))
        st = advise.default_state()
        self.assertTrue(market.should_reroll(st, 23, 0))
        self.assertFalse(market.should_reroll(st, 23, 3))
        self.assertFalse(market.should_reroll(st, 22, 0))

    def test_select_lagers_keeps_top_played_hands(self):
        st = advise.default_state()
        st["played"] = {"同族": 3, "双发": 2}
        rows = [(10, "同心拉格", 0, 0, None), (9, "琥珀拉格", 0, 0, None),
                (8, "双料拉格", 0, 0, None), (8, "苦修", 0, 0, None)]
        self.assertEqual([row[1] for row in market.select_lagers(st, rows)],
                         ["同心拉格", "双料拉格", "苦修"])
        empty = advise.default_state()
        self.assertEqual([row[1] for row in market.select_lagers(empty, rows)],
                         ["琥珀拉格", "双料拉格", "苦修"])


class CardsResourceTest(unittest.TestCase):
    def test_bundled_cards_json_and_templates_exist(self):
        data = cards.cards()
        self.assertGreater(len(data), 50)
        self.assertTrue(cards.is_knower("苦修"))
        self.assertTrue(cards.is_knower("同盟"))
        self.assertEqual(cards.price("苦修"), 10)
        self.assertEqual(cards.price("不存在", 99), 99)
        self.assertEqual(cards.priority("苦修"), 9)
        self.assertIsNone(cards.card_info("不存在"))
        template_dir = Path(ROOT) / "tasks" / "vine" / "templates"
        pngs = sorted(template_dir.glob("*.png"))
        self.assertEqual(len(pngs), 19)
        self.assertTrue(all(path.stat().st_size <= 2 * 1024 * 1024 for path in pngs))
        license_path = Path(ROOT) / "tasks" / "vine" / "LICENSE-Gloaming02.txt"
        self.assertIn("MIT License", license_path.read_text(encoding="utf-8"))

    def test_load_cards_custom_path_and_invalid(self):
        tmp_dir = os.path.join(tempfile.gettempdir(), f"oksp_vine_cards_{os.getpid()}")
        os.makedirs(tmp_dir, exist_ok=True)
        path = Path(tmp_dir) / "cards.json"
        path.write_text(json.dumps({"卡": {"price": 3}}), encoding="utf-8")
        self.assertEqual(cards.load_cards(path), {"卡": {"price": 3}})
        path.write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            cards.load_cards(path)
        path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(ValueError):
            cards.load_cards(path)
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
