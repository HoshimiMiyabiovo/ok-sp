"""红藤秘弈最佳出牌评估（移植自 Gloaming02/silverpalace-auto 的 advise.py，MIT 许可）。

在 score.py 基础上加入知情者/牌型等级加成，并支持 68 位情报商声明式词条扩展：
  - levels: {牌型: [传闻, 可信度]} 覆盖基础值；
  - hand_levels: {牌型: 等级}（供 公信之冠 / 高等教育 使用）；
  - knowers: 知情者列表（字典含 id/name，可带 blue/red/mult/joy 附加项）；
  - 宽容：允许 4 张牌组成 同族 / 连环 / 族中秘闻；
  - 群像：全部计分牌视为人物传闻（J/Q/K），联动 上流阶层 / 首秀 / 安可；
  - 补齐 众者之冠 / 三位之冠 / 奇巧之冠 / 公信之冠 / 高等教育。
与原实现的差异：去掉 load_state() 对 state.json 的文件读写，只保留纯函数 default_state()。
"""

import copy
from collections import Counter
from itertools import combinations

from .score import BASE, RANKS, classify, parse

DEFAULT_STATE = dict(levels={}, knowers=[], seals=[], last_discards=3, max_disc=3,
                     max_plays=3, slots=6, targets={})


def default_state():
    """返回一份默认对局状态的深拷贝（不读写任何文件）。"""
    return copy.deepcopy(DEFAULT_STATE)


def val(c):
    """单张牌点数：A=11，其余 T/J/Q/K=10, 2..9 按面值。"""
    return 11 if c[0] == "A" else min(10, RANKS.index(c[0]) + 2)


suit_bonus = {"金月之冠": "M", "霜雪之冠": "S", "血蔷之冠": "R", "长风之冠": "F"}


def _mapped_cards(cards, alliance):
    if alliance:
        return [c[0] + {"R": "M", "F": "S"}.get(c[1], c[1]) for c in cards]
    return list(cards)


def _classify_with_rules(cards, names, alliance):
    mapped = _mapped_cards(cards, alliance)
    name = classify(mapped)
    tolerant = "宽容" in names
    jump = "跳跃" in names
    if tolerant and len(mapped) == 4:
        values = sorted(RANKS.index(c[0]) for c in mapped)
        flush4 = len({c[1] for c in mapped}) == 1
        straight4 = len(set(values)) == 4 and (
            values[-1] - values[0] == 3
            or (jump and all(1 <= b - a <= 2 for a, b in zip(values, values[1:])))
        )
        if flush4 and straight4:
            return "族中秘闻"
        if flush4:
            return "同族"
        if straight4:
            return "连环"
    if jump and name in ("三方", "双发", "成对", "散证", "同族") and len(cards) == 5:
        v = sorted(RANKS.index(c[0]) for c in cards)
        if len(set(v)) == 5 and all(1 <= b - a <= 2 for a, b in zip(v, v[1:])):
            return "族中秘闻" if name == "同族" else "连环"
    return name


def evaluate(cards, st, joy=(), discards=4):
    """评估一组出牌在给定状态下的 牌型/计分牌/传闻/可信度/分数。"""
    offline = st.get("enhanced") or st.get("offline_eval", False)
    ks = [k["id"] for k in st["knowers"]]
    names = [k.get("name") for k in st["knowers"]]
    name = _classify_with_rules(cards, names, "alliance" in ks)
    blue, red = st["levels"].get(name, BASE[name])
    cnt = Counter(c[0] for c in cards)
    if "radiate" in ks:  # 辐射: every played card scores
        used = list(cards)
    elif name == "散证":
        used = [max(cards, key=lambda c: RANKS.index(c[0]))]
    elif name in ("四家族", "三方", "双发", "成对"):
        used = [c for c in cards if cnt[c[0]] > 1]
    else:
        used = list(cards)
    pair = name in ("成对", "双发", "三方", "三二互证", "四家族")
    trips = name in ("三方", "三二互证", "四家族")
    flush = name in ("同族", "族中秘闻")
    straight = name in ("连环", "族中秘闻")
    all_face = "群像" in names
    hand_levels = st.get("hand_levels") if isinstance(st.get("hand_levels"), dict) else {}
    for c in used:
        face = all_face or (c[0] in "JQK")
        even = c[0] in "T8642"
        odd = c[0] in "A9753"
        triggers = (1 + int("奇数至上" in names and odd)
                    + int("偶数至上" in names and even)
                    + int("安可" in names and face))
        for _ in range(triggers):
            blue += val(c)
            # 逐牌修正按槽位顺序结算：先乘后加，避免前一张的倍率把后面的固定加成也放大。
            for effect in names:
                if effect == "储君之冠":
                    blue += 3
                    red += 2
                elif effect == "偶合之冠" and even:
                    red += 4
                elif effect == "奇巧之冠" and odd:
                    blue += 31
                elif effect == "首秀" and face:
                    red += 6
                elif effect == "上流阶层" and face:
                    blue += 30
                elif effect == "加冕" and c[0] in "KQ":
                    red *= 2
                elif effect in suit_bonus and suit_bonus[effect] == c[1]:
                    red += 3
            if c in joy:
                red *= 1.5
    total_levels = sum(max(0, int(v)) for v in hand_levels.values() if isinstance(v, (int, float)))
    cur_level = max(0, int(hand_levels.get(name, 0) or 0))
    for k in st["knowers"]:
        n = k.get("name", "")
        if n == "穷途之冠" and discards >= 2:
            red += 15
        if n == "节俭":
            blue += 25 * discards
        if n == "同谋":
            red += 3 * len(names)
        if n == "双子之冠" and pair:
            red += 8
        if n == "双射之冠" and pair:
            red += 8
        # 同盟同族也可能含对子，孪生之冠只加一次。
        if n == "孪生之冠" and (
            pair or ((offline or st.get("moon_feather")) and flush and len(cnt) < len(used))
        ):
            blue += 50
        if n == "默契之冠" and name in ("双发", "三二互证"):
            blue += 60
        if n == "二进之冠" and len(used) == 2:
            red += 15
        if n == "三位之冠" and trips:
            blue += 80
        if n == "众者之冠" and trips:
            red += 12
        if offline and n == "同乐之冠" and flush:
            red += 10
        if offline and n == "镜中之冠" and name in ("双发", "三二互证"):
            red += 10
        if n == "血亲之冠" and flush:
            blue += 60
        if n == "亲与爱" and flush:
            red *= 2
        if n == "顺与从" and straight:
            red *= 3
        if n == "流淌之冠" and straight:
            red += 12
        if n == "承继之冠" and straight:
            blue += 60
        if n == "最后一战" and st.get("last_play"):
            red *= 3
        if n == "饱和集" and len(used) == 5:
            red += 4
        if n == "弃子之冠":
            blue += 20 * (len(cards) - len(used))
        if n == "互斥集" and len(used) >= 2 and len(cnt) == len(cards):
            blue += 60
        if n == "公信之冠" and total_levels > 0:
            red += 2 * total_levels
        if n == "高等教育" and cur_level > 0:
            blue += 15 * cur_level
        blue += k.get("blue", 0)
        red += k.get("red", 0)
        red *= k.get("mult", 1)
        red *= k.get("joy", 1)
    return dict(牌型=name, 计分牌=used, 传闻=blue,
                可信度=round(red, 2),
                分数=int(blue * red) if offline else round(blue * red))


def solve(hand, st=None, joy=(), discards=4):
    """穷举 1-5 张子组合，返回全部候选（按分数降序、张数升序）。"""
    st = st or default_state()
    cards = parse(hand) if isinstance(hand, str) else list(hand)
    out = []
    for n in range(1, min(5, len(cards)) + 1):
        for ix in combinations(range(len(cards)), n):
            play = [cards[i] for i in ix]
            out.append(dict(位置=[i + 1 for i in ix], 出牌=play,
                            **evaluate(play, st, joy, discards)))
    return sorted(out, key=lambda r: (-r["分数"], len(r["位置"])))
