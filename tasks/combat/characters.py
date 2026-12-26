"""内置角色注册入口（对应 ok-ww 的 src/char/CharFactory.py 的 _char_dict_raw）。

已用 1080p 队伍轮盘实机帧（2026-12-17 ok_templates/party_hud.png 等 + 2026-12-20
ok_templates/party_hud_firtho.png + 2026-12-26 ok_templates/party_hud_cinderella.png）
注册 8 个角色：
- 侦探（女）：5★ 重力·直伤主C（初始主角）→ char_detective / Detective / MAIN_DPS
- 劳伦：4★ 电激·谐振压制（环河警局警长）→ char_lorin / Lorin / SUB_DPS
- 阿芙：4★ 燃烧·副C（女仆协会第 49 号女仆）→ char_afu / Afu / SUB_DPS
- 考狄莱：4★ 燃烧·直伤压制（坏学生）→ char_cordelia / Cordelia / SUB_DPS
- 馨西亚二世：5★ 纯化·战技辅助（朔那家族千金）→ char_cynthia_ii / CynthiaII / SUB_DPS
- 法索：4★ 辐射·生存治疗（斜角诊所医生）→ char_firtho / Firtho / HEALER
- 灰姑娘：5★ 燃烧·直伤主C（厄什栗 / Ashley）→ char_cinderella / Cinderella / MAIN_DPS
- 库拉蒂：5★ 凝结·生存治疗/护盾（女王的恩宠）→ char_gratia / Gratia / HEALER
头像模板名来自 `FeatureSet.generate_templates` 导出的切片（见 ok_templates/coco_annotations.json）。
输出轴见 tasks/combat/chars/ 与 docs/silver_palace_combat_rotations.md；侦探满弹药/6 格子弹计数
（is_player_ammo_full / get_player_ammo_count）、满能量条（is_player_energy_full）与处决提示
（is_execute_prompt_visible）已按实机帧定标，势能数值、技能 CD 等读屏未校准，
AutoCombatTask 仍默认关闭。后续补角色照此注册，不要在没有模板证据的情况下注册假角色或猜模板名。
"""

from tasks.combat.char_registry import register_character
from tasks.combat.character import CharType
from tasks.combat.chars.afu import Afu
from tasks.combat.chars.cinderella import Cinderella
from tasks.combat.chars.cordelia import Cordelia
from tasks.combat.chars.cynthia_ii import CynthiaII
from tasks.combat.chars.detective import Detective
from tasks.combat.chars.firtho import Firtho
from tasks.combat.chars.gratia import Gratia
from tasks.combat.chars.lorin import Lorin


def register_builtin_characters():
    register_character(Detective, "char_detective", CharType.MAIN_DPS)
    register_character(Lorin, "char_lorin", CharType.SUB_DPS)
    register_character(Afu, "char_afu", CharType.SUB_DPS)
    register_character(Cordelia, "char_cordelia", CharType.SUB_DPS)
    # 实机/攻略增益时长：馨西亚二世甜度增伤 50s / 甜度过量 40s，库拉蒂护盾与 Q 增伤 50s，
    # 法索长按 E 持续回血 12s + 血清增攻；按略短于上限设刷新周期，避免辅助 14s 就频繁抢主 C 站场。
    register_character(CynthiaII, "char_cynthia_ii", CharType.SUB_DPS, buff_time=35.0)
    register_character(Firtho, "char_firtho", CharType.HEALER, buff_time=18.0)
    register_character(Cinderella, "char_cinderella", CharType.MAIN_DPS)
    register_character(Gratia, "char_gratia", CharType.HEALER, buff_time=45.0)
