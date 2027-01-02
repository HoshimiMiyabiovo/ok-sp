"""同谋赠礼 / 每日送礼（tasks/partner_gift_rules.py + tasks/partner_gift.py）离线测试。"""

import sys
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

from tasks import partner_gift_rules as gr
from tasks.game_base import GameTaskBase
from tasks.partner_gift import PartnerGiftFlowMixin, PartnerGiftTask


def B(name, x=0, y=0, w=100, h=100):
    return Box(x, y, w, h, 1.0, name)


def _make_gift_frame(*, heart_ratio=0.0, bar_bgr=None, all_red=False):
    frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    # 礼物格位于 (200, 300, 100, 100)
    if all_red:
        frame[300:400, 200:300] = (0, 0, 240)
        return frame
    if heart_ratio > 0:
        # 2026-12-30 实机红心在礼物图标左上角；角标 roi: x=[200..245], y=[300..345] -> 45x45
        roi_h, roi_w = 45, 45
        side = max(1, int(round((roi_h * roi_w * heart_ratio) ** 0.5)))
        frame[305:305 + side, 205:205 + side] = (20, 20, 240)
    if bar_bgr is not None:
        # 品质条 roi: x=[205..295], y=[380..398]
        frame[380:398, 205:295] = bar_bgr
    return frame


def _bgr_from_hsv(h, s, v):
    pixel = np.uint8([[[h, s, v]]])
    bgr = cv2.cvtColor(pixel, cv2.COLOR_HSV2BGR)[0, 0]
    return tuple(int(c) for c in bgr)


class PartnerGiftRulesTest(unittest.TestCase):
    def test_partner_name_aliases_and_portrait_filtering_and_conflict(self):
        self.assertEqual(gr.normalize_partner_name("辛西亚"), "馨西亚二世")
        self.assertEqual(gr.normalize_partner_name("女侦探"), "侦探")
        self.assertEqual(gr.normalize_partner_name("考迪莱"), "考狄莱")

        # 缺失的多时装模板被安全过滤
        available = gr.filter_available_portrait_specs(
            gr.PARTNER_PORTRAIT_SPECS,
            lambda name: name in ("char_lorin", "partner_lorin_skin_1"),
        )
        self.assertEqual(len(available), 2)

        # 头像与 OCR 一致 -> both
        who, src, _ = gr.resolve_partner_identity(("劳伦", "skin_1", 0.91), ["劳伦"])
        self.assertEqual((who, src), ("劳伦", "both"))

        # 头像与 OCR 冲突 -> conflict
        who2, src2, reason = gr.resolve_partner_identity(("劳伦", "default", 0.88), ["灰姑娘"])
        self.assertEqual((who2, src2), ("", "conflict"))
        self.assertIn("劳伦", reason)
        self.assertIn("灰姑娘", reason)

        # 无头像时单 OCR 命中
        who3, src3, _ = gr.resolve_partner_identity(None, ["灰姑娘"])
        self.assertEqual((who3, src3), ("灰姑娘", "ocr"))

    def test_portrait_specs_cover_all_eight_registered_characters(self):
        default_specs = [s for s in gr.PARTNER_PORTRAIT_SPECS if s.costume_id == "default"]
        self.assertEqual(
            {s.partner_name for s in default_specs},
            {"侦探", "劳伦", "阿芙", "考狄莱", "馨西亚二世", "法索", "灰姑娘", "库拉蒂"},
        )
        mapping = {s.partner_name: s.feature_name for s in default_specs}
        self.assertEqual(mapping["灰姑娘"], "char_cinderella")
        self.assertEqual(mapping["库拉蒂"], "char_gratia")

        # default 头像必须在 assets/templates 里有导出切片，否则运行时 feature_exists=False
        template_dir = ROOT / "assets" / "templates"
        for partner_name, feature_name in mapping.items():
            with self.subTest(partner=partner_name):
                self.assertTrue(
                    list(template_dir.glob("%s_*.png" % feature_name)),
                    f"{feature_name}（{partner_name}）缺少 assets/templates 导出切片",
                )

    def test_new_partner_aliases_and_portrait_identity(self):
        self.assertEqual(gr.normalize_partner_name("库拉蒂"), "库拉蒂")
        self.assertEqual(gr.normalize_partner_name("灰姑娘"), "灰姑娘")
        self.assertEqual(gr.normalize_partner_name("厄什栗"), "灰姑娘")

        who, src, _ = gr.resolve_partner_identity(("库拉蒂", "default", 0.90), ["库拉蒂"])
        self.assertEqual((who, src), ("库拉蒂", "both"))
        who2, src2, _ = gr.resolve_partner_identity(("灰姑娘", "default", 0.88), ["厄什栗"])
        self.assertEqual((who2, src2), ("灰姑娘", "both"))

        # 两个新模板都存在时不会被过滤器丢掉
        available = gr.filter_available_portrait_specs(
            gr.PARTNER_PORTRAIT_SPECS,
            lambda name: name in ("char_cinderella", "char_gratia"),
        )
        self.assertEqual(
            {(s.partner_name, s.feature_name) for s in available},
            {("灰姑娘", "char_cinderella"), ("库拉蒂", "char_gratia")},
        )

    def test_detect_red_heart_and_rarity_bars(self):
        box = B("gift", 200, 300, 100, 100)

        fav_frame = _make_gift_frame(heart_ratio=0.18)
        is_fav, ratio = gr.detect_red_heart(fav_frame, box)
        self.assertTrue(is_fav)
        self.assertGreater(ratio, 0.08)

        plain_frame = _make_gift_frame(heart_ratio=0.0)
        self.assertFalse(gr.detect_red_heart(plain_frame, box)[0])

        # 纯红底误报排除
        red_bg = _make_gift_frame(all_red=True)
        self.assertFalse(gr.detect_red_heart(red_bg, box)[0])

        # 金/紫/蓝/绿/未知
        cases = (
            (_bgr_from_hsv(24, 210, 230), gr.RARITY_GOLD),
            (_bgr_from_hsv(142, 180, 200), gr.RARITY_PURPLE),
            (_bgr_from_hsv(108, 190, 210), gr.RARITY_BLUE),
            (_bgr_from_hsv(60, 180, 200), gr.RARITY_GREEN),
            ((120, 120, 120), gr.RARITY_UNKNOWN),
        )
        for bgr, expected in cases:
            with self.subTest(expected=expected):
                frame = _make_gift_frame(bar_bgr=bgr)
                rarity, _ = gr.detect_gift_rarity(frame, box)
                self.assertEqual(rarity, expected)

    def test_quota_affinity_forbidden_and_selection_policies(self):
        self.assertEqual(gr.parse_daily_gift_quota(["今日赠礼次数 2/3"]), (2, 3))
        self.assertEqual(gr.parse_daily_gift_quota(["今日已达上限"]), (0, 3))
        self.assertTrue(gr.is_affinity_maxed(["Lv.5"]))
        self.assertTrue(gr.is_affinity_maxed(["好感已满"]))
        self.assertFalse(gr.is_affinity_maxed(["Lv.3"]))
        self.assertIn("商行", gr.find_forbidden_purchase_texts(["前往商行购买"]))
        self.assertEqual(gr.parse_gift_count("×4"), 4)

        gold_fav = gr.GiftCandidate(0, B("g", 0, 0), "金礼", True, 0.2, gr.RARITY_GOLD, 2)
        purple_fav = gr.GiftCandidate(1, B("p", 0, 0), "紫礼", True, 0.2, gr.RARITY_PURPLE, 3)
        blue_normal = gr.GiftCandidate(2, B("b", 0, 0), "蓝礼", False, 0.0, gr.RARITY_BLUE, 5)
        forbidden_item = gr.GiftCandidate(3, B("f", 0, 0), "商行礼包", True, 0.2, gr.RARITY_PURPLE, 1, forbidden=True)

        # 默认仅红心喜爱 + 保留金礼 -> 选紫礼
        chosen, _ = gr.select_best_gift(
            [gold_fav, purple_fav, blue_normal, forbidden_item],
            policy="favorite_only", rarity_mode="purple_keep_gold",
        )
        self.assertEqual(chosen.name, "紫礼")

        # 金色优先 -> 选金礼
        chosen_gold, _ = gr.select_best_gift(
            [gold_fav, purple_fav],
            policy="favorite_only", rarity_mode="gold_first",
        )
        self.assertEqual(chosen_gold.name, "金礼")

        # 紫色优先（含金色）无紫礼时选金礼
        chosen_pg, _ = gr.select_best_gift(
            [gold_fav],
            policy="favorite_only", rarity_mode="purple_with_gold",
        )
        self.assertEqual(chosen_pg.name, "金礼")

        # 仅红心喜爱且只有普通礼 -> None
        none_pick, reason = gr.select_best_gift([blue_normal], policy="favorite_only")
        self.assertIsNone(none_pick)
        self.assertIn("非红心喜爱", reason)

    def test_parse_gift_count_near_only_uses_target_slot(self):
        target = B("×5", 200, 300, 100, 100)
        # 目标格同位置读到 ×4 -> 4
        self.assertEqual(
            gr.parse_gift_count_near([B("×4", 200, 300, 100, 100)], target), 4
        )
        # 别的礼物存量更小（×1）且离目标格很远 -> 不采信
        self.assertIsNone(
            gr.parse_gift_count_near([B("×1", 400, 300, 100, 100)], target)
        )
        # 目标格附近没有数量文本时返回 None，不回退全屏最小值
        self.assertIsNone(
            gr.parse_gift_count_near(
                [B("×1", 400, 300, 100, 100), B("今日赠礼次数 3/3", 100, 100)],
                target,
            )
        )
        # OCR 框轻微抖动仍可匹配
        self.assertEqual(
            gr.parse_gift_count_near([B("×4", 204, 302, 96, 96)], target), 4
        )

    def test_live_gift_page_fixture_detects_heart_rarity_and_quota(self):
        """2026-12-30 实机赠送礼物页：红心在左上、紫/金品质条在底部、3/3 次数读数。"""
        frame = cv2.imread(str(ROOT / "ok_templates" / "partner_gift_page.png"))
        self.assertIsNotNone(frame)
        height, width = frame.shape[:2]
        slots = []
        for idx, (x, y, w, h) in enumerate(gr.LIVE_GIFT_SLOT_RATIOS):
            slots.append(SimpleNamespace(
                name=f"gift_slot_{idx + 1}", x=x * width, y=y * height,
                width=w * width, height=h * height,
            ))
        self.assertTrue(gr.detect_red_heart(frame, slots[0])[0], "紫色猫玩偶应有左上红心")
        self.assertFalse(gr.detect_red_heart(frame, slots[1])[0], "水晶球无红心")
        self.assertEqual(gr.detect_gift_rarity(frame, slots[0])[0], gr.RARITY_PURPLE)
        self.assertEqual(gr.detect_gift_rarity(frame, slots[1])[0], gr.RARITY_GOLD)
        live_texts = [
            "赠送礼物", "默契等级", "馨西亚二世", "2", "111/500",
            "馨西亚二世今日可接受", "3/3 (+0)", "今日可赠送：12", "请选择要赠送的礼物",
        ]
        self.assertEqual(gr.parse_daily_gift_quota(live_texts), (3, 3))
        after_texts = [
            "赠送礼物", "默契等级", "馨西亚二世", "2", "311/500",
            "馨西亚二世今日可接受", "2/3 (+0)", "今日可赠送：11", "请选择要赠送的礼物",
        ]
        self.assertEqual(gr.parse_daily_gift_quota(after_texts), (2, 3))

    def test_runtime_gift_conversion_injects_live_calibrated_defaults(self):
        from tasks.ui_config import partner_gift_config_to_runtime

        runtime = partner_gift_config_to_runtime({"启用同谋赠礼": True})
        self.assertEqual(runtime["Gift Tab Point"], "%.5f,%.5f" % gr.LIVE_GIFT_TAB_POINT)
        self.assertEqual(len(runtime["Gift Slot Boxes"]), 2)
        self.assertEqual(runtime["Gift Slot Boxes"][0].split(",")[:2], ["0.03750", "0.78796"])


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


class FakeGiftTask(PartnerGiftFlowMixin, GameTaskBase):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(
            frame=_make_gift_frame(heart_ratio=0.18, bar_bgr=_bgr_from_hsv(142, 180, 200)),
            check_enabled=lambda: None,
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            current_task=None,
        )
        self._claim_journal_override = RecordingJournal()
        self.clicks = []
        self.shots = []
        self.logs = []
        self._ocr_seq = []

    def log_info(self, msg, *args, **kwargs):
        self.logs.append(str(msg))

    log_warning = log_info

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
        if self._ocr_seq:
            return self._ocr_seq.pop(0)
        return []

    def click(self, x=-1, y=-1, **kwargs):
        self.clicks.append(getattr(x, "name", str(x)))


class PartnerGiftFlowTest(unittest.TestCase):
    def test_gate_off_does_nothing(self):
        task = FakeGiftTask({"Run Partner Gift": False})
        self.assertEqual(task._run_partner_gift(), "未启用")
        self.assertEqual(task.clicks, [])

    def test_complete_gift_flow_with_journal_and_receipt(self):
        slot = B("星辰怀表", 200, 300, 100, 100)
        task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
            "Gift Max Per Partner": 1,
            "Gift Slot Boxes": [slot],
        })
        task._ocr_seq = [
            [B("劳伦", 100, 200)],  # 身份校验
            [B("今日赠礼次数 3/3", 100, 100)],  # 扫描前
            [B("赠送", 1400, 900)],  # 确认按钮
            [B("好感提升", 900, 500)],  # 回执
        ]
        with mock.patch.object(task, "_gift_open_partner_page"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(task, "_gift_open_tab"), \
                mock.patch.object(task, "_gift_match_portrait", return_value=("劳伦", "default", 0.90)):
            result = task._run_partner_gift()

        self.assertIn("共送出 1 份", result)
        self.assertFalse(task._claim_journal_override.pending)
        self.assertEqual(
            [(e[0], e[1]) for e in task._claim_journal_override.events],
            [("begin", "partner_gift"), ("confirm", "同谋赠礼回执：notice（识别到好感提升/赠礼成功提示）")],
        )

    def test_conflict_identity_and_unverified_receipt_and_purchase_button(self):
        slot = B("星辰怀表", 200, 300, 100, 100)
        conflict_task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
        })
        conflict_task._ocr_seq = [[B("灰姑娘", 100, 200)]]
        with mock.patch.object(conflict_task, "_gift_open_partner_page"), \
                mock.patch.object(conflict_task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(conflict_task, "_gift_open_tab"), \
                mock.patch.object(conflict_task, "_gift_match_portrait", return_value=("劳伦", "default", 0.9)):
            with self.assertRaises(TaskDisabledException):
                conflict_task._run_partner_gift()
        self.assertIn("gift_identity_conflict", conflict_task.shots)

        # 回执超时保留 pending
        unv_task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
            "Gift Max Per Partner": 1,
            "Gift Receipt Timeout": 1.0,
            "Gift Slot Boxes": [slot],
        })
        unv_task._ocr_seq = [
            [B("劳伦", 100, 200)],
            [B("今日赠礼次数 3/3", 100, 100)],
            [B("赠送", 1400, 900)],
            [B("今日赠礼次数 3/3", 100, 100)],
            [B("今日赠礼次数 3/3", 100, 100)],
        ]
        with mock.patch.object(unv_task, "_gift_open_partner_page"), \
                mock.patch.object(unv_task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(unv_task, "_gift_open_tab"), \
                mock.patch.object(unv_task, "_gift_match_portrait", return_value=None), \
                mock.patch("tasks.partner_gift.time.time", side_effect=[0.0, 0.5, 2.0]):
            with self.assertRaises(TaskDisabledException):
                unv_task._run_partner_gift()
        self.assertTrue(unv_task._claim_journal_override.pending)
        self.assertIn("gift_receipt_unverified", unv_task.shots)

        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = False
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            shell = PartnerGiftTask()
        self.assertFalse(shell.visible)
        self.assertFalse(shell.default_config["启用同谋赠礼"])

    def test_count_receipt_ignores_other_gifts_with_smaller_stock(self):
        # 选中礼物持有 5，另一个礼物只有 1；点击后选中礼物仍为 5（未减少），
        # 不能因为全屏最小数量 1 < 5 就误判回执成功。
        task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
            "Gift Max Per Partner": 1,
            "Gift Receipt Timeout": 1.0,
        })
        scan = [
            B("×5", 200, 300, 100, 100),
            B("×1", 400, 300, 100, 100),
            B("今日赠礼次数 3/3", 100, 100),
        ]
        task._ocr_seq = [
            [B("劳伦", 100, 200)],  # 身份校验
            scan,  # 扫描前
            [B("赠送", 1400, 900)],  # 确认按钮
            scan,  # 回执 1：选中礼物仍 ×5，另一礼物 ×1
            scan,  # 回执 2：超时
        ]
        with mock.patch.object(task, "_gift_open_partner_page"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(task, "_gift_open_tab"), \
                mock.patch.object(task, "_gift_match_portrait", return_value=None), \
                mock.patch("tasks.partner_gift.time.time", side_effect=[0.0, 0.5, 2.0]):
            with self.assertRaises(TaskDisabledException):
                task._run_partner_gift()
        self.assertTrue(task._claim_journal_override.pending)
        self.assertIn("gift_receipt_unverified", task.shots)
        self.assertNotIn("confirm", [e[0] for e in task._claim_journal_override.events])

    def test_count_receipt_accepts_chosen_gift_count_drop(self):
        task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
            "Gift Max Per Partner": 1,
        })
        scan = [
            B("×5", 200, 300, 100, 100),
            B("×1", 400, 300, 100, 100),
            B("今日赠礼次数 3/3", 100, 100),
        ]
        after = [
            B("×4", 200, 300, 100, 100),
            B("×1", 400, 300, 100, 100),
            B("今日赠礼次数 3/3", 100, 100),
        ]
        task._ocr_seq = [
            [B("劳伦", 100, 200)],
            scan,
            [B("赠送", 1400, 900)],
            after,
        ]
        with mock.patch.object(task, "_gift_open_partner_page"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(task, "_gift_open_tab"), \
                mock.patch.object(task, "_gift_match_portrait", return_value=None):
            result = task._run_partner_gift()
        self.assertIn("共送出 1 份", result)
        self.assertFalse(task._claim_journal_override.pending)
        confirms = [e[1] for e in task._claim_journal_override.events if e[0] == "confirm"]
        self.assertEqual(len(confirms), 1)
        self.assertIn("count", confirms[0])
        self.assertIn("5→4", confirms[0])

    def test_live_post_send_quota_receipt(self):
        """2026-12-30 实机赠送后 OCR：今日可接受 3/3→2/3，无「已获得」浮层、无好感提示。"""
        task = FakeGiftTask({"Run Partner Gift": True, "Gift Receipt Timeout": 2.0})
        task._ocr_seq = [[
            B("赠送礼物", 100, 60), B("默契等级", 1600, 100), B("馨西亚二世", 1500, 170),
            B("2", 1700, 180), B("311/500", 1650, 260), B("馨西亚二世今日可接受", 1450, 700),
            B("2/3 (+0)", 1580, 750), B("今日可赠送：11", 1550, 810),
            B("请选择要赠送的礼物", 1650, 980),
        ]]
        kind, detail = task._gift_wait_receipt((3, 3), None)
        self.assertEqual(kind, "quota")
        self.assertIn("3→2", detail)

    def test_string_slot_specs_build_boxes_and_resolve_candidates(self):
        task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Slot Boxes": ["0.10417,0.27778,0.05208,0.09259"],
        })
        frame = _make_gift_frame(heart_ratio=0.18, bar_bgr=_bgr_from_hsv(142, 180, 200))
        candidates = task._gift_scan_candidates(frame, [])
        self.assertEqual(len(candidates), 1)
        self.assertTrue(candidates[0].is_favorite)
        self.assertEqual(candidates[0].rarity, gr.RARITY_PURPLE)
        self.assertEqual((candidates[0].box.x, candidates[0].box.y), (200, 300))

    def test_unknown_identity_fails_closed_without_gifting(self):
        slot = B("星辰怀表", 200, 300, 100, 100)
        task = FakeGiftTask({
            "Run Partner Gift": True,
            "Gift Target Partners": "劳伦",
            "Gift Max Per Partner": 1,
            "Gift Slot Boxes": [slot],
        })
        # 头像未命中、OCR 也没有任何角色名 -> source=unknown，必须拒绝赠送
        task._ocr_seq = [[B("今日赠礼次数 3/3", 100, 100)]]
        with mock.patch.object(task, "_gift_open_partner_page"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[B("劳伦", 100, 200)]), \
                mock.patch.object(task, "_gift_open_tab"), \
                mock.patch.object(task, "_gift_match_portrait", return_value=None):
            with self.assertRaises(TaskDisabledException):
                task._run_partner_gift()
        self.assertIn("gift_identity_unknown", task.shots)
        self.assertEqual(task._claim_journal_override.events, [])
        self.assertNotIn("赠送", task.clicks)

    def test_open_partner_page_waits_for_profile_load(self):
        """复现 2026-12-31：点「同谋」后首帧可能仍在淡入/转场，必须轮询等侧写页锚点就绪。"""
        task = FakeGiftTask({"Run Partner Gift": True})
        task._ocr_seq = [
            [],
            [B("加载中", 900, 540)],
            [B("侧写", 60, 60), B("默契等级", 1600, 100), B("馨西亚二世", 1500, 170)],
        ]
        with mock.patch.object(task, "_gift_open_esc_menu"), \
                mock.patch.object(task, "_find_boxes_containing",
                                  return_value=[B("同谋", 1120, 584, 50, 30)]), \
                mock.patch.object(task, "_gift_match_portrait", return_value=None):
            task._gift_open_partner_page()
        self.assertEqual(task.clicks, ["同谋"])
        self.assertEqual(task._ocr_seq, [])

    def test_no_target_unknown_identity_logs_scrubbed_ocr_and_saves_shot(self):
        """未填目标角色且仍无法识别身份时，必须记录脱敏 OCR 摘要并留调试截图。"""
        task = FakeGiftTask({"Run Partner Gift": True})
        fake_uid = "000000001"
        task._ocr_seq = [[
            B("某新角色", 1500, 170),
            B("UI" + "D:" + fake_uid, 40, 1040),
        ]]
        with mock.patch.object(task, "_gift_open_partner_page"), \
                mock.patch.object(task, "_gift_match_portrait", return_value=None), \
                mock.patch.object(task, "_gift_leave_to_main_world") as leave:
            result = task._run_partner_gift()
        self.assertEqual(result, "未识别到角色，跳过")
        self.assertIn("gift_identity_unknown", task.shots)
        self.assertTrue(any("某新角色" in msg for msg in task.logs))
        self.assertFalse(any(fake_uid in msg for msg in task.logs))
        leave.assert_called_once()


class PartnerGiftLiveEntryTest(unittest.TestCase):
    """2026-12-28 实机路径：同谋侧写页「赠礼」→ 未邀请确认框「确认」→ 事务所门口 Alt+「对话」
    → 会话面板「赠送礼物」→ 赠送礼物页（不送礼物）。"""

    def test_uninvited_chain_reaches_gift_page(self):
        task = FakeGiftTask({})
        talk = B("对话", 1052, 581, 52, 35)
        give_entry = B("赠送礼物", 1444, 584, 94, 27)
        confirm = B("确认", 1102, 621, 58, 36)
        tab = B("赠礼", 782, 226, 92, 34)
        waited = []
        cursor_clicks = []
        dialog = [B("馨西亚二世暂未被邀请来访，是否前往事务所门口向馨西亚二世赠", 610, 500, 698, 26)]
        page_marker = B("请选择要赠送的礼物", 1656, 979, 224, 32)

        def fake_wait_text(text, timeout=None):
            waited.append(text)
            return {"确认": confirm, "对话": talk, "赠送礼物": give_entry}.get(text)

        def fake_cursor_click(box):
            cursor_clicks.append(box.name)

        with mock.patch.object(task, "_find_boxes", side_effect=lambda text: [tab] if text == "赠礼" else []), \
                mock.patch.object(task, "_wait_text_box", side_effect=fake_wait_text), \
                mock.patch.object(task, "ocr", return_value=dialog), \
                mock.patch.object(task, "cursor_click_box", side_effect=fake_cursor_click), \
                mock.patch.object(task, "_gift_wait_any_textbox", return_value=page_marker):
            self.assertTrue(task._gift_open_tab())

        self.assertEqual(waited, ["确认", "对话", "赠送礼物"])
        self.assertEqual(task.clicks, ["赠礼", "确认"])
        self.assertEqual(cursor_clicks, ["对话", "赠送礼物"])

    def test_no_uninvited_dialog_returns_false_without_blind_click(self):
        task = FakeGiftTask({})
        tab = B("赠礼", 782, 226, 92, 34)
        with mock.patch.object(task, "_find_boxes", side_effect=lambda text: [tab] if text == "赠礼" else []), \
                mock.patch.object(task, "_wait_text_box", return_value=None), \
                mock.patch.object(task, "ocr", return_value=[B("馨西亚二世", 290, 296, 210, 47)]), \
                mock.patch.object(task, "cursor_click_box") as cursor_click:
            self.assertFalse(task._gift_open_tab())
        self.assertEqual(task.clicks, ["赠礼"])
        cursor_click.assert_not_called()

    def test_missing_talk_prompt_fails_with_evidence(self):
        task = FakeGiftTask({})
        tab = B("赠礼", 782, 226, 92, 34)
        confirm = B("确认", 1102, 621, 58, 36)
        dialog = [B("馨西亚二世暂未被邀请来访，是否前往事务所门口向馨西亚二世赠", 610, 500, 698, 26)]

        def fake_wait_text(text, timeout=None):
            return confirm if text == "确认" else None

        with mock.patch.object(task, "_find_boxes", side_effect=lambda text: [tab] if text == "赠礼" else []), \
                mock.patch.object(task, "_wait_text_box", side_effect=fake_wait_text), \
                mock.patch.object(task, "ocr", return_value=dialog), \
                mock.patch.object(task, "cursor_click_box") as cursor_click:
            with self.assertRaises(TaskDisabledException):
                task._gift_open_tab()
        self.assertIn("gift_talk_prompt_missing", task.shots)
        cursor_click.assert_not_called()

    def test_missing_tab_text_falls_back_only_on_profile_markers(self):
        task = FakeGiftTask({})
        confirm = B("确认", 1102, 621, 58, 36)
        talk = B("对话", 1052, 581, 52, 35)
        give_entry = B("赠送礼物", 1444, 584, 94, 27)
        profile = [B("侧写", 40, 60), B("默契等级", 1600, 100), B("馨西亚二世", 1500, 170)]
        dialog = [B("馨西亚二世暂未被邀请来访，是否前往事务所门口向馨西亚二世赠", 610, 500, 698, 26)]

        def fake_wait_text(text, timeout=None):
            return {"确认": confirm, "对话": talk, "赠送礼物": give_entry}.get(text)

        with mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "ocr", side_effect=[profile, dialog, dialog]), \
                mock.patch.object(task, "_wait_text_box", side_effect=fake_wait_text), \
                mock.patch.object(task, "cursor_click_box"), \
                mock.patch.object(task, "_gift_wait_any_textbox", return_value=B("请选择要赠送的礼物", 1656, 979)):
            self.assertTrue(task._gift_open_tab())
        self.assertEqual(task.clicks[0], "gift_tab_fallback")
        self.assertEqual(task.clicks[1], "确认")

        no_marker = FakeGiftTask({})
        with mock.patch.object(no_marker, "_find_boxes", return_value=[]), \
                mock.patch.object(no_marker, "ocr", return_value=[B("城中大事", 100, 100)]), \
                mock.patch("tasks.partner_gift.time.time", side_effect=[0.0, 1.0, 3.0]):
            self.assertFalse(no_marker._gift_open_tab())
        self.assertEqual(no_marker.clicks, [])

    def test_real_gift_page_ocr_parses_quota_and_affinity(self):
        # 2026-12-28 实机赠送礼物页 OCR 原样（去 UID/延迟）
        texts = [
            "羊", "赠送礼物", "默契等级", "馨西亚二世", "2", "55/500",
            "馨西亚二世今日可接受", "3/3 (+0)", "今日可赠送：12", "请选择要赠送的礼物",
        ]
        self.assertEqual(gr.parse_daily_gift_quota(texts), (3, 3))
        self.assertFalse(gr.is_affinity_maxed(texts))
        self.assertEqual(gr.normalize_partner_name("馨西亚二世"), "馨西亚二世")


if __name__ == "__main__":
    unittest.main(verbosity=2)
