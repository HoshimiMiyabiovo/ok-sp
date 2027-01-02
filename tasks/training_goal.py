"""历练「培养目标」总览页纯逻辑：空态/已完成/材料卡片解析与目标筛选。

本模块不抓帧、不点击、不依赖 ok-script 或图像库，供 tasks/stamina.py、
tasks/training_flow.py、tasks/ui_config.py 与离线测试共用。

取证现状：
- 空态已在 2026-12-16 实机截图 ok_templates/daily_training_goal.png（1920x1080）取证：
  左侧分类栏约占 0..27.5% 屏宽，右上角精力 240/240 位于 16% 屏高以内，右侧内容区显示
  「当前暂无培养目标」。
- 有目标时的卡片网格/列表布局尚未在本仓有实机截图夹具，因此这里仅依赖 OCR 文案与相对几何
  归属（横向行布局与卡片网格布局），不写死绝对像素坐标；读不清返回 state="unreadable"
  由上层失败取证、不盲点。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from tasks import training_dungeons

GOAL_TAB_TEXT = "培养目标"
GOAL_EMPTY_TEXTS = ("当前暂无培养目标", "暂无培养目标")
GOAL_COMPLETED_TEXTS = ("已达成", "已完成", "已满足", "已集齐")
GOAL_GO_TEXT = "前往"
GOAL_CHROME_TEXTS = (
    "培养还需获取资源",
    "仅显示当前危情等级所需材料",
    "更换培养目标",
)
# 不消耗体力的获取途径关键词（条目文本未命中副本地名/分类名时才用）：
# 「采集」覆盖「于采集区获取」类文案；「大世界」「击败」覆盖 2026-12-28 实机截图
# 「培养目标 厄什栗」第三条「大世界击败「狼人」类敌人后获取」。
NON_STAMINA_KEYWORDS = (
    "商店",
    "商城",
    "商行",
    "合成",
    "探索",
    "任务",
    "兑换",
    "活动",
    "签到",
    "委托",
    "采集",
    "大世界",
    "击败",
)

GOAL_SCOPE_ALL = "all"
GOAL_SCOPE_SKIP_WEEKLY = "skip_weekly"
GOAL_SCOPE_LABELS = (
    "全部材料",
    "跳过周本",
    *training_dungeons.CATEGORY_ORDER,
)
GOAL_SCOPE_TO_INTERNAL = {
    "全部材料": GOAL_SCOPE_ALL,
    "all": GOAL_SCOPE_ALL,
    "": GOAL_SCOPE_ALL,
    "跳过周本": GOAL_SCOPE_SKIP_WEEKLY,
    "skip_weekly": GOAL_SCOPE_SKIP_WEEKLY,
    **{cat: cat for cat in training_dungeons.CATEGORY_ORDER},
}
GOAL_SCOPE_FROM_INTERNAL = {
    GOAL_SCOPE_ALL: "全部材料",
    GOAL_SCOPE_SKIP_WEEKLY: "跳过周本",
    **{cat: cat for cat in training_dungeons.CATEGORY_ORDER},
}

DEFAULT_GOAL_LEFT_RATIO = 0.28
# 2027-01-01 实机：顶部导航条「城中漫游 / 历练 / 假想实验 / 作战范式」位于 ~0.20..0.24 屏高，
# 而内容区标题与材料卡片均从 >=0.27 屏高开始；0.16 会把顶栏「作战范式」抓进首张卡片并误当条目标签。
DEFAULT_GOAL_TOP_RATIO = 0.25

GOAL_FALLBACK_AUTO = "auto"
GOAL_FALLBACK_NONE = "none"
GOAL_FALLBACK_AUTO_LABEL = "自动 (队列或日常筹备副本)"
GOAL_FALLBACK_NONE_LABEL = "仅跳过 (不兜底)"
GOAL_FALLBACK_LABELS = (
    GOAL_FALLBACK_AUTO_LABEL,
    *(f"{cat} / {item['name']}" for cat, item in training_dungeons.all_dungeons()),
    GOAL_FALLBACK_NONE_LABEL,
)

CONFIG_FOLLOW_GOAL = "Training Follow Goal"
CONFIG_GOAL_SCOPE = "Training Goal Scope"
CONFIG_GOAL_FALLBACK = "Training Goal Fallback"
CONFIG_GOAL_SKIP_NON_STAMINA = "Training Goal Skip Non Stamina"
CONFIG_GOAL_EMPTY_TEXTS = "Training Goal Empty Texts"
CONFIG_GOAL_COMPLETED_TEXTS = "Training Goal Completed Texts"
CONFIG_GOAL_LEFT_RATIO = "Training Goal Left Ratio"
CONFIG_GOAL_TOP_RATIO = "Training Goal Top Ratio"

TRAINING_GOAL_DEFAULT_CONFIG = {
    CONFIG_FOLLOW_GOAL: False,
    CONFIG_GOAL_SCOPE: GOAL_SCOPE_ALL,
    CONFIG_GOAL_FALLBACK: GOAL_FALLBACK_AUTO,
    CONFIG_GOAL_SKIP_NON_STAMINA: True,
    CONFIG_GOAL_EMPTY_TEXTS: ",".join(GOAL_EMPTY_TEXTS),
    CONFIG_GOAL_COMPLETED_TEXTS: ",".join(GOAL_COMPLETED_TEXTS),
    CONFIG_GOAL_LEFT_RATIO: DEFAULT_GOAL_LEFT_RATIO,
    CONFIG_GOAL_TOP_RATIO: DEFAULT_GOAL_TOP_RATIO,
}

TRAINING_GOAL_CONFIG_DESCRIPTION = {
    CONFIG_FOLLOW_GOAL: (
        "是否跟随历练「培养目标」总览页自动循环刷材料副本（默认 False；"
        "开启或将 Training Category/历练分类 设为「培养目标」时生效）"
    ),
    CONFIG_GOAL_SCOPE: (
        "培养目标材料范围：all=全部材料 / skip_weekly=跳过周本 / 或 5 个历练分类名之一"
    ),
    CONFIG_GOAL_FALLBACK: (
        "培养目标暂无可刷体力副本时的兜底目标：auto=按多副本队列或固定分类/副本执行（默认），"
        "「分类/副本」=改刷指定固定副本，none=仅跳过不兜底"
    ),
    CONFIG_GOAL_SKIP_NON_STAMINA: (
        "培养目标筛选时是否自动跳过商店/合成/探索/委托/采集/大世界击败等不消耗体力的获取途径（默认 True）"
    ),
    CONFIG_GOAL_EMPTY_TEXTS: "培养目标为空时的提示文案（逗号分隔）",
    CONFIG_GOAL_COMPLETED_TEXTS: "培养目标单条或总览已达成/已完成状态文案（逗号分隔）",
    CONFIG_GOAL_LEFT_RATIO: "培养目标内容区左侧起点比例（屏蔽左侧分类栏，默认 0.28）",
    CONFIG_GOAL_TOP_RATIO: "培养目标内容区顶部起点比例（屏蔽顶栏、导航栏与右上角精力，默认 0.25）",
}

_PROGRESS_RE = re.compile(r"(?<!\d)([\d,，]+)\s*/\s*([\d,，]+)(?!\d)")
_PURE_NUMBER_RE = re.compile(r"^[+\-×xX*]?[\d,，./／:：\s]+$")


@dataclass(frozen=True)
class GoalEntry:
    """培养目标总览页上的单个可跳转条目。"""

    index: int
    go_box: object
    label: str
    category: str = ""
    dungeon: str = ""
    owned: Optional[int] = None
    needed: Optional[int] = None
    completed: bool = False
    weekly: bool = False
    non_stamina: bool = False
    unit_cost: int = 30
    texts: tuple = ()

    @property
    def key(self) -> tuple[str, str]:
        return (self.category, self.dungeon or self.label)


@dataclass(frozen=True)
class GoalOverview:
    """培养目标总览页解析结果。state 取 empty / ready / completed / unreadable。"""

    state: str
    entries: tuple = ()
    actionable: tuple = ()
    empty_matched: bool = False
    reason: str = ""


def _normalize_text(text) -> str:
    return re.sub(r"\s+", "", str(text if text is not None else "").replace("\u3000", ""))


def _box_text(box) -> str:
    if hasattr(box, "name"):
        return str(getattr(box, "name") or "").strip()
    return str(box or "").strip()


def _box_center(box) -> tuple[float, float]:
    return float(box.x) + float(box.width) / 2.0, float(box.y) + float(box.height) / 2.0


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")


def normalize_goal_scope(value) -> str:
    raw = str(value if value is not None else "").strip()
    if raw in GOAL_SCOPE_TO_INTERNAL:
        return GOAL_SCOPE_TO_INTERNAL[raw]
    lowered = raw.lower()
    if lowered in GOAL_SCOPE_TO_INTERNAL:
        return GOAL_SCOPE_TO_INTERNAL[lowered]
    return GOAL_SCOPE_ALL


def goal_scope_label(scope) -> str:
    internal = normalize_goal_scope(scope)
    return GOAL_SCOPE_FROM_INTERNAL.get(internal, "全部材料")


def normalize_goal_fallback(value) -> tuple[str, str]:
    """规整培养目标无可用体力副本时的兜底设置；返回 (内部值, 错误原因)。"""
    if isinstance(value, bool):
        return (GOAL_FALLBACK_AUTO if value else GOAL_FALLBACK_NONE), ""
    raw = str(value if value is not None else "").strip()
    if not raw or raw in (
        GOAL_FALLBACK_AUTO,
        GOAL_FALLBACK_AUTO_LABEL,
        "跟随默认",
        "自动",
    ):
        return GOAL_FALLBACK_AUTO, ""
    lowered = raw.lower()
    if lowered in ("true", "auto"):
        return GOAL_FALLBACK_AUTO, ""
    if lowered in ("false", "none", "skip", "off") or raw in (
        GOAL_FALLBACK_NONE_LABEL,
        "仅跳过不兜底",
        "不兜底",
    ):
        return GOAL_FALLBACK_NONE, ""
    if "/" in raw or "／" in raw:
        cat_raw, dungeon_raw = re.split(r"[/／]", raw, maxsplit=1)
        cat = cat_raw.strip()
        dungeon = dungeon_raw.strip()
        error = training_dungeons.validate_selection(cat, dungeon)
        if error:
            return "", error
        return f"{cat}/{dungeon}", ""
    cat = training_dungeons.category_of(raw)
    if cat:
        return f"{cat}/{raw}", ""
    return "", f"未知培养目标兜底副本「{raw}」（请选「{GOAL_FALLBACK_AUTO_LABEL}」、「分类 / 副本」或「{GOAL_FALLBACK_NONE_LABEL}」）"


def goal_fallback_label(value) -> str:
    normalized, error = normalize_goal_fallback(value)
    if error or normalized == GOAL_FALLBACK_AUTO:
        return GOAL_FALLBACK_AUTO_LABEL
    if normalized == GOAL_FALLBACK_NONE:
        return GOAL_FALLBACK_NONE_LABEL
    cat, dungeon = normalized.split("/", 1)
    return f"{cat} / {dungeon}"


def resolve_goal_fallback_config(
    config,
    *,
    remaining_runs: Optional[int] = None,
    remaining_budget: Optional[int] = None,
) -> tuple[Optional[dict], str]:
    """根据当前配置构造兜底固定刷本配置；禁用兜底返回 (None, '')，非法返回 (None, error)。"""
    src = dict(config or {})
    raw_fb = src.get(CONFIG_GOAL_FALLBACK)
    if raw_fb is None or (isinstance(raw_fb, str) and not raw_fb.strip()):
        raw_fb = src.get("无目标兜底副本", GOAL_FALLBACK_AUTO)
    mode, error = normalize_goal_fallback(raw_fb)
    if error:
        return None, error
    if mode == GOAL_FALLBACK_NONE:
        return None, ""

    fb = dict(src)
    fb[CONFIG_FOLLOW_GOAL] = False
    if "/" in mode:
        cat, dungeon = mode.split("/", 1)
    else:
        # 基础目标副本：优先信调用方已解析好的 Training Category / Training Dungeon
        # （stamina_config_to_runtime 已把「日常筹备副本」等中文键解析进去），
        # 其次看显式非「培养目标」的中文「历练分类」+ 对应 <分类>副本 键。
        cat = str(src.get("Training Category") or "").strip()
        if not cat or cat == GOAL_TAB_TEXT:
            raw_zh_cat = str(src.get("历练分类") or "").strip()
            if raw_zh_cat in training_dungeons.TRAINING_CATEGORIES:
                cat = raw_zh_cat
        if not cat or cat == GOAL_TAB_TEXT or training_dungeons.get_category(cat) is None:
            cat = "日常筹备"
        zh_key = {
            "日常筹备": "日常筹备副本",
            "潜质探索": "潜质探索副本",
            "行装整顿": "行装整顿副本",
            "手法积累": "手法积累副本",
            "重案回顾": "重案回顾副本",
        }.get(cat, "")
        zh_dungeon = str(src.get(zh_key) or "").strip() if zh_key else ""
        dungeon = zh_dungeon
        if not dungeon or training_dungeons.validate_selection(cat, dungeon):
            dungeon = str(src.get("Training Dungeon") or "").strip()
        if not dungeon or training_dungeons.validate_selection(cat, dungeon):
            dungeon = training_dungeons.dungeon_names(cat)[0]
    fb["Training Category"] = cat
    fb["Training Dungeon"] = dungeon
    # 清掉中文「历练分类/队列」键，避免下游函数优先读中文旧键盖过上面的兜底分类/队列设置
    fb.pop("历练分类", None)
    fb.pop("多副本队列", None)
    if "/" in mode:
        fb["Training Queue"] = ""
    fb["Training Follow Goal"] = False

    if not _truthy(fb.get("Training Drain All", False)):
        if remaining_runs is not None:
            fb["Training Max Runs"] = max(1, int(remaining_runs))
        if remaining_budget is not None:
            fb["Training Stamina Budget"] = max(0, int(remaining_budget))
    return fb, ""


def config_follow_goal(config) -> bool:
    """判断是否启用跟随「培养目标」刷本模式。"""
    data = config if isinstance(config, dict) else {}
    if _truthy(data.get(CONFIG_FOLLOW_GOAL, False)):
        return True
    if str(data.get("Training Category") or "").strip() == GOAL_TAB_TEXT:
        return True
    if str(data.get("历练分类") or "").strip() == GOAL_TAB_TEXT:
        return True
    return False


def config_goal_scope(config) -> str:
    data = config if isinstance(config, dict) else {}
    raw = data.get(CONFIG_GOAL_SCOPE)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raw = data.get("培养目标材料范围", GOAL_SCOPE_ALL)
    return normalize_goal_scope(raw)


def parse_text_list(raw, default) -> tuple[str, ...]:
    if raw is None:
        return tuple(default)
    if isinstance(raw, (list, tuple, set)):
        items = [str(item).strip() for item in raw if str(item).strip()]
        return tuple(items) if items else tuple(default)
    text = str(raw).strip()
    if not text:
        return tuple(default)
    items = [part.strip() for part in text.replace("，", ",").split(",") if part.strip()]
    return tuple(items) if items else tuple(default)


def infer_dungeon_from_texts(texts) -> tuple[str, str, bool]:
    """按 OCR 文案推断 (category, dungeon, weekly)；优先级：副本名 > 副标题 > 分类名/材料名。"""
    normalized_items = [_normalize_text(item) for item in (texts or ()) if _normalize_text(item)]
    if not normalized_items:
        return "", "", False

    # 1. 副本名（最长优先避免子串冲突）
    dungeon_candidates = []
    for category in training_dungeons.CATEGORY_ORDER:
        for item in training_dungeons.dungeons_in(category):
            name = item["name"]
            dungeon_candidates.append((len(name), category, name, _normalize_text(name)))
    dungeon_candidates.sort(key=lambda row: row[0], reverse=True)
    for _, category, name, needle in dungeon_candidates:
        if any(needle in text for text in normalized_items):
            return category, name, training_dungeons.is_weekly(category)

    # 2. 副标题（非空，最长优先）
    subtitle_candidates = []
    for category in training_dungeons.CATEGORY_ORDER:
        for item in training_dungeons.dungeons_in(category):
            subtitle = str(item.get("subtitle") or "").strip()
            if subtitle:
                subtitle_candidates.append(
                    (len(subtitle), category, item["name"], _normalize_text(subtitle))
                )
    subtitle_candidates.sort(key=lambda row: row[0], reverse=True)
    for _, category, name, needle in subtitle_candidates:
        if any(needle in text for text in normalized_items):
            return category, name, training_dungeons.is_weekly(category)

    # 3. 分类名或分类 material 文本
    cat_candidates = []
    for category in training_dungeons.CATEGORY_ORDER:
        data = training_dungeons.get_category(category) or {}
        cat_candidates.append((len(category), category, _normalize_text(category)))
        material = str(data.get("material") or "").strip()
        if material:
            cat_candidates.append((len(material), category, _normalize_text(material)))
    cat_candidates.sort(key=lambda row: row[0], reverse=True)
    for _, category, needle in cat_candidates:
        if any(needle in text for text in normalized_items):
            return category, "", training_dungeons.is_weekly(category)

    return "", "", False


def _parse_int(raw: str) -> int:
    return int(str(raw).replace(",", "").replace("，", ""))


def parse_material_progress(texts) -> Optional[tuple[int, int]]:
    """解析卡片内唯一明确的进度分数 owned/needed；冲突或缺失返回 None。"""
    readings = set()
    for item in texts or ():
        clean = _normalize_text(item).replace("／", "/")
        for match in _PROGRESS_RE.finditer(clean):
            owned = _parse_int(match.group(1))
            needed = _parse_int(match.group(2))
            if needed > 0 and owned >= 0:
                readings.add((owned, needed))
    if len(readings) != 1:
        return None
    return readings.pop()


def _pick_label(dungeon: str, texts, completed_tokens, index: int) -> str:
    if dungeon:
        return dungeon
    for item in texts:
        clean = str(item or "").strip()
        norm = _normalize_text(clean)
        if not norm:
            continue
        if _PURE_NUMBER_RE.match(clean):
            continue
        if _PROGRESS_RE.search(norm.replace("／", "/")):
            continue
        if any(token in norm for token in completed_tokens):
            continue
        return clean
    return f"培养目标#{index}"


def _sort_go_boxes(go_boxes, height: float) -> list:
    if not go_boxes:
        return []
    row_tol = max(12.0, 0.06 * float(height))
    ordered = sorted(go_boxes, key=lambda b: (_box_center(b)[1], _box_center(b)[0]))
    rows: list[list] = []
    for box in ordered:
        _, cy = _box_center(box)
        if rows:
            ref_cy = _box_center(rows[-1][0])[1]
            if abs(cy - ref_cy) <= row_tol:
                rows[-1].append(box)
                continue
        rows.append([box])
    result = []
    for row in rows:
        row.sort(key=lambda b: _box_center(b)[0])
        result.extend(row)
    return result


def parse_goal_overview(
    boxes,
    frame_size,
    *,
    go_text: str = GOAL_GO_TEXT,
    empty_texts=GOAL_EMPTY_TEXTS,
    completed_texts=GOAL_COMPLETED_TEXTS,
    left_ratio: float = DEFAULT_GOAL_LEFT_RATIO,
    top_ratio: float = DEFAULT_GOAL_TOP_RATIO,
) -> GoalOverview:
    """解析历练「培养目标」总览页 OCR 结果。"""
    if not boxes or not frame_size:
        return GoalOverview(state="unreadable", reason="缺少 OCR 识别框或画面尺寸")
    width, height = float(frame_size[0]), float(frame_size[1])
    if width <= 0 or height <= 0:
        return GoalOverview(state="unreadable", reason="无效画面尺寸")

    min_x = float(left_ratio) * width
    min_y = float(top_ratio) * height
    chrome_needles = {_normalize_text(item) for item in GOAL_CHROME_TEXTS if _normalize_text(item)}
    content_boxes = []
    for box in boxes:
        if not hasattr(box, "x") or not hasattr(box, "y"):
            continue
        cx, cy = _box_center(box)
        if cx >= min_x and cy >= min_y:
            if _normalize_text(_box_text(box)) in chrome_needles:
                continue
            content_boxes.append(box)

    if not content_boxes:
        return GoalOverview(state="unreadable", reason="培养目标内容区未识别到任何文字")

    go_needle = _normalize_text(go_text)
    empty_needles = tuple(_normalize_text(t) for t in empty_texts if _normalize_text(t))
    completed_needles = tuple(_normalize_text(t) for t in completed_texts if _normalize_text(t))

    content_norms = [_normalize_text(_box_text(b)) for b in content_boxes]
    empty_matched = any(
        needle in text for needle in empty_needles for text in content_norms
    )
    go_boxes = [
        b for b in content_boxes if _normalize_text(_box_text(b)) == go_needle
    ]

    if not go_boxes:
        if empty_matched:
            return GoalOverview(
                state="empty",
                entries=(),
                actionable=(),
                empty_matched=True,
                reason="当前暂无培养目标",
            )
        has_completed_word = any(
            needle in text for needle in completed_needles for text in content_norms
        )
        progresses = []
        for b in content_boxes:
            clean = _normalize_text(_box_text(b)).replace("／", "/")
            for match in _PROGRESS_RE.finditer(clean):
                owned = _parse_int(match.group(1))
                needed = _parse_int(match.group(2))
                if needed > 0 and owned >= 0:
                    progresses.append((owned, needed))
        all_progress_done = bool(progresses) and all(o >= n for o, n in progresses)
        if has_completed_word or all_progress_done:
            return GoalOverview(
                state="completed",
                entries=(),
                actionable=(),
                empty_matched=False,
                reason="培养目标材料已全部达成",
            )
        return GoalOverview(
            state="unreadable",
            entries=(),
            actionable=(),
            empty_matched=False,
            reason="培养目标内容区未识别到「%s」按钮、空态或已达成标记" % go_text,
        )

    sorted_goes = _sort_go_boxes(go_boxes, height)
    go_ids = {id(b) for b in sorted_goes}
    assigned: dict[int, list] = {idx: [] for idx in range(len(sorted_goes))}

    for box in content_boxes:
        if id(box) in go_ids:
            continue
        cx, cy = _box_center(box)
        best_idx = None
        best_dist = None
        for idx, go_box in enumerate(sorted_goes):
            gx, gy = _box_center(go_box)
            dx = cx - gx
            dy = cy - gy
            # 横向行布局：文字在「前往」左侧同一行附近
            in_row = (abs(dy) <= 0.08 * height) and (cx <= gx + 0.08 * width)
            # 卡片网格布局：文字在「前往」上方卡片范围内
            in_card = (abs(dx) <= 0.16 * width) and (-0.22 * height <= dy <= 0.05 * height)
            if not (in_row or in_card):
                continue
            norm_dist = abs(dx) / width + abs(dy) / height
            if best_dist is None or norm_dist < best_dist:
                best_dist = norm_dist
                best_idx = idx
        if best_idx is not None:
            assigned[best_idx].append(box)

    entries = []
    for idx, go_box in enumerate(sorted_goes, start=1):
        neighbor_boxes = assigned[idx - 1]
        neighbor_boxes.sort(key=lambda b: (_box_center(b)[1], _box_center(b)[0]))
        texts = tuple(_box_text(b) for b in neighbor_boxes if _box_text(b))
        category, dungeon, weekly = infer_dungeon_from_texts(texts)
        progress = parse_material_progress(texts)
        owned, needed = progress if progress is not None else (None, None)
        norms = [_normalize_text(t) for t in texts]
        completed_by_word = any(
            needle in norm for needle in completed_needles for norm in norms
        )
        completed_by_progress = owned is not None and needed is not None and owned >= needed
        completed = bool(completed_by_word or completed_by_progress)
        non_stamina = bool(
            not category
            and not dungeon
            and any(
                _normalize_text(kw) in norm
                for kw in NON_STAMINA_KEYWORDS
                for norm in norms
            )
        )
        if weekly:
            unit_cost = 60
        elif category and dungeon:
            unit_cost = training_dungeons.training_cost(category, dungeon)
        else:
            unit_cost = 30
        label = _pick_label(dungeon, texts, completed_needles, idx)
        entries.append(GoalEntry(
            index=idx,
            go_box=go_box,
            label=label,
            category=category,
            dungeon=dungeon,
            owned=owned,
            needed=needed,
            completed=completed,
            weekly=weekly,
            non_stamina=non_stamina,
            unit_cost=unit_cost,
            texts=texts,
        ))

    entries_tuple = tuple(entries)
    actionable = tuple(item for item in entries_tuple if not item.completed)
    if not actionable:
        return GoalOverview(
            state="completed",
            entries=entries_tuple,
            actionable=(),
            empty_matched=False,
            reason="培养目标所有可见条目均已达成",
        )
    return GoalOverview(
        state="ready",
        entries=entries_tuple,
        actionable=actionable,
        empty_matched=False,
        reason="",
    )


def select_goal_entry(
    overview: GoalOverview,
    *,
    scope: str = GOAL_SCOPE_ALL,
    multiplier_mode: str = "single",
    skip_weekly_exhausted: bool = False,
    skip_non_stamina: bool = True,
    excluded_keys=(),
) -> tuple[Optional[GoalEntry], str]:
    """按范围/倍率/周本状态从培养目标总览中挑出首个可刷条目。"""
    if overview is None:
        return None, "未读取到培养目标总览"
    if overview.state == "empty":
        return None, overview.reason or "当前暂无培养目标"
    if overview.state == "completed":
        return None, overview.reason or "培养目标材料已全部达成"
    if overview.state != "ready":
        return None, overview.reason or "培养目标页面无法识别"

    resolved_scope = normalize_goal_scope(scope)
    excluded = set(excluded_keys or ())
    mode = str(multiplier_mode or "single").strip().lower()
    skip_reasons = []

    for entry in overview.actionable:
        if entry.key in excluded or (entry.dungeon and entry.dungeon in excluded):
            skip_reasons.append("已跳过 %s" % entry.label)
            continue
        if skip_non_stamina and getattr(entry, "non_stamina", False):
            skip_reasons.append("跳过不消耗体力的获取途径 %s" % entry.label)
            continue
        if resolved_scope == GOAL_SCOPE_SKIP_WEEKLY:
            if entry.weekly:
                skip_reasons.append("按范围跳过周本 %s" % entry.label)
                continue
        elif resolved_scope != GOAL_SCOPE_ALL:
            if entry.category != resolved_scope:
                skip_reasons.append(
                    "%s 不属于范围「%s」" % (entry.label, resolved_scope)
                )
                continue
        if skip_weekly_exhausted and entry.weekly:
            skip_reasons.append("周本 %s 本周奖励次数已用完" % entry.label)
            continue
        if mode == "double" and entry.weekly:
            skip_reasons.append("双倍模式跳过周本 %s（周本仅单倍）" % entry.label)
            continue
        return entry, ""

    if skip_reasons:
        return None, "培养目标无符合条件的可刷条目（%s）" % "；".join(skip_reasons)
    return None, "培养目标没有可刷取的未达成材料"
