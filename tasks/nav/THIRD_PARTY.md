# 第三方来源说明（实时视觉导航与无线副屏）

`tasks/nav/` 下的纯视觉小地图跟踪、宝箱奖励自动标点、滚动备份进度存储与局域网手机无线副屏
配对认证设计参考自 **666181/silver-palace-nav**（MIT License，许可全文见
`LICENSE-silver-palace-nav.txt`）。

| 本工程模块 | 参考来源 | 实现说明 |
|---|---|---|
| `minimap_tracker.py` | `tracker/minimap_tracker.py`、`tracker/state_machine.py` | 环形掩膜、72-bin HSV 视野朝向直方图、边缘多尺度校准/局部跟踪、EMA 与跳变抑制 |
| `auto_mark.py` | `tracker/auto_mark.py` | 右侧奖励 ROI、模板/OCR 双路径奖励检测、1.6s 回溯队列、保守确认/撤销、附近未清 Top 5 |
| `progress_store.py` | `tracker/progress_store.py` | 原子写、10 份滚动备份、损坏自动恢复、25 条可撤销历史（保护手动新 edit）、Gucia JSON 互通 |
| `lan_auth.py` | `tracker/lan_utils.py`、`tracker/server.py` | 局域网 IPv4 探测、Token + 6 位配对码、防爆破 IP/全局锁定、纯标准库 QR SVG |
| `server.py` + `static/` | `tracker/server.py`、`tracker/static/*` | 零新增 pip 依赖：基于 Python 标准库 `asyncio` 实现 HTTP + RFC 6455 WebSocket 双向实时同步 |

全部模块为 **100% 只读被动视觉**（不读内存、不注入、不发任何游戏输入）。
