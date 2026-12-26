"""咖啡工坊规则（tasks/coffee_rules.py）与 MIT spcoffee 核心（third_party/spcoffee）离线测试。

全部离线：合成假帧（2730x1536 基准 + 模板贴图/程序绘制卡片）、假 OCR 框；不连游戏窗口、不发输入。
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from tasks import coffee_rules as rules
from third_party.spcoffee import coffee_core as core

PKG = ROOT / "third_party" / "spcoffee"
CFG = core.default_config()
ANALYZER = core.CoffeeAnalyzer(CFG)
WIDTH, HEIGHT = CFG.baseline


def blank_frame(value=0):
    return np.full((HEIGHT, WIDTH, 3), value, dtype=np.uint8)


def paste_template(frame, signature):
    """把模板原图贴到 signature.roi 左上角（模拟游戏画面里出现该 UI 特征）。"""

    template = core.imread_color(signature.template_path)
    roi = signature.roi
    height, width = template.shape[:2]
    frame[roi.y:roi.y + height, roi.x:roi.x + width] = template
    return frame


def make_card(seed, width, height):
    """确定性随机色块/圆点图案：给 SIFT 提供足够特征点（测试夹具，不是游戏素材）。"""

    rng = np.random.default_rng(seed)
    image = np.full((height, width, 3), 245, dtype=np.uint8)
    for _ in range(14):
        x1, y1 = int(rng.integers(0, width - 20)), int(rng.integers(0, height - 20))
        x2 = min(width - 1, x1 + int(rng.integers(15, min(80, width - x1))))
        y2 = min(height - 1, y1 + int(rng.integers(15, min(80, height - y1))))
        color = tuple(int(value) for value in rng.integers(0, 200, 3))
        if rng.random() < 0.5:
            cv2.rectangle(image, (x1, y1), (x2, y2), color, -1)
        else:
            cv2.circle(image, (x1, y1), int(rng.integers(8, 30)), color, -1)
    return cv2.GaussianBlur(image, (3, 3), 0)


def box(name, x, y, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class ProvenanceTest(unittest.TestCase):
    def test_license_readme_notice_and_config_kept(self):
        self.assertTrue((PKG / "LICENSE").is_file())
        self.assertTrue((PKG / "README.md").is_file())
        self.assertTrue((PKG / "NOTICE.md").is_file())
        license_text = (PKG / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_text)
        self.assertIn("Qian0318/sp-auto-coffee", (PKG / "NOTICE.md").read_text(encoding="utf-8"))
        readme_text = (PKG / "README.md").read_text(encoding="utf-8")
        self.assertIn("Qian0318/sp-auto-coffee", readme_text)
        self.assertIn("移植说明", readme_text)
        self.assertIn("# sp-auto-coffee", readme_text)
        config = CFG
        self.assertEqual(config.baseline, (2730, 1536))
        self.assertEqual([step.name for step in config.steps],
                         ["step1", "step2", "step3", "step4"])
        # 上游 config.json 校准的「开始制作」点击点（2730x1536 基准）
        self.assertEqual(config.entry.click, (2371, 1325))
        self.assertEqual(config.entry.start_button_signature.name, "entry.start_button")
        self.assertEqual(len(config.entry.start_button_alternatives), 1)
        self.assertEqual(
            config.entry.start_button_alternatives[0].name,
            "entry.start_button_alternatives[0]")

    def test_all_signature_templates_exist_and_decode(self):
        signatures = [step.signature for step in CFG.steps]
        signatures.append(CFG.entry.title_signature)
        signatures.append(CFG.entry.start_button_signature)
        signatures.extend(CFG.entry.start_button_alternatives)
        if CFG.end.signature is not None:
            signatures.append(CFG.end.signature)
        for signature in signatures:
            with self.subTest(signature=signature.name):
                path = signature.template_path.resolve()
                self.assertTrue(path.is_file())
                self.assertEqual(path.parent, PKG / "assets" / "signatures")
                self.assertLessEqual(path.stat().st_size, 2 * 1024 * 1024,
                                     "模板图片必须 <= 2MiB（仓库体检限制）")
                image = core.imread_color(path)
                self.assertGreater(image.size, 0)
        for step in CFG.steps:
            if step.timing_control is not None:
                arrow = step.timing_control.arrow_template_path.resolve()
                self.assertTrue(arrow.is_file())
                self.assertEqual(arrow.parent, PKG / "assets" / "signatures")

    def test_load_config_rejects_missing_file(self):
        with self.assertRaises(core.ConfigError):
            core.load_config(PKG / "no-such-config.json")


class CoffeeCoreRecognitionTest(unittest.TestCase):
    def test_steps_detected_from_signature_templates(self):
        for step in CFG.steps:
            with self.subTest(step=step.name):
                frame = paste_template(blank_frame(), step.signature)
                observation = ANALYZER.analyze(frame)
                self.assertIsNotNone(observation.step)
                self.assertEqual(observation.step.name, step.name)
                self.assertGreaterEqual(
                    observation.step_scores[step.name], step.signature.min_good_matches)
                self.assertFalse(observation.is_end)

    def test_end_signature_detected_only_when_present(self):
        self.assertIsNotNone(CFG.end.signature)
        observation = ANALYZER.analyze(blank_frame())
        self.assertIsNone(observation.step)
        self.assertFalse(observation.is_end)
        frame = paste_template(blank_frame(), CFG.end.signature)
        observation = ANALYZER.analyze(frame)
        self.assertIsNone(observation.step)
        self.assertTrue(observation.is_end)
        self.assertGreaterEqual(observation.end_score, CFG.end.signature.min_good_matches)

    def test_entry_daily_peak_and_negative(self):
        daily = paste_template(blank_frame(), CFG.entry.title_signature)
        paste_template(daily, CFG.entry.start_button_signature)
        entry = ANALYZER.detect_entry(daily)
        self.assertTrue(entry.is_menu)
        self.assertEqual(entry.button_index, 0)
        self.assertEqual(entry.button_name, "entry.start_button")

        peak = paste_template(blank_frame(), CFG.entry.title_signature)
        paste_template(peak, CFG.entry.start_button_alternatives[0])
        entry = ANALYZER.detect_entry(peak)
        self.assertTrue(entry.is_menu)
        self.assertEqual(entry.button_index, 1)
        self.assertEqual(entry.button_name, "entry.start_button_alternatives[0]")

        title_only = paste_template(blank_frame(), CFG.entry.title_signature)
        entry = ANALYZER.detect_entry(title_only)
        self.assertTrue(entry.title_ok)
        self.assertFalse(entry.button_ok)
        self.assertFalse(entry.is_menu)
        self.assertEqual(entry.button_index, -1)

        button_only = paste_template(blank_frame(), CFG.entry.start_button_signature)
        entry = ANALYZER.detect_entry(button_only)
        self.assertFalse(entry.title_ok)
        self.assertTrue(entry.button_ok)
        self.assertFalse(entry.is_menu)

        entry = ANALYZER.detect_entry(blank_frame())
        self.assertFalse(entry.is_menu)
        self.assertFalse(entry.title_ok)
        self.assertFalse(entry.button_ok)

    def test_normalize_frame_resizes_16_9_and_rejects_other_aspects(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        normalized = core.normalize_frame(frame, CFG.baseline, CFG.aspect_tolerance)
        self.assertEqual(normalized.shape, (HEIGHT, WIDTH, 3))
        with self.assertRaises(core.BotError):
            core.normalize_frame(np.zeros((1024, 1280, 3), dtype=np.uint8),
                                 CFG.baseline, CFG.aspect_tolerance)
        with self.assertRaises(core.BotError):
            core.normalize_frame(None, CFG.baseline, CFG.aspect_tolerance)
        # 分析器要求已经是基准尺寸，未归一化的帧直接拒绝
        with self.assertRaises(core.BotError):
            ANALYZER.analyze(np.zeros((1080, 1920, 3), dtype=np.uint8))

    def test_marker_lit_and_marker_rect(self):
        candidate = CFG.steps[0].candidates[0]
        rect = ANALYZER.marker_rect(candidate)
        settings = CFG.marker_settings
        self.assertEqual(rect.x, candidate.rect.x + candidate.rect.w - settings.right_inset)
        self.assertEqual(rect.y, candidate.rect.y + settings.top_offset)
        self.assertEqual((rect.w, rect.h), (settings.width, settings.height))
        dark = np.zeros((rect.h, rect.w), dtype=np.uint8)
        bright = np.full((rect.h, rect.w), 255, dtype=np.uint8)
        self.assertFalse(ANALYZER.marker_lit(dark))
        self.assertTrue(ANALYZER.marker_lit(bright))

    def test_target_slot_matches_correct_candidate(self):
        analyzer = core.CoffeeAnalyzer(CFG)
        step1 = CFG.steps[0]
        frame = blank_frame()
        cards = {}
        for index, candidate in enumerate(step1.candidates):
            card = make_card(100 + index, candidate.rect.w, candidate.rect.h)
            cards[candidate.name] = card
            rect = candidate.rect
            frame[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w] = card
        slot = CFG.target_slots[0]
        # 目标槽位放「果香型」卡片的等比缩小版；其余槽位保持空白（无特征点）
        source = cards["果香型"][:180, :180]
        frame[slot.y:slot.y + slot.h, slot.x:slot.x + slot.w] = cv2.resize(
            source, (slot.w, slot.h), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        candidate_descriptors = tuple(
            analyzer.matcher.descriptors(candidate.rect.crop(gray), CFG.target_upscale)
            for candidate in step1.candidates)
        matches = analyzer._match_targets(gray, step1, candidate_descriptors)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].candidate.name, "果香型")
        self.assertEqual(matches[0].slot_index, 0)
        self.assertGreaterEqual(matches[0].good_matches, CFG.target_min_good_matches)
        self.assertGreaterEqual(matches[0].good_matches - matches[0].runner_up_matches,
                                CFG.target_min_margin)
        # 选中标记为暗 → 规则应判定该候选待点击
        observation = core.Observation(
            step=step1, step_scores={}, end_score=0, is_end=False,
            target_matches=matches, marker_states=(False,) * len(step1.candidates))
        pending = rules.unselected_matches(observation)
        self.assertEqual([match.candidate.name for match in pending], ["果香型"])
        lit = core.Observation(
            step=step1, step_scores={}, end_score=0, is_end=False,
            target_matches=matches, marker_states=(True,) + (False,) * (len(step1.candidates) - 1))
        self.assertEqual(rules.unselected_matches(lit), ())

    def test_recorded_order_row_reused_by_step2(self):
        analyzer = core.CoffeeAnalyzer(CFG)
        step2 = CFG.steps[1]
        frame = blank_frame()
        slot = CFG.target_slots[1]  # x=360，对应 step2 的第 1 个目标槽位
        milk_rect = next(candidate.rect for candidate in step2.candidates
                         if candidate.name == "牛奶")
        milk_card = make_card(500, milk_rect.w, milk_rect.h)
        frame[slot.y:slot.y + slot.h, slot.x:slot.x + slot.w] = milk_card[:slot.h, :slot.w]
        recorded = analyzer.record_order_row(frame, "step1", CFG.target_slots)
        self.assertEqual(recorded, 1)
        candidate_descriptors = tuple(
            analyzer.matcher.descriptors(
                make_card(500 + offset, candidate.rect.w, candidate.rect.h),
                CFG.target_upscale)
            for offset, candidate in enumerate(step2.candidates))
        # 只有「牛奶」的卡片图案与记录图标相同，其余候选换成不同 seed
        candidate_descriptors = (
            analyzer.matcher.descriptors(milk_card, CFG.target_upscale),
            *candidate_descriptors[1:],
        )
        matches = analyzer._match_recorded_targets(step2, candidate_descriptors)
        self.assertTrue(matches)
        self.assertEqual(matches[0].candidate.name, "牛奶")
        self.assertEqual(matches[0].slot_index, 0)
        analyzer.clear_recorded_order_row()
        self.assertEqual(analyzer._match_recorded_targets(step2, candidate_descriptors), ())

    def test_step3_fire_line_and_fill_detection(self):
        step3 = CFG.steps[2]
        control = step3.fire_control
        self.assertIsNotNone(control)
        frame = blank_frame()
        bar = control.bar
        frame[bar.y + 300:bar.y + 302, bar.x:bar.x + bar.w] = 255
        self.assertEqual(ANALYZER.detect_fire_target_y(frame, control), bar.y + 300)
        self.assertIsNone(ANALYZER.detect_fire_target_y(blank_frame(), control))

        fill_frame = blank_frame()
        fill_frame[bar.y + 500:bar.y + bar.h, bar.x:bar.x + bar.w] = 255
        bar_crop = bar.crop(fill_frame)
        self.assertEqual(ANALYZER.detect_fire_fill_top(bar_crop, control), bar.y + 500)
        self.assertIsNone(ANALYZER.detect_fire_fill_top(bar.crop(blank_frame()), control))

    def test_step4_arrow_color_block_and_signature(self):
        step4 = CFG.steps[3]
        control = step4.timing_control
        self.assertIsNotNone(control)
        arrow = core.imread_color(control.arrow_template_path)
        hsv = cv2.cvtColor(arrow, cv2.COLOR_BGR2HSV)
        mask = ((hsv[:, :, 2] > control.arrow_mask_value_min)
                & (hsv[:, :, 1] < control.arrow_mask_saturation_max))
        frame = blank_frame(40)  # 非零背景，避免全黑区域归一化相关 0/0
        ax, ay = control.arrow_roi.x + 20, control.arrow_roi.y + 100
        patch = frame[ay:ay + arrow.shape[0], ax:ax + arrow.shape[1]]
        patch[mask] = arrow[mask]
        frame[ay:ay + arrow.shape[0], ax:ax + arrow.shape[1]] = patch
        expected_arrow_y = ay + arrow.shape[0] // 2
        self.assertEqual(
            ANALYZER.detect_step4_arrow_y(control.arrow_roi.crop(frame), control),
            expected_arrow_y)
        # 高反差条纹/纯黑帧不应误判为箭头（带 mask 相关对均匀亮背景本身就不敏感）
        stripes = ((np.indices((HEIGHT, WIDTH)).sum(axis=0) % 2) * 255).astype(np.uint8)
        stripes = np.repeat(stripes[:, :, None], 3, axis=2)
        self.assertIsNone(
            ANALYZER.detect_step4_arrow_y(control.arrow_roi.crop(stripes), control))
        self.assertIsNone(
            ANALYZER.detect_step4_arrow_y(control.arrow_roi.crop(blank_frame()), control))

        bar = control.bar
        block_frame = blank_frame(40)
        block_frame[bar.y + 200:bar.y + 241, bar.x:bar.x + bar.w] = 255
        self.assertEqual(
            ANALYZER.detect_step4_color_block(bar.crop(block_frame), control),
            (bar.y + 200, bar.y + 240))
        self.assertIsNone(ANALYZER.detect_step4_color_block(bar.crop(blank_frame(40)), control))

        sig = step4.signature
        sig_frame = paste_template(blank_frame(40), sig)
        score = ANALYZER.step_signature_score(step4, sig.roi.crop(sig_frame))
        self.assertGreaterEqual(score, sig.min_good_matches)
        self.assertLess(
            ANALYZER.step_signature_score(step4, sig.roi.crop(blank_frame(40))),
            sig.min_good_matches)

    def test_relative_coordinate_helpers(self):
        self.assertEqual(CFG.relative_point((0, 0)), (0.0, 0.0))
        self.assertEqual(CFG.relative_point((2730, 1536)), (1.0, 1.0))
        rel_x, rel_y = CFG.relative_point(CFG.entry.click)
        self.assertAlmostEqual(rel_x, 2371 / 2730, places=9)
        self.assertAlmostEqual(rel_y, 1325 / 1536, places=9)
        self.assertEqual(CFG.relative_box(core.Rect(0, 0, 2730, 1536)), (0.0, 0.0, 1.0, 1.0))
        candidate = CFG.steps[0].candidates[0]
        box_rel = CFG.relative_box(candidate.rect)
        self.assertAlmostEqual(box_rel[0], candidate.rect.x / 2730, places=9)
        self.assertAlmostEqual(box_rel[1], candidate.rect.y / 1536, places=9)
        self.assertAlmostEqual(box_rel[2], candidate.rect.w / 2730, places=9)
        self.assertAlmostEqual(box_rel[3], candidate.rect.h / 1536, places=9)


class CoffeeRulesTest(unittest.TestCase):
    def test_config_gates_default_off_and_descriptions_cover_keys(self):
        config = rules.COFFEE_DEFAULT_CONFIG
        self.assertIs(config["Run Coffee Workshop"], False)
        self.assertIs(config["Claim Coffee Reward"], False)
        self.assertEqual(config["Coffee Claim Budget"], 0)
        self.assertIs(config["Coffee Leave At Settlement"], False)
        self.assertEqual(config["Coffee Mode"], "daily")
        self.assertEqual(config["Max Coffee Rounds"], 1)
        self.assertEqual(config["Coffee Claim Cost"], 0)
        self.assertEqual(set(config), set(rules.COFFEE_CONFIG_DESCRIPTION))
        for key, text in rules.COFFEE_CONFIG_DESCRIPTION.items():
            self.assertTrue(str(text).strip(), key)

    def test_mode_rounds_budget_cost_helpers(self):
        self.assertEqual(rules.normalize_mode("peak"), "peak")
        self.assertEqual(rules.normalize_mode("峰值营业"), "peak")
        self.assertEqual(rules.normalize_mode("daily"), "daily")
        self.assertEqual(rules.normalize_mode("unknown"), "daily")
        self.assertEqual(rules.normalize_mode(None), "daily")
        self.assertEqual(rules.mode_label("peak"), "峰值营业")
        self.assertEqual(rules.mode_label("daily"), "日常营业")
        self.assertEqual(rules.clamp_rounds(0), 1)
        self.assertEqual(rules.clamp_rounds(99), 15)
        self.assertEqual(rules.clamp_rounds("bad"), 1)
        self.assertEqual(rules.clamp_rounds(3), 3)
        self.assertEqual(rules.normalize_budget(-5), 0)
        self.assertEqual(rules.normalize_budget(99999), rules.MAX_CLAIM_BUDGET)
        self.assertEqual(rules.claim_cost("daily"), 20)
        self.assertEqual(rules.claim_cost("peak"), 10)
        self.assertEqual(rules.claim_cost("daily", 35), 35)
        self.assertEqual(rules.claim_cost("daily", 0), 20)

    def test_entry_matches_mode(self):
        def entry(index, menu=True):
            return core.EntryObservation(
                title_matches=100, button_matches=100, title_ok=menu, button_ok=menu,
                button_index=index, button_name="x")

        self.assertTrue(rules.entry_matches_mode(entry(0), "daily"))
        self.assertFalse(rules.entry_matches_mode(entry(0), "peak"))
        self.assertTrue(rules.entry_matches_mode(entry(1), "peak"))
        self.assertFalse(rules.entry_matches_mode(entry(1), "daily"))
        self.assertFalse(rules.entry_matches_mode(entry(-1), "daily"))
        self.assertFalse(rules.entry_matches_mode(entry(0, menu=False), "daily"))
        self.assertFalse(rules.entry_matches_mode(None, "daily"))

    def test_claim_allowed_and_balance_parse(self):
        self.assertEqual(rules.claim_allowed(0, 0, 20), (False, "budget_disabled"))
        self.assertEqual(rules.claim_allowed(20, 0, 20), (True, ""))
        self.assertEqual(rules.claim_allowed(20, 20, 20), (False, "budget_exceeded"))
        self.assertEqual(rules.claim_allowed(40, 20, 20, balance=19),
                         (False, "balance_insufficient"))
        self.assertEqual(rules.claim_allowed(40, 20, 20, balance=20), (True, ""))
        self.assertEqual(rules.parse_balance_points(["空闲行程 120/300"]), 120)
        self.assertIsNone(rules.parse_balance_points(["10/300", "20/300"]))
        self.assertIsNone(rules.parse_balance_points(["1/1", "20/200"]))
        self.assertIsNone(rules.parse_balance_points([]))
        self.assertEqual(rules.parse_balance_points(["10/300", "10/300"]), 10)

    def test_classify_settlement_pages(self):
        self.assertEqual(
            rules.classify_settlement(["营业完成", "经营评分", "完成订单数量", "点击空白处继续"]),
            "score")
        self.assertEqual(
            rules.classify_settlement(["营业完成", "领取奖励", "跳过并退出", "重新挑战"]),
            "claim")
        self.assertEqual(
            rules.classify_settlement(["营业完成", "退出", "重新挑战", "已获得"]),
            "receipt")
        self.assertEqual(
            rules.classify_settlement(["营业失败", "退出", "重新挑战", "已获得"]),
            "failed")
        # 字间带空格的 OCR 结果
        self.assertEqual(
            rules.classify_settlement(["营 业 完 成", "经 营 评 分", "完成订单数量"]),
            "score")
        # 证据不足/冲突/不完整 → unknown（不猜页面）
        self.assertEqual(rules.classify_settlement(["营业完成"]), "unknown")
        self.assertEqual(rules.classify_settlement(["领取奖励", "跳过并退出"]), "unknown")
        self.assertEqual(rules.classify_settlement(["营业完成", "领取奖励", "退出"]),
                         "unknown")
        self.assertEqual(rules.classify_settlement([]), "unknown")
        self.assertEqual(rules.classify_settlement(
            ["营业完成", "领取奖励", "跳过并退出", "退出", "重新挑战", "已获得"]), "unknown")

    def test_plan_settlement_action_matrix(self):
        plan = rules.plan_settlement_action
        self.assertEqual(plan("score", rounds_done=0, max_rounds=1, claim_enabled=False),
                         "score_continue")
        self.assertEqual(plan("claim", rounds_done=1, max_rounds=2, claim_enabled=False),
                         "replay")
        self.assertEqual(plan("claim", rounds_done=2, max_rounds=2, claim_enabled=False),
                         "skip_exit")
        self.assertEqual(plan("claim", rounds_done=2, max_rounds=2, claim_enabled=False,
                              leave_at_settlement=True), "stay")
        self.assertEqual(plan("claim", rounds_done=1, max_rounds=1, claim_enabled=True),
                         "claim")
        self.assertEqual(plan("receipt", rounds_done=1, max_rounds=2, claim_enabled=True),
                         "exit_restart")
        self.assertEqual(plan("receipt", rounds_done=2, max_rounds=2, claim_enabled=True),
                         "exit")
        self.assertEqual(plan("failed", rounds_done=1, max_rounds=2, claim_enabled=False),
                         "exit_restart")
        self.assertEqual(plan("failed", rounds_done=2, max_rounds=2, claim_enabled=False),
                         "exit")
        self.assertEqual(plan("unknown", rounds_done=0, max_rounds=1, claim_enabled=False),
                         "unknown")

    def test_find_interaction_prompt(self):
        frame_size = (2730, 1536)
        prompt = [
            box("F", 1260, 830, 30, 30),
            box("咖啡工坊", 1300, 828, 150, 32),
            box("其他文字", 100, 100, 80, 24),
        ]
        found = rules.find_interaction_prompt(prompt, "咖啡工坊", frame_size)
        self.assertIs(found, prompt[1])
        # OCR 把键帽与文案合并
        merged = [box("F咖啡工坊", 1300, 830, 180, 30)]
        self.assertIs(rules.find_interaction_prompt(merged, "咖啡工坊", frame_size), merged[0])
        # 只有文案没有 F 键帽 → None（不盲按 F）
        self.assertIsNone(rules.find_interaction_prompt(prompt[1:], "咖啡工坊", frame_size))
        # 位置太靠上/太靠左 → None
        high = [box("F", 1260, 100, 30, 30), box("咖啡工坊", 1300, 100, 150, 30)]
        self.assertIsNone(rules.find_interaction_prompt(high, "咖啡工坊", frame_size))
        left = [box("F", 100, 830, 30, 30), box("咖啡工坊", 140, 830, 150, 30)]
        self.assertIsNone(rules.find_interaction_prompt(left, "咖啡工坊", frame_size))
        self.assertIsNone(rules.find_interaction_prompt(prompt, "咖啡工坊", None))

    def test_skip_prompt_decision_strict(self):
        frame_size = (1920, 1080)
        question = box("确定要放弃本局奖励吗", 500, 420, 900, 40)
        confirm = box("确认", 930, 640, 120, 40)
        self.assertIs(rules.skip_prompt_decision([question, confirm], frame_size), confirm)
        # 含「消耗」等消费语义 → 不确认
        consume = box("是否消耗20点跳过奖励", 500, 420, 900, 40)
        self.assertIsNone(rules.skip_prompt_decision([consume, confirm], frame_size))
        # 两个确认按钮/确认按钮在问题上方 → 不确认
        self.assertIsNone(rules.skip_prompt_decision(
            [question, box("确定", 930, 640, 120, 40), box("确认", 1200, 640, 120, 40)],
            frame_size))
        above = box("确认", 930, 300, 120, 40)
        self.assertIsNone(rules.skip_prompt_decision([question, above], frame_size))
        # 两个问题框 → 歧义不确认
        self.assertIsNone(rules.skip_prompt_decision(
            [question, box("要跳过奖励吗", 500, 470, 800, 40), confirm], frame_size))

    def test_navigation_markers_and_texts(self):
        markers = rules.navigation_markers(["城中动向", "万能事务", "快 速 移 动"])
        self.assertTrue(markers["esc_city"])
        self.assertTrue(markers["city_affairs"])
        self.assertTrue(markers["map_travel"])
        self.assertFalse(markers["affairs_coffee"])
        self.assertFalse(markers["start"])
        self.assertEqual(markers["settlement"], "unknown")
        markers = rules.navigation_markers(["日常营业", "峰值营业", "开始制作", "理论与实践"])
        self.assertTrue(markers["daily_tab"] and markers["peak_tab"])
        self.assertTrue(markers["start"] and markers["lesson"])
        self.assertTrue(rules.texts_contain(["开始 制作"], "开始制作"))

    def test_parse_point(self):
        self.assertEqual(rules.parse_point("0.5,0.77"), (0.5, 0.77))
        self.assertEqual(rules.parse_point("0.2，0.3"), (0.2, 0.3))
        self.assertEqual(rules.parse_point("bad"), (0.5, 0.77))
        self.assertEqual(rules.parse_point("2,0.5"), (0.5, 0.77))
        self.assertEqual(rules.parse_point(""), (0.5, 0.77))

    def test_score_target_and_score_ocr_parsing(self):
        self.assertEqual(rules.normalize_score_target("15000"), "15000")
        self.assertEqual(rules.normalize_score_target(15000), "15000")
        self.assertEqual(rules.normalize_score_target("1.5万"), "15000")
        self.assertEqual(rules.normalize_score_target("25000"), "25000")
        self.assertEqual(rules.normalize_score_target("25000上限"), "25000")
        self.assertEqual(rules.normalize_score_target("max"), "max")
        self.assertEqual(rules.normalize_score_target("冲最高分"), "max")
        self.assertEqual(rules.normalize_score_target("unknown"), "max")
        self.assertEqual(rules.score_target_limit("15000"), 15000)
        self.assertEqual(rules.score_target_limit("25000"), 25000)
        self.assertIsNone(rules.score_target_limit("max"))
        self.assertTrue(rules.score_reached_target(15000, "15000"))
        self.assertFalse(rules.score_reached_target(14999, "15000"))
        self.assertTrue(rules.score_reached_target(26000, "25000"))
        self.assertFalse(rules.score_reached_target(99999, "max"))
        self.assertFalse(rules.score_reached_target(None, "15000"))

        self.assertEqual(rules.parse_business_score(["经营评分：18,500"]), 18500)
        self.assertEqual(rules.parse_business_score(["经 营 评 分", "25000分"]), 25000)
        self.assertIsNone(rules.parse_business_score(["经营评分 15000", "经营评分 18000"]))
        self.assertIsNone(rules.parse_business_score(["经营评分 120/300"]))
        score_boxes = [box("经营评分", 500, 300, 120, 36), box("21,300", 660, 300, 120, 36)]
        self.assertEqual(rules.parse_business_score(["经营评分", "21,300"], score_boxes), 21300)

        self.assertEqual(rules.parse_completed_orders(["完成订单数量：6"]), 6)
        self.assertEqual(rules.parse_completed_orders(["完成订单数量", "4杯"]), 4)
        self.assertIsNone(rules.parse_completed_orders(["完成订单数量 3", "完成订单数量 5"]))
        order_boxes = [box("完成订单数量", 500, 360, 160, 36), box("7", 700, 360, 40, 36)]
        self.assertEqual(rules.parse_completed_orders(["完成订单数量", "7"], order_boxes), 7)

    def test_claim_mode_three_states_and_legacy_compat(self):
        self.assertEqual(rules.normalize_claim_mode("skip"), "skip")
        self.assertEqual(rules.normalize_claim_mode("claim"), "claim")
        self.assertEqual(rules.normalize_claim_mode("领取奖励"), "claim")
        self.assertEqual(rules.normalize_claim_mode("stay"), "stay")
        self.assertEqual(rules.normalize_claim_mode("停在结算页"), "stay")
        self.assertEqual(rules.resolve_claim_mode("stay", False, False), "stay")
        self.assertEqual(rules.resolve_claim_mode("claim", False, False), "claim")
        self.assertEqual(rules.resolve_claim_mode("skip", True, False), "claim")
        self.assertEqual(rules.resolve_claim_mode("skip", False, True), "stay")
        self.assertEqual(rules.resolve_claim_mode(None, False, False), "skip")

        plan = rules.plan_settlement_action
        self.assertEqual(
            plan("claim", rounds_done=1, max_rounds=3, claim_enabled=False,
                 claim_mode="skip", target_reached=True),
            "skip_exit")
        self.assertEqual(
            plan("claim", rounds_done=1, max_rounds=3, claim_enabled=False,
                 claim_mode="stay", target_reached=True),
            "stay")
        self.assertEqual(
            plan("claim", rounds_done=1, max_rounds=3, claim_enabled=True,
                 claim_mode="claim", target_reached=True),
            "claim")
        self.assertEqual(
            plan("receipt", rounds_done=1, max_rounds=3, claim_enabled=True,
                 claim_mode="claim", target_reached=True),
            "exit")
        self.assertEqual(
            plan("failed", rounds_done=1, max_rounds=3, claim_enabled=False,
                 claim_mode="skip", target_reached=True),
            "exit")

    def test_milk_modes_velocity_and_latency_compensation(self):
        self.assertEqual(rules.normalize_milk_mode("precise"), "precise")
        self.assertEqual(rules.normalize_milk_mode("黄区连打"), "yellow_mash")
        self.assertEqual(rules.normalize_milk_mode("黄区连点+延迟补偿"), "yellow_tap_comp")
        self.assertEqual(rules.normalize_milk_mode("bad"), "precise")
        self.assertAlmostEqual(rules.clamp_milk_mash_interval(0.001), 0.03)
        self.assertAlmostEqual(rules.clamp_milk_mash_interval(5.0), 1.0)
        self.assertAlmostEqual(rules.clamp_milk_latency_seconds(50), 0.05)
        self.assertAlmostEqual(rules.clamp_milk_latency_seconds(999), 0.25)

        # 速度估计与极值截断
        vel = rules.estimate_arrow_velocity([(1.0, 500), (1.1, 460)])
        self.assertAlmostEqual(vel, -400.0, places=3)
        self.assertEqual(rules.estimate_arrow_velocity([(0.0, 100), (1.0, 500)]), 0.0)
        self.assertEqual(rules.estimate_arrow_velocity([(1.0, 500), (1.02, 0)]), -4000.0)
        self.assertAlmostEqual(rules.predict_arrow_y(400, -500, 0.04), 380.0, places=3)

        # 精准模式：armed=False 且箭头仍在色块内不重复按
        press, next_armed, _, reason = rules.decide_milk_press(
            mode="precise", arrow_y=230, target_range=(200, 260), margin=4,
            armed=False, pressed_target_center=230, target_change_pixels=15,
            now=10.5, last_press_time=10.0, min_interval=0.12)
        self.assertFalse(press)
        self.assertFalse(next_armed)
        self.assertEqual(reason, "precise")

        # 黄区连打：忽略 armed 锁，按 mash_interval 连按
        press, next_armed, _, reason = rules.decide_milk_press(
            mode="yellow_mash", arrow_y=230, target_range=(200, 260), margin=4,
            armed=False, pressed_target_center=230, target_change_pixels=15,
            now=10.1, last_press_time=10.0, min_interval=0.12, mash_interval=0.08)
        self.assertTrue(press)
        self.assertTrue(next_armed)
        self.assertEqual(reason, "yellow_mash")

        # 黄区连点 + 延迟补偿：当前 y=280 在区外，但速度向上预测 y=250 进入黄区 → 提前按
        press, _, pred_y, reason = rules.decide_milk_press(
            mode="yellow_tap_comp", arrow_y=280, target_range=(200, 260), margin=4,
            armed=True, pressed_target_center=None, target_change_pixels=15,
            now=10.2, last_press_time=10.0, min_interval=0.12, mash_interval=0.08,
            velocity=-600.0, latency_seconds=0.05)
        self.assertTrue(press)
        self.assertAlmostEqual(pred_y, 250.0, places=3)
        self.assertEqual(reason, "yellow_tap_comp_pred")

    def test_wrong_order_redo_and_cup_stats_helpers(self):
        step1 = CFG.steps[0]
        match = core.TargetMatch(
            slot_index=0, candidate_index=0, candidate=step1.candidates[0],
            good_matches=50, runner_up_matches=10)
        obs = core.Observation(
            step=step1, step_scores={"step1": 90}, end_score=0, is_end=False,
            target_matches=(match,),
            marker_states=(True, True, False, False, False, False))
        unexpected = rules.unexpected_lit_candidates(obs)
        self.assertEqual(len(unexpected), 1)
        self.assertEqual(unexpected[0][0], 1)
        self.assertEqual(unexpected[0][1].name, step1.candidates[1].name)
        # 空目标匹配不误报
        empty_obs = core.Observation(
            step=step1, step_scores={"step1": 90}, end_score=0, is_end=False,
            target_matches=(), marker_states=(True, False, False, False, False, False))
        self.assertEqual(rules.unexpected_lit_candidates(empty_obs), ())

        self.assertTrue(rules.has_wrong_order_signal(["订单错误", "请重做"]))
        self.assertFalse(rules.has_wrong_order_signal(["营业失败", "重做"]))
        redo_btn = box("重新制作", 900, 600, 140, 40)
        self.assertIs(rules.find_redo_button([box("订单错误", 700, 400), redo_btn]), redo_btn)
        self.assertIsNone(rules.find_redo_button([box("重做", 100, 100), box("重做", 300, 100)]))

        stats = rules.summarize_cup_stats(
            cups_attempted=5, cups_failed=2, cups_redone=1, orders_completed_ocr=None)
        self.assertEqual(stats, {
            "cups_attempted": 5, "cups_failed": 2, "cups_redone": 1, "cups_succeeded": 3})
        stats_ocr = rules.summarize_cup_stats(
            cups_attempted=5, cups_failed=1, cups_redone=2, orders_completed_ocr=4)
        self.assertEqual(stats_ocr["cups_succeeded"], 4)

    def test_overflow_threshold_and_fullwidth_balance_parse(self):
        self.assertEqual(rules.COFFEE_DEFAULT_CONFIG["Coffee Overflow Threshold"], 0)
        self.assertIn("Coffee Overflow Threshold", rules.COFFEE_CONFIG_DESCRIPTION)
        self.assertEqual(rules.parse_balance_points(["空闲行程 240／300"]), 240)
        self.assertEqual(rules.normalize_overflow_threshold(0), 0)
        self.assertEqual(rules.normalize_overflow_threshold(-10), 0)
        self.assertEqual(rules.normalize_overflow_threshold(999), 300)
        self.assertEqual(rules.normalize_overflow_threshold("240"), 240)
        self.assertEqual(rules.normalize_overflow_threshold(True), 0)
        self.assertEqual(rules.normalize_overflow_threshold("bad"), 0)

        self.assertEqual(rules.should_skip_by_overflow(100, 0), (False, ""))
        self.assertEqual(rules.should_skip_by_overflow(None, 0), (False, ""))
        self.assertEqual(rules.should_skip_by_overflow(None, 240), (False, "balance_unreadable"))
        self.assertEqual(rules.should_skip_by_overflow(200, 240), (True, "balance_within_threshold"))
        self.assertEqual(rules.should_skip_by_overflow(240, 240), (True, "balance_within_threshold"))
        self.assertEqual(rules.should_skip_by_overflow(241, 240), (False, ""))
        self.assertEqual(rules.should_skip_by_overflow(300, 240), (False, ""))


if __name__ == "__main__":
    unittest.main()
