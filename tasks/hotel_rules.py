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
from dataclasses import dataclass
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
# 门漂移对齐参数（比例转向 + 震荡阻尼 + 丢标重捕获）
DOOR_DEADZONE_RATIO = 0.04
DOOR_MIN_TURN_PIXELS = 30
DOOR_FULL_TURN_OFFSET_RATIO = 0.25
DOOR_REACQUIRE_MAX_TURNS = 3
# 推荐编队（默认 keep，不猜未实机取证的选中态回执）
RECOMMENDED_TEAM_TEXT = "推荐编队"
RECOMMENDED_TEAM_ALIASES = ("recommended", "推荐", "推荐编队", "一键推荐")
# 选卡策略（默认 middle 保持旧行为；keyword / roster 走按增益/阵容打分）
CARD_STRATEGIES = ("middle", "keyword", "roster")
DEFAULT_CARD_STRATEGY = "middle"
CARD_NEGATIVE_PENALTY_TERMS = (
    "降低生命", "减少生命", "扣除生命", "损失生命", "承受伤害提高",
    "受到伤害提高", "禁用", "无法使用", "负面",
)
CARD_SURVIVAL_TERMS = ("生命", "护盾", "治疗", "回复", "免伤", "减伤", "防御", "生存")
CARD_IMMEDIATE_TERMS = ("当前", "下一场", "立即", "开战", "本轮", "立刻")
# 阵容→增益关键词映射（与本工程内置角色/公开攻略标签对齐，未实机取证仅用于离线打分）
ROSTER_BUFF_PROFILES = {
    "侦探": ("重力", "势能", "弹药", "子弹", "长按", "蓄力", "暴击", "攻击", "绝技"),
    "detective": ("重力", "势能", "弹药", "子弹", "长按", "蓄力", "暴击", "攻击", "绝技"),
    "灰姑娘": ("燃烧", "灼烧", "淬火", "火", "绝技", "爆发", "攻击", "暴击"),
    "劳伦": ("击破", "韧性", "破韧", "战技", "连携", "攻击", "能量"),
    "lorin": ("击破", "韧性", "破韧", "战技", "连携", "攻击", "能量"),
    "阿芙": ("支援", "协同", "充能", "能量", "攻击", "暴击", "增伤"),
    "afu": ("支援", "协同", "充能", "能量", "攻击", "暴击", "增伤"),
    "考狄莱": ("护盾", "治疗", "回复", "生命", "防御", "免伤", "生存"),
    "cordelia": ("护盾", "治疗", "回复", "生命", "防御", "免伤", "生存"),
    "法索": ("充能", "能量", "绝技", "增伤", "支援", "冷却"),
    "firtho": ("充能", "能量", "绝技", "增伤", "支援", "冷却"),
    "馨西亚": ("爆发", "绝技", "暴击", "爆伤", "增伤", "攻击"),
    "馨西亚二世": ("爆发", "绝技", "暴击", "爆伤", "增伤", "攻击"),
    "cynthia_ii": ("爆发", "绝技", "暴击", "爆伤", "增伤", "攻击"),
}
# 战后找不到门续订 / 终局寻路 / 总超时（900 秒 = 15 分钟）
DEFAULT_RUN_TIMEOUT = 900
DEFAULT_NO_DOOR_TIMEOUT = 20
DEFAULT_MAX_POST_COMBAT_RENEWS = 1
DEFAULT_CHECKOUT_SCAN_MAX_TURNS = 12
DEFAULT_CHECKOUT_MAX_WALK_STEPS = 12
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


def parse_keyword_list(raw) -> tuple:
    """解析逗号/顿号/分号分隔的关键词列表，去空去重并保持顺序。"""

    if raw is None:
        return ()
    if isinstance(raw, (list, tuple)):
        parts = [str(item).strip() for item in raw]
    else:
        parts = [part.strip() for part in re.split(r"[,，、|;；]+", str(raw))]
    seen = set()
    result = []
    for part in parts:
        key = normalize_text(part)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(part)
    return tuple(result)


def parse_team_mode(team) -> Optional[str]:
    """规范化队伍模式：keep / recommended / 1 / 2 / 3；非法返回 None。"""

    raw = normalize_text(team).lower()
    if raw in ("", "keep", "沿用", "沿用当前"):
        return "keep"
    if raw in RECOMMENDED_TEAM_ALIASES:
        return "recommended"
    if raw in ("1", "2", "3"):
        return raw
    return None


def team_decision(team, texts, option_text="", recommended_text="") -> Tuple[Optional[str], str]:
    """沿用当前队伍（keep）、推荐编队（recommended）或指定队伍（1/2/3）。

    指定队伍必须有已配置的选项文案并在页面 OCR 命中；推荐编队同样需配置
    Hotel Recommended Team Text（或复用 Hotel Team Option Text）并在页面命中，
    未配置/未命中一律拒绝点击；选中态回执未实机取证，交给调用方按核验口径处理。
    """

    mode = parse_team_mode(team)
    if mode == "keep":
        return "keep", ""
    if mode is None:
        return None, "Hotel Team=%s 非法（keep / recommended / 1/2/3）" % team
    if mode == "recommended":
        label = normalize_text(recommended_text) or normalize_text(option_text)
        raw_label = str(recommended_text or option_text or "").strip()
        if not label:
            return None, (
                "推荐编队模式需要配置 Hotel Recommended Team Text"
                "（如「%s」，文案未实机取证）" % RECOMMENDED_TEAM_TEXT
            )
        if any(label in text for text in normalize_texts(texts)):
            return "recommended", label
        return None, "未识别到推荐编队按钮「%s」，未点击" % raw_label
    option = normalize_text(option_text)
    if not option:
        return None, "指定队伍 %s 需要配置 Hotel Team Option Text（选项文案未实机取证）" % mode
    if any(option in text for text in normalize_texts(texts)):
        return "select", option
    return None, "未识别到指定队伍选项「%s」，未点击" % option_text


def recommended_team_ready(texts, expected_members=()) -> bool:
    """推荐编队点击后的可选核验：若配置了预期成员名，须全部在 OCR 中命中。"""

    members = [normalize_text(m) for m in (expected_members or ()) if normalize_text(m)]
    if not members:
        return True
    norm = normalize_texts(texts)
    return all(any(member in text for text in norm) for member in members)


def card_page_title(texts) -> str:
    norm = normalize_texts(texts)
    for title in CARD_TITLES:
        if title in norm:
            return title
    return ""


def card_rounds_open(rounds, max_rounds=MAX_CARD_ROUNDS) -> bool:
    """是否还能再执行一轮「选卡 → 约 0.5s → F」。"""

    try:
        rounds = int(rounds)
        max_rounds = int(max_rounds)
    except (TypeError, ValueError):
        return False
    return 0 <= rounds < max(0, min(max_rounds, MAX_CARD_ROUNDS))


def normalize_card_strategy(value) -> Optional[str]:
    """规范化选卡策略：middle / keyword / roster；留空回退 middle，非法返回 None。"""

    raw = normalize_text(value).lower()
    if not raw:
        return DEFAULT_CARD_STRATEGY
    aliases = {
        "middle": "middle", "mid": "middle", "默认": "middle", "中间": "middle",
        "keyword": "keyword", "buff": "keyword", "增益": "keyword", "关键词": "keyword",
        "roster": "roster", "team": "roster", "阵容": "roster", "编队": "roster",
    }
    return aliases.get(raw)


def parse_card_slots(raw) -> Optional[tuple]:
    """解析 3 个卡片槽位的归一化坐标（如 '0.25,0.35; 0.5,0.31; 0.75,0.35'）。

    留空返回 ()；非空时必须恰好 3 组合法的 0..1 归一化坐标。
    """

    text = str(raw or "").strip()
    if not text:
        return ()
    groups = [g.strip() for g in re.split(r"[;；|]+", text) if g.strip()]
    if len(groups) != 3:
        return None
    slots = []
    for group in groups:
        parts = [p for p in re.split(r"[,，\s]+", group) if p]
        if len(parts) != 2:
            return None
        try:
            x, y = float(parts[0]), float(parts[1])
        except (TypeError, ValueError):
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        slots.append((x, y))
    return tuple(slots)


def resolve_roster_keywords(roster_names) -> tuple:
    """把角色名/英文标识列表展开成对应增益关键词（去重保序）。"""

    seen = set()
    keywords = []
    for item in (roster_names or ()):
        raw = normalize_text(item)
        if not raw:
            continue
        profile = ROSTER_BUFF_PROFILES.get(raw) or ROSTER_BUFF_PROFILES.get(raw.lower())
        if not profile:
            for key, terms in ROSTER_BUFF_PROFILES.items():
                if key in raw or key.lower() in raw.lower():
                    profile = terms
                    break
        if profile:
            for term in profile:
                if term not in seen:
                    seen.add(term)
                    keywords.append(term)
    return tuple(keywords)


@dataclass(frozen=True)
class CardCandidate:
    """单个候选卡片槽位（0=左, 1=中, 2=右）的文本与打分结果。"""

    slot_index: int
    texts: tuple
    boxes: tuple
    score: int
    matched_preferred: tuple
    matched_roster: tuple
    matched_bonus: tuple
    matched_blocked: tuple


def partition_card_columns(boxes, frame_width, top_ratio=0.14, bottom_ratio=0.86, frame_height=1080) -> tuple:
    """按横向三等分将选卡页 OCR 框归入左/中/右三张卡片列（过滤标题与底部提示行）。"""

    try:
        width = float(frame_width)
        height = float(frame_height)
    except (TypeError, ValueError):
        return ((), (), ())
    if width <= 0 or height <= 0:
        return ((), (), ())
    cols = ([], [], [])
    for box in boxes or ():
        name = normalize_text(getattr(box, "name", box))
        if not name or name in CARD_TITLES or any(h in name for h in CLOSE_HINT_TEXTS):
            continue
        try:
            cx = float(box.x) + float(box.width) / 2.0
            cy = float(box.y) + float(box.height) / 2.0
        except (AttributeError, TypeError, ValueError):
            continue
        if cy < height * top_ratio or cy > height * bottom_ratio:
            continue
        if cx < width / 3.0:
            cols[0].append(box)
        elif cx < width * 2.0 / 3.0:
            cols[1].append(box)
        else:
            cols[2].append(box)
    return tuple(tuple(col) for col in cols)


def score_card_candidate(texts, preferred=(), blocked=(), roster_names=(),
                         category="", combat_count=0) -> Tuple[int, tuple, tuple, tuple, tuple]:
    """给单张卡片文本打分，返回 (score, preferred_hits, roster_hits, bonus_hits, blocked_hits)。

    权重规则：
    - 用户偏好关键词 +10；
    - 阵容匹配关键词（仅 roster 策略传入）+4；
    - 礼宾卡偏向「当前/下一场/立即」生效（+3），首战前偏向生存关键词（+3）；
    - 纪念品/负面词与用户屏蔽关键词重罚（用户屏蔽 -100，默认负面 -12）。
    """

    norm = normalize_texts(texts)
    joined = " ".join(norm)
    pref_hits = []
    for kw in parse_keyword_list(preferred):
        token = normalize_text(kw)
        if token and token in joined:
            pref_hits.append(kw)
    roster_hits = []
    for kw in resolve_roster_keywords(roster_names):
        if kw in joined:
            roster_hits.append(kw)
    bonus_hits = []
    cat = normalize_text(category)
    if cat == "礼宾卡选择":
        for kw in CARD_IMMEDIATE_TERMS:
            if kw in joined:
                bonus_hits.append(kw)
        if int(combat_count or 0) <= 1:
            for kw in CARD_SURVIVAL_TERMS:
                if kw in joined and kw not in bonus_hits:
                    bonus_hits.append(kw)
    blocked_hits = []
    for kw in parse_keyword_list(blocked):
        token = normalize_text(kw)
        if token and token in joined:
            blocked_hits.append(kw)
    negative_hits = []
    if cat in ("纪念品选择", "催化剂选择", "礼宾卡选择", ""):
        for kw in CARD_NEGATIVE_PENALTY_TERMS:
            if kw in joined and kw not in blocked_hits:
                negative_hits.append(kw)
    score = (
        len(pref_hits) * 10
        + len(roster_hits) * 4
        + len(bonus_hits) * 3
        - len(blocked_hits) * 100
        - len(negative_hits) * 12
    )
    return (
        score,
        tuple(pref_hits),
        tuple(roster_hits),
        tuple(bonus_hits),
        tuple(blocked_hits) + tuple(negative_hits),
    )


def select_card_column(columns, strategy=DEFAULT_CARD_STRATEGY, preferred=(), blocked=(),
                       roster_names=(), category="", combat_count=0,
                       fallback_middle=False) -> Tuple[Optional[CardCandidate], list, str]:
    """从左/中/右三列卡片 OCR 框中选择最优槽位。

    返回 (selected_candidate_or_None, all_candidates, reason)。
    - strategy == 'middle'：直接返回中间列（slot_index=1）。
    - strategy in ('keyword', 'roster')：必须有可读卡片文案且存在严格最高分（无并列、未被屏蔽）；
      平分或全空/全负分时仅在 fallback_middle=True 时退回中间列，否则返回 None 拒绝猜点。
    """

    mode = normalize_card_strategy(strategy)
    if mode is None:
        return None, [], "选卡策略 %r 非法" % (strategy,)
    cols = list(columns or ((), (), ()))
    while len(cols) < 3:
        cols.append(())
    candidates = []
    for idx in range(3):
        col_boxes = tuple(cols[idx])
        texts = tuple(normalize_text(getattr(b, "name", b)) for b in col_boxes)
        if mode == "middle":
            candidates.append(CardCandidate(idx, texts, col_boxes, 0, (), (), (), ()))
        else:
            use_roster = roster_names if mode == "roster" else ()
            score, pref_hits, roster_hits, bonus_hits, blocked_hits = score_card_candidate(
                texts, preferred=preferred, blocked=blocked,
                roster_names=use_roster, category=category, combat_count=combat_count,
            )
            candidates.append(CardCandidate(
                idx, texts, col_boxes, score, pref_hits, roster_hits, bonus_hits, blocked_hits,
            ))
    if mode == "middle":
        return candidates[1], candidates, ""
    if not any(c.texts for c in candidates):
        if fallback_middle:
            return candidates[1], candidates, "未读到卡片文字，按配置退回中间卡片"
        return None, candidates, "三张卡片区域均未读到 OCR 文字，拒绝盲点"
    best_score = max(c.score for c in candidates)
    winners = [c for c in candidates if c.score == best_score]
    if best_score < 0:
        if fallback_middle and not candidates[1].matched_blocked:
            return candidates[1], candidates, "所有卡片均为负分，按配置退回中间未屏蔽卡片"
        return None, candidates, "所有候选卡片都命中屏蔽/负面词（最高分 %d），拒绝盲点" % best_score
    if best_score == 0:
        if fallback_middle:
            return candidates[1], candidates, "未命中偏好/阵容关键词（最高分 0），按配置退回中间卡片"
        return None, candidates, "未命中任何偏好/阵容关键词（三张卡均 0 分），拒绝盲点"
    if len(winners) > 1:
        if fallback_middle and candidates[1] in winners:
            return candidates[1], candidates, "最高分并列且含中间卡，按配置退回中间卡片"
        if fallback_middle:
            return winners[0], candidates, "最高分并列，按配置取靠左高分卡"
        return None, candidates, (
            "多张卡片最高分并列（%d 分，槽位 %s），无法唯一选择"
            % (best_score, ",".join(str(w.slot_index) for w in winners))
        )
    return winners[0], candidates, ""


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


def door_turn_delta(target_x, frame_width, turn_pixels,
                    deadzone_ratio=DOOR_DEADZONE_RATIO,
                    min_turn_pixels=DOOR_MIN_TURN_PIXELS,
                    full_offset_ratio=DOOR_FULL_TURN_OFFSET_RATIO) -> int:
    """比例门漂移对齐位移（左负右正，死区内返回 0）：小偏移微调，大偏移封顶 turn_pixels。"""

    try:
        width = float(frame_width)
        x = float(target_x)
        max_px = abs(int(turn_pixels))
        min_px = max(1, min(max_px, abs(int(min_turn_pixels))))
    except (TypeError, ValueError):
        return 0
    if width <= 0 or max_px <= 0:
        return 0
    offset_ratio = (x - width / 2.0) / width
    dz = max(0.0, float(deadzone_ratio or 0.0))
    if abs(offset_ratio) <= dz:
        return 0
    full_ratio = max(dz + 0.01, float(full_offset_ratio or DOOR_FULL_TURN_OFFSET_RATIO))
    scale = min(1.0, max(0.0, (abs(offset_ratio) - dz) / (full_ratio - dz)))
    # 线性插值：刚出死区用 min_px 微调，达到 full_ratio 后用满 turn_pixels
    magnitude = int(round(min_px + (max_px - min_px) * scale))
    magnitude = max(min_px, min(max_px, magnitude))
    return -magnitude if offset_ratio < 0 else magnitude


def detect_door_oscillation(recent_turns, window=4) -> bool:
    """检测门漂移来回震荡（如 L,R,L,R 或 R,L,R,L 交替转向）。"""

    turns = [t for t in (recent_turns or ()) if t in ("left", "right")]
    win = max(2, int(window or 4))
    if len(turns) < win:
        return False
    tail = turns[-win:]
    return all(tail[i] != tail[i - 1] for i in range(1, len(tail)))


def door_alignment_plan(target_x, frame_width, turn_pixels,
                        prev_error_ratio=None, recent_turns=(),
                        deadzone_ratio=DOOR_DEADZONE_RATIO,
                        min_turn_pixels=DOOR_MIN_TURN_PIXELS) -> Tuple[str, int, Optional[float], bool]:
    """门漂移闭环对齐计划：返回 (action, signed_dx, error_ratio, damped)。

    - 死区内直接 forward（dx=0）；
    - 检测到左右交替震荡，或误差过冲翻号且幅度未明显缩小时，自动减半阻尼步长以收敛。
    """

    try:
        width = float(frame_width)
        x = float(target_x)
        max_px = abs(int(turn_pixels))
        min_px = max(1, min(max_px, abs(int(min_turn_pixels))))
    except (TypeError, ValueError):
        return "unknown", 0, None, False
    if width <= 0 or max_px <= 0:
        return "unknown", 0, None, False
    error_ratio = (x - width / 2.0) / width
    dx = door_turn_delta(
        x, width, max_px, deadzone_ratio=deadzone_ratio, min_turn_pixels=min_px)
    if dx == 0:
        return "forward", 0, error_ratio, False
    damped = False
    overshot = (
        prev_error_ratio is not None
        and prev_error_ratio != 0
        and (error_ratio * prev_error_ratio < 0)
        and abs(error_ratio) >= abs(prev_error_ratio) * 0.6
    )
    if overshot or detect_door_oscillation(recent_turns, window=4):
        mag = max(min_px, int(round(abs(dx) * 0.5)))
        dx = -mag if dx < 0 else mag
        damped = True
    return ("turn_left" if dx < 0 else "turn_right"), dx, error_ratio, damped


def post_combat_decision(elapsed_no_door, no_door_timeout,
                         has_renew_entry=False, allow_renew=False,
                         renew_count=0, max_renews=DEFAULT_MAX_POST_COMBAT_RENEWS,
                         has_checkout=False, scan_exhausted=False) -> str:
    """战后找不到门时的状态决策。

    返回：
    - 'checkout'：当前已识别到退房/结算提示，直接走退房流程；
    - 'renew'：当前已在入口页且识别到「续订客房」，允许续订且未达上限；
    - 'stop_no_renew'：已到入口页但未启用续订或续订次数已耗尽；
    - 'wait'：尚未超过 no_door_timeout，继续等待加载/动画；
    - 'scan'：已超过 no_door_timeout 且未扫完一圈，继续转镜头寻找门/退房；
    - 'fail_no_door'：扫完仍找不到门/退房/续订入口，失败取证。
    """

    if has_checkout:
        return "checkout"
    if has_renew_entry:
        if allow_renew and int(renew_count or 0) < max(0, int(max_renews or 0)):
            return "renew"
        return "stop_no_renew"
    if float(elapsed_no_door or 0.0) < max(0.0, float(no_door_timeout or 0.0)):
        return "wait"
    if not scan_exhausted:
        return "scan"
    return "fail_no_door"


def classify_end_marker(texts, reward_texts=()) -> Tuple[str, str]:
    """识别终局奖励 / 退房标记，返回 (kind, matched_text)。

    kind 取值：result / checkout / incentive / reward / none。
    reward_texts 必须显式配置才会命中 'reward'，不猜未取证文案。
    """

    norm = normalize_texts(texts)
    if not norm:
        return "none", ""
    if EXIT_TEXT in norm and REMATCH_TEXT in norm:
        return "result", EXIT_TEXT
    for text in norm:
        if CHECKOUT_TEXT in text:
            return "checkout", CHECKOUT_TEXT
    for item in LODGING_TEXTS:
        token = normalize_text(item)
        if token and any(token in text for text in norm):
            return "incentive", item
    for item in parse_keyword_list(reward_texts):
        token = normalize_text(item)
        if token and any(token in text for text in norm):
            return "reward", item
    return "none", ""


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
