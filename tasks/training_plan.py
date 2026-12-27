"""历练（待办事项 → 历练）计划纯逻辑：选副本/难度、预算、倍率、预留、场次、队列与周本。

本模块不抓帧、不点击、不依赖任务配置对象，只做确定性计算，供 tasks/training_flow.py 与
tasks/training_claim.py 调用，全部离线可测。

语义来源（行为参考，未照搬代码）：
- 参考实现 Els00Qan/ok-sp 的 daily.py / daily_vision.py / 使用说明.md：
  - 每场基础精力 30，重案回顾（周本）60；
  - 领奖前核对余额与倍率；优先双倍时预算 90 会先领 60 再领 30；
  - 重案回顾只有单档 x1（消耗 60），没有 x2 档；
  - 重案回顾本周奖励次数已满时确认进入后只挑战一场、不领奖（weekly_trial）；
  - 余额按场景读数（领奖弹窗/详情页右上角）核对，不靠心算代替；
  - 精力自然恢复会让下一次读数略高（参考实现放行 +3），本模块默认严格相等，
    容差由调用方显式传入（默认 0，不放宽）。
- Xicheng-Z/ok-sp docs/daily.md：重案回顾观察剩余收取奖励次数；读不到就不猜。

配置键（任务配置默认值见 TRAINING_PLAN_DEFAULT_CONFIG）：
- Training Category / Training Dungeon：分类与副本名（默认 日常筹备 / 实战锻炼，兼容旧行为）；
- Training Difficulty / Training Select Difficulty：auto 或 1-6（auto=最高已解锁；后者 False 时沿用当前所选）；
- Training Multiplier：single / double / auto；
- Training Drain All：清空体力模式（True 时忽略 Max Runs / Budget 上限，只受余额与预留约束）；
- Training Max Runs：最大场次 1-8；
- Training Stamina Budget：本轮精力预算（包含首场，0-240）；
- Training Reserve Stamina：预留精力（0-240，每场领奖后余额必须 >= 预留）；
- Training Queue：队列（最多 8 项，每项 1-8 场，可重复；共用预算/倍率/预留）。

关键规则：
- 预算包含首场；仅总场次上限=1（或清空体力模式）时预算可为 0（不设预算上限），
  普通多场（总场次上限 > 1）必须填写预算，否则判非法、只报原因不发输入；
- 倍率 double 不降级：体力/预算/预留不够就停止；auto 在余额与预算都够双倍时选双倍，
  否则选单倍，单倍也不够就停止；
- 预算、场次、预留、余额取最严：任何一项先耗尽就停，返回停止原因；
- 重案回顾：multiplier=double 非法（周本只有 x1 档，不降级）；auto 按单倍 x1；
  本周剩余奖励次数为 0 时：清空体力模式下直接 `weekly_quota_exhausted` 停止，普通模式下规划 1 场无奖励
  试炼（cost=0，仍要求场景余额 >= 60）后停止；>0 时奖励场次不超过剩余次数，用完后若还有普通请求场次则
  按「次数已满」再规划 1 场无奖励试炼并停止；
- 非法配置/非法队列：ok=False、rounds=()，reason 说明原因，调用方不得发送任何输入。
"""

from dataclasses import dataclass
import json
import re
from typing import Optional

from tasks import training_dungeons

DEFAULT_CATEGORY = "日常筹备"
DEFAULT_DUNGEON = "实战锻炼"
DEFAULT_DIFFICULTY = "auto"
DEFAULT_MULTIPLIER = "single"
DEFAULT_MAX_RUNS = 1
DEFAULT_BUDGET = 0
DEFAULT_RESERVE = 0
DEFAULT_DRAIN_ALL = False

MAX_RUNS_PER_ITEM = 8
MAX_QUEUE_ITEMS = 8
MAX_STAMINA = 240
MAX_BUDGET = 240
MAX_DRAIN_ROUNDS = 200
MULTIPLIER_MODES = ("single", "double", "auto")
DIFFICULTY_LABELS = {1: "一阶", 2: "二阶", 3: "三阶", 4: "四阶", 5: "五阶", 6: "六阶"}

CONFIG_CATEGORY = "Training Category"
CONFIG_DUNGEON = "Training Dungeon"
CONFIG_DIFFICULTY = "Training Difficulty"
CONFIG_SELECT_DIFFICULTY = "Training Select Difficulty"
CONFIG_MULTIPLIER = "Training Multiplier"
CONFIG_DRAIN_ALL = "Training Drain All"
CONFIG_MAX_RUNS = "Training Max Runs"
CONFIG_BUDGET = "Training Stamina Budget"
CONFIG_RESERVE = "Training Reserve Stamina"
CONFIG_QUEUE = "Training Queue"

TRAINING_PLAN_DEFAULT_CONFIG = {
    CONFIG_CATEGORY: DEFAULT_CATEGORY,
    CONFIG_DUNGEON: DEFAULT_DUNGEON,
    CONFIG_DIFFICULTY: DEFAULT_DIFFICULTY,
    # 难度选择（点击阶数选项）默认关闭：未实机取证坐标前保持旧行为（沿用游戏当前所选难度）。
    CONFIG_SELECT_DIFFICULTY: False,
    CONFIG_MULTIPLIER: DEFAULT_MULTIPLIER,
    CONFIG_DRAIN_ALL: DEFAULT_DRAIN_ALL,
    CONFIG_MAX_RUNS: DEFAULT_MAX_RUNS,
    CONFIG_BUDGET: DEFAULT_BUDGET,
    CONFIG_RESERVE: DEFAULT_RESERVE,
    CONFIG_QUEUE: "",
}

TRAINING_PLAN_CONFIG_DESCRIPTION = {
    CONFIG_CATEGORY: "历练分类：日常筹备/潜质探索/行装整顿/手法积累/重案回顾（默认日常筹备，兼容旧行为）",
    CONFIG_DUNGEON: "目标副本名（默认实战锻炼；须属于所选分类，见 tasks/training_dungeons.py）",
    CONFIG_DIFFICULTY: "难度：auto=最高已解锁，或 1-6（也可写一阶~六阶）；需开启 Training Select Difficulty 才会点阶数选项",
    CONFIG_SELECT_DIFFICULTY: (
        "是否在副本详情页切换难度（默认关闭，沿用游戏当前所选难度=旧行为）。开启后需配置 "
        "Training Max Unlocked Tier 与难度选项坐标；未实机验证前坐标留空会拒绝点击并失败取证"
    ),
    CONFIG_MULTIPLIER: "领奖倍率：single=单倍 x1（默认，旧行为）/double=双倍 x2（不降级，不够就停）/auto=余额与预算都够双倍才双倍",
    CONFIG_DRAIN_ALL: "清空体力（打到不能打为止，默认 False）：开启后忽略最大场次与精力预算上限，持续刷到精力不足（仍遵守领奖倍率、预留精力与周本奖励次数上限）",
    CONFIG_MAX_RUNS: "最大场次 1-8（预算包含首场；多场必须填 Training Stamina Budget）",
    CONFIG_BUDGET: "本轮精力预算 0-240（包含首场）；仅总场次上限=1 时可为 0（不设预算上限，只打一场）",
    CONFIG_RESERVE: "预留精力 0-240：每场领奖后余额必须 >= 预留，否则停止；默认 0",
    CONFIG_QUEUE: (
        "历练队列（可留空）：最多 8 项、每项 1-8 场、可重复，共用预算/倍率/预留；格式如 "
        "「实战锻炼x2;动机分析x1」或「行装整顿/狼王的狩猎x2」，也支持 JSON 数组；非法队列只报原因不发输入"
    ),
}

_QUEUE_SPLIT = re.compile(r"[;；,，\n]+")
_QUEUE_TOKEN = re.compile(
    r"^\s*(?:(?P<category>[^/／xX×*]+?)\s*[/／]\s*)?"
    r"(?P<dungeon>[^xX×*]+?)\s*(?:[xX×*]\s*(?P<runs>\d{1,2}))?\s*$")


@dataclass(frozen=True)
class QueueItem:
    """队列里的一项：分类 + 副本 + 场次（1-8）+ 可选难度覆盖（None=沿用全局难度）。"""

    category: str
    dungeon: str
    runs: int
    difficulty: object = None


@dataclass(frozen=True)
class PlannedRound:
    """计划里的一场：倍率、消耗与预计领奖前后余额（由场景初始值推算，仅用于核对）。"""

    index: int
    item_index: int
    category: str
    dungeon: str
    difficulty: Optional[int]
    multiplier: int
    cost: int
    stamina_before: int
    stamina_after: int
    weekly: bool = False
    trial: bool = False


@dataclass(frozen=True)
class RoundPlan:
    """计划结果。ok=False 表示配置/队列非法（rounds 必为空，调用方不得发输入）。"""

    ok: bool
    reason: str = ""
    stop_code: str = ""
    category: str = ""
    dungeon: str = ""
    difficulty: Optional[int] = None
    difficulty_requested: str = ""
    max_unlocked: Optional[int] = None
    multiplier_mode: str = ""
    unit: int = 0
    budget: int = 0
    effective_budget: Optional[int] = None
    reserve: int = 0
    stamina: Optional[int] = None
    max_runs: int = 0
    weekly_reward_remaining: Optional[int] = None
    weekly_trial: bool = False
    drain_all: bool = False
    rounds: tuple = ()
    items: tuple = ()
    total_cost: int = 0
    remaining_budget: Optional[int] = None
    stamina_after: Optional[int] = None

    @property
    def planned_rounds(self):
        return len(self.rounds)

    @property
    def first_round(self):
        return self.rounds[0] if self.rounds else None

    def as_dict(self):
        return {
            "ok": self.ok,
            "reason": self.reason,
            "stop_code": self.stop_code,
            "category": self.category,
            "dungeon": self.dungeon,
            "difficulty": self.difficulty,
            "difficulty_requested": self.difficulty_requested,
            "multiplier_mode": self.multiplier_mode,
            "unit": self.unit,
            "budget": self.budget,
            "effective_budget": self.effective_budget,
            "reserve": self.reserve,
            "stamina": self.stamina,
            "max_runs": self.max_runs,
            "weekly_reward_remaining": self.weekly_reward_remaining,
            "weekly_trial": self.weekly_trial,
            "drain_all": self.drain_all,
            "planned_rounds": self.planned_rounds,
            "total_cost": self.total_cost,
            "remaining_budget": self.remaining_budget,
            "stamina_after": self.stamina_after,
            "rounds": [
                {
                    "index": item.index,
                    "item_index": item.item_index,
                    "category": item.category,
                    "dungeon": item.dungeon,
                    "difficulty": item.difficulty,
                    "multiplier": item.multiplier,
                    "cost": item.cost,
                    "stamina_before": item.stamina_before,
                    "stamina_after": item.stamina_after,
                    "weekly": item.weekly,
                    "trial": item.trial,
                }
                for item in self.rounds
            ],
        }


def _invalid(reason, *, category="", dungeon="", difficulty_requested="",
             multiplier_mode="", unit=0, budget=0, reserve=0, stamina=None,
             max_runs=0, max_unlocked=None, weekly_reward_remaining=None, items=(),
             drain_all=False):
    return RoundPlan(
        ok=False, reason=str(reason), stop_code="invalid", category=category,
        dungeon=dungeon, difficulty=None, difficulty_requested=str(difficulty_requested),
        max_unlocked=max_unlocked, multiplier_mode=multiplier_mode, unit=unit,
        budget=budget, effective_budget=None, reserve=reserve, stamina=stamina,
        max_runs=max_runs, weekly_reward_remaining=weekly_reward_remaining,
        drain_all=bool(drain_all), rounds=(), items=tuple(items), total_cost=0,
        remaining_budget=None, stamina_after=None)


def _as_int(value, name, low, high):
    """把配置值转成 [low, high] 的整数；bool/非法值返回 (None, 原因)。"""
    if isinstance(value, bool):
        return None, "%s 不能是布尔值" % name
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"\s*[+-]?\d+\s*", value):
        number = int(value.strip())
    else:
        return None, "%s 必须是整数（收到 %r）" % (name, value)
    if number < low or number > high:
        return None, "%s 超出范围 %d-%d（收到 %d）" % (name, low, high, number)
    return number, ""


def normalize_multiplier(value):
    """把倍率配置规整为 single/double/auto；非法返回 (None, 原因)。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_MULTIPLIER, ""
    if isinstance(value, bool):
        return None, "Training Multiplier 只支持 single/double/auto"
    if isinstance(value, int):
        mapping = {1: "single", 2: "double"}
        if value in mapping:
            return mapping[value], ""
        return None, "Training Multiplier 只支持 single/double/auto（收到 %r）" % (value,)
    text = str(value).strip().lower()
    aliases = {"single": "single", "double": "double", "auto": "auto",
               "x1": "single", "1": "single", "x2": "double", "2": "double"}
    if text in aliases:
        return aliases[text], ""
    return None, "Training Multiplier 只支持 single/double/auto（收到 %r）" % (value,)


def normalize_difficulty(value):
    """把难度配置规整为 "auto" 或 1-6；非法返回 (None, 原因)。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return "auto", ""
    if isinstance(value, bool):
        return None, "Training Difficulty 只支持 auto 或 1-6"
    if isinstance(value, int):
        if 1 <= value <= 6:
            return value, ""
        return None, "Training Difficulty 超出范围 1-6（收到 %d）" % value
    text = str(value).strip()
    lowered = text.lower()
    if lowered in ("auto", "自动", "最高", "最高已解锁"):
        return "auto", ""
    if text in DIFFICULTY_LABELS.values():
        for number, label in DIFFICULTY_LABELS.items():
            if label == text:
                return number, ""
    match = re.fullmatch(r"([1-6])\s*阶?", text)
    if match:
        return int(match.group(1)), ""
    return None, "Training Difficulty 只支持 auto 或 1-6（收到 %r）" % (value,)


def difficulty_label(value):
    """难度展示文案：auto→自动（最高已解锁）；1-6→一阶~六阶；None→沿用当前所选。"""
    if value is None:
        return "沿用当前所选"
    if value == "auto":
        return "自动（最高已解锁）"
    if isinstance(value, int):
        return DIFFICULTY_LABELS.get(value, str(value))
    return str(value)


def resolve_difficulty(requested, *, select_difficulty=False, max_unlocked=None):
    """解析难度：返回 (resolved, error)。

    - select_difficulty=False（默认，旧行为）：不点难度选项；auto 返回 None（沿用游戏当前所选），
      显式 1-6 与开关冲突，返回错误（避免配置了难度却悄悄沿用当前难度）。
    - select_difficulty=True：auto 需要 max_unlocked（1-6，来自场景读数或配置，读不到不猜）；
      显式 1-6 若已知 max_unlocked 则必须 <= max_unlocked，否则判未解锁。
    """
    normalized, error = normalize_difficulty(requested)
    if error:
        return None, error
    if max_unlocked is not None:
        unlocked, unlock_error = _as_int(max_unlocked, "最高已解锁阶数", 1, 6)
        if unlock_error:
            return None, unlock_error
        max_unlocked = unlocked
    if not select_difficulty:
        if normalized != "auto":
            return None, ("未开启 Training Select Difficulty，无法切换到指定难度 %s"
                          % difficulty_label(normalized))
        return None, ""
    if normalized == "auto":
        if max_unlocked is None:
            return None, "auto 难度需要最高已解锁阶数（场景读数或 Training Max Unlocked Tier），未提供时不能猜"
        return max_unlocked, ""
    if max_unlocked is not None and normalized > max_unlocked:
        return None, "所选难度 %s 未解锁（最高已解锁 %s）" % (
            difficulty_label(normalized), difficulty_label(max_unlocked))
    return normalized, ""


def normalize_queue(value):
    """把 Training Queue 配置规整为 QueueItem 列表；返回 (items|None, error)。

    支持：空值/空列表→(None, "")；字符串（分号/逗号/换行分隔，每项「副本x场次」或
    「分类/副本x场次」）；JSON 数组（元素可为映射或 [分类, 副本, 场次] / [副本, 场次]）；
    也支持直接传 list/tuple。只做结构规整，分类/副本/场次合法性由 plan_queue 校验。
    """
    if value is None:
        return None, ""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, ""
        if text[0] in "[{":
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                return None, "Training Queue JSON 解析失败：%s" % exc
            if isinstance(parsed, dict):
                parsed = [parsed]
            if not isinstance(parsed, list):
                return None, "Training Queue JSON 必须是数组"
            return _normalize_queue_list(parsed)
        tokens = [part.strip() for part in _QUEUE_SPLIT.split(text) if part.strip()]
        if not tokens:
            return None, ""
        return _normalize_queue_list(tokens)
    if isinstance(value, (list, tuple)):
        if not value:
            return None, ""
        return _normalize_queue_list(list(value))
    return None, "Training Queue 格式不支持（收到 %r）" % (type(value).__name__,)


def _normalize_queue_list(raw_items):
    items = []
    for position, raw in enumerate(raw_items, start=1):
        item, error = _normalize_queue_item(raw, position)
        if error:
            return None, error
        items.append(item)
    return tuple(items), ""


def _normalize_queue_item(raw, position):
    if isinstance(raw, QueueItem):
        return raw, ""
    if isinstance(raw, str):
        match = _QUEUE_TOKEN.match(raw)
        if not match:
            return None, "Training Queue 第 %d 项无法识别：%r" % (position, raw)
        category = (match.group("category") or "").strip()
        dungeon = (match.group("dungeon") or "").strip()
        runs_text = match.group("runs")
        runs = int(runs_text) if runs_text else 1
        if not category:
            category = training_dungeons.category_of(dungeon) or ""
        return QueueItem(category, dungeon, runs, None), ""
    if isinstance(raw, dict):
        category = str(raw.get("category", raw.get("分类", "")) or "").strip()
        dungeon = str(raw.get("dungeon", raw.get("副本", raw.get("name", ""))) or "").strip()
        runs = raw.get("runs", raw.get("场次", raw.get("count", 1)))
        difficulty = raw.get("difficulty", raw.get("难度"))
        if not category:
            category = training_dungeons.category_of(dungeon) or ""
        return QueueItem(category, dungeon, runs, difficulty), ""
    if isinstance(raw, (list, tuple)):
        if len(raw) == 3:
            category, dungeon, runs = raw
            return QueueItem(str(category or "").strip(), str(dungeon or "").strip(), runs, None), ""
        if len(raw) == 2:
            dungeon, runs = raw
            dungeon = str(dungeon or "").strip()
            category = training_dungeons.category_of(dungeon) or ""
            return QueueItem(category, dungeon, runs, None), ""
        return None, "Training Queue 第 %d 项应为 (分类, 副本, 场次) 或 (副本, 场次)" % position
    return None, "Training Queue 第 %d 项类型不支持：%s" % (position, type(raw).__name__)


def config_from_mapping(config):
    """从任务配置 dict 读出计划配置（缺省用默认值；不在此校验合法性）。"""
    data = config if isinstance(config, dict) else {}

    def pick(key, default):
        value = data.get(key, default)
        return default if value is None or (isinstance(value, str) and not value.strip()) else value

    return {
        CONFIG_CATEGORY: str(pick(CONFIG_CATEGORY, DEFAULT_CATEGORY)).strip(),
        CONFIG_DUNGEON: str(pick(CONFIG_DUNGEON, DEFAULT_DUNGEON)).strip(),
        CONFIG_DIFFICULTY: pick(CONFIG_DIFFICULTY, DEFAULT_DIFFICULTY),
        CONFIG_SELECT_DIFFICULTY: data.get(CONFIG_SELECT_DIFFICULTY, False),
        CONFIG_MULTIPLIER: pick(CONFIG_MULTIPLIER, DEFAULT_MULTIPLIER),
        CONFIG_DRAIN_ALL: data.get(CONFIG_DRAIN_ALL, DEFAULT_DRAIN_ALL),
        CONFIG_MAX_RUNS: pick(CONFIG_MAX_RUNS, DEFAULT_MAX_RUNS),
        CONFIG_BUDGET: pick(CONFIG_BUDGET, DEFAULT_BUDGET),
        CONFIG_RESERVE: pick(CONFIG_RESERVE, DEFAULT_RESERVE),
    }


def _truthy(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")


def _check_cost(balance, reserve, remaining_budget, cost):
    """单场可行性：余额/预留/预算取最严；返回 (stop_code, 原因)。空串=可执行。"""
    if balance - cost < reserve:
        if balance < cost:
            return "insufficient_stamina", "精力不足（场景余额 %d < 本次消耗 %d）" % (balance, cost)
        return "reserve_protected", "预留精力保护（余额 %d - 消耗 %d < 预留 %d）" % (
            balance, cost, reserve)
    if remaining_budget is not None and remaining_budget < cost:
        return "budget_exhausted", "本轮精力预算不足（剩余预算 %d < 本次消耗 %d）" % (
            remaining_budget, cost)
    return "", ""


def _plan(items, *, difficulty, select_difficulty, multiplier, budget, reserve,
          stamina, max_unlocked, weekly_reward_remaining, drain_all=False):
    """核心规划：所有输入已完成结构校验前不得调用；任何非法输入返回 ok=False。"""
    drain_all = bool(drain_all)
    if not items:
        return _invalid("队列为空", multiplier_mode="", budget=budget, reserve=reserve,
                        stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    if len(items) > MAX_QUEUE_ITEMS:
        return _invalid("队列最多 %d 项（收到 %d 项）" % (MAX_QUEUE_ITEMS, len(items)),
                        budget=budget, reserve=reserve, stamina=stamina,
                        max_unlocked=max_unlocked, weekly_reward_remaining=weekly_reward_remaining,
                        drain_all=drain_all)
    if isinstance(max_unlocked, bool) or (max_unlocked is not None and not isinstance(max_unlocked, int)):
        return _invalid("最高已解锁阶数必须是 1-6 的整数或 None", budget=budget, reserve=reserve,
                        stamina=stamina, max_unlocked=None,
                        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    if max_unlocked is not None and not 1 <= max_unlocked <= 6:
        return _invalid("最高已解锁阶数超出范围 1-6（收到 %d）" % max_unlocked,
                        budget=budget, reserve=reserve, stamina=stamina,
                        max_unlocked=max_unlocked, weekly_reward_remaining=weekly_reward_remaining,
                        drain_all=drain_all)
    mode, error = normalize_multiplier(multiplier)
    if error:
        return _invalid(error, budget=budget, reserve=reserve, stamina=stamina,
                        max_unlocked=max_unlocked, weekly_reward_remaining=weekly_reward_remaining,
                        drain_all=drain_all)
    requested_difficulty, diff_error = normalize_difficulty(difficulty)
    if diff_error:
        return _invalid(diff_error, multiplier_mode=mode, budget=budget, reserve=reserve,
                        stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    if drain_all:
        budget_value = 0
    else:
        budget_value, error = _as_int(budget, CONFIG_BUDGET, 0, MAX_BUDGET)
        if error:
            return _invalid(error, multiplier_mode=mode, budget=0, reserve=reserve, stamina=stamina,
                            max_unlocked=max_unlocked,
                            weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    reserve_value, error = _as_int(reserve, CONFIG_RESERVE, 0, MAX_STAMINA)
    if error:
        return _invalid(error, multiplier_mode=mode, budget=budget_value, reserve=0,
                        stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    if isinstance(stamina, bool) or not isinstance(stamina, int) or stamina < 0:
        return _invalid("未读取到合法的场景精力余额（必须用场景值核对，收到 %r）" % (stamina,),
                        multiplier_mode=mode, budget=budget_value, reserve=reserve_value,
                        stamina=None, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
    if weekly_reward_remaining is not None:
        quota_value, quota_error = _as_int(
            weekly_reward_remaining, "本周剩余奖励次数", 0, 99)
        if quota_error:
            return _invalid(quota_error, multiplier_mode=mode, budget=budget_value,
                            reserve=reserve_value, stamina=stamina, max_unlocked=max_unlocked,
                            drain_all=drain_all)
        weekly_reward_remaining = quota_value
    total_max_runs = 0
    normalized_items = []
    for position, item in enumerate(items, start=1):
        category = str(item.category or "").strip()
        dungeon = str(item.dungeon or "").strip()
        if not category and training_dungeons.category_of(dungeon) is None:
            selection_error = "没有副本「%s」或未找到所属分类" % dungeon
        else:
            selection_error = training_dungeons.validate_selection(category, dungeon)
        if selection_error:
            return _invalid("队列第 %d 项：%s" % (position, selection_error) if len(items) > 1
                            else selection_error, multiplier_mode=mode, budget=budget_value,
                            reserve=reserve_value, stamina=stamina, max_unlocked=max_unlocked,
                            weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
        runs_value, runs_error = _as_int(item.runs, "场次", 1, MAX_RUNS_PER_ITEM)
        if runs_error:
            prefix = "队列第 %d 项：" % position if len(items) > 1 else ""
            return _invalid(prefix + runs_error, multiplier_mode=mode, budget=budget_value,
                            reserve=reserve_value, stamina=stamina, max_unlocked=max_unlocked,
                            weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
        item_difficulty = item.difficulty if item.difficulty is not None else requested_difficulty
        resolved, resolve_error = resolve_difficulty(
            item_difficulty, select_difficulty=select_difficulty, max_unlocked=max_unlocked)
        if resolve_error:
            prefix = "队列第 %d 项：" % position if len(items) > 1 else ""
            return _invalid(prefix + resolve_error, category=category, dungeon=dungeon,
                            difficulty_requested=str(item_difficulty), multiplier_mode=mode,
                            budget=budget_value, reserve=reserve_value, stamina=stamina,
                            max_unlocked=max_unlocked,
                            weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
        unit = training_dungeons.training_cost(category, dungeon)
        weekly = training_dungeons.is_weekly(category)
        if weekly and mode == "double":
            return _invalid(
                "重案回顾（周本）只有单倍 x1（每场 60）档位，Training Multiplier=double 不降级，已停止",
                category=category, dungeon=dungeon, difficulty_requested=str(item_difficulty),
                multiplier_mode=mode, unit=unit, budget=budget_value, reserve=reserve_value,
                stamina=stamina, max_unlocked=max_unlocked,
                weekly_reward_remaining=weekly_reward_remaining, drain_all=drain_all)
        if weekly and weekly_reward_remaining is None:
            return _invalid("重案回顾需要先读取本周剩余奖励次数（场景值），未读到不能猜是否领奖",
                            category=category, dungeon=dungeon, difficulty_requested=str(item_difficulty),
                            multiplier_mode=mode, unit=unit, budget=budget_value,
                            reserve=reserve_value, stamina=stamina, max_unlocked=max_unlocked,
                            drain_all=drain_all)
        total_max_runs += runs_value
        normalized_items.append({
            "category": category, "dungeon": dungeon, "runs": runs_value,
            "unit": unit, "weekly": weekly, "difficulty": resolved,
            "difficulty_requested": str(item_difficulty),
        })
    if not drain_all and total_max_runs > 1 and budget_value == 0:
        return _invalid(
            "多场（总场次上限 %d）必须填写本轮精力预算 Training Stamina Budget（预算包含首场）"
            % total_max_runs, category=normalized_items[0]["category"],
            dungeon=normalized_items[0]["dungeon"], difficulty_requested=str(requested_difficulty),
            multiplier_mode=mode, unit=normalized_items[0]["unit"], budget=budget_value,
            reserve=reserve_value, stamina=stamina, max_unlocked=max_unlocked,
            weekly_reward_remaining=weekly_reward_remaining, items=tuple(normalized_items),
            drain_all=drain_all)
    effective_budget = None if (drain_all or (budget_value == 0 and total_max_runs == 1)) else budget_value
    rounds = []
    balance = stamina
    remaining_budget = effective_budget
    spent = 0
    quota = weekly_reward_remaining
    stop_code = ""
    stop_reason = ""
    weekly_trial = False
    index = 0
    aborted = False

    def plan_one(item_index, item):
        nonlocal balance, remaining_budget, spent, quota
        nonlocal stop_code, stop_reason, weekly_trial, index, aborted
        category = item["category"]
        dungeon = item["dungeon"]
        unit = item["unit"]
        weekly = item["weekly"]
        resolved = item["difficulty"]
        if weekly and quota == 0:
            if drain_all:
                stop_code = "weekly_quota_exhausted"
                stop_reason = "重案回顾本周奖励次数已用完，已停止"
                aborted = True
                return False
            # 本周奖励次数已满：确认进入后只打一场、不领奖；仍要求场景余额 >= 60。
            if balance < unit:
                stop_code = "insufficient_stamina"
                stop_reason = ("重案回顾无奖励试炼需要场景精力 >= %d（当前 %d），已停止"
                               % (unit, balance))
                aborted = True
                return False
            index += 1
            rounds.append(PlannedRound(
                index=index, item_index=item_index, category=category, dungeon=dungeon,
                difficulty=resolved, multiplier=1, cost=0, stamina_before=balance,
                stamina_after=balance, weekly=True, trial=True))
            weekly_trial = True
            stop_code = "weekly_trial"
            stop_reason = "重案回顾本周奖励次数已满：只打一场、不领奖（不消耗精力预算）"
            aborted = True
            return False
        if weekly:
            desired = 1
            cost = unit
            code, reason = _check_cost(balance, reserve_value, remaining_budget, cost)
            if code:
                stop_code, stop_reason = code, reason
                aborted = True
                return False
            index += 1
            rounds.append(PlannedRound(
                index=index, item_index=item_index, category=category, dungeon=dungeon,
                difficulty=resolved, multiplier=desired, cost=cost,
                stamina_before=balance, stamina_after=balance - cost, weekly=True))
            balance -= cost
            spent += cost
            if remaining_budget is not None:
                remaining_budget -= cost
            quota -= 1
            return True
        if mode == "single":
            multiplier_value = 1
            cost = unit
            code, reason = _check_cost(balance, reserve_value, remaining_budget, cost)
            if code:
                stop_code, stop_reason = code, reason
                aborted = True
                return False
        elif mode == "double":
            multiplier_value = 2
            cost = unit * 2
            code, reason = _check_cost(balance, reserve_value, remaining_budget, cost)
            if code:
                stop_code, stop_reason = code, reason
                aborted = True
                return False
        else:
            double_cost = unit * 2
            double_code, _ = _check_cost(
                balance, reserve_value, remaining_budget, double_cost)
            if not double_code:
                multiplier_value = 2
                cost = double_cost
            else:
                single_cost = unit
                single_code, single_reason = _check_cost(
                    balance, reserve_value, remaining_budget, single_cost)
                if single_code:
                    stop_code, stop_reason = single_code, single_reason
                    aborted = True
                    return False
                multiplier_value = 1
                cost = single_cost
        index += 1
        rounds.append(PlannedRound(
            index=index, item_index=item_index, category=category, dungeon=dungeon,
            difficulty=resolved, multiplier=multiplier_value, cost=cost,
            stamina_before=balance, stamina_after=balance - cost))
        balance -= cost
        spent += cost
        if remaining_budget is not None:
            remaining_budget -= cost
        return True

    if drain_all:
        # 清空体力：单副本直接循环打到不能打；队列先按顺序完成前序项，再用最后一项清完剩余精力。
        if len(normalized_items) == 1:
            while len(rounds) < MAX_DRAIN_ROUNDS and plan_one(1, normalized_items[0]):
                pass
        else:
            for item_index, item in enumerate(normalized_items, start=1):
                if aborted or len(rounds) >= MAX_DRAIN_ROUNDS:
                    break
                for _ in range(item["runs"]):
                    if len(rounds) >= MAX_DRAIN_ROUNDS or not plan_one(item_index, item):
                        break
            last_index = len(normalized_items)
            last_item = normalized_items[-1]
            while not aborted and len(rounds) < MAX_DRAIN_ROUNDS:
                if not plan_one(last_index, last_item):
                    break
        if not aborted and len(rounds) >= MAX_DRAIN_ROUNDS:
            stop_code = "drain_cap_reached"
            stop_reason = "已达到单次清空体力安全场次上限（%d 场）" % MAX_DRAIN_ROUNDS
    else:
        for item_index, item in enumerate(normalized_items, start=1):
            if aborted:
                break
            for _ in range(item["runs"]):
                if not plan_one(item_index, item):
                    break
    first = normalized_items[0]
    return RoundPlan(
        ok=True, reason=stop_reason, stop_code=stop_code,
        category=first["category"] if len(normalized_items) == 1 else "",
        dungeon=first["dungeon"] if len(normalized_items) == 1 else "",
        difficulty=first["difficulty"] if len(normalized_items) == 1 else None,
        difficulty_requested=str(requested_difficulty), max_unlocked=max_unlocked,
        multiplier_mode=mode, unit=first["unit"] if len(normalized_items) == 1 else 0,
        budget=budget_value, effective_budget=effective_budget, reserve=reserve_value,
        stamina=stamina, max_runs=0 if drain_all else total_max_runs,
        weekly_reward_remaining=weekly_reward_remaining, weekly_trial=weekly_trial,
        drain_all=drain_all, rounds=tuple(rounds), items=tuple(normalized_items),
        total_cost=spent, remaining_budget=remaining_budget, stamina_after=balance)


def _collect_inputs(config, overrides):
    """合并 config 映射与显式关键字参数；显式参数优先。"""
    merged = config_from_mapping(config) if config is not None else config_from_mapping({})
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    return merged


def plan_rounds(*, stamina, config=None, category=None, dungeon=None, difficulty=None,
                select_difficulty=None, multiplier=None, drain_all=None, max_runs=None,
                budget=None, reserve=None, max_unlocked=None, weekly_reward_remaining=None):
    """单副本计划：按配置与场景精力规划最多 max_runs 场（drain_all=True 时清空体力，返回 RoundPlan）。

    stamina 是场景读数（当前精力）；max_unlocked 是最高已解锁阶数（auto 难度需要）；
    weekly_reward_remaining 仅重案回顾需要（本周剩余奖励次数）。
    """
    merged = _collect_inputs(config, {
        CONFIG_CATEGORY: category, CONFIG_DUNGEON: dungeon, CONFIG_DIFFICULTY: difficulty,
        CONFIG_SELECT_DIFFICULTY: select_difficulty, CONFIG_MULTIPLIER: multiplier,
        CONFIG_DRAIN_ALL: drain_all, CONFIG_MAX_RUNS: max_runs, CONFIG_BUDGET: budget,
        CONFIG_RESERVE: reserve,
    })
    drain = _truthy(merged[CONFIG_DRAIN_ALL])
    if drain:
        max_runs_value = 1
    else:
        max_runs_value, runs_error = _as_int(merged[CONFIG_MAX_RUNS], CONFIG_MAX_RUNS, 1, MAX_RUNS_PER_ITEM)
        if runs_error:
            return _invalid(runs_error, category=str(merged[CONFIG_CATEGORY]),
                            dungeon=str(merged[CONFIG_DUNGEON]),
                            difficulty_requested=str(merged[CONFIG_DIFFICULTY]),
                            budget=0, reserve=0, stamina=stamina, max_unlocked=max_unlocked,
                            weekly_reward_remaining=weekly_reward_remaining)
    item = QueueItem(str(merged[CONFIG_CATEGORY]), str(merged[CONFIG_DUNGEON]), max_runs_value, None)
    plan = _plan(
        [item], difficulty=merged[CONFIG_DIFFICULTY],
        select_difficulty=_truthy(merged[CONFIG_SELECT_DIFFICULTY]),
        multiplier=merged[CONFIG_MULTIPLIER], budget=merged[CONFIG_BUDGET],
        reserve=merged[CONFIG_RESERVE], stamina=stamina, max_unlocked=max_unlocked,
        weekly_reward_remaining=weekly_reward_remaining, drain_all=drain)
    if plan.max_runs == 0 and not drain:
        # 结构非法时补上 max_runs，便于日志/测试看到请求值。
        plan = RoundPlan(**{**plan.__dict__, "max_runs": max_runs_value})
    return plan


def plan_queue(items, *, stamina, config=None, difficulty=None, select_difficulty=None,
               multiplier=None, drain_all=None, budget=None, reserve=None, max_unlocked=None,
               weekly_reward_remaining=None):
    """队列计划：items 可为列表（映射/元组/字符串项）或 Training Queue 字符串。

    队列最多 8 项、每项 1-8 场、可重复；共用预算/倍率/预留/难度；非法队列只报原因、
    rounds 为空。每项可带自己的 difficulty（覆盖全局难度）。
    """
    normalized, error = normalize_queue(items)
    if error:
        return _invalid(error, budget=0, reserve=0, stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining)
    if not normalized:
        return _invalid("队列为空", budget=0, reserve=0, stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining)
    merged = _collect_inputs(config, {
        CONFIG_DIFFICULTY: difficulty, CONFIG_SELECT_DIFFICULTY: select_difficulty,
        CONFIG_MULTIPLIER: multiplier, CONFIG_DRAIN_ALL: drain_all,
        CONFIG_BUDGET: budget, CONFIG_RESERVE: reserve,
    })
    return _plan(
        list(normalized), difficulty=merged[CONFIG_DIFFICULTY],
        select_difficulty=_truthy(merged[CONFIG_SELECT_DIFFICULTY]),
        multiplier=merged[CONFIG_MULTIPLIER], budget=merged[CONFIG_BUDGET],
        reserve=merged[CONFIG_RESERVE], stamina=stamina, max_unlocked=max_unlocked,
        weekly_reward_remaining=weekly_reward_remaining,
        drain_all=_truthy(merged[CONFIG_DRAIN_ALL]))


def plan_from_config(config, *, stamina, max_unlocked=None, weekly_reward_remaining=None):
    """按任务配置自动选 plan_queue（Training Queue 非空）或 plan_rounds。"""
    data = config if isinstance(config, dict) else {}
    queue_value = data.get(CONFIG_QUEUE)
    normalized, error = normalize_queue(queue_value)
    if error:
        return _invalid(error, budget=0, reserve=0, stamina=stamina, max_unlocked=max_unlocked,
                        weekly_reward_remaining=weekly_reward_remaining)
    if normalized:
        return plan_queue(normalized, stamina=stamina, config=config,
                          max_unlocked=max_unlocked,
                          weekly_reward_remaining=weekly_reward_remaining)
    return plan_rounds(stamina=stamina, config=config, max_unlocked=max_unlocked,
                       weekly_reward_remaining=weekly_reward_remaining)


def verify_scene_stamina(expected, scene, *, tolerance=0):
    """用场景读数核对精力：返回 (ok, reason)。

    2026-12-27 提权实机校准：只允许**向上的自然恢复容差**（默认 0）；
    向下不放宽——场景精力低于预期说明多扣了/算错了，必须 fail-closed。
    """
    if expected is None or isinstance(expected, bool) or not isinstance(expected, int):
        return False, "缺少预期精力值，无法核对"
    if scene is None or isinstance(scene, bool) or not isinstance(scene, int):
        return False, "未读到场景精力读数，无法核对"
    try:
        tol = max(0, int(tolerance or 0))
    except (TypeError, ValueError):
        tol = 0
    if scene < expected:
        return False, "场景精力 %d 低于预期 %d（可能已额外消耗）" % (scene, expected)
    if scene > expected + tol:
        return False, "场景精力 %d 高于预期 %d（自然恢复容差 %d 已用尽）" % (scene, expected, tol)
    return True, ""


def verify_stamina_after_claim(before, cost, scene_after, *, tolerance=0):
    """领奖后核对：场景余额必须等于 领奖前余额 - 本次消耗（向上自然恢复容差默认 0，向下严格）。"""
    if before is None or cost is None or isinstance(before, bool) or isinstance(cost, bool):
        return False, "缺少领奖前精力或消耗值，无法核对"
    expected = int(before) - int(cost)
    if expected < 0:
        return False, "领奖前精力 %s 不足以扣除消耗 %s" % (before, cost)
    return verify_scene_stamina(expected, scene_after, tolerance=tolerance)


def choose_claim_multiplier(multiplier, *, unit, stamina, remaining_budget=None,
                           reserve=0, weekly=False):
    """领奖弹窗时按场景余额与剩余预算决定本场倍率。

    返回 (multiplier 0/1/2, cost, stop_code, reason)。multiplier=0 表示停止、不得点领取。
    - double 不降级：双倍不够（余额/预留/预算）直接返回 0；
    - auto：双倍可行选 2，否则单倍可行选 1，否则返回 0；
    - 周本只有 x1（60），double 判非法。
    """
    mode, error = normalize_multiplier(multiplier)
    if error:
        return 0, 0, "invalid", error
    unit = int(unit)
    if isinstance(stamina, bool) or not isinstance(stamina, int) or stamina < 0:
        return 0, 0, "insufficient_stamina", "未读到合法场景精力余额"
    if remaining_budget is not None:
        if isinstance(remaining_budget, bool) or not isinstance(remaining_budget, int):
            return 0, 0, "invalid", "剩余预算不是整数"
        if remaining_budget < 0:
            remaining_budget = 0
    if isinstance(reserve, bool) or not isinstance(reserve, int) or reserve < 0:
        reserve = 0
    if weekly:
        if mode == "double":
            return 0, 0, "weekly_double_unsupported", (
                "重案回顾（周本）只有单倍 x1（每场 60）档位，倍率 double 不降级，已停止")
        code, reason = _check_cost(stamina, reserve, remaining_budget, unit)
        if code:
            return 0, 0, code, reason
        return 1, unit, "", ""
    if mode == "single":
        code, reason = _check_cost(stamina, reserve, remaining_budget, unit)
        if code:
            return 0, 0, code, reason
        return 1, unit, "", ""
    if mode == "double":
        cost = unit * 2
        code, reason = _check_cost(stamina, reserve, remaining_budget, cost)
        if code:
            return 0, 0, code, reason
        return 2, cost, "", ""
    double_cost = unit * 2
    double_code, _ = _check_cost(stamina, reserve, remaining_budget, double_cost)
    if not double_code:
        return 2, double_cost, "", ""
    code, reason = _check_cost(stamina, reserve, remaining_budget, unit)
    if code:
        return 0, 0, code, reason
    return 1, unit, "", ""


def config_category(config):
    """从任务配置读分类名（缺省 日常筹备）。"""
    data = config if isinstance(config, dict) else {}
    return str(data.get(CONFIG_CATEGORY) or DEFAULT_CATEGORY).strip()


def config_dungeon(config):
    """从任务配置读副本名（缺省 实战锻炼）。"""
    data = config if isinstance(config, dict) else {}
    return str(data.get(CONFIG_DUNGEON) or DEFAULT_DUNGEON).strip()


def config_select_difficulty(config):
    """是否开启难度选择（缺省 False，沿用游戏当前所选难度=旧行为）。"""
    data = config if isinstance(config, dict) else {}
    return _truthy(data.get(CONFIG_SELECT_DIFFICULTY, False))


def config_drain_all(config):
    """是否开启清空体力（打到不能打为止；缺省 False）。"""
    data = config if isinstance(config, dict) else {}
    return _truthy(data.get(CONFIG_DRAIN_ALL, DEFAULT_DRAIN_ALL))


def config_max_unlocked(config):
    """读配置里的最高已解锁阶数（Training Max Unlocked Tier）；空/auto 返回 None。"""
    data = config if isinstance(config, dict) else {}
    raw = data.get("Training Max Unlocked Tier")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, str) and raw.strip().lower() == "auto":
        return None
    normalized, error = normalize_difficulty(raw)
    if error or normalized == "auto":
        return None
    return normalized


def plan_summary(plan):
    """计划的中文摘要（日志用）。"""
    if plan is None:
        return "无历练计划"
    if not plan.ok:
        return "历练计划非法：%s" % plan.reason
    if not plan.rounds:
        return "历练计划 0 场（%s）" % (plan.reason or "无可执行场次")
    if plan.drain_all:
        items = "；".join(
            "%s/%s×%s" % (
                item["category"], item["dungeon"],
                "清空" if (len(plan.items) == 1 or idx == len(plan.items) - 1) else item["runs"],
            )
            for idx, item in enumerate(plan.items)
        )
    else:
        items = "；".join(
            "%s/%s×%d" % (item["category"], item["dungeon"], item["runs"]) for item in plan.items)
    parts = [
        "历练计划 %d 场（%s）" % (plan.planned_rounds, items),
        "倍率=%s" % plan.multiplier_mode,
        "共消耗 %d 精力" % plan.total_cost,
        "预计余额 %d" % plan.stamina_after,
    ]
    if plan.drain_all:
        parts.append("清空体力模式（不限场次/预算）")
    elif plan.effective_budget is not None:
        parts.append("预算 %d（剩余 %d）" % (plan.budget, plan.remaining_budget))
    else:
        parts.append("未设预算上限（单场）")
    if plan.reserve:
        parts.append("预留 %d" % plan.reserve)
    if plan.difficulty is not None:
        parts.append("难度 %s" % difficulty_label(plan.difficulty))
    elif plan.difficulty_requested == "auto":
        parts.append("难度沿用当前所选（未开启难度选择）")
    if plan.weekly_trial:
        parts.append("周本次数已满：只打一场、不领奖")
    elif plan.reason:
        parts.append("提前停止：%s" % plan.reason)
    return "，".join(parts)
