"""红藤秘弈 E_s 策略求解器（配对 Rollout + 商店换卡估值）。

移植并精简自 **Gloaming02/silverpalace-auto**（MIT License）的 ``rollout.py`` /
``planner.py`` / ``es_play.py`` / ``es_value.py`` 纯逻辑核心；无文件 I/O、无 GUI 依赖。
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from itertools import combinations
import math
import random

from . import advise, market, strategy

ES_MARGIN = 0.02
ES_Z = 2.0
CORE_KEEP_KNOWERS = frozenset({"苦修", "双射之冠", "加冕", "节俭", "最后一战"})


def _card_order(card: str) -> tuple[int, str]:
    return (-advise.RANKS.index(card[0]), card[1])


def _without(hand, picked):
    left = list(hand)
    for card in picked:
        if card in left:
            left.remove(card)
    return left


def _groups(hand, alliance: bool):
    suits = defaultdict(list)
    ranks = defaultdict(list)
    for c in hand:
        ranks[c[0]].append(c)
        key = ("M" if c[1] in "MR" else "S") if alliance else c[1]
        suits[key].append(c)
    return ranks, suits


def _proposals(hand, owned):
    ranks, suits = _groups(hand, "同盟" in owned)
    if hand:
        yield hand[:1]
        yield hand[:5]
    pairs = []
    for group in ranks.values():
        if len(group) >= 2:
            pairs.append(group)
            yield tuple(group[:2])
            if len(group) > 2:
                yield tuple(group)
    for a, b in combinations(pairs, 2):
        yield tuple(a[:2] + b[:2])
        if len(a) >= 3:
            yield tuple(a[:3] + b[:2])
        if len(b) >= 3:
            yield tuple(a[:2] + b[:3])
    for group in suits.values():
        if len(group) >= 5:
            yield tuple(group[:5])
    high = [v[0] for v in ranks.values()]
    for start in range(max(0, len(high) - 4)):
        run = high[start : start + 5]
        if len(run) == 5 and (
            advise.RANKS.index(run[0][0]) - advise.RANKS.index(run[-1][0])
            <= (8 if "跳跃" in owned else 4)
        ):
            yield tuple(run)


def _growth_gain(result) -> tuple[int, int]:
    return (int(result["牌型"] in strategy.PAIR), int(len(result["计分牌"]) == 5))


def _candidates(cards, st, base, choices):
    actions = [base]
    keys = {(base[0], tuple(sorted(base[1])))}

    def add(kind, indices, result):
        key = (kind, tuple(sorted(indices)))
        if indices and key not in keys:
            keys.add(key)
            actions.append((kind, list(indices), result))

    best = choices[0]
    if st["plays"] > 1:
        add("play", best["位置"], best)
        alt = next(
            (x for x in choices if x["计分牌"] != best["计分牌"] and x["分数"] >= 0.75 * best["分数"]),
            None,
        )
        if alt is not None:
            add("play", alt["位置"], alt)
    if st["disc"]:
        def keep(group):
            saved = list(group)
            drop = []
            for i, card in enumerate(cards, 1):
                if card in saved:
                    saved.remove(card)
                else:
                    drop.append(i)
            add("discard", drop[::-1][:5], best)

        keep(best["计分牌"])
        ranks, suits = _groups(cards, "同盟" in strategy.names(st))
        keep([c for v in ranks.values() if len(v) >= 2 for c in v])
        for suit in suits.values():
            if len(suit) >= 3:
                keep(suit)
        keep([])
    return actions


def es_play_choose(cards, st, need, *, n_samples: int = 64, max_extra_plays: int = 6):
    """E_s 配对 Rollout 决策：返回 ``(action, indices, best_dict)``。

    特点：
    - 库拉蒂启用 ``kurati_flush`` 时优先检查精确组合期望 ``strategy.flush_plan``；
    - 已有稳过解或最后一手无弃牌时直接返回基准解（绝不拿稳过换概率）；
    - 同批确定性未见牌堆洗牌做配对 Rollout 对比（符号检验 + 平局省出牌/保成长）。
    """
    s = dict(st, enhanced=True, offline_eval=True, e_s=True)
    cards = list(cards)
    choices = advise.solve(cards, s, discards=s["disc"])
    best = choices[0]
    if s.get("moon_feather") and s.get("kurati_flush"):
        move = strategy.flush_plan(cards, s, need, best)
        if move is not None:
            return move

    base = strategy.plan(cards, s, need)
    if base[0] == "play" and base[2]["分数"] >= need:
        return base
    plays, disc = int(s["plays"]), int(s["disc"])
    if plays == 1 and not disc:
        return base
    owned = strategy.names(s)
    if "辐射" in owned:
        return base
    pool = strategy.unseen(cards, s)
    if len(pool) < 5 * max(1, plays + disc - 1):
        return base

    actions = _candidates(cards, s, base, choices)
    keys = {(a[0], tuple(sorted(a[1]))) for a in actions}
    if plays > 1:
        top_score = choices[0]["分数"]
        left_seen = set()
        extra = 0
        for c in choices:
            if c["分数"] < 0.5 * top_score or extra >= max_extra_plays:
                break
            left = tuple(sorted(x for i, x in enumerate(cards, 1) if i not in c["位置"]))
            if left in left_seen:
                continue
            left_seen.add(left)
            key = ("play", tuple(sorted(c["位置"])))
            if key not in keys:
                keys.add(key)
                actions.append(("play", list(c["位置"]), c))
                extra += 1
    if len(actions) < 2:
        return base

    @lru_cache(None)
    def proj_state(last, pairs, fives):
        ks = [dict(k) for k in s["knowers"]]
        for k in ks:
            if k["name"] == "双射之冠":
                k["red"] = k.get("red", 0) + 8 * pairs
            elif k["name"] == "饱和集":
                k["red"] = k.get("red", 0) + 4 * fives
        return dict(s, knowers=ks, last_play=last)

    @lru_cache(16384)
    def eval_combo(combo, last, d, pairs, fives):
        res = advise.evaluate(combo, proj_state(last, pairs, fives), discards=d)
        return res["分数"], tuple(res["计分牌"]), _growth_gain(res)

    def rollout(action, deck, totals):
        kind, idx, b = action
        hand = tuple(cards)
        picked = tuple(cards[i - 1] for i in idx)
        p, d, rest = plays, disc, need
        pairs = fives = offset = 0
        points, boost = b["分数"], _growth_gain(b)
        while True:
            if kind == "play":
                rest -= points
                p -= 1
                pairs += boost[0]
                fives += boost[1]
                if rest <= 0:
                    totals[0] += p
                    totals[1] += int(d >= 3)
                    totals[2] += pairs
                    totals[3] += fives
                    return 1
                if p <= 0:
                    return 0
            else:
                d -= 1
            end = offset + len(picked)
            if end > len(deck):
                return 0
            hand = tuple(sorted(_without(hand, picked) + list(deck[offset:end]), key=_card_order))
            offset = end
            props = list(_proposals(hand, owned))
            if not props:
                return 0
            (points, used, boost), combo = max(
                ((eval_combo(x, p == 1, d, pairs, fives), x) for x in props),
                key=lambda item: item[0][0],
            )
            if points < rest and d and (p == 1 or points * p < rest * 0.85):
                kind = "discard"
                _, suits = _groups(hand, "同盟" in owned)
                suit = max(suits.values(), key=len) if suits else []
                keep = suit if len(suit) == 4 and len(used) < 4 else used
                picked = tuple(reversed(_without(hand, keep)))[:5]
                if not picked:
                    kind, picked = "play", combo
            else:
                kind, picked = "play", combo

    rng = random.Random("|".join(cards) + f"/{need}/{disc}/{plays}/es_v1")
    samples = max(8, int(n_samples))
    res_mat = [[0] * len(actions) for _ in range(samples)]
    totals = [[0, 0, 0, 0] for _ in actions]
    for r in range(samples):
        deck = rng.sample(pool, len(pool))
        for i, action in enumerate(actions):
            res_mat[r][i] = rollout(action, deck, totals[i])

    wins = [sum(row[i] for row in res_mat) for i in range(len(actions))]
    top = max(range(len(actions)), key=lambda i: (wins[i], -i))
    if top == 0:
        if wins[0] == samples and plays > 1:
            # 平局时优先保留更多出牌次数 / 苦修弃牌数 / 成长叠加
            best_i = max(
                range(len(actions)),
                key=lambda i: (
                    totals[i][0] if wins[i] == samples else -1,
                    totals[i][1] if "苦修" in owned else 0,
                    totals[i][2] + totals[i][3],
                    -i,
                ),
            )
            return actions[best_i]
        return base

    b_adv = sum(1 for row in res_mat if row[top] and not row[0])
    c_adv = sum(1 for row in res_mat if row[0] and not row[top])
    if b_adv - c_adv >= ES_MARGIN * samples and (b_adv - c_adv) >= ES_Z * math.sqrt(max(1, b_adv + c_adv)):
        return actions[top]
    return base


def refund_for_knower(card) -> int | None:
    """非宿命且已知购入价（1..18）时返回卖出退还线索 ``paid // 2``；否则返回 None。"""
    if not isinstance(card, dict):
        return None
    if market.sale_status(card) is not True:
        return None
    if card.get("sell_price") is not None and not isinstance(card.get("sell_price"), bool):
        try:
            sp = int(card["sell_price"])
            if 1 <= sp <= 18:
                return sp
        except (TypeError, ValueError):
            pass
    paid = card.get("paid")
    if isinstance(paid, int) and not isinstance(paid, bool) and 1 <= paid <= 18:
        return paid // 2
    return None


def es_shop_swap_score(
    state,
    *,
    victim_card,
    target_name: str,
    target_cost: int,
    money: int,
    weights: dict,
    rounds_left: int = 4,
) -> dict:
    """评估 E_s 满槽卖掉 ``victim_card`` 换买 ``target_name`` 的净价值。

    返回 ``{"allowed": bool, "net_score": float, "refund": int|None, "reason": str}``。
    """
    if not isinstance(victim_card, dict):
        return {"allowed": False, "net_score": -1e9, "refund": None, "reason": "无效知情者"}
    v_name = str(victim_card.get("name") or "").strip()
    if market.sale_status(victim_card) is not True:
        return {"allowed": False, "net_score": -1e9, "refund": None, "reason": "宿命/不可出售"}
    if v_name in CORE_KEEP_KNOWERS:
        return {"allowed": False, "net_score": -1e9, "refund": None, "reason": f"核心成长卡「{v_name}」保护"}
    refund = refund_for_knower(victim_card)
    effective_funds = int(money) + (refund if refund is not None else 0)
    if effective_funds < int(target_cost):
        return {"allowed": False, "net_score": -1e9, "refund": refund, "reason": "线索余额不足"}

    v_weight = int(weights.get(v_name, 0) or 0)
    t_weight = int(weights.get(target_name, 0) or 0)
    net_cost = max(0, int(target_cost) - (refund if refund is not None else 0))
    lost_interest = min(5, int(money) // 5) - min(5, max(0, int(money) - net_cost) // 5)
    last = rounds_left <= 1
    cost_pen = 0.0 if last else 0.25 * net_cost
    interest_pen = 0.0 if last else 0.6 * max(0, lost_interest)
    net_score = (t_weight - v_weight) - cost_pen - interest_pen
    return {
        "allowed": True,
        "net_score": round(net_score, 3),
        "refund": refund,
        "reason": f"权重差 {t_weight - v_weight}，成本惩罚 {cost_pen:.2f}，利息惩罚 {interest_pen:.2f}",
    }
