"""一键派遣判定规则（纯逻辑；不抓帧、不点击、离线可测）。

未实机验证（offline/planned）：本仓库没有城市地产协助页/协助报告/协助编队实机截图或模板；
行为口径参考 Els00Qan/ok-sp daily.py estate()、daily_vision.py estate_action/estate_roster/
estate_choice 与 ok-spa 文档：
- 城市地产页先领左上「当前可领取」→ 右侧「协助」入口；
- 「协助报告」出现金色「一键协助」时点击；看到「召回」直接跳过（已在协助中）；
- 无快捷按钮且空闲计数 0/1 时，在角色列表按上到下/左到右选两名明确空闲角色并确认 12 小时协助；
- 页面出现「购买/支付/花费/加速/扣除/消耗/补充/兑换/付费/解锁/刷新/提前结束」等风险文案时不确认；
- 完成后核对「召回/协助中」状态（且不再显示快捷协助/开始按钮），不点击「召回」。
本模块只根据 OCR 文本条目分类/选择，不含坐标；文案由任务层配置为 DispatchLabels 传入。
"""

from dataclasses import dataclass
import re

# 参考 daily_vision.estate_choice / estate_action 的按钮文案集合（未在本仓库实机验证）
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
IDLE_COUNT_PATTERN = re.compile(r"(?<!\d)0[/／][1-9]\d*(?!\d)")


@dataclass(frozen=True)
class DispatchLabels:
    """一键派遣页面的可配置文案集合（任务层从配置构造）。"""

    estate_title: str = "城市地产"
    assist_entry: str = "协助"
    assist_report: str = "协助报告"
    assist_team: str = "协助编队"
    assist_overview: str = "协助总览"
    quick_texts: tuple = REPEAT_TEXTS
    collect_texts: tuple = COLLECT_TEXTS
    recall_text: str = "召回"
    busy_texts: tuple = ("协助中", "派遣中", "协助进行中")
    available_texts: tuple = ("空闲",)
    begin_texts: tuple = ("开始协助", "确认协助", "开始派遣", "确认")
    duration_text: str = "12小时"
    reward_text: str = "已获得"
    dismiss_text: str = "点击空白区域关闭"
    income_texts: tuple = ("当前可领取", "已达上限")
    cost_keywords: tuple = COST_KEYWORDS
    empty_texts: tuple = ("暂无地标建筑",)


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


def classify_page(items, labels):
    """按 OCR 文本分类页面：reward / assist_report / assist_team / assist_list / estate_city / unknown。"""

    texts = [item_text(item) for item in items or ()]
    joined = "".join(texts)
    if has_reward_overlay(items, labels):
        return "reward"
    report = normalize_ocr(labels.assist_report)
    if report and report in joined:
        return "assist_report"
    team = normalize_ocr(labels.assist_team)
    if team and team in joined:
        return "assist_team"
    overview = normalize_ocr(labels.assist_overview)
    if (overview and overview in joined) or has_idle_count(items):
        return "assist_list"
    estate = normalize_ocr(labels.estate_title)
    if estate and estate in joined:
        return "estate_city"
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


def plan_roster(items, labels, needed=2, row_tolerance=40.0):
    """角色列表选人规划：按上到下、左到右选 needed 名空闲角色 + 找确认按钮。"""

    begin, reason = confirm_begin_box(items, labels)
    if begin is None:
        return RosterPlan(reason=reason)
    available = {normalize_ocr(text) for text in labels.available_texts if normalize_ocr(text)}
    if not available:
        return RosterPlan(reason="未配置空闲角色文案")
    candidates = [item for item in items or () if item_text(item) in available]
    tolerance = max(1.0, float(row_tolerance))
    candidates.sort(key=lambda item: (int(round(float(getattr(item, "y", 0.0)) / tolerance)),
                                      float(getattr(item, "x", 0.0))))
    if len(candidates) < int(needed):
        return RosterPlan(reason="仅识别到 %d 名空闲角色，不足 %d 名，未确认"
                          % (len(candidates), int(needed)))
    return RosterPlan(picks=tuple(candidates[:int(needed)]), begin=begin, ok=True)


def verified_assisting(items, labels):
    """核对协助中状态：识别到「召回/协助中」，且页面不再显示快捷协助或开始按钮。"""

    if not is_assisting(items, labels):
        return False
    if find_button(items, labels.quick_texts) is not None:
        return False
    if find_button(items, labels.begin_texts) is not None:
        return False
    return True
