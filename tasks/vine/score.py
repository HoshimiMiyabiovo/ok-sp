"""红藤秘弈基础计分（移植自 Gloaming02/silverpalace-auto 的 score.py，MIT 许可）。

纯逻辑：把 "AM KR 10M" 手牌文本解析成两张一组的牌面，按牌型给出基础传闻/可信度与分数。
来源与许可见同目录 LICENSE-Gloaming02.txt / THIRD_PARTY.md；不抓帧、不读写文件、不发输入。
"""

from collections import Counter
from itertools import combinations, permutations

# 牌型基础 (传闻, 可信度)：族中秘闻/四家族/三二互证/同族/连环/三方/双发/成对/散证
BASE = dict(zip(
    "族中秘闻 四家族 三二互证 同族 连环 三方 双发 成对 散证".split(),
    [(100, 10), (80, 8), (60, 6), (50, 6), (40, 4), (40, 3), (40, 2), (30, 2), (10, 1)],
))
RANKS = "23456789TJQKA"


def parse(hand):
    """解析手牌文本，例 "AM AR KM KR 10M 9R 8M 7R" → ["AM","AR","KM","KR","TM","9R","8M","7R"]。

    M=月牙，R=玫瑰(蔷薇)，S=雪(雪花)，F=绿(羽毛)；非法牌面抛 ValueError。
    """
    cards = hand.upper().replace("10", "T").split()
    if not 1 <= len(cards) <= 12 or any(
            len(c) != 2 or c[0] not in RANKS or c[1] not in "MRSF" for c in cards):
        raise ValueError("例 AM AR KM KR 10M 9R 8M 7R，M月 R玫瑰 S雪 F绿")
    return cards


def classify(cards):
    """按当前手的牌面判定牌型名。"""
    counts = Counter(c[0] for c in cards)
    values = [RANKS.index(c[0]) for c in cards]
    flush = len(cards) == 5 and len({c[1] for c in cards}) == 1
    straight = len(cards) == 5 and len(counts) == 5 and max(values) - min(values) == 4
    kind = sorted(counts.values(), reverse=True)
    if straight and flush:
        return "族中秘闻"
    if kind[0] == 4:
        return "四家族"
    if kind == [3, 2]:
        return "三二互证"
    if flush:
        return "同族"
    if straight:
        return "连环"
    if kind[0] == 3:
        return "三方"
    if kind[:2] == [2, 2]:
        return "双发"
    if kind[0] == 2:
        return "成对"
    if kind[0] == 5:
        raise ValueError("五张相同点数未验证")
    return "散证"


def evaluate(cards, crowns=(), base=None):
    """基础计分（不含知情者）：返回 牌型/计分牌/传闻/可信度/分数。"""
    name = classify(cards)
    blue, red = (base or {}).get(name, BASE[name])
    ranks = Counter(c[0] for c in cards)
    if name == "散证":
        used = [max(cards, key=lambda c: RANKS.index(c[0]))]
    elif name in ("四家族", "三方", "双发", "成对"):
        used = [c for c in cards if ranks[c[0]] > 1]
    else:
        used = cards
    blue += sum(min(10, RANKS.index(c[0]) + 2) if c[0] != "A" else 11 for c in used)
    if "moon" in crowns:
        red += 3 * sum(c[1] == "M" for c in used)
    for crown in crowns:
        if crown == "moon":
            red += 10
        elif crown == "pair":
            if name == "双发":
                blue += 60
            red *= 1.5
        else:
            raise ValueError(crown)
    return dict(牌型=name, 计分牌=list(used), 传闻=blue, 可信度=red, 分数=blue * red)


def solve(hand, crowns=(), base=None, reorder=True):
    """穷举 1-5 张的子组合（可重排王冠顺序），按分数降序返回。"""
    cards = parse(hand) if isinstance(hand, str) else list(hand)
    options = list(permutations(crowns)) if reorder else [crowns]
    out = []
    for size in range(1, min(5, len(cards)) + 1):
        for ix in combinations(range(len(cards)), size):
            play = [cards[i] for i in ix]
            for order in options:
                result = evaluate(play, order, base)
                out.append(dict(位置=[i + 1 for i in ix], 出牌=play,
                                从上到下=list(order), **result))
    return sorted(out, key=lambda r: (-r["分数"], len(r["位置"])))
