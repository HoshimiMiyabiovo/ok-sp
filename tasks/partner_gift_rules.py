"""同谋赠礼 / 每日送礼纯逻辑与视觉判定：角色名归一、多时装头像、红心喜爱、品质条与消费红线。

本模块仅依赖标准库、numpy 与 cv2，不依赖 ok-script 运行时，供 `tasks/partner_gift.py`
与离线单测共用。

证据状态：2026-12-30 提权实机（1920x1080，WGC）跑通了同谋入口→侧写页→赠礼→确认→事务所门口
→Alt+慢点「对话」→会话面板「赠送礼物」→赠送礼物页→选礼→「赠送」→回执的单次赠送闭环
（今日可接受 3/3→2/3、今日可赠送 12→11、默契 111/500→311/500、红心礼物格消失）。
实机红心在礼物格**左上角**、品质条仍在礼物格底部（旧默认取右上角 ROI 会漏检红心）；
礼物格按 1080p 实测比例固定在 `LIVE_GIFT_SLOT_RATIOS`。多时装头像、已邀请来访分支、
满好感与非 1080p 仍未实机验证，任务保持默认关闭。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable, Optional

import cv2
import numpy as np

# 规范角色名 -> 常见 OCR 别称/简称/异体字映射
PARTNER_ALIASES: dict[str, tuple[str, ...]] = {
    "侦探": ("侦探", "女侦探", "男侦探"),
    "劳伦": ("劳伦", "警长"),
    "阿芙": ("阿芙", "49号女仆"),
    "考狄莱": ("考狄莱", "考迪莱", "考狄来"),
    "馨西亚二世": ("馨西亚二世", "馨西亚", "辛西亚二世", "辛西亚"),
    "法索": ("法索", "法索医生"),
    "灰姑娘": ("灰姑娘", "厄什栗"),
    "库拉蒂": ("库拉蒂",),
}


@dataclass(frozen=True)
class PortraitSpec:
    """角色多时装头像模板条目。"""

    partner_name: str
    costume_id: str
    feature_name: str


# 复用本仓已导出的 8 个角色头像模板，并预留多时装扩展槽位（缺失时由 filter_available_portrait_specs 过滤）
PARTNER_PORTRAIT_SPECS: tuple[PortraitSpec, ...] = (
    PortraitSpec("侦探", "default", "char_detective"),
    PortraitSpec("侦探", "skin_1", "partner_detective_skin_1"),
    PortraitSpec("劳伦", "default", "char_lorin"),
    PortraitSpec("劳伦", "skin_1", "partner_lorin_skin_1"),
    PortraitSpec("阿芙", "default", "char_afu"),
    PortraitSpec("阿芙", "skin_1", "partner_afu_skin_1"),
    PortraitSpec("考狄莱", "default", "char_cordelia"),
    PortraitSpec("考狄莱", "skin_1", "partner_cordelia_skin_1"),
    PortraitSpec("馨西亚二世", "default", "char_cynthia_ii"),
    PortraitSpec("馨西亚二世", "skin_1", "partner_cynthia_ii_skin_1"),
    PortraitSpec("法索", "default", "char_firtho"),
    PortraitSpec("法索", "skin_1", "partner_firtho_skin_1"),
    PortraitSpec("灰姑娘", "default", "char_cinderella"),
    PortraitSpec("灰姑娘", "skin_1", "partner_cinderella_skin_1"),
    PortraitSpec("库拉蒂", "default", "char_gratia"),
    PortraitSpec("库拉蒂", "skin_1", "partner_gratia_skin_1"),
)

# 2026-12-30 提权实机（1920x1080）赠送礼物页左下两格礼物：
# 格 1 (72,851,79,83)、格 2 (166,852,79,80)；送出后剩余礼物左移填到第 1 格。
# 比例顺序为 (x, y, width, height)，供 `Gift Slot Boxes` 默认值按实测比例换算。
LIVE_GIFT_SLOT_RATIOS: tuple[tuple[float, float, float, float], ...] = (
    (0.0375, 0.78796, 0.04115, 0.07685),
    (0.08646, 0.78889, 0.04115, 0.07407),
)
# 侧写页「赠礼」按钮（OCR 框 (782,226)-(874,260)）中心比例；实机 OCR 常把「赠礼」读成
# 「恭赠礼」或漏读，任务侧仅在识别到侧写页锚点（侧写/默契等级）时按此点兜底点击。
LIVE_GIFT_TAB_POINT: tuple[float, float] = (0.43125, 0.225)
# 2026-12-30 实机：红心在礼物图标左上角（旧默认取右上 55%-100% 区域会恒 False）；
# 左上 45%x45% 在实机帧上 slot1 红心占比 0.244、slot2 0.0。
GIFT_HEART_ROI: tuple[float, float, float, float] = (0.0, 0.0, 0.45, 0.45)

# 消费红线禁词：命中时绝对禁止点击
FORBIDDEN_PURCHASE_KEYWORDS: tuple[str, ...] = (
    "购买",
    "商行",
    "交易行",
    "前往购买",
    "古董币",
    "充值",
    "解锁",
    "消耗货币",
    "花费",
    "获取途径",
)

AFFINITY_MAX_KEYWORDS: tuple[str, ...] = (
    "已满级",
    "好感已满",
    "亲密度已满",
    "等级已满",
    "MAX",
)

RARITY_UNKNOWN = "unknown"
RARITY_GREEN = "green"
RARITY_BLUE = "blue"
RARITY_PURPLE = "purple"
RARITY_GOLD = "gold"

_QUOTA_RE = re.compile(r"(?:剩余|今日)?(?:赠礼|送礼)?(?:次数)?[:：]?\s*(\d+)\s*/\s*(\d+)")
_COUNT_RE = re.compile(r"(?:剩余|拥有)?\s*[×xX*]?\s*(\d+)\s*(?:份|个)?")
_MAX_LEVEL_RE = re.compile(r"\bLv\.?\s*5\b", re.IGNORECASE)


@dataclass(frozen=True)
class GiftCandidate:
    """单个待评估礼物候选。"""

    index: int
    box: object
    name: str
    is_favorite: bool
    red_ratio: float
    rarity: str
    count: Optional[int]
    forbidden: bool = False


def normalize_text(value) -> str:
    return re.sub(r"\s+", "", str(value if value is not None else "").replace("\u3000", ""))


def normalize_partner_name(
    raw_name: str,
    aliases: Optional[dict[str, tuple[str, ...]]] = None,
) -> str:
    """将 OCR 读到的角色名或别名归一为规范角色名；未命中返回去空白原串。"""
    clean = normalize_text(raw_name)
    if not clean:
        return ""
    table = aliases if aliases is not None else PARTNER_ALIASES
    # 最长别名优先，避免「馨西亚」先命中短串掩盖完整名
    candidates = []
    for canonical, names in table.items():
        for alias in (canonical, *names):
            norm_alias = normalize_text(alias)
            if norm_alias:
                candidates.append((len(norm_alias), norm_alias, canonical))
    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, norm_alias, canonical in candidates:
        if clean == norm_alias or norm_alias in clean:
            return canonical
    return clean


def filter_available_portrait_specs(
    specs: tuple[PortraitSpec, ...],
    exists_fn: Callable[[str], bool],
) -> tuple[PortraitSpec, ...]:
    """按运行时模板存在性过滤多时装头像列表，避免缺失模板抛 ValueError。"""
    result = []
    for spec in specs or ():
        try:
            if exists_fn(spec.feature_name):
                result.append(spec)
        except Exception:
            continue
    return tuple(result)


def resolve_partner_identity(
    portrait_match: Optional[tuple[str, str, float]],
    ocr_names,
    aliases: Optional[dict[str, tuple[str, ...]]] = None,
) -> tuple[str, str, str]:
    """融合多时装头像匹配与 OCR 角色名判定真实角色。

    Args:
        portrait_match: `(partner_name, costume_id, score)` 或 None。
        ocr_names: 当前选中卡片/详情区识别到的候选文字列表。
    Returns:
        `(canonical_name, source, reason)`，`source` 取 `both` / `portrait` / `ocr` / `conflict` / `unknown`。
    """
    table = aliases if aliases is not None else PARTNER_ALIASES
    portrait_name = normalize_partner_name(portrait_match[0], table) if portrait_match else ""

    known_ocr_names = []
    seen = set()
    for raw in ocr_names or ():
        clean = normalize_text(raw)
        if not clean:
            continue
        for canonical, names in table.items():
            if any(normalize_text(a) and normalize_text(a) in clean for a in (canonical, *names)):
                if canonical not in seen:
                    seen.add(canonical)
                    known_ocr_names.append(canonical)
                break

    if portrait_name and known_ocr_names:
        if portrait_name in known_ocr_names:
            return portrait_name, "both", f"头像与文案一致：{portrait_name}"
        return (
            "",
            "conflict",
            f"头像识别为「{portrait_name}」但文案命中「{'、'.join(known_ocr_names)}」",
        )
    if portrait_name:
        costume = portrait_match[1] if portrait_match else "default"
        return portrait_name, "portrait", f"头像匹配（时装 {costume}）：{portrait_name}"
    if len(known_ocr_names) == 1:
        return known_ocr_names[0], "ocr", f"文案匹配：{known_ocr_names[0]}"
    if len(known_ocr_names) > 1:
        return "", "conflict", f"文案同时命中多个角色：{'、'.join(known_ocr_names)}"
    return "", "unknown", "未能识别同谋角色身份"


def _crop_relative_roi(
    frame: Optional[np.ndarray],
    gift_box,
    roi: tuple[float, float, float, float],
) -> Optional[np.ndarray]:
    if frame is None or getattr(frame, "ndim", 0) < 3 or gift_box is None:
        return None
    fh, fw = frame.shape[:2]
    try:
        bx, by = float(gift_box.x), float(gift_box.y)
        bw, bh = float(gift_box.width), float(gift_box.height)
    except (AttributeError, TypeError, ValueError):
        return None
    if bw <= 0 or bh <= 0:
        return None
    x1 = max(0, min(fw, int(round(bx + bw * roi[0]))))
    y1 = max(0, min(fh, int(round(by + bh * roi[1]))))
    x2 = max(0, min(fw, int(round(bx + bw * roi[2]))))
    y2 = max(0, min(fh, int(round(by + bh * roi[3]))))
    if x2 <= x1 or y2 <= y1:
        return None
    return frame[y1:y2, x1:x2, :3]


def detect_red_heart(
    frame: Optional[np.ndarray],
    gift_box,
    *,
    roi: tuple[float, float, float, float] = GIFT_HEART_ROI,
    min_red_ratio: float = 0.04,
    max_red_ratio: float = 0.65,
) -> tuple[bool, float]:
    """在礼物格角标区域检测红心喜爱标记（设上下界防纯红底误报）。

    2026-12-30 实机：红心在礼物图标**左上角**；默认取格子左上 45%x45%。
    """
    crop = _crop_relative_roi(frame, gift_box, roi)
    if crop is None or crop.size == 0:
        return False, 0.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask_low = cv2.inRange(hsv, (0, 110, 100), (10, 255, 255))
    mask_high = cv2.inRange(hsv, (165, 110, 100), (180, 255, 255))
    mask = cv2.bitwise_or(mask_low, mask_high)
    total = float(crop.shape[0] * crop.shape[1])
    ratio = float(cv2.countNonZero(mask)) / total if total > 0 else 0.0
    is_fav = min_red_ratio <= ratio <= max_red_ratio
    return is_fav, ratio


def detect_gift_rarity(
    frame: Optional[np.ndarray],
    gift_box,
    *,
    bar_roi: tuple[float, float, float, float] = (0.05, 0.80, 0.95, 0.98),
    min_ratio: float = 0.22,
    margin: float = 0.08,
) -> tuple[str, dict[str, float]]:
    """在礼物格底部品质条按 HSV 占比识别金/紫/蓝/绿品质。"""
    empty_scores = {
        RARITY_GOLD: 0.0,
        RARITY_PURPLE: 0.0,
        RARITY_BLUE: 0.0,
        RARITY_GREEN: 0.0,
    }
    crop = _crop_relative_roi(frame, gift_box, bar_roi)
    if crop is None or crop.size == 0:
        return RARITY_UNKNOWN, empty_scores
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    total = float(crop.shape[0] * crop.shape[1])
    if total <= 0:
        return RARITY_UNKNOWN, empty_scores

    ranges = {
        RARITY_GOLD: ((14, 100, 140), (34, 255, 255)),
        RARITY_PURPLE: ((125, 70, 90), (162, 255, 255)),
        RARITY_BLUE: ((95, 80, 100), (124, 255, 255)),
        RARITY_GREEN: ((40, 70, 90), (82, 255, 255)),
    }
    scores: dict[str, float] = {}
    for rarity, (low, high) in ranges.items():
        mask = cv2.inRange(hsv, low, high)
        scores[rarity] = float(cv2.countNonZero(mask)) / total

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_rarity, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    if top_score >= min_ratio and (top_score - second_score) >= margin:
        return top_rarity, scores
    return RARITY_UNKNOWN, scores


def find_forbidden_purchase_texts(texts, extra=()) -> list[str]:
    """检测文本列表中是否命中严禁点击的购买/商行/消费词。"""
    keywords = (*FORBIDDEN_PURCHASE_KEYWORDS, *(extra or ()))
    hits: list[str] = []
    seen = set()
    for item in texts or ():
        norm = normalize_text(item)
        if not norm:
            continue
        for kw in keywords:
            nkw = normalize_text(kw)
            if nkw and nkw in norm and kw not in seen:
                seen.add(kw)
                hits.append(kw)
    return hits


def parse_daily_gift_quota(texts) -> Optional[tuple[int, int]]:
    """解析每日剩余赠礼次数 `(remaining, total)`；上限提示返回 `(0, 3)`。

    2026-12-28 实机赠送礼物页同时有默契等级进度「55/500」与今日次数「3/3 (+0)」，
    进度条（默契/好感/进度行，或分母 > 20）不能当赠礼次数。
    """
    for raw in texts or ():
        norm = normalize_text(raw)
        if not norm:
            continue
        if "今日已达上限" in norm or "赠礼已达上限" in norm or "已达每日上限" in norm:
            return (0, 3)
        if any(token in norm for token in ("默契", "好感", "进度")):
            continue
        match = _QUOTA_RE.search(norm)
        if match:
            rem = int(match.group(1))
            tot = int(match.group(2))
            if 0 < tot <= 20 and 0 <= rem <= tot:
                return (rem, tot)
    return None


def is_affinity_maxed(texts) -> bool:
    """判断同谋好感度是否已满级。"""
    for raw in texts or ():
        text = str(raw or "").strip()
        norm = normalize_text(text)
        if not norm:
            continue
        for kw in AFFINITY_MAX_KEYWORDS:
            if normalize_text(kw).lower() in norm.lower():
                return True
        if _MAX_LEVEL_RE.search(text):
            return True
    return False


def parse_gift_count(text: str) -> Optional[int]:
    """解析礼物格上的持有数量文本（如 `x3`/`×3`/`剩余2`/`5`）。"""
    clean = normalize_text(text)
    if not clean:
        return None
    if re.fullmatch(r"\d+", clean):
        return int(clean)
    match = _COUNT_RE.fullmatch(clean)
    if match:
        return int(match.group(1))
    return None


def _box_rect(box) -> Optional[tuple[float, float, float, float]]:
    try:
        x, y = float(box.x), float(box.y)
        w, h = float(box.width), float(box.height)
    except (AttributeError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _box_iou(rect_a, rect_b) -> float:
    ax, ay, aw, ah = rect_a
    bx, by, bw, bh = rect_b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def parse_gift_count_near(
    boxes,
    target_box,
    *,
    min_iou: float = 0.25,
    max_center_offset: float = 0.75,
) -> Optional[int]:
    """只在目标礼物格附近解析持有数量，避免把别的礼物更小存量当成回执。

    点击前选中的礼物格（`target_box`）在点击后同一位置应仍是该礼物的数量文本；
    仅当 OCR 框与目标框 IoU 达标或中心偏移不超过目标框尺寸的 `max_center_offset`
    倍时才采信。目标格附近读不到数量时返回 None，调用方按「未确认」处理，
    不回退全屏最小值。
    """
    target = _box_rect(target_box)
    if target is None:
        return None
    tx, ty, tw, th = target
    tcx, tcy = tx + tw / 2.0, ty + th / 2.0
    best = None
    for box in boxes or ():
        count = parse_gift_count(getattr(box, "name", ""))
        if count is None:
            continue
        rect = _box_rect(box)
        if rect is None:
            continue
        bx, by, bw, bh = rect
        iou = _box_iou(target, rect)
        offset = max(
            abs((bx + bw / 2.0) - tcx) / tw,
            abs((by + bh / 2.0) - tcy) / th,
        )
        if iou < min_iou and offset > max_center_offset:
            continue
        score = iou - offset
        if best is None or score > best[0]:
            best = (score, count)
    return best[1] if best is not None else None


def select_best_gift(
    candidates,
    *,
    policy: str = "favorite_only",
    rarity_mode: str = "purple_keep_gold",
    strict_rarity: bool = True,
) -> tuple[Optional[GiftCandidate], str]:
    """按红心喜爱与品质保护策略挑选最优礼物。

    - `policy`: `"favorite_only"`（仅红心喜爱） / `"favorite_first"`（红心优先）
    - `rarity_mode`:
      - `"purple_keep_gold"`：禁止金礼，优先级 `purple > blue > green`
      - `"gold_first"`：`gold > purple > blue > green`
      - `"purple_with_gold"`：`purple > gold > blue > green`
    """
    if not candidates:
        return None, "没有可用礼物候选"

    if rarity_mode == "gold_first":
        rank_map = {RARITY_GOLD: 4, RARITY_PURPLE: 3, RARITY_BLUE: 2, RARITY_GREEN: 1, RARITY_UNKNOWN: 0}
        allow_gold = True
    elif rarity_mode == "purple_with_gold":
        rank_map = {RARITY_PURPLE: 4, RARITY_GOLD: 3, RARITY_BLUE: 2, RARITY_GREEN: 1, RARITY_UNKNOWN: 0}
        allow_gold = True
    else:
        rank_map = {RARITY_PURPLE: 3, RARITY_BLUE: 2, RARITY_GREEN: 1, RARITY_UNKNOWN: 0}
        allow_gold = False

    eligible = []
    skipped_reasons = []
    for item in candidates:
        if item.forbidden:
            skipped_reasons.append(f"{item.name or item.index}(消费红线)")
            continue
        if item.count is not None and item.count <= 0:
            skipped_reasons.append(f"{item.name or item.index}(数量为0)")
            continue
        if strict_rarity and item.rarity == RARITY_UNKNOWN:
            skipped_reasons.append(f"{item.name or item.index}(品质不明)")
            continue
        if item.rarity == RARITY_GOLD and not allow_gold:
            skipped_reasons.append(f"{item.name or item.index}(保留金礼)")
            continue
        if policy == "favorite_only" and not item.is_favorite:
            skipped_reasons.append(f"{item.name or item.index}(非红心喜爱)")
            continue
        eligible.append(item)

    if not eligible:
        detail = "、".join(skipped_reasons) if skipped_reasons else "无匹配项"
        return None, f"无符合策略的可用礼物（{detail}）"

    eligible.sort(
        key=lambda g: (
            1 if g.is_favorite else 0,
            rank_map.get(g.rarity, 0),
            g.red_ratio,
            -(g.index),
        ),
        reverse=True,
    )
    chosen = eligible[0]
    fav_label = "红心喜爱" if chosen.is_favorite else "普通"
    return chosen, f"选中「{chosen.name or chosen.index}」（{fav_label} / 品质={chosen.rarity}）"
