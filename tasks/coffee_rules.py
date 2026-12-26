"""咖啡工坊（Coffee Workshop）的纯逻辑规则：页面文案分类、营业模式/预算计划、跳过确认。

只放不依赖 ok-script / 图像库的纯函数，便于离线测试；流程在 `tasks/coffee_flow.py`。
证据与来源：
- 上游 MIT 核心 `third_party/spcoffee`（Qian0318/sp-auto-coffee，config.json/README）提供：
  「咖啡工坊」标题模板、两种「开始制作」按钮模板（日常/峰值）、steps 识别与结算结束特征。
- 导航/菜单/结算页文案（「城中动向」「万能事务」「咖啡工坊」「快速移动」「F 咖啡工坊」、
  「日常营业」「峰值营业」「开始制作」「理论与实践」「营业完成」「经营评分」「完成订单数量」
  「点击空白处继续」「领取奖励」「跳过并退出」「重新挑战」「退出」「已获得」「营业失败」）
  以及「跳过并退出」的确认弹窗语义，参考公开说明与行为流程；**导航与营业菜单页已于 2026-12-24 实机取证**
  （夹具 coffee_map/prompt/menu.png），**局内制作与结算/领奖路径仍待实机验收**，
  默认关闭（UI 键 `启用咖啡工坊=False` / `结算处理="跳过不领奖"`，兼容旧英文键），只以 OCR 文案定位按钮。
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

# 结算/评分页误选/重做提示文案（未在 ok-sp 实机取证 → offline/planned）
WRONG_ORDER_TEXTS = ("送错", "制作错误", "配方错误", "订单错误", "重新制作", "倒掉重做", "重做")
REDO_BUTTON_TEXTS = ("重新制作", "倒掉重做", "重做")

# ---------------------------------------------------------------------------
# 咖啡分数目标 / 领奖三态 / 牛奶打发模式 / 换单预读 / 送错重做
# ---------------------------------------------------------------------------

SCORE_TARGET_15000 = "15000"
SCORE_TARGET_25000 = "25000"
SCORE_TARGET_MAX = "max"
VALID_SCORE_TARGETS = (SCORE_TARGET_15000, SCORE_TARGET_25000, SCORE_TARGET_MAX)
SCORE_TARGET_VALUES = {
    SCORE_TARGET_15000: 15000,
    SCORE_TARGET_25000: 25000,
    SCORE_TARGET_MAX: None,
}
SCORE_TARGET_LABELS = {
    SCORE_TARGET_15000: "15000 分",
    SCORE_TARGET_25000: "25000 分上限",
    SCORE_TARGET_MAX: "冲最高分",
}
DEFAULT_SCORE_TARGET = SCORE_TARGET_MAX
# 合理经营评分上限（防 OCR 把时间戳/长数字误解析成评分）
MAX_VALID_SCORE = 999999
MAX_VALID_ORDERS = 999

# 领奖三态：跳过并退出 / 领取奖励 / 停在结算页
CLAIM_MODE_SKIP = "skip"
CLAIM_MODE_CLAIM = "claim"
CLAIM_MODE_STAY = "stay"
VALID_CLAIM_MODES = (CLAIM_MODE_SKIP, CLAIM_MODE_CLAIM, CLAIM_MODE_STAY)
CLAIM_MODE_LABELS = {
    CLAIM_MODE_SKIP: "跳过并退出",
    CLAIM_MODE_CLAIM: "领取奖励",
    CLAIM_MODE_STAY: "停在结算页",
}
DEFAULT_CLAIM_MODE = CLAIM_MODE_SKIP

# 牛奶打发三种策略：精准 / 黄区连打 / 黄区连点+延迟补偿
MILK_MODE_PRECISE = "precise"
MILK_MODE_YELLOW_MASH = "yellow_mash"
MILK_MODE_YELLOW_TAP_COMP = "yellow_tap_comp"
VALID_MILK_MODES = (MILK_MODE_PRECISE, MILK_MODE_YELLOW_MASH, MILK_MODE_YELLOW_TAP_COMP)
MILK_MODE_LABELS = {
    MILK_MODE_PRECISE: "精准",
    MILK_MODE_YELLOW_MASH: "黄区连打",
    MILK_MODE_YELLOW_TAP_COMP: "黄区连点+延迟补偿",
}
DEFAULT_MILK_MODE = MILK_MODE_PRECISE
DEFAULT_MILK_MASH_INTERVAL = 0.08
MIN_MILK_MASH_INTERVAL = 0.03
MAX_MILK_MASH_INTERVAL = 1.0
DEFAULT_MILK_LATENCY_MS = 35
MIN_MILK_LATENCY_MS = 0
MAX_MILK_LATENCY_MS = 250
MAX_ARROW_VELOCITY_PX_PER_SEC = 4000.0
DEFAULT_ORDER_PREREAD = True
DEFAULT_PREREAD_WINDOW_SECONDS = 2.0
DEFAULT_REDO_ON_WRONG = True
DEFAULT_MAX_REDO = 2
MAX_REDO_LIMIT = 10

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
DEFAULT_OVERFLOW_THRESHOLD = 0  # 0 = 不启用空闲行程防溢出跳过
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
    # 内部英文兼容开关（独立壳 UI 键为「启用咖啡工坊」，一条龙为「实验性活动项目→咖啡工坊」，默认关闭）
    "Run Coffee Workshop": False,
    "Coffee Mode": DEFAULT_COFFEE_MODE,
    "Max Coffee Rounds": DEFAULT_MAX_ROUNDS,
    # 领取奖励默认关闭；开启后必须有预算且能核对扣除/回执（offline/planned，默认不启用）
    "Claim Coffee Reward": False,
    "Coffee Claim Budget": DEFAULT_CLAIM_BUDGET,
    "Coffee Claim Cost": DEFAULT_CLAIM_COST,
    "Coffee Overflow Threshold": DEFAULT_OVERFLOW_THRESHOLD,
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
    # 咖啡分数目标：15000 / 25000（上限） / max（冲最高分，默认）
    "Coffee Score Target": DEFAULT_SCORE_TARGET,
    # 领奖三态：skip=跳过并退出（默认）/ claim=领取奖励 / stay=停在结算页
    "Coffee Claim Mode": DEFAULT_CLAIM_MODE,
    # 牛奶打发策略：precise=精准（默认）/ yellow_mash=黄区连打 / yellow_tap_comp=黄区连点+延迟补偿
    "Coffee Milk Mode": DEFAULT_MILK_MODE,
    "Coffee Milk Mash Interval": DEFAULT_MILK_MASH_INTERVAL,
    "Coffee Milk Latency Ms": DEFAULT_MILK_LATENCY_MS,
    # 换单动画预读
    "Coffee Order Preread": DEFAULT_ORDER_PREREAD,
    "Coffee Preread Window Seconds": DEFAULT_PREREAD_WINDOW_SECONDS,
    # 送错/误选重做
    "Coffee Redo On Wrong": DEFAULT_REDO_ON_WRONG,
    "Coffee Max Redo": DEFAULT_MAX_REDO,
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
    "Coffee Overflow Threshold": (
        "空闲行程防溢出保留上限（0=不启用防溢出跳过；1~300：仅当空闲行程余额超过该上限时才执行/继续营业，"
        "余额 <= 上限时直接跳过并回大世界）"),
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
        "最后一局停在结算页（True，不消掉未领奖励）还是在最后一局点「跳过并退出」并回大世界（False，默认）"
        "；兼容旧开关，推荐使用 Coffee Claim Mode 三态"),
    "Coffee Score Target": (
        "咖啡分数目标：15000=达到 15000 分后不再继续开新局；25000=达到 25000 分上限后停下；"
        "max=冲最高分（默认，按 Max Coffee Rounds 跑满并记录最高经营评分）；OCR 评分待实机复核"),
    "Coffee Claim Mode": (
        "领奖三态：skip=不领奖跳过并退出（默认）；claim=领取奖励（需 Coffee Claim Budget>0 且走账本核验）；"
        "stay=最后一局/达标后停在结算页不跳过。兼容旧布尔键 Claim Coffee Reward / Coffee Leave At Settlement"),
    "Coffee Milk Mode": (
        "step4 牛奶打发策略：precise=精准单次触发（默认，沿用上游 armed 锁）；"
        "yellow_mash=黄区连打（箭头在黄/亮区内按连打间隔连按 Space）；"
        "yellow_tap_comp=黄区连点+延迟补偿（根据箭头速度预测提前量后按 Space）。"
        "黄区 HSV 与延迟补偿为 offline/planned，待实机校准"),
    "Coffee Milk Mash Interval": (
        "牛奶打发黄区连打/连点模式的最小按键间隔秒数（默认 0.08，范围 0.03~1.0）"),
    "Coffee Milk Latency Ms": (
        "牛奶打发黄区连点+延迟补偿模式的提前补偿毫秒数（默认 35ms，范围 0~250ms）"),
    "Coffee Order Preread": (
        "换单动画预读开关（默认 True）：在上一杯 step3/step4 尾声与 step1 行移除过渡期预读下一行排队订单，"
        "实帧完整出现时始终优先使用实时识别结果"),
    "Coffee Preread Window Seconds": (
        "换单过渡期允许使用下一行预读槽位的时间窗口秒数（默认 2.0，范围 0.5~8.0）"),
    "Coffee Redo On Wrong": (
        "送错/误选重做开关（默认 True）：step1/step2 检测到非目标候选项点亮时尝试取消/重做，"
        "避免直接按 Space 提交错单；遇到唯一 OCR「重做/重新制作/倒掉重做」按钮时按上限重做"),
    "Coffee Max Redo": (
        "单杯送错/误选最多重做次数（默认 2，范围 0~10；0=只检测不重做）；超出上限计入失败杯数"),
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
        text = normalize_text(item).replace("／", "/")
        for match in re.finditer(r"(?<!\d)(\d{1,3})/(\d{1,3})(?!\d)", text):
            current, denominator = int(match.group(1)), int(match.group(2))
            if denominator == BALANCE_DENOMINATOR and current <= denominator:
                readings.add(current)
    if len(readings) != 1:
        return None
    return readings.pop()


def normalize_overflow_threshold(value):
    """归一化空闲行程防溢出保留上限（0..300；bool/非法返回 0=不启用）。"""

    if isinstance(value, bool):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(BALANCE_DENOMINATOR, number))


def should_skip_by_overflow(balance, threshold):
    """空闲行程防溢出跳过判定：返回 (should_skip, reason)。"""

    limit = normalize_overflow_threshold(threshold)
    if limit <= 0:
        return False, ""
    if balance is None or isinstance(balance, bool):
        return False, "balance_unreadable"
    try:
        current = int(balance)
    except (TypeError, ValueError):
        return False, "balance_unreadable"
    if current <= limit:
        return True, "balance_within_threshold"
    return False, ""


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
    claim_mode=None,
    target_reached=False,
):
    """结算页下一步动作（纯逻辑，供流程与测试共用）。

    - score → score_continue（点空白处继续）
    - claim（待领奖）：
        * 开启领奖（claim_mode=claim 或 claim_enabled=True）→ claim
        * 未领奖且还有局数且未达分数目标 → replay（「重新挑战」）
        * 否则 → stay（停在结算页）或 skip_exit（「跳过并退出」）
    - receipt（已领奖）：还有局数且未达分数目标 → exit_restart，否则 exit
    - failed（营业失败，算一局）：还有局数且未达分数目标 → exit_restart，否则 exit
    - 其它 → unknown
    """

    page = str(page or "unknown")
    if page == "score":
        return "score_continue"
    if claim_mode is not None:
        resolved = normalize_claim_mode(claim_mode)
        use_claim = bool(resolved == CLAIM_MODE_CLAIM and claim_enabled)
        stay = resolved == CLAIM_MODE_STAY or (resolved == CLAIM_MODE_CLAIM and not claim_enabled and leave_at_settlement)
    else:
        use_claim = bool(claim_enabled)
        stay = bool(leave_at_settlement)
    can_continue = rounds_done < max_rounds and not target_reached
    if page == "claim":
        if use_claim:
            return "claim"
        if can_continue:
            return "replay"
        return "stay" if stay else "skip_exit"
    if page in ("receipt", "failed"):
        return "exit_restart" if can_continue else "exit"
    return "unknown"


# ---------------------------------------------------------------------------
# 分数目标 / 领奖三态 / 经营评分 OCR 解析
# ---------------------------------------------------------------------------


def normalize_score_target(value):
    """归一化咖啡分数目标：15000 / 25000 / max（冲最高分）。"""

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = int(value)
        if number == 15000:
            return SCORE_TARGET_15000
        if number == 25000:
            return SCORE_TARGET_25000
        return SCORE_TARGET_MAX
    raw = normalize_text(value).lower()
    if raw in (SCORE_TARGET_15000, "15000分", "1.5w", "1.5万", "保底", "达标"):
        return SCORE_TARGET_15000
    if raw in (SCORE_TARGET_25000, "25000分", "25000上限", "25000分上限", "2.5w", "2.5万", "上限"):
        return SCORE_TARGET_25000
    return SCORE_TARGET_MAX


def score_target_limit(target):
    """返回目标分数整数值；max（冲最高分）返回 None。"""

    return SCORE_TARGET_VALUES.get(normalize_score_target(target), None)


def score_target_label(target):
    return SCORE_TARGET_LABELS.get(normalize_score_target(target), SCORE_TARGET_LABELS[SCORE_TARGET_MAX])


def score_reached_target(score, target):
    """是否已达到配置的分数目标；score 为 None 或 target=max 时返回 False。"""

    if score is None:
        return False
    limit = score_target_limit(target)
    if limit is None:
        return False
    try:
        return int(score) >= int(limit)
    except (TypeError, ValueError):
        return False


def _parse_int_token(text):
    """从单个文本里提取纯整数（允许逗号分隔）；非数字或越界返回 None。"""

    clean = normalize_text(text).replace(",", "").replace("，", "")
    match = re.fullmatch(r"(\d{1,7})(?:分|杯|单)?", clean)
    if not match:
        return None
    return int(match.group(1))


def _parse_labeled_number(texts, label, max_value):
    """从 OCR 文本序列里读取 `label` 对应的数值（支持同行与相邻下一项；冲突返回 None）。"""

    if not texts:
        return None
    label_norm = normalize_text(label)
    items = [normalize_text(item) for item in texts]
    readings = set()
    for index, text in enumerate(items):
        if label_norm not in text:
            continue
        after = text.split(label_norm, 1)[1].lstrip(":： ")
        if "/" in after:
            continue
        match = re.match(r"([\d,，]{1,9})(?!\d)", after)
        if match:
            value = int(match.group(1).replace(",", "").replace("，", ""))
            if 0 <= value <= max_value:
                readings.add(value)
                continue
        if after == "" and index + 1 < len(items):
            next_value = _parse_int_token(items[index + 1])
            if next_value is not None and 0 <= next_value <= max_value:
                readings.add(next_value)
    if len(readings) != 1:
        return None
    return readings.pop()


def _parse_labeled_number_from_boxes(boxes, label, max_value):
    """同行 OCR 框定位：标签右侧最近且水平对齐的纯数字框（无或冲突返回 None）。"""

    if not boxes:
        return None
    label_boxes = find_boxes(boxes, label, exact=False)
    if len(label_boxes) != 1:
        return None
    anchor = label_boxes[0]
    if not hasattr(anchor, "x") or not hasattr(anchor, "y"):
        return None
    a_cx, a_cy = box_center(anchor)
    a_right = anchor.x + anchor.width
    candidates = []
    for box in boxes:
        if box is anchor or not hasattr(box, "x") or not hasattr(box, "y"):
            continue
        value = _parse_int_token(box_text(box))
        if value is None or not (0 <= value <= max_value):
            continue
        cx, cy = box_center(box)
        if cx <= a_right:
            continue
        row_tol = max(24.0, float(anchor.height) * 1.2)
        if abs(cy - a_cy) > row_tol:
            continue
        candidates.append((box.x - a_right, value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    # 若最近的与次近的距离几乎相同且数值不同，判为歧义返回 None
    if len(candidates) >= 2 and candidates[1][0] - candidates[0][0] <= 10.0 and candidates[1][1] != candidates[0][1]:
        return None
    return candidates[0][1]


def parse_business_score(texts, boxes=None):
    """读取评分页「经营评分」数值（0~999999）；缺失/冲突返回 None。"""

    score = _parse_labeled_number(texts, SETTLEMENT_SCORE_LABEL, MAX_VALID_SCORE)
    if score is not None:
        return score
    return _parse_labeled_number_from_boxes(boxes, SETTLEMENT_SCORE_LABEL, MAX_VALID_SCORE)


def parse_completed_orders(texts, boxes=None):
    """读取评分页「完成订单数量」数值（0~999）；缺失/冲突返回 None。"""

    count = _parse_labeled_number(texts, SETTLEMENT_SCORE_ORDERS, MAX_VALID_ORDERS)
    if count is not None:
        return count
    return _parse_labeled_number_from_boxes(boxes, SETTLEMENT_SCORE_ORDERS, MAX_VALID_ORDERS)


def normalize_claim_mode(value):
    """归一化领奖三态：skip / claim / stay。"""

    raw = normalize_text(value).lower()
    if raw in (CLAIM_MODE_CLAIM, "领奖", "领取", "领取奖励"):
        return CLAIM_MODE_CLAIM
    if raw in (CLAIM_MODE_STAY, "停在结算页", "停留", "保留", "暂停", "pause", "keep"):
        return CLAIM_MODE_STAY
    return CLAIM_MODE_SKIP


def claim_mode_label(mode):
    return CLAIM_MODE_LABELS.get(normalize_claim_mode(mode), CLAIM_MODE_LABELS[CLAIM_MODE_SKIP])


def resolve_claim_mode(claim_mode_raw=None, claim_reward_bool=False, leave_at_settlement_bool=False):
    """合并三态配置与旧布尔键（向后兼容 Claim Coffee Reward / Coffee Leave At Settlement）。"""

    raw = normalize_text(claim_mode_raw).lower()
    if raw in (CLAIM_MODE_CLAIM, "领奖", "领取", "领取奖励"):
        return CLAIM_MODE_CLAIM
    if raw in (CLAIM_MODE_STAY, "停在结算页", "停留", "保留", "暂停", "pause", "keep"):
        return CLAIM_MODE_STAY
    if claim_reward_bool:
        return CLAIM_MODE_CLAIM
    if leave_at_settlement_bool:
        return CLAIM_MODE_STAY
    return CLAIM_MODE_SKIP


# ---------------------------------------------------------------------------
# 牛奶打发：精准 / 黄区连打 / 黄区连点 + 延迟补偿
# ---------------------------------------------------------------------------


def normalize_milk_mode(value):
    """归一化牛奶打发模式：precise / yellow_mash / yellow_tap_comp。"""

    raw = normalize_text(value).lower()
    if raw in (MILK_MODE_YELLOW_MASH, "黄区连打", "连打", "mash"):
        return MILK_MODE_YELLOW_MASH
    if raw in (
        MILK_MODE_YELLOW_TAP_COMP,
        "黄区连点+延迟补偿",
        "黄区连点",
        "延迟补偿",
        "tap_comp",
        "comp",
    ):
        return MILK_MODE_YELLOW_TAP_COMP
    return MILK_MODE_PRECISE


def milk_mode_label(mode):
    return MILK_MODE_LABELS.get(normalize_milk_mode(mode), MILK_MODE_LABELS[MILK_MODE_PRECISE])


def clamp_milk_mash_interval(value, default=DEFAULT_MILK_MASH_INTERVAL):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_MILK_MASH_INTERVAL, min(MAX_MILK_MASH_INTERVAL, number))


def clamp_milk_latency_seconds(ms_value, default_ms=DEFAULT_MILK_LATENCY_MS):
    try:
        number = float(ms_value)
    except (TypeError, ValueError):
        number = float(default_ms)
    clamped_ms = max(MIN_MILK_LATENCY_MS, min(MAX_MILK_LATENCY_MS, number))
    return clamped_ms / 1000.0


def clamp_preread_window(value, default=DEFAULT_PREREAD_WINDOW_SECONDS):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.5, min(8.0, number))


def clamp_max_redo(value, default=DEFAULT_MAX_REDO):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_REDO_LIMIT, number))


def estimate_arrow_velocity(history, max_age_seconds=0.35):
    """根据 (timestamp, arrow_y) 历史估计箭头竖直速度（px/s），抑制单帧跳变。"""

    if not history or len(history) < 2:
        return 0.0
    latest_t, latest_y = history[-1]
    samples = [
        (float(t), float(y))
        for t, y in history
        if latest_t - float(t) <= max_age_seconds and latest_t >= float(t)
    ]
    if len(samples) < 2:
        return 0.0
    first_t, first_y = samples[0]
    dt = float(latest_t) - first_t
    if dt < 0.01:
        return 0.0
    velocity = (float(latest_y) - first_y) / dt
    if abs(velocity) > MAX_ARROW_VELOCITY_PX_PER_SEC:
        return MAX_ARROW_VELOCITY_PX_PER_SEC if velocity > 0 else -MAX_ARROW_VELOCITY_PX_PER_SEC
    return velocity


def predict_arrow_y(arrow_y, velocity, latency_seconds):
    """按速度与延迟补偿预测未来箭头 y 坐标。"""

    if arrow_y is None:
        return None
    if latency_seconds <= 0.0:
        return float(arrow_y)
    return float(arrow_y) + float(velocity) * float(latency_seconds)


def decide_milk_press(
    *,
    mode,
    arrow_y,
    target_range,
    margin,
    armed,
    pressed_target_center,
    target_change_pixels,
    now,
    last_press_time,
    min_interval,
    mash_interval=DEFAULT_MILK_MASH_INTERVAL,
    velocity=0.0,
    latency_seconds=0.0,
):
    """step4 牛奶打发按键决策：返回 (should_press, next_armed, predicted_y, reason)。"""

    resolved_mode = normalize_milk_mode(mode)
    target_start, target_end = target_range
    target_center = (target_start + target_end) // 2
    low = target_start - margin
    high = target_end + margin
    inside_now = low <= arrow_y <= high
    predicted_y = float(arrow_y)
    if resolved_mode == MILK_MODE_PRECISE:
        next_armed = armed
        if not inside_now:
            next_armed = True
        if (
            pressed_target_center is not None
            and abs(target_center - pressed_target_center) >= target_change_pixels
        ):
            next_armed = True
        should_press = bool(
            next_armed and inside_now and (now - last_press_time >= min_interval)
        )
        return should_press, (False if should_press else next_armed), predicted_y, "precise"

    if resolved_mode == MILK_MODE_YELLOW_MASH:
        should_press = bool(inside_now and (now - last_press_time >= mash_interval))
        return should_press, True, predicted_y, "yellow_mash"

    # yellow_tap_comp：当前帧或延迟补偿预测帧进入黄区即触发连点
    predicted_y = predict_arrow_y(arrow_y, velocity, latency_seconds)
    inside_pred = predicted_y is not None and (low <= predicted_y <= high)
    in_window = inside_now or inside_pred
    should_press = bool(in_window and (now - last_press_time >= mash_interval))
    reason = "yellow_tap_comp_pred" if (inside_pred and not inside_now) else "yellow_tap_comp"
    return should_press, True, predicted_y, reason


# ---------------------------------------------------------------------------
# 送错重做 / 失败杯数统计
# ---------------------------------------------------------------------------


def unexpected_lit_candidates(observation):
    """找出「选中标记已点亮但不在本步目标匹配列表内」的候选项（误选检测）。

    仅在 target_matches 非空且 marker_states 非空时判定，避免过渡空帧误报。
    """

    matches = tuple(getattr(observation, "target_matches", ()) or ())
    states = tuple(getattr(observation, "marker_states", ()) or ())
    step = getattr(observation, "step", None)
    candidates = tuple(getattr(step, "candidates", ()) or ())
    if not matches or not states:
        return ()
    expected = {match.candidate_index for match in matches}
    unexpected = []
    for index, is_lit in enumerate(states):
        if is_lit and index not in expected and index < len(candidates):
            unexpected.append((index, candidates[index]))
    return tuple(unexpected)


def has_wrong_order_signal(texts):
    """OCR 是否出现送错/制作错误/重做信号（排除营业失败结算页）。"""

    if not texts or texts_contain(texts, SETTLEMENT_FAILED):
        return False
    return any(texts_contain(texts, token) for token in WRONG_ORDER_TEXTS)


def find_redo_button(boxes):
    """查找唯一的重做按钮 OCR 框（重新制作 / 倒掉重做 / 重做）；0 或 >1 个返回 None。"""

    if not boxes:
        return None
    for token in REDO_BUTTON_TEXTS:
        matches = find_boxes(boxes, token, exact=True)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return None
    return None


def summarize_cup_stats(*, cups_attempted, cups_failed, cups_redone=0, orders_completed_ocr=None):
    """汇总杯数统计；若有 OCR 完成订单数则优先采用。"""

    attempted = max(0, int(cups_attempted or 0))
    failed = max(0, int(cups_failed or 0))
    redone = max(0, int(cups_redone or 0))
    if orders_completed_ocr is not None:
        succeeded = max(0, int(orders_completed_ocr))
    else:
        succeeded = max(0, attempted - failed)
    return {
        "cups_attempted": attempted,
        "cups_failed": failed,
        "cups_redone": redone,
        "cups_succeeded": succeeded,
    }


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
