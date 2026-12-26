# 第三方来源说明（红藤秘弈策略层）

`tasks/vine/` 下的以下文件移植或改编自 **Gloaming02/silverpalace-auto**
（MIT License，Copyright (c) 2026 Gloaming02；许可全文见 `LICENSE-Gloaming02.txt`）：

| 本工程文件 | 原文件 | 改动说明 |
|---|---|---|
| `score.py` | `score.py` | 仅保留纯逻辑函数（去掉命令行入口与 argparse）；语言/注释按本工程口径整理 |
| `advise.py` | `advise.py` | 去掉 `load_state()` 读写 `state.json` 的文件 I/O，改为纯函数 `default_state()`；补全 `宽容` / `群像` / `众者之冠` / `三位之冠` / `奇巧之冠` / `公信之冠` / `高等教育` |
| `strategy.py` | `strategy.py` | 相对导入；新增 `unseen()`（支持角色 06 `moon_feather` MMFF 52 张牌组）与 `flush_plan()`（`--kurati-flush` 精确超几何追同族/升级）；`plays==2 and disc>0` 且开启 `e_s` 时接入 `two_play_finish` |
| `es_solver.py` | `rollout.py` / `planner.py` / `es_play.py` / `es_value.py` | 移植 E_s 配对 Rollout 求解器与满槽换卡净价值评估（`paid // 2` 退还 + 利息惩罚 + 核心成长卡保护） |
| `informants.py` | - | 本工程新增 68 位情报商声明式词条库（名称/别名/触发/权重/规则） |
| `market.py` | `market.py` | 相对导入；其余逻辑保持原样 |
| `cards.json` | `cards.json` | 补齐 68 位知情者条目与 `knower: true` 标记 |
| `templates/*.png` | `templates/*.png` | 原样点数汉字模板（19 个 PNG，每个约 200-300 字节） |
| `cards.py` | - | 本工程新增的 cards.json 只读加载器 |

上述策略/计分逻辑在本工程内只做离线测试与纯逻辑决策，不直接抓帧、不发送输入。
`tasks/vine_rules.py` 与 `tasks/vine_flow.py` 是本工程独立实现（角色天赋与流程行为参考了
公开文档描述，未复制其它第三方仓库代码）。
