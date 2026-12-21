"""希尔伯特旅馆判定规则（纯逻辑：不抓帧、不 OCR、不点击，离线可测）。

行为参考（只读，未复制代码/素材）：
- Els00Qan/ok-sp 的 hotel.py / hotel_route.py / 使用说明.md（该仓库无明确开源许可）：
  「登记入住 / 续订客房」与「终止并结算」同一行，入口只能按整词精确匹配；
  门标「普通战斗 / 困难战斗 / 首领战斗 / 补给商店 / 随机事件」；选卡页标题
  「纪念品选择 / 催化剂选择 / 礼宾卡选择」，最多确认 7 次（点中间卡片约 0.5s 后按 F）；
  结算页「退出」与「重新挑战」并存；返回主世界流程「退房离店」→「退出」；
  住宿激励独立预算默认 60 点（可设 120），优先双倍需预算与余额均够 120 点；
  商店 / 随机事件 / 教学停下交还手动。
- 本工程红线：以上文案与流程均未在当前工程实机取证，任务默认关闭；坐标 / 文案
  缺失或读数冲突时上层拒绝输入并取证失败，不猜坐标、不放宽判定。
"""

import re
from typing import Iterable, Optional, Sequence, Tuple

# 关卡与难度（任务要求可配置项；配置留空 = 沿用游戏当前选择）
LEVELS = ("辉煌岁月", "窃语与秘辛", "摩登时代")
DIFFICULTY_ROMANS = ("I", "II", "III", "IV", "V")
_DIFFICULTY_ALIASES = {
    "1": "I", "2": "II", "3": "III", "4": "IV", "5": "V",
    "Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V",
}
# 入口按钮（整词精确匹配；「终止并结算」等不可作为入口）
ENTRY_TEXTS = ("登记入住", "续订客房")
# 旅馆内交互提示与结算（参考文案，未实机取证）
START_PROMPT_TEXT = "开启战斗"
CHECKOUT_TEXT = "退房离店"
EXIT_TEXT = "退出"
REMATCH_TEXT = "重新挑战"
CLOSE_HINT_TEXTS = ("点击空白区域关闭", "点击空白处关闭")
GIFT_TITLES = ("获得礼宾卡", "获得纪念品")
CARD_TITLES = ("纪念品选择", "催化剂选择", "礼宾卡选择")
# 门标 → 类别。普通战斗优先；困难/首领作为可选战斗门；商店与随机事件停下交还手动。
DOOR_CAPTIONS = {
    "普通战斗": "normal",
    "困难战斗": "hard",
    "首领战斗": "final",
    "补给商店": "supply",
    "随机事件": "event",
}
DOOR_PRIORITY = ("normal", "hard", "final")
SHOP_TEXTS = ("商店", "补给商店", "补给商店出口")
MANUAL_STOP_TEXTS = ("随机事件", "教学")
LODGING_TEXTS = ("住宿激励",)
# 选卡：默认点中间卡片 → 约 0.5s → F，最多 7 次
CARD_PICK_DELAY_SEC = 0.5
CARD_CONFIRM_WAIT_SEC = 3.0
MAX_CARD_ROUNDS = 7
# 中间卡片的参考坐标（Els00Qan hotel_route.py 归一化 1280x720 的 (640,222)）。
# 当前工程未实机校准，可在配置里覆盖；配置留空时拒绝点击。
REFERENCE_CARD_POINT = (0.5, 222.0 / 720.0)
# 过门受阻后的重试（后退 + 侧移，左右交替），默认最多 2 次
DEFAULT_DOOR_MAX_RETRIES = 2
# 住宿激励（独立预算，按点计；单倍 60 点、双倍 120 点）
INCENTIVE_COST_SINGLE = 60
INCENTIVE_COST_DOUBLE = 120
INCENTIVE_BUDGET_OPTIONS = (60, 120)
INCENTIVE_DOUBLE_MULTIPLIER = 2
INCENTIVE_SINGLE_MULTIPLIER = 1


def normalize_text(text) -> str:
    """去掉所有空白（OCR 常在字间插空格），用于整词/包含比较。"""

    return re.sub(r"\s+", "", str(text or ""))


def normalize_texts(texts: Iterable) -> list:
    result = []
    for text in texts or ():
        value = normalize_text(text)
        if value:
            result.append(value)
    return result


def contains_any(texts, needles) -> bool:
    norm = normalize_texts(texts)
    targets = [normalize_text(n) for n in needles if normalize_text(n)]
    return any(target in text for text in norm for target in targets)


def exact_count(texts, target) -> int:
    wanted = normalize_text(target)
    if not wanted:
        return 0
    return sum(1 for text in normalize_texts(texts) if text == wanted)


def parse_fractions(texts) -> list:
    """提取 OCR 里的「a/b」进度（如击败计数 / 通关目标 8/8、12/12）。"""

    result = []
    for text in normalize_texts(texts):
        for match in re.finditer(r"(\d{1,2})/(\d{1,2})", text):
            a, b = int(match.group(1)), int(match.group(2))
            if b > 0 and 0 <= a <= b:
                result.append((a, b))
    return result


def classify_page(texts, extra_manual=()) -> str:
    """把一帧 OCR 文本归类为旅馆页面类型；不确定/冲突返回 manual 或 unknown。

    返回：notice / checkout / result / entry / cards / manual / incentive /
    doors / combat / unknown。上层只在明确页面类型上发输入。
    """

    norm = normalize_texts(texts)
    if not norm:
        return "unknown"
    if any(hint in text for text in norm for hint in CLOSE_HINT_TEXTS):
        return "notice"
    if any(title in text for text in norm for title in GIFT_TITLES):
        return "notice"
    if any(CHECKOUT_TEXT in text for text in norm):
        return "checkout"
    if any(text == EXIT_TEXT for text in norm) and any(text == REMATCH_TEXT for text in norm):
        return "result"
    if any(entry in norm for entry in ENTRY_TEXTS):
        return "entry"
    if any(title in norm for title in CARD_TITLES):
        return "cards"
    shop_tokens = [normalize_text(item) for item in SHOP_TEXTS if normalize_text(item)]
    if any(token in text for text in norm for token in shop_tokens):
        return "manual"
    manual_tokens = [normalize_text(item) for item in tuple(MANUAL_STOP_TEXTS) + tuple(extra_manual or ())
                     if normalize_text(item)]
    if any(token in text for text in norm for token in manual_tokens):
        return "manual"
    if any(normalize_text(item) in text for text in norm for item in LODGING_TEXTS):
        return "incentive"
    if any(label in text for text in norm for label in ("普通战斗", "困难战斗", "首领战斗")):
        return "doors"
    if any(START_PROMPT_TEXT in text for text in norm):
        return "combat"
    if any("手动结算" in text for text in norm):
        return "manual"
    return "unknown"


def normalize_level(value) -> Optional[str]:
    """规范化关卡配置；留空返回空串（沿用当前），非法返回 None。"""

    text = normalize_text(value)
    if not text:
        return ""
    return text if text in LEVELS else None


def normalize_difficulty(value) -> Optional[str]:
    """规范化难度配置（I-V / 1-5 / 全角罗马数字）；留空返回空串，非法返回 None。"""

    text = normalize_text(value).upper()
    if not text:
        return ""
    if text in DIFFICULTY_ROMANS:
        return text
    return _DIFFICULTY_ALIASES.get(text)


def level_choice_valid(texts, level) -> bool:
    """配置了关卡时，入住前页面 OCR 必须能核对到该关卡名。"""

    canonical = normalize_level(level)
    if canonical is None:
        return False
    if canonical == "":
        return True
    return any(canonical in text for text in normalize_texts(texts))


def difficulty_choice_valid(texts, difficulty) -> bool:
    """配置了难度时，入住前页面 OCR 必须能核对到独立罗马数字难度。"""

    canonical = normalize_difficulty(difficulty)
    if canonical is None:
        return False
    if canonical == "":
        return True
    pattern = re.compile(r"(?<![A-Z])" + re.escape(canonical) + r"(?![A-Z])")
    return any(pattern.search(text.upper()) for text in normalize_texts(texts))


def entry_choices(texts) -> list:
    norm = normalize_texts(texts)
    return [entry for entry in ENTRY_TEXTS if entry in norm]


def decide_entry(texts, preferred="") -> Tuple[Optional[str], str]:
    """选择入口按钮：精确整词；双入口并存且未配置偏好时返回 None 拒绝点击。"""

    preferred_norm = normalize_text(preferred)
    found = entry_choices(texts)
    if preferred_norm:
        if preferred_norm not in ENTRY_TEXTS:
            return None, "Hotel Entry Preference=%s 非法（只能留空/登记入住/续订客房）" % preferred
        if preferred_norm in found:
            return preferred_norm, ""
        return None, "未识别到指定入口「%s」" % preferred_norm
    if len(found) == 1:
        return found[0], ""
    if not found:
        return None, "未识别到入口「登记入住」或「续订客房」"
    return None, "同时识别到「登记入住」与「续订客房」，无法确定入口，未点击"


def team_decision(team, texts, option_text="") -> Tuple[Optional[str], str]:
    """沿用当前队伍（keep）或指定队伍（1/2/3）。

    指定队伍必须有已配置的选项文案并在页面 OCR 命中，才允许点击；
    选中态回执未实机取证，交给调用方按失败/人工核对口径处理。
    """

    raw = normalize_text(team).lower()
    if raw in ("", "keep", "沿用", "沿用当前"):
        return "keep", ""
    if raw not in ("1", "2", "3"):
        return None, "Hotel Team=%s 非法（keep 或 1/2/3）" % team
    option = normalize_text(option_text)
    if not option:
        return None, "指定队伍 %s 需要配置 Hotel Team Option Text（选项文案未实机取证）" % raw
    if any(option in text for text in normalize_texts(texts)):
        return "select", option
    return None, "未识别到指定队伍选项「%s」，未点击" % option_text


def card_page_title(texts) -> str:
    norm = normalize_texts(texts)
    for title in CARD_TITLES:
        if title in norm:
            return title
    return ""


def card_rounds_open(rounds, max_rounds=MAX_CARD_ROUNDS) -> bool:
    """是否还能再执行一轮「点中间卡片 → 约 0.5s → F」。"""

    try:
        rounds = int(rounds)
        max_rounds = int(max_rounds)
    except (TypeError, ValueError):
        return False
    return 0 <= rounds < max(0, min(max_rounds, MAX_CARD_ROUNDS))


def door_caption_kind(text) -> Optional[str]:
    value = normalize_text(text)
    for label, kind in DOOR_CAPTIONS.items():
        if value == label or label in value:
            return kind
    return None


def choose_door(texts) -> Tuple[Optional[str], str]:
    """在门标文案里优先选普通战斗，其次困难、首领；商店/随机事件不自动选。"""

    found = []
    for text in texts or ():
        kind = door_caption_kind(text)
        if kind:
            found.append(kind)
    if not found:
        return None, "未识别到门标（普通战斗/困难战斗/首领战斗）"
    for kind in DOOR_PRIORITY:
        if kind in found:
            return kind, ""
    return None, "可选门标仅含商店/随机事件，交还手动"


def approach_action(target_x, frame_width, deadzone_ratio=0.05) -> str:
    """根据目标门标横向位置给出转向指令：turn_left / turn_right / forward / unknown。"""

    try:
        width = float(frame_width)
        x = float(target_x)
    except (TypeError, ValueError):
        return "unknown"
    if width <= 0:
        return "unknown"
    deadzone = max(1.0, width * max(0.0, float(deadzone_ratio or 0.0)))
    diff = x - width / 2.0
    if diff < -deadzone:
        return "turn_left"
    if diff > deadzone:
        return "turn_right"
    return "forward"


def recovery_steps(retry_index) -> tuple:
    """被门挡住时的恢复动作：后退 + 左右交替侧移。retry_index<0 返回空。"""

    try:
        index = int(retry_index)
    except (TypeError, ValueError):
        return ()
    if index < 0:
        return ()
    return ("s", "a" if index % 2 == 0 else "d")


def result_page_ready(texts) -> bool:
    """旅馆结算页：必须同时识别到「退出」与「重新挑战」两个整词按钮。"""

    norm = normalize_texts(texts)
    return EXIT_TEXT in norm and REMATCH_TEXT in norm


# ---------------- 住宿激励 ----------------

def validate_incentive_budget(value) -> Optional[int]:
    """独立预算只接受 60 或 120 点（默认 60；非法返回 None）。"""

    try:
        amount = int(value)
    except (TypeError, ValueError):
        return None
    return amount if amount in INCENTIVE_BUDGET_OPTIONS else None


def parse_drop_list(raw) -> Optional[tuple]:
    """解析「可指定两种掉落」：留空返回 ()；否则必须恰为两个不同非空名称。"""

    if raw is None:
        return ()
    if isinstance(raw, (list, tuple)):
        items = [str(item).strip() for item in raw]
    else:
        items = [part.strip() for part in re.split(r"[,，、|;；]", str(raw))]
    items = [item for item in items if item]
    if not items:
        return ()
    if len(items) != 2:
        return None
    if normalize_text(items[0]) == normalize_text(items[1]):
        return None
    return tuple(items)


def incentive_decision(budget_left, balance, priority_double=True) -> Tuple[str, int, str]:
    """选出本次住宿激励领取倍率：claim+1/2 或 skip/unknown（不点击）。

    参考口径：优先双倍时，预算与余额均够 120 点才领双倍；否则预算与余额够 60
    点领单倍；余额读不清一律 unknown，不猜。
    """

    if budget_left is None:
        return "unknown", 0, "剩余预算未知"
    try:
        budget = int(budget_left)
    except (TypeError, ValueError):
        return "unknown", 0, "剩余预算非法"
    if budget < INCENTIVE_COST_SINGLE:
        return "skip", 0, "预算不足 %d 点" % INCENTIVE_COST_SINGLE
    if balance is None:
        return "unknown", 0, "余额读不清，无法核对可领倍率"
    try:
        balance_value = int(balance)
    except (TypeError, ValueError):
        return "unknown", 0, "余额读数非法"
    if balance_value < INCENTIVE_COST_SINGLE:
        return "skip", 0, "余额不足 %d 点" % INCENTIVE_COST_SINGLE
    if priority_double and budget >= INCENTIVE_COST_DOUBLE and balance_value >= INCENTIVE_COST_DOUBLE:
        return "claim", INCENTIVE_DOUBLE_MULTIPLIER, ""
    return "claim", INCENTIVE_SINGLE_MULTIPLIER, ""


def incentive_cost(multiplier) -> Optional[int]:
    try:
        value = int(multiplier)
    except (TypeError, ValueError):
        return None
    if value == INCENTIVE_SINGLE_MULTIPLIER:
        return INCENTIVE_COST_SINGLE
    if value == INCENTIVE_DOUBLE_MULTIPLIER:
        return INCENTIVE_COST_DOUBLE
    return None


def incentive_budget_after(budget_left, multiplier) -> Optional[int]:
    """提交领取前先按倍率扣预算；扣后为负返回 None（拒绝提交）。"""

    try:
        budget = int(budget_left)
    except (TypeError, ValueError):
        return None
    cost = incentive_cost(multiplier)
    if cost is None or budget < cost:
        return None
    return budget - cost


def incentive_selection_ok(texts, drops) -> bool:
    """指定了两种掉落时，入住前页面必须同时命中两项名称与「2/2」。"""

    if not drops:
        return True
    norm = normalize_texts(texts)
    if not all(any(normalize_text(drop) in text for text in norm) for drop in drops):
        return False
    return any("2/2" in text for text in norm)


def incentive_receipt_ok(after_texts, receipt_text) -> bool:
    """住宿激励回执：配置的回执文案必须出现；未配置一律视为无法核验。"""

    wanted = normalize_text(receipt_text)
    if not wanted:
        return False
    return any(wanted in text for text in normalize_texts(after_texts))
