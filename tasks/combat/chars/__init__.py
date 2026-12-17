"""内置角色战斗轴（每角色一个模块，类名即注册类名）。

- detective.py  Detective  侦探（女） 5★ 重力·直伤主C（初始主角，代号「鸦爪」）
- lorin.py      Lorin      劳伦       4★ 电激·谐振压制（环河警局警长）
- afu.py        Afu        阿芙       4★ 燃烧·副C（女仆协会第 49 号女仆）
- cordelia.py   Cordelia   考狄莱     4★ 燃烧·直伤压制（坏学生）

输出轴按 docs/silver_palace_combat_rotations.md 整理，只使用 BaseChar 的动作封装；
满弹药/满能量条（is_player_ammo_full / is_player_energy_full）已按实机帧定标，侦探强化长按 E
受满能量条与 skill_available 双重门控；势能数值、电锯速度、技能 CD、处决提示等读屏尚未
实机校准，普通技能/大招/处决/化解由 action_available 门控（默认 False 不发键）。
"""
