"""红藤秘弈规则层（tasks/vine_rules.py）离线测试：角色 01-06 差异化策略、商店/结算决策、
OCR 读数解析、1920x1080 合成帧手牌几何与续局 JSON。不连真实窗口/OCR。"""

import os
import shutil
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import Box

from tasks import vine_rules as vr

SUIT_COLORS = {"M": (0, 255, 255), "R": (0, 0, 255), "S": (255, 0, 0), "F": (0, 255, 0)}


def make_tmpdir():
    path = os.path.join(tempfile.gettempdir(),
                        f"oksp_vine_rules_{os.getpid()}_{time.time_ns()}")
    os.makedirs(path)  # 不带 mode，避免沙箱 0700 目录不可写
    return path


def B(name, x, y, w=40, h=20):
    return Box(x, y, w, h, 1.0, name)


def load_raw_templates():
    out = {}
    for path in sorted(vr.VINE_TEMPLATES_DIR.glob("*.png")):
        rank = path.stem.split("_")[0].upper()
        image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if image is not None:
            out.setdefault(rank, []).append(image)
    return out


TEMPLATES = load_raw_templates()


def build_frame(cards, pitch=110, left0=400, top=800, raised=()):
    """合成 1920x1080 牌桌帧：白底牌 + 点数模板 + 花色色块（供离线几何回归）。"""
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


class RoleProfileTest(unittest.TestCase):
    def test_profiles_cover_01_to_06(self):
        self.assertEqual(sorted(vr.ROLE_PROFILES), ["01", "02", "03", "04", "05", "06"])
        names = [profile.name for profile in vr.ROLE_PROFILES.values()]
        self.assertEqual(names, ["红蔷薇", "阿芙", "劳伦", "边沁", "尔阁", "库拉蒂"])
        self.assertEqual(vr.role_profile("1").role_id, "01")
        self.assertEqual(vr.role_profile(5).role_id, "05")
        self.assertEqual(vr.role_profile("99"), vr.GENERIC_ROLE)
        self.assertEqual(vr.role_profile(None), vr.GENERIC_ROLE)

    def test_default_state_differs_per_role(self):
        state01 = vr.default_state("01")
        self.assertEqual(state01["start_clues"], 10)
        self.assertEqual(state01["max_plays"], 3)
        self.assertEqual(state01["slots"], 5)
        self.assertFalse(state01["no_face"])
        state02 = vr.default_state("02")
        self.assertEqual(state02["max_plays"], 2)
        self.assertEqual(state02["slots"], 6)
        self.assertEqual(vr.default_state("03")["no_face"], True)
        self.assertTrue(vr.role_profile("04").save_clues)
        state05 = vr.default_state("05")
        self.assertEqual(state05["hand_size"], 10)
        self.assertEqual(state05["slots"], 4)
        self.assertEqual(state05["strategy"], "flush")
        state06 = vr.default_state("06")
        self.assertEqual(state06["allowed_suits"], "MF")
        self.assertEqual(state06["strategy"], "flush")

    def test_apply_role_filters_alliance_and_marks_no_face(self):
        state = {"role_id": "06", "knowers": ["同盟", "同乐之冠"],
                 "cards": "AM KR", "plays": 3, "disc": 3}
        applied = vr.apply_role_to_state(state, role_id="06")
        self.assertEqual(applied["allowed_suits"], "MF")
        self.assertEqual([k["name"] for k in applied["knowers"]], ["同乐之冠"])
        applied03 = vr.apply_role_to_state({"role_id": "03"}, role_id="03")
        self.assertTrue(applied03["no_face"])
        self.assertEqual(applied03["strategy"], "classic")
        applied04 = vr.apply_role_to_state({"role_id": "04"}, role_id="04")
        self.assertTrue(applied04["save_clues"])
        self.assertEqual(vr.apply_role_to_state({}, role_id="05")["strategy"], "flush")

    def test_merged_shop_weights_per_role(self):
        generic = vr.merge_shop_weights(None)
        self.assertEqual(generic["苦修"], 13)
        self.assertEqual(generic["同乐之冠"], 8)
        w01 = vr.merge_shop_weights("01")
        self.assertGreater(w01["同谋"], generic["同谋"])
        w02 = vr.merge_shop_weights("02")
        self.assertGreater(w02["同谋"], generic["同谋"])
        self.assertGreater(w02["最后一战"], generic["最后一战"])
        w03 = vr.merge_shop_weights("03")
        for name in ("加冕", "上流阶层", "首秀", "安可"):
            self.assertEqual(w03[name], 0, name)
        w04 = vr.merge_shop_weights("04")
        self.assertGreater(w04["节俭"], generic["节俭"])
        self.assertLess(w04["最后一战"], generic["最后一战"])
        self.assertLess(w04["穷途之冠"], generic["穷途之冠"])
        w05 = vr.merge_shop_weights("05")
        for name in ("同乐之冠", "同盟", "金月之冠", "同谋"):
            self.assertGreaterEqual(w05[name], 14, name)
        for name in ("安可", "首秀", "二进之冠", "孪生之冠"):
            self.assertEqual(w05[name], 0, name)
        w06 = vr.merge_shop_weights("06")
        for name in ("同盟", "霜雪之冠", "血蔷之冠"):
            self.assertEqual(w06[name], 0, name)
        for name in ("同乐之冠", "金月之冠", "长风之冠"):
            self.assertGreaterEqual(w06[name], 15, name)

    def test_should_reroll_per_role(self):
        self.assertTrue(vr.should_reroll({"role_id": "01"}, 19, 3))
        self.assertFalse(vr.should_reroll({"role_id": ""}, 19, 3))
        self.assertTrue(vr.should_reroll({"role_id": "05"}, 18, 3))
        self.assertFalse(vr.should_reroll({"role_id": "01"}, 25, 4))
        self.assertFalse(vr.should_reroll({"role_id": "03"}, 19, 3))
        self.assertTrue(vr.should_reroll({"role_id": "06"}, 20, 0))
        self.assertFalse(vr.should_reroll({"role_id": "06"}, 19, 0))
        self.assertFalse(vr.should_reroll({"role_id": "01"}, None, 0))


class DecideHandTest(unittest.TestCase):
    def test_play_discard_stop_paths(self):
        state = {"cards": "AM AR KM KR 2M 3M 4M 5R", "opp": 300, "me": 0,
                 "plays": 3, "disc": 3}
        play = vr.decide_hand(state, role_id="01")
        self.assertEqual(play.action, "play")
        self.assertGreaterEqual(play.score, 300)
        self.assertTrue(play.cards)
        discard = vr.decide_hand({"cards": "AM KR 3S 4F 7M 9R 2S 5F", "opp": 5000,
                                  "me": 0, "plays": 3, "disc": 3}, role_id="01")
        self.assertEqual(discard.action, "discard")
        self.assertEqual(vr.decide_hand({"cards": "AM KR", "opp": 50, "me": 50,
                                         "plays": 3, "disc": 3}).action, "stop")
        self.assertEqual(vr.decide_hand({"cards": "", "opp": 50, "me": 0,
                                         "plays": 3, "disc": 3}).action, "stop")
        self.assertEqual(vr.decide_hand({"cards": "AM KR", "opp": 50, "me": 0,
                                         "plays": 0, "disc": 3}).action, "stop")
        self.assertEqual(vr.decide_hand({"cards": "ZZ", "opp": 50, "me": 0,
                                         "plays": 3, "disc": 3}).action, "stop")
        self.assertEqual(vr.decide_hand({"cards": "AM KR", "me": 0, "plays": 3,
                                         "disc": 3}).action, "stop")

    def test_discard_never_returned_without_discard_chances(self):
        state = {"cards": "AM KR 3S 4F 7M 9R 2S 5F", "opp": 5000, "me": 0,
                 "plays": 1, "disc": 0}
        decision = vr.decide_hand(state, role_id="01")
        self.assertEqual(decision.action, "play")
        self.assertTrue(vr.validate_selection("play", decision.cards, 8, 0))

    def test_role_04_prefers_two_play_finish_saving_resources(self):
        state = {"cards": "AM AR KM KR 2M 3M 4M 5R", "opp": 1400, "me": 0,
                 "plays": 2, "disc": 3,
                 "knowers": [{"id": "named", "name": "双射之冠"}]}
        decision04 = vr.decide_hand(state, role_id="04")
        self.assertEqual(decision04.action, "play")
        self.assertEqual(decision04.cards, (1, 2))
        self.assertEqual(decision04.hand_type, "成对")
        self.assertEqual(decision04.score, 520)
        decision01 = vr.decide_hand(state, role_id="01")
        self.assertEqual(decision01.action, "play")
        self.assertEqual(decision01.score, 820)

    def test_role_05_and_06_flush_chase(self):
        hand = "AM KM 3M 4M 2R 5F 8S 9R"
        state = {"cards": hand, "opp": 1000, "me": 0, "plays": 3, "disc": 3}
        decision05 = vr.decide_hand(state, role_id="05")
        self.assertEqual(decision05.action, "discard")
        self.assertEqual(decision05.cards, (5, 6, 7, 8))
        self.assertIn("追同族", decision05.reason)
        decision06 = vr.decide_hand(state, role_id="06")
        self.assertEqual(decision06.action, "discard")
        self.assertIn("月牙", decision06.reason)
        ten = "AM KM 3M 4M 2R 5F 8S 9R 7R 6F"
        decision10 = vr.decide_hand({"cards": ten, "opp": 5000, "me": 0,
                                     "plays": 3, "disc": 3}, role_id="05")
        self.assertEqual(decision10.action, "discard")
        self.assertEqual(decision10.cards, (5, 6, 7, 9, 10))
        self.assertIn("留 4 张月牙追同族", decision10.reason)
        forced = vr.decide_hand({"cards": hand, "opp": 1000, "me": 0,
                                 "plays": 3, "disc": 3}, role_id="01", strategy="flush")
        self.assertIn("追同族", forced.reason)

    def test_role_06_makes_completed_flush_play_and_ignores_alliance(self):
        state = {"cards": "AM KM 3M 4M 6M 2R 5F 8S", "opp": 400, "me": 0,
                 "plays": 3, "disc": 3,
                 "knowers": [{"id": "alliance", "name": "同盟"}, {"id": "named", "name": "同乐之冠"}]}
        decision = vr.decide_hand(state, role_id="06")
        self.assertEqual(decision.action, "play")
        self.assertEqual(decision.hand_type, "同族")
        self.assertGreaterEqual(decision.score, 400)

    def test_enhanced_strategy_and_invalid_strategy_fallback(self):
        state = {"cards": "AM AR KM KR 2M 3M 4M 5R", "opp": 300, "me": 0,
                 "plays": 2, "disc": 0, "knowers": [{"id": "named", "name": "双射之冠"}]}
        enhanced = vr.decide_hand(state, role_id="01", strategy="enhanced")
        self.assertEqual(enhanced.action, "play")
        classic = vr.decide_hand(state, role_id="01", strategy="nope")
        self.assertIn(classic.action, ("play", "discard"))

    def test_validate_selection(self):
        self.assertTrue(vr.validate_selection("play", [1, 2], 8, 0))
        self.assertTrue(vr.validate_selection("discard", [8], 8, 1))
        self.assertFalse(vr.validate_selection("discard", [1], 8, 0))
        self.assertFalse(vr.validate_selection("play", [], 8, 3))
        self.assertFalse(vr.validate_selection("play", [1, 1], 8, 3))
        self.assertFalse(vr.validate_selection("play", [0], 8, 3))
        self.assertFalse(vr.validate_selection("play", [9], 8, 3))
        self.assertFalse(vr.validate_selection("play", [1, 2, 3, 4, 5, 6], 8, 3))
        self.assertFalse(vr.validate_selection("play", [True], 8, 3))
        self.assertFalse(vr.validate_selection("buy", [1], 8, 3))


class DecideShopTest(unittest.TestCase):
    def test_buy_best_affordable_whitelist(self):
        offers = [vr.ShopOffer("加冕", 5), vr.ShopOffer("同乐之冠", 5), vr.ShopOffer("同盟", 5),
                  vr.ShopOffer("苦修", 5), vr.ShopOffer("未知卡", 2)]
        decision = vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                  offers=offers, money=20, role_id="01")
        self.assertEqual((decision.action, decision.offer, decision.cost, decision.kind),
                         ("buy", "同盟", 5, "knower"))
        self.assertEqual(decision.effects["id"], "alliance")
        decision03 = vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                    offers=offers, money=20, role_id="03")
        self.assertNotEqual(decision03.offer, "加冕")
        decision03_only = vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                         offers=[vr.ShopOffer("加冕", 5)], money=20,
                                         role_id="03")
        self.assertEqual(decision03_only.action, "leave")
        decision06 = vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                    offers=[vr.ShopOffer("加冕", 5)], money=20, role_id="06")
        self.assertEqual(decision06.offer, "加冕")
        decision06_alliance = vr.decide_shop(
            {"knowers": [], "seals": [], "slots": 5},
            offers=[vr.ShopOffer("同盟", 5), vr.ShopOffer("同乐之冠", 5)], money=20, role_id="06")
        self.assertEqual(decision06_alliance.offer, "同乐之冠")

    def test_unreadable_price_and_expensive_items_skipped(self):
        state = {"knowers": [], "seals": [], "slots": 5}
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", None)],
                                        money=20).action, "leave")
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", 99)],
                                        money=20).action, "leave")
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", 30)],
                                        money=20).action, "leave")
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", 5)],
                                        money=None).action, "leave")
        self.assertEqual(vr.decide_shop(state, offers=[], money=20).action, "leave")
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", 0)],
                                        money=20).action, "leave")

    def test_count_known_and_slot_and_reserve_rules(self):
        state = {"knowers": ["双射之冠"], "seals": [], "slots": 1}
        self.assertEqual(vr.decide_shop(state, offers=[vr.ShopOffer("苦修", 5)],
                                        money=20, role_id="01").action, "leave")
        lager_only = [vr.ShopOffer("同心拉格", 3)]
        base = {"knowers": [], "seals": [], "slots": 5, "played": {"同族": 2}}
        self.assertEqual(vr.decide_shop(base, offers=lager_only, money=20, role_id="01").action,
                         "buy")
        unknown_count = vr.decide_shop(base, offers=[vr.ShopOffer("苦修", 5)], money=20,
                                       role_id="01", count_known=False)
        self.assertEqual(unknown_count.action, "leave")
        lager_unknown_count = vr.decide_shop(base, offers=lager_only, money=20,
                                             role_id="01", count_known=False)
        self.assertEqual(lager_unknown_count.action, "buy")
        # 余额 7-5=2<5 且权重 8<10：不买；余额 12 时留 7 可买
        seal = [vr.ShopOffer("趋光", 5)]
        self.assertEqual(vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                        offers=seal, money=7, role_id="01").action, "leave")
        self.assertEqual(vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                        offers=seal, money=12, role_id="01").action, "buy")

    def test_desc_effects_and_reroll_switch(self):
        offer = vr.ShopOffer("苦修", 5, desc="恐惧：传闻 + 50")
        decision = vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                  offers=[offer], money=20, role_id="01")
        self.assertEqual(decision.action, "buy")
        self.assertEqual(decision.weight, 18)
        self.assertEqual(decision.effects, {"id": "kuxiu", "name": "苦修", "blue": 50})
        record = vr.knower_record("同谋", "狡猾：可信度 +10 [愉悦：可信度x1.5]")
        self.assertEqual((record["red"], record["joy"]), (10, 1.5))
        state = {"knowers": [], "seals": [], "slots": 5}
        self.assertEqual(vr.decide_shop(state, offers=[], money=30, role_id="01").action, "leave")
        refresh = vr.decide_shop(state, offers=[], money=30, role_id="01", allow_reroll=True)
        self.assertEqual(refresh.action, "refresh")

    def test_seals_purchase_limits_and_role_blocks(self):
        state = {"knowers": [], "seals": [], "slots": 5}
        buy = vr.decide_shop(state, offers=[vr.ShopOffer("趋光", 5)], money=20, role_id="01")
        self.assertEqual((buy.action, buy.offer, buy.kind, buy.weight),
                         ("buy", "趋光", "seal", 8))
        buy06 = vr.decide_shop(state, offers=[vr.ShopOffer("趋光", 5)], money=20, role_id="06")
        self.assertEqual((buy06.action, buy06.weight), ("buy", 12))
        blocked06 = vr.decide_shop(state, offers=[vr.ShopOffer("生息", 5)], money=20,
                                   role_id="06")
        self.assertEqual(blocked06.action, "leave")
        full = {"knowers": [], "seals": ["趋光", "生息"], "slots": 5}
        self.assertEqual(vr.decide_shop(full, offers=[vr.ShopOffer("振翅", 5)],
                                        money=20, role_id="01").action, "leave")
        self.assertEqual(vr.decide_shop({"knowers": [], "seals": [], "slots": 5},
                                        offers=[vr.ShopOffer("赋权", 5)], money=20,
                                        role_id="01").action, "leave")

    def test_lager_preferred_lists_per_role(self):
        state = {"knowers": [], "seals": [], "slots": 5, "played": {"连环": 4}}
        offers = [vr.ShopOffer("同心拉格", 3), vr.ShopOffer("五月拉格", 3)]
        generic = vr.decide_shop(state, offers=offers, money=20, role_id="")
        self.assertEqual(generic.offer, "五月拉格")
        role05 = vr.decide_shop(state, offers=offers, money=20, role_id="05")
        self.assertEqual(role05.offer, "同心拉格")
        self.assertEqual(role05.kind, "lager")

    def test_e_s_sell_decision_requires_all_guards(self):
        # 5 槽已满；偶合之冠(权 7, 可卖) 与 双射之冠(商店权 16, 花费 8)
        full_knowers = [
            {"id": "named", "name": "偶合之冠", "sellable": True},
            {"id": "named", "name": "金月之冠", "sellable": False, "fated": True},
            {"id": "named", "name": "霜雪之冠"},  # sellable=None 未知
            {"id": "named", "name": "未知知情者", "sellable": True},
            {"id": "kuxiu", "name": "苦修", "sellable": True, "mult": 2.2},  # 成长高
        ]
        state = {
            "role_id": "01", "cur_round": "5/14", "slots": 5,
            "knowers": full_knowers, "seals": [],
        }
        offers = [vr.ShopOffer("双射之冠", 8)]
        # 默认 allow_sell=False：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=12,
                                        strategy="e_s").action, "leave")
        # 非 e_s：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=12,
                                        strategy="enhanced", allow_sell=True).action, "leave")
        # 非 14 回合：不卖
        short = dict(state, cur_round="2/3")
        self.assertEqual(vr.decide_shop(short, offers=offers, money=12,
                                        strategy="e_s", allow_sell=True).action, "leave")
        # 计数不可见：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=12,
                                        strategy="e_s", allow_sell=True,
                                        count_known=False).action, "leave")
        # 钱不够且没有已知卖价：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=5,
                                        strategy="e_s", allow_sell=True).action, "leave")
        # 达到单局卖卡上限：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=12,
                                        strategy="e_s", allow_sell=True,
                                        sells_done=2, max_sells=2).action, "leave")
        # 全部满足：精准挑中可卖、非占位符、非高成长的「偶合之冠」
        sell = vr.decide_shop(state, offers=offers, money=12,
                              strategy="e_s", allow_sell=True)
        self.assertEqual((sell.action, sell.offer, sell.kind), ("sell", "偶合之冠", "knower"))
        self.assertEqual(sell.effects["replace_with"], "双射之冠")
        self.assertGreaterEqual(sell.effects["gain"], vr.E_S_MIN_SELL_GAIN)
        # 净增量不够：不卖
        self.assertEqual(vr.decide_shop(state, offers=offers, money=12,
                                        strategy="e_s", allow_sell=True,
                                        sell_min_gain=20).action, "leave")
        # 有空槽时直接 buy，不 sell
        not_full = dict(state, knowers=full_knowers[:4])
        buy = vr.decide_shop(not_full, offers=offers, money=12,
                             strategy="e_s", allow_sell=True)
        self.assertEqual((buy.action, buy.offer), ("buy", "双射之冠"))
        # 仅剩不可卖/未知/占位符：不卖
        unsafe_only = dict(state, knowers=[
            {"id": "named", "name": "金月之冠", "fated": True, "sellable": True},
            {"id": "named", "name": "霜雪之冠"},
            {"id": "named", "name": "未知知情者", "sellable": True},
            {"id": "named", "name": "长风之冠", "desc": "无法卖出"},
            {"id": "named", "name": "血蔷之冠", "sellable": False},
        ])
        self.assertEqual(vr.decide_shop(unsafe_only, offers=offers, money=12,
                                        strategy="e_s", allow_sell=True).action, "leave")

    def test_e_s_stage_and_growth_weight_helpers(self):
        self.assertTrue(vr.is_14_round_stage({"cur_round": "1/14"}))
        self.assertTrue(vr.is_14_round_stage({"cur_round": "14/14"}))
        self.assertTrue(vr.is_14_round_stage({"round_index": 8, "round_total": 14}))
        self.assertFalse(vr.is_14_round_stage({"cur_round": "1/10"}))
        self.assertFalse(vr.is_14_round_stage({"cur_round": "15/14"}))
        self.assertFalse(vr.is_14_round_stage({}))
        w = vr.merge_shop_weights("01")
        base = vr.effective_knower_weight({"name": "苦修"}, w)
        grown = vr.effective_knower_weight({"name": "苦修", "blue": 50, "joy": 1.5, "mult": 1.9}, w)
        self.assertGreater(grown, base + 10)
        applied = vr.apply_role_to_state({"role_id": "01"}, strategy="e_s")
        self.assertTrue(applied["e_s"])
        self.assertTrue(applied["enhanced"])
        self.assertTrue(applied["offline_eval"])


class PageParsingTest(unittest.TestCase):
    def test_parse_progress_and_role_number(self):
        self.assertEqual(vr.parse_progress(["已通关 1/3"]), (1, 3))
        self.assertEqual(vr.parse_progress(["已通关1／3"]), (1, 3))
        self.assertEqual(vr.parse_progress(["已 通 关 3/3"]), (3, 3))
        self.assertIsNone(vr.parse_progress(["已通关 5/3"]))
        self.assertIsNone(vr.parse_progress(["没有进度"]))
        self.assertIsNone(vr.parse_progress(["已通关 1/3", "已通关 2/3"]))
        self.assertEqual(vr.parse_role_number(["01"]), "01")
        self.assertEqual(vr.parse_role_number(["角色 05"]), "05")
        self.assertEqual(vr.parse_role_number(["编号：3"]), "03")
        self.assertEqual(vr.parse_role_number(["01", "已通关 1/3"]), "01")
        self.assertEqual(vr.parse_role_number(["已通关 1/3"]), "")
        self.assertEqual(vr.parse_role_number(["01", "02"]), "")
        self.assertEqual(vr.parse_role_number(["07"]), "")

    def test_parse_stamina(self):
        self.assertEqual(vr.parse_stamina(["120/300"]), (120, 300))
        self.assertEqual(vr.parse_stamina(["120/300", "8/8", "1/4"]), (120, 300))
        self.assertEqual(vr.parse_stamina(["30/300"]), (30, 300))
        self.assertIsNone(vr.parse_stamina(["4/4", "8/10"]))
        self.assertIsNone(vr.parse_stamina(["120/300", "90/300"]))

    def test_classify_page(self):
        cases = [
            (["红藤秘弈-内幕交换", "确定", "说明"], "tutorial"),
            (["行程不足", "取消", "确认"], "refill"),
            (["购买铁币", "取消"], "refill"),
            (["回合 4/4", "红藤尽头", "结算"], "final_round"),
            (["竞秘失败", "点击空白处继续"], "fail_stats"),
            (["领取奖励", "跳过并退出", "退出"], "reward"),
            (["竞秘失败", "重新挑战", "退出"], "reward"),
            (["桌边服务", "下一回合", "购买"], "shop"),
            (["回合开始", "对手得分 200"], "round_start"),
            (["胜利奖励", "秘密线索"], "round_win"),
            (["已通关 1/3", "挑战"], "character"),
            (["开始竞秘"], "character"),
            (["回合 1/4", "我方 30", "对方 200", "出牌", "弃牌", "点数"], "table"),
            (["一些无关文字"], "unknown"),
        ]
        for texts, expected in cases:
            with self.subTest(texts=texts):
                self.assertEqual(vr.classify_page(texts), expected)

    def test_parse_board_status_merged_and_split_boxes(self):
        boxes = [B("回合 1/4", 900, 40), B("我方 30", 1000, 90), B("对方 200", 1500, 90),
                 B("剩余出牌次数 3", 700, 450), B("弃牌次数 2", 420, 450),
                 B("出牌", 900, 900, 80, 40), B("弃牌", 500, 900, 80, 40),
                 B("点数", 60, 400), B("8/8", 930, 1000)]
        status = vr.parse_board_status(boxes, (1920, 1080))
        self.assertTrue(status.is_ready())
        self.assertEqual((status.round_index, status.round_total, status.round_text), (1, 4, "1/4"))
        self.assertEqual((status.me, status.opp, status.plays, status.discards), (30, 200, 3, 2))
        self.assertEqual(status.sort_mode, "rank")
        self.assertEqual(status.hand_counter, (8, 8))
        split = [B("回合 2/5", 900, 40), B("我方", 1000, 90), B("30", 1060, 90),
                 B("对方", 1500, 90), B("200", 1560, 90), B("剩余出牌次数", 700, 450),
                 B("3", 830, 450), B("弃牌次数", 420, 450), B("2", 540, 450),
                 B("花色", 60, 400), B("10/10", 920, 1000)]
        status2 = vr.parse_board_status(split, (1920, 1080))
        self.assertTrue(status2.is_ready())
        self.assertEqual((status2.me, status2.opp, status2.plays, status2.discards), (30, 200, 3, 2))
        self.assertEqual(status2.sort_mode, "suit")
        self.assertEqual(status2.hand_counter, (10, 10))
        self.assertEqual(status2.round_text, "2/5")
        partial = vr.parse_board_status([B("回合 1/4", 900, 40)], (1920, 1080))
        self.assertFalse(partial.is_ready())
        self.assertIsNone(vr.parse_board_status([], (1920, 1080)))
        conflict = [B("点数", 1, 400), B("花色", 100, 400), B("回合 1/4", 900, 40)]
        self.assertEqual(vr.parse_board_status(conflict, (1920, 1080)).sort_mode, "")

    def test_parse_shop_view_and_offers(self):
        gx, gy = 857, 476
        boxes = [
            B("桌边服务", 900, 40, 120, 30), B("下一回合", 1180, 950, 100, 40),
            B("更换", 720, 950, 60, 40), B("秘密线索 37", 200, 40, 160, 30),
            B("知情者1/5", 100, 600, 140, 30), B("火漆印章0/2", 100, 650, 160, 30),
            B("苦修", gx - 211 - 20, gy - 167 - 10, 40, 20),
            B("恐惧：传闻+50", gx - 250, gy - 100, 160, 20),
            B("5|购买", gx - 30, gy - 10, 60, 20),
            B("同心拉格", 1397 - 211 - 30, 476 - 167 - 10, 60, 20),
            B("提升同族等级", 1397 - 250, 476 - 100, 120, 20),
            B("3|购买", 1397 - 30, 476 - 10, 60, 20),
            B("未知卡", gx - 211 - 20, 698 - 167 - 10, 40, 20),
            B("4|购买", gx - 30, 698 - 10, 60, 20),
        ]
        view = vr.parse_shop_view(boxes, (1920, 1080))
        self.assertIsNotNone(view)
        self.assertEqual((view.money, view.knower_count, view.knower_max,
                          view.seal_count, view.seal_max), (37, 1, 5, 0, 2))
        self.assertTrue(view.count_known)
        self.assertEqual([(o.name, o.cost, o.x, o.y) for o in view.offers],
                         [("苦修", 5, 857, 476), ("同心拉格", 3, 1397, 476), ("未知卡", 4, 857, 698)])
        self.assertIn("恐惧", view.offers[0].desc)
        self.assertIsNone(vr.parse_shop_view([B("无关", 0, 0)], (1920, 1080)))
        separate_money = [B("桌边服务", 10, 10, 60, 20), B("下一回合", 10, 900, 60, 20),
                          B("秘密线索", 200, 40, 80, 20), B("42", 300, 40, 30, 20),
                          B("知情者", 100, 600, 60, 20), B("2/6", 180, 600, 40, 20)]
        view2 = vr.parse_shop_view(separate_money, (1920, 1080))
        self.assertEqual((view2.money, view2.knower_count, view2.knower_max), (42, 2, 6))
        ambiguous_price = [
            B("苦修", gx - 211 - 20, gy - 167 - 10, 40, 20),
            B("5|购买", gx - 30, gy - 10, 60, 20), B("6", gx - 22 - 10, gy - 10, 20, 20),
            B("桌边服务", 10, 10, 60, 20), B("下一回合", 10, 900, 60, 20)]
        view3 = vr.parse_shop_view(ambiguous_price, (1920, 1080))
        self.assertEqual(len(view3.offers), 1)
        self.assertIsNone(view3.offers[0].cost)

    def test_decide_progress(self):
        self.assertEqual(vr.decide_progress(1, 3, mode="advance").action, "start")
        switch = vr.decide_progress(3, 3, mode="advance")
        self.assertEqual((switch.action, switch.locked), ("switch_role", False))
        self.assertEqual(vr.decide_progress(3, 3, mode="repeat").action, "start")
        locked = vr.decide_progress(3, 3, mode="advance", locked=True)
        self.assertEqual((locked.action, locked.locked), ("stop", True))
        self.assertEqual(vr.decide_progress(None, 3).action, "stop")
        self.assertEqual(vr.decide_progress(4, 3).action, "stop")
        self.assertEqual(vr.decide_progress(0, 0).action, "stop")
        next_role = vr.decide_progress(3, 3, mode="advance", role_id="01", next_role="02")
        self.assertIn("02", next_role.reason)
        self.assertEqual(vr.next_role_id("01"), "02")
        self.assertEqual(vr.next_role_id("05"), "06")
        self.assertEqual(vr.next_role_id("06"), "")
        self.assertEqual(vr.next_role_id("99"), "")
        loop_stop = vr.decide_progress(3, 3, mode="advance", role_id="02",
                                       visited_full={"01", "02", "03"})
        self.assertEqual((loop_stop.action, loop_stop.locked), ("stop", True))

    def test_parse_sell_dialog(self):
        ok_boxes = [B("偶合之冠", 900, 300), B("偶数传闻+4可信度", 900, 360),
                    B("出售 3", 860, 700), B("取消", 1040, 700)]
        info = vr.parse_sell_dialog(ok_boxes, "偶合之冠")
        self.assertTrue(info.name_matched)
        self.assertIs(info.sellable, True)
        self.assertEqual((info.price, info.sell_button_text, info.cancel_button_text),
                         (3, "出售3", "取消"))
        fated = vr.parse_sell_dialog([B("偶合之冠", 900, 300), B("宿命：无法卖出", 900, 360),
                                      B("出售", 860, 700), B("取消", 1040, 700)], "偶合之冠")
        self.assertIs(fated.sellable, False)
        wrong = vr.parse_sell_dialog([B("金月之冠", 900, 300), B("出售", 860, 700)], "偶合之冠")
        self.assertFalse(wrong.name_matched)
        self.assertIs(wrong.sellable, False)
        no_btn = vr.parse_sell_dialog([B("偶合之冠", 900, 300), B("取消", 1040, 700)], "偶合之冠")
        self.assertIsNone(no_btn.sellable)
        dup_btn = vr.parse_sell_dialog([B("偶合之冠", 900, 300), B("出售", 860, 700),
                                        B("卖出", 960, 700)], "偶合之冠")
        self.assertIsNone(dup_btn.sellable)

    def test_reward_multiplier_rules_and_parsers(self):
        self.assertEqual(vr.normalize_multiplier_mode("auto"), "auto")
        self.assertEqual(vr.normalize_multiplier_mode("x2"), "2")
        self.assertEqual(vr.normalize_multiplier_mode("3倍"), "3")
        self.assertEqual(vr.normalize_multiplier_mode("bad"), "1")
        # auto 按余额与剩余上限挑最大
        self.assertEqual(vr.resolve_reward_multiplier(120, 5, mode="auto")[0], 3)
        self.assertEqual(vr.resolve_reward_multiplier(120, 2, mode="auto")[0], 2)
        self.assertEqual(vr.resolve_reward_multiplier(12, 5, mode="auto")[0], 2)
        self.assertEqual(vr.resolve_reward_multiplier(12, 5, mode="auto", reserve_stamina=5)[0], 1)
        self.assertEqual(vr.resolve_reward_multiplier(12, 5, mode="auto", reserve_stamina=10)[0], 0)
        # 固定倍数降档 vs 严格跳过
        self.assertEqual(vr.resolve_reward_multiplier(12, 5, mode="3", auto_downgrade=True)[0], 2)
        self.assertEqual(vr.resolve_reward_multiplier(12, 5, mode="3", auto_downgrade=False)[0], 0)
        self.assertEqual(vr.resolve_reward_multiplier(20, 5, mode="3", auto_downgrade=True,
                                                      available_multipliers=(1, 2))[0], 2)
        # decide_result 联动
        win = ["领取奖励", "跳过并退出", "12/300"]
        d_auto = vr.decide_result(win, auto_claim=True, max_claim=5, stamina=12,
                                  multiplier="auto", available_multipliers=(1, 2, 3))
        self.assertEqual((d_auto.action, d_auto.claim_count, d_auto.stamina_cost, d_auto.multiplier),
                         ("claim", 2, 10, 2))
        d_strict = vr.decide_result(win, auto_claim=True, max_claim=5, stamina=12,
                                    multiplier="3", auto_downgrade=False,
                                    available_multipliers=(1, 2, 3))
        self.assertEqual(d_strict.action, "skip")
        # OCR 倍数与消耗解析
        mult_boxes = [B("x1", 500, 800), B("×2", 600, 800), B("3倍", 700, 800),
                      B("消耗x30", 800, 800), B("x2", 900, 800)]  # x2 重复歧义应剔除
        parsed = vr.parse_reward_multipliers(mult_boxes)
        self.assertEqual(sorted(parsed), [1, 3])
        self.assertEqual(vr.parse_reward_cost(["消耗 10", "120/300"]), 10)
        self.assertEqual(vr.parse_reward_cost(["消耗：15"]), 15)
        self.assertIsNone(vr.parse_reward_cost(["消耗 10", "消耗 15"]))

    def test_decide_final_round_only_settles_on_last_round(self):
        texts = ["回合 4/4", "红藤尽头", "结算"]
        decision = vr.decide_final_round(texts, round_index=4, round_total=4)
        self.assertEqual((decision.action, decision.target_text), ("settle", "结算"))
        self.assertEqual(vr.decide_final_round(texts, round_index=3, round_total=4).action,
                         "stop")
        self.assertEqual(vr.decide_final_round(texts).action, "stop")
        self.assertEqual(vr.decide_final_round(["红藤尽头", "结算"], round_index=4,
                                              round_total=4).action, "settle")
        self.assertEqual(vr.decide_final_round(["红藤尽头"], round_index=4,
                                              round_total=4).action, "stop")
        self.assertEqual(vr.decide_final_round(["回合 4/4", "结算"], round_index=4,
                                              round_total=4).action, "stop")
        self.assertEqual(vr.decide_final_round(texts, round_index=4, round_total=30).action,
                         "stop")

    def test_decide_result_reward_defaults_and_claim_budget(self):
        win = ["领取奖励", "跳过并退出", "120/300"]
        skip = vr.decide_result(win)
        self.assertEqual((skip.action, skip.target_text, skip.claim_count),
                         ("skip", "跳过并退出", 0))
        claim = vr.decide_result(win, auto_claim=True, max_claim=2, stamina=120)
        self.assertEqual((claim.action, claim.target_text, claim.claim_count, claim.stamina_cost),
                         ("claim", "领取奖励", 1, 5))
        self.assertEqual(vr.decide_result(win, auto_claim=True, max_claim=0, stamina=120).action,
                         "skip")
        self.assertEqual(vr.decide_result(win, auto_claim=True, max_claim=2, claims_done=2,
                                          stamina=120).action, "skip")
        self.assertEqual(vr.decide_result(win, auto_claim=True, max_claim=2, stamina=3).action,
                         "skip")
        self.assertEqual(vr.decide_result(win, auto_claim=True, max_claim=2, stamina=None).action,
                         "skip")
        self.assertEqual(vr.decide_result(["领取奖励", "跳过并退出", "退出"], auto_claim=False)
                         .target_text, "跳过并退出")
        self.assertEqual(vr.decide_result(["领取奖励", "跳过"], auto_claim=False).target_text,
                         "跳过")
        self.assertEqual(vr.decide_result(["领取奖励", "退出"], auto_claim=False).target_text,
                         "退出")
        self.assertEqual(vr.decide_result(["领取奖励"]).action, "stop")

    def test_decide_result_failure_retry_and_stats(self):
        fail = ["竞秘失败", "重新挑战", "退出"]
        retry = vr.decide_result(fail, retries=0, max_retries=2)
        self.assertEqual((retry.action, retry.target_text), ("retry", "重新挑战"))
        exit_ = vr.decide_result(fail, retries=2, max_retries=2)
        self.assertEqual((exit_.action, exit_.target_text), ("exit", "退出"))
        self.assertEqual(vr.decide_result(fail, auto_retry=False).action, "exit")
        self.assertEqual(vr.decide_result(["竞秘失败"]).action, "stop")
        stats = vr.decide_result(["竞秘失败", "点击空白处继续"])
        self.assertEqual((stats.action, stats.target_text),
                         ("stats_continue", "点击空白处继续"))
        self.assertEqual(vr.decide_result(["竞秘失败", "点击任意处继续"], won=False).target_text,
                         "点击任意处继续")
        exit_match = vr.decide_result(["领取奖励", "重新挑战", "退出"], won=True,
                                      auto_claim=False)
        self.assertEqual((exit_match.action, exit_match.target_text), ("skip", "退出"))


class HandGeometryTest(unittest.TestCase):
    def test_load_rank_templates_complete_and_invalid_dir(self):
        templates = vr.load_rank_templates()
        self.assertEqual(sorted(templates), sorted(vr.RANKS))
        for rank, items in templates.items():
            self.assertTrue(items, rank)
            for item in items:
                self.assertEqual(item.shape, vr.GLYPH_SIZE)
                self.assertLess(int(item.min()), int(item.max()))
        empty = make_tmpdir()
        try:
            with self.assertRaises(ValueError):
                vr.load_rank_templates(empty)
            with self.assertRaises(ValueError):
                vr.load_rank_templates(os.path.join(empty, "missing"))
        finally:
            shutil.rmtree(empty, ignore_errors=True)

    def test_layout_8_9_10_cards_and_raised_flags(self):
        cards8 = ["AM", "KM", "QM", "JM", "TM", "9M", "8M", "7M"]
        frame8 = build_frame(cards8, pitch=110)
        layout = vr.detect_hand_layout(frame8)
        self.assertEqual(len(layout), 8)
        self.assertEqual([item["left"] for item in layout], [400 + 110 * i for i in range(8)])
        self.assertTrue(all(item["top"] == 800 for item in layout))
        self.assertFalse(any(item["raised"] for item in layout))
        raised = vr.detect_hand_layout(build_frame(cards8, pitch=110, raised=(0, 2)), count=8)
        self.assertEqual([item["raised"] for item in raised],
                         [True, False, True, False, False, False, False, False])
        cards10 = ["AM", "KM", "3M", "4M", "6M", "2R", "5F", "8S", "9R", "7R"]
        frame10 = build_frame(cards10, pitch=90)
        self.assertEqual(len(vr.detect_hand_layout(frame10)), 9)  # 自动检测会被 10 张压缩骗成 9
        layout10 = vr.detect_hand_layout(frame10, count=10)
        self.assertEqual(len(layout10), 10)
        self.assertEqual([item["left"] for item in layout10], [400 + 90 * i for i in range(10)])
        self.assertEqual(vr.detect_hand_layout(np.zeros((1080, 1920, 3), np.uint8)), None)
        self.assertEqual(vr.detect_hand_layout(np.zeros((720, 1280, 3), np.uint8)), None)

    def test_glyph_patch_and_suit_votes(self):
        frame = build_frame(["AM", "KR", "QS", "JF", "TM", "9M", "8M", "7M"], pitch=110)
        layout = vr.detect_hand_layout(frame)
        for i, (card, item) in enumerate(zip(["AM", "KR", "QS", "JF"], layout)):
            patch = vr.glyph_patch(frame, item["left"], item["top"])
            self.assertEqual(patch.shape, vr.GLYPH_SIZE)
            self.assertEqual(int(patch.max()), 255)
            template = TEMPLATES[card[0]][i % len(TEMPLATES[card[0]])]
            score = float(cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED).max())
            self.assertGreater(score, 0.95)
            suit, conf = vr.suit_votes(frame, item["left"], item["top"])
            self.assertEqual(suit, card[1])
            self.assertGreater(conf, 0.9)
        self.assertIsNone(vr.glyph_patch(np.zeros((1080, 1920, 3), np.uint8), 1900, 1000))
        self.assertEqual(vr.suit_votes(np.zeros((1080, 1920, 3), np.uint8), 400, 800),
                         ("?", 0.0))

    def test_rank_from_scores_and_confidence_rules(self):
        self.assertEqual(vr.rank_from_scores({}), ("?", 0.0))
        self.assertEqual(vr.rank_from_scores({"A": 0.9, "K": 0.5}), ("A", 0.9))
        self.assertEqual(vr.rank_from_scores({"A": 0.9, "K": 0.85}), ("A", 0.9))
        self.assertEqual(vr.rank_from_scores({"A": 0.7, "K": 0.4}), ("A", 0.85))
        self.assertEqual(vr.rank_from_scores({"A": 0.5, "K": 0.4}), ("A", 0.5))
        self.assertTrue(vr.is_confident_card(0.8, 0.6))
        self.assertFalse(vr.is_confident_card(0.79, 0.6))
        self.assertFalse(vr.is_confident_card(0.9, 0.59))


class StateFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_load_roundtrip_and_atomic(self):
        path = os.path.join(self.tmp, "state.json")
        state = vr.default_state("05")
        state["knowers"].append({"id": "named", "name": "同乐之冠"})
        state["levels"]["同族"] = [65, 9]
        state["seen"] = ["AM", "KM"]
        state["targets"] = {"1/14": {"2": 300}}
        vr.save_state_file(path, state)
        loaded = vr.load_state_file(path)
        self.assertEqual(loaded["role_id"], "05")
        self.assertEqual(loaded["knowers"][0]["name"], "同乐之冠")
        self.assertEqual(loaded["levels"]["同族"], [65, 9])
        self.assertFalse(os.path.exists(path + ".tmp"))
        normalized = vr.normalize_state({"role_id": "05", "knowers": ["同乐之冠"]})
        self.assertEqual(normalized["hand_size"], 10)
        self.assertEqual(normalized["knowers"][0]["id"], "named")
        self.assertEqual(normalized["seen"], [])
        self.assertEqual(normalized["levels"], {})

    def test_corrupt_missing_and_reset(self):
        path = os.path.join(self.tmp, "state.json")
        self.assertIsNone(vr.load_state_file(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{bad")
        self.assertEqual(vr.load_state_file(path, default={}), {})
        self.assertIsNone(vr.load_state_file(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[]")
        self.assertIsNone(vr.load_state_file(path))
        fresh = vr.normalize_state([], role_id="03")
        self.assertTrue(fresh["no_face"])
        old = vr.default_state("01")
        old["targets"] = {"1/3": {"1": 150}}
        old["knowers"] = [{"id": "named", "name": "苦修"}]
        old["levels"] = {"同族": [60, 8]}
        reset = vr.new_run_state(old, role_id="01", strategy="classic")
        self.assertEqual(reset["targets"], {"1/3": {"1": 150}})
        self.assertEqual(reset["knowers"], [])
        self.assertEqual(reset["levels"], {})
        self.assertEqual((reset["plays"], reset["disc"]), (3, 3))


if __name__ == "__main__":
    unittest.main()
