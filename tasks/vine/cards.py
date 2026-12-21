"""卡牌资料库加载器（cards.json 数据移植自 Gloaming02/silverpalace-auto，MIT 许可）。

只读加载与查询，不做任何网络/文件写入。
"""

import json
from pathlib import Path

CARDS_PATH = Path(__file__).with_name("cards.json")
_CACHE = None


def load_cards(path=None):
    """读取 cards.json 并返回 {卡名: 资料字典}；路径可注入用于测试。"""
    with Path(path or CARDS_PATH).open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("cards.json 顶层必须是对象")
    return data


def cards():
    """缓存版 load_cards()（内置 cards.json）。"""
    global _CACHE
    if _CACHE is None:
        _CACHE = load_cards()
    return _CACHE


def card_info(name):
    """按卡名取资料；未知返回 None。"""
    info = cards().get(str(name or ""))
    return info if isinstance(info, dict) else None


def is_knower(name):
    info = card_info(name)
    return bool(info and info.get("knower"))


def price(name, default=99):
    info = card_info(name)
    if not info:
        return default
    try:
        return int(info.get("price", default))
    except (TypeError, ValueError):
        return default


def priority(name, default=0):
    info = card_info(name)
    if not info:
        return default
    try:
        return int(info.get("pri", default))
    except (TypeError, ValueError):
        return default
