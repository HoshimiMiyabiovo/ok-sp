"""历练（待办事项 → 历练）副本清单与页面识别标记。

数据来源（2026-12-15 实机截图，UID/延迟已涂黑，见 ok_templates/）：
- daily_training.png：日常筹备（进入历练页默认选中「培养目标」，点击左侧「日常筹备」切到此页）
- daily_training_potential.png：潜质探索
- daily_training_technique.png：手法积累
- daily_training_core.png：重案回顾

布局：卡片 3 列网格，row/col 从 1 开始。潜质探索的第 3 行「腐化实验」被列表下沿
裁切，只露出标题与材料名，看不到体力数字与「前往」按钮（列表可滚动，待实机取证），
所以 stamina 记为 None。重案回顾是单张竖卡，subtitle 是卡片上的奖励名「瓶中小人胚胎」。

注意：左侧分类名（日常筹备/潜质探索/行装整顿/手法积累/重案回顾，共 5 个分类）在各分类页都可见，
不能当页面独有标记；判定当前分类页请用本分类独有的关卡名/材料名（OCR）。

点关卡卡片的「前往」后游戏自动切到地图并设好传送点，右侧面板显示所选关卡详情
（消耗精力、可获得奖励、「快速移动」按钮），对应夹具 ok_templates/daily_training_map.png；
点「快速移动」后回到主世界传送点（实机也见过「前往」直接传送回去），走到沙漏边缘出现
「F 开启历练」提示 → 按 F 弹出「实战锻炼」详情页（ok_templates/daily_training_dialog.png）
→ 点「进入历练」进入副本（顶部倒计时 +「击败所有敌人：0/10」，ok_templates/daily_training_combat.png）。
整条开启流程见 tasks/stamina.py（StaminaTask）。
"""

TRAINING_CATEGORIES = {
    "日常筹备": {
        "material": "常用材料与盎司",
        "dungeons": (
            {"name": "实战锻炼", "subtitle": "阅历提升材料", "stamina": 30, "row": 1, "col": 1},
            {"name": "动机分析", "subtitle": "动机加深材料", "stamina": 30, "row": 1, "col": 2},
            {"name": "资金筹集", "subtitle": "盎司", "stamina": 30, "row": 1, "col": 3},
        ),
    },
    "潜质探索": {
        "material": "潜质突破材料",
        "dungeons": (
            {"name": "燃烧实验", "subtitle": "潜质突破材料-燃烧", "stamina": 30, "row": 1, "col": 1},
            {"name": "凝结实验", "subtitle": "潜质突破材料-凝结", "stamina": 30, "row": 1, "col": 2},
            {"name": "电激实验", "subtitle": "潜质突破材料-电激", "stamina": 30, "row": 1, "col": 3},
            {"name": "重力实验", "subtitle": "潜质突破材料-重力", "stamina": 30, "row": 2, "col": 1},
            {"name": "辐射实验", "subtitle": "潜质突破材料-辐射", "stamina": 30, "row": 2, "col": 2},
            {"name": "纯化实验", "subtitle": "潜质突破材料-纯化", "stamina": 30, "row": 2, "col": 3},
            {"name": "腐化实验", "subtitle": "潜质突破材料-腐化", "stamina": None, "row": 3, "col": 1, "needs_scroll": True},
        ),
    },
    "行装整顿": {
        # 材料名/副标题尚未在本工程实机取证（PLANNED）：只登记副本名与单场精力 30。
        # 副本名对照参考实现（Els00Qan/ok-sp 的 daily_vision.py 与使用说明.md 的「行装整顿」列表）。
        "material": "",
        "dungeons": (
            {"name": "狼王的狩猎", "subtitle": "火与烬/城市的螺丝", "stamina": 30, "row": 1, "col": 1},
            {"name": "督察的管制", "subtitle": "方块杰克/狩猎与被猎", "stamina": 30, "row": 1, "col": 2},
            {"name": "乱党的骚动", "subtitle": "服务与保护/精英主义", "stamina": 30, "row": 1, "col": 3},
            {"name": "滚石的炮火", "subtitle": "天授君权/生命伪像", "stamina": 30, "row": 2, "col": 1},
            {"name": "异国的挑战", "subtitle": "街头泥土联盟/侍从的准则", "stamina": 30, "row": 2, "col": 2},
            {"name": "骑士的决斗", "subtitle": "比银河更早的光/医者的宣誓", "stamina": 30, "row": 2, "col": 3},
        ),
    },
    "手法积累": {
        "material": "手法钻研材料",
        "dungeons": (
            {"name": "英雄的道路", "subtitle": "手法钻研材料-英雄", "stamina": 30, "row": 1, "col": 1},
            {"name": "护卫的刚韧", "subtitle": "手法钻研材料-护卫", "stamina": 30, "row": 1, "col": 2},
            {"name": "凶手的执意", "subtitle": "手法钻研材料-凶手", "stamina": 30, "row": 1, "col": 3},
            {"name": "亡者的谕示", "subtitle": "手法钻研材料-亡者", "stamina": 30, "row": 2, "col": 1},
            {"name": "救星的援手", "subtitle": "手法钻研材料-救星", "stamina": 30, "row": 2, "col": 2},
            {"name": "证人的裁决", "subtitle": "手法钻研材料-证人", "stamina": 30, "row": 2, "col": 3},
        ),
    },
    "重案回顾": {
        "material": "手法钻研核心材料",
        "dungeons": (
            {"name": "永恒与瞬息", "subtitle": "瓶中小人胚胎", "stamina": 60, "row": 1, "col": 1},
            {"name": "告别与焚毁", "subtitle": "不灭的淬火链剑", "stamina": 60, "row": 1, "col": 2},
        ),
    },
}

# 左侧分类顺序（实机 2026-12-15 截图 daily_training*.png 可见五个分类；行装整顿条目名来自参考实现）。
CATEGORY_ORDER = ("日常筹备", "潜质探索", "行装整顿", "手法积累", "重案回顾")
# 周本分类：每场 60 精力，只有 x1 档位（参考 Els00Qan daily_vision.py 的 bill() 注释）。
WEEKLY_CATEGORY = "重案回顾"


def category_names():
    """按左侧列表顺序返回五个分类名。"""
    return CATEGORY_ORDER


def get_category(category):
    """返回分类 dict（material/dungeons）；未知分类返回 None。"""
    return TRAINING_CATEGORIES.get(str(category or "").strip())


def dungeons_in(category):
    """返回分类下全部副本条目（tuple）；未知分类返回空 tuple。"""
    data = get_category(category)
    return tuple(data.get("dungeons", ())) if data else ()


def dungeon_names(category):
    """返回分类下全部副本名（tuple）。"""
    return tuple(item["name"] for item in dungeons_in(category))


def find_dungeon(category, dungeon):
    """在指定分类下按名字找副本条目；找不到返回 None。"""
    name = str(dungeon or "").strip()
    for item in dungeons_in(category):
        if item["name"] == name:
            return item
    return None


def category_of(dungeon):
    """按副本名反查所属分类；未知返回 None。"""
    name = str(dungeon or "").strip()
    for category in CATEGORY_ORDER:
        if find_dungeon(category, name):
            return category
    return None


def validate_selection(category, dungeon):
    """校验分类+副本组合；合法返回空串，否则返回中文原因。"""
    category = str(category or "").strip()
    dungeon = str(dungeon or "").strip()
    if category not in TRAINING_CATEGORIES:
        return "未知历练分类「%s」（可选：%s）" % (category, "、".join(CATEGORY_ORDER))
    if not dungeon:
        return "未填写历练副本名"
    if find_dungeon(category, dungeon) is None:
        names = "、".join(dungeon_names(category))
        return "分类「%s」下没有副本「%s」（可选：%s）" % (category, dungeon, names)
    return ""


def training_cost(category, dungeon):
    """单场基础精力：重案回顾 60，其余 30；条目 stamina 明确时以条目为准。

    腐化实验在旧截图里被列表裁切（stamina=None），按分类默认 30 计。
    """
    category = str(category or "").strip()
    item = find_dungeon(category, dungeon)
    if item and isinstance(item.get("stamina"), int) and item["stamina"] > 0:
        return item["stamina"]
    return 60 if category == WEEKLY_CATEGORY else 30


def is_weekly(category):
    """是否重案回顾周本分类。"""
    return str(category or "").strip() == WEEKLY_CATEGORY


def all_dungeons():
    """按左侧分类顺序返回全部 24 座副本的 (category, item) 元组。"""
    out = []
    for category in CATEGORY_ORDER:
        for item in dungeons_in(category):
            out.append((category, item))
    return tuple(out)


def dungeon_count():
    """返回登记副本总数（5 分类共 24 座）。"""
    return len(all_dungeons())


def fallback_dungeons(category, current_dungeon):
    """返回同分类下除当前副本外的其余候选副本名（用于未解锁传送点自动换本）。"""
    current = str(current_dungeon or "").strip()
    return tuple(name for name in dungeon_names(category) if name != current)
