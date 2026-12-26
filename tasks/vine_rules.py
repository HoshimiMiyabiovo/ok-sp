"""红藤秘弈纯逻辑规则层（离线可测，不抓帧、不发输入、不读写游戏窗口）。

本模块把「MIT 策略移植（tasks/vine）」「角色 01-06 差异化策略」「页面/牌桌/商店 OCR 读数解析」
与「结算/领奖/进度决策」收成纯函数/数据类，供 `tasks/vine_flow.py` 调用：

- 手牌决策：`decide_hand`（手牌/目标分/出牌次数/弃牌次数/知情者/策略 → 出牌或弃牌）；
- 商店决策：`decide_shop` / `should_reroll`（商品/余额/知情者/火漆印章 → 购买/刷新/离开）；
- 进度/结算决策：`decide_progress` / `decide_final_round` / `decide_result`；
- 读数解析：`parse_progress` / `parse_role_number` / `parse_stamina` / `classify_page` /
  `parse_board_status` / `parse_shop_view` / `parse_shop_offers`；
- 牌桌几何：`load_rank_templates` / `detect_hand_layout` / `glyph_patch` / `suit_votes` /
  `rank_from_scores`（参考 Gloaming02/silverpalace-auto（MIT）的 1920x1080 手牌识别几何，
  本工程只做离线合成帧回归，**未实机验证**）；
- 续局状态：`load_state_file` / `save_state_file` / `normalize_state`（简单 JSON，原子写）。

角色 01-06 差异化策略（行为参考公开文档描述，本工程独立实现）：
  01 红蔷薇：开局多 10 线索、更早/多一轮换牌找核心；
  02 阿芙：知情者上限 +1、每回合出牌 -1，偏好多知情者与单次高倍收益（同谋/最后一战等）；
  03 劳伦：开局牌组没有人物传闻（J/Q/K），不买加冕/上流阶层/首秀/安可，偏好对子/三张/数字花色；
  04 边沁：回合结束按剩余出牌与弃牌次数换线索，尽量用更少次数过关，商店加码节俭/双子/默契/同乐；
  05 尔阁：手牌上限 +2（10 张）、可买知情者上限 -1（4 格），主攻同族，拉格优先同心→烟熏→四彩；
  06 库拉蒂：牌组只有月牙/羽毛，霜雪/血蔷无效、不买同盟，优先同乐/金月/长风等月/羽收益。

证据状态：导航/F 提示/主菜单/选关（进度「已通关 0/8」、模板 `vine_role_next`）已于 2026-12-24 实机取证；
牌桌手牌、商店、结算与领奖仍为离线推导，待实机开局验证；流程层默认关闭。
"""

import copy
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from tasks.vine import advise, es_solver, informants, market, strategy
from tasks.vine.score import BASE, RANKS

SUITS = "MRSF"
SUIT_NAMES = {"M": "月牙", "R": "蔷薇", "S": "雪花", "F": "羽毛"}
RANK_NAMES = {"T": "10", "J": "J", "Q": "Q", "K": "K", "A": "A"}
STAMINA_PER_REWARD = 5      # 每份红藤奖励消耗 5 行程
STATE_SCHEMA_VERSION = 1


def _normalize_role_number(value):
    raw = str(value if value is not None else "").strip()
    if raw.isdigit():
        raw = raw.zfill(2)
    return raw


@dataclass(frozen=True)
class RoleProfile:
    """角色 01-06 的差异化规则（不改变游戏计分，只影响策略参数与商店权重）。"""

    role_id: str
    name: str
    hand_size: int = 8
    plays_delta: int = 0
    knower_slots_delta: int = 0
    start_clues: int = 0
    no_face: bool = False
    allowed_suits: tuple[str, ...] = tuple(SUITS)
    alliance_allowed: bool = True
    save_clues: bool = False
    prefer_flush: bool = False
    default_strategy: str = "classic"
    reroll_min: int = market.REROLL_MIN
    reroll_turns: int = market.REROLL_TURNS
    knower_weights: dict[str, int] = field(default_factory=dict)
    lager_bonus: dict[str, int] = field(default_factory=dict)
    preferred_lagers: tuple[str, ...] = ()
    blocked_lagers: tuple[str, ...] = ()
    blocked_knowers: tuple[str, ...] = ()


GENERIC_ROLE = RoleProfile(role_id="", name="通用")

ROLE_PROFILES = {
    "01": RoleProfile(
        role_id="01", name="红蔷薇", start_clues=10, reroll_min=18, reroll_turns=4,
        knower_weights={"同谋": 12, "双射之冠": 18, "节俭": 16, "同盟": 14,
                        "金月之冠": 9, "同乐之冠": 10},
    ),
    "02": RoleProfile(
        role_id="02", name="阿芙", plays_delta=-1, knower_slots_delta=1,
        knower_weights={"同谋": 16, "最后一战": 16, "双射之冠": 18, "双子之冠": 12,
                        "默契之冠": 12, "孪生之冠": 13, "二进之冠": 15, "亲与爱": 11},
    ),
    "03": RoleProfile(
        role_id="03", name="劳伦", no_face=True,
        blocked_knowers=("加冕", "上流阶层", "首秀", "安可"),
        knower_weights={"加冕": 0, "上流阶层": 0, "首秀": 0, "安可": 0,
                        "二进之冠": 15, "双子之冠": 13, "孪生之冠": 13, "默契之冠": 13,
                        "双射之冠": 17, "同盟": 14, "血亲之冠": 11, "同乐之冠": 11,
                        "偶合之冠": 9, "偶数至上": 8, "奇数至上": 8},
        lager_bonus={"同心拉格": 4, "双料拉格": 3, "琥珀拉格": 3,
                     "烟熏拉格": 2, "三花拉格": 2, "四彩拉格": 2},
    ),
    "04": RoleProfile(
        role_id="04", name="边沁", save_clues=True,
        knower_weights={"节俭": 19, "双子之冠": 14, "默契之冠": 14, "同乐之冠": 14,
                        "金月之冠": 10, "最后一战": 5, "穷途之冠": 6, "双射之冠": 13},
        preferred_lagers=("同心拉格", "烟熏拉格"),
    ),
    "05": RoleProfile(
        role_id="05", name="尔阁", hand_size=10, knower_slots_delta=-1,
        prefer_flush=True, default_strategy="flush", reroll_min=18, reroll_turns=4,
        blocked_knowers=("安可", "首秀", "二进之冠", "孪生之冠"),
        knower_weights={"同乐之冠": 16, "同盟": 16, "金月之冠": 15, "同谋": 14,
                        "公信之冠": 12, "双射之冠": 11, "加冕": 11, "节俭": 11,
                        "血亲之冠": 11, "最后一战": 11, "饱和集": 10, "顺与从": 10,
                        "安可": 0, "首秀": 0, "二进之冠": 0, "孪生之冠": 0,
                        "双子之冠": 5, "霜雪之冠": 5, "血蔷之冠": 5, "长风之冠": 7,
                        "偶合之冠": 7, "特权": 6},
        lager_bonus={"同心拉格": 6, "烟熏拉格": 4, "四彩拉格": 3},
        preferred_lagers=("同心拉格", "烟熏拉格", "四彩拉格"),
    ),
    "06": RoleProfile(
        role_id="06", name="库拉蒂", allowed_suits=("M", "F"), alliance_allowed=False,
        prefer_flush=True, default_strategy="flush", reroll_min=20, reroll_turns=3,
        blocked_knowers=("同盟", "霜雪之冠", "血蔷之冠"),
        knower_weights={"同盟": 0, "霜雪之冠": 0, "血蔷之冠": 0,
                        "同乐之冠": 16, "金月之冠": 15, "长风之冠": 15, "同谋": 13,
                        "血亲之冠": 12, "双射之冠": 14, "节俭": 14, "苦修": 13,
                        "默契之冠": 8, "双子之冠": 8, "加冕": 12, "偶合之冠": 7,
                        "偶数至上": 6, "奇数至上": 6, "储君之冠": 8, "上流阶层": 8,
                        "首秀": 6, "安可": 6, "二进之冠": 10, "孪生之冠": 11,
                        "最后一战": 10, "穷途之冠": 10, "辐射": 8, "特权": 6},
        lager_bonus={"同心拉格": 4, "烟熏拉格": 2},
        preferred_lagers=("同心拉格", "烟熏拉格"),
    ),
}

# cards.json 里有、但 MIT 权重表未列出的其他知情者：给一个保守的基础权重，
# 避免原版权重表漏掉新版卡池（角色覆盖表可再微调）
EXTRA_WEIGHTS = {
    "同乐之冠": 8, "公信之冠": 7, "高等教育": 6, "众者之冠": 6, "节律之冠": 6,
    "流淌之冠": 7, "承继之冠": 7, "孤行之冠": 6, "奇巧之冠": 6, "镜中之冠": 6,
    "稳定结构": 5, "幸运之冠": 4, "衔尾之冠": 4,
}
# 火漆印章白名单（转换花色/印记）：只买已知效果的印章，不碰未列出的卡
SEAL_ITEMS = {"趋光": 8, "生息": 8, "振翅": 8, "结品": 8, "赋权": 6, "取悦": 6}
SEAL_SUITS = {"趋光": "M", "生息": "R", "振翅": "F", "结品": "S"}
FACE_KNOWERS = ("加冕", "上流阶层", "首秀", "安可")
MIN_BUY_WEIGHT = 8


def role_profile(role_id=None):
    """按角色编号取差异化配置；未知编号/空返回通用配置（不改任何规则）。"""
    rid = _normalize_role_number(role_id)
    return ROLE_PROFILES.get(rid, GENERIC_ROLE)


def merge_shop_weights(role_id=None):
    """合并 MIT 基础权重 + 补充卡池 + 68 位情报商默认权重 + 角色覆盖（被角色屏蔽的知情者为 0）。"""
    profile = role_profile(role_id)
    weights = dict(market.WEIGHTS)
    for name, value in EXTRA_WEIGHTS.items():
        weights.setdefault(name, value)
    for name, value in informants.informant_weights().items():
        weights.setdefault(name, value)
    for name in profile.blocked_knowers:
        weights[name] = 0
    weights.update(profile.knower_weights)
    return weights


def base_score(name, default=(0, 0)):
    """取牌型基础 (传闻, 可信度)（BASE 的只读入口，未知牌型返回 default）。"""
    return BASE.get(name, default)


def _knower_id(name):
    return {"穷途之冠": "qiongtu", "同盟": "alliance", "辐射": "radiate",
            "苦修": "kuxiu"}.get(name, "named")


def _normalize_knowers(knowers):
    out = []
    for item in knowers or []:
        if isinstance(item, str):
            out.append({"id": _knower_id(item), "name": item})
        elif isinstance(item, dict):
            data = dict(item)
            name = str(data.get("name") or data.get("id") or "").strip()
            if not name:
                continue
            data.setdefault("id", _knower_id(name))
            data["name"] = name
            out.append(data)
    return out


def normalize_cards(cards):
    """把字符串/序列手牌规整成 ("AM","KR",...)，非法牌面抛 ValueError。"""
    if cards is None:
        raise ValueError("手牌为空")
    if isinstance(cards, str):
        text = cards.upper().replace("10", "T")
        parts = text.split()
        if len(parts) == 1 and len(parts[0]) > 2 and len(parts[0]) % 2 == 0:
            parts = [parts[0][i:i + 2] for i in range(0, len(parts[0]), 2)]
    else:
        parts = []
        for item in cards:
            parts.append(str(item or "").upper().replace("10", "T").strip())
    out = []
    for card in parts:
        if len(card) != 2 or card[0] not in RANKS or card[1] not in SUITS:
            raise ValueError(f"非法牌面: {card!r}")
        out.append(card)
    return tuple(out)


def default_state(role_id="", strategy=None):
    """构造一局游戏的状态字典（与 MIT 策略引擎字段兼容，另加本工程扩展字段）。"""
    profile = role_profile(role_id)
    state = advise.default_state()
    state.update({
        "schema": STATE_SCHEMA_VERSION,
        "role_id": profile.role_id,
        "strategy": strategy or profile.default_strategy,
        "hand_size": profile.hand_size,
        "max_plays": max(1, 3 + profile.plays_delta),
        "max_disc": 3,
        "slots": max(1, 5 + profile.knower_slots_delta),
        "no_face": profile.no_face,
        "allowed_suits": "".join(profile.allowed_suits),
        "start_clues": profile.start_clues,
        "knowers": [],
        "seals": [],
        "levels": {},
        "targets": {},
        "seen": [],
        "played": {},
        "owned": [],
        "sold": [],
        "sells_done": 0,
        "cur_round": "",
        "last_discards": 3,
        "in_progress": False,
    })
    state["plays"] = state["max_plays"]
    state["disc"] = state["max_disc"]
    return state


fresh_match_state = default_state


def new_run_state(old_state=None, role_id=None, strategy=None):
    """开新一局：清空本局知情者/等级/印章/已见牌，保留历史目标分记录。"""
    old = old_state if isinstance(old_state, dict) else {}
    rid = _normalize_role_number(role_id) or _normalize_role_number(old.get("role_id"))
    profile = role_profile(rid)
    resolved_strategy = strategy or old.get("strategy") or profile.default_strategy
    state = default_state(profile.role_id, resolved_strategy)
    state["targets"] = copy.deepcopy(old.get("targets") or {})
    return state


def normalize_state(data, role_id="", strategy=None):
    """把从 JSON 读到的状态补齐成完整结构（缺字段用默认值，不信任外部文件）。"""
    if not isinstance(data, dict):
        return default_state(role_id, strategy)
    rid = _normalize_role_number(data.get("role_id")) or _normalize_role_number(role_id)
    base = default_state(rid, strategy or data.get("strategy"))
    for key, value in data.items():
        if key in ("knowers", "levels", "seals", "seen", "played", "owned", "sold", "targets"):
            if isinstance(value, (list, dict)):
                base[key] = copy.deepcopy(value)
        else:
            base[key] = value
    base["knowers"] = _normalize_knowers(base.get("knowers"))
    if not isinstance(base.get("seen"), list):
        base["seen"] = []
    if not isinstance(base.get("sold"), list):
        base["sold"] = []
    if not isinstance(base.get("played"), dict):
        base["played"] = {}
    if not isinstance(base.get("levels"), dict):
        base["levels"] = {}
    if not isinstance(base.get("seals"), list):
        base["seals"] = []
    try:
        base["sells_done"] = max(0, int(base.get("sells_done") or 0))
    except (TypeError, ValueError):
        base["sells_done"] = 0
    return base


def load_state_file(path, default=None):
    """读取续局 JSON；缺失/损坏/非对象返回 default（不抛异常）。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    if not isinstance(data, dict):
        return default
    return data


def save_state_file(path, state):
    """原子写续局 JSON（先写 .tmp + fsync 再 os.replace）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=1)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)


# ======================= 角色适配与策略状态 =======================

STRATEGIES = {
    "classic": "原版估分",
    "enhanced": "增强推演",
    "flush": "同色优先",
    "e_s": "E_s 新策略（14 回合满槽可换知情者）",
}

E_S_SELL_ROUND_TOTAL = 14
E_S_MIN_SELL_GAIN = 4
E_S_MIN_TARGET_WEIGHT = 12
E_S_MAX_SELLS_PER_RUN = 2
ROLE_ORDER = tuple(sorted(ROLE_PROFILES))
REWARD_MULTIPLIER_MODES = ("auto", "1", "2", "3")
UNKNOWN_KNOWER_PLACEHOLDER = "未知知情者"


def next_role_id(role_id):
    """按 01..06 顺序返回下一个角色编号；到 06 或未知返回空串。"""
    rid = _normalize_role_number(role_id)
    if rid not in ROLE_ORDER:
        return ""
    idx = ROLE_ORDER.index(rid)
    if idx + 1 < len(ROLE_ORDER):
        return ROLE_ORDER[idx + 1]
    return ""


def is_14_round_stage(state):
    """严格判定当前是否处于 14 回合关卡（非 14 回合或回合未识别一律 False）。"""
    if not isinstance(state, dict):
        return False
    cur = str(state.get("cur_round") or "").strip()
    match = re.fullmatch(r"(\d{1,2})\s*[/／]\s*(\d{1,2})", cur)
    if match:
        rnd, total = int(match.group(1)), int(match.group(2))
        return total == E_S_SELL_ROUND_TOTAL and 1 <= rnd <= total
    try:
        total = int(state.get("round_total"))
        rnd = int(state.get("round_index"))
    except (TypeError, ValueError):
        return False
    return total == E_S_SELL_ROUND_TOTAL and 1 <= rnd <= total


def knower_growth_bonus(card):
    """估算知情者已积累的成长加成（避免误卖高叠层核心）。"""
    if not isinstance(card, dict):
        return 0
    bonus = 0
    try:
        if float(card.get("blue") or 0) > 0:
            bonus += 3
    except (TypeError, ValueError):
        pass
    try:
        red = float(card.get("red") or 0)
        if red > 0:
            bonus += min(10, int(red // 4))
    except (TypeError, ValueError):
        pass
    try:
        if float(card.get("joy") or 1) > 1.0:
            bonus += 5
    except (TypeError, ValueError):
        pass
    try:
        mult = float(card.get("mult") or 1)
        if mult > 1.0:
            bonus += min(12, int(round((mult - 1.0) * 10)))
    except (TypeError, ValueError):
        pass
    return bonus


def effective_knower_weight(card, weights):
    """知情者当前有效权重 = 基础/角色权重 + 已成长加成。"""
    if not isinstance(card, dict):
        return 0
    name = str(card.get("name") or "").strip()
    base = int((weights or {}).get(name, 0) or 0)
    return base + knower_growth_bonus(card)


def choose_knower_to_sell(state, *, target_name, target_weight, target_cost, money,
                          weights, min_gain=E_S_MIN_SELL_GAIN,
                          min_target_weight=E_S_MIN_TARGET_WEIGHT,
                          count_known=True):
    """E_s 满槽换卡：严格筛选可卖且权重显著更低的已持有知情者。

    安全契约（fail-closed）：
    - 仅在 14 回合关卡且知情者计数可见、槽位已满时评估；
    - 候选必须通过 `market.sale_status(card) is True`（宿命/禁卖/未知一律跳过）；
    - 占位符「未知知情者」与同名卡一律跳过；
    - 购买能力：若候选携带显式正整数 `sell_price` 则要求 money+sell_price>=target_cost，
      否则要求当前余额 money>=target_cost（不猜卖出回血）；
    - 必须满足 `target_weight >= min_target_weight` 且 `target_weight - victim_weight >= min_gain`。
    """
    if not count_known or not is_14_round_stage(state):
        return None
    try:
        money = int(money)
        target_cost = int(target_cost)
        target_weight = int(target_weight)
        min_gain = int(min_gain)
        min_target_weight = int(min_target_weight)
    except (TypeError, ValueError):
        return None
    if not (1 <= target_cost <= 18) or target_weight < min_target_weight:
        return None
    knowers = state.get("knowers") or []
    try:
        max_slots = int(state.get("slots") or 0)
    except (TypeError, ValueError):
        return None
    if max_slots <= 0 or len(knowers) < max_slots:
        return None
    eligible = []
    for idx, card in enumerate(knowers):
        if not isinstance(card, dict):
            continue
        name = str(card.get("name") or "").strip()
        if not name or name == UNKNOWN_KNOWER_PLACEHOLDER or name == target_name:
            continue
        if market.sale_status(card) is not True:
            continue
        sell_price = es_solver.refund_for_knower(card)
        funds = money + sell_price if sell_price is not None else money
        if funds < target_cost:
            continue
        eff_weight = effective_knower_weight(card, weights)
        gain = target_weight - eff_weight
        if gain < min_gain:
            continue
        eligible.append((eff_weight, idx, name, sell_price, gain))
    if not eligible:
        return None
    eff_weight, idx, name, sell_price, gain = min(
        eligible, key=lambda item: (item[0], -item[4], item[1]))
    return {
        "index": idx,
        "name": name,
        "weight": eff_weight,
        "sell_price": sell_price,
        "gain": gain,
    }


def apply_role_to_state(state, role_id=None, strategy=None, kurati_flush=None):
    """复制并适配状态给 MIT 策略引擎；按角色应用禁买/牌组花色/策略模式。"""
    raw = state if isinstance(state, dict) else {}
    rid = _normalize_role_number(role_id) or _normalize_role_number(raw.get("role_id"))
    profile = role_profile(rid)
    st = copy.deepcopy(raw)
    st["role_id"] = profile.role_id
    st["knowers"] = _normalize_knowers(st.get("knowers"))
    if not isinstance(st.get("levels"), dict):
        st["levels"] = {}
    st.setdefault("seen", [])
    st.setdefault("played", {})
    st.setdefault("seals", [])
    st.setdefault("targets", {})
    if not isinstance(st.get("seen"), list):
        st["seen"] = []
    if not isinstance(st.get("played"), dict):
        st["played"] = {}
    if not isinstance(st.get("seals"), list):
        st["seals"] = []
    # 当前回合剩余次数：优先用实时读数，缺失才用角色默认值
    max_plays = int(st.get("max_plays") or max(1, 3 + profile.plays_delta))
    max_disc = int(st.get("max_disc") or 3)
    try:
        plays = int(st.get("plays", max_plays))
    except (TypeError, ValueError):
        plays = max_plays
    try:
        disc = int(st.get("disc", st.get("discards", max_disc)))
    except (TypeError, ValueError):
        disc = max_disc
    st["plays"] = plays
    st["disc"] = disc
    st["max_plays"] = max_plays
    st["max_disc"] = max_disc
    st["last_play"] = plays == 1
    st.setdefault("slots", max(1, 5 + profile.knower_slots_delta))
    # 策略模式：classic=原版；enhanced/flush/e_s 启用离线整数计分与两手收尾检测
    mode = str(strategy or st.get("strategy") or profile.default_strategy or "classic").strip().lower()
    if mode not in STRATEGIES:
        mode = "classic"
    st["strategy"] = mode
    enhanced = mode in ("enhanced", "flush", "e_s")
    st["enhanced"] = enhanced
    st["offline_eval"] = enhanced
    st["e_s"] = mode == "e_s"
    st.setdefault("no_face", False)
    st.setdefault("allowed_suits", "".join(profile.allowed_suits))
    if profile.no_face:
        st["no_face"] = True
    if profile.allowed_suits != tuple(SUITS):
        st["allowed_suits"] = "".join(profile.allowed_suits)
    if not profile.alliance_allowed:
        # 库拉蒂的月/羽在同盟里不合并：即使状态里残留同盟也不生效
        st["knowers"] = [k for k in st["knowers"]
                         if k.get("name") != "同盟" and k.get("id") != "alliance"]
    if profile.role_id == "06":
        st["moon_feather"] = True
    if kurati_flush is not None:
        st["kurati_flush"] = bool(kurati_flush)
    else:
        st["kurati_flush"] = bool(st.get("kurati_flush", False))
    if profile.save_clues:
        st["save_clues"] = True
    st["prefer_flush"] = bool(profile.prefer_flush)
    return st


# ======================= 手牌决策 =======================

@dataclass(frozen=True)
class HandDecision:
    """一次出牌/弃牌决策：action=play|discard|stop，cards 为 1-based 手牌位置。"""

    action: str
    cards: tuple[int, ...] = ()
    score: int = 0
    hand_type: str = ""
    reason: str = ""
    scored: int = 0  # 计分牌张数（饱和集等知情者回写用）


def validate_selection(action, indices, hand_size, discards=1):
    """校验选牌指令：最多 5 张、位置在 1..hand_size、不重复；弃牌必须还有次数。"""
    if action not in ("play", "discard"):
        return False
    if isinstance(indices, (str, bytes)):
        return False
    try:
        idx = list(indices)
    except TypeError:
        return False
    if not 1 <= len(idx) <= 5:
        return False
    if any(type(i) is not int for i in idx):
        return False
    if any(not 1 <= i <= hand_size for i in idx):
        return False
    if len(set(idx)) != len(idx):
        return False
    if action == "discard" and discards < 1:
        return False
    return True


def _play_from_choice(choice, target=None):
    score = int(round(float(choice.get("分数", 0) or 0)))
    positions = tuple(int(i) for i in choice.get("位置", ()))
    hand_type = str(choice.get("牌型", ""))
    reason = f"{hand_type} 预估 {score}"
    if target is not None and score >= target:
        reason += f" ≥ 目标 {target}"
    scored = len(choice.get("计分牌") or ())
    return HandDecision("play", positions, score, hand_type, reason, scored)


def _plan_classic(cards, st, need):
    action, idx, best = strategy.plan(list(cards), st, need)
    if action == "discard":
        best_score = int(round(float(best.get("分数", 0) or 0)))
        return HandDecision("discard", tuple(int(i) for i in idx), 0, "",
                            f"弃牌换牌（当前最高 {best_score} < 目标 {need}）")
    return _play_from_choice(best, need)


def _plan_save_clues(cards, st, need, profile):
    """边沁：优先用现有手牌两手内收掉；不要为了多留次数把稳过的牌弃掉。"""
    disc = int(st["disc"])
    choices = advise.solve(list(cards), st, discards=disc)
    best = choices[0]
    if best["分数"] >= need:
        return _play_from_choice(best, need)
    if st["plays"] > 1:
        finish = strategy.two_play_finish(choices, st, need, best)
        if finish is not None:
            return _play_from_choice(finish, need)
        if best["分数"] * st["plays"] >= need:
            return _play_from_choice(best, need)
    if disc <= 0:
        return _play_from_choice(best, need)
    return _plan_classic(cards, st, need)


def _plan_flush(cards, st, need, profile):
    """同色优先/角色 05、06：没有稳过方案时，先留 3-4 张同色牌追同族。"""
    disc = int(st["disc"])
    plays = int(st["plays"])
    choices = advise.solve(list(cards), st, discards=disc)
    best = choices[0]
    if best["分数"] >= need:
        return _play_from_choice(best, need)
    if plays > 1 and (st.get("enhanced") or st.get("offline_eval")):
        finish = strategy.two_play_finish(choices, st, need, best)
        if finish is not None:
            return _play_from_choice(finish, need)
    if disc > 0:
        allowed = tuple(profile.allowed_suits or SUITS)
        counts = Counter(c[1] for c in cards if c[1] in allowed)
        if counts:
            suit, count = max(counts.items(), key=lambda item: (item[1], -SUITS.index(item[0])))
            if 3 <= count <= 4:
                keep_idx = [i for i, c in enumerate(cards) if c[1] == suit]
                if 1 <= len(keep_idx) <= 5:
                    off = [i for i, c in enumerate(cards) if c[1] != suit]
                    off.sort(key=lambda i: (advise.val(cards[i]), i))
                    drop = sorted(off[:min(5, len(off))])
                    if drop:
                        return HandDecision(
                            "discard", tuple(i + 1 for i in drop), 0, "",
                            f"留 {count} 张{SUIT_NAMES.get(suit, suit)}追同族")
    return _plan_classic(cards, st, need)


def _resolve_need(state, need):
    if need is not None:
        try:
            return int(need)
        except (TypeError, ValueError):
            return None
    if not isinstance(state, dict):
        return None
    for key in ("need", "target_score"):
        value = state.get(key)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    me, opp = state.get("me"), state.get("opp")
    if me is not None and opp is not None:
        try:
            return int(opp) - int(me)
        except (TypeError, ValueError):
            return None
    return None


def decide_hand(state, *, role_id=None, need=None, strategy=None, kurati_flush=None):
    """纯逻辑手牌决策：返回 HandDecision(play/discard/stop)。

    state 需含 cards 与剩余 plays/disc（可含 knowers/levels/seen/played/me/opp）；
    策略模式：classic=MIT 原版；enhanced=增强推演；flush=同色优先；e_s=E_s 配对 Rollout；
    kurati_flush=True 时库拉蒂优先走精确超几何主动弃牌追同族。任何非法/信息不足都返回 stop。
    """
    raw = state if isinstance(state, dict) else {}
    rid = _normalize_role_number(role_id) or _normalize_role_number(raw.get("role_id"))
    profile = role_profile(rid)
    raw_cards = raw.get("cards", raw.get("hand"))
    try:
        cards = normalize_cards(raw_cards)
    except ValueError as exc:
        return HandDecision("stop", reason=f"手牌无法解析: {exc}")
    if not cards:
        return HandDecision("stop", reason="没有手牌")
    target = _resolve_need(raw, need)
    if target is None:
        return HandDecision("stop", reason="目标分未识别")
    if target <= 0:
        return HandDecision("stop", reason="目标分已达成，等待回合结算")
    st = apply_role_to_state(raw, role_id=rid, strategy=strategy, kurati_flush=kurati_flush)
    st.pop("cards", None)
    st.pop("hand", None)
    if int(st["plays"]) < 1:
        return HandDecision("stop", reason="没有剩余出牌次数")
    mode = st.get("strategy") or "classic"
    try:
        decision = None
        if st.get("moon_feather") and st.get("kurati_flush"):
            choices = advise.solve(list(cards), st, discards=int(st["disc"]))
            best = choices[0]
            flush_move = globals()["strategy"].flush_plan(list(cards), st, target, best)
            if flush_move is not None:
                f_action, f_idx, f_best = flush_move
                if f_action == "discard":
                    decision = HandDecision(
                        "discard", tuple(int(i) for i in f_idx), 0, "",
                        "库拉蒂主动弃牌追同族（--kurati-flush 精确组合期望）")
                else:
                    decision = _play_from_choice(f_best, target)
        if decision is None:
            if mode == "e_s":
                e_action, e_idx, e_best = es_solver.es_play_choose(list(cards), st, target)
                if e_action == "discard":
                    best_score = int(round(float(e_best.get("分数", 0) or 0)))
                    decision = HandDecision(
                        "discard", tuple(int(i) for i in e_idx), 0, "",
                        f"E_s 配对推演弃牌换牌（当前最高 {best_score} < 目标 {target}）")
                else:
                    decision = _play_from_choice(e_best, target)
            elif mode == "flush" or profile.prefer_flush:
                decision = _plan_flush(cards, st, target, profile)
            elif profile.save_clues:
                decision = _plan_save_clues(cards, st, target, profile)
            else:
                decision = _plan_classic(cards, st, target)
    except (ValueError, KeyError, TypeError) as exc:
        return HandDecision("stop", reason=f"策略计算失败: {exc}")
    if decision is None:
        return HandDecision("stop", reason="策略未给出可执行动作")
    if not validate_selection(decision.action, decision.cards, len(cards), int(st["disc"])):
        return HandDecision("stop", reason=f"策略动作非法: {decision.action} {decision.cards}")
    return decision


# ======================= 商店决策 =======================

@dataclass(frozen=True)
class ShopOffer:
    """商店一个商品位：name/cost（None=价格未识别）/x,y（购买按钮中心，1920x1080 参考坐标）。"""

    name: str
    cost: int | None = None
    x: float = 0.0
    y: float = 0.0
    desc: str = ""


@dataclass(frozen=True)
class ShopDecision:
    """商店动作：buy（offer/cost/kind/weight/effects）| refresh | leave。"""

    action: str
    offer: str = ""
    cost: int = 0
    kind: str = ""
    weight: int = 0
    effects: dict = field(default_factory=dict)
    reason: str = ""


def _coerce_offer(raw):
    if isinstance(raw, ShopOffer):
        return raw
    if isinstance(raw, dict):
        name = str(raw.get("name") or raw.get("t") or "").strip()
        return ShopOffer(name=name, cost=raw.get("cost"), x=float(raw.get("x", 0) or 0),
                         y=float(raw.get("y", 0) or 0), desc=str(raw.get("desc") or ""))
    name = str(getattr(raw, "name", "") or "").strip()
    return ShopOffer(name=name, cost=getattr(raw, "cost", None),
                     x=float(getattr(raw, "x", 0) or 0), y=float(getattr(raw, "y", 0) or 0),
                     desc=str(getattr(raw, "desc", "") or ""))


def _desc_bonus(desc):
    bonus = 0
    if re.search("恐惧[：:]", desc):
        bonus += 5
    if re.search("狡猾[：:]", desc):
        bonus += 3
    if re.search("[愉怵]悦[：:]", desc):
        bonus += 6
    return bonus


def knower_record(name, desc=""):
    """按 OCR 说明构造知情者记录（恐惧 +50 传闻 / 狡猾 +10 可信度 / 愉悦 x1.5）。"""
    record = {"id": _knower_id(name), "name": name}
    desc = desc or ""
    if re.search("恐惧[：:]", desc):
        record["blue"] = 50
    if re.search("狡猾[：:]", desc):
        record["red"] = 10
    if re.search("[愉怵]悦[：:]", desc):
        record["joy"] = 1.5
    return record


def _lager_allowed(name, st, profile):
    if name in profile.blocked_lagers:
        return False
    if profile.preferred_lagers:
        return name in profile.preferred_lagers
    return bool(market.select_lagers(st, [(0, name, 0, 0, None)]))


def _lager_weight(name, held, st, profile):
    hand = market.LAGER[name][0]
    weight = 8 if hand in ("散证", "成对", "双发") else 6
    uses = int((st.get("played") or {}).get(hand, 0) or 0)
    weight += min(5, 2 * uses)
    if hand == "散证" and held & {"加冕", "上流阶层", "首秀"}:
        weight += 2
    if hand == "成对" and "二进之冠" in held:
        weight += 4
    if hand in ("成对", "双发") and held & {"双射之冠", "孪生之冠", "双子之冠", "默契之冠"}:
        weight += 4
    if hand == "同族" and held & {"同盟", "亲与爱", "血亲之冠"}:
        weight += 6
    if hand == "连环" and held & {"跳跃", "顺与从"}:
        weight += 5
    weight += int(profile.lager_bonus.get(name, 0) or 0)
    return weight


def _seal_weight(name, profile):
    weight = int(SEAL_ITEMS.get(name, 0) or 0)
    if weight <= 0:
        return 0
    suit = SEAL_SUITS.get(name)
    if suit and suit not in profile.allowed_suits:
        return 0
    if profile.prefer_flush and suit:
        weight += 4
    return weight


def should_reroll(state, money, turn=0, role_id=None):
    """是否建议刷新商店（角色 01/05 更早、多一轮）。纯 API 可用；流程层固定不刷新。"""
    if isinstance(state, dict):
        rid = _normalize_role_number(role_id) or _normalize_role_number(state.get("role_id"))
    else:
        rid = _normalize_role_number(role_id)
    profile = role_profile(rid)
    try:
        turn = int(turn)
        money = int(money)
    except (TypeError, ValueError):
        return False
    if turn < 0 or turn >= profile.reroll_turns:
        return False
    if money >= profile.reroll_min:
        return True
    if profile.role_id in ("01", "05", "06"):
        return False
    st = apply_role_to_state(state if isinstance(state, dict) else {}, role_id=profile.role_id)
    return bool(market.should_reroll(st, money, turn))


def decide_shop(state, *, role_id=None, offers=None, money=None, strategy=None,
                allow_reroll=False, refresh_turn=0, count_known=True,
                allow_sell=False, sell_min_gain=E_S_MIN_SELL_GAIN,
                sell_min_target_weight=E_S_MIN_TARGET_WEIGHT,
                sells_done=0, max_sells=E_S_MAX_SELLS_PER_RUN,
                e_s_enabled=None):
    """纯逻辑商店决策：只买白名单里权重大于门槛且买得起的商品。

    不猜价格（None/0/99 直接跳过）；知情者计数不可见时不买知情者；
    火漆印章占满 2 格后不再买；默认 allow_reroll=False（流程层固定不刷新商店）；
    仅当 allow_sell=True 且处于 E_s 模式、14 回合关卡、槽位已满且计数可见时，
    才评估出售满足 `market.sale_status(card) is True` 的低权知情者以换取更高权新卡。
    """
    raw = state if isinstance(state, dict) else {}
    rid = _normalize_role_number(role_id) or _normalize_role_number(raw.get("role_id"))
    profile = role_profile(rid)
    st = apply_role_to_state(raw, role_id=rid, strategy=strategy)
    if offers is None and isinstance(state, dict):
        offers = state.get("shop_offers", state.get("offers"))
    if money is None and isinstance(state, dict):
        money = state.get("money")
    if money is None:
        return ShopDecision("leave", reason="秘密线索余额未识别，不购买")
    try:
        money = int(money)
    except (TypeError, ValueError):
        return ShopDecision("leave", reason="秘密线索余额非法，不购买")
    if money < 0:
        return ShopDecision("leave", reason="秘密线索余额非法，不购买")
    candidates = []
    sell_targets = []
    weights = merge_shop_weights(profile.role_id)
    held = {k["name"] for k in st["knowers"]}
    slots = int(st.get("slots") or 0) - len(held)
    seal_count = len(st.get("seals") or [])
    seal_limit = int(st.get("seal_limit") or 2)
    for item in offers or []:
        offer = _coerce_offer(item)
        if not offer.name:
            continue
        name = offer.name
        desc = offer.desc or ""
        effects = {}
        if name in market.LAGER:
            if not _lager_allowed(name, st, profile):
                continue
            kind = "lager"
            weight = _lager_weight(name, held, st, profile)
        elif name in weights:
            weight = int(weights.get(name) or 0)
            if weight <= 0 or name in held:
                continue
            if name in FACE_KNOWERS and (profile.no_face or st.get("no_face")):
                continue
            if name in profile.blocked_knowers:
                continue
            kind = "knower"
            weight += _desc_bonus(desc)
            if slots <= 2 and weight < 11:
                weight -= 4
            if "宿命" in desc and weight < 10:
                weight -= 3
            effects = knower_record(name, desc)
            if slots <= 0:
                if offer.cost is not None:
                    try:
                        t_cost = int(offer.cost)
                    except (TypeError, ValueError):
                        t_cost = 99
                    if 1 <= t_cost <= 18:
                        sell_targets.append((weight, -t_cost, name, t_cost, effects))
                continue
        elif name in SEAL_ITEMS:
            if seal_count >= seal_limit:
                continue
            weight = _seal_weight(name, profile)
            if weight <= 0:
                continue
            kind = "seal"
        else:
            continue
        if weight < MIN_BUY_WEIGHT:
            continue
        if offer.cost is None:
            continue
        try:
            cost = int(offer.cost)
        except (TypeError, ValueError):
            continue
        rec = effects if kind == "knower" else None
        if not market.affordable(weight, cost, money, rec, bool(count_known)):
            continue
        candidates.append((weight, -cost, kind, name, cost, effects))
    if not candidates:
        use_e_s = bool(st.get("e_s")) if e_s_enabled is None else bool(e_s_enabled)
        try:
            sells_done_i = int(sells_done or 0)
            max_sells_i = int(max_sells or 0)
        except (TypeError, ValueError):
            sells_done_i, max_sells_i = 0, 0
        if (allow_sell and use_e_s and sells_done_i < max_sells_i
                and count_known and slots <= 0 and sell_targets and is_14_round_stage(st)):
            best_sell = None
            for target_w, neg_t_cost, target_name, target_cost, target_eff in sorted(
                    sell_targets, key=lambda item: (item[0], item[1], item[2]), reverse=True):
                victim = choose_knower_to_sell(
                    st, target_name=target_name, target_weight=target_w,
                    target_cost=target_cost, money=money, weights=weights,
                    min_gain=sell_min_gain, min_target_weight=sell_min_target_weight,
                    count_known=count_known)
                if victim is not None:
                    best_sell = (victim, target_name, target_w, target_cost, target_eff)
                    break
            if best_sell is not None:
                victim, target_name, target_w, target_cost, target_eff = best_sell
                return ShopDecision(
                    "sell",
                    offer=victim["name"],
                    cost=int(victim["sell_price"] or 0),
                    kind="knower",
                    weight=int(victim["weight"]),
                    effects={
                        "replace_with": target_name,
                        "target_weight": int(target_w),
                        "target_cost": int(target_cost),
                        "target_effects": dict(target_eff),
                        "gain": int(victim["gain"]),
                        "slot_index": int(victim["index"]),
                    },
                    reason=(
                        f"E_s 14 回合满槽换卡：出售「{victim['name']}」(权 {victim['weight']}) "
                        f"换取「{target_name}」(权 {target_w}，净增 +{victim['gain']})"),
                )
        if allow_reroll and should_reroll(st, money, refresh_turn, profile.role_id):
            return ShopDecision("refresh", reason="没有可买商品且满足刷新条件")
        return ShopDecision("leave", reason="没有可买的白名单商品")
    weight, _neg_cost, kind, name, cost, effects = max(
        candidates, key=lambda item: (item[0], item[1], item[3]))
    return ShopDecision("buy", offer=name, cost=cost, kind=kind, weight=weight,
                        effects=dict(effects),
                        reason=f"{kind} {name} 权重 {weight} 花费 {cost}")


# ======================= 进度 / 结算 / 领奖决策 =======================

@dataclass(frozen=True)
class ProgressDecision:
    """角色/关卡选择决策：start（挑战当前）| switch_role（切下一角色）| stop。"""

    action: str
    reason: str = ""
    locked: bool = False


def decide_progress(cleared, total, *, mode="advance", role_id="", next_role=None,
                    locked=False, visited_full=()):
    """读「已通关 x/y」后的选择：逐关挑战在 x>=y 时切角色；重复当前关不切角色。"""
    if locked:
        return ProgressDecision("stop", "下一角色未解锁或角色已全部通关", True)
    if cleared is None or total is None:
        return ProgressDecision("stop", "已通关进度未识别")
    try:
        cleared = int(cleared)
        total = int(total)
    except (TypeError, ValueError):
        return ProgressDecision("stop", "已通关进度非法")
    if total <= 0 or not 0 <= cleared <= total <= 12:
        return ProgressDecision("stop", f"已通关进度异常 {cleared}/{total}")
    if mode == "repeat":
        return ProgressDecision("start", f"重复当前关卡（已通关 {cleared}/{total}）")
    if cleared >= total:
        resolved_next = next_role or next_role_id(role_id)
        visited = {_normalize_role_number(r) for r in (visited_full or ()) if r}
        norm_role = _normalize_role_number(role_id)
        if resolved_next and resolved_next in visited and norm_role in visited:
            return ProgressDecision(
                "stop",
                f"所有可见角色均已通关（{norm_role or '?'} 已满且 {resolved_next} 已遍历）",
                True)
        if resolved_next:
            return ProgressDecision("switch_role",
                                    f"角色 {role_id or '?'} 已通关 {cleared}/{total}，切到角色 {resolved_next}")
        return ProgressDecision("switch_role",
                                f"角色 {role_id or '?'} 已通关 {cleared}/{total}，切到下一角色")
    return ProgressDecision("start",
                            f"角色 {role_id or '?'} 已通关 {cleared}/{total}，继续下一难度")


@dataclass(frozen=True)
class RoundDecision:
    """末回合结算决策：settle（只点左侧「结算」）| stop。"""

    action: str
    target_text: str = ""
    reason: str = ""


def decide_final_round(texts, *, round_index=None, round_total=None):
    """末回合出现「红藤尽头」与「结算」时，核对回合数后只允许点「结算」。"""
    normalized = [compact_text(t) for t in (texts or [])]
    joined = "".join(normalized)
    if "红藤尽头" not in joined:
        return RoundDecision("stop", reason="未识别到「红藤尽头」，不是末回合结算页或画面不符")
    if not any(text == "结算" for text in normalized):
        return RoundDecision("stop", reason="未识别到独立的「结算」按钮文案，不点击")
    if round_index is None or round_total is None:
        return RoundDecision("stop", reason="回合数未核对，不点击结算")
    try:
        round_index = int(round_index)
        round_total = int(round_total)
    except (TypeError, ValueError):
        return RoundDecision("stop", reason="回合数非法，不点击结算")
    if not (1 <= round_index <= round_total <= 30):
        return RoundDecision("stop", reason=f"回合数异常 {round_index}/{round_total}，不点结算")
    if round_index != round_total:
        return RoundDecision("stop", reason=f"不是最后一回合（{round_index}/{round_total}），不点结算")
    return RoundDecision("settle", target_text="结算",
                         reason=f"最后一回合 {round_index}/{round_total}，只点「结算」")


@dataclass(frozen=True)
class ResultDecision:
    """结算/奖励页动作：stats_continue/retry/claim/skip/exit/stop。"""

    action: str
    target_text: str = ""
    claim_count: int = 0
    stamina_cost: int = 0
    reason: str = ""
    multiplier: int = 1


def normalize_multiplier_mode(value):
    """归一化领奖倍数配置：auto / 1 / 2 / 3（非法值退回 '1'，保守不猜高倍）。"""
    raw = str(value if value is not None else "1").strip().lower()
    mapping = {
        "auto": "auto", "自动": "auto",
        "1": "1", "single": "1", "单倍": "1", "x1": "1", "×1": "1", "1x": "1", "1倍": "1",
        "2": "2", "double": "2", "双倍": "2", "x2": "2", "×2": "2", "2x": "2", "2倍": "2",
        "3": "3", "triple": "3", "三倍": "3", "x3": "3", "×3": "3", "3x": "3", "3倍": "3",
    }
    return mapping.get(raw, "1")


def resolve_reward_multiplier(stamina, remaining_claims, *, mode="1", auto_downgrade=False,
                              reserve_stamina=0, available_multipliers=(1, 2, 3),
                              stamina_per_reward=STAMINA_PER_REWARD):
    """按余额/预留/剩余领奖上限与页面可选档位决定领奖倍数（返回 (倍数, 原因)）。"""
    try:
        remaining = int(remaining_claims)
    except (TypeError, ValueError):
        return 0, "剩余领奖次数非法"
    if remaining <= 0:
        return 0, "已达本次运行领奖上限"
    if stamina is None:
        return 0, "行程余额未识别，不领奖"
    try:
        stamina_value = int(stamina)
        reserve = max(0, int(reserve_stamina or 0))
        cost_unit = max(1, int(stamina_per_reward or STAMINA_PER_REWARD))
    except (TypeError, ValueError):
        return 0, "行程余额/预留非法，不领奖"
    usable = stamina_value - reserve
    if usable < cost_unit:
        if reserve > 0:
            return 0, f"扣除预留 {reserve} 后行程 {usable} < {cost_unit}，不领奖"
        return 0, f"行程 {stamina_value} < {cost_unit}，不领奖"
    allowed = sorted({int(m) for m in (available_multipliers or (1,))
                      if isinstance(m, (int, float)) and not isinstance(m, bool) and int(m) >= 1})
    if not allowed:
        return 0, "无可用领奖档位"
    norm_mode = normalize_multiplier_mode(mode)
    if norm_mode == "auto":
        fitting = [m for m in allowed if m <= remaining and m * cost_unit <= usable]
        if not fitting:
            return 0, f"自动调档无满足余额 {usable} / 剩余 {remaining} 份的档位"
        chosen = fitting[-1]
        return chosen, f"自动按余额选 x{chosen}（可用行程 {usable}，消耗 {chosen * cost_unit}）"
    want = int(norm_mode)
    if auto_downgrade:
        fitting = [m for m in allowed if m <= want and m <= remaining and m * cost_unit <= usable]
        if not fitting:
            return 0, f"目标 x{want}（允许降档）无满足余额 {usable} / 剩余 {remaining} 份的档位"
        chosen = fitting[-1]
        if chosen < want:
            return chosen, f"余额/上限不足 x{want}，自动降档为 x{chosen}（消耗 {chosen * cost_unit}）"
        return chosen, f"按配置选 x{chosen}（消耗 {chosen * cost_unit}）"
    if want not in allowed:
        return 0, f"页面未提供 x{want} 档位（可选 {allowed}）"
    if want > remaining:
        return 0, f"剩余领奖次数 {remaining} < 目标倍数 x{want}，不领奖"
    if want * cost_unit > usable:
        return 0, f"可用行程 {usable} < x{want} 所需 {want * cost_unit}，不领奖"
    return want, f"按配置选 x{want}（消耗 {want * cost_unit}）"


def _skip_target(has_skip_full, has_skip, has_exit):
    if has_skip_full:
        return "跳过并退出"
    if has_skip:
        return "跳过"
    if has_exit:
        return "退出"
    return ""


def decide_result(texts, *, won=None, auto_retry=True, retries=0, max_retries=5,
                  auto_claim=False, max_claim=0, claims_done=0, stamina=None,
                  stamina_per_reward=STAMINA_PER_REWARD,
                  multiplier=1, auto_downgrade=False, reserve_stamina=0,
                  available_multipliers=None):
    """通关/失败结算页的纯逻辑决策（领奖默认关闭，每份消耗 5 行程；支持按余额调倍数）。"""
    normalized = [compact_text(t) for t in (texts or [])]
    joined = "".join(normalized)

    def has(word):
        return any(word in text for text in normalized) or word in joined

    retry = has("重新挑战")
    claim = has("领取奖励")
    skip_full = has("跳过并退出")
    skip = skip_full or has("跳过")
    exit_btn = has("退出")
    hints = [word for word in ("点击空白处继续", "点击任意处继续", "点击空白继续") if has(word)]
    if not any((retry, claim, skip, exit_btn)) and hints:
        return ResultDecision("stats_continue", hints[0],
                              reason="失败统计页，点空白继续到结算选项")
    failed = ("失败" in joined) or (retry and not skip)
    if won is not None:
        failed = not won
    if failed:
        try:
            retries = int(retries)
            max_retries = int(max_retries)
        except (TypeError, ValueError):
            retries, max_retries = 0, 0
        if auto_retry and retries < max_retries and retry:
            return ResultDecision("retry", "重新挑战",
                                  reason=f"失败重试（第 {retries + 1}/{max_retries} 次）")
        if exit_btn:
            return ResultDecision("exit", "退出", reason="失败且不重试/次数用尽，退出")
        if retry:
            return ResultDecision("stop", reason="失败重试次数已用尽且未识别到退出按钮")
        return ResultDecision("stop", reason="失败页未识别到可用按钮")
    # 胜利结算页
    if auto_claim and claim:
        try:
            max_claim = int(max_claim)
            claims_done = int(claims_done)
        except (TypeError, ValueError):
            max_claim, claims_done = 0, 0
        remaining = max_claim - claims_done
        if remaining <= 0 or max_claim <= 0:
            pass  # 达到本次运行领奖上限，按跳过处理
        else:
            mode = normalize_multiplier_mode(multiplier)
            allowed = available_multipliers
            if allowed is None:
                allowed = (1, 2, 3) if mode != "1" else (1,)
            chosen, mult_reason = resolve_reward_multiplier(
                stamina, remaining, mode=mode, auto_downgrade=bool(auto_downgrade),
                reserve_stamina=reserve_stamina, available_multipliers=allowed,
                stamina_per_reward=stamina_per_reward,
            )
            if chosen <= 0:
                return ResultDecision("skip", _skip_target(skip_full, skip, exit_btn),
                                      reason=mult_reason)
            cost = chosen * stamina_per_reward
            return ResultDecision(
                "claim", "领取奖励", claim_count=chosen, stamina_cost=cost,
                multiplier=chosen,
                reason=f"领取 {chosen} 份奖励消耗 {cost} 行程"
                f"（{mult_reason}；本次运行已领 {claims_done}/{max_claim}）")
    target = _skip_target(skip_full, skip, exit_btn)
    if target:
        return ResultDecision("skip", target, reason="未开启领奖或达到上限，跳过奖励")
    if claim:
        return ResultDecision("stop", reason="结算页只有「领取奖励」但未开启领奖，不点击")
    return ResultDecision("stop", reason="结算页未识别到跳过/退出按钮")


# ======================= OCR 文本解析（纯逻辑） =======================

@dataclass(frozen=True)
class TextView:
    """OCR 框的归一化文本与中心点（纯逻辑解析输入，不依赖 ok-script Box）。"""

    text: str
    cx: float
    cy: float


def compact_text(text):
    """去掉所有空白（OCR 常在汉字间插空格）。"""
    return re.sub(r"\s+", "", str(text or ""))


def text_views(boxes):
    """把 Box / 字典 {t|cx|cy} / TextView 列表统一成 TextView 列表。"""
    views = []
    for item in boxes or []:
        if isinstance(item, TextView):
            views.append(item)
            continue
        if isinstance(item, dict):
            text = str(item.get("t", item.get("text", item.get("name", ""))) or "")
            if "cx" in item and "cy" in item:
                cx, cy = float(item["cx"]), float(item["cy"])
            else:
                cx = float(item.get("x", 0) or 0) + float(item.get("width", item.get("w", 0)) or 0) / 2.0
                cy = float(item.get("y", 0) or 0) + float(item.get("height", item.get("h", 0)) or 0) / 2.0
            views.append(TextView(text, cx, cy))
            continue
        text = str(getattr(item, "name", item) or "")
        if hasattr(item, "x") and hasattr(item, "width"):
            cx = float(item.x) + float(item.width) / 2.0
            cy = float(item.y) + float(item.height) / 2.0
            views.append(TextView(text, cx, cy))
        elif hasattr(item, "cx") and hasattr(item, "cy"):
            views.append(TextView(text, float(item.cx), float(item.cy)))
        else:
            views.append(TextView(text, 0.0, 0.0))
    return views


def _frame_dims(frame_size):
    if frame_size and len(frame_size) == 2:
        try:
            width, height = int(frame_size[0]), int(frame_size[1])
        except (TypeError, ValueError):
            return 1920, 1080
        if width > 0 and height > 0:
            return width, height
    return 1920, 1080


_PROGRESS_PATTERN = re.compile(r"已通关\D{0,4}(\d{1,2})\s*[/／]\s*(\d{1,2})")


def parse_progress(texts):
    """解析「已通关 x/y」（如实机 已通关 0/8，或 已通关 1/3 / 已通关1／3），非法/冲突返回 None。"""
    found = set()
    for raw in texts or []:
        compact = compact_text(raw)
        match = _PROGRESS_PATTERN.search(compact)
        if match:
            cleared, total = int(match.group(1)), int(match.group(2))
            if 0 <= cleared <= total <= 12 and total > 0:
                found.add((cleared, total))
    if len(found) == 1:
        return found.pop()
    if found:
        return None
    joined = "".join(compact_text(t) for t in (texts or []))
    match = _PROGRESS_PATTERN.search(joined)
    if match:
        cleared, total = int(match.group(1)), int(match.group(2))
        if 0 <= cleared <= total <= 12 and total > 0:
            return cleared, total
    return None


def parse_role_number(texts):
    """从 OCR 文本里读角色编号 01-06（只认独立数字或「角色/编号/人物」前缀）。"""
    candidates = set()
    for raw in texts or []:
        compact = compact_text(raw)
        if re.fullmatch(r"0?[1-6]", compact):
            candidates.add(compact.zfill(2))
            continue
        match = re.search(r"(?:角色|编号|人物)\D{0,2}0?([1-6])(?![/／\d])", compact)
        if match:
            candidates.add("0" + match.group(1))
    if len(candidates) == 1:
        return candidates.pop()
    return ""


_STAMINA_PATTERN = re.compile(r"(\d{1,3})\s*[/／]\s*(\d{2,3})")


def parse_stamina(texts):
    """解析行程「当前/上限」（上限 20-999，排除手牌 8/8、回合 1/3 这类小比例）。"""
    found = set()
    for raw in texts or []:
        compact = compact_text(raw)
        for match in _STAMINA_PATTERN.finditer(compact):
            current, maximum = int(match.group(1)), int(match.group(2))
            if current <= maximum and 20 <= maximum <= 999:
                found.add((current, maximum))
    if len(found) == 1:
        return found.pop()
    return None


def classify_page(texts):
    """把页面 OCR 文本分类成流程页面名；无法确认返回 unknown。"""
    normalized = [compact_text(t) for t in (texts or [])]
    joined = "".join(normalized)
    if not joined:
        return "unknown"
    if "内幕交换" in joined and ("确定" in joined or "确认" in joined):
        return "tutorial"
    if (any(word in joined for word in ("购买铁币", "行程不足", "铁币不足"))
            or ("补充" in joined and any(word in joined for word in ("取消", "确认", "付费", "购买")))):
        return "refill"
    if "红藤尽头" in joined and "结算" in joined:
        return "final_round"
    if "竞秘失败" in joined and not any(
            word in joined for word in ("重新挑战", "退出", "领取奖励", "跳过")):
        return "fail_stats"
    if (("跳过并退出" in joined or "领取奖励" in joined)
            and any(word in joined for word in ("跳过", "退出", "重新挑战", "继续"))):
        return "reward"
    if "重新挑战" in joined and any(word in joined for word in ("退出", "失败", "跳过")):
        return "reward"
    if "桌边服务" in joined and any(
            word in joined for word in ("下一回合", "购买", "更换", "知情者", "火漆印章")):
        return "shop"
    if "回合开始" in joined and "对手得分" in joined:
        return "round_start"
    if (("胜利奖励" in joined and "秘密线索" in joined)
            or ("剩余出牌次数" in joined and "回合" not in joined)):
        return "round_win"
    if (("已通关" in joined and ("挑战" in joined or "开始竞秘" in joined))
            or "开始竞秘" in joined):
        return "character"
    if "挑战" in joined and any(word in joined for word in ("角色", "难度", "选择")) and "回合" not in joined:
        return "character"
    if (("出牌" in joined or "弃牌" in joined)
            and any(word in joined for word in ("对方", "我方", "火漆", "手牌"))
            and "回合" in joined):
        return "table"
    return "unknown"

# ======================= 牌桌 / 商店读数解析 =======================

@dataclass(frozen=True)
class BoardStatus:
    """牌桌顶部/中部读数（1920x1080 参考坐标；缺项为 None，不猜）。"""

    round_index: int | None = None
    round_total: int | None = None
    round_text: str = ""
    me: int | None = None
    opp: int | None = None
    plays: int | None = None
    discards: int | None = None
    sort_mode: str = ""          # "rank"=点数 / "suit"=花色 / ""=未见或冲突
    hand_counter: tuple[int, int] | None = None

    def is_ready(self):
        return (self.round_index is not None and self.round_total is not None
                and self.me is not None and self.opp is not None
                and self.plays is not None and self.discards is not None)


def _right_number(views, label, width, tol):
    """找标签框右侧同一行最近的数字框（处理「我方：」与分数分框的 OCR 情况）。"""
    values = set()
    for view in views:
        if label not in compact_text(view.text):
            continue
        candidates = []
        for other in views:
            if other is view:
                continue
            text = compact_text(other.text)
            if not re.fullmatch(r"[\d,，]+", text):
                continue
            if abs(other.cy - view.cy) > tol:
                continue
            gap = other.cx - view.cx
            if 0 < gap <= 0.25 * width:
                candidates.append((gap, int(re.sub(r"\D", "", text))))
        if candidates:
            candidates.sort()
            values.add(candidates[0][1])
    if len(values) == 1:
        return values.pop()
    return None


def _parse_int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def parse_board_status(boxes, frame_size=None):
    """解析牌桌读数：回合/我方/对方/出牌次数/弃牌次数/排序/手牌计数。无文本返回 None。"""
    views = text_views(boxes)
    if not views:
        return None
    width, height = _frame_dims(frame_size)
    tol = max(12.0, 0.025 * height)
    texts = [compact_text(v.text) for v in views]
    joined = "".join(texts)

    round_index = round_total = None
    for text in texts:
        match = re.search(r"回合\D{0,3}(\d{1,2})\s*[/／]\s*(\d{1,2})", text)
        if match:
            first, total = int(match.group(1)), int(match.group(2))
            if 1 <= first <= total <= 30:
                round_index, round_total = first, total
                break
    if round_index is None:
        match = re.search(r"回合\D{0,3}(\d{1,2})\s*[/／]\s*(\d{1,2})", joined)
        if match:
            first, total = int(match.group(1)), int(match.group(2))
            if 1 <= first <= total <= 30:
                round_index, round_total = first, total
    if round_index is None:
        for view in views:
            if "回合" not in compact_text(view.text):
                continue
            for other in views:
                match = re.fullmatch(r"(\d{1,2})[/／](\d{1,2})", compact_text(other.text))
                if match and abs(other.cy - view.cy) <= tol and 0 < other.cx - view.cx <= 0.2 * width:
                    first, total = int(match.group(1)), int(match.group(2))
                    if 1 <= first <= total <= 30:
                        round_index, round_total = first, total
                        break
            if round_index is not None:
                break

    def label_value(label):
        for text in texts:
            match = re.search(label + r"[^0-9]{0,4}(\d{1,7})", text)
            if match:
                return int(match.group(1))
        return _right_number(views, label, width, tol)

    opp = label_value("对方")
    me = label_value("我方")

    def count_value(long_labels, short_label):
        for text in texts:
            for long_label in long_labels:
                match = re.search(long_label + r"[^0-9]{0,4}(\d{1,2})", text)
                if match and 0 <= int(match.group(1)) <= 7:
                    return int(match.group(1))
        for text in texts:
            match = re.search(short_label + r"[^0-9]{0,3}(\d{1,2})", text)
            if match and 0 <= int(match.group(1)) <= 7:
                return int(match.group(1))
        for label in (*long_labels, short_label):
            value = _right_number(views, label, width, tol)
            if value is not None and 0 <= value <= 7:
                return value
        return None

    plays = count_value(("剩余出牌次数", "出牌次数"), "出牌")
    discards = count_value(("剩余弃牌次数", "弃牌次数"), "弃牌")
    has_rank = any("点数" in text for text in texts)
    has_suit = any("花色" in text for text in texts)
    if has_rank and not has_suit:
        sort_mode = "rank"
    elif has_suit and not has_rank:
        sort_mode = "suit"
    else:
        sort_mode = ""
    hand_counter = None
    for view, text in zip(views, texts):
        if view.cy < 0.82 * height or abs(view.cx - width / 2.0) > 0.16 * width:
            continue
        match = re.fullmatch(r"(\d{1,2})[/／](\d{1,2})", text)
        if match:
            count, total = int(match.group(1)), int(match.group(2))
            if 5 <= count <= total <= 12:
                hand_counter = (count, total)
                break
    round_text = f"{round_index}/{round_total}" if round_index is not None else ""
    return BoardStatus(round_index=round_index, round_total=round_total, round_text=round_text,
                       me=me, opp=opp, plays=plays, discards=discards,
                       sort_mode=sort_mode, hand_counter=hand_counter)


SHOP_GRID = ((857, 476), (1397, 476), (857, 698), (1397, 698))


def parse_shop_offers(boxes, frame_size=None):
    """按 1920x1080 参考网格解析 4 个商品位（标题/说明/价格）：读不到标题或价格则留空。"""
    views = text_views(boxes)
    if not views:
        return ()
    width, height = _frame_dims(frame_size)
    sx, sy = width / 1920.0, height / 1080.0
    scaled = [TextView(v.text, v.cx / sx, v.cy / sy) for v in views]
    offers = []
    for grid_x, grid_y in SHOP_GRID:
        titles = []
        for view in scaled:
            if abs(view.cx - (grid_x - 211)) <= 55 and abs(view.cy - (grid_y - 167)) <= 12:
                name = re.sub(r"[^\u4e00-\u9fff]", "", compact_text(view.text))
                if name:
                    titles.append(name)
        if len(titles) != 1:
            continue
        name = titles[0]
        desc = "".join(compact_text(view.text) for view in scaled
                       if grid_x - 294 < view.cx < grid_x + 80
                       and grid_y - 150 < view.cy < grid_y - 42)
        prices = set()
        for view in scaled:
            if abs(view.cy - grid_y) > 12:
                continue
            label = compact_text(view.text)
            merged = label.endswith("购买")
            target_x = grid_x if merged else grid_x - 22
            if abs(view.cx - target_x) > (20 if merged else 14):
                continue
            pattern = r"值?([1-9]|1[0-8])[|丨]?购买" if merged else r"值?([1-9]|1[0-8])"
            match = re.fullmatch(pattern, label)
            if match:
                prices.add(int(match.group(1)))
        cost = next(iter(prices)) if len(prices) == 1 else None
        offers.append(ShopOffer(name=name, cost=cost, x=grid_x, y=grid_y, desc=desc))
    return tuple(offers)


@dataclass(frozen=True)
class ShopView:
    """桌边服务页读数：余额/知情者与印章计数/商品候选。"""

    money: int | None = None
    knower_count: int | None = None
    knower_max: int | None = None
    seal_count: int | None = None
    seal_max: int | None = None
    offers: tuple[ShopOffer, ...] = ()

    @property
    def count_known(self):
        return self.knower_count is not None and self.knower_max is not None


def _parse_clue_count(views, texts, width, tol):
    for text in texts:
        match = re.search(r"秘密线索\D{0,3}(\d{1,3})", text)
        if match:
            return int(match.group(1))
    joined = "".join(texts)
    match = re.search(r"秘密线索\D{0,3}(\d{1,3})", joined)
    if match:
        return int(match.group(1))
    values = set()
    for view in views:
        if "秘密线索" not in compact_text(view.text):
            continue
        for other in views:
            text = compact_text(other.text)
            if re.fullmatch(r"\d{1,3}", text) and abs(other.cy - view.cy) <= tol \
                    and 0 < other.cx - view.cx <= 0.15 * width:
                values.add(int(text))
    if len(values) == 1:
        return values.pop()
    return None


def parse_shop_view(boxes, frame_size=None):
    """解析桌边服务页；不是桌边服务页返回 None。计数/余额/价格读不到保持 None。"""
    views = text_views(boxes)
    if not views:
        return None
    width, height = _frame_dims(frame_size)
    tol = max(12.0, 0.025 * height)
    texts = [compact_text(v.text) for v in views]
    joined = "".join(texts)
    if "桌边服务" not in joined:
        return None
    if not any(word in joined for word in ("下一回合", "购买", "更换", "知情者", "火漆印章")):
        return None

    def count_pair(label):
        pattern = re.compile(label + r"(\d{1,2})[/／](\d{1,2})")
        for text in texts:
            match = pattern.search(text)
            if match:
                return int(match.group(1)), int(match.group(2))
        match = pattern.search(joined)
        if match:
            return int(match.group(1)), int(match.group(2))
        for view in views:
            if label not in compact_text(view.text):
                continue
            for other in views:
                match = re.fullmatch(r"(\d{1,2})[/／](\d{1,2})", compact_text(other.text))
                if match and abs(other.cy - view.cy) <= tol and 0 < other.cx - view.cx <= 0.18 * width:
                    return int(match.group(1)), int(match.group(2))
        return None, None

    knower_count, knower_max = count_pair("知情者")
    seal_count, seal_max = count_pair("火漆印章")
    money = _parse_clue_count(views, texts, width, tol)
    return ShopView(money=money, knower_count=knower_count, knower_max=knower_max,
                    seal_count=seal_count, seal_max=seal_max,
                    offers=parse_shop_offers(boxes, frame_size))


# ======================= 牌桌识别几何（1920x1080 参考；未实机验证） =======================

FRAME_SIZE = (1920, 1080)  # (宽, 高)，与 MIT 参考实现一致；其它尺寸不猜
CARD_WIDTH = 110
GLYPH_SIZE = (40, 36)      # (高, 宽)，与 templates/*.png 一致
CARD_BAND_TOP = 650
CARD_BAND_X = (300, 1700)
CARD_RAISED_OFFSET = 15
RANK_CONF_THRESHOLD = 0.8
SUIT_CONF_THRESHOLD = 0.6
VINE_TEMPLATES_DIR = Path(__file__).resolve().parent / "vine" / "templates"


def load_rank_templates(directory=None):
    """加载点数模板（templates/*.png，文件名前缀=点数）；缺任一 13 个点数抛 ValueError。"""
    directory = Path(directory) if directory else VINE_TEMPLATES_DIR
    if not directory.is_dir():
        raise ValueError("点数模板目录不存在")
    out = {}
    for path in sorted(directory.glob("*.png")):
        prefix = path.stem.split("_")[0].upper()
        if prefix not in RANKS:
            continue
        data = np.fromfile(str(path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE) if data.size else None
        if image is None or image.shape != GLYPH_SIZE or int(image.min()) == int(image.max()):
            continue
        out.setdefault(prefix, []).append(image)
    missing = [rank for rank in RANKS if rank not in out]
    if missing:
        raise ValueError("点数模板缺失: " + " ".join(missing))
    return out


def rank_from_scores(scores):
    """把各点数模板的最高匹配分转成 (点数, 置信度)：领先足够大时置信度抬到 ≥0.85。"""
    ranked = sorted(((float(value), rank) for rank, value in (scores or {}).items()
                     if rank in RANKS), reverse=True)
    if not ranked:
        return "?", 0.0
    best_score, best_rank = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    score = round(best_score, 2)
    if score >= 0.65 and score - second >= 0.15:
        score = max(score, 0.85)
    return best_rank, score


def is_confident_card(rank_conf, suit_conf):
    return rank_conf >= RANK_CONF_THRESHOLD and suit_conf >= SUIT_CONF_THRESHOLD


def _check_frame(frame):
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return False
    height, width = frame.shape[:2]
    return (width, height) == FRAME_SIZE


def hand_band(frame):
    """手牌区带（y>=650 的三通道最小值）；尺寸不是 1920x1080 返回 None。"""
    if not _check_frame(frame):
        return None
    rgb = frame[CARD_BAND_TOP:]
    return np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def bright_hand_span(frame):
    """亮牌列起止 x（含）；找不到返回 None。"""
    band = hand_band(frame)
    if band is None:
        return None
    region = band[:350, CARD_BAND_X[0]:CARD_BAND_X[1]] > 215
    counts = region.sum(0)
    xs = np.where(counts > 60)[0]
    if len(xs) == 0:
        return None
    return int(xs.min() + CARD_BAND_X[0]), int(xs.max() + CARD_BAND_X[0])


def card_top(band, left):
    """在卡牌上沿找白边起始行（绝对 y）；找不到退回 808（参考实现默认落点）。"""
    if band is None or left < 0 or left + 100 > band.shape[1]:
        return 808
    cols = (band[:350, left + 52:left + 83] > 215).mean(1) > 0.8
    run = 0
    for y, value in enumerate(cols):
        run = run + 1 if value else 0
        if run >= 4:
            y0 = y - 3
            if 0 <= y0 and y0 + 150 <= band.shape[0]:
                if (band[y0:y0 + 150, left + 8:left + 100] > 200).mean() > 0.5:
                    return CARD_BAND_TOP + y0
            run = 0
    return 808


def detect_hand_layout(frame, count=None):
    """检测手牌布局：[{index,left,top,raised}]；count 指定张数（8/9/10）时按该张数铺开。

    仅支持 1920x1080 参考帧（MIT 几何移植，未实机验证）；亮区/上沿异常返回 None。
    """
    if not _check_frame(frame):
        return None
    band = hand_band(frame)
    span = bright_hand_span(frame)
    if span is None:
        return None
    x0, x1 = span
    span_width = x1 - x0 + 1
    if count is None:
        detected = int(round(span_width / CARD_WIDTH))
        if span_width - detected * CARD_WIDTH > 10:
            detected += 1
        count = detected
    try:
        count = int(count)
    except (TypeError, ValueError):
        return None
    if not 1 <= count <= 12:
        return None
    if count == 1:
        lefts = [x0]
    elif abs(span_width - count * CARD_WIDTH) <= 10:
        lefts = [int(round(x0 + i * CARD_WIDTH)) for i in range(count)]
    else:
        pitch = (span_width - CARD_WIDTH) / (count - 1)
        lefts = [int(round(x0 + i * pitch)) for i in range(count)]
    tops = []
    for left in lefts:
        top = card_top(band, left)
        if top < CARD_BAND_TOP or top > 1050:
            return None
        tops.append(top)
    base = max(tops) if tops else 0
    return [{"index": i, "left": left, "top": top,
             "raised": bool(base - top > CARD_RAISED_OFFSET)}
            for i, (left, top) in enumerate(zip(lefts, tops))]


def glyph_patch(frame, left, top):
    """裁出牌面左上角点数区域并二值化（<110 → 255），返回 40x36 uint8；越界返回 None。"""
    if not _check_frame(frame):
        return None
    y0, x0 = top + 6, left + 6
    region = frame[y0:y0 + GLYPH_SIZE[0], x0:x0 + GLYPH_SIZE[1]]
    if region.shape[:2] != GLYPH_SIZE:
        return None
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    return (gray < 110).astype(np.uint8) * 255


def suit_votes(frame, left, top):
    """按花色区域 HSV 投票读花色（R/M/F/S），返回 (花色, 占比)；读不到返回 ("?", 0.0)。"""
    if not _check_frame(frame):
        return "?", 0.0
    region = frame[top + 50:top + 135, left + 12:left + 98]
    if region.size == 0:
        return "?", 0.0
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 1] > 90) & (hsv[..., 2] > 60)
    total = int(mask.sum())
    if total < 40:
        return "?", 0.0
    hues = hsv[..., 0][mask].astype(int)
    votes = {
        "R": int(((hues < 8) | (hues > 165)).sum()),
        "M": int(((hues >= 12) & (hues <= 32)).sum()),
        "F": int(((hues >= 40) & (hues <= 90)).sum()),
        "S": int(((hues >= 95) & (hues <= 130)).sum()),
    }
    best = max(votes, key=votes.get)
    return best, round(votes[best] / max(1, total), 2)


@dataclass(frozen=True)
class SellDialogInfo:
    """出售知情者详情弹窗核对结果（sellable 仅在明确看到非宿命且有唯一出售按钮时为 True）。"""

    name: str
    name_matched: bool
    sellable: bool | None
    price: int | None
    sell_button_text: str = ""
    cancel_button_text: str = ""
    reason: str = ""


_SELL_BUTTON_PATTERN = re.compile(r"^(?:确认)?(?:出售|卖出)(?:\D{0,2}(\d{1,2}))?$")
_SELL_PRICE_PATTERN = re.compile(
    r"(?:售价|出售|卖出)\D{0,2}(\d{1,2})(?:秘密线索|线索)?"
    r"|\+(\d{1,2})\s*(?:秘密线索|线索)"
)
_MULT_BUTTON_PATTERN = re.compile(r"^(?:[xX×]([1-3])|([1-3])[xX倍])$")
_REWARD_COST_PATTERN = re.compile(r"(?:消耗|行程消耗)\D{0,3}(\d{1,2})(?!\s*[/／])")


def parse_sell_dialog(boxes, expected_name):
    """核对知情者详情/出售弹窗：卡名匹配 + 宿命/禁卖检测 + 唯一出售按钮 + 可选价格。"""
    target = compact_text(expected_name)
    if not target:
        return SellDialogInfo("", False, False, None, reason="目标知情者名称为空")
    views = text_views(boxes)
    if not views:
        return SellDialogInfo(target, False, None, None, reason="弹窗无 OCR 文本")
    texts = [compact_text(v.text) for v in views if compact_text(v.text)]
    joined = "".join(texts)
    name_matched = target in joined
    sell_buttons = []
    cancel_buttons = []
    prices = set()
    desc_parts = []
    for text in texts:
        m_sell = _SELL_BUTTON_PATTERN.fullmatch(text)
        if m_sell:
            sell_buttons.append(text)
            if m_sell.group(1):
                val = int(m_sell.group(1))
                if 1 <= val <= 18:
                    prices.add(val)
            continue
        if text == "取消":
            cancel_buttons.append(text)
            continue
        desc_parts.append(text)
        for m_price in _SELL_PRICE_PATTERN.finditer(text):
            val = int(m_price.group(1) or m_price.group(2))
            if 1 <= val <= 18:
                prices.add(val)
    desc = "".join(desc_parts)
    status = market.sale_status({"desc": desc, "sellable": True})
    sell_btn = sell_buttons[0] if len(sell_buttons) == 1 else ""
    cancel_btn = cancel_buttons[0] if len(cancel_buttons) == 1 else ""
    price = next(iter(prices)) if len(prices) == 1 else None
    if not name_matched:
        return SellDialogInfo(target, False, False, price, sell_btn, cancel_btn,
                              reason=f"弹窗未识别到目标知情者「{target}」")
    if status is False:
        return SellDialogInfo(target, True, False, price, sell_btn, cancel_btn,
                              reason=f"「{target}」标记宿命/无法出售，禁止卖出")
    if len(sell_buttons) != 1:
        return SellDialogInfo(target, True, None, price, sell_btn, cancel_btn,
                              reason=f"出售按钮数量异常（{len(sell_buttons)}），不盲点")
    return SellDialogInfo(target, True, True, price, sell_btn, cancel_btn,
                          reason=f"已核对可出售「{target}」（价格={price if price is not None else '未知'}）")


def parse_reward_multipliers(boxes, frame_size=None):
    """解析结算页可选领奖倍数按钮（仅认独立 x1/x2/x3、×1/×2/×3、1倍/2倍/3倍）。

    返回 {倍数整数: 原始框}（同一倍数出现多个歧义框时剔除，绝不猜）。
    """
    _width, _height = _frame_dims(frame_size)
    found = {}
    ambiguous = set()
    for item in boxes or []:
        if isinstance(item, dict):
            raw = item.get("t", item.get("text", item.get("name", "")))
        else:
            raw = getattr(item, "name", item)
        text = compact_text(raw)
        if not text or any(bad in text for bad in ("消耗", "精力", "回合", "通关")):
            continue
        match = _MULT_BUTTON_PATTERN.fullmatch(text)
        if not match:
            continue
        mult = int(match.group(1) or match.group(2))
        if mult in ambiguous:
            continue
        if mult in found:
            del found[mult]
            ambiguous.add(mult)
        else:
            found[mult] = item
    return found


def parse_reward_cost(texts):
    """解析结算页显示的行程消耗（如 消耗 10 / 消耗：15）；冲突或未见返回 None。"""
    found = set()
    for raw in texts or []:
        text = compact_text(raw)
        for match in _REWARD_COST_PATTERN.finditer(text):
            val = int(match.group(1))
            if 1 <= val <= 99:
                found.add(val)
    if len(found) == 1:
        return found.pop()
    return None


__all__ = [
    "SUITS", "SUIT_NAMES", "RANKS", "BASE", "STAMINA_PER_REWARD", "STRATEGIES",
    "E_S_SELL_ROUND_TOTAL", "E_S_MIN_SELL_GAIN", "E_S_MIN_TARGET_WEIGHT", "E_S_MAX_SELLS_PER_RUN",
    "ROLE_ORDER", "REWARD_MULTIPLIER_MODES", "UNKNOWN_KNOWER_PLACEHOLDER",
    "RoleProfile", "ROLE_PROFILES", "GENERIC_ROLE", "role_profile", "merge_shop_weights",
    "next_role_id", "is_14_round_stage", "knower_growth_bonus", "effective_knower_weight",
    "choose_knower_to_sell",
    "SEAL_ITEMS", "SEAL_SUITS", "MIN_BUY_WEIGHT", "FACE_KNOWERS",
    "HandDecision", "ShopDecision", "ShopOffer", "ShopView", "BoardStatus",
    "ProgressDecision", "RoundDecision", "ResultDecision", "SellDialogInfo", "TextView",
    "validate_selection", "decide_hand", "decide_shop", "should_reroll", "knower_record",
    "decide_progress", "decide_final_round", "decide_result",
    "normalize_multiplier_mode", "resolve_reward_multiplier",
    "parse_sell_dialog", "parse_reward_multipliers", "parse_reward_cost",
    "base_score", "normalize_cards", "default_state", "fresh_match_state",
    "new_run_state", "normalize_state", "load_state_file", "save_state_file",
    "compact_text", "text_views", "parse_progress", "parse_role_number", "parse_stamina",
    "classify_page", "parse_board_status", "parse_shop_offers", "parse_shop_view",
    "FRAME_SIZE", "CARD_WIDTH", "GLYPH_SIZE", "CARD_BAND_TOP", "CARD_BAND_X",
    "load_rank_templates", "rank_from_scores", "is_confident_card",
    "detect_hand_layout", "glyph_patch", "suit_votes", "hand_band", "bright_hand_span",
]


