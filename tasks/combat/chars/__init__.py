"""内置角色战斗轴（每角色一个模块，类名即注册类名）。

- detective.py  Detective  侦探（女） 5★ 重力·直伤主C（初始主角，代号「鸦爪」）
- lorin.py      Lorin      劳伦       4★ 电激·谐振压制（环河警局警长）
- afu.py        Afu        阿芙       4★ 燃烧·副C（女仆协会第 49 号女仆）
- cordelia.py   Cordelia   考狄莱     4★ 燃烧·直伤压制（坏学生）
- cynthia_ii.py CynthiaII  馨西亚二世 5★ 纯化·战技辅助（朔那家族千金）
- firtho.py     Firtho     法索       4★ 辐射·生存治疗（斜角诊所医生）
- cinderella.py Cinderella 灰姑娘     5★ 燃烧·直伤主C（厄什栗 / Ashley）
- gratia.py     Gratia     库拉蒂     5★ 凝结·生存治疗/护盾（女王的恩宠）

输出轴按 docs/silver_palace_combat_rotations.md 整理，只使用 BaseChar 的动作封装；
侦探满弹药/6 格子弹计数（is_player_ammo_full / get_player_ammo_count）与满能量条（is_player_energy_full）
已按实机帧定标，其中侦探强化长按 E 只受满能量条门控（require_available=False，绕过盲发冷却）；
势能数值、电锯速度、甜度/蓬松、血清数量、技能 CD 等读屏尚未实机校准。
2026-12-18 起 E/Q/F 接入动作门控；2026-12-19 处决提示读屏实机校准后，E/Q 仍按 Assumed Actions
盲发并带发键冷却，F 处决只在识别到 F 键帽 + 红白圆环提示且冷却结束时按（execute 不再盲发）；
parry/extra 不在盲发名单（化解由红黄闪光判定触发）。
"""
