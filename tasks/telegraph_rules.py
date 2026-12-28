"""每日发报纯逻辑：4 栏讯息解析、L 形拖拽规划、风险词拦截与交付/领奖回执判定。

本模块不抓帧、不点击、不依赖 ok-script 或图像处理库，供 `tasks/telegraph.py`
与离线测试共用。

证据状态：本仓库尚无每日发报实机截图与模板，全部默认文案/区域比例为占位默认值，
需经实机取证校准后方可开启默认开关。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

TELEGRAPH_COLUMN_COUNT = 4

DEFAULT_ENTRY_TEXTS = ("每日发报", "发报", "报社", "电报")
# 2026-12-28 实机（1920x1080，ESC 第二页「发报」）：页面独有文案是 待选讯息/收益预估/
# 未完成版面选稿/阅览往期；「发报」两字在 ESC 菜单第二页也会出现，不能单独当页面判据。
DEFAULT_PAGE_MARKERS = ("待选讯息", "收益预估", "未完成版面选稿", "阅览往期")
# 「发报」是页面标题（实机 (100,46)），不能当交付按钮，否则 deliver_box 恒命中标题
DEFAULT_DELIVER_TEXTS = ("交付", "确认发报", "提交", "提交印刷版")
DEFAULT_CLAIM_TEXTS = ("领取奖励", "领取")
DEFAULT_REWARD_TEXT = "已获得"
DEFAULT_DISMISS_TEXT = "点击空白区域关闭"
# 实机空栏位显示「＋」（OCR 常读成「十」）加下方装饰性伪拉丁字（YOSH CA / YCS A 等）
DEFAULT_EMPTY_SLOT_TEXTS = ("空栏位", "待填入", "拖入讯息", "点击添加", "空", "+", "十")
DEFAULT_FILLED_SLOT_TEXTS = ("已填入", "已放置", "已选")
DEFAULT_LOCKED_SLOT_TEXTS = ("未解锁", "锁定")
COMPLETED_TEXTS = (
    "今日已发报",
    "已发报",
    "已交付",
    "暂无可用讯息",
    "暂无讯息",
    "发报完成",
)
RISK_KEYWORDS = (
    "购买",
    "充值",
    "解锁",
    "花费",
    "付费刷新",
    "消耗结晶",
    "古董币",
)

IGNORED_MESSAGE_TOKENS = (
    *DEFAULT_DELIVER_TEXTS,
    *DEFAULT_CLAIM_TEXTS,
    *DEFAULT_EMPTY_SLOT_TEXTS,
    *DEFAULT_FILLED_SLOT_TEXTS,
    *DEFAULT_LOCKED_SLOT_TEXTS,
    *COMPLETED_TEXTS,
    DEFAULT_REWARD_TEXT,
    DEFAULT_DISMISS_TEXT,
    "返回",
    "取消",
    "退出",
    "关闭",
)

# 4 栏与右侧待拖讯息区比例：2026-12-28 实机 1920x1080「发报」页（空栏位「＋」框与右侧
# 「待选讯息」卡片列）；拖拽/交付本身尚未实机验证，仍可在配置中覆写。
DEFAULT_MESSAGE_REGION = (0.75, 0.09, 0.985, 0.90)
DEFAULT_COLUMN_RECTS = (
    (0.2865, 0.2315, 0.6250, 0.3981),
    (0.4844, 0.5000, 0.6250, 0.6574),
    (0.2917, 0.5000, 0.4219, 0.8611),
    (0.4844, 0.7593, 0.6250, 0.8704),
)


def normalize_text(value) -> str:
    return re.sub(r"\s+", "", str(value if value is not None else "").replace("\u3000", ""))


def _box_text(box) -> str:
    return str(getattr(box, "name", box) or "").strip()


def _box_center(box) -> tuple[float, float]:
    return float(box.x) + float(box.width) / 2.0, float(box.y) + float(box.height) / 2.0


def _in_rect(cx: float, cy: float, rect: tuple[float, float, float, float]) -> bool:
    return rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]


@dataclass(frozen=True)
class RectBox:
    """轻量矩形框（仅用于无 OCR 锚点时的槽位矩形表达）。"""

    x: float
    y: float
    width: float
    height: float
    name: str = ""


@dataclass(frozen=True)
class TelegraphLabels:
    entry_texts: tuple[str, ...] = DEFAULT_ENTRY_TEXTS
    page_markers: tuple[str, ...] = DEFAULT_PAGE_MARKERS
    deliver_texts: tuple[str, ...] = DEFAULT_DELIVER_TEXTS
    claim_texts: tuple[str, ...] = DEFAULT_CLAIM_TEXTS
    reward_text: str = DEFAULT_REWARD_TEXT
    dismiss_text: str = DEFAULT_DISMISS_TEXT
    completed_texts: tuple[str, ...] = COMPLETED_TEXTS
    risk_keywords: tuple[str, ...] = RISK_KEYWORDS
    slot_empty_texts: tuple[str, ...] = DEFAULT_EMPTY_SLOT_TEXTS
    slot_filled_texts: tuple[str, ...] = DEFAULT_FILLED_SLOT_TEXTS
    slot_locked_texts: tuple[str, ...] = DEFAULT_LOCKED_SLOT_TEXTS


@dataclass(frozen=True)
class TelegraphColumnSlot:
    index: int
    box: object
    status: str  # empty / filled / locked / unknown
    text: str = ""


@dataclass(frozen=True)
class TelegraphMessageItem:
    index: int
    box: object
    text: str
    key: str
    used: bool = False


@dataclass(frozen=True)
class TelegraphView:
    on_page: bool = False
    columns: tuple[TelegraphColumnSlot, ...] = ()
    messages: tuple[TelegraphMessageItem, ...] = ()
    deliver_box: object = None
    claim_box: object = None
    reward_overlay: bool = False
    completed: bool = False
    risk_hits: tuple[str, ...] = ()
    frame_valid: bool = True


@dataclass(frozen=True)
class DragPlan:
    slot_index: int
    message: TelegraphMessageItem
    waypoints: tuple[tuple[int, int], ...]
    mode: str = "horizontal_first"


def has_risk_cost(items, labels: Optional[TelegraphLabels] = None) -> list[str]:
    """检测画面 OCR 文本中是否出现付费刷新/购买/解锁等风险文案。"""
    keywords = (labels.risk_keywords if labels is not None else RISK_KEYWORDS)
    hits: list[str] = []
    seen = set()
    for item in items or ():
        norm = normalize_text(_box_text(item))
        if not norm:
            continue
        for kw in keywords:
            norm_kw = normalize_text(kw)
            if norm_kw and norm_kw in norm and kw not in seen:
                seen.add(kw)
                hits.append(kw)
    return hits


def plan_l_drag(
    source_box,
    target_box,
    mode: str = "horizontal_first",
    elbow_offset: float = 0.0,
) -> list[tuple[int, int]]:
    """构造从讯息卡片中心到目标栏位中心的 L 形拖拽路点。"""
    sx, sy = _box_center(source_box)
    ex, ey = _box_center(target_box)
    p_start = (int(round(sx)), int(round(sy)))
    p_end = (int(round(ex)), int(round(ey)))
    offset = int(round(elbow_offset))
    resolved = str(mode or "horizontal_first").strip().lower()
    if resolved == "auto":
        resolved = (
            "horizontal_first"
            if abs(p_end[0] - p_start[0]) >= abs(p_end[1] - p_start[1])
            else "vertical_first"
        )
    if resolved == "vertical_first":
        elbow = (p_start[0] + offset, p_end[1])
    else:
        elbow = (p_end[0], p_start[1] + offset)
    return [p_start, elbow, p_end]


def _classify_slot_texts(
    texts: list[str],
    labels: TelegraphLabels,
) -> tuple[str, str]:
    joined = " ".join(t for t in texts if t).strip()
    norm = normalize_text(joined)
    if not norm:
        return "empty", ""
    # 2026-12-28 实机：空栏位只有「＋」/「十」和短 ASCII 装饰字（OCR 成 YOSHCA/YCSA 等），
    # 去掉这些后没有中文字符；已填入的讯息摘要是中文标题，不能误判成空栏。
    cleaned = re.sub(r"[+＋十A-Za-z0-9\s·.,:：\-]", "", norm)
    if not cleaned and all(len(normalize_text(t)) <= 10 for t in texts if normalize_text(t)):
        return "empty", joined
    for kw in labels.slot_locked_texts:
        if normalize_text(kw) and normalize_text(kw) in norm:
            return "locked", joined
    for kw in labels.slot_filled_texts:
        if normalize_text(kw) and normalize_text(kw) in norm:
            return "filled", joined
    for kw in labels.slot_empty_texts:
        nk = normalize_text(kw)
        if not nk:
            continue
        if nk == norm or (len(nk) >= 2 and nk in norm):
            return "empty", joined
    # 非空且非占位文案视为已填入的讯息摘要
    return "filled", joined


def _find_button(boxes, texts, *, contains: bool = False):
    needles = tuple(normalize_text(t) for t in texts if normalize_text(t))
    matched = []
    for box in boxes:
        norm = normalize_text(_box_text(box))
        if not norm:
            continue
        ok = any(n in norm for n in needles) if contains else any(n == norm for n in needles)
        if ok:
            matched.append(box)
    if not matched:
        return None
    return max(matched, key=lambda b: float(b.y) + float(b.height))


def _resolve_columns(
    boxes,
    width: float,
    height: float,
    labels: TelegraphLabels,
    column_rects,
) -> tuple[TelegraphColumnSlot, ...]:
    rects = column_rects
    if rects is None:
        rects = DEFAULT_COLUMN_RECTS
    abs_rects = []
    for r in rects:
        if len(r) != 4:
            continue
        x1, y1, x2, y2 = float(r[0]), float(r[1]), float(r[2]), float(r[3])
        if x2 <= x1 or y2 <= y1:
            continue
        # 比例坐标自动放大到像素
        if max(x1, y1, x2, y2) <= 1.0:
            abs_rects.append((x1 * width, y1 * height, x2 * width, y2 * height))
        else:
            abs_rects.append((x1, y1, x2, y2))
    if len(abs_rects) != TELEGRAPH_COLUMN_COUNT:
        return ()

    slots = []
    for idx, rect in enumerate(abs_rects):
        slot_boxes = [b for b in boxes if _in_rect(*_box_center(b), rect)]
        slot_boxes.sort(key=lambda b: (_box_center(b)[1], _box_center(b)[0]))
        slot_texts = [_box_text(b) for b in slot_boxes if _box_text(b)]
        status, label_text = _classify_slot_texts(slot_texts, labels)
        anchor = RectBox(
            x=rect[0],
            y=rect[1],
            width=max(1.0, rect[2] - rect[0]),
            height=max(1.0, rect[3] - rect[1]),
            name=f"column_{idx}",
        )
        slots.append(TelegraphColumnSlot(index=idx, box=anchor, status=status, text=label_text))
    return tuple(slots)


def _is_ignored_message_text(text: str, labels: TelegraphLabels) -> bool:
    norm = normalize_text(text)
    if not norm:
        return True
    extra = (
        *labels.deliver_texts,
        *labels.claim_texts,
        *labels.slot_empty_texts,
        *labels.slot_filled_texts,
        *labels.slot_locked_texts,
        *labels.completed_texts,
        labels.reward_text,
        labels.dismiss_text,
    )
    for token in (*IGNORED_MESSAGE_TOKENS, *extra):
        nt = normalize_text(token)
        if nt and norm == nt:
            return True
    return False


def parse_telegraph_view(
    boxes,
    frame_size,
    labels: Optional[TelegraphLabels] = None,
    *,
    column_rects=None,
    message_region=None,
    used_keys=(),
) -> TelegraphView:
    """将 OCR 识别框解析为 `TelegraphView`。"""
    labels = labels or TelegraphLabels()
    if not frame_size or len(frame_size) < 2:
        return TelegraphView(frame_valid=False)
    width, height = float(frame_size[0]), float(frame_size[1])
    if width <= 0 or height <= 0:
        return TelegraphView(frame_valid=False)

    valid_boxes = [b for b in (boxes or ()) if hasattr(b, "x") and hasattr(b, "y")]
    texts = [normalize_text(_box_text(b)) for b in valid_boxes]

    reward_norm = normalize_text(labels.reward_text)
    reward_overlay = any(reward_norm and reward_norm in t for t in texts)

    completed = any(
        normalize_text(kw) and normalize_text(kw) in t
        for kw in labels.completed_texts
        for t in texts
    )
    risk_hits = tuple(has_risk_cost(valid_boxes, labels))

    marker_hits = sum(
        1 for marker in labels.page_markers
        if normalize_text(marker) and any(normalize_text(marker) in t for t in texts)
    )
    deliver_box = _find_button(valid_boxes, labels.deliver_texts, contains=False)
    claim_box = _find_button(valid_boxes, labels.claim_texts, contains=False)
    on_page = bool(reward_overlay or completed or marker_hits >= 1 or deliver_box is not None)

    columns = _resolve_columns(valid_boxes, width, height, labels, column_rects)

    msg_rect = message_region if message_region is not None else DEFAULT_MESSAGE_REGION
    mx1, my1, mx2, my2 = (float(v) for v in msg_rect)
    if max(mx1, my1, mx2, my2) <= 1.0:
        abs_msg_rect = (mx1 * width, my1 * height, mx2 * width, my2 * height)
    else:
        abs_msg_rect = (mx1, my1, mx2, my2)

    used_set = set(used_keys or ())
    raw_messages = [
        b for b in valid_boxes
        if _in_rect(*_box_center(b), abs_msg_rect)
        and not _is_ignored_message_text(_box_text(b), labels)
    ]
    raw_messages.sort(key=lambda b: (_box_center(b)[1], _box_center(b)[0]))

    # 2026-12-28 实机：右侧每张讯息卡是「标题 + 1~2 行摘要」，OCR 拆成多个框；距上一行底边
    # ≤28px 且水平重叠的后续框归入同一张卡，只保留标题框作拖拽锚点（否则一张卡会被数成多条）。
    anchors = []
    last_bottom = None
    anchor_cx = anchor_w = 0.0
    for box in raw_messages:
        cx, cy = _box_center(box)
        top = float(box.y)
        if anchors and last_bottom is not None:
            same_card = (
                -6 <= top - last_bottom <= 28
                and abs(cx - anchor_cx) <= max(float(box.width), anchor_w) * 0.6
            )
            if same_card:
                last_bottom = float(box.y) + float(box.height)
                continue
        anchors.append(box)
        last_bottom = float(box.y) + float(box.height)
        anchor_cx, anchor_w = cx, float(box.width)

    messages = []
    for idx, box in enumerate(anchors):
        text = _box_text(box)
        cx, cy = _box_center(box)
        key = f"{normalize_text(text)}@{round(cx)},{round(cy)}"
        is_used = key in used_set or normalize_text(text) in used_set
        messages.append(TelegraphMessageItem(
            index=idx,
            box=box,
            text=text,
            key=key,
            used=is_used,
        ))

    return TelegraphView(
        on_page=on_page,
        columns=columns,
        messages=tuple(messages),
        deliver_box=deliver_box,
        claim_box=claim_box,
        reward_overlay=reward_overlay,
        completed=completed,
        risk_hits=risk_hits,
        frame_valid=True,
    )


def select_next_drag_pair(
    view: Optional[TelegraphView],
    *,
    used_keys=(),
    drag_mode: str = "horizontal_first",
    elbow_offset: float = 0.0,
) -> tuple[str, Optional[DragPlan], str]:
    """决定下一步发报动作。

    返回 `(status, drag_plan, reason)`：
    - `risk`：检测到风险/付费词，拒绝一切输入；
    - `completed`：今日已发报或无可用讯息；
    - `ready_to_deliver`：4 栏已全部填满，可点击交付；
    - `drag`：返回下一条 L 形拖拽计划；
    - `insufficient_messages`：空栏数 > 剩余未用讯息数；
    - `unreadable`：画面无效或栏位数量/状态无法确认。
    """
    if view is None or not view.frame_valid:
        return "unreadable", None, "发报画面无效"
    if view.risk_hits:
        return "risk", None, f"检测到风险/消费文案：{'、'.join(view.risk_hits)}"
    if view.completed:
        return "completed", None, "今日已发报或无可用讯息"
    if len(view.columns) != TELEGRAPH_COLUMN_COUNT:
        return "unreadable", None, f"未识别到完整 {TELEGRAPH_COLUMN_COUNT} 栏（当前 {len(view.columns)}）"
    if any(col.status in ("locked", "unknown") for col in view.columns):
        bad = [f"第{col.index + 1}栏({col.status})" for col in view.columns if col.status in ("locked", "unknown")]
        return "unreadable", None, f"存在不可用/未知栏位：{'、'.join(bad)}"

    empty_slots = [col for col in view.columns if col.status == "empty"]
    if not empty_slots:
        return "ready_to_deliver", None, "4 栏讯息已全部填满"

    used_set = set(used_keys or ())
    available = [
        msg for msg in view.messages
        if not msg.used and msg.key not in used_set and normalize_text(msg.text) not in used_set
    ]
    if len(available) < len(empty_slots):
        return (
            "insufficient_messages",
            None,
            f"可用讯息不足（空栏 {len(empty_slots)} 个，剩余讯息 {len(available)} 条）",
        )

    target_slot = empty_slots[0]
    source_msg = available[0]
    waypoints = tuple(plan_l_drag(
        source_msg.box, target_slot.box, mode=drag_mode, elbow_offset=elbow_offset,
    ))
    return (
        "drag",
        DragPlan(
            slot_index=target_slot.index,
            message=source_msg,
            waypoints=waypoints,
            mode=drag_mode,
        ),
        f"将「{source_msg.text}」L形拖入第 {target_slot.index + 1} 栏",
    )


def verify_slot_filled(
    before_view: Optional[TelegraphView],
    after_view: Optional[TelegraphView],
    slot_index: int,
) -> tuple[bool, str]:
    """核验拖拽后目标栏位是否由 empty 变为 filled（或总 filled 数严格 +1）。"""
    if before_view is None or after_view is None or not after_view.frame_valid:
        return False, "拖拽后画面无效"
    if (
        len(before_view.columns) != TELEGRAPH_COLUMN_COUNT
        or len(after_view.columns) != TELEGRAPH_COLUMN_COUNT
    ):
        return False, "栏位数量不完整"
    if not (0 <= slot_index < TELEGRAPH_COLUMN_COUNT):
        return False, f"非法栏位索引 {slot_index}"
    before_slot = before_view.columns[slot_index]
    after_slot = after_view.columns[slot_index]
    if before_slot.status == "empty" and after_slot.status == "filled":
        return True, f"第 {slot_index + 1} 栏已填入"
    before_count = sum(1 for c in before_view.columns if c.status == "filled")
    after_count = sum(1 for c in after_view.columns if c.status == "filled")
    if after_count > before_count:
        return True, f"已填入栏位数量增加（{before_count}→{after_count}）"
    return False, f"第 {slot_index + 1} 栏状态未变化（{before_slot.status}→{after_slot.status}）"


def verify_delivery_receipt(frames, labels: Optional[TelegraphLabels] = None) -> tuple[str, str]:
    """核验交付/领奖回执：识别到「已获得」浮层或交付按钮消失且出现已完成标记。"""
    labels = labels or TelegraphLabels()
    for view in frames or ():
        if view is None or not view.frame_valid:
            continue
        if view.reward_overlay:
            return "reward", f"识别到「{labels.reward_text}」奖励浮层"
        if view.completed and view.deliver_box is None:
            return "delivered", "交付按钮消失且页面显示已发报/已交付"
    return "", ""
