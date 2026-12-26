"""自动悬赏纯逻辑：悬赏卡片解析、星级与分类识别、门槛/风险拦截与决策优先级。

本模块不抓帧、不点击、不依赖 ok-script 或图像处理库，供 `tasks/bounty.py` 与离线测试共用。

证据状态：本仓库尚无悬赏板实机截图与模板，全部入口/按钮文案为可配置默认值。
安全策略：默认仅允许战斗类（`patrol` 巡街清剿），严禁付费刷新/购买次数，
遇到证物追回/推理提交界面立刻安全中止交还手动（避免拖错证物扣信誉分）。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

BOUNTY_CAT_PATROL = "patrol"
BOUNTY_CAT_BOSS = "boss"
BOUNTY_CAT_EVIDENCE = "evidence"
BOUNTY_CAT_UNKNOWN = "unknown"

BOUNTY_ENTRY_TEXTS = ("悬赏", "悬赏令", "猎魔团", "委托板")
BOUNTY_PAGE_MARKERS = ("悬赏", "猎魔团", "悬赏令")
BOUNTY_ACCEPT_TEXTS = ("接取", "接受悬赏", "接取悬赏", "接受")
BOUNTY_TRACK_TEXTS = ("前往", "追踪", "前往讨伐")
BOUNTY_CLAIM_TEXTS = ("领取", "领取奖励", "交付")
BOUNTY_CLAIM_ALL_TEXTS = ("一键领取", "全部领取")
BOUNTY_REWARD_TEXT = "已获得"
BOUNTY_DISMISS_TEXT = "点击空白区域关闭"
BOUNTY_COMPLETE_TEXTS = ("悬赏完成", "委托完成", "讨伐完成", "清剿完成")
BOUNTY_IN_PROGRESS_TEXTS = ("进行中", "已接取", "追踪中")

BOUNTY_RISK_KEYWORDS = (
    "付费刷新",
    "购买次数",
    "消耗结晶",
    "消耗古董币",
    "花费",
    "充值",
)

BOUNTY_THRESHOLD_WARNINGS = (
    "处决值不足",
    "修为不足",
    "战力不足",
    "等级不足",
    "推荐等级",
    "门槛不足",
)

EVIDENCE_MANUAL_STOP_TEXTS = (
    "提交证物",
    "证物提交",
    "逻辑链",
    "推理指认",
    "选择证物",
)

_PATROL_KEYWORDS = ("巡街清剿", "清剿", "肃清", "清扫", "巡街")
_BOSS_KEYWORDS = ("首领讨伐", "围猎", "讨伐", "首领")
_EVIDENCE_KEYWORDS = ("证物追回", "调查", "证物提交", "推理", "证物", "踏勘")

_CHINESE_STAR = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}
_STAR_NUM_RE = re.compile(r"([1-5一二三四五])\s*星")
_QUOTA_RE = re.compile(r"(?:今日|剩余)?(?:悬赏|委托|接取)?(?:次数)?[:：]?\s*(\d+)\s*/\s*(\d+)")


def normalize_text(value) -> str:
    return re.sub(r"\s+", "", str(value if value is not None else "").replace("\u3000", ""))


def _box_text(box) -> str:
    return str(getattr(box, "name", box) or "").strip()


def _box_center(box) -> tuple[float, float]:
    return float(box.x) + float(box.width) / 2.0, float(box.y) + float(box.height) / 2.0


@dataclass(frozen=True)
class BountyLabels:
    entry_texts: tuple[str, ...] = BOUNTY_ENTRY_TEXTS
    page_markers: tuple[str, ...] = BOUNTY_PAGE_MARKERS
    accept_texts: tuple[str, ...] = BOUNTY_ACCEPT_TEXTS
    track_texts: tuple[str, ...] = BOUNTY_TRACK_TEXTS
    claim_texts: tuple[str, ...] = BOUNTY_CLAIM_TEXTS
    claim_all_texts: tuple[str, ...] = BOUNTY_CLAIM_ALL_TEXTS
    reward_text: str = BOUNTY_REWARD_TEXT
    dismiss_text: str = BOUNTY_DISMISS_TEXT
    risk_keywords: tuple[str, ...] = BOUNTY_RISK_KEYWORDS
    threshold_warnings: tuple[str, ...] = BOUNTY_THRESHOLD_WARNINGS


@dataclass(frozen=True)
class BountyCard:
    index: int
    title: str
    category: str
    stars: Optional[int]
    status: str  # claimable / in_progress / available / completed / unknown
    action_box: object
    threshold_warning: bool = False
    texts: tuple[str, ...] = ()


@dataclass(frozen=True)
class BountyBoardView:
    on_page: bool = False
    remaining_quota: Optional[int] = None
    max_quota: Optional[int] = None
    cards: tuple[BountyCard, ...] = ()
    claim_all_box: object = None
    reward_overlay: bool = False
    risk_hits: tuple[str, ...] = ()
    frame_valid: bool = True


@dataclass(frozen=True)
class BountyDecision:
    action: str  # block_risk / claim_all / claim / track / accept / done / skip / unreadable
    card: Optional[BountyCard] = None
    box: object = None
    reason: str = ""


def parse_star_rating(texts) -> Optional[int]:
    """从卡片文案解析星级（1..5）。支持 `★`/`⭐` 计数或 `3星`/`三星`。"""
    for raw in texts or ():
        text = str(raw or "")
        star_count = text.count("★") + text.count("⭐")
        if 1 <= star_count <= 5:
            return star_count
        match = _STAR_NUM_RE.search(normalize_text(text))
        if match:
            token = match.group(1)
            if token in _CHINESE_STAR:
                return _CHINESE_STAR[token]
            return int(token)
    return None


def classify_bounty_category(texts) -> str:
    """按文案将悬赏分类为 patrol / boss / evidence / unknown。"""
    joined = normalize_text("".join(str(t or "") for t in (texts or ())))
    if not joined:
        return BOUNTY_CAT_UNKNOWN
    if any(normalize_text(kw) in joined for kw in _EVIDENCE_KEYWORDS):
        return BOUNTY_CAT_EVIDENCE
    if any(normalize_text(kw) in joined for kw in _BOSS_KEYWORDS):
        return BOUNTY_CAT_BOSS
    if any(normalize_text(kw) in joined for kw in _PATROL_KEYWORDS):
        return BOUNTY_CAT_PATROL
    return BOUNTY_CAT_UNKNOWN


def parse_bounty_quota(texts) -> Optional[tuple[int, int]]:
    """解析悬赏次数 `(remaining, max_quota)`。"""
    for raw in texts or ():
        norm = normalize_text(raw)
        if not norm:
            continue
        if "今日悬赏已达上限" in norm or "悬赏次数已满" in norm:
            return (0, 3)
        match = _QUOTA_RE.search(norm)
        if match:
            rem, total = int(match.group(1)), int(match.group(2))
            if total > 0 and 0 <= rem <= total:
                return (rem, total)
    return None


def is_evidence_submission_screen(texts) -> bool:
    """判断是否进入需要人工推理的证物提交界面。"""
    joined = normalize_text("".join(str(t or "") for t in (texts or ())))
    return any(normalize_text(kw) in joined for kw in EVIDENCE_MANUAL_STOP_TEXTS)


def _match_any_exact(text: str, candidates) -> bool:
    norm = normalize_text(text)
    if not norm:
        return False
    return any(normalize_text(c) == norm for c in candidates if normalize_text(c))


def _find_hits(items, keywords) -> list[str]:
    hits: list[str] = []
    seen = set()
    for item in items or ():
        norm = normalize_text(_box_text(item))
        if not norm:
            continue
        for kw in keywords:
            nkw = normalize_text(kw)
            if nkw and nkw in norm and kw not in seen:
                seen.add(kw)
                hits.append(kw)
    return hits


def _pick_card_title(texts, labels: BountyLabels, index: int) -> str:
    skip = {
        normalize_text(t)
        for t in (
            *labels.accept_texts,
            *labels.track_texts,
            *labels.claim_texts,
            *labels.claim_all_texts,
            *BOUNTY_IN_PROGRESS_TEXTS,
            *BOUNTY_COMPLETE_TEXTS,
        )
        if normalize_text(t)
    }
    for raw in texts:
        text = str(raw or "").strip()
        norm = normalize_text(text)
        if not norm or norm in skip:
            continue
        if _STAR_NUM_RE.fullmatch(norm) or set(norm).issubset({"★", "⭐"}):
            continue
        if _QUOTA_RE.fullmatch(norm):
            continue
        return text
    return f"悬赏#{index}"


def parse_bounty_board(
    boxes,
    frame_size,
    labels: Optional[BountyLabels] = None,
) -> BountyBoardView:
    """将悬赏板 OCR 框解析为 `BountyBoardView`。"""
    labels = labels or BountyLabels()
    if not frame_size or len(frame_size) < 2:
        return BountyBoardView(frame_valid=False)
    width, height = float(frame_size[0]), float(frame_size[1])
    if width <= 0 or height <= 0:
        return BountyBoardView(frame_valid=False)

    valid_boxes = [b for b in (boxes or ()) if hasattr(b, "x") and hasattr(b, "y")]
    all_texts = [_box_text(b) for b in valid_boxes]
    norms = [normalize_text(t) for t in all_texts]

    reward_norm = normalize_text(labels.reward_text)
    reward_overlay = any(reward_norm and reward_norm in n for n in norms)
    risk_hits = tuple(_find_hits(valid_boxes, labels.risk_keywords))

    claim_all_boxes = [b for b in valid_boxes if _match_any_exact(_box_text(b), labels.claim_all_texts)]
    claim_all_box = max(claim_all_boxes, key=lambda b: float(b.y)) if claim_all_boxes else None

    quota = parse_bounty_quota(all_texts)
    remaining_quota, max_quota = quota if quota is not None else (None, None)

    marker_hit = any(
        normalize_text(m) and normalize_text(m) in n
        for m in labels.page_markers
        for n in norms
    )

    # 提取操作按钮锚点
    action_anchors: list[tuple[str, object]] = []
    for box in valid_boxes:
        text = _box_text(box)
        if _match_any_exact(text, labels.claim_all_texts):
            continue
        if _match_any_exact(text, labels.claim_texts):
            action_anchors.append(("claimable", box))
        elif _match_any_exact(text, labels.track_texts):
            action_anchors.append(("in_progress", box))
        elif _match_any_exact(text, labels.accept_texts):
            action_anchors.append(("available", box))

    on_page = bool(reward_overlay or marker_hit or claim_all_box is not None or action_anchors)
    if not action_anchors:
        return BountyBoardView(
            on_page=on_page,
            remaining_quota=remaining_quota,
            max_quota=max_quota,
            cards=(),
            claim_all_box=claim_all_box,
            reward_overlay=reward_overlay,
            risk_hits=risk_hits,
            frame_valid=True,
        )

    action_anchors.sort(key=lambda item: (_box_center(item[1])[1], _box_center(item[1])[0]))
    anchor_ids = {id(box) for _, box in action_anchors}
    assigned: dict[int, list] = {i: [] for i in range(len(action_anchors))}

    for box in valid_boxes:
        if id(box) in anchor_ids:
            continue
        if claim_all_box is not None and id(box) == id(claim_all_box):
            continue
        cx, cy = _box_center(box)
        best_idx = None
        best_dist = None
        for idx, (_, anchor) in enumerate(action_anchors):
            ax, ay = _box_center(anchor)
            dx = cx - ax
            dy = cy - ay
            in_row = abs(dy) <= 0.08 * height and cx <= ax + 0.08 * width
            in_card = abs(dx) <= 0.18 * width and -0.24 * height <= dy <= 0.05 * height
            if not (in_row or in_card):
                continue
            dist = abs(dx) / width + abs(dy) / height
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None:
            assigned[best_idx].append(box)

    cards = []
    for idx, (status, anchor) in enumerate(action_anchors, start=1):
        neighbors = sorted(assigned[idx - 1], key=lambda b: (_box_center(b)[1], _box_center(b)[0]))
        card_texts = tuple(_box_text(b) for b in neighbors if _box_text(b))
        category = classify_bounty_category(card_texts)
        stars = parse_star_rating(card_texts)
        warn = bool(_find_hits(neighbors, labels.threshold_warnings))
        # 若卡片附近出现「进行中/已接取」则覆盖状态
        if status == "available" and any(
            normalize_text(kw) in normalize_text(t)
            for kw in BOUNTY_IN_PROGRESS_TEXTS
            for t in card_texts
        ):
            status = "in_progress"
        title = _pick_card_title(card_texts, labels, idx)
        cards.append(BountyCard(
            index=idx,
            title=title,
            category=category,
            stars=stars,
            status=status,
            action_box=anchor,
            threshold_warning=warn,
            texts=card_texts,
        ))

    return BountyBoardView(
        on_page=on_page,
        remaining_quota=remaining_quota,
        max_quota=max_quota,
        cards=tuple(cards),
        claim_all_box=claim_all_box,
        reward_overlay=reward_overlay,
        risk_hits=risk_hits,
        frame_valid=True,
    )


def decide_bounty_action(
    view: Optional[BountyBoardView],
    *,
    max_stars: int = 3,
    allowed_categories: tuple[str, ...] = (BOUNTY_CAT_PATROL,),
    allow_claim: bool = True,
    skip_threshold_warning: bool = True,
    excluded_titles=(),
) -> BountyDecision:
    """按严格优先级决定下一步悬赏操作。

    优先级：
    1. 风险词拦截（`block_risk`）
    2. 一键领取 / 单卡领奖（`claim_all` / `claim`）
    3. 已接取/进行中卡片追踪（`track`）
    4. 今日剩余次数为 0 → 结束（`done`）
    5. 过滤合法可接悬赏（星级/类型/门槛/排除列表）→ 选最高合法星级（`accept`）
    6. 无合适悬赏 → 安全跳过（`skip`，绝不付费刷新）
    """
    if view is None or not view.frame_valid:
        return BountyDecision(action="unreadable", reason="悬赏板画面无效")
    if view.risk_hits:
        return BountyDecision(
            action="block_risk",
            reason=f"检测到付费/风险文案：{'、'.join(view.risk_hits)}",
        )
    if allow_claim:
        if view.claim_all_box is not None:
            return BountyDecision(
                action="claim_all",
                box=view.claim_all_box,
                reason="发现「一键领取」悬赏奖励",
            )
        for card in view.cards:
            if card.status == "claimable":
                return BountyDecision(
                    action="claim",
                    card=card,
                    box=card.action_box,
                    reason=f"领取已完成悬赏「{card.title}」",
                )

    excluded = {normalize_text(t) for t in (excluded_titles or ()) if normalize_text(t)}
    allowed = set(allowed_categories or (BOUNTY_CAT_PATROL,))

    for card in view.cards:
        if card.status != "in_progress":
            continue
        if normalize_text(card.title) in excluded:
            continue
        if card.category == BOUNTY_CAT_EVIDENCE and BOUNTY_CAT_EVIDENCE not in allowed:
            continue
        return BountyDecision(
            action="track",
            card=card,
            box=card.action_box,
            reason=f"追踪进行中悬赏「{card.title}」",
        )

    if view.remaining_quota is not None and view.remaining_quota <= 0:
        return BountyDecision(action="done", reason="今日悬赏次数已用完")

    eligible: list[BountyCard] = []
    skip_reasons: list[str] = []
    for card in view.cards:
        if card.status != "available":
            continue
        if normalize_text(card.title) in excluded:
            skip_reasons.append(f"{card.title}(已跳过)")
            continue
        if card.category not in allowed:
            skip_reasons.append(f"{card.title}(类型={card.category})")
            continue
        if card.stars is not None and card.stars > max_stars:
            skip_reasons.append(f"{card.title}({card.stars}星超过上限{max_stars}星)")
            continue
        if skip_threshold_warning and card.threshold_warning:
            skip_reasons.append(f"{card.title}(门槛不足)")
            continue
        eligible.append(card)

    if not eligible:
        detail = "、".join(skip_reasons) if skip_reasons else "当前无符合条件的可接悬赏"
        return BountyDecision(action="skip", reason=detail)

    eligible.sort(key=lambda c: (c.stars or 0, -c.index), reverse=True)
    best = eligible[0]
    star_text = f"{best.stars}星" if best.stars is not None else "未知星级"
    return BountyDecision(
        action="accept",
        card=best,
        box=best.action_box,
        reason=f"接取 {star_text} 悬赏「{best.title}」（类型={best.category}）",
    )
