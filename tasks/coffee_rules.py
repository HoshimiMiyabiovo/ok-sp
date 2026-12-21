"""咖啡工坊（Coffee Workshop）的纯逻辑规则：页面文案分类、营业模式/预算计划、跳过确认。

只放不依赖 ok-script / 图像库的纯函数，便于离线测试；流程在 `tasks/coffee_flow.py`。
证据与来源：
- 上游 MIT 核心 `third_party/spcoffee`（Qian0318/sp-auto-coffee，config.json/README）提供：
  「咖啡工坊」标题模板、两种「开始制作」按钮模板（日常/峰值）、steps 识别与结算结束特征。
- 导航/菜单/结算页文案（「城中动向」「万能事务」「咖啡工坊」「快速移动」「F 咖啡工坊」、
  「日常营业」「峰值营业」「开始制作」「理论与实践」「营业完成」「经营评分」「完成订单数量」
  「点击空白处继续」「领取奖励」「跳过并退出」「重新挑战」「退出」「已获得」「营业失败」）
  以及「跳过并退出」的确认弹窗语义，来自 ok-spa / Els00Qan ok-sp 的公开说明与行为流程参考
  （只作行为参考，未复制代码/素材）；**这些页面路径在本工程尚未实机取证**（offline/planned），
  默认关闭（`Run Coffee Workshop=False` / `Claim Coffee Reward=False`），只以 OCR 文案定位按钮，
  不写猜测坐标。
- 「F + 文案」交互提示的定位（F 键帽在左、文案在右，画面中下部）沿用本仓库
  `TrainingClaimFlowMixin._interaction_prompt` 的已取证口径。
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 页面/按钮 OCR 文案（见模块 docstring 的来源说明；未在 ok-sp 实机验证 → offline/planned）
# ---------------------------------------------------------------------------

# ESC 菜单 → 城中动向 → 万能事务 → 咖啡工坊 → 地图「快速移动」→ 柜台 F 提示
NAV_ESC_CITY = "城中动向"
NAV_CITY_AFFAIRS = "万能事务"
NAV_AFFAIRS_COFFEE = "咖啡工坊"
NAV_MAP_QUICK_TRAVEL = "快速移动"
INTERACT_COFFEE_PROMPT = "咖啡工坊"

# 营业菜单
MODE_TAB_DAILY = "日常营业"
MODE_TAB_PEAK = "峰值营业"
START_BUTTON_TEXT = "开始制作"
DAILY_LESSON_TEXT = "理论与实践"

# 评分 / 奖励 / 失败结算页
SETTLEMENT_COMPLETE = "营业完成"
SETTLEMENT_SCORE_LABEL = "经营评分"
SETTLEMENT_SCORE_ORDERS = "完成订单数量"
SETTLEMENT_CLICK_CONTINUE = "点击空白处继续"
SETTLEMENT_CLAIM = "领取奖励"
SETTLEMENT_SKIP_EXIT = "跳过并退出"
SETTLEMENT_RETRY = "重新挑战"
SETTLEMENT_EXIT = "退出"
SETTLEMENT_OBTAINED = "已获得"
SETTLEMENT_FAILED = "营业失败"

# 跳过奖励确认弹窗（行为参考：问题含「奖励」+「放弃/跳过」，且不含消费/购买等字样，
# 只有一个「确定/确认/跳过/放弃领取」按钮；出现「消耗」等消费字样一律不确认）
SKIP_DIALOG_REWARD_TOKEN = "奖励"
SKIP_DIALOG_POSITIVE_TOKENS = ("放弃", "跳过")
SKIP_DIALOG_FORBIDDEN_TOKENS = (
    "购买", "花费", "消耗", "支付", "兑换", "确认领取", "是否领取",
)
SKIP_DIALOG_CONFIRM_TEXTS = ("确定", "确认", "跳过", "放弃领取")

# ---------------------------------------------------------------------------
# 营业模式 / 局数 / 预算
# ---------------------------------------------------------------------------

MODE_DAILY = "daily"
MODE_PEAK = "peak"
VALID_MODES = (MODE_DAILY, MODE_PEAK)
MODE_LABELS = {MODE_DAILY: MODE_TAB_DAILY, MODE_PEAK: MODE_TAB_PEAK}
# 空闲行程（体力）消耗：日常末关「理论与实践」每局 20 点；峰值营业按 5 份共 10 点结算
# （行为参考：使用说明「日常末关每局 20 点，峰值每份 2 点」「5 份共 10 点空闲行程」）。
CLAIM_COST_BY_MODE = {MODE_DAILY: 20, MODE_PEAK: 10}
# 空闲行程余额在界面上显示为「当前/300」（行为参考）；预算上限配置允许到 3000 防御性截断。
BALANCE_DENOMINATOR = 300
MAX_CLAIM_BUDGET = 3000
MIN_ROUNDS = 1
MAX_ROUNDS = 15
DEFAULT_COFFEE_MODE = MODE_DAILY
DEFAULT_MAX_ROUNDS = 1
DEFAULT_CLAIM_BUDGET = 0
DEFAULT_CLAIM_COST = 0  # 0 = 按模式默认（日常 20 / 峰值 10）
DEFAULT_START_TIMEOUT = 60
DEFAULT_NAV_TIMEOUT = 12
DEFAULT_ARRIVAL_TIMEOUT = 40
DEFAULT_ARRIVAL_SETTLE = 2.0
DEFAULT_APPROACH_STEPS = 4
DEFAULT_APPROACH_STEP_SECONDS = 0.25
DEFAULT_EXIT_TIMEOUT = 30
DEFAULT_POLL_SECONDS = 0.05
DEFAULT_MARKER_CONFIRM_SECONDS = 1.0
DEFAULT_SCORE_BLANK_POINT = "0.5,0.77"

COFFEE_DEFAULT_CONFIG = {
    # 独立任务壳（CoffeeWorkshopFlowTask）的入口开关；默认关闭（offline/planned，未实机取证）
    "Run Coffee Workshop": False,
    "Coffee Mode": DEFAULT_COFFEE_MODE,
    "Max Coffee Rounds": DEFAULT_MAX_ROUNDS,
    # 领取奖励默认关闭；开启后必须有预算且能核对扣除/回执（offline/planned，默认不启用）
    "Claim Coffee Reward": False,
    "Coffee Claim Budget": DEFAULT_CLAIM_BUDGET,
    "Coffee Claim Cost": DEFAULT_CLAIM_COST,
    "Coffee Start Timeout": DEFAULT_START_TIMEOUT,
    "Coffee Nav Timeout": DEFAULT_NAV_TIMEOUT,
    "Coffee Arrival Timeout": DEFAULT_ARRIVAL_TIMEOUT,
    "Coffee Arrival Settle Seconds": DEFAULT_ARRIVAL_SETTLE,
    "Coffee Approach Steps": DEFAULT_APPROACH_STEPS,
    "Coffee Approach Step Seconds": DEFAULT_APPROACH_STEP_SECONDS,
    "Coffee Exit Timeout": DEFAULT_EXIT_TIMEOUT,
    "Coffee Poll Seconds": DEFAULT_POLL_SECONDS,
    "Coffee Marker Confirm Seconds": DEFAULT_MARKER_CONFIRM_SECONDS,
    "Coffee Score Blank Point": DEFAULT_SCORE_BLANK_POINT,
    # True=最后一局停在结算页不跳过；False=点「跳过并退出」并回大世界（默认）
    "Coffee Leave At Settlement": False,
}

COFFEE_CONFIG_DESCRIPTION = {
    "Run Coffee Workshop": (
        "是否启用咖啡工坊自动营业（默认关闭；独立任务壳 CoffeeWorkshopFlowTask 与一条龙 "
        "OneDragonTask 的 Run Coffee Workshop 共用本开关；补活跃峰值咖啡回调也会调用本流程）。"
        "流程：大世界/主菜单 → ESC 菜单「城中动向」→「万能事务」→「咖啡工坊」→「快速移动」→"
        "「F 咖啡工坊」→ 营业菜单选模式 →「开始制作」→ 局内制作 → 评分/结算 → 回大世界；"
        "未在 ok-sp 实机验证"),
    "Coffee Mode": "营业模式：daily=日常营业（默认，需选中末关「理论与实践」，每局 20 点空闲行程）；"
                   "peak=峰值营业（每份 2 点，5 份共 10 点空闲行程）",
    "Max Coffee Rounds": "本次最多营业局数（默认 1，范围 1~15）；中间局不领奖时点「重新挑战」",
    "Claim Coffee Reward": (
        "是否领取结算奖励（默认 False，不领取、不消耗空闲行程）。开启后按预算领取，"
        "领奖前写 ActionJournal、核对回执；该路径未实机验证（offline/planned）"),
    "Coffee Claim Budget": (
        "领取奖励的空闲行程预算上限（默认 0 = 不领奖）；开启 Claim Coffee Reward 且预算足够才开局领奖，"
        "用完即停"),
    "Coffee Claim Cost": "每局领取消耗的空闲行程点数（0=按模式默认：日常 20 / 峰值 10）",
    "Coffee Start Timeout": "点「开始制作」后等待进入制作画面（识别到 step1~step4）的秒数（默认 60）",
    "Coffee Nav Timeout": "导航途中每一步页面切换（ESC 菜单/城中动向/万能事务/工坊地图/营业菜单）"
                         "的等待秒数（默认 12）",
    "Coffee Arrival Timeout": "点「快速移动」后等待出现「F 咖啡工坊」提示或营业菜单的秒数（默认 40）",
    "Coffee Arrival Settle Seconds": "点「快速移动」后先等待传送/加载稳定的秒数（默认 2.0），期间不按 W 靠近",
    "Coffee Approach Steps": "快速移动后若未出现「F 咖啡工坊」提示，最多向前小步靠近几次（默认 4；0=不靠近）",
    "Coffee Approach Step Seconds": "靠近柜台每次按 W 的秒数（默认 0.25）",
    "Coffee Exit Timeout": "结算后返回大世界/营业菜单的等待秒数（默认 30）",
    "Coffee Poll Seconds": "局内识别/结算页轮询间隔秒数（默认 0.05）",
    "Coffee Marker Confirm Seconds": "点击目标候选后等待选中标记点亮的最长秒数（默认 1.0）",
    "Coffee Score Blank Point": (
        "评分页点「空白处继续」的备用屏幕比例坐标（默认 0.5,0.77，行为参考 720p (640,554)；"
        "优先点击 OCR 识别到的「点击空白处继续」）"),
    "Coffee Leave At Settlement": (
        "最后一局停在结算页（True，不消掉未领奖励）还是在最后一局点「跳过并退出」并回大世界（False，默认）"),
}


def normalize_text(text):
    """去掉 OCR 文本里的所有空白（含全角空格），用于中文字间带空格的容错匹配。"""

    return re.sub(r"\s+", "", str(text if text is not None else "").replace("\u3000", ""))


def box_text(box):
    if hasattr(box, "name"):
        return str(getattr(box, "name") or "").strip()
    return str(box or "").strip()


def box_center(box):
    return box.x + box.width / 2.0, box.y + box.height / 2.0


def find_boxes(boxes, text, *, exact=True):
    """按文案找 OCR 框：exact=True 整段匹配（忽略字间空白），否则包含匹配。"""

    target = normalize_text(text)
    matched = []
    for box in boxes or []:
        name = normalize_text(box_text(box))
        if (name == target) if exact else (target in name):
            matched.append(box)
    return matched


def find_box(boxes, text, *, exact=True):
    found = find_boxes(boxes, text, exact=exact)
    if not found:
        return None
    if exact:
        return found[0]
    return max(found, key=lambda box: box.y + box.height)


def texts_contain(texts, text):
    target = normalize_text(text)
    return any(target in normalize_text(item) for item in texts or ())


def navigation_markers(texts):
    """当前画面里能看到哪些导航/菜单/结算文案（只读，供流程选下一步与测试断言）。"""

    return {
        "esc_city": texts_contain(texts, NAV_ESC_CITY),
        "city_affairs": texts_contain(texts, NAV_CITY_AFFAIRS),
        "affairs_coffee": texts_contain(texts, NAV_AFFAIRS_COFFEE),
        "map_travel": texts_contain(texts, NAV_MAP_QUICK_TRAVEL),
        "start": texts_contain(texts, START_BUTTON_TEXT),
        "daily_tab": texts_contain(texts, MODE_TAB_DAILY),
        "peak_tab": texts_contain(texts, MODE_TAB_PEAK),
        "lesson": texts_contain(texts, DAILY_LESSON_TEXT),
        "settlement": classify_settlement(texts),
    }


def find_interaction_prompt(boxes, text, frame_size):
    """从 OCR 框里找「F + 文案」交互提示（F 键帽在左、文案在右，画面中下部）。

    口径同本仓库 TrainingClaimFlowMixin._interaction_prompt：文案框中心须在画面
    下半/右半（cy>=0.35H 且 cx>=0.40W），左侧 0.15W 内、同一行（±0.05H）要有「F」键帽框；
    OCR 把键帽和文案合并成「F文案」一个框时直接返回该框。
    找不到或 frame_size 无效返回 None（不盲按 F）。
    """

    if not boxes or not frame_size:
        return None
    width, height = frame_size
    if width <= 0 or height <= 0:
        return None
    target = normalize_text(text)
    candidates = []
    for box in boxes:
        name = normalize_text(box_text(box))
        cx, cy = box_center(box)
        if name == target:
            if cy >= 0.35 * height and cx >= 0.40 * width:
                candidates.append(box)
        elif name == normalize_text("F" + text):
            if cy >= 0.35 * height:
                return box
    if not candidates:
        return None
    keycaps = [box for box in boxes if normalize_text(box_text(box)) == "F"]
    for box in candidates:
        _, cy = box_center(box)
        for key in keycaps:
            _, key_cy = box_center(key)
            gap = box.x - (key.x + key.width)
            if abs(key_cy - cy) <= 0.05 * height and 0 < gap <= 0.15 * width:
                return box
    return None


# ---------------------------------------------------------------------------
# 模式 / 预算 / 结算动作选择
# ---------------------------------------------------------------------------


def normalize_mode(value):
    """把配置值归一成 daily/peak；无法识别回退 daily。"""

    raw = str(value or "").strip().lower()
    if raw in (MODE_PEAK, "峰值", "峰值营业", "2"):
        return MODE_PEAK
    return MODE_DAILY


def mode_label(mode):
    return MODE_LABELS.get(normalize_mode(mode), MODE_TAB_DAILY)


def clamp_rounds(value, default=DEFAULT_MAX_ROUNDS):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_ROUNDS, min(MAX_ROUNDS, number))


def normalize_budget(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(MAX_CLAIM_BUDGET, number))


def claim_cost(mode, override=0):
    """每局领奖消耗的空闲行程点数：override>0 用配置值，否则按模式默认（日常 20 / 峰值 10）。"""

    try:
        value = int(override or 0)
    except (TypeError, ValueError):
        value = 0
    if value > 0:
        return value
    return CLAIM_COST_BY_MODE.get(normalize_mode(mode), CLAIM_COST_BY_MODE[MODE_DAILY])


def entry_matches_mode(entry, mode):
    """SIFT 入口识别是否与目标营业模式一致。

    上游 config.json 的开始制作按钮有两张模板：下标 0（start_button）为日常按钮，
    备选（start_button_peak，下标 1）为峰值按钮；未命中按钮或下标不符均返回 False。
    """

    if entry is None or not getattr(entry, "is_menu", False):
        return False
    index = getattr(entry, "button_index", -1)
    if index < 0:
        return False
    want_peak = normalize_mode(mode) == MODE_PEAK
    return (index >= 1) if want_peak else (index == 0)


def parse_balance_points(texts):
    """从 OCR 文本里读空闲行程余额「当前/300」；0 条或出现多个不同读数返 None（不猜）。"""

    readings = set()
    for item in texts or ():
        text = normalize_text(item)
        for match in re.finditer(r"(?<!\d)(\d{1,3})/(\d{1,3})(?!\d)", text):
            current, denominator = int(match.group(1)), int(match.group(2))
            if denominator == BALANCE_DENOMINATOR and current <= denominator:
                readings.add(current)
    if len(readings) != 1:
        return None
    return readings.pop()


def claim_allowed(budget, spent, cost, balance=None):
    """领奖前预算/余额判定：返回 (ok, reason)。"""

    if budget <= 0:
        return False, "budget_disabled"
    if spent + cost > budget:
        return False, "budget_exceeded"
    if balance is not None and balance < cost:
        return False, "balance_insufficient"
    return True, ""


def classify_settlement(texts):
    """结算页 OCR 文案分类：score / claim / receipt / failed / unknown。

    判定从严：所需文案缺一项或冲突（同时满足两类）一律 unknown，由流程失败取证、不猜按钮。
    - claim：待领奖页——「营业完成」+「领取奖励」+(「跳过并退出」或「重新挑战」)，
      且无「已获得」「退出」「营业失败」（出现即为领取后/失败页的信号，按冲突处理）
    - receipt：已领奖页——「营业完成」+「退出」+「重新挑战」+「已获得」，且无「领取奖励」
    - failed：失败页——「营业失败」+(「退出」或「重新挑战」)，且无「领取奖励」
    - score：评分页——「营业完成」+「经营评分」+(「完成订单数量」或「点击空白处继续」)，
      且无「领取奖励」「跳过并退出」「重新挑战」「退出」「已获得」
    """

    def has(token):
        return texts_contain(texts, token)

    def exact(token):
        # 「退出」是「跳过并退出」的子串，短按钮词必须整段匹配，避免把待领奖页误判成已领奖/失败页。
        target = normalize_text(token)
        return any(normalize_text(item) == target for item in texts or ())

    if not texts:
        return "unknown"
    kinds = set()
    if (
        has(SETTLEMENT_COMPLETE)
        and has(SETTLEMENT_CLAIM)
        and (has(SETTLEMENT_SKIP_EXIT) or has(SETTLEMENT_RETRY))
        and not has(SETTLEMENT_FAILED)
        and not has(SETTLEMENT_OBTAINED)
        and not exact(SETTLEMENT_EXIT)
    ):
        kinds.add("claim")
    if (
        has(SETTLEMENT_COMPLETE)
        and exact(SETTLEMENT_EXIT)
        and has(SETTLEMENT_RETRY)
        and has(SETTLEMENT_OBTAINED)
        and not has(SETTLEMENT_CLAIM)
        and not has(SETTLEMENT_FAILED)
    ):
        kinds.add("receipt")
    if (
        has(SETTLEMENT_FAILED)
        and (exact(SETTLEMENT_EXIT) or has(SETTLEMENT_RETRY))
        and not has(SETTLEMENT_CLAIM)
        and not (has(SETTLEMENT_COMPLETE) and has(SETTLEMENT_SKIP_EXIT))
    ):
        kinds.add("failed")
    if (
        has(SETTLEMENT_COMPLETE)
        and has(SETTLEMENT_SCORE_LABEL)
        and (has(SETTLEMENT_SCORE_ORDERS) or has(SETTLEMENT_CLICK_CONTINUE))
        and not any(has(token) for token in (
            SETTLEMENT_CLAIM, SETTLEMENT_SKIP_EXIT, SETTLEMENT_RETRY, SETTLEMENT_OBTAINED,
            SETTLEMENT_FAILED,
        ))
        and not exact(SETTLEMENT_EXIT)
    ):
        kinds.add("score")
    if len(kinds) != 1:
        return "unknown"
    return kinds.pop()


def plan_settlement_action(
    page,
    *,
    rounds_done,
    max_rounds,
    claim_enabled,
    leave_at_settlement=False,
):
    """结算页下一步动作（纯逻辑，供流程与测试共用）。

    - score → score_continue（点空白处继续）
    - claim（待领奖）：
        * 开启领奖 → claim
        * 关闭领奖且还有局数 → replay（「重新挑战」）
        * 关闭领奖且已到最后一局 → stay（停在结算页）或 skip_exit（「跳过并退出」）
    - receipt（已领奖）：还有局数 → exit_restart（「退出」回营业菜单再开局），否则 exit
    - failed（营业失败，算一局）：还有局数 → exit_restart，否则 exit
    - 其它 → unknown
    """

    page = str(page or "unknown")
    if page == "score":
        return "score_continue"
    if page == "claim":
        if claim_enabled:
            return "claim"
        if rounds_done < max_rounds:
            return "replay"
        return "stay" if leave_at_settlement else "skip_exit"
    if page in ("receipt", "failed"):
        return "exit_restart" if rounds_done < max_rounds else "exit"
    return "unknown"


def unselected_matches(observation):
    """从识别结果里挑出「目标已匹配但选中标记尚未点亮」的候选（按槽位顺序）。"""

    matches = tuple(getattr(observation, "target_matches", ()) or ())
    states = tuple(getattr(observation, "marker_states", ()) or ())
    pending = []
    for match in matches:
        index = match.candidate_index
        if 0 <= index < len(states) and not states[index]:
            pending.append(match)
    return tuple(pending)


def skip_prompt_decision(boxes, frame_size):
    """确认「跳过并退出」弹窗：返回可点的确认按钮框，识别不清/含消费字样返回 None。

    弹窗判定（行为参考，未实机取证）：
    - 恰好一个提问框包含「奖励」且包含「放弃」或「跳过」；
    - 提问框不含「购买/花费/消耗/支付/兑换/确认领取/是否领取」等消费字样；
    - 提问框下方合理范围内恰好一个「确定/确认/跳过/放弃领取」按钮框。
    返回 None 时流程失败取证，绝不盲点。
    """

    if not boxes or not frame_size:
        return None
    width, height = frame_size
    if width <= 0 or height <= 0:
        return None
    questions = []
    for box in boxes:
        name = normalize_text(box_text(box))
        if SKIP_DIALOG_REWARD_TOKEN not in name:
            continue
        if not any(token in name for token in SKIP_DIALOG_POSITIVE_TOKENS):
            continue
        if any(token in name for token in SKIP_DIALOG_FORBIDDEN_TOKENS):
            continue
        questions.append(box)
    if len(questions) != 1:
        return None
    question = questions[0]
    q_cx, q_cy = box_center(question)
    q_bottom = question.y + question.height
    confirms = []
    for box in boxes:
        name = normalize_text(box_text(box))
        if name not in SKIP_DIALOG_CONFIRM_TEXTS:
            continue
        cx, cy = box_center(box)
        if cy <= q_bottom:
            continue
        if cy > q_cy + 0.45 * height:
            continue
        if abs(cx - q_cx) > 0.35 * width:
            continue
        confirms.append(box)
    if len(confirms) != 1:
        return None
    return confirms[0]


def parse_point(raw, default=DEFAULT_SCORE_BLANK_POINT):
    """配置里的屏幕比例点 "x,y" → (x, y)；非法回退默认值。"""

    text = str(raw if raw is not None else default).strip()
    parts = [part.strip() for part in text.replace("，", ",").split(",")]
    if len(parts) != 2:
        parts = [part.strip() for part in str(default).split(",")]
    try:
        x, y = float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        return parse_point(default, "0.5,0.5")
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return parse_point(default, "0.5,0.5")
    return x, y
