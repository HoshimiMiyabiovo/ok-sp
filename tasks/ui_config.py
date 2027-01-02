"""任务设置 UI 规范、主从配置桥接与旧配置迁移（ok-ef / ok-ap 标准）。

职责：
1. 统一把各任务面向用户的精简中文配置项映射到内部流程/规则使用的规范键；
2. 主从配置桥接：一条龙（OneDragonTask）只保留步骤勾选，运行历练/战斗/活动步骤时
   实时读取对应独立任务（可见卡片 StaminaTask / AutoCombatTask，以及隐藏活动壳
   CoffeeWorkshopFlowTask / ScarletGambitFlowTask / HilbertHotelFlowTask）的配置，
   同时兼容离线单测直接向宿主 config 传入旧英文键覆盖；
3. 旧配置文件幂等迁移：把旧版英文键/平铺在 OneDragonTask.json 里的用户自定义设置
   自动迁移到新的中文主从配置文件中，不丢用户配置、不残留 300+ 内部开发键。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

from tasks import training_dungeons, training_goal

# ---------------- 公共中文配置读取工具 ----------------


def cfg_get(config, primary_key: str, legacy_key: str | None = None, default=None):
    """优先读取新中文键，未配置时回退旧英文键（兼容单测与旧配置）。"""
    if isinstance(config, dict):
        if primary_key in config and config[primary_key] is not None:
            return config[primary_key]
        if legacy_key and legacy_key in config and config[legacy_key] is not None:
            return config[legacy_key]
    return default


def cfg_bool(config, primary_key: str, legacy_key: str | None = None, default: bool = False) -> bool:
    value = cfg_get(config, primary_key, legacy_key, default)
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return bool(default)
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")


def cfg_int(config, primary_key: str, legacy_key: str | None = None, default: int = 0) -> int:
    value = cfg_get(config, primary_key, legacy_key, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def cfg_float(config, primary_key: str, legacy_key: str | None = None, default: float = 0.0) -> float:
    value = cfg_get(config, primary_key, legacy_key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def cfg_str(config, primary_key: str, legacy_key: str | None = None, default: str = "") -> str:
    value = cfg_get(config, primary_key, legacy_key, default)
    if value is None:
        return str(default)
    return str(value).strip()


# ---------------- 枚举中文选项 <-> 内部值 ----------------

TRAINING_MULTIPLIER_LABELS = (
    "单倍 (30精力)",
    "双倍 (60精力)",
    "自动 (优先双倍)",
)
TRAINING_MULTIPLIER_TO_INTERNAL = {
    "单倍 (30精力)": "single",
    "双倍 (60精力)": "double",
    "自动 (优先双倍)": "auto",
    "single": "single",
    "double": "double",
    "auto": "auto",
    "1": "single",
    "2": "double",
}
TRAINING_MULTIPLIER_FROM_INTERNAL = {
    "single": "单倍 (30精力)",
    "double": "双倍 (60精力)",
    "auto": "自动 (优先双倍)",
    "1": "单倍 (30精力)",
    "2": "双倍 (60精力)",
}

# 按历练分类拆分副本下拉键：经 sub_configs 联动后界面只显示当前分类的 1 个下拉框
TRAINING_CATEGORY_DUNGEON_KEYS = {
    "日常筹备": "日常筹备副本",
    "潜质探索": "潜质探索副本",
    "行装整顿": "行装整顿副本",
    "手法积累": "手法积累副本",
    "重案回顾": "重案回顾副本",
}

COFFEE_MODE_TO_INTERNAL = {
    "日常营业": "daily",
    "峰值营业": "peak",
    "daily": "daily",
    "peak": "peak",
}
COFFEE_MODE_FROM_INTERNAL = {"daily": "日常营业", "peak": "峰值营业"}

COFFEE_CLAIM_MODE_TO_INTERNAL = {
    "跳过不领奖": "skip",
    "领取奖励": "claim",
    "停在结算页": "stay",
    "skip": "skip",
    "claim": "claim",
    "stay": "stay",
}
COFFEE_CLAIM_MODE_FROM_INTERNAL = {
    "skip": "跳过不领奖",
    "claim": "领取奖励",
    "stay": "停在结算页",
}

COFFEE_MILK_MODE_TO_INTERNAL = {
    "精准节拍": "precise",
    "快速连按": "mash",
    "precise": "precise",
    "mash": "mash",
}
COFFEE_MILK_MODE_FROM_INTERNAL = {"precise": "精准节拍", "mash": "快速连按"}

VINE_STRATEGY_TO_INTERNAL = {
    "经典策略": "classic",
    "增强推演": "enhanced",
    "同色优先": "flush",
    "E_s 策略": "e_s",
    "classic": "classic",
    "enhanced": "enhanced",
    "flush": "flush",
    "e_s": "e_s",
}
VINE_STRATEGY_FROM_INTERNAL = {
    "classic": "经典策略",
    "enhanced": "增强推演",
    "flush": "同色优先",
    "e_s": "E_s 策略",
}

VINE_PROGRESS_TO_INTERNAL = {
    "逐关推进": "advance",
    "重复当前关": "repeat",
    "advance": "advance",
    "repeat": "repeat",
}
VINE_PROGRESS_FROM_INTERNAL = {"advance": "逐关推进", "repeat": "重复当前关"}

VINE_MULT_TO_INTERNAL = {
    "单倍": "1",
    "双倍": "2",
    "三倍": "3",
    "自动选最高": "auto",
    "1": "1",
    "2": "2",
    "3": "3",
    "auto": "auto",
}
VINE_MULT_FROM_INTERNAL = {"1": "单倍", "2": "双倍", "3": "三倍", "auto": "自动选最高"}

HOTEL_CARD_STRATEGY_TO_INTERNAL = {
    "固定选中间": "middle",
    "按关键词选卡": "keyword",
    "按阵容选卡": "roster",
    "middle": "middle",
    "keyword": "keyword",
    "roster": "roster",
}
HOTEL_CARD_STRATEGY_FROM_INTERNAL = {
    "middle": "固定选中间",
    "keyword": "按关键词选卡",
    "roster": "按阵容选卡",
}

HOTEL_KEEP_LABEL = "沿用当前"

TELEGRAPH_DRAG_MODE_LABELS = ("横向优先", "纵向优先", "自动")
TELEGRAPH_DRAG_MODE_TO_INTERNAL = {
    "横向优先": "horizontal_first",
    "纵向优先": "vertical_first",
    "自动": "auto",
    "horizontal_first": "horizontal_first",
    "vertical_first": "vertical_first",
    "auto": "auto",
}
TELEGRAPH_DRAG_MODE_FROM_INTERNAL = {
    "horizontal_first": "横向优先",
    "vertical_first": "纵向优先",
    "auto": "自动",
}

GIFT_POLICY_LABELS = ("仅红心喜爱", "红心优先")
GIFT_POLICY_TO_INTERNAL = {
    "仅红心喜爱": "favorite_only",
    "红心优先": "favorite_first",
    "favorite_only": "favorite_only",
    "favorite_first": "favorite_first",
}
GIFT_POLICY_FROM_INTERNAL = {
    "favorite_only": "仅红心喜爱",
    "favorite_first": "红心优先",
}

GIFT_RARITY_LABELS = ("优先紫色（保留金色）", "金色优先", "紫色优先（含金色）")
GIFT_RARITY_TO_INTERNAL = {
    "优先紫色（保留金色）": "purple_keep_gold",
    "金色优先": "gold_first",
    "紫色优先（含金色）": "purple_with_gold",
    "purple_keep_gold": "purple_keep_gold",
    "gold_first": "gold_first",
    "purple_with_gold": "purple_with_gold",
}
GIFT_RARITY_FROM_INTERNAL = {
    "purple_keep_gold": "优先紫色（保留金色）",
    "gold_first": "金色优先",
    "purple_with_gold": "紫色优先（含金色）",
}

BOUNTY_CATEGORY_MODE_LABELS = ("仅巡街清剿", "巡街与讨伐", "全部战斗类")
BOUNTY_CATEGORY_MODE_TO_INTERNAL = {
    "仅巡街清剿": "patrol_only",
    "巡街与讨伐": "patrol_and_boss",
    "全部战斗类": "all_combat",
    "patrol_only": "patrol_only",
    "patrol_and_boss": "patrol_and_boss",
    "all_combat": "all_combat",
}
BOUNTY_CATEGORY_MODE_FROM_INTERNAL = {
    "patrol_only": "仅巡街清剿",
    "patrol_and_boss": "巡街与讨伐",
    "all_combat": "全部战斗类",
}


# ---------------- 子任务中文配置 -> 内部运行时键转换 ----------------


def normalize_training_multiplier(value) -> str:
    raw = str(value if value is not None else "single").strip()
    return TRAINING_MULTIPLIER_TO_INTERNAL.get(raw, TRAINING_MULTIPLIER_TO_INTERNAL.get(raw.lower(), "single"))


def resolve_stamina_dungeon(config) -> tuple[str, str]:
    """从新中文键或旧英文键解析 (category, dungeon)。"""
    category = cfg_str(config, "历练分类", "Training Category", "日常筹备")
    if category == training_goal.GOAL_TAB_TEXT or category not in TRAINING_CATEGORY_DUNGEON_KEYS:
        category = "日常筹备"
    dungeon_key = TRAINING_CATEGORY_DUNGEON_KEYS[category]
    default_dungeon = training_dungeons.dungeon_names(category)[0]
    dungeon = cfg_str(config, dungeon_key, "Training Dungeon", default_dungeon)
    return category, dungeon or default_dungeon


def stamina_config_to_runtime(config: dict | None) -> dict:
    """将历练清体力（StaminaTask）的中文配置映射为流程 Mixin 使用的运行时键。"""
    src = dict(config or {})
    raw_category = cfg_str(src, "历练分类", "Training Category", "日常筹备")
    follow_goal = (
        raw_category == training_goal.GOAL_TAB_TEXT
        or cfg_bool(src, "跟随培养目标", "Training Follow Goal", False)
    )
    goal_scope = training_goal.normalize_goal_scope(
        cfg_str(src, "培养目标材料范围", "Training Goal Scope", "全部材料")
    )
    raw_fallback = cfg_get(
        src,
        "无目标兜底副本",
        training_goal.CONFIG_GOAL_FALLBACK,
        training_goal.GOAL_FALLBACK_AUTO_LABEL,
    )
    norm_fallback, fb_error = training_goal.normalize_goal_fallback(raw_fallback)
    goal_fallback = raw_fallback if fb_error else norm_fallback
    category, dungeon = resolve_stamina_dungeon(src)
    mult_internal = normalize_training_multiplier(
        cfg_get(src, "领奖倍率", "Training Multiplier",
                src.get("Claim Reward Multiplier", "single"))
    )
    claim_mult = 2 if mult_internal == "double" else 1
    drain_all = cfg_bool(src, "清空体力", "Training Drain All", False)
    max_runs = max(1, cfg_int(src, "最大场次", "Training Max Runs",
                              cfg_int(src, "Max Dungeon Runs", None, 1)))
    budget = max(0, cfg_int(src, "精力预算", "Training Stamina Budget", 0))
    reserve = max(0, cfg_int(src, "预留精力", "Training Reserve Stamina", 0))
    fight = cfg_bool(src, "副本内自动战斗", "Fight In Dungeon", True)
    advanced = cfg_bool(src, "高级选项", None, False)
    queue = cfg_str(src, "多副本队列", "Training Queue", "") if (advanced or "Training Queue" in src) else ""
    repeat_in_place = (
        cfg_bool(src, "结算直接再来一次", "Training Repeat In Place", False)
        if (advanced or "Training Repeat In Place" in src)
        else False
    )
    auto_skip_locked = cfg_bool(src, "未解锁自动换本", "Auto Skip Locked Dungeon", True)
    return {
        "Training Category": category,
        "Training Dungeon": dungeon,
        "Training Follow Goal": follow_goal,
        "Training Goal Scope": goal_scope,
        training_goal.CONFIG_GOAL_FALLBACK: goal_fallback,
        "Training Multiplier": mult_internal,
        "Claim Reward Multiplier": claim_mult,
        "Training Drain All": drain_all,
        "Training Max Runs": max_runs,
        "Max Dungeon Runs": max_runs,
        "Training Stamina Budget": budget,
        "Training Reserve Stamina": reserve,
        "Training Queue": queue,
        "Training Repeat In Place": repeat_in_place,
        "Auto Skip Locked Dungeon": auto_skip_locked,
        "Fight In Dungeon": fight,
    }


def combat_config_to_runtime(config: dict | None) -> dict:
    """将自动战斗（AutoCombatTask）的中文配置映射为 BaseCombatTask 使用的运行时键。"""
    src = dict(config or {})
    react_flash = cfg_bool(src, "红黄闪光化解/闪避", "React to Flash", True)
    react_audio = cfg_bool(src, "闪光提示音辅助", "React to Flash Audio", True) if react_flash else False
    return {
        "Use Ultimate": cfg_bool(src, "释放终结技（大招）", "Use Ultimate", True),
        "Quickswap Mode": cfg_bool(src, "合轴模式", "Quickswap Mode", True),
        "React to Flash": react_flash,
        "React to Flash Audio": react_audio,
        "Switch to Healer before and after Combat": cfg_bool(
            src, "战前战后切治疗", "Switch to Healer before and after Combat", False),
        "Max Combat Seconds": max(1, cfg_int(src, "单轮最长战斗（秒）", "Max Combat Seconds", 600)),
    }


def coffee_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    mode_raw = cfg_str(src, "营业模式", "Coffee Mode", "daily")
    mode = COFFEE_MODE_TO_INTERNAL.get(mode_raw, mode_raw.lower() if mode_raw else "daily")
    claim_raw = cfg_str(src, "结算处理", "Coffee Claim Mode", "")
    if not claim_raw:
        if cfg_bool(src, "Claim Coffee Reward", None, False):
            claim_mode = "claim"
        elif cfg_bool(src, "Coffee Leave At Settlement", None, False):
            claim_mode = "stay"
        else:
            claim_mode = "skip"
    else:
        claim_mode = COFFEE_CLAIM_MODE_TO_INTERNAL.get(claim_raw, "skip")
    milk_raw = cfg_str(src, "牛奶打发模式", "Coffee Milk Mode", "precise")
    milk = COFFEE_MILK_MODE_TO_INTERNAL.get(milk_raw, "precise")
    budget = max(0, cfg_int(src, "领奖行程预算", "Coffee Claim Budget", 0))
    overflow_threshold = max(0, min(300, cfg_int(
        src, "空闲行程防溢出上限", "Coffee Overflow Threshold", 0)))
    return {
        "Coffee Mode": mode,
        "Max Coffee Rounds": max(1, cfg_int(src, "最多营业局数", "Max Coffee Rounds", 1)),
        "Coffee Claim Mode": claim_mode,
        "Claim Coffee Reward": claim_mode == "claim",
        "Coffee Leave At Settlement": claim_mode == "stay",
        "Coffee Claim Budget": budget,
        "Coffee Overflow Threshold": overflow_threshold,
        "Coffee Milk Mode": milk,
    }


def vine_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    strat_raw = cfg_str(src, "打牌策略", "Strategy", "classic")
    prog_raw = cfg_str(src, "关卡模式", "Progress Mode", "advance")
    mult_raw = cfg_str(src, "领奖倍率", "Claim Reward Multiplier", "1")
    claim_rewards = cfg_bool(src, "领取奖励", "Claim Rewards", False)
    strategy_internal = VINE_STRATEGY_TO_INTERNAL.get(strat_raw, "classic")
    kurati_flush = cfg_bool(src, "库拉蒂主动弃牌追同族", "Kurati Flush", False)
    allow_sell = cfg_bool(src, "满槽自动卖知情者换卡", "Allow Sell Knower", False)
    return {
        "Strategy": strategy_internal,
        "Kurati Flush": kurati_flush,
        "Allow Sell Knower": allow_sell if (strategy_internal == "e_s" or "Allow Sell Knower" in src) else False,
        "Progress Mode": VINE_PROGRESS_TO_INTERNAL.get(prog_raw, "advance"),
        "Max Games": max(1, cfg_int(src, "最多局数", "Max Games", 1)),
        "Only Advise": cfg_bool(src, "仅输出建议（不操作）", "Only Advise", False),
        "Auto Retry On Fail": cfg_bool(src, "失败自动重开", "Auto Retry On Fail", True),
        "Claim Rewards": claim_rewards,
        "Max Claim Count": max(0, cfg_int(src, "最多领取份数", "Max Claim Count", 0)) if claim_rewards else 0,
        "Claim Reward Multiplier": VINE_MULT_TO_INTERNAL.get(mult_raw, "1"),
        "Claim Reserve Stamina": max(0, cfg_int(src, "预留行程", "Claim Reserve Stamina", 0)),
    }


def hotel_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    level = cfg_str(src, "关卡", "Hotel Level", "")
    if level == HOTEL_KEEP_LABEL:
        level = ""
    diff = cfg_str(src, "难度", "Hotel Difficulty", "")
    if diff == HOTEL_KEEP_LABEL:
        diff = ""
    card_raw = cfg_str(src, "选卡策略", "Hotel Card Strategy", "middle")
    claim = cfg_bool(src, "自动领取住宿激励", "Hotel Claim Incentive", False)
    return {
        "Hotel Level": level,
        "Hotel Difficulty": diff,
        "Hotel Card Strategy": HOTEL_CARD_STRATEGY_TO_INTERNAL.get(card_raw, "middle"),
        "Hotel Claim Incentive": claim,
        "Hotel Incentive Budget": cfg_int(src, "激励预算", "Hotel Incentive Budget", 60),
        "Hotel Incentive Priority Double": cfg_bool(src, "优先双倍激励", "Hotel Incentive Priority Double", True),
        "Hotel Incentive Drops": cfg_str(src, "指定掉落", "Hotel Incentive Drops", ""),
    }


def telegraph_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    mode_raw = cfg_str(src, "L形拖拽方向", "Telegraph Drag Mode", "horizontal_first")
    return {
        "Run Daily Telegraph": cfg_bool(src, "启用每日发报", "Run Daily Telegraph", False),
        "Telegraph Drag Mode": TELEGRAPH_DRAG_MODE_TO_INTERNAL.get(mode_raw, "horizontal_first"),
        "Telegraph Auto Claim": cfg_bool(src, "交付后自动领奖", "Telegraph Auto Claim", True),
        "Telegraph Skip Insufficient": cfg_bool(src, "讯息不足时跳过", "Telegraph Skip Insufficient", True),
        "Telegraph Drag Retries": max(1, min(4, cfg_int(src, "单栏拖拽重试次数", "Telegraph Drag Retries", 2))),
    }


def partner_gift_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    policy_raw = cfg_str(src, "礼物筛选策略", "Gift Policy", "favorite_only")
    rarity_raw = cfg_str(src, "品质偏好", "Gift Rarity Mode", "purple_keep_gold")
    # 2026-12-30 实机校准：侧写页「赠礼」按钮兜底点 + 赠送礼物页左下两格礼物比例；
    # 旧 `configs/*.json` 没有这两个键时直接用校准值，运行期 `Gift Slot Boxes` 支持
    # 归一化字符串 `x,y,w,h`（见 tasks/partner_gift.py::_gift_resolve_slot_boxes）。
    from tasks import partner_gift_rules as gift_rules

    return {
        "Run Partner Gift": cfg_bool(src, "启用同谋赠礼", "Run Partner Gift", False),
        "Gift Target Partners": cfg_str(src, "目标角色", "Gift Target Partners", ""),
        "Gift Policy": GIFT_POLICY_TO_INTERNAL.get(policy_raw, "favorite_only"),
        "Gift Rarity Mode": GIFT_RARITY_TO_INTERNAL.get(rarity_raw, "purple_keep_gold"),
        "Gift Max Per Partner": max(1, min(5, cfg_int(src, "每人每日赠送次数", "Gift Max Per Partner", 3))),
        "Gift Skip Max Affinity": cfg_bool(src, "跳过满好感角色", "Gift Skip Max Affinity", True),
        "Gift Max Partners": max(1, min(10, cfg_int(src, "单次最多处理角色数", "Gift Max Partners", 3))),
        "Gift Tab Point": "%.5f,%.5f" % gift_rules.LIVE_GIFT_TAB_POINT,
        "Gift Slot Boxes": [
            "%.5f,%.5f,%.5f,%.5f" % ratio for ratio in gift_rules.LIVE_GIFT_SLOT_RATIOS
        ],
    }


def bounty_config_to_runtime(config: dict | None) -> dict:
    src = dict(config or {})
    mode_raw = cfg_str(src, "允许悬赏类型", "Bounty Category Mode", "patrol_only")
    return {
        "Run Auto Bounty": cfg_bool(src, "启用自动悬赏", "Run Auto Bounty", False),
        "Bounty Category Mode": BOUNTY_CATEGORY_MODE_TO_INTERNAL.get(mode_raw, "patrol_only"),
        "Bounty Max Stars": max(1, min(5, cfg_int(src, "最高接取星级", "Bounty Max Stars", 3))),
        "Bounty Max Rounds": max(1, min(10, cfg_int(src, "最多完成轮数", "Bounty Max Rounds", 3))),
        "Bounty Auto Claim": cfg_bool(src, "自动领取已完成奖励", "Bounty Auto Claim", True),
        "Bounty Auto Combat": cfg_bool(src, "自动战斗", "Bounty Auto Combat", True),
        "Bounty Skip Threshold Warning": cfg_bool(src, "跳过门槛不足悬赏", "Bounty Skip Threshold Warning", True),
    }


# ---------------- 已注册子任务查找与配置桥接上下文 ----------------


def lookup_registered_task(host, task_class):
    """在宿主 executor 的 onetime_tasks / trigger_tasks 里查找已注册的任务实例。"""
    getter = getattr(host, "get_task_by_class", None)
    if callable(getter):
        try:
            found = getter(task_class)
            if found is not None:
                return found
        except Exception:
            pass
    executor = getattr(host, "executor", None) or getattr(host, "_executor", None)
    if executor is None:
        return None
    for attr in ("onetime_tasks", "trigger_tasks"):
        for task in getattr(executor, attr, None) or ():
            if isinstance(task, task_class):
                return task
    return None


@contextmanager
def merged_task_config(host, *overlays: dict):
    """临时用子任务配置与宿主显式配置合并视图替代 host.config，退出时无痕恢复。

    合并优先级（低 -> 高）：
    1. overlays 依次叠加（例如基础默认 -> StaminaTask 配置 -> AutoCombatTask 配置）；
    2. host.config 中显式存在的键始终优先（保证单测直接向 FakeOneDragon.config 传参有效；
       而真实 GUI 中 OneDragonTask.config 只有步骤开关，不会覆盖子任务的业务参数）。
    """
    original = getattr(host, "config", None)
    base = dict(original) if isinstance(original, dict) else {}
    merged = {}
    for overlay in overlays:
        if isinstance(overlay, dict):
            merged.update(overlay)
    merged.update(base)
    host.config = merged
    try:
        yield merged
    finally:
        host.config = original


# ---------------- 旧 configs/*.json 幂等迁移 ----------------

_ONEDRAGON_STEP_MIGRATION = (
    ("Run Mall Monthly", "商城月度采购"),
    ("Run Todo Daily", "待办事项"),
    ("Claim Mail", "邮箱领取"),
    ("Run Estate", "城市地产收益"),
    ("Run Estate Dispatch", "城市地产派遣"),
    ("Run Stamina", "历练清体力"),
    ("Run Detective Pass", "侦探行令"),
)
_ONEDRAGON_EXP_DAILY = (
    ("Run Roam Gifts", "漫游足迹礼盒"),
    ("Run Sign In", "活动签到"),
    ("Run Stage Plan", "阶段计划"),
    ("Run Daily Telegraph", "每日发报"),
    ("Run Partner Gift", "同谋赠礼"),
    ("Run Auto Bounty", "自动悬赏"),
    ("Run Active Boost", "补活跃"),
)
_ONEDRAGON_EXP_ACTIVITY = (
    ("Run Coffee Workshop", "咖啡工坊"),
    ("Run Vine Gambit", "红藤秘弈"),
    ("启用希尔伯特旅馆", "希尔伯特旅馆"),
)


def _read_json_dict(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json_dict(path: Path, data: dict) -> bool:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")
        return True
    except OSError:
        return False


# ---------------- 校准常量并入默认配置后：旧默认值一次性重置 ----------------

# (任务配置文件名, 键) → 未校准时的旧默认值。
# 实机校准通过的常量并入任务的 default_config 之后，早先按旧默认值生成的本机
# configs/<Task>.json 仍留着旧值：ok-script 的 Config 只在键缺失时才用默认值补齐，
# 旧值会一直生效（2026-12-27 签到实机坑：Sign Page Title Texts 不含页面真实标题
# 「十四日推演」，页面明明是签到页却判不出来）。启动时把「仍等于旧默认值」的键删掉，
# 下次加载由新默认值补回；使用者改过的值一律不动。
# 幂等：删键后重新补进来的是新默认值，不再等于旧默认值，下次启动自然跳过。
_CALIBRATION_RESETS: tuple[tuple[str, str, object], ...] = (
    # 活动签到（2026-12-27 实机验收）：未校准时的入口/页签键默认全是空串（不猜入口）
    ("SignInTask", "Sign Entry Open Key", ""),
    ("SignInTask", "Sign Entry Texts", ""),
    ("SignInTask", "Sign Entry Open Esc", False),
    ("SignInTask", "Sign Panel Tab Texts", ""),
    ("SignInTask", "Sign Page Title Texts", "活动签到,开幕签到,签到"),
    # 漫游足迹礼盒（2026-12-27 实机验收）：未校准时的档位格/积分区/模板键默认全是空串
    ("RoamGiftTask", "Roam Tier Cells", ""),
    ("RoamGiftTask", "Roam Points Region", ""),
    ("RoamGiftTask", "Roam Ready Feature", ""),
    ("RoamGiftTask", "Roam Checked Feature", ""),
    # 城市地产派遣（2027-01-01 实机截图校准）：旧默认值里的入口区域过宽会撞右下角 0/1
    ("DispatchDailyTask", "Dispatch Assist Entry Region", "0.5,0.0,1.0,0.5"),
)


def _reset_stale_calibration_defaults(folder: Path) -> list[str]:
    """删掉本机任务配置里仍等于旧默认值的校准键，返回被改动的文件描述。"""
    reset_counts: dict[str, int] = {}
    for task_name, key, legacy_default in _CALIBRATION_RESETS:
        data = _read_json_dict(folder / f"{task_name}.json")
        if data is None or key not in data:
            continue
        # 按「类型 + 值」严格比较：json 里 False 与 0 相等，不能把数字 0 当成布尔旧默认值误删
        if type(data[key]) is not type(legacy_default) or data[key] != legacy_default:
            continue
        del data[key]
        if _write_json_dict(folder / f"{task_name}.json", data):
            reset_counts[task_name] = reset_counts.get(task_name, 0) + 1
    return [f"{name}.json(重置 {count} 个旧默认值)" for name, count in reset_counts.items()]


def _migrate_one_dragon_json(folder: Path) -> tuple[bool, dict]:
    """迁移旧版 OneDragonTask.json，并返回同时要分流给子任务的旧覆盖。"""
    path = folder / "OneDragonTask.json"
    old = _read_json_dict(path)
    if not old:
        return False, {}
    legacy_markers = {k for k, _ in _ONEDRAGON_STEP_MIGRATION} | {
        "Max Dungeon Runs", "Fight In Dungeon", "Dungeon Timeout", "Main World Features",
    }
    if not any(k in old for k in legacy_markers):
        # 已是中文版配置：若实验性日常项目里仍残留旧的「一键派遣」，提升到顶层「城市地产派遣」
        exp_daily = old.get("实验性日常项目")
        if isinstance(exp_daily, list) and "一键派遣" in exp_daily:
            updated = dict(old)
            updated["实验性日常项目"] = [x for x in exp_daily if x != "一键派遣"]
            if "城市地产派遣" not in updated:
                updated["城市地产派遣"] = True
            return _write_json_dict(path, updated), {}
        return False, {}

    migrated = {}
    for old_key, new_key in _ONEDRAGON_STEP_MIGRATION:
        if new_key in old:
            migrated[new_key] = bool(old[new_key])
        elif old_key in old:
            migrated[new_key] = bool(old[old_key])
        elif new_key == "城市地产派遣" and isinstance(old.get("实验性日常项目"), list):
            migrated[new_key] = True
        else:
            migrated[new_key] = True

    if isinstance(old.get("实验性日常项目"), list):
        migrated["实验性日常项目"] = [x for x in old["实验性日常项目"] if x != "一键派遣"]
    else:
        migrated["实验性日常项目"] = [
            label for old_key, label in _ONEDRAGON_EXP_DAILY if bool(old.get(old_key, False))
        ]

    if isinstance(old.get("实验性活动项目"), list):
        migrated["实验性活动项目"] = list(old["实验性活动项目"])
    else:
        migrated["实验性活动项目"] = [
            label for old_key, label in _ONEDRAGON_EXP_ACTIVITY if bool(old.get(old_key, False))
        ]

    changed = _write_json_dict(path, migrated)
    return changed, old


def _migrate_stamina_json(folder: Path, od_old: dict) -> bool:
    path = folder / "StaminaTask.json"
    old = _read_json_dict(path)
    if old is None and not od_old:
        return False
    source = dict(old or {})
    # 如果 StaminaTask.json 已经有新中文键，视为已迁移不再覆盖
    if "历练分类" in source:
        return False
    # 合并旧 OneDragonTask.json 里用户改过的历练参数（仅当 StaminaTask.json 缺失或仍是默认值时）
    merged_legacy = dict(source)
    for key in (
        "Training Category", "Training Dungeon", "Training Follow Goal", "Training Goal Scope",
        "Training Multiplier", "Claim Reward Multiplier", "Training Drain All",
        "Training Max Runs", "Max Dungeon Runs", "Training Stamina Budget",
        "Training Reserve Stamina", "Training Queue", "Training Repeat In Place",
        "Fight In Dungeon",
    ):
        if key in od_old and (key not in merged_legacy or merged_legacy[key] in (None, "", 0, 1, False, "single", "日常筹备", "实战锻炼")):
            merged_legacy[key] = od_old[key]

    if not any(k in merged_legacy for k in ("Training Category", "Training Follow Goal", "Max Dungeon Runs", "Claim Reward Multiplier", "Main World Features")):
        return False

    cat, dungeon = resolve_stamina_dungeon(merged_legacy)
    follow_goal = (
        cfg_str(merged_legacy, "Training Category", None, "") == training_goal.GOAL_TAB_TEXT
        or cfg_bool(merged_legacy, "Training Follow Goal", None, False)
    )
    goal_scope_label = training_goal.goal_scope_label(
        cfg_str(merged_legacy, "Training Goal Scope", None, training_goal.GOAL_SCOPE_ALL)
    )
    mult_internal = normalize_training_multiplier(
        merged_legacy.get("Training Multiplier")
        if merged_legacy.get("Training Multiplier") not in (None, "", "single")
        else merged_legacy.get("Claim Reward Multiplier", "single")
    )
    max_runs = max(1, min(8, cfg_int(
        merged_legacy, "Training Max Runs", "Max Dungeon Runs", 1)))
    budget = max(0, min(240, cfg_int(merged_legacy, "Training Stamina Budget", None, 0)))
    reserve = max(0, min(240, cfg_int(merged_legacy, "Training Reserve Stamina", None, 0)))
    queue = cfg_str(merged_legacy, "Training Queue", None, "")
    repeat_in_place = cfg_bool(merged_legacy, "Training Repeat In Place", None, False)
    fight = cfg_bool(merged_legacy, "Fight In Dungeon", None, True)

    new_data = {
        "历练分类": training_goal.GOAL_TAB_TEXT if follow_goal else cat,
        "培养目标材料范围": goal_scope_label,
    }
    for cat_name, d_key in TRAINING_CATEGORY_DUNGEON_KEYS.items():
        new_data[d_key] = dungeon if cat_name == cat else training_dungeons.dungeon_names(cat_name)[0]
    new_data.update({
        "领奖倍率": TRAINING_MULTIPLIER_FROM_INTERNAL.get(mult_internal, "单倍 (30精力)"),
        "清空体力": cfg_bool(merged_legacy, "Training Drain All", None, False),
        "最大场次": max_runs,
        "精力预算": budget,
        "预留精力": reserve,
        "副本内自动战斗": fight,
        "高级选项": bool(queue or repeat_in_place),
        "多副本队列": queue,
        "结算直接再来一次": repeat_in_place,
    })
    return _write_json_dict(path, new_data)


def _migrate_combat_json(folder: Path, od_old: dict) -> bool:
    path = folder / "AutoCombatTask.json"
    old = _read_json_dict(path)
    if old is None:
        return False
    if "释放终结技（大招）" in old:
        return False
    if not any(k in old for k in ("Use Ultimate", "React to Flash", "Combat Features")):
        return False
    new_data = {
        "_enabled": bool(old.get("_enabled", False)),
        "释放终结技（大招）": cfg_bool(old, "Use Ultimate", None, cfg_bool(od_old, "Use Ultimate", None, True)),
        "合轴模式": cfg_bool(old, "Quickswap Mode", None, cfg_bool(od_old, "Quickswap Mode", None, True)),
        "红黄闪光化解/闪避": cfg_bool(old, "React to Flash", None, cfg_bool(od_old, "React to Flash", None, True)),
        "闪光提示音辅助": cfg_bool(old, "React to Flash Audio", None, cfg_bool(od_old, "React to Flash Audio", None, True)),
        "战前战后切治疗": cfg_bool(
            old, "Switch to Healer before and after Combat", None, False),
        "单轮最长战斗（秒）": max(30, cfg_int(old, "Max Combat Seconds", None, 600)),
    }
    return _write_json_dict(path, new_data)


def _migrate_launcher_json(folder: Path) -> bool:
    path = folder / "LauncherTask.json"
    old = _read_json_dict(path)
    if not old or "启动超时（秒）" in old:
        return False
    if not any(k in old for k in ("Start Timeout", "Title Screen Timeout", "Start Button Texts")):
        return False
    new_data = {
        "启动超时（秒）": max(60, cfg_int(old, "Start Timeout", None, 1200)),
        "标题页超时（秒）": max(30, cfg_int(old, "Title Screen Timeout", None, 300)),
        "启用一键登录": cfg_bool(old, "启用一键登录", None, False),
        "自动领取小月卡": cfg_bool(old, "自动领取小月卡", None, False),
    }
    return _write_json_dict(path, new_data)


def _migrate_simple_task_json(folder: Path, filename: str, sentinel: str, legacy_check: tuple[str, ...], builder) -> bool:
    path = folder / filename
    old = _read_json_dict(path)
    if not old or sentinel in old:
        return False
    if not any(k in old for k in legacy_check):
        return False
    return _write_json_dict(path, builder(old))


def migrate_ui_configs(folder) -> list[str]:
    """将旧版平铺英文任务配置迁移为精简中文主从配置（幂等，返回迁移过的文件名列表）。"""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    migrated = []
    od_changed, od_old = _migrate_one_dragon_json(folder)
    if od_changed:
        migrated.append("OneDragonTask.json")
    if _migrate_stamina_json(folder, od_old):
        migrated.append("StaminaTask.json")
    if _migrate_combat_json(folder, od_old):
        migrated.append("AutoCombatTask.json")
    if _migrate_launcher_json(folder):
        migrated.append("LauncherTask.json")
    if _migrate_simple_task_json(
        folder, "QuestFlowTask.json", "自动推进对话",
        ("Auto Advance", "Skip Story", "Advance Prompt Region"),
        lambda old: {
            "_enabled": bool(old.get("_enabled", False)),
            "自动推进对话": cfg_bool(old, "Auto Advance", None, True),
            "自动跳过剧情": cfg_bool(old, "Skip Story", None, False),
            "点击间隔（秒）": cfg_float(old, "Click Cooldown (s)", None, 1.0),
        },
    ):
        migrated.append("QuestFlowTask.json")
    if _migrate_simple_task_json(
        folder, "CluesFlowTask.json", "线索点击间隔（秒）",
        ("Clue Click Interval (s)", "Scan Key", "Title Region"),
        lambda old: {
            "_enabled": bool(old.get("_enabled", False)),
            "线索点击间隔（秒）": cfg_float(old, "Clue Click Interval (s)", None, 1.0),
            "转镜头按键": cfg_str(old, "Scan Key", None, "s") or "s",
            "单次会话超时（秒）": max(30, int(cfg_float(old, "Session Timeout (s)", None, 300.0))),
        },
    ):
        migrated.append("CluesFlowTask.json")
    if _migrate_simple_task_json(
        folder, "RoyalRaceFlowTask.json", "赛道",
        ("Race Track", "Race Laps", "Race Claim Count"),
        lambda old: {
            "启用皇家骑术竞技赛": cfg_bool(old, "启用皇家骑术竞技赛", None, False),
            "赛道": cfg_str(old, "Race Track", None, "白日大道教堂北区") or "白日大道教堂北区",
            "单场圈数": max(1, cfg_int(old, "Race Laps", None, 2)),
            "领取奖励次数": max(0, cfg_int(old, "Race Claim Count", None, 0)),
        },
    ):
        migrated.append("RoyalRaceFlowTask.json")
    if _migrate_simple_task_json(
        folder, "CoffeeWorkshopFlowTask.json", "营业模式",
        ("Coffee Mode", "Max Coffee Rounds", "Coffee Claim Mode"),
        lambda old: {
            "启用咖啡工坊": cfg_bool(old, "Run Coffee Workshop", None, False),
            "营业模式": COFFEE_MODE_FROM_INTERNAL.get(cfg_str(old, "Coffee Mode", None, "daily"), "日常营业"),
            "最多营业局数": max(1, cfg_int(old, "Max Coffee Rounds", None, 1)),
            "结算处理": COFFEE_CLAIM_MODE_FROM_INTERNAL.get(
                cfg_str(old, "Coffee Claim Mode", None, "claim" if cfg_bool(old, "Claim Coffee Reward", None, False) else "skip"),
                "跳过不领奖",
            ),
            "领奖行程预算": max(0, cfg_int(old, "Coffee Claim Budget", None, 0)),
            "空闲行程防溢出上限": max(0, min(300, cfg_int(old, "Coffee Overflow Threshold", None, 0))),
            "牛奶打发模式": COFFEE_MILK_MODE_FROM_INTERNAL.get(cfg_str(old, "Coffee Milk Mode", None, "precise"), "精准节拍"),
        },
    ):
        migrated.append("CoffeeWorkshopFlowTask.json")
    if _migrate_simple_task_json(
        folder, "ScarletGambitFlowTask.json", "打牌策略",
        ("Strategy", "Progress Mode", "Max Games"),
        lambda old: {
            "启用红藤秘弈": cfg_bool(old, "Run Vine Gambit", None, False),
            "打牌策略": VINE_STRATEGY_FROM_INTERNAL.get(cfg_str(old, "Strategy", None, "classic"), "经典策略"),
            "关卡模式": VINE_PROGRESS_FROM_INTERNAL.get(cfg_str(old, "Progress Mode", None, "advance"), "逐关推进"),
            "最多局数": max(1, cfg_int(old, "Max Games", None, 1)),
            "仅输出建议（不操作）": cfg_bool(old, "Only Advise", None, False),
            "失败自动重开": cfg_bool(old, "Auto Retry On Fail", None, True),
            "领取奖励": cfg_bool(old, "Claim Rewards", None, False),
            "最多领取份数": max(0, cfg_int(old, "Max Claim Count", None, 0)),
            "领奖倍率": VINE_MULT_FROM_INTERNAL.get(cfg_str(old, "Claim Reward Multiplier", None, "1"), "单倍"),
            "预留行程": max(0, cfg_int(old, "Claim Reserve Stamina", None, 0)),
        },
    ):
        migrated.append("ScarletGambitFlowTask.json")
    if _migrate_simple_task_json(
        folder, "HilbertHotelFlowTask.json", "选卡策略",
        ("Hotel Level", "Hotel Card Strategy", "Hotel Claim Incentive"),
        lambda old: {
            "启用希尔伯特旅馆": cfg_bool(old, "启用希尔伯特旅馆", None, False),
            "关卡": cfg_str(old, "Hotel Level", None, "") or HOTEL_KEEP_LABEL,
            "难度": cfg_str(old, "Hotel Difficulty", None, "") or HOTEL_KEEP_LABEL,
            "选卡策略": HOTEL_CARD_STRATEGY_FROM_INTERNAL.get(cfg_str(old, "Hotel Card Strategy", None, "middle"), "固定选中间"),
            "自动领取住宿激励": cfg_bool(old, "Hotel Claim Incentive", None, False),
            "激励预算": cfg_int(old, "Hotel Incentive Budget", None, 60),
            "优先双倍激励": cfg_bool(old, "Hotel Incentive Priority Double", None, True),
            "指定掉落": cfg_str(old, "Hotel Incentive Drops", None, ""),
        },
    ):
        migrated.append("HilbertHotelFlowTask.json")
    # 全局设置「Combat Hotkey.json」->「战斗按键.json」一次性迁移（不覆盖已有中文文件）
    hotkey_target = folder / "战斗按键.json"
    hotkey_legacy = folder / "Combat Hotkey.json"
    if not hotkey_target.exists() and hotkey_legacy.is_file():
        old_hk = _read_json_dict(hotkey_legacy)
        if old_hk:
            if _write_json_dict(hotkey_target, {
                "战技按键": cfg_str(old_hk, "战技按键", "Skill Key", "e") or "e",
                "终结技按键": cfg_str(old_hk, "终结技按键", "Ultimate Key", "q") or "q",
                "处决按键": cfg_str(old_hk, "处决按键", "Execute Key", "f") or "f",
                "闪避按键": cfg_str(old_hk, "闪避按键", "Dodge Key", "lshift") or "lshift",
                "化解按键": cfg_str(old_hk, "化解按键", "Parry Key", "right") or "right",
                "切人按键": cfg_str(old_hk, "切人按键", "Switch Keys", "1,2,3,4") or "1,2,3,4",
            }):
                migrated.append("战斗按键.json")
    migrated.extend(_reset_stale_calibration_defaults(folder))
    return migrated
