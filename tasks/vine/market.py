"""红藤秘弈商店白名单与购买/刷新规则（移植自 Gloaming02/silverpalace-auto 的 market.py，MIT 许可）。

设计口径：只买白名单里已知的知情者与拉格；不买未知商品；
`sale_status` 对「宿命/无法卖出」只返回 False，读不到可卖性返回 None（不猜）。
`offers(st, ls)` 期望的 ls 是 OCR 行字典 {"t": 文本, "cx": 中心x, "cy": 中心y}（1920x1080 参考坐标）。
"""

import re

from .strategy import names

WEIGHTS = {
    "二进之冠": 13, "双射之冠": 16, "同盟": 12, "苦修": 13, "节俭": 14, "加冕": 13,
    "饱和集": 10, "穷途之冠": 12, "辐射": 9, "同谋": 10, "上流阶层": 9, "孪生之冠": 11,
    "双子之冠": 8, "最后一战": 10, "安可": 7, "亲与爱": 9, "顺与从": 8, "跳跃": 7,
    "偶数至上": 6, "奇数至上": 6, "储君之冠": 8, "特权": 9, "首秀": 7, "默契之冠": 8,
    "血亲之冠": 7, "偶合之冠": 7, "金月之冠": 7, "霜雪之冠": 7, "长风之冠": 7, "血蔷之冠": 7,
}
LAGER = {"孤独拉格": ("散证", 10, 2), "完美拉格": ("族中秘闻", 40, 5), "四彩拉格": ("四家族", 40, 4),
         "琥珀拉格": ("成对", 15, 2), "双料拉格": ("双发", 20, 2), "同心拉格": ("同族", 15, 3),
         "五月拉格": ("连环", 30, 3), "三花拉格": ("三方", 20, 2), "烟熏拉格": ("三二互证", 25, 3)}
REROLL_MIN = 23  # reroll only with at least this much money
REROLL_TURNS = 3  # and only in the first few shop passes


def should_reroll(st, money, turn, count_known=True, refreshed=False):
    """是否建议刷新商店（允许在后期且至少 3 个空槽时额外找一次）。"""
    if turn >= REROLL_TURNS:
        return False
    if money >= REROLL_MIN:
        return True
    if not st.get("offline_eval") or refreshed or not count_known or money < 15:
        return False
    slots = st.get("slots", 0)
    progress = re.fullmatch(r"([0-9]+)/([0-9]+)", st.get("cur_round") or "")
    if not progress or not slots or slots - len(st["knowers"]) < 3:
        return False
    rnd, total = map(int, progress.groups())
    return 0 < rnd < total and total - rnd <= 3


def sale_status(card):
    """单张卡的可卖性：False=宿命/不可卖，True=可卖，None=无正面证据（不猜）。"""
    desc = re.sub(r"\s+", "", card.get("desc") or "")
    if card.get("fated") or re.search(
            r"宿命|(?:无|不|禁).{0,3}(?:卖出|出售)|(?:卖出|出售)或", desc):
        return False
    value = card.get("sellable")
    return value if type(value) is bool else None


def affordable(w, cost, money, rec, count=True):
    """购买门槛：cost 99=价格未读出；保留小额底线（强度 <10 时至少留 5 线索）。"""
    if cost > money or not 1 <= cost <= 18:
        return False
    if money - cost < 5 and w < 10:
        return False  # keep a small reserve except for strong cards
    return not (rec and not count)  # 知情者只在「知情者 x/y」计数可见时才买


def offers(st, ls, *, weights=None):
    """从 1920x1080 的 OCR 行里提取 4 个商品位的候选 (权重, 名称, x, y, 知情者记录)。"""
    if weights is None:
        weights = WEIGHTS
    held = names(st)
    slots = st.get("slots", 6) - len(held)
    rnd = int((st.get("cur_round") or "1/1").split("/")[0])
    rows = []
    for x, y in [(857, 476), (1397, 476), (857, 698), (1397, 698)]:
        title = [re.sub("[^一-鿿]", "", item["t"]) for item in ls
                 if abs(item["cx"] - (x - 211)) <= 55 and abs(item["cy"] - (y - 167)) <= 12]
        if len(title) != 1:
            continue
        n = title[0]
        desc = "".join(item["t"].replace(" ", "") for item in ls
                       if x - 294 < item["cx"] < x + 80 and y - 150 < item["cy"] < y - 42)
        if n in LAGER:
            hand = LAGER[n][0]
            if "提升" not in desc or hand not in desc:
                continue
            # 永久升级不占知情者槽位：优先本局实际用过的牌型。
            uses = st.get("played", {}).get(hand, 0)
            w = 8 if hand in ("散证", "成对", "双发") else 6
            w += min(5, 2 * uses)
            if hand == "散证" and held & {"加冕", "上流阶层", "首秀"}:
                w += 2
            if hand == "成对" and "二进之冠" in held:
                w += 4
            if hand in ("成对", "双发") and held & {"双射之冠", "孪生之冠", "双子之冠", "默契之冠"}:
                w += 4
            if hand == "同族" and held & {"同盟", "亲与爱", "血亲之冠"}:
                w += 6
            if hand == "连环" and held & {"跳跃", "顺与从"}:
                w += 5
            rec = None
        elif n in weights and n not in held and slots > 0 and not (
                st.get("no_face") and n in ("加冕", "上流阶层", "首秀", "安可")):
            # 这些牌需要牌组里还有 J/Q/K。
            if n == "二进之冠" and "辐射" in held:
                continue
            w = weights[n]
            rec = dict(id={"穷途之冠": "qiongtu", "同盟": "alliance", "辐射": "radiate",
                          "苦修": "kuxiu"}.get(n, "named"), name=n)
            if re.search("恐惧[：:]", desc):
                rec["blue"] = 50
                w += 5
            if re.search("狡猾[：:]", desc):
                rec["red"] = 10
                w += 3
            if re.search("[愉怵]悦[：:]", desc):
                rec["joy"] = 1.5
                w += 6
            if "加冕" in held and n == "安可":
                w += 9
            if n == "苦修" and rnd > 8:
                w -= 6
            if n == "安可" and "上流阶层" in held:
                w += 5
            if n == "亲与爱" and "同盟" in held:
                w += 5
            if n in ("特权", "跳跃", "首秀", "同盟", "金月之冠", "长风之冠", "血蔷之冠",
                     "霜雪之冠", "偶合之冠") and "双射之冠" in held:
                w -= 3
            if slots <= 2 and w < 11:
                w -= 4
            if "宿命" in desc and w < 10:
                w -= 3
        else:
            continue
        if w >= 8:
            rows.append((w, n, x, y, rec))
    return sorted(rows, key=lambda item: -item[0])


def select_lagers(st, rows):
    """只保留本局最常打的两个牌型对应的拉格升级。"""
    played = st.get("played", {})
    top = sorted(played, key=played.get, reverse=True)[:2]
    main = {name for name in top if played[name] >= 2}
    if len(main) < 2:
        main.update(("成对", "双发"))
    return [row for row in rows if row[1] not in LAGER or LAGER[row[1]][0] in main]
