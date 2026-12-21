"""红藤秘弈策略层（tasks/vine）。

- `score` / `advise` / `strategy` / `market`：移植自 Gloaming02/silverpalace-auto（MIT）的纯逻辑决策代码；
- `cards.py` + `cards.json` + `templates/*.png`：卡牌资料与点数模板（同源 MIT）；
- 许可见 `LICENSE-Gloaming02.txt` / `THIRD_PARTY.md`；
- 角色 01-06 差异化策略、页面/牌桌读数与状态文件在 `tasks/vine_rules.py`（本工程独立实现），
  流程层在 `tasks/vine_flow.py`。
"""
