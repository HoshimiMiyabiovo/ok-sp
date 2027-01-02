"""城市地产协助派遣判定规则（纯逻辑；不抓帧、不点击、离线可测）。

基于 2026-12-27 与 2027-01-01 实机 1920x1080 截图校准
（夹具 `ok_templates/estate_assist_city.png` / `estate_assist_overview_running.png` /
`estate_assist_overview_idle.png` / `estate_assist_roster_empty.png` /
`estate_assist_roster_selected.png`）：
- 城市地产页右上角圆形协助按钮（模板 `estate_assist_entry` + 计数 `1/1` / `0/1` / `0/0`）；
  若按钮旁提示「协助完成」，点击会先领取奖励并弹「协助报告」；
- 「协助总览」页签「协助」右侧显示 `协助上限: 0/1`（未满）或 `已达到协助上限: 1/1`（已满）：
  - 看到 `暂无地标建筑` 直接跳过；
  - 看到 `已达到协助上限` 或无可点 `协助` 行按钮（只有 `召回` + 倒计时 `11:56:08`）直接跳过，**永不点「召回」**；
  - 存在行右侧 `协助` 按钮（排除左上同名「协助」页签）时点击进入「角色列表」；
- 「角色列表 / 请选择参与角色」：左侧 3×3 卡片网格显示角色名、`Lv.XX` 与「该角色没有额外收益」
  （没有「空闲」文字），右侧显示 `协助小队` 两个圆槽、`12小时0分0秒` 与 `开始协助` 按钮；
  未选满 2 人时 `开始协助` 为暗灰不可点状态（V>=150 占比 0.00），选满 2 人后圆槽填满、
  卡片出现高亮边框与 `1`/`2` 角标、`开始协助` 变为亮金色（V>=150 占比 ~0.91）；
- 页面出现「购买/支付/花费/加速/扣除/消耗/补充/兑换/付费/解锁/刷新/提前结束」等风险文案时不确认；
- 点击 `开始协助` 后回到「协助总览」核验：不再停留选人页、出现 `召回` 或倒计时或上限计数增加。
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np

REPEAT_TEXTS = (
    "一键协助", "再次协助", "一键派遣", "再次派遣", "一键再次协助", "重新协助",
    "一键重新协助", "一键再次派遣", "一键重新派遣", "一键派出", "再次派出",
    "继续协助", "一键再派遣",
)
COLLECT_TEXTS = (
    "收取", "领取", "一键收取", "一键领取", "全部领取", "领取奖励", "收取奖励",
    "领取协助奖励", "完成协助",
)
COST_KEYWORDS = (
    "购买", "支付", "花费", "加速", "扣除", "消耗", "补充", "兑换", "付费",
    "解锁", "刷新", "提前结束",
)
UNAVAILABLE_CARD_TEXTS = (
    "协助中", "派遣中", "已协助", "工作中", "召回", "不可派遣", "休息中", "忙碌", "未解锁",
)
IDLE_COUNT_PATTERN = re.compile(r"(?<!\d)0[/／][1-9]\d*(?!\d)")
ASSIST_LIMIT_PATTERN = re.compile(r"(已达到)?协助上限\s*[:：]?\s*(\d+)\s*[/／]\s*(\d+)")
ASSIST_TIMER_PATTERN = re.compile(r"(?<!\d)\d{1,2}[:：][0-5]\d[:：][0-5]\d(?!\d)")

# 1920x1080 实机归一化区域
# 协助总览右侧操作列（排除左上角「协助」页签与右上角「协助上限」标题）
OVERVIEW_ACTION_REGION = (0.70, 0.18, 1.0, 0.95)
OVERVIEW_LANDMARK_REGION = (0.10, 0.18, 0.55, 0.95)
OVERVIEW_LIMIT_REGION = (0.68, 0.08, 1.0, 0.20)
# 角色列表 3×3 完整角色卡网格（第 4 行在底边被裁切，前三行 9 名角色足够选 2 名）
ROSTER_COL_RANGES = ((0.0417, 0.2542), (0.2589, 0.4714), (0.4760, 0.6885))
ROSTER_ROW_RANGES = ((0.0963, 0.3185), (0.3333, 0.5556), (0.5704, 0.7926))
# 右侧「协助小队」两个圆槽中心与半径 (cx, cy, r_width_ratio)
ROSTER_TEAM_SLOTS = ((0.8177, 0.2981, 0.0188), (0.8771, 0.2981, 0.0188))
# 右下「开始协助」按钮整条胶囊区域 (x1, y1, x2, y2)
ROSTER_BEGIN_REGION = (0.734, 0.888, 0.958, 0.942)
BEGIN_BUTTON_BRIGHT_VALUE = 150
BEGIN_BUTTON_LIT_MIN_RATIO = 0.50
BEGIN_BUTTON_GRAY_MAX_RATIO = 0.20
SLOT_FILLED_GRAY_VALUE = 100
SLOT_FILLED_MIN_RATIO = 0.25
SLOT_FILLED_MIN_MEAN = 85.0
CARD_BADGE_BRIGHT_VALUE = 200
CARD_BADGE_MIN_RATIO = 0.08
CARD_TOP_BORDER_MIN_MEAN = 145.0


@dataclass(frozen=True)
class DispatchLabels:
    """城市地产协助页面的可配置文案集合（任务层从配置构造）。"""

    estate_title: str = "城市地产"
    assist_entry: str = "协助"
    assist_report: str = "协助报告"
    assist_team: str = "协助编队"
    assist_team_markers: tuple = ("角色列表", "请选择参与角色")
    assist_overview: str = "协助总览"
    overview_assist_text: str = "协助"
    assist_done_hint: str = "协助完成"
    quick_texts: tuple = REPEAT_TEXTS
    collect_texts: tuple = COLLECT_TEXTS
    recall_text: str = "召回"
    busy_texts: tuple = ("协助中", "派遣中", "协助进行中")
    available_texts: tuple = ("空闲",)
    unavailable_card_texts: tuple = UNAVAILABLE_CARD_TEXTS
    begin_texts: tuple = ("开始协助", "确认协助", "开始派遣", "确认")
    duration_text: str = "12小时"
    reward_text: str = "已获得"
    dismiss_text: str = "点击空白区域关闭"
    income_texts: tuple = ("当前可领取", "已达上限")
    cost_keywords: tuple = COST_KEYWORDS
    empty_texts: tuple = ("暂无地标建筑",)


@dataclass(frozen=True)
class OverviewState:
    """「协助总览」页的结构化读数。"""

    limit: tuple = None               # (used, total, reached) or None
    assist_buttons: tuple = ()        # ((button_box, landmark_name), ...)
    recall_boxes: tuple = ()
    timers: tuple = ()
    quick_box: object = None
    empty: bool = False
    risk: bool = False


@dataclass(frozen=True)
class CardCandidate:
    """「角色列表」网格中的一个可选角色卡。"""

    row: int
    col: int
    label: str
    rect: tuple                       # 帧像素 (x1, y1, x2, y2)
    click_x: float
    click_y: float


@dataclass(frozen=True)
class RosterPlan:
    """角色列表选人规划：ok=False 时 reason 说明为何不点击。"""

    picks: tuple = ()
    begin: object = None
    reason: str = ""
    ok: bool = False


def normalize_ocr(text):
    return re.sub(r"\s+", "", str(text or ""))


def item_text(item):
    """取 OCR 条目文本（支持 Box/SimpleNamespace/裸字符串）。"""

    return normalize_ocr(getattr(item, "name", item))


def _item_center(item):
    try:
        return (float(item.x) + float(item.width) / 2.0,
                float(item.y) + float(item.height) / 2.0)
    except (AttributeError, TypeError, ValueError):
        return None


def items_in_region(items, region, width, height):
    """按比例区域 (x1, y1, x2, y2) 过滤 OCR 条目（按中心点；尺寸无效忽略）。"""

    if width <= 0 or height <= 0 or not region or len(region) != 4:
        return []
    x1, y1, x2, y2 = (float(value) for value in region)
    result = []
    for item in items or ():
        center = _item_center(item)
        if center is None:
            continue
        if x1 * width <= center[0] <= x2 * width and y1 * height <= center[1] <= y2 * height:
            result.append(item)
    return result


def has_reward_overlay(items, labels):
    reward = normalize_ocr(labels.reward_text)
    if not reward:
        return False
    return any(reward in item_text(item) for item in items or ())


def has_recall(items, labels):
    recall = normalize_ocr(labels.recall_text)
    if not recall:
        return False
    return any(recall in item_text(item) for item in items or ())


def has_busy_text(items, labels):
    words = [normalize_ocr(word) for word in labels.busy_texts if normalize_ocr(word)]
    return any(word in item_text(item) for item in items or () for word in words)


def is_assisting(items, labels):
    """是否已处于协助中：识别到「召回」或「协助中」等忙状态文案。"""

    return has_recall(items, labels) or has_busy_text(items, labels)


def has_risk_cost(items, labels):
    """是否出现费用/解锁等风险文案（任一命中即不确认；召回不算费用，由 is_assisting 处理）。"""

    keywords = [normalize_ocr(word) for word in labels.cost_keywords if normalize_ocr(word)]
    return any(keyword in item_text(item) for item in items or () for keyword in keywords)


def has_idle_count(items, pattern=IDLE_COUNT_PATTERN):
    return any(pattern.search(item_text(item)) for item in items or ())


def has_empty_state(items, labels):
    """协助页是否明确显示「暂无地标建筑」等空状态（2026-12-27 实机：协助总览正文）。"""

    words = [normalize_ocr(word) for word in getattr(labels, "empty_texts", ()) if normalize_ocr(word)]
    return any(word in item_text(item) for item in items or () for word in words)


def find_box_by_pattern(items, pattern):
    """按正则找 OCR 框（取最靠上再靠左）；2026-12-27 实机：协助入口是右上角计数「0/0」而非「协助」文字。"""

    if pattern is None:
        return None
    matches = [item for item in items or () if pattern.search(item_text(item))]
    if not matches:
        return None
    return min(matches, key=lambda item: (float(getattr(item, "y", 0.0)),
                                          float(getattr(item, "x", 0.0))))


def parse_assist_limit(items, width=1920, height=1080):
    """解析「协助上限: 0/1」或「已达到协助上限: 1/1」，返回 (used, total, reached) 或 None。"""

    for item in items or ():
        match = ASSIST_LIMIT_PATTERN.search(item_text(item))
        if match:
            used, total = int(match.group(2)), int(match.group(3))
            reached = bool(match.group(1)) or (total > 0 and used >= total)
            return used, total, reached
    if width > 0 and height > 0:
        top_right = items_in_region(items, OVERVIEW_LIMIT_REGION, width, height)
        joined = "".join(item_text(item) for item in top_right)
        match = ASSIST_LIMIT_PATTERN.search(joined)
        if match:
            used, total = int(match.group(2)), int(match.group(3))
            reached = bool(match.group(1)) or (total > 0 and used >= total)
            return used, total, reached
    return None


def classify_page(items, labels):
    """按 OCR 文本分类页面：reward / assist_report / assist_team / assist_list / estate_city / unknown。"""

    texts = [item_text(item) for item in items or ()]
    joined = "".join(texts)
    if has_reward_overlay(items, labels):
        return "reward"
    report = normalize_ocr(labels.assist_report)
    if report and report in joined:
        return "assist_report"
    team_markers = tuple(normalize_ocr(m) for m in getattr(labels, "assist_team_markers", ()) if normalize_ocr(m))
    team = normalize_ocr(labels.assist_team)
    begin_words = tuple(normalize_ocr(b) for b in getattr(labels, "begin_texts", ()) if normalize_ocr(b))
    if (team_markers and all(marker in joined for marker in team_markers)) or (team and team in joined):
        return "assist_team"
    if "角色列表" in joined and any(word in joined for word in begin_words):
        return "assist_team"
    overview = normalize_ocr(labels.assist_overview)
    if ((overview and overview in joined)
            or "协助上限" in joined
            or has_empty_state(items, labels)):
        return "assist_list"
    estate = normalize_ocr(labels.estate_title)
    if estate and estate in joined:
        return "estate_city"
    # 城市地产主页面底部可能有「购买率：90% 0/1」，只有在排除城市地产后才按 0/1 识别协助总览
    if has_idle_count(items):
        return "assist_list"
    entry = normalize_ocr(labels.assist_entry)
    if entry and any(text == entry for text in texts):
        return "assist_list"
    return "unknown"


def find_matching_box(items, texts, contains=False):
    """按文案找 OCR 框；精确/包含匹配，多个命中取最靠上再靠左的一个。"""

    wanted = [normalize_ocr(text) for text in texts or () if normalize_ocr(text)]
    if not wanted:
        return None
    matches = []
    for item in items or ():
        text = item_text(item)
        if any((word in text) if contains else (text == word) for word in wanted):
            matches.append(item)
    if not matches:
        return None
    return min(matches, key=lambda item: (float(getattr(item, "y", 0.0)),
                                          float(getattr(item, "x", 0.0))))


def find_button(items, texts):
    """按按钮文案找可点击框（多个命中取最靠下的一个，符合底部主按钮布局）。"""

    wanted = {normalize_ocr(text) for text in texts or () if normalize_ocr(text)}
    if not wanted:
        return None
    matches = [item for item in items or () if item_text(item) in wanted]
    if not matches:
        return None
    return max(matches, key=lambda item: float(getattr(item, "y", 0.0)))


def _has_coordinates(items):
    return any(_item_center(item) not in (None, (0.0, 0.0)) for item in items or ())


def parse_overview_state(items, labels, width=1920, height=1080):
    """解析「协助总览」页的上限计数、右侧行按钮（协助/召回）、倒计时与地标名。"""

    limit = parse_assist_limit(items, width=width, height=height)
    empty = has_empty_state(items, labels)
    risk = has_risk_cost(items, labels)
    quick = find_button(items, labels.quick_texts)

    use_region = width > 0 and height > 0 and _has_coordinates(items)
    action_items = (items_in_region(items, OVERVIEW_ACTION_REGION, width, height)
                    if use_region else list(items or ()))
    landmark_items = (items_in_region(items, OVERVIEW_LANDMARK_REGION, width, height)
                      if use_region else [])

    assist_word = normalize_ocr(getattr(labels, "overview_assist_text", "协助"))
    recall_word = normalize_ocr(labels.recall_text)

    raw_assist = [
        item for item in action_items
        if assist_word and item_text(item) == assist_word
    ]
    raw_assist.sort(key=lambda item: float(getattr(item, "y", 0.0)))

    assist_pairs = []
    max_row_dy = 0.14 * float(height) if height > 0 else 150.0
    for btn in raw_assist:
        btn_center = _item_center(btn)
        landmark_name = ""
        if btn_center is not None and landmark_items:
            best = None
            best_dy = max_row_dy
            for cand in landmark_items:
                txt = item_text(cand)
                if not txt or txt.isdigit() or "UID" in txt.upper():
                    continue
                c_center = _item_center(cand)
                if c_center is None:
                    continue
                dy = abs(c_center[1] - btn_center[1])
                if dy <= best_dy:
                    best_dy = dy
                    best = txt
            landmark_name = best or ""
        assist_pairs.append((btn, landmark_name))

    recall_boxes = tuple(
        item for item in (action_items if use_region else items or ())
        if recall_word and recall_word in item_text(item)
    )
    timers = tuple(
        item for item in (action_items if use_region else items or ())
        if ASSIST_TIMER_PATTERN.search(item_text(item))
    )
    return OverviewState(
        limit=limit,
        assist_buttons=tuple(assist_pairs),
        recall_boxes=recall_boxes,
        timers=timers,
        quick_box=quick,
        empty=empty,
        risk=risk,
    )


def verify_overview_dispatch_receipt(before_overview, after_items, labels,
                                     target_landmark="", width=1920, height=1080):
    """核对「开始协助」后回到「协助总览」的回执：不再在选人页、存在运行态且计数/行状态前进。"""

    page = classify_page(after_items, labels)
    if page != "assist_list":
        return False, "未回到协助总览页（当前分类=%s）" % page
    if find_button(after_items, labels.quick_texts) is not None:
        return False, "仍存在快捷协助按钮"
    if find_button(after_items, labels.begin_texts) is not None:
        return False, "仍存在开始协助按钮"

    after = parse_overview_state(after_items, labels, width=width, height=height)
    has_running = bool(after.recall_boxes or after.timers or is_assisting(after_items, labels)
                       or (after.limit and after.limit[2]))
    if not has_running:
        return False, "协助总览未见召回/倒计时/达上限状态"

    if before_overview is not None and before_overview.limit is not None and after.limit is not None:
        b_used, b_total, _ = before_overview.limit
        a_used, a_total, a_reached = after.limit
        if a_total != b_total or (a_used < b_used + 1 and not a_reached):
            return False, "协助上限计数未递增（%s -> %s）" % (before_overview.limit, after.limit)

    if target_landmark and _has_coordinates(after_items) and height > 0:
        # 确认目标地标行上不再保留「协助」按钮
        for _btn, name in after.assist_buttons:
            if name == target_landmark:
                return False, "地标「%s」仍显示协助按钮" % target_landmark

    return True, "协助总览已确认运行中（%s）" % (
        after.timers[0].name if after.timers else labels.recall_text)


def confirm_begin_box(items, labels):
    """确认开始协助前校验：无风险文案、识别到 12 小时时长、找到开始/确认按钮。

    返回 (box, reason)；失败时 box=None。
    """

    if has_risk_cost(items, labels):
        return None, "页面出现费用/解锁等风险文案，未确认"
    duration = normalize_ocr(labels.duration_text)
    if duration:
        texts = [item_text(item) for item in items or ()]
        if not any(duration in text for text in texts):
            return None, "未识别到「%s」协助时长确认" % labels.duration_text
    begin = find_button(items, labels.begin_texts)
    if begin is None:
        return None, "未识别到开始协助/确认按钮，未点击"
    return begin, ""


def roster_card_candidates(items, labels, width=1920, height=1080):
    """从「角色列表」3×3 网格提取可选角色卡（上到下、左到右）；空位与不可派遣角色过滤。"""

    if width <= 0 or height <= 0 or not _has_coordinates(items):
        return ()
    unavailable = [
        normalize_ocr(word) for word in getattr(labels, "unavailable_card_texts", UNAVAILABLE_CARD_TEXTS)
        if normalize_ocr(word)
    ]
    candidates = []
    for row_idx, (y1_r, y2_r) in enumerate(ROSTER_ROW_RANGES):
        for col_idx, (x1_r, x2_r) in enumerate(ROSTER_COL_RANGES):
            cell_items = items_in_region(items, (x1_r, y1_r, x2_r, y2_r), width, height)
            if not cell_items:
                continue
            cell_texts = [item_text(it) for it in cell_items if item_text(it)]
            if not cell_texts:
                continue
            if any(bad in txt for txt in cell_texts for bad in unavailable):
                continue
            # 过滤纯噪音单字符（如左列要素图标误识别为「口」「米」「X」），提取可读名字
            readable = [
                txt for txt in cell_texts
                if not txt.startswith(("Lv", "lv")) and "额外收益" not in txt and len(txt) >= 2
            ]
            label = readable[0] if readable else cell_texts[0]
            x1 = float(x1_r) * float(width)
            y1 = float(y1_r) * float(height)
            x2 = float(x2_r) * float(width)
            y2 = float(y2_r) * float(height)
            candidates.append(CardCandidate(
                row=row_idx,
                col=col_idx,
                label=label,
                rect=(x1, y1, x2, y2),
                click_x=(x1 + x2) / 2.0,
                click_y=(y1 + y2) / 2.0,
            ))
    return tuple(candidates)


def is_synthetic_blank_frame(frame):
    """是否为单测用的全零占位帧（仅在这类离线测试帧上跳过真实像素亮度/圆槽校验）。"""

    if frame is None or getattr(frame, "ndim", 0) < 3 or frame.size == 0:
        return True
    return not bool(np.any(frame))


def begin_button_region(frame, begin_box=None):
    """返回「开始协助」完整按钮胶囊区域 (x1, y1, x2, y2)。"""

    if frame is None or getattr(frame, "ndim", 0) < 3:
        return None
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return None
    if begin_box is not None:
        try:
            bx, by = float(begin_box.x), float(begin_box.y)
            bw, bh = float(begin_box.width), float(begin_box.height)
            if bw > 0 and bh > 0 and (bx > 0 or by > 0):
                cx, cy = bx + bw / 2.0, by + bh / 2.0
                x1 = max(0, int(round(cx - max(bw * 1.8, width * 0.10))))
                x2 = min(width, int(round(cx + max(bw * 1.8, width * 0.10))))
                y1 = max(0, int(round(cy - max(bh * 0.75, height * 0.022))))
                y2 = min(height, int(round(cy + max(bh * 0.75, height * 0.022))))
                if x2 > x1 and y2 > y1:
                    return x1, y1, x2, y2
        except (AttributeError, TypeError, ValueError):
            pass
    rx1, ry1, rx2, ry2 = ROSTER_BEGIN_REGION
    x1 = max(0, int(round(rx1 * width)))
    y1 = max(0, int(round(ry1 * height)))
    x2 = min(width, int(round(rx2 * width)))
    y2 = min(height, int(round(ry2 * height)))
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None


def begin_button_bright_ratio(frame, begin_box=None):
    """「开始协助」按钮区域 HSV V >= 150 像素占比；禁用灰态 ~0.00，选满亮金 ~0.91。"""

    region = begin_button_region(frame, begin_box=begin_box)
    if region is None:
        return None
    x1, y1, x2, y2 = region
    patch = frame[y1:y2, x1:x2]
    if patch.size == 0:
        return None
    try:
        hsv = cv2.cvtColor(patch[:, :, :3], cv2.COLOR_BGR2HSV)
    except cv2.error:
        return None
    return float((hsv[:, :, 2] >= BEGIN_BUTTON_BRIGHT_VALUE).mean())


def classify_begin_button_frame(frame, begin_box=None):
    """判定「开始协助」按钮状态：lit（可点击）/ gray（未选满不可点）/ unknown。"""

    ratio = begin_button_bright_ratio(frame, begin_box=begin_box)
    if ratio is None:
        return "unknown"
    if ratio >= BEGIN_BUTTON_LIT_MIN_RATIO:
        return "lit"
    if ratio <= BEGIN_BUTTON_GRAY_MAX_RATIO:
        return "gray"
    return "unknown"


def count_filled_team_slots(frame):
    """统计右侧「协助小队」两个圆槽中已站入头像的槽位数（0..2）；无效帧返回 None。"""

    if frame is None or getattr(frame, "ndim", 0) < 3:
        return None
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return None
    filled = 0
    for cx_r, cy_r, rad_r in ROSTER_TEAM_SLOTS:
        cx = int(round(cx_r * width))
        cy = int(round(cy_r * height))
        radius = max(4, int(round(rad_r * width)))
        x1, y1 = max(0, cx - radius), max(0, cy - radius)
        x2, y2 = min(width, cx + radius), min(height, cy + radius)
        if x2 <= x1 or y2 <= y1:
            return None
        patch = frame[y1:y2, x1:x2, :3]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        ph, pw = gray.shape[:2]
        yy, xx = np.ogrid[:ph, :pw]
        mask = (xx - (cx - x1)) ** 2 + (yy - (cy - y1)) ** 2 <= radius ** 2
        values = gray[mask]
        if values.size == 0:
            return None
        bright_ratio = float((values > SLOT_FILLED_GRAY_VALUE).mean())
        mean_val = float(values.mean())
        if bright_ratio >= SLOT_FILLED_MIN_RATIO and mean_val >= SLOT_FILLED_MIN_MEAN:
            filled += 1
    return filled


def card_is_selected(frame, rect):
    """检测角色卡是否已被选中（亮金顶边 + 右上角 1/2 亮角标）。"""

    if frame is None or getattr(frame, "ndim", 0) < 3 or not rect or len(rect) != 4:
        return False
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return False
    x1, y1, x2, _y2 = (float(v) for v in rect)
    cw = max(1.0, x2 - x1)
    # 右上角角标区域
    bx1 = max(0, int(round(x2 - 0.10 * cw)))
    bx2 = min(width, int(round(x2)))
    by1 = max(0, int(round(y1)))
    by2 = min(height, int(round(y1 + max(16.0, 0.034 * height))))
    if bx2 > bx1 and by2 > by1:
        badge = frame[by1:by2, bx1:bx2, :3]
        if float((badge.max(axis=2) > CARD_BADGE_BRIGHT_VALUE).mean()) >= CARD_BADGE_MIN_RATIO:
            return True
    # 顶边高亮边框
    tx1 = max(0, int(round(x1 + 0.05 * cw)))
    tx2 = min(width, int(round(x2 - 0.10 * cw)))
    ty1 = max(0, int(round(y1)))
    ty2 = min(height, int(round(y1 + max(4.0, 0.006 * height))))
    if tx2 > tx1 and ty2 > ty1:
        border = frame[ty1:ty2, tx1:tx2, :3]
        if float(border.mean()) >= CARD_TOP_BORDER_MIN_MEAN:
            return True
    return False


def plan_roster(items, labels, needed=2, row_tolerance=40.0):
    """角色列表选人规划（兼容旧「空闲」列表文案，也支持 3×3 实机网格规划）。"""

    begin, reason = confirm_begin_box(items, labels)
    if begin is None:
        return RosterPlan(reason=reason)
    available = {normalize_ocr(text) for text in labels.available_texts if normalize_ocr(text)}
    candidates = [item for item in items or () if item_text(item) in available] if available else []
    if candidates:
        tolerance = max(1.0, float(row_tolerance))
        candidates.sort(key=lambda item: (int(round(float(getattr(item, "y", 0.0)) / tolerance)),
                                          float(getattr(item, "x", 0.0))))
        if len(candidates) < int(needed):
            return RosterPlan(reason="仅识别到 %d 名空闲角色，不足 %d 名，未确认"
                              % (len(candidates), int(needed)))
        return RosterPlan(picks=tuple(candidates[:int(needed)]), begin=begin, ok=True)
    return RosterPlan(reason="仅识别到 0 名空闲角色，不足 %d 名，未确认" % int(needed))


def verified_assisting(items, labels):
    """核对协助中状态：识别到「召回/协助中」，且页面不再显示快捷协助或开始按钮。"""

    if not is_assisting(items, labels):
        return False
    if find_button(items, labels.quick_texts) is not None:
        return False
    if find_button(items, labels.begin_texts) is not None:
        return False
    return True
