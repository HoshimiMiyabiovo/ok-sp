# 来源与移植说明（NOTICE）

本目录是 [Qian0318/sp-auto-coffee](https://github.com/Qian0318/sp-auto-coffee)（MIT License，
Copyright (c) 2026 千）向 `ok-sp`（白银之城 ok-script 3.0.13 自动化工程）的移植。

## 原样保留的上游文件

- `LICENSE`：上游 MIT 许可原文（未修改）。
- `README.md`：上游使用说明原文（仅在最前面追加了「移植说明」引用块，正文未改）。
- `config.json`：上游识别/点击配置原文（基准分辨率 2730x1536、SIFT 参数、入口/步骤/候选/
  目标槽位/选中标记/火候条/打发条/结算结束特征）。未改动任何坐标或阈值。
- `assets/signatures/*.png`：上游 SIFT 特征模板（`workshop_title`、`start_button`、
  `start_button_peak`、`step1`~`step4`、`step4-arrow`、`end`），原样拷贝。

> 上游 README 的免责声明同样适用于这些素材：游戏画面、UI、图标等内容的版权归原权利人所有；
> 模板仅用于本地功能识别；MIT 许可只覆盖上游原创代码与文档，不授予游戏素材的任何权利。

## 本仓库的改动

- 新增 `coffee_core.py`：从上游 `coffee_bot.py` 的配置解析与 `Analyzer`/`FeatureMatcher`
  识别部分改编而来（保留 SIFT 匹配、目标/候选匹配、选中标记、step3 火候线/填充、step4 箭头/
  色块、入口与结束特征的全部算法与阈值）。**删除了**上游的屏幕抓取（`mss`）、窗口枚举/前台
  切换（`pywin32`/`psutil`）、直接键鼠输入（`pyautogui`）与命令行循环——这些由 ok-sp 的
  `tasks/coffee_flow.py` 通过 `GameTaskBase` 的输入守卫与 executor 帧完成。
- `EntryObservation` 额外记录命中的「开始制作」按钮下标/名称（上游 config 用两张不同模板区分
  日常/峰值营业按钮），供流程层核对当前营业模式。
- 新增 `__init__.py` 包导出与 `NOTICE.md`（本文件）。

## 未移植（上游独有）

- `game_window.py` / `main.py` 及上游循环状态机：ok-sp 里由 `tasks/coffee_flow.py` 的页面
  状态机接管（导航、营业菜单、多局、结算页、ActionJournal 领奖账本）。
- 上游「只制作不领奖、到结算页即退出」的行为在本工程扩展为可选的跳过/重挑战/领奖（默认仍关闭
  领奖；导航与营业菜单页已于 2026-12-24 实机取证，局内制作与结算领奖待实机验证，见 `tasks/coffee_flow.py` docstring）。
