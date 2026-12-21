"""商城月度采购的纯判定函数（不抓帧、不点击，便于离线单测）。

2026-12-20 使用者截图取证（`ok_templates/mall_thought_shards.png` / `mall_thought_gravel.png`）：
- 思绪兑换页顶部有「思维碎片 / 思维砂砾 / 晶体兑取」三个页签。游戏里显示的是
  **思维砂砾**（使用者口述「思维沙砾」），本模块统一按游戏文案「思维砂砾」记录。
- 「思维碎片」与「思维砂砾」共享首排「审视弹 / 解谜弹 / 演绎弹」，但两页下方独有
  物品完全不同；因此页签判定**必须**用两页各自独有的物品命中数，不能只看共享商品名、
  页签文字或高亮。每页独有物品命中 >= `UNIQUE_ITEM_MIN_HITS`（默认 2）才采信；
  两页同时命中视为冲突、都不命中视为未知（返回 None），调用方只能重试/失败取证，
  不能猜着点击切换。
- 道具详情弹窗（`mall_audit_dialog.png` / `mall_puzzle_dialog.png`）：兑换数量、
  限购 X/Y、滑条最大值、消耗、右上余额都是整数读数；买满时滑条最大值应与「限购」
  的剩余数（X）一致，任一读不清或冲突都返回 None，不能猜数量。
"""

import re
from typing import Iterable, Optional, Tuple

# 2026-12-20 截图 OCR 实测（1919x1079）：思维砂砾页下方独有物品
# 《万物研究》四本 + 书签 4 个 + 精馏原液（底部还有部分物品未完全入镜，以上足够稳定）
GRAVEL_UNIQUE_ITEMS = (
    "《万物研究》入门篇",
    "《万物研究》进阶篇",
    "《万物研究》拓展篇",
    "《万物研究》精通篇",
    "预谋的纸质书签",
    "叙诡的蓝钢书签",
    "演绎的镀金书签",
    "溯源的晶石书签",
    "精馏高温原液",
    "精馏冷凝原液",
    "精馏电导原液",
)
# 2026-12-20 截图 OCR 实测：思维碎片页下方独有物品（雷司的特质 OCR 曾读成「雷可司的特质」，
# 其他 6 项足够命中；不要为了它放宽 token 匹配）
SHARDS_UNIQUE_ITEMS = (
    "镜中你我之谜",
    "孪生银河",
    "馨西亚的特质",
    "雷司的特质",
    "库拉蒂的特质",
    "摩戈的特质",
    "汀思黎的特质",
)
UNIQUE_ITEM_MIN_HITS = 2
# 页面上共享商品名：绝不能用来判定页签（测试锁定）
SHARED_ITEM_NAMES = ("审视弹", "解谜弹", "演绎弹")
# 商品名里的书名号/冒号/间隔点等 OCR 可能带空格或全半角差异：去掉空白与标点后再比较
_PUNCT_RE = re.compile(r"[\s《》「」【】\[\]()（）:：·.,，。、\-_—|｜/]+")
_QUANTITY_RE = re.compile(r"兑换数量[:：]?(\d+)")
_LIMIT_RE = re.compile(r"限购[:：]?(\d+)\s*/\s*(\d+)")
_LIMIT_JOINED_RE = re.compile(r"限购[:：]?\|?(\d+)\s*/\s*(\d+)")
_NUMBER_RE = re.compile(r"\d{1,3}(?:,\d{3})+|\d+")


def normalize_text(text) -> str:
    """去掉空白与常见标点，用于独有物品 token 的子串匹配。"""

    return _PUNCT_RE.sub("", str(text or ""))


def compact_text(text) -> str:
    """只去空白（保留冒号/斜杠等结构，供数量/限购正则解析）。"""

    return re.sub(r"\s+", "", str(text or ""))


def _as_texts(texts) -> list[str]:
    if isinstance(texts, str):
        return [texts]
    if texts is None:
        return []
    if isinstance(texts, Iterable):
        return [str(item) for item in texts if item is not None]
    return [str(texts)]


def unique_item_hits(texts) -> Tuple[int, int]:
    """返回 (思维砂砾页独有物品命中数, 思维碎片页独有物品命中数)。"""

    boxes = [normalize_text(text) for text in _as_texts(texts)]
    boxes = [text for text in boxes if text]

    def count(items):
        hits = 0
        for item in items:
            token = normalize_text(item)
            if token and any(token in box for box in boxes):
                hits += 1
        return hits

    return count(GRAVEL_UNIQUE_ITEMS), count(SHARDS_UNIQUE_ITEMS)


def thought_tab(texts) -> Optional[str]:
    """根据两页独有物品判定当前页签：'gravel' / 'shards' / None（未知或冲突）。

    共享物品（审视弹/解谜弹/演绎弹）在 `unique_item_hits` 中不参与，不能靠它们判断。
    """

    gravel, shards = unique_item_hits(texts)
    if gravel >= UNIQUE_ITEM_MIN_HITS and shards == 0:
        return "gravel"
    if shards >= UNIQUE_ITEM_MIN_HITS and gravel == 0:
        return "shards"
    return None


def parse_quantity(texts) -> Optional[int]:
    """从「兑换数量：N」解析当前选中数量；读不出返回 None。"""

    items = _as_texts(texts)
    for text in items:
        match = _QUANTITY_RE.search(compact_text(text))
        if match:
            return int(match.group(1))
    joined = "|".join(compact_text(text) for text in items)
    match = re.search(r"兑换数量[:：]?\|?(\d+)", joined)
    return int(match.group(1)) if match else None


def parse_limit(texts) -> Optional[Tuple[int, int]]:
    """从「限购:X/Y」解析 (剩余可买 X, 限购上限 Y)；读不出返回 None。"""

    items = _as_texts(texts)
    for text in items:
        match = _LIMIT_RE.search(compact_text(text))
        if match:
            return int(match.group(1)), int(match.group(2))
    joined = "|".join(compact_text(text) for text in items)
    match = _LIMIT_JOINED_RE.search(joined)
    if match:
        return int(match.group(1)), int(match.group(2))
    return None


def single_number(text) -> Optional[int]:
    """文本里恰好只有一个整数（允许千分位）时返回它；没有或多个数值返回 None。"""

    values = [int(match.replace(",", "")) for match in _NUMBER_RE.findall(str(text or ""))]
    if len(values) != 1:
        return None
    return values[0]


def max_purchase_quantity(remaining: Optional[int], slider_max: Optional[int]) -> Optional[int]:
    """买满的目标数量：限购剩余数与滑条最大值必须都读到且一致，否则返回 None。

    截图证据（2026-12-20）：对话框底部「限购:5/5」、滑条右端最大值「5」，两者一致；
    只要任一项缺失/不一致就不猜数量，等调用方重取帧或失败取证。
    """

    if remaining is None or slider_max is None:
        return None
    if remaining != slider_max:
        return None
    return remaining
