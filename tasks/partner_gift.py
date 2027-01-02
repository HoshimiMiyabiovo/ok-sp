"""白银之城「同谋赠礼 / 每日送礼」子流程与任务壳（默认关闭；2026-12-30 单次赠送闭环已实机验证）。

流程（参考 ok-spa / Xicheng-Z/ok-sp / MaaSilverPalace：识别角色名、多时装头像、红心喜爱与金/紫品质条；
**2026-12-28 实机取证（1920x1080）**：ESC 菜单「同谋」→ 角色侧写页（馨西亚二世；右上默契等级 2
55/500；偏左「赠礼」按钮）→ 点「赠礼」弹「提示：…暂未被邀请来访，是否前往事务所门口向…赠送
礼物？取消/确认」→ 点「确认」→ 加载到事务所门口 → **按住 Alt 显示光标 + Pynput 慢点**
「对话」提示（OCR 框约 (1052,581,52,35)）→ 会话面板出现「赠送礼物」/「离开」→ 点「赠送礼物」
→ 赠送礼物页（左上标题「赠送礼物」、右上默契等级/55/500、右下「…今日可接受 3/3 (+0)」「今日可
赠送：12」、底部「请选择要赠送的礼物」、左下仅 2 个礼物格：紫色猫玩偶带红心×1、金色水晶球无红
心×1）。
**2026-12-30 实机（1920x1080，WGC）**：完整跑通单次赠送——侧写页「赠礼」按钮 OCR 可能读成
「恭赠礼」/漏读（实机点 (828,243)），确认框 → 事务所门口 → Alt+慢点「对话」→ 会话面板「赠送礼物」
→ 赠送礼物页 → 点第 1 格（详情「自律机械猫咪玩偶 / +200 / 1/1 / 清空选择 / 赠送」）→ 点「赠送」
**无二次确认**，约 3s 后回到赠礼页：猫玩偶消失、水晶球左移；今日可接受 3/3→2/3、今日可赠送
12→11、默契 111/500→311/500（+200），无「已获得」浮层。礼物格按实测比例 `LIVE_GIFT_SLOT_RATIOS`、红心在左上角；
已邀请来访分支、其他角色、满好感与非 1080p 未验证；未校准前不猜不点；严禁点击购买/商行/交易
行/古董币等付费入口，`启用同谋赠礼` / `Run Partner Gift` 默认 False，关闭时不发送任何输入**）：
1. 主世界 → ESC → 进入「同谋」页 → 「赠礼」→ 确认前往事务所门口 → Alt+点「对话」→「赠送礼物」；
2. 逐个处理配置的目标角色（或可见角色，上限 `单次最多处理角色数`）：
   - 结合多时装头像模板（`filter_available_portrait_specs` 过滤已导出模板）与 OCR 角色名交叉判定身份，
     冲突或无法确认身份时中止不误送（fail-closed）；
   - 进入角色喜好/赠礼页 → 检查满好感跳过、每日剩余次数（0 则跳过）、消费红线词拦截；
   - 扫描礼物格并检测红心喜爱（HSV）与品质条（金/紫/蓝/绿）→ 按策略选最优合法礼物（默认仅红心、保留金礼）；
   - 无可用礼物直接跳过（绝不跳转商行/购买）；
   - 点击礼物格 → 写 `ActionJournal`（`module_id=partner_gift`）→ 点「赠送/赠礼」→
     核验回执（次数减少 / 礼物数减少 / 好感提升 /「已获得」浮层）→ confirm；不明保留 pending 并失败；
3. ESC 退回确认主世界。

MRO 约定：混入 `OneDragonTask` 时所有辅助方法统一以 `_gift_` 开头，不定义 `run()`。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import partner_gift_rules as gift_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.privacy import scrub_text
from tasks.task_ui import apply_task_ui
from tasks.ui_config import (
    GIFT_POLICY_LABELS,
    GIFT_RARITY_LABELS,
    merged_task_config,
    partner_gift_config_to_runtime,
)

GIFT_GATE_KEY = "Run Partner Gift"
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
DEFAULT_RECEIPT_TIMEOUT = 8.0
DEFAULT_OVERLAY_TIMEOUT = 5.0

GIFT_ENTRY_TEXTS = ("同谋", "好感")
GIFT_TAB_TEXTS = ("赠礼", "送礼", "礼物", "喜好")
# 2026-12-30 实机：侧写页标题/默契等级可作为页面锚点；「赠礼」文字漏读时只在这些锚点命中后
# 才按校准点 (0.43125, 0.225) 兜底点击。
GIFT_PROFILE_MARKER_TEXTS = ("侧写", "默契等级")
GIFT_TAB_WAIT_SEC = 2.5
GIFT_PARTNER_PAGE_WAIT_SEC = 8.0
GIFT_PARTNER_PAGE_POLL_SEC = 0.4
GIFT_UNKNOWN_OCR_PREVIEW = 12
GIFT_GIVE_BUTTON_TEXTS = ("赠送", "赠礼", "送礼", "确认赠送")
GIFT_RECEIPT_TEXTS = ("好感提升", "亲密提升", "赠礼成功", "已获得")
GIFT_DISMISS_TEXT = "点击空白区域关闭"
# 2026-12-28 实机取证（1920x1080）：未邀请来访时的确认框 / 事务所门口提示 / 会话面板 / 赠礼页
GIFT_CONFIRM_BUTTON_TEXT = "确认"
GIFT_UNINVITED_DIALOG_MARKER = "暂未被邀请来访"
GIFT_TALK_PROMPT_TEXT = "对话"
GIFT_GIVE_ENTRY_TEXT = "赠送礼物"
GIFT_PAGE_MARKER_TEXTS = ("请选择要赠送的礼物", "今日可赠送", "今日可接受")
GIFT_CONFIRM_WAIT_SEC = 5.0
GIFT_SCENE_TALK_WAIT_SEC = 30.0
GIFT_PANEL_WAIT_SEC = 12.0
GIFT_PAGE_WAIT_SEC = 15.0

GIFT_UI_DEFAULT_CONFIG = {
    "启用同谋赠礼": False,
    "目标角色": "",
    "礼物筛选策略": GIFT_POLICY_LABELS[0],
    "品质偏好": GIFT_RARITY_LABELS[0],
    "每人每日赠送次数": 3,
    "跳过满好感角色": True,
    "单次最多处理角色数": 3,
}

GIFT_UI_CONFIG_DESCRIPTION = {
    "启用同谋赠礼": "是否自动向同谋赠送礼物；2026-12-30 实机只验证了馨西亚二世未邀请来访的单次赠礼，"
                   "其他角色/已邀请分支/非 1080p 未验证，默认关闭；严禁付费购买",
    "目标角色": "逗号分隔的目标角色名（如「灰姑娘,劳伦」），留空则按当前可见角色处理",
    "礼物筛选策略": "选择只赠送带红心喜爱的礼物，还是优先红心喜爱",
    "品质偏好": "选择礼物品质优先级；默认优先紫色并保留珍贵金色礼物",
    "每人每日赠送次数": "单个角色单日最多赠送份数（1–5 份）",
    "跳过满好感角色": "识别到角色好感已满级时自动跳过",
    "单次最多处理角色数": "单次运行最多处理的同谋角色数量上限（1–10 名）",
}

GIFT_UI_CONFIG_TYPE = {
    "礼物筛选策略": {
        "type": "drop_down",
        "options": list(GIFT_POLICY_LABELS),
    },
    "品质偏好": {
        "type": "drop_down",
        "options": list(GIFT_RARITY_LABELS),
    },
    "每人每日赠送次数": {"min": 1, "max": 5, "step": 1},
    "单次最多处理角色数": {"min": 1, "max": 10, "step": 1},
}


class PartnerGiftFlowMixin:
    """同谋赠礼子流程（识别角色与多时装头像 → 红心/品质筛选 → 赠礼核验 → 回主世界）。"""

    evidence = EvidenceLevel.LIVE_PARTIAL
    evidence_note = (
        "2026-12-30 实机（1920x1080）跑通同谋→侧写页→赠礼→事务所门口→Alt+慢点对话→会话面板→"
        "赠送礼物页→选第1格猫玩偶→赠送→回执（今日可接受 3/3→2/3、今日可赠送 12→11、默契 111/500→311/500、"
        "礼物格消失、无「已获得」浮层）；其他角色/已邀请来访分支/满好感/非1080p 未验证，默认关闭"
    )

    # ---------------- 配置读取 ----------------

    def _gift_target_partners(self):
        raw = str((getattr(self, "config", None) or {}).get("Gift Target Partners") or "").strip()
        if not raw:
            return ()
        items = []
        for part in re.split(r"[,，、;；]", raw):
            norm = gift_rules.normalize_partner_name(part)
            if norm:
                items.append(norm)
        return tuple(items)

    def _gift_policy(self):
        raw = str((getattr(self, "config", None) or {}).get("Gift Policy") or "favorite_only").strip()
        return raw if raw in ("favorite_only", "favorite_first") else "favorite_only"

    def _gift_rarity_mode(self):
        raw = str((getattr(self, "config", None) or {}).get("Gift Rarity Mode") or "purple_keep_gold").strip()
        return raw if raw in ("purple_keep_gold", "gold_first", "purple_with_gold") else "purple_keep_gold"

    def _gift_max_per_partner(self):
        return max(1, min(5, self._cfg_int("Gift Max Per Partner", 3)))

    def _gift_skip_max_affinity(self):
        return self._cfg_bool("Gift Skip Max Affinity", True)

    def _gift_max_partners(self):
        return max(1, min(10, self._cfg_int("Gift Max Partners", 3)))

    def _gift_receipt_timeout(self):
        return max(1.0, self._cfg_float("Gift Receipt Timeout", DEFAULT_RECEIPT_TIMEOUT))

    def _gift_feature_exists(self, feature_name):
        checker = getattr(self, "feature_exists", None)
        if callable(checker):
            return bool(checker(feature_name))
        feature_set = getattr(getattr(self, "executor", None), "feature_set", None)
        if feature_set is not None and hasattr(feature_set, "feature_dict"):
            return feature_name in feature_set.feature_dict
        return False

    # ---------------- 角色识别 ----------------

    def _gift_match_portrait(self):
        specs = gift_rules.filter_available_portrait_specs(
            gift_rules.PARTNER_PORTRAIT_SPECS,
            self._gift_feature_exists,
        )
        best = None
        threshold = self._cfg_float("Gift Portrait Threshold", 0.72)
        for spec in specs:
            try:
                hit = self.find_one(spec.feature_name, threshold=threshold)
            except Exception:
                continue
            if hit is None:
                continue
            score = float(getattr(hit, "confidence", 0.0) or 0.0)
            if best is None or score > best[2]:
                best = (spec.partner_name, spec.costume_id, score)
        return best

    def _gift_identify_current_partner(self, ocr_boxes):
        portrait = self._gift_match_portrait()
        texts = [str(getattr(b, "name", "") or "").strip() for b in (ocr_boxes or ())]
        return gift_rules.resolve_partner_identity(portrait, texts)

    # ---------------- 入口与退出 ----------------

    def _gift_open_esc_menu(self):
        self._ensure_foreground()
        self.log_info("同谋赠礼：按 ESC 打开菜单")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        for attempt in range(MAX_ESC_RETRIES):
            deadline = time.time() + max(1, self._ui_timeout())
            while True:
                self._foreground_frame()
                if all(self._find_boxes(text) for text in ESC_MENU_MARKER_TEXTS):
                    return
                if time.time() >= deadline:
                    break
                self._safe_sleep(1)
            if attempt + 1 < MAX_ESC_RETRIES:
                self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        self._fail_with_evidence("同谋赠礼：按 ESC 后未识别到 ESC 菜单", "gift_esc_menu_failed")

    def _gift_ocr_preview(self, ocr_boxes):
        items = []
        for box in (ocr_boxes or ()):
            text = scrub_text(str(getattr(box, "name", "") or "").strip())
            if text:
                items.append(text)
            if len(items) >= GIFT_UNKNOWN_OCR_PREVIEW:
                break
        return " | ".join(items) if items else "<空>"

    def _gift_wait_partner_page_ready(self, timeout=GIFT_PARTNER_PAGE_WAIT_SEC):
        """等待 ESC「同谋」跳转后的侧写页/角色列表加载完成，避免首帧淡入时误判 unknown。"""
        warn = getattr(self, "log_warning", None) or self.log_info
        targets = self._gift_target_partners()
        deadline = time.time() + max(0.5, float(timeout))
        last_boxes = []
        while True:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or [])
            last_boxes = boxes
            texts = [gift_rules.normalize_text(getattr(b, "name", "")) for b in boxes]
            has_marker = any(
                marker in text
                for text in texts
                for marker in (*GIFT_PROFILE_MARKER_TEXTS, *GIFT_TAB_TEXTS)
            )
            has_target = bool(targets) and any(
                gift_rules.normalize_text(name) in text
                for name in targets
                for text in texts
            )
            if has_marker or has_target:
                return True
            partner_name, source, _ = self._gift_identify_current_partner(boxes)
            if partner_name and source in ("both", "portrait", "ocr", "conflict"):
                return True
            if time.time() >= deadline:
                warn(
                    f"同谋赠礼：点击「同谋」后 {float(timeout):.1f}s 内未确认页面加载完成"
                    f"（OCR 摘要：{self._gift_ocr_preview(last_boxes)}）"
                )
                return False
            self._safe_sleep(GIFT_PARTNER_PAGE_POLL_SEC)

    def _gift_open_partner_page(self):
        self._gift_open_esc_menu()
        entry_box = None
        for entry in GIFT_ENTRY_TEXTS:
            hits = self._find_boxes_containing(entry)
            if hits:
                entry_box = hits[0]
                break
        if entry_box is None:
            self._fail_with_evidence(
                f"同谋赠礼：ESC 菜单中未识别到入口（{'/'.join(GIFT_ENTRY_TEXTS)}）",
                "gift_entry_missing",
            )
        self.log_info(f"同谋赠礼：点击入口「{getattr(entry_box, 'name', '')}」")
        self._ensure_foreground()
        self.click(entry_box, after_sleep=ESC_SETTLE_SEC)
        self._gift_wait_partner_page_ready()

    def _gift_leave_to_main_world(self):
        if not self._main_world_features():
            return
        if self._wait_main_world(1):
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"同谋赠礼：按 ESC 返回主世界（{attempt}/{MAX_EXIT_ESCAPES}）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(max(1, self._ui_timeout())):
                return
        self._fail_with_evidence("同谋赠礼：结束后未能确认回到主世界", "gift_return_world_failed")

    # ---------------- 礼物扫描与赠礼核验 ----------------

    def _gift_wait_any_textbox(self, texts, timeout):
        """轮询等待任一包含匹配的 OCR 框出现（找不到返回 None，由调用方失败取证）。"""
        deadline = time.time() + max(1.0, timeout)
        while True:
            self._foreground_frame()
            for text in texts:
                try:
                    hits = self._find_boxes_containing(text)
                except Exception:
                    hits = []
                if hits:
                    return hits[0]
            if time.time() >= deadline:
                return None
            self._safe_sleep(0.5)

    def _gift_tab_fallback_box(self):
        """侧写页「赠礼」按钮兜底框：比例来自 2026-12-30 实机 (828,243)@1920x1080。"""
        x, y = gift_rules.LIVE_GIFT_TAB_POINT
        raw = str((getattr(self, "config", None) or {}).get("Gift Tab Point") or "").strip()
        if raw:
            try:
                parts = [p.strip() for p in raw.replace("，", ",").split(",")]
                if len(parts) == 2:
                    x, y = float(parts[0]), float(parts[1])
            except (TypeError, ValueError):
                pass
        half_w, half_h = 0.024, 0.016
        return self.box_of_screen(
            x - half_w, y - half_h, width=half_w * 2, height=half_h * 2,
            name="gift_tab_fallback",
        )

    def _gift_wait_tab_box(self):
        """找侧写页「赠礼」按钮：精确/包含匹配轮询；只识别到页面锚点时按实机点兜底。"""
        tab_box = None
        profile_marker = False
        deadline = time.time() + GIFT_TAB_WAIT_SEC
        while True:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or [])
            texts = [gift_rules.normalize_text(getattr(b, "name", "")) for b in boxes]
            profile_marker = any(
                marker in text for text in texts for marker in GIFT_PROFILE_MARKER_TEXTS
            )
            for tab in GIFT_TAB_TEXTS:
                try:
                    hits = self._find_boxes(tab)
                except Exception:
                    hits = []
                if hits:
                    tab_box = hits[0]
                    break
            if tab_box is None:
                # 实机 OCR 常把「赠礼」读成「恭赠礼」或漏读，按包含匹配再看一遍
                for box, text in zip(boxes, texts):
                    if any(gift_rules.normalize_text(tab) in text for tab in GIFT_TAB_TEXTS):
                        tab_box = box
                        break
            if tab_box is not None or profile_marker or time.time() >= deadline:
                break
            self._safe_sleep(0.4)
        if tab_box is None and profile_marker:
            self.log_info("同谋赠礼：未识别到「赠礼」文字，按侧写页校准点点击")
            tab_box = self._gift_tab_fallback_box()
        return tab_box

    def _gift_open_tab(self):
        """从同谋侧写页走到「赠送礼物」页并确认到达（2026-12-28/30 实机路径）。

        路径：点「赠礼」→ 未邀请确认框「确认」→ 等加载到事务所门口 → 按住 Alt 点「对话」
        提示 → 会话面板点「赠送礼物」→ 等「请选择要赠送的礼物/今日可赠送/今日可接受」。
        「赠礼」按钮 OCR 不稳时只在识别到侧写页锚点（侧写/默契等级）后按实机点兜底；
        任何一步没出现预期文案都 fail-closed 返回 False（不猜路径、不盲点）。
        """
        tab_box = self._gift_wait_tab_box()
        if tab_box is None:
            self.log_info("同谋赠礼：当前页未识别到「赠礼」入口，跳过")
            return False
        self._ensure_foreground()
        self.click(tab_box, after_sleep=1.5)

        confirm = self._wait_text_box(GIFT_CONFIRM_BUTTON_TEXT, timeout=GIFT_CONFIRM_WAIT_SEC)
        self._foreground_frame()
        dialog_texts = [
            gift_rules.normalize_text(str(getattr(b, "name", "") or ""))
            for b in (self.ocr(log=False) or [])
        ]
        if confirm is None or not any(GIFT_UNINVITED_DIALOG_MARKER in t for t in dialog_texts):
            # 已邀请来访 / 直接进入事务所内时没有这个确认框，该分支未实机验证，不猜
            self.log_info("同谋赠礼：点「赠礼」后未出现未邀请确认框（可能已邀请或页面不同），跳过")
            return False
        self.log_info("同谋赠礼：确认前往事务所门口赠送礼物")
        self._ensure_foreground()
        self.click(confirm, after_sleep=2.0)

        talk_box = self._wait_text_box(GIFT_TALK_PROMPT_TEXT, timeout=GIFT_SCENE_TALK_WAIT_SEC)
        if talk_box is None:
            self._fail_with_evidence(
                "同谋赠礼：确认前往后未识别到事务所门口的「对话」提示",
                "gift_talk_prompt_missing",
            )
        self.log_info("同谋赠礼：按住 Alt 显示光标点击事务所门口「对话」提示")
        self.cursor_click_box(talk_box)

        entry_box = self._wait_text_box(GIFT_GIVE_ENTRY_TEXT, timeout=GIFT_PANEL_WAIT_SEC)
        if entry_box is None:
            self._fail_with_evidence(
                "同谋赠礼：点击「对话」后未识别到会话面板「赠送礼物」",
                "gift_give_entry_missing",
            )
        self.log_info("同谋赠礼：点击会话面板「赠送礼物」")
        self.cursor_click_box(entry_box)

        if self._gift_wait_any_textbox(GIFT_PAGE_MARKER_TEXTS, timeout=GIFT_PAGE_WAIT_SEC) is None:
            self._fail_with_evidence(
                "同谋赠礼：点击「赠送礼物」后未确认进入赠送礼物页",
                "gift_page_failed",
            )
        self._safe_sleep(0.5)
        self.log_info("同谋赠礼：已进入赠送礼物页")
        return True

    def _gift_resolve_slot_boxes(self, specs):
        """把 `Gift Slot Boxes` 解析成 Box：Box 对象、dict、4 元组或归一化字符串 `x,y,w,h`。"""
        boxes = []
        for idx, spec in enumerate(specs or ()):
            try:
                if hasattr(spec, "width") and hasattr(spec, "x"):
                    boxes.append(spec)
                    continue
                if isinstance(spec, dict):
                    x, y = float(spec.get("x")), float(spec.get("y"))
                    w, h = float(spec.get("width")), float(spec.get("height"))
                elif isinstance(spec, str):
                    parts = [p.strip() for p in spec.replace("，", ",").split(",")]
                    if len(parts) != 4:
                        continue
                    x, y, w, h = (float(p) for p in parts)
                elif isinstance(spec, (tuple, list)) and len(spec) == 4:
                    x, y, w, h = (float(p) for p in spec)
                else:
                    continue
            except (TypeError, ValueError):
                continue
            if not (0.0 <= x < 1.0 and 0.0 <= y < 1.0 and 0.0 < w <= 1.0 and 0.0 < h <= 1.0):
                continue
            boxes.append(self.box_of_screen(
                x, y, width=w, height=h, name=f"gift_slot_{idx + 1}",
            ))
        return boxes

    def _gift_scan_candidates(self, frame, ocr_boxes):
        """从当前礼物页提取候选格子（支持配置网格框或基于 OCR 数量框构造）。"""
        grid_boxes = self._gift_resolve_slot_boxes(
            (getattr(self, "config", None) or {}).get("Gift Slot Boxes") or ()
        )
        candidates = []
        if grid_boxes:
            for idx, box in enumerate(grid_boxes):
                is_fav, red_ratio = gift_rules.detect_red_heart(frame, box)
                rarity, _ = gift_rules.detect_gift_rarity(frame, box)
                name = str(getattr(box, "name", f"gift_{idx}") or f"gift_{idx}")
                forbidden = bool(gift_rules.find_forbidden_purchase_texts([name]))
                candidates.append(gift_rules.GiftCandidate(
                    index=idx,
                    box=box,
                    name=name,
                    is_favorite=is_fav,
                    red_ratio=red_ratio,
                    rarity=rarity,
                    count=None,
                    forbidden=forbidden,
                ))
            return candidates

        # 无显式格子配置时，按带数量的 OCR 框及相邻文字构造礼物候选
        idx = 0
        for box in (ocr_boxes or ()):
            raw = str(getattr(box, "name", "") or "").strip()
            count = gift_rules.parse_gift_count(raw)
            if count is None:
                continue
            is_fav, red_ratio = gift_rules.detect_red_heart(frame, box)
            rarity, _ = gift_rules.detect_gift_rarity(frame, box)
            forbidden = bool(gift_rules.find_forbidden_purchase_texts([raw]))
            candidates.append(gift_rules.GiftCandidate(
                index=idx,
                box=box,
                name=raw,
                is_favorite=is_fav,
                red_ratio=red_ratio,
                rarity=rarity,
                count=count,
                forbidden=forbidden,
            ))
            idx += 1
        return candidates

    def _gift_find_give_button(self, ocr_boxes):
        for label in GIFT_GIVE_BUTTON_TEXTS:
            target = gift_rules.normalize_text(label)
            hits = [b for b in (ocr_boxes or ()) if gift_rules.normalize_text(getattr(b, "name", "")) == target]
            if hits:
                return max(hits, key=lambda b: float(b.y) + float(b.height))
        return None

    def _gift_close_reward_overlay(self):
        self._ensure_foreground()
        hints = self._find_boxes_containing(GIFT_DISMISS_TEXT)
        if hints:
            self.click(hints[0], after_sleep=ESC_SETTLE_SEC)
        else:
            blank = self.box_of_screen(0.48, 0.76, width=0.04, height=0.04, name="gift_reward_blank")
            self.click(blank, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + DEFAULT_OVERLAY_TIMEOUT
        while True:
            self._foreground_frame()
            if not self._find_boxes_containing("已获得"):
                return
            if time.time() >= deadline:
                self._fail_with_evidence("同谋赠礼：回礼浮层未能关闭", "gift_reward_overlay_stuck")
            self._safe_sleep(0.4)

    def _gift_wait_receipt(self, before_quota, before_count, target_box=None):
        timeout = self._gift_receipt_timeout()
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or [])
            texts = [str(getattr(b, "name", "") or "").strip() for b in boxes]
            has_overlay = any("已获得" in gift_rules.normalize_text(t) for t in texts)
            if has_overlay:
                return "reward", "识别到「已获得」回礼浮层"
            if any(kw in gift_rules.normalize_text(t) for kw in GIFT_RECEIPT_TEXTS for t in texts):
                return "notice", "识别到好感提升/赠礼成功提示"
            after_quota = gift_rules.parse_daily_gift_quota(texts)
            if before_quota is not None and after_quota is not None and after_quota[0] < before_quota[0]:
                return "quota", f"每日剩余赠礼次数减少（{before_quota[0]}→{after_quota[0]}）"
            if before_count is not None and target_box is not None:
                after_count = gift_rules.parse_gift_count_near(boxes, target_box)
                if after_count is not None and after_count < before_count:
                    return "count", f"礼物持有数量减少（{before_count}→{after_count}）"
            if time.time() >= deadline:
                return "", ""
            self._safe_sleep(0.4)

    def _gift_process_current_partner(self, partner_name, *, expected_target=None):
        self._foreground_frame()
        boxes = list(self.ocr(log=False) or [])
        texts = [str(getattr(b, "name", "") or "").strip() for b in boxes]

        if expected_target:
            resolved, source, reason = self._gift_identify_current_partner(boxes)
            if source == "conflict":
                self._fail_with_evidence(f"同谋赠礼：角色身份冲突——{reason}，拒绝误送", "gift_identity_conflict")
            if not resolved:
                self._fail_with_evidence(
                    f"同谋赠礼：无法确认当前角色身份（{reason}），拒绝误送",
                    "gift_identity_unknown",
                )
            if resolved != expected_target:
                self._fail_with_evidence(
                    f"同谋赠礼：目标角色「{expected_target}」与当前识别「{resolved}」不符，拒绝误送",
                    "gift_partner_mismatch",
                )

        if self._gift_skip_max_affinity() and gift_rules.is_affinity_maxed(texts):
            self.log_info(f"同谋赠礼：{partner_name} 好感度已满级，跳过")
            return 0, "满好感跳过"

        quota = gift_rules.parse_daily_gift_quota(texts)
        if quota is not None and quota[0] <= 0:
            self.log_info(f"同谋赠礼：{partner_name} 今日赠礼次数已满（0/{quota[1]}），跳过")
            return 0, "今日已满"

        give_limit = self._gift_max_per_partner()
        if quota is not None:
            give_limit = min(give_limit, quota[0])

        policy = self._gift_policy()
        rarity_mode = self._gift_rarity_mode()
        given = 0

        for idx in range(give_limit):
            self._foreground_frame()
            frame = getattr(self, "frame", None)
            boxes = list(self.ocr(log=False) or [])
            texts = [str(getattr(b, "name", "") or "").strip() for b in boxes]
            forbidden_hits = gift_rules.find_forbidden_purchase_texts(texts)
            candidates = self._gift_scan_candidates(frame, boxes)
            chosen, reason = gift_rules.select_best_gift(
                candidates, policy=policy, rarity_mode=rarity_mode,
            )
            if chosen is None:
                if forbidden_hits:
                    self.log_info(
                        f"同谋赠礼：检测到消费入口词「{'/'.join(forbidden_hits)}」且无可用礼物，安全跳过"
                    )
                else:
                    self.log_info(f"同谋赠礼：{partner_name} 无符合条件的礼物（{reason}），跳过")
                break

            self.log_info(f"同谋赠礼：{partner_name} 第 {idx + 1}/{give_limit} 份——{reason}")
            self._ensure_foreground()
            self.click(chosen.box, after_sleep=0.6)

            self._foreground_frame()
            confirm_boxes = list(self.ocr(log=False) or [])
            give_btn = self._gift_find_give_button(confirm_boxes)
            if give_btn is None:
                self._fail_with_evidence(
                    f"同谋赠礼：选中礼物后未识别到「{'/'.join(GIFT_GIVE_BUTTON_TEXTS)}」按钮",
                    "gift_give_button_missing",
                )
            btn_text = str(getattr(give_btn, "name", "") or "")
            if gift_rules.find_forbidden_purchase_texts([btn_text]):
                self._fail_with_evidence(
                    f"同谋赠礼：按钮文案含消费红线词「{btn_text}」，拒绝点击",
                    "gift_forbidden_button",
                )

            self._assert_claim_journal_clear()
            self._ensure_foreground()
            token = self._begin_claim(
                module_id="partner_gift",
                action_id=f"give_gift_{idx + 1}",
                expected_page=partner_name,
                target_key=f"{partner_name}:{chosen.name or chosen.index}:{chosen.rarity}",
                expected_effect="点击赠送后剩余次数减少/礼物数量减少或出现回礼浮层",
            )
            try:
                self.click(give_btn, after_sleep=ESC_SETTLE_SEC)
            except Exception:
                self._mark_claim_uncertain(token, "点击赠送按钮过程中抛出异常，结果未知")
                raise

            cur_quota = gift_rules.parse_daily_gift_quota(texts)
            receipt_kind, receipt_detail = self._gift_wait_receipt(
                cur_quota, chosen.count, chosen.box,
            )
            if not receipt_kind:
                self._mark_claim_uncertain(token, "点击赠送后未确认回执")
                self._fail_with_evidence(
                    f"同谋赠礼：{partner_name} 点击赠送后回执超时，保留待核验记录且不重复点击",
                    "gift_receipt_unverified",
                )
            self._confirm_claim(token, f"同谋赠礼回执：{receipt_kind}（{receipt_detail}）")
            if receipt_kind == "reward":
                self._gift_close_reward_overlay()
            given += 1

        return given, f"已送 {given} 份" if given else "未送出"

    # ---------------- 公开入口 ----------------

    def _run_partner_gift(self):
        """执行同谋赠礼；开关关闭时不发任何输入。"""
        if not self._cfg_bool(GIFT_GATE_KEY, False):
            self.log_info(f"{GIFT_GATE_KEY}=False：跳过同谋赠礼")
            return "未启用"
        self._assert_claim_journal_clear()
        self._gift_open_partner_page()
        targets = self._gift_target_partners()
        max_partners = self._gift_max_partners()
        total_given = 0
        notes = []

        if targets:
            for name in targets[:max_partners]:
                self._foreground_frame()
                hits = self._find_boxes_containing(name)
                if not hits:
                    self.log_info(f"同谋赠礼：未识别到目标角色「{name}」，跳过")
                    notes.append(f"{name}(未找到)")
                    continue
                self._ensure_foreground()
                self.click(hits[0], after_sleep=1.0)
                if not self._gift_open_tab():
                    notes.append(f"{name}(未进入赠礼页)")
                    continue
                sent, note = self._gift_process_current_partner(name, expected_target=name)
                total_given += sent
                notes.append(f"{name}({note})")
        else:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or [])
            partner_name, source, reason = self._gift_identify_current_partner(boxes)
            if source == "conflict":
                self._fail_with_evidence(f"同谋赠礼：角色身份冲突——{reason}", "gift_identity_conflict")
            if not partner_name:
                warn = getattr(self, "log_warning", None) or self.log_info
                warn(
                    f"同谋赠礼：{reason}，跳过"
                    f"（OCR 摘要：{self._gift_ocr_preview(boxes)}）"
                )
                self.screenshot("gift_identity_unknown")
                self._gift_leave_to_main_world()
                return "未识别到角色，跳过"
            if not self._gift_open_tab():
                self._gift_leave_to_main_world()
                return "未进入赠礼页，跳过"
            sent, note = self._gift_process_current_partner(partner_name)
            total_given += sent
            notes.append(f"{partner_name}({note})")

        self._gift_leave_to_main_world()
        summary = f"共送出 {total_given} 份"
        if notes:
            summary += f"（{'、'.join(notes)}）"
        return summary


class PartnerGiftTask(PartnerGiftFlowMixin, GameTaskBase):
    """同谋赠礼独立调试壳（任务页隐藏；默认关闭）。"""

    evidence = EvidenceLevel.LIVE_PARTIAL
    evidence_note = PartnerGiftFlowMixin.evidence_note

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="同谋赠礼",
            description="同谋喜爱与品质筛选赠礼",
            icon="heart",
            group="日常",
        )
        self.default_config.update(dict(GIFT_UI_DEFAULT_CONFIG))
        self.config_description.update(dict(GIFT_UI_CONFIG_DESCRIPTION))
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({k: dict(v) for k, v in GIFT_UI_CONFIG_TYPE.items()})
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        with merged_task_config(self, partner_gift_config_to_runtime(self.config)):
            if not self._cfg_bool(GIFT_GATE_KEY, False):
                self.log_info(f"{GIFT_GATE_KEY}=False：跳过同谋赠礼")
                return
            self._assert_claim_journal_clear()
            self._attach_game()
            self._ensure_main_world("同谋赠礼", "gift_not_main_world")
            result = self._run_partner_gift()
            self.log_info(f"同谋赠礼完成：{result}")
