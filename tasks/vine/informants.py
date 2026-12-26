"""红藤秘弈 68 位情报商（知情者）声明式词条库（纯逻辑，零 I/O）。

收录全部 68 位知情者的名称、常见 OCR/英文别名、基础价格、流派标签、触发时机、
基础权重与声明式规则字段，供 ``advise.py`` / ``vine_rules.py`` / ``es_solver.py`` 共用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass(frozen=True)
class InformantTrait:
    """单个情报商的声明式词条。"""

    name: str
    category: str  # flat_blue | flat_red | mult | per_card | hand_rule | economy | growth | utility
    trigger: str   # always | on_score | on_card | on_discard | on_round_end | passive
    desc: str
    base_weight: int = 5
    price: int = 5
    arch: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    rules: dict = field(default_factory=dict)


def _t(name, cat, trig, desc, weight=5, price=5, arch=(), aliases=(), **rules):
    return InformantTrait(
        name=name,
        category=cat,
        trigger=trig,
        desc=desc,
        base_weight=int(weight),
        price=int(price),
        arch=tuple(arch),
        aliases=tuple(aliases),
        rules=dict(rules),
    )


# 完整 68 位情报商声明式词条
INFORMANT_LIST: tuple[InformantTrait, ...] = (
    # ---- 成对/双发/三方体系 ----
    _t("双射之冠", "growth", "on_score", "打出包含成对类型时永久 +8 可信度", 16, 5, ("两对",), ("Twin Crown",), grow_field="red", grow_step=8, hand_group="pair"),
    _t("双子之冠", "flat_red", "on_score", "打出包含成对类型 +8 可信度", 8, 3, ("两对",), ("Pair Crown",), bonus_red=8, hand_group="pair"),
    _t("孪生之冠", "flat_blue", "on_score", "打出包含成对类型 +50 传闻", 11, 3, ("两对",), bonus_blue=50, hand_group="pair"),
    _t("默契之冠", "flat_blue", "on_score", "打出包含双发/三二互证类型 +60 传闻", 8, 9, ("两对",), bonus_blue=60, hands=("双发", "三二互证")),
    _t("镜中之冠", "flat_red", "on_score", "打出包含双发/三二互证类型 +10 可信度", 6, 5, ("两对",), bonus_red=10, hands=("双发", "三二互证")),
    _t("二进之冠", "flat_red", "on_score", "只有 2 张传闻参与计分时 +15 可信度", 13, 4, ("两对",), bonus_red=15, scored_len=2),
    _t("偏爱之冠", "growth", "on_score", "每打出 4 次双发提升 1 次双发等级", 5, 7, ("两对",), every_n=4, hand_upgrade="双发"),
    _t("三位之冠", "flat_blue", "on_score", "打出包含三方类型 +80 传闻", 6, 4, ("三条",), bonus_blue=80, hand_group="trips"),
    _t("众者之冠", "flat_red", "on_score", "打出包含三方类型 +12 可信度", 6, 4, ("三条",), bonus_red=12, hand_group="trips"),
    # ---- 同族 / 花色体系 ----
    _t("同盟", "hand_rule", "passive", "月牙与蔷薇同花色，雪花与羽毛同花色", 12, 7, ("同族",), merge_suits=True),
    _t("同乐之冠", "flat_red", "on_score", "打出包含同族类型 +10 可信度", 8, 4, ("同族",), ("Family Crown",), bonus_red=10, hand_group="flush"),
    _t("血亲之冠", "flat_blue", "on_score", "打出包含同族类型 +60 传闻", 7, 4, ("同族",), bonus_blue=60, hand_group="flush"),
    _t("亲与爱", "mult", "on_score", "打出包含同族类型 x2 可信度", 9, 8, ("同族",), mult_red=2.0, hand_group="flush"),
    _t("金月之冠", "per_card", "on_card", "月牙花色传闻计分时 +3 可信度", 7, 5, ("同族",), suit="M", per_card_red=3),
    _t("霜雪之冠", "per_card", "on_card", "雪花花色传闻计分时 +3 可信度", 7, 5, ("同族",), ("Frost Crown",), suit="S", per_card_red=3),
    _t("血蔷之冠", "per_card", "on_card", "蔷薇花色传闻计分时 +3 可信度", 7, 5, ("同族",), ("Bloodrose Crown",), suit="R", per_card_red=3),
    _t("长风之冠", "per_card", "on_card", "羽毛花色传闻计分时 +3 可信度", 7, 5, ("同族",), suit="F", per_card_red=3),
    # ---- 连环 / 宽容 / 跳跃体系 ----
    _t("跳跃", "hand_rule", "passive", "连环类型可以相隔一个点数组成", 7, 7, ("连环",), gap_straight=True),
    _t("宽容", "hand_rule", "passive", "同族类型和连环类型可以由 4 张传闻组成", 9, 7, ("同族", "连环"), four_card_flush_straight=True),
    _t("顺与从", "mult", "on_score", "打出包含连环类型 x3 可信度", 8, 8, ("连环",), mult_red=3.0, hand_group="straight"),
    _t("流淌之冠", "flat_red", "on_score", "打出包含连环类型 +12 可信度", 7, 4, ("连环",), ("Flow Crown",), bonus_red=12, hand_group="straight"),
    _t("承继之冠", "flat_blue", "on_score", "打出包含连环类型 +60 传闻", 7, 4, ("连环",), ("Consecutive Crown",), bonus_blue=60, hand_group="straight"),
    _t("节律之冠", "growth", "on_score", "打出包含连环类型永久 +15 传闻", 6, 5, ("连环",), grow_field="blue", grow_step=15, hand_group="straight"),
    _t("笼络", "growth", "on_score", "打出连环且含 3 张同花色时永久 +50 传闻", 5, 5, ("连环",), grow_field="blue", grow_step=50),
    # ---- 人物 / 奇偶 / 点数体系 ----
    _t("群像", "hand_rule", "passive", "所有传闻均视为人物传闻", 9, 7, (), all_face=True),
    _t("加冕", "per_card", "on_card", "计分时 K 与 Q 给予 x2 可信度", 13, 8, (), ranks=("K", "Q"), per_card_mult=2.0),
    _t("上流阶层", "per_card", "on_card", "计分时人物传闻 +30 传闻", 9, 4, (), face_only=True, per_card_blue=30),
    _t("首秀", "per_card", "on_card", "计分时人物传闻 +6 可信度", 7, 5, (), ("Grand Debut",), face_only=True, per_card_red=6),
    _t("安可", "per_card", "on_card", "计分时人物传闻额外触发 1 次", 7, 6, (), face_only=True, retrigger=1),
    _t("偶数至上", "per_card", "on_card", "计分时偶数传闻（10/8/6/4/2）额外触发 1 次", 6, 6, (), ranks=("T", "8", "6", "4", "2"), retrigger=1),
    _t("奇数至上", "per_card", "on_card", "计分时奇数传闻（A/9/7/5/3）额外触发 1 次", 6, 10, (), ranks=("A", "9", "7", "5", "3"), retrigger=1),
    _t("偶合之冠", "per_card", "on_card", "偶数传闻（10/8/6/4/2）计分时 +4 可信度", 7, 4, (), ranks=("T", "8", "6", "4", "2"), per_card_red=4),
    _t("奇巧之冠", "per_card", "on_card", "奇数传闻（A/9/7/5/3）计分时 +31 传闻", 6, 4, (), ranks=("A", "9", "7", "5", "3"), per_card_blue=31),
    _t("储君之冠", "per_card", "on_card", "计分时每张未强化传闻 +3 传闻 +2 可信度", 8, 5, (), per_card_blue=3, per_card_red=2),
    # ---- 计分规则 / 通用核心 ----
    _t("辐射", "hand_rule", "passive", "每张打出的传闻都会参与计分", 9, 3, (), radiate=True),
    _t("最后一战", "mult", "on_score", "每回合最后一次出牌 x3 可信度", 10, 11, (), mult_red=3.0, last_play_only=True),
    _t("苦修", "growth", "on_round_end", "回合结束时剩余弃牌 >=3 则永久 +0.3 倍率", 13, 10, (), grow_field="mult", grow_step=0.3, min_discards=3),
    _t("节俭", "flat_blue", "on_score", "每有 1 次剩余弃牌 +25 传闻", 14, 5, (), per_discard_blue=25),
    _t("穷途之冠", "flat_red", "on_score", "剩余弃牌 >=2 时 +15 可信度", 12, 5, (), bonus_red=15, min_discards=2),
    _t("同谋", "flat_red", "on_score", "每有 1 名知情者 +3 可信度", 10, 4, (), per_knower_red=3),
    _t("饱和集", "growth", "on_score", "5 张打出的传闻全计分时永久 +4 可信度", 10, 7, ("同族", "连环"), grow_field="red", grow_step=4, scored_len=5),
    _t("弃子之冠", "flat_blue", "on_score", "每有 1 张不计分传闻 +20 传闻", 5, 3, ("两对", "三条"), per_unscored_blue=20),
    _t("互斥集", "flat_blue", "on_score", "计分牌 >=2 且点数各不相同时 +60 传闻", 5, 3, (), ("Diversity Set",), bonus_blue=60),
    _t("孤行之冠", "growth", "on_score", "每打出 1 张未计分传闻永久 +4 可信度", 6, 8, ("两对", "三条"), grow_field="red", grow_step=4),
    _t("稳定结构", "growth", "on_score", "恰好 2 张传闻不参与计分时永久 +10 可信度", 5, 6, (), grow_field="red", grow_step=10),
    _t("公信之冠", "flat_red", "on_score", "当前传闻类型等级总和 x2 加至可信度", 7, 6, (), hand_level_sum_red=2),
    _t("高等教育", "flat_blue", "on_score", "打出的传闻类型每有 1 级 +15 传闻", 6, 5, (), current_level_blue=15),
    _t("幸运之冠", "utility", "on_score", "25% 概率提升打出的传闻类型等级", 4, 5, ()),
    _t("独角之冠", "utility", "on_score", "打出散证时为计分传闻添加随机印记", 5, 8, (), ("Horned Crown",)),
    # ---- 手牌 / 弃牌 / 经济 ----
    _t("特权", "utility", "passive", "手牌上限 +1", 9, 4, (), hand_size_delta=1),
    _t("挑剔", "utility", "passive", "弃牌次数 +1", 7, 7, (), discard_delta=1),
    _t("守财奴", "utility", "passive", "手牌上限 +2，每回合出牌次数 -1", 4, 6, (), ("Miser",), hand_size_delta=2, play_delta=-1),
    _t("交易", "utility", "passive", "手牌上限 -1，弃牌次数 +3", 6, 6, (), ("The Deal",), hand_size_delta=-1, discard_delta=3),
    _t("白银生长", "economy", "on_round_end", "回合结束时获得 4 则秘密线索", 7, 6, (), income=4),
    _t("两面派", "growth", "on_round_end", "1 次出牌即胜利获得 +0.1x 可信度，否则获得 3 秘密线索", 6, 5, (), grow_field="mult", grow_step=0.1, fallback_income=3),
    _t("平民史观", "economy", "on_discard", "单次弃牌含 >=2 张印记传闻获得 5 秘密线索", 4, 7, (), discard_seal_income=5),
    _t("衔尾之冠", "utility", "on_score", "每累计打出 2 张印记传闻剩余弃牌 +1", 4, 4, ()),
    # ---- 印记 / 摧毁 / 牌组缩放成长 ----
    _t("混沌召唤", "utility", "on_round_end", "回合开始增加 1 张混沌印记传闻到牌组", 3, 6, ()),
    _t("混沌之冠", "growth", "always", "牌组每有 1 张混沌印记传闻 +25 传闻", 4, 9, ()),
    _t("强盗", "growth", "always", "每摧毁 1 张传闻永久 +20 传闻", 4, 6, (), ("强盜",)),
    _t("奸细", "growth", "always", "每摧毁 1 张人物传闻永久 +0.3x 可信度", 5, 8, ()),
    _t("刺客", "growth", "always", "当前牌组每比完整牌组少 1 张 +10 可信度", 5, 6, ()),
    _t("背叛者", "growth", "on_discard", "每弃掉 1 张人物传闻永久 +5 传闻", 4, 6, ()),
    _t("火漆收藏家", "growth", "always", "每使用 1 枚火漆印章永久 +0.1x 可信度", 5, 6, ()),
    _t("蛰伏者", "growth", "always", "牌组每有 2 张印记传闻 +0.15x 可信度", 6, 7, ()),
    _t("全成就者", "growth", "always", "初始牌组每种不同印记类型 +0.3x 可信度", 7, 10, ()),
    _t("投机者", "growth", "always", "每成功触发 1 次契机印记 +0.2x 可信度", 5, 6, ()),
    _t("博爱", "growth", "always", "每向牌组添加 1 张传闻永久 +0.2x 可信度", 6, 8, ()),
)

INFORMANTS: dict[str, InformantTrait] = {item.name: item for item in INFORMANT_LIST}
_ALIAS_MAP: dict[str, str] = {}
for _item in INFORMANT_LIST:
    _ALIAS_MAP[_item.name] = _item.name
    for _alias in _item.aliases:
        _ALIAS_MAP[re.sub(r"\s+", "", _alias).lower()] = _item.name


def informant_count() -> int:
    """返回登记的情报商总数（应为 68）。"""
    return len(INFORMANTS)


def all_informants() -> tuple[InformantTrait, ...]:
    """返回全部 68 位情报商词条。"""
    return INFORMANT_LIST


def canonical_name(name: str) -> str:
    """将 OCR 别名/英文名归一化为规范中文名；未命中原样返回。"""
    raw = str(name or "").strip()
    if raw in INFORMANTS:
        return raw
    key = re.sub(r"\s+", "", raw).lower()
    return _ALIAS_MAP.get(key, raw)


def get_informant(name: str) -> InformantTrait | None:
    """按名称或别名查情报商词条；未知返回 None。"""
    return INFORMANTS.get(canonical_name(name))


def informant_weights() -> dict[str, int]:
    """返回全部 68 位情报商的默认商店权重表。"""
    return {item.name: item.base_weight for item in INFORMANT_LIST}
