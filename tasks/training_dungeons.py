"""历练（待办事项 → 历练）副本清单与页面识别标记。

数据来源（2026-12-15 实机截图，UID/延迟已涂黑，见 ok_templates/）：
- daily_training.png：日常筹备（进入历练页默认选中）
- daily_training_potential.png：潜质探索
- daily_training_technique.png：手法积累
- daily_training_core.png：重案回顾

布局：卡片 3 列网格，row/col 从 1 开始。潜质探索的第 3 行「腐化实验」被列表下沿
裁切，只露出标题与材料名，看不到体力数字与「前往」按钮（列表可滚动，待实机取证），
所以 stamina 记为 None。重案回顾是单张竖卡，subtitle 是卡片上的奖励名「瓶中小人胚胎」。

注意：左侧分类名（日常筹备/潜质探索/手法积累/重案回顾）在四个分类页都可见，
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
            {"name": "腐化实验", "subtitle": "潜质突破材料-腐化", "stamina": None, "row": 3, "col": 1},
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
        ),
    },
}
