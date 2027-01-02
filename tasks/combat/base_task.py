"""战斗任务基类：角色加载、切人投票、freeze 计时、热键与读屏扩展点。

仿照 ok-ww 的 BaseCombatTask，把「游戏特定读屏」收敛成显式扩展点：
- in_combat()          读配置 Combat Features（模板名任一命中即战斗中；显式留空 = 不触发，
                       键缺省时回退 DEFAULT_COMBAT_CONFIG["Combat Features"]）
- get_team_state()     按 1080p 队伍轮盘比例识别四槽位已注册角色头像，返回 (in_team, current_index, count)；
                       当前位按槽位专属数字键角标 party_slot_badge_1..4（未命中或最低置信度）判断
                       （2026-12-19 已实机复核非 1 号位在场）
- char_box(index)      第 index 个槽位（顶部/左/底/右）的模板搜索框，按画面尺寸比例缩放
- is_player_ammo_full() / get_player_ammo_count() 主角弹药（HUD 六格全亮 / 剩余发数）；已实机定标
- is_player_energy_full() 主角能量条（重力势能）是否满（HUD 能量条全亮 + E 上方 HOLD）；已实机定标
- find_execute_prompt()/is_execute_prompt_visible() 处决提示读屏（F 键帽 + 红白圆环，整帧只读；
                       2026-12-19 实机校准；execute 按此门控，不再盲发）
- action_available()   技能/大招是否可用：读屏未校准，按配置 Assumed Actions
                       （默认 skill,ultimate）盲发——发键后进入 Assumed Action Cooldown
                       冷却，冷却期内返回 False 防连按；execute 仅在处决提示可见且冷却结束时可用；
                       不在名单内的动作（parry/extra 等）返回 False
- get_switch_gauge()   当前角色切换槽（奇袭反应釜）：0.0=未满/未知，1.0=满格金色（可触发奇袭）；
                       2026-12-27 已按 22 张实机夹具与两段 1080p 录像标定（tasks/combat/switch_gauge.py）
- send_action_key()    默认按全局设置页「战斗按键」（兼容旧 Combat Hotkey）发键
                       （F 处决/E 战技/Q 终结技/Shift 闪避走键盘键，右键化解/中键锁定走鼠标键）
- hold_action_key()    默认按「战斗按键」配置长按动作键（键盘键走 down→combat_sleep 轮询闪光→up）
- press_switch(index)  默认按「切人按键」（兼容旧 Switch Keys）配置发切换键（4 人队 1,2,3,4）
- react_to_flash()     逐帧红黄闪光检测 → 黄光右键化解、红光 Shift 闪避
- poll_flash()         取最新帧（next_frame）做视觉闪光检测并消费音频提示音事件；角色轴等待/主循环已默认调用
                       （配置「红黄闪光化解/闪避」/「闪光提示音辅助」默认开，~30fps 轮询）

2026-12-18：使用者要求把 E/Q/F 与闪光判定实际接入自动战斗；parry/dodge 不在盲发名单，
只由红黄闪光检测触发（黄光右键化解、红光 Shift 闪避）。

2026-12-19：处决提示读屏（F 键帽 + 红白圆环）实机校准后，使用者要求「识别到处决提示才按 F /
取消 execute 盲发」：DEFAULT_ASSUMED_ACTIONS 改为 skill,ultimate，_assumed_actions() 丢弃
execute（旧配置残留 execute 也不盲发）；action_available('execute') 必须当前帧命中处决提示
且不在 Assumed Action Cooldown 内才返回 True，角色轴 try_execute() 随之为「看到提示才按 F」。
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from ok import TaskDisabledException

from tasks.combat.char_registry import (
    CHAR_MATCH_THRESHOLD,
    TEAM_SIZE,
    apply_team_char_classes,
    available_character_names,
    get_char_by_pos,
    get_character_info,
)
from tasks import game_env
from tasks.game_base import GameTaskBase
from tasks.ui_config import cfg_bool, cfg_float
from tasks.combat.character import (
    GAUGE_FULL_EPSILON,
    BaseChar,
    CharType,
    ExecuteHandoffException,
    SwitchPriority,
)
from tasks.combat.flash_detector import KIND_RED, KIND_YELLOW, CombatFlashDetector
from tasks.combat.hotkeys import (
    COMBAT_HOTKEY_NAME,
    DEFAULT_HOTKEYS,
    HOTKEY_UI_TO_INTERNAL,
    LEGACY_COMBAT_HOTKEY_NAME,
)
from tasks.combat.execute_prompt import EXECUTE_PROMPT_FEATURE, execute_prompt_ring_present
from tasks.combat.ammo_state import count_bullets
from tasks.combat.cynthia_dial import (
    CYNTHIA_DIAL_KEY_FEATURE,
    CYNTHIA_DIAL_KEY_SEARCH_RECT,
    CYNTHIA_DIAL_KEY_THRESHOLD,
    CynthiaDialState,
    analyze_cynthia_dial,
)
from tasks.combat.hud_state import (
    ULTIMATE_STATE_COOLDOWN,
    CombatHudState,
    inspect_combat_hud as _inspect_combat_hud,
)
from tasks.combat.switch_gauge import (
    CauldronGaugeState,
    inspect_switch_gauge as _inspect_switch_gauge,
)
from tasks.combat.party_state import downed_slot_indices as _downed_slot_indices

logger = logging.getLogger(__name__)

# 视频取证（2026-12-16）：战斗专属 HUD 任一模板命中即入战；敌人血条只作「有目标」信号，
# 不能单独作为入战判据（144.0s 敌人血条已空但玩家血条/E/Q 仍在 = 仍算战斗）。
# 2026-12-28 实机：上面 4 个视频取证模板撑不住整场战斗，触发任务反复「打着打着不打」——
#   * combat_player_hp_bar 模板含 HP 数值与血条填充，掉血/换人后掉到 0.47 以下；
#   * combat_player_hp_diamonds 实际是弹药前两格，弹药数/切人后失效；
#   * combat_skill_e / combat_ultimate_q 来自视频，实机 E/Q 图标与位置不同（0~0.17）；
#   实机日志 21:22~21:28 共 28 次「连续 12 帧未命中战斗特征，判定退出战斗」。
# 新增实机常驻的 E 键帽特征（能量条右侧 E 键提示框，源图 combat_hud_full_ammo.png 1919x1079，
# bbox 1188,973,26,26）：实机 6 张战斗帧原始匹配 0.953~1.000，脱战/主世界/菜单/交互提示帧
# 0.11~0.23；切人、掉血、子弹数、能量条变化都不影响。放在最前，命中即入战。
COMBAT_HUD_E_KEY_FEATURE = "combat_hud_e_key"
DEFAULT_COMBAT_FEATURE_NAMES = (
    COMBAT_HUD_E_KEY_FEATURE,
    "combat_player_hp_bar",
    "combat_player_hp_diamonds",
    "combat_skill_e",
    "combat_ultimate_q",
)
# 2026-12-17 实机满弹药帧取证（ok_templates/combat_hud_full_ammo.png，1919x1079）：主角（侦探）
# 六格弹药全亮，只作为资源读屏特征，不参与入战判定（半满/空弹不能代表离战）。
PLAYER_AMMO_FULL_FEATURE = "combat_player_ammo_full"
# 2026-12-17 实机能量条取证（ok_templates/combat_hud_energy_full.png / combat_hud_energy_partial.png）：
# 血条上方的能量条（重力势能）满时整条全亮且 E 键上方出现 HOLD，只作资源读屏，不参与入战判定。
PLAYER_ENERGY_FULL_FEATURE = "combat_player_energy_full"
# 2026-12-18 使用者要求把 E/Q/F 实际接入：读屏未校准前按「假定可用」盲发，发键后进入
# Assumed Action Cooldown 冷却；2026-12-19 处决提示读屏校准后 execute 取消盲发，只剩 skill/ultimate。
DEFAULT_ASSUMED_ACTIONS = "skill,ultimate"
DEFAULT_ASSUMED_ACTION_COOLDOWN = 0.5
# 入战检测滞回（2026-12-18 实机：掉血/状态变化时 4 个视频模板同时掉到阈值以下）：
# 已判定战斗中时，连续缺失这么多帧才判定退出战斗；单帧未命中先取新帧复核，不再一刀切。
DEFAULT_COMBAT_EXIT_FRAMES = 12
# 闪光检测轮询间隔（秒）：取证口径是 30fps 逐帧，黄光约 0.10s / 红光约 0.13s。
FLASH_POLL_INTERVAL = 0.033
# 闪避/化解后摇保护窗（2026-12-26 1080p 录像逐帧估测）：
# 红光 Shift 闪避冲刺+残影约 0.30s（BV1N8C1zaEAP +0.65s→+0.95s）；
# 黄光右键化解拼刀+后撤硬直约 0.40s（本机 12-21 录像 +0.20s→+0.60s）。
# 默认各加 ~0.05s 余量，可在配置中按实机手感调整（设为 0 可关闭）。
DEFAULT_DODGE_RECOVERY_SECONDS = 0.35
DEFAULT_PARRY_RECOVERY_SECONDS = 0.45
FLASH_RECOVERY_MAX_WAIT_SECONDS = 1.5
FLASH_RECOVERY_GUARDED_ACTIONS = ("skill", "ultimate")
# 非主 C 站场期间在 combat_sleep 内节流检测处决提示的间隔（秒）：
# 避免 30fps 每帧跑全图处决模板匹配拖慢红黄闪光响应，同时 ≤0.2s 内即可抢切主 C。
EXECUTE_HANDOFF_POLL_INTERVAL = 0.20
# 实机闪光轮询诊断日志间隔（秒）：定期输出轮询帧数/命中数/颜色峰值，0 关闭。
# 2026-12-18 实机 0 命中但无法区分「没遇到闪现」「轮询没跑」「阈值/画面不符」，
# 加诊断日志让下一次实机测试能直接定位；不影响按键逻辑。
FLASH_DIAG_INTERVAL = 5.0
# 视/音频闪光共用同一 kind 的最小反应间隔（秒）：视觉与声音几乎同时命中同一次闪光时只按一次键；
# 也避免黄光 3~4 帧/声音尾音重复触发。
DEFAULT_FLASH_ACTION_COOLDOWN = 0.35
DEFAULT_FLASH_AUDIO_THRESHOLD = 0.45
DEFAULT_FLASH_AUDIO_COOLDOWN = 0.40
DEFAULT_FLASH_AUDIO_SAMPLE_RATE = 16000
DEFAULT_FLASH_AUDIO_WINDOW_SECONDS = 0.16
DEFAULT_FLASH_AUDIO_HOP_SECONDS = 0.02
DEFAULT_FLASH_AUDIO_BANDPASS = (1500.0, 6000.0)
# 2026-12-19 跨 4 段实战录像（17.7 分钟）去变调主模板标定：
# 黄/红提示音均带 ±2%~3% 随机变调（Wwise/UE RandomPitch），按 17 档音高变体库匹配
# 在 16kHz / 1500-6000Hz 带通下实测：红光 32/33（97.0%）、黄光 119/158（75.3%），跨色误报 0。
DEFAULT_FLASH_AUDIO_PITCH_RATIOS = {
    KIND_YELLOW: tuple(round(0.962 + i * (1.005 - 0.962) / 16, 4) for i in range(17)),
    KIND_RED: tuple(round(0.977 + i * (1.019 - 0.977) / 16, 4) for i in range(17)),
}
DEFAULT_FLASH_AUDIO_YELLOW_TEMPLATE = "assets/sounds/flash_yellow.wav"
DEFAULT_FLASH_AUDIO_RED_TEMPLATE = "assets/sounds/flash_red.wav"
DEFAULT_COMBAT_CONFIG = {
    "Combat Features": ",".join(DEFAULT_COMBAT_FEATURE_NAMES),
    "Combat Feature Threshold": 0.7,
    "Combat Exit Frames": DEFAULT_COMBAT_EXIT_FRAMES,
    "Ammo Full Feature": PLAYER_AMMO_FULL_FEATURE,
    "Energy Full Feature": PLAYER_ENERGY_FULL_FEATURE,
    "Execute Prompt Feature": EXECUTE_PROMPT_FEATURE,
    "Max Combat Seconds": 600,
    "Use Ultimate": True,
    "Quickswap Mode": True,
    "HUD Skill Readout": True,
    "Switch Gauge Readout": True,
    "Party Downed Readout": True,
    "Switch to Healer before and after Combat": False,
    "Switch Retry Cooldown": 2.0,
    "Assumed Actions": DEFAULT_ASSUMED_ACTIONS,
    "Assumed Action Cooldown": DEFAULT_ASSUMED_ACTION_COOLDOWN,
    "React to Flash": True,
    "Flash Diagnostic Seconds": FLASH_DIAG_INTERVAL,
    "Flash Action Cooldown": DEFAULT_FLASH_ACTION_COOLDOWN,
    "Dodge Recovery Seconds": DEFAULT_DODGE_RECOVERY_SECONDS,
    "Parry Recovery Seconds": DEFAULT_PARRY_RECOVERY_SECONDS,
    "React to Flash Audio": True,
    "Flash Audio Yellow Template": DEFAULT_FLASH_AUDIO_YELLOW_TEMPLATE,
    "Flash Audio Red Template": DEFAULT_FLASH_AUDIO_RED_TEMPLATE,
    "Flash Audio Threshold": DEFAULT_FLASH_AUDIO_THRESHOLD,
    "Flash Audio Cooldown": DEFAULT_FLASH_AUDIO_COOLDOWN,
}

ACTION_KEY_NAMES = {
    "skill": "Skill Key",
    "ultimate": "Ultimate Key",
    "execute": "Execute Key",
    "extra": "Extra Key",
    "dodge": "Dodge Key",
    "parry": "Parry Key",
}

# ok-script 的 send_key 只支持键盘键，鼠标键必须走 click(key=...) / mouse_down/up。
MOUSE_BUTTON_KEYS = {"left", "right", "middle", "mouse4", "mouse5", "xbutton1", "xbutton2"}

# 2026-12-17 队伍轮盘定标（ok_templates/party_hud.png；main_world.png / daily_training_open_prompt.png
# / combat_hud_full_ammo.png 交叉验证，1080p 16:9 下按比例缩放）：
# 四槽位顺序为 [顶部=1 当前位, 左侧=2, 底部=3, 右侧=4]，框比头像本身大一圈作为模板搜索区。
PARTY_SLOT_REFERENCE_SIZE = (1919, 1079)
PARTY_SLOT_BOXES = (
    (140, 745, 115, 115),  # 顶部（1/当前位）
    (66, 848, 102, 112),   # 左侧（2）
    (168, 936, 114, 112),  # 底部（3）
    (245, 832, 106, 114),  # 右侧（4）
)
# 非当前角色的数字键角标（2/3/4；当前角色位是发光高亮、无角标）。
PARTY_SLOT_BADGE_FEATURE = "party_slot_badge"
PARTY_SLOT_BADGE_THRESHOLD = 0.60
# 2026-12-19 实机：旧单一角标模板（来自 2 号位）对 1 号位「1」只有 0.576，低于 0.60，
# 会把非当前位误判成当前位。改为每个槽位各用自己数字的角标模板（来自 party_hud /
# combat_party_exhausted 夹具，ok_templates/coco_annotations.json 注释导出）。
PARTY_SLOT_BADGE_FEATURES = (
    "party_slot_badge_1",
    "party_slot_badge_2",
    "party_slot_badge_3",
    "party_slot_badge_4",
)
PARTY_SLOT_BADGE_DIGIT_THRESHOLD = 0.68
# 高上限合轴开局起手顺序（仅首轮三辅助尚未挂满 buff 且开启合轴模式时生效；
# 不拆碎主 C 灰姑娘的淬火爆发，也不硬卡固定 21 步时间轴）：
# 灰姑娘队：库拉蒂 E/Q → 考狄莱 Q+长A（A4 微切灰姑娘短 E + 蓄力切人）→ 馨西亚二世 → 灰姑娘。
OPENING_TEAM_SEQUENCES: dict[frozenset[str], tuple[str, ...]] = {
    frozenset(("char_gratia", "char_cordelia", "char_cynthia_ii", "char_cinderella")): (
        "char_gratia",
        "char_cordelia",
        "char_cynthia_ii",
        "char_cinderella",
    ),
}

# 切人超时后先屏蔽该目标一段时间（避免每轮只盯着同一个切不进去的角色反复按切换键）。
# 2026-12-21 使用者拍板：去掉力竭判定（红弧跳过目标 / 「角色已经力竭」提示延长屏蔽），
# 切人失败一律只按本超时屏蔽，不再区分是否力竭。
# 2026-12-31 使用者新口径：阵亡/力竭判据改为「头像灰度（低饱和度）+ 外圈红弧」同时成立
# （tasks/combat/party_state.py::slot_is_downed），重新用于当前位消歧与切人跳过；切人失败屏蔽仍按本超时。
SWITCH_TARGET_FAILURE_BLOCK_SECONDS = 8.0


class NotInCombatException(Exception):
    """当前不在战斗状态（或切换角色时发现战斗已结束）。"""


class CharDeadException(NotInCombatException):
    """角色阵亡，需要中止本轮自动战斗。"""


class BaseCombatTask(GameTaskBase):
    """自动战斗通用逻辑：角色列表、切人投票、切换槽/buff、freeze 计时与动作输入。

    继承 GameTaskBase（而非裸 BaseTask）：普攻/技能/重击/化解/闪避等所有输入与游戏内任务
    共用同一套输入守卫（_authorize_input：未停止、窗口前台、窗口身份未变；2026-12-20 已取消
    user_busy 用户按键检查）；同时复用前台取帧/失败取证/日志工具。单测里的 FakeTaskMixin 仍可覆盖输入方法干跑。
    """

    # 10s 上限在实机里几乎整段空转：切人确认最多给 3s，失败后进入冷却保持当前角色输出
    SWITCH_TIME_OUT = 3.0
    SWITCH_MIN_INTERVAL = 0.1
    SWITCH_FAILURE_COOLDOWN = 2.0
    GAUGE_RECHECK = 0.8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_combat_state()

    def _init_combat_state(self):
        self.chars: list[BaseChar | None] = [None] * TEAM_SIZE
        self.freeze_durations: list[tuple[float, float, float]] = []
        self.in_ultimate = False
        self._in_combat = False
        self.skip_combat_check = False
        self.support_chain_without_intro = 0
        self.combat_start = 0.0
        self.switch_char_time_out = 5.0
        self.switch_time_out = self.SWITCH_TIME_OUT
        self._warned_keys: set[str] = set()
        self.key_config = None
        self.custom_team_root = None
        self.flash_detector = CombatFlashDetector()
        # 盲发动作的最近发键时间（action -> timestamp）；用于 Assumed Actions 冷却
        self._blind_action_sent_at: dict[str, float] = {}
        # 入战滞回 / 切人失败退避状态
        self._combat_miss_streak = 0
        self._switch_failures = 0
        self._next_switch_allowed_at = 0.0
        # 目标槽位 index -> 解禁时间戳（切人超时）；reset/战斗结束清空
        self._switch_target_block_until: dict[int, float] = {}
        # 槽位 → 上次成功识别的头像模板名：战斗中头像变暗/高亮变化识别失败时按槽位沿用
        # （2026-12-18 实机：劳伦战斗中最高 0.48~0.59 不命中、回主世界才 0.87 恢复）
        self._slot_char_memory: list[str | None] = [None] * TEAM_SIZE
        # 成功切入历史（char_name -> timestamp）：触发任务会因脱战/输入守卫重置而重建
        # char 对象，保留 last_switch_in_time 才能让轮换继续往后走而不是每次从 1 号位重来
        self._char_switch_in_history: dict[str, float] = {}
        # 增益/技能轴完成历史（char_name -> timestamp）：无切人槽读数时按完成轮次记 buff，
        # 并跨脱战重置保留，避免辅助/奶妈永远被判 unbuffed 抢占主 C 站场
        self._char_buff_history: dict[str, float] = {}
        # 闪光轮询诊断计数（仅日志/排查用）
        self._flash_poll_count = 0
        self._flash_poll_window = 0
        self._flash_hit_count = 0
        self._flash_diag_last_at = 0.0
        self._flash_peak_red_total = 0
        self._flash_peak_yellow_total = 0
        # 声音识别：FlashAudioMonitor（没配模板/无窗口/采集不可用时为 None，自动退回纯视觉）
        self._flash_audio_monitor = None
        self._flash_audio_hits = 0
        self._flash_audio_error = ""
        # 非主 C 处决让位给主 C 的运行态（perform() / _perform_switch() 维护）
        self._performing_char: BaseChar | None = None
        self._switching_char: bool = False
        self._last_execute_handoff_poll: float = 0.0
        self._flash_last_action_at: dict[str, float] = {}
        # 闪光触发的化解/闪避次数与时间戳，用于后摇保护窗与长按/技能打断感知
        self._flash_reaction_counts: dict[str, int] = {"dodge": 0, "parry": 0}
        self._last_flash_reaction_at: dict[str, float] = {}
        self._last_hold_interrupted: bool = False
        # 首轮开局起手顺序状态（每场战斗重置；三辅助全挂上 buff 后切回常规轮换）
        self._opening_rotation_done: bool = False
        self._opening_started: bool = False

    # ---------------- 日志与配置 ----------------

    def _log_info(self, message: str):
        log = getattr(self, "log_info", None)
        if callable(log):
            log(message)
        else:
            logger.info(message)

    def _log_debug(self, message: str):
        log = getattr(self, "log_debug", None)
        if callable(log):
            log(message)
        else:
            logger.debug(message)

    def _log_warning(self, message: str):
        log = getattr(self, "log_warning", None)
        if callable(log):
            log(message)
        else:
            logger.warning(message)

    def _log_error(self, message: str):
        log = getattr(self, "log_error", None)
        if callable(log):
            log(message)
        else:
            logger.error(message)

    def _warn_once(self, key: str, message: str):
        if key in self._warned_keys:
            return
        self._warned_keys.add(key)
        self._log_warning(message)

    def _cfg(self, key: str, default=None):
        config = getattr(self, "config", None)
        if not config:
            return default
        value = config.get(key, default)
        return default if value is None else value

    def _cfg_float(self, key: str, default: float) -> float:
        try:
            return float(self._cfg(key, default))
        except (TypeError, ValueError):
            return float(default)

    def _cfg_int(self, key: str, default: int) -> int:
        try:
            return int(self._cfg(key, default))
        except (TypeError, ValueError):
            return int(default)

    def _cfg_bool(self, key: str, default: bool) -> bool:
        value = self._cfg(key, default)
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("", "0", "false", "no", "off"):
                return False
            if text in ("1", "true", "yes", "on"):
                return True
        return bool(value)

    # ---------------- 读屏扩展点（实机校准后覆盖） ----------------

    def _combat_features(self) -> list[str]:
        # 显式设为空串 "" 表示不触发；键缺省（如精简中文 UI 任务配置）时回退默认取证特征
        if "Combat Features" in self.config:
            raw = str(self._cfg("Combat Features", "") or "")
        else:
            raw = str(DEFAULT_COMBAT_CONFIG["Combat Features"])
        return [part.strip() for part in re.split(r"[,，\n]", raw) if part.strip()]

    def _raw_combat_hit(self, features, threshold) -> bool:
        return any(self.find_one(name, threshold=threshold) for name in features)

    def in_combat(self) -> bool:
        """默认：配置的 Combat Features 任一模板命中即战斗中；显式清空配置则不触发。

        入战带滞回（2026-12-18 实机掉帧修复）：
        - 任一模板命中 → 立即视为战斗中（进入不延迟）；
        - 已判定战斗中但当前帧全部未命中 → 不直接判离战：继续取新帧复核，连续
          `Combat Exit Frames`（默认 12，见 DEFAULT_COMBAT_EXIT_FRAMES）帧都未命中才判定退出战斗；
          单帧/短暂掉帧（掉血、大招动画等导致 4 个模板同时低于阈值）不再打断整轮自动战斗；
        - 没有真实画面帧（离线 FakeTask）时退化为连续调用计数，语义一致。
        """
        features = self._combat_features()
        if not features:
            self._warn_once(
                "combat_features",
                "未配置 Combat Features（战斗状态特征模板），自动战斗不会触发",
            )
            self._in_combat = False
            return False
        threshold = self._cfg_float("Combat Feature Threshold", 0.7)
        if self._raw_combat_hit(features, threshold):
            self._combat_miss_streak = 0
            self._in_combat = True
            return True
        if not self._in_combat:
            return False
        exit_frames = max(1, self._cfg_int("Combat Exit Frames", DEFAULT_COMBAT_EXIT_FRAMES))
        frame = self._current_frame()
        if frame is not None and exit_frames > 1:
            misses = 1
            for _ in range(exit_frames - 1):
                try:
                    new_frame = self.next_frame()
                except TaskDisabledException:
                    raise
                except Exception:
                    new_frame = None
                if new_frame is None:
                    break
                if self._raw_combat_hit(features, threshold):
                    self._combat_miss_streak = 0
                    self._in_combat = True
                    return True
                misses += 1
            if misses >= exit_frames:
                self._combat_miss_streak = misses
                self._in_combat = False
                self._log_info(f"连续 {exit_frames} 帧未命中战斗特征，判定退出战斗")
                return False
            # 取不到复核帧：退回按调用次数累计，不凭单帧直接退出
        self._combat_miss_streak += 1
        if self._combat_miss_streak >= exit_frames:
            self._in_combat = False
            self._log_info(f"连续 {exit_frames} 帧未命中战斗特征，判定退出战斗")
        return self._in_combat

    def is_player_ammo_full(self) -> bool:
        """主角弹药（子弹）是否满：默认按 HUD 六格全亮的模板判定。

        特征名来自配置 Ammo Full Feature（默认 combat_player_ammo_full，源图
        ok_templates/combat_hud_full_ammo.png）；留空、模板缺失或未命中返回 False。
        阈值复用 Combat Feature Threshold（默认 0.7）。实机校准后可覆盖本方法。
        """
        feature = str(self._cfg("Ammo Full Feature", PLAYER_AMMO_FULL_FEATURE) or "").strip()
        if not feature:
            return False
        threshold = self._cfg_float("Combat Feature Threshold", 0.7)
        return bool(self.find_one(feature, threshold=threshold))

    def get_player_ammo_count(self, frame=None) -> int | None:
        """主角剩余子弹数 0~6：按 HUD 6 格子弹图标亮着的格数读；无帧/异常返回 None。

        2026-12-19 使用者口径：侦探 E 没有 CD，短按 E 只受子弹数量限制，长按 E 不受
        子弹数量限制（只看能量条满）。源夹具见 tasks/combat/ammo_state.py。
        """
        if frame is None:
            frame = self._current_frame()
        try:
            return count_bullets(frame)
        except Exception as exc:  # noqa: BLE001 - 单帧读数失败不能打断战斗
            self._log_debug(f"读取主角子弹数失败: {exc}")
            return None

    def is_player_energy_full(self) -> bool:
        """主角能量条（重力势能）是否满：默认按 HUD 能量条全亮的模板判定。

        特征名来自配置 Energy Full Feature（默认 combat_player_energy_full，源图
        ok_templates/combat_hud_energy_full.png）；满能量时整条全亮且 E 键上方出现 HOLD。
        留空、模板缺失或未命中返回 False。阈值复用 Combat Feature Threshold（默认 0.7）。
        """
        feature = str(self._cfg("Energy Full Feature", PLAYER_ENERGY_FULL_FEATURE) or "").strip()
        if not feature:
            return False
        threshold = self._cfg_float("Combat Feature Threshold", 0.7)
        return bool(self.find_one(feature, threshold=threshold))

    def execute_prompt_feature(self) -> str:
        return str(self._cfg("Execute Prompt Feature", EXECUTE_PROMPT_FEATURE) or "").strip()

    def find_execute_prompt(self, frame=None, threshold=None):
        """整帧只读查找处决提示（F 键帽 + 红白圆环），返回命中的 Box 或 None。

        特征名来自配置 Execute Prompt Feature（默认 combat_execute_prompt，源图
        ok_templates/combat_execute_prompt.png）；留空、模板缺失、无帧或未命中返回 None。
        阈值复用 Combat Feature Threshold（默认 0.7）。提示位置随敌人移动，必须在整帧
        搜索；为避免普通帧每帧跑满屏多尺度稳健兜底（实测约 1s/帧），这里只走原匹配
        （find_feature(..., robust_fallback=False)），命中后还要由 execute_prompt_ring_present
        校验键帽外围红白圆环，避免把交互 F / 行令 E 键帽等普通按键提示误当处决提示。
        action_available("execute") 已用本方法门控：识别到提示且不在发键冷却内才允许按 F，
        不再按 Assumed Actions 盲发 execute。
        """
        feature = self.execute_prompt_feature()
        if not feature:
            return None
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return None
        if threshold is None:
            threshold = self._cfg_float("Combat Feature Threshold", 0.7)
        try:
            boxes = self.find_feature(
                feature, x=0, y=0, to_x=1, to_y=1, threshold=threshold,
                frame=frame, limit=8, robust_fallback=False,
            )
        except Exception as exc:
            self._warn_once("execute_prompt", f"读取处决提示失败: {exc}")
            return None
        ordered = sorted(boxes or [], key=lambda b: getattr(b, "confidence", 0.0), reverse=True)
        for box in ordered:
            if execute_prompt_ring_present(frame, box):
                return box
        return None

    def is_execute_prompt_visible(self, frame=None) -> bool:
        """处决提示（F 键帽 + 红白圆环）是否可见；只读，按需取当前帧。"""
        return self.find_execute_prompt(frame=frame) is not None

    def find_cynthia_dial_state(self, frame=None) -> CynthiaDialState:
        """检测馨西亚二世空中 E 技能猫耳轮盘的状态（是否可见、是否满环金光、指针是否进入亮区）。

        只在固定 HUD 小区域搜索导出模板 `cynthia_dial_e_key`（不启用多尺度兜底，单帧 < 1ms），
        命中后再由 `analyze_cynthia_dial` 做外框环/黄弧/指针极坐标校验。
        """
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return CynthiaDialState()
        checker = getattr(self, "feature_exists", None)
        if callable(checker):
            try:
                if not checker(CYNTHIA_DIAL_KEY_FEATURE):
                    self._warn_once(
                        f"cynthia_dial_missing_{CYNTHIA_DIAL_KEY_FEATURE}",
                        f"缺少馨西亚轮盘模板 {CYNTHIA_DIAL_KEY_FEATURE}，跳过高亮区读屏",
                    )
                    return CynthiaDialState()
            except Exception:
                return CynthiaDialState()
        x1, y1, x2, y2 = CYNTHIA_DIAL_KEY_SEARCH_RECT
        try:
            boxes = self.find_feature(
                CYNTHIA_DIAL_KEY_FEATURE,
                x=x1,
                y=y1,
                to_x=x2,
                to_y=y2,
                threshold=CYNTHIA_DIAL_KEY_THRESHOLD,
                frame=frame,
                robust_fallback=False,
            )
        except Exception as exc:
            self._warn_once(
                f"cynthia_dial_error_{CYNTHIA_DIAL_KEY_FEATURE}",
                f"读取馨西亚轮盘模板 {CYNTHIA_DIAL_KEY_FEATURE} 失败（忽略）: {exc}",
            )
            return CynthiaDialState()
        if not boxes:
            return CynthiaDialState()
        best = max(boxes, key=lambda item: float(getattr(item, "confidence", 0.0) or 0.0))
        return analyze_cynthia_dial(frame, best)

    def get_team_state(self):
        """从队伍轮盘读出 (in_team, current_index, count)。

        - 头像只用于首次认出每槽位角色：认出后记入 _slot_char_memory，后续直接复用，
          不再每帧/每轮做头像模板匹配（战斗中角色不会换，劳伦头像变暗也不影响）；
        - 尚未记住的槽位才按 1080p 轮盘比例（PARTY_SLOT_BOXES）做已注册角色头像模板匹配；
          至少有一个已知/命中槽位才认为队伍轮盘可见；
        - count = 最远已知槽位 + 1（四个头像都在时 4；main_world.png 只有 3 个头像时 3）；
        - current_index：各槽位优先读自己的数字角标模板（party_slot_badge_1..4），取「未检测到
          角标」的槽位；2026-12-19 实机当前位可以在左侧 2 号位（无角标）。
          2026-12-31 起按「头像灰度 + 外圈红弧」识别阵亡/力竭槽位（get_downed_slots）：阵亡槽位
          没有数字角标，不能当「当前位」候选（旧逻辑只看无角标会把阵亡槽位误判成当前操作角色）；
        - 头像模板缺失/未注册时保守返回 False（不进入 load_chars，不发任何输入）。
        """
        # 注册表里可能先注册角色、后补模板（模板未导出前不在 FeatureSet 里）；FeatureSet 对缺失特征会抛
        # ValueError，不先过滤会让整批 find_best_match_in_box 失败。
        names = available_character_names(self)
        if not names:
            self._warn_once("team_state", "未找到可用的角色头像模板（characters.py 未注册或 assets/templates 缺 char_* 切片），跳过角色加载")
            return False, -1, 0
        matched: list[int] = []
        badge_hit: dict[int, bool] = {}
        slot_boxes: dict[int, object] = {}
        for index in range(TEAM_SIZE):
            box = self.char_box(index)
            if box is None:
                continue
            slot_boxes[index] = box
            remembered = (
                self._slot_char_memory[index]
                if index < len(self._slot_char_memory) else None
            )
            if not remembered:
                found = self.find_best_match_in_box(box, names, CHAR_MATCH_THRESHOLD)
                if found is None:
                    continue
                info = get_character_info(getattr(found, "name", None))
                if info is not None:
                    self._slot_char_memory[index] = info.canonical_name
            matched.append(index)
            badge_hit[index] = self._slot_badge_visible_for(index, box)
        if not matched:
            return False, -1, 0
        count = max(matched) + 1
        # 队伍槽位从 0..count-1 连续排布：中间槽位（如战斗中变暗的劳伦）即使尚未记住且当帧
        # 头像未命中，也必须纳入角标判定，否则切到该槽位后永远无法确认 current_index == index。
        active_slots = [i for i in range(count) if i in slot_boxes]
        for index in active_slots:
            if index not in badge_hit:
                badge_hit[index] = self._slot_badge_visible_for(index, slot_boxes[index])
        # 当前位：优先取没有数字键角标的槽位；若多槽位均低于阈值（或均命中），按角标匹配置信度
        # 最低者判为当前位（录像实测在场槽位稳定最低，消除原 candidates[0] 永远偏置 0 号位的问题）。
        # 2026-12-31：阵亡/力竭槽位（头像灰度 + 红弧）同样没有数字角标，先排除再选当前位，
        # 否则「当前位 + 阵亡槽位」两个无角标候选会按置信度随机决胜（2026-12-31 实机截图：
        # 1 号当前位 + 3 号阵亡槽位，3 号无角标）。
        downed_slots = set(self.get_downed_slots())
        candidates = [
            i for i in active_slots
            if not badge_hit.get(i, False) and i not in downed_slots
        ]
        if not candidates:
            candidates = [i for i in active_slots if i not in downed_slots]
        if not candidates:
            candidates = active_slots
        if len(candidates) == 1:
            current_index = candidates[0]
        else:
            scored = []
            for index in candidates:
                score = self._slot_badge_score_for(index, slot_boxes[index])
                if score is not None:
                    scored.append((score, index))
            if len(scored) == len(candidates):
                current_index = min(scored)[1]
            else:
                current_index = candidates[0]
        return True, current_index, count

    def _slot_badge_visible(self, box) -> bool:
        """该槽位左下数字键角标是否可见；角标模板缺失/读取失败时保守返回 False。"""
        feature_check = getattr(self, "feature_exists", None)
        if callable(feature_check):
            try:
                if not feature_check(PARTY_SLOT_BADGE_FEATURE):
                    return False
            except Exception:
                return False
        try:
            return self.find_one(
                PARTY_SLOT_BADGE_FEATURE, box=box, threshold=PARTY_SLOT_BADGE_THRESHOLD
            ) is not None
        except Exception as exc:
            self._warn_once("party_slot_badge", f"读取队伍槽位角标失败: {exc}")
            return False

    def _feature_available(self, name: str) -> bool:
        """该模板特征是否已加载；没有 feature_set 的离线桩返回 False。"""
        checker = getattr(self, "feature_exists", None)
        if not callable(checker):
            return False
        try:
            return bool(checker(name))
        except Exception:
            return False

    def _slot_badge_feature_for(self, index: int) -> str | None:
        feature = (
            PARTY_SLOT_BADGE_FEATURES[index]
            if 0 <= index < len(PARTY_SLOT_BADGE_FEATURES) else None
        )
        if feature and self._feature_available(feature):
            return feature
        if self._feature_available(PARTY_SLOT_BADGE_FEATURE):
            return PARTY_SLOT_BADGE_FEATURE
        return None

    def _slot_badge_score_for(self, index: int, box) -> float | None:
        """读取该槽位角标模板的原始最高置信度（不走稳健兜底），用于多候选消歧。"""
        feature = self._slot_badge_feature_for(index)
        if not feature:
            return None
        finder = getattr(self, "find_feature", None)
        if not callable(finder):
            return None
        try:
            boxes = finder(feature, box=box, threshold=0.01, limit=1, robust_fallback=False)
        except TypeError:
            try:
                boxes = finder(feature, box=box, threshold=0.01, limit=1)
            except Exception:
                return None
        except Exception:
            return None
        if not boxes:
            return None
        best = max(boxes, key=lambda b: float(getattr(b, "confidence", 0.0) or 0.0))
        return float(getattr(best, "confidence", 0.0) or 0.0)

    def _slot_badge_visible_for(self, index: int, box) -> bool:
        """优先用该槽位自己的数字角标模板（1/2/3/4），模板缺失时退回通用角标模板。"""
        feature = (
            PARTY_SLOT_BADGE_FEATURES[index]
            if 0 <= index < len(PARTY_SLOT_BADGE_FEATURES) else None
        )
        if feature and self._feature_available(feature):
            try:
                return self.find_one(
                    feature, box=box, threshold=PARTY_SLOT_BADGE_DIGIT_THRESHOLD
                ) is not None
            except Exception as exc:
                self._warn_once(
                    f"party_slot_badge_{index}", f"读取槽位 {index} 数字角标失败: {exc}"
                )
                return False
        return self._slot_badge_visible(box)

    def _switch_target_blocked(self, char: BaseChar) -> bool:
        """目标是否在切人失败后的屏蔽期内。"""
        until = self._switch_target_block_until.get(char.index, 0.0)
        if until <= 0:
            return False
        if time.time() >= until:
            self._switch_target_block_until.pop(char.index, None)
            return False
        return True

    def in_team(self) -> tuple[bool, int, int]:
        try:
            in_team, current_index, count = self.get_team_state()
            count = int(count or 0)
            current_index = int(current_index)
        except Exception as exc:
            self._log_warning(f"读取队伍状态失败: {exc}")
            return False, -1, 0
        if not in_team or count <= 0:
            return False, -1, 0
        count = min(count, TEAM_SIZE)
        if current_index >= count:
            current_index = -1
        return True, current_index, count

    def char_box(self, index: int):
        """第 index 个角色头像槽位的搜索框（按 1080p 队伍轮盘比例缩放到当前画面）。"""
        if 0 <= index < len(PARTY_SLOT_BOXES):
            x, y, w, h = PARTY_SLOT_BOXES[index]
            reference_width, reference_height = PARTY_SLOT_REFERENCE_SIZE
            return self.box_of_screen_scaled(
                reference_width, reference_height, x, y, x + w, y + h
            )
        return None

    def party_downed_readout_enabled(self) -> bool:
        """是否启用队伍轮盘阵亡读屏（头像灰度 + 外圈红弧）；默认开，关闭/无帧一律返回空集。"""
        return self._cfg_bool("Party Downed Readout", True)

    def get_downed_slots(self, frame=None) -> list[int]:
        """读当前帧队伍轮盘，返回判为阵亡/力竭（头像灰度 + 外圈红弧）的槽位下标列表。

        判据见 tasks/combat/party_state.py::slot_is_downed：只认「头像内盘低色度（呈灰度）
        且槽位框右半有饱和红色竖弧」同时成立的槽位；无帧/读屏关闭/读屏异常返回 []（保守不跳过）。
        """
        if not self.party_downed_readout_enabled():
            return []
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return []
        boxes = [self.char_box(index) for index in range(TEAM_SIZE)]
        try:
            return _downed_slot_indices(frame, boxes)
        except Exception as exc:  # noqa: BLE001 - 单帧读屏异常不能打断战斗
            self._log_debug(f"队伍阵亡读屏失败（忽略）: {exc}")
            return []

    def is_char_downed(self, index: int, frame=None) -> bool:
        """指定槽位角色是否判为阵亡/力竭（头像灰度 + 外圈红弧）；非法 index 返回 False。"""
        if not isinstance(index, int) or index < 0 or index >= TEAM_SIZE:
            return False
        return index in self.get_downed_slots(frame)

    def switch_gauge_readout_enabled(self) -> bool:
        """是否启用反应釜「奇袭就绪」切换槽读屏；默认开，关闭/无帧时回退 0.0。"""
        return self._cfg_bool("Switch Gauge Readout", True)

    def inspect_switch_gauge(self, frame=None) -> CauldronGaugeState | None:
        """分析战斗帧左下轮盘中心反应釜状态；关闭/无帧返回 None。"""
        if not self.switch_gauge_readout_enabled():
            return None
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return None
        try:
            return _inspect_switch_gauge(frame)
        except Exception as exc:  # noqa: BLE001 - 单帧读数异常不能打断战斗
            self._log_debug(f"反应釜奇袭读屏失败（忽略）: {exc}")
            return None

    def get_switch_gauge(self) -> float:
        """当前角色切换槽（奇袭反应釜）：0.0=未满/未知，1.0=满格金色（可触发奇袭）。"""
        state = self.inspect_switch_gauge()
        if state is None:
            return 0.0
        return float(state.gauge)

    def is_switch_gauge_full(self) -> bool:
        return self.get_switch_gauge() >= GAUGE_FULL_EPSILON

    def _assumed_actions(self) -> set[str]:
        raw = self._cfg("Assumed Actions", DEFAULT_ASSUMED_ACTIONS)
        actions = {part.strip().lower() for part in re.split(r"[,，\s]+", str(raw or "")) if part.strip()}
        # 2026-12-19：处决 F 改为「识别到提示才按」；旧配置 Assumed Actions 里残留的 execute 不再盲发
        actions.discard("execute")
        return actions

    def _action_cooldown_elapsed(self, name: str) -> bool:
        """该动作距离上次发键是否已超过 Assumed Action Cooldown（下限 0.05s 防连按）。"""
        last = self._blind_action_sent_at.get(name, 0.0)
        if last <= 0:
            return True
        cooldown = max(0.05, self._cfg_float("Assumed Action Cooldown", DEFAULT_ASSUMED_ACTION_COOLDOWN))
        return (time.time() - last) >= cooldown

    def hud_skill_readout_enabled(self) -> bool:
        """是否启用战斗 HUD 状态读屏（E/Q 冷却、护盾、灰姑娘淬火态）；默认开，无帧/无锚点自动退回盲发。"""
        return self._cfg_bool("HUD Skill Readout", True)

    def inspect_combat_hud(self, frame=None, *, fresh: bool = False) -> CombatHudState | None:
        """分析战斗帧的 E/Q 冷却、血条金色护盾与灰姑娘淬火态；关闭/无帧/无 [Q] 锚点返回 None。

        fresh=True 时先经 _grab_flash_frame()（优先 next_frame()）抓一张新帧再分析，不复用
        task.frame 上一次捕获的缓存帧：读屏滞后时旧画面会把 Q 的三态读成发键前状态，灰姑娘
        二段 Q 可能因此空开大或提前退淬火。
        """
        if not self.hud_skill_readout_enabled():
            return None
        if frame is None and fresh:
            frame = self._grab_flash_frame()
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return None
        try:
            return _inspect_combat_hud(frame)
        except Exception as exc:  # noqa: BLE001 - 单帧异常不能打断战斗
            self._log_debug(f"战斗 HUD 状态读屏失败（忽略）: {exc}")
            return None

    def get_hud_skill_ready(self, frame=None, *, fresh: bool = False) -> bool | None:
        """读屏判断右下 E 技能是否就绪（True=亮起可用，False=暗化/冷却，None=未识别）。"""
        state = self.inspect_combat_hud(frame, fresh=fresh)
        return None if state is None else state.skill_ready

    def get_hud_ultimate_state(self, frame=None, *, fresh: bool = False) -> str | None:
        """读屏判断右下 Q 状态（'ready' / 'quenched' / 'cooldown' / None）。"""
        state = self.inspect_combat_hud(frame, fresh=fresh)
        return None if state is None else state.ultimate_state

    def is_cinderella_quenched(self, frame=None, *, fresh: bool = False) -> bool | None:
        """读屏判断灰姑娘是否处于淬火态（Q 图标为马车 + 金色长枪条；未识别返回 None）。"""
        state = self.inspect_combat_hud(frame, fresh=fresh)
        return None if state is None else state.cinderella_quenched

    def has_player_shield(self, frame=None, *, fresh: bool = False) -> bool | None:
        """读屏判断玩家血条是否存在金色护盾层（库拉蒂等护盾；未识别返回 None）。"""
        state = self.inspect_combat_hud(frame, fresh=fresh)
        return None if state is None else state.has_shield

    def flash_interrupt_count(self, actions: tuple[str, ...] = ("dodge",)) -> int:
        """返回本场战斗迄今触发指定闪光反应（默认红光 Shift 闪避）的累计次数，用于检测动作被打断。"""
        counts = getattr(self, "_flash_reaction_counts", None)
        if not isinstance(counts, dict):
            return 0
        return sum(int(counts.get(str(act).strip().lower(), 0)) for act in actions)

    def flash_recovery_seconds(self, action: str) -> float:
        """返回指定闪光反应（dodge/parry）的后摇保护窗时长（秒）；0 表示关闭。"""
        name = str(action or "").strip().lower()
        if name == "dodge":
            return max(0.0, self._cfg_float("Dodge Recovery Seconds", DEFAULT_DODGE_RECOVERY_SECONDS))
        if name == "parry":
            return max(0.0, self._cfg_float("Parry Recovery Seconds", DEFAULT_PARRY_RECOVERY_SECONDS))
        return 0.0

    def flash_recovery_remaining(self, actions: tuple[str, ...] = ("dodge", "parry")) -> float:
        """返回当前仍需等待的闪避/化解后摇保护窗剩余时长（秒）。"""
        last_at = getattr(self, "_last_flash_reaction_at", None)
        if not isinstance(last_at, dict) or not last_at:
            return 0.0
        now = time.time()
        remaining = 0.0
        for act in actions:
            name = str(act).strip().lower()
            ts = float(last_at.get(name, 0.0) or 0.0)
            if ts <= 0.0:
                continue
            rec = self.flash_recovery_seconds(name)
            if rec <= 0.0:
                continue
            left = ts + rec - now
            if left > remaining:
                remaining = left
        return remaining

    def wait_for_flash_recovery(self, actions: tuple[str, ...] = ("dodge", "parry")) -> float:
        """若刚触发闪避/化解且仍在后摇保护窗内，经 combat_sleep 等待结束（期间保持 30fps 闪光轮询）。

        实际等待时长记入 ``freeze_durations``（freeze_time=0），不白扣角色站场时间。
        连闪触发新后摇时会继续顺延等待，但总等待受 ``FLASH_RECOVERY_MAX_WAIT_SECONDS`` 上限保护。
        """
        remaining = self.flash_recovery_remaining(actions)
        if remaining <= 0.0:
            return 0.0
        wait_start = time.time()
        max_wait = max(
            FLASH_RECOVERY_MAX_WAIT_SECONDS,
            max((self.flash_recovery_seconds(a) for a in actions), default=0.0),
        )
        deadline = wait_start + max_wait
        while remaining > 0.0:
            budget = deadline - time.time()
            if budget <= 0.0:
                break
            step = min(remaining, budget)
            self._log_debug(f"闪避/化解后摇保护窗等待 {step:.3f}s（保持闪光轮询）")
            self.combat_sleep(step)
            remaining = self.flash_recovery_remaining(actions)
        waited = max(0.0, time.time() - wait_start)
        if waited > 0.0:
            self.add_freeze_duration(wait_start, waited, freeze_time=0.0)
        return waited

    def hud_action_confirmed_used(
        self, action: str, initial_ult_state: str | None = None, frame=None
    ) -> bool | None:
        """用战斗 HUD 读屏确认 E/Q 是否已实际生效进入 CD/状态切换。

        - ``skill``：E 暗化/冷却返回 True；仍亮起返回 False（疑似被吞）；无锚点/关闭返回 None。
        - ``ultimate``：记录发键前状态 ``initial_ult_state``，避免灰姑娘一段 Q→淬火态（quenched）
          被误判为未生效而连按退出淬火；状态发生跃迁或进入 cooldown 返回 True，状态未变返回 False，
          无锚点/关闭返回 None。
        - frame 传入发键后捕获的新帧时按该帧判读（BaseChar._press_action 每轮先取新帧再确认，
          不拿发键前的缓存帧当结果）；不传则沿用当前缓存帧。
        """
        name = str(action or "").strip().lower()
        if name == "skill":
            ready = self.get_hud_skill_ready(frame)
            if ready is None:
                return None
            return not bool(ready)
        if name == "ultimate":
            state = self.get_hud_ultimate_state(frame)
            if state is None:
                return None
            if initial_ult_state in ("ready", "quenched"):
                return state != initial_ult_state
            return state == ULTIMATE_STATE_COOLDOWN
        return None

    def action_available(self, action: str, char: BaseChar | None = None) -> bool:
        """动作是否可用。

        - skill/ultimate：按配置「Assumed Actions」（默认 skill,ultimate）+ 发键冷却判定；
          当当前帧可识别到 [Q] 锚点（hud_state）时，若 E 图标暗化/冷却则返回 False，
          若 Q 处于数字冷却或充能暗态（ultimate_state == 'cooldown'）则返回 False；
          无帧/大招动画遮挡时自动退回盲发。
        - execute：2026-12-19 起取消盲发（旧配置 Assumed Actions 里写了 execute 也忽略），
          必须当前帧识别到处决提示（is_execute_prompt_visible）且发键冷却结束才返回 True；
          提示读屏关闭/未识别到提示时不按 F，避免 F 兼交互键误触。
        - parry/extra 等其余动作仍返回 False（parry 只由闪光判定触发）。
        """
        name = str(action or "").strip().lower()
        if name == "execute":
            return self._action_cooldown_elapsed(name) and self.is_execute_prompt_visible()
        if name not in self._assumed_actions():
            return False
        if not self._action_cooldown_elapsed(name):
            return False
        if name == "skill":
            if self.get_hud_skill_ready() is False:
                return False
        elif name == "ultimate":
            if self.get_hud_ultimate_state() == ULTIMATE_STATE_COOLDOWN:
                return False
        return True

    def use_ultimate(self) -> bool:
        return cfg_bool(self.config, "释放终结技（大招）", "Use Ultimate", True)

    def quickswap_enabled(self) -> bool:
        """是否启用高上限合轴连招（默认开；关闭时退回保守非合轴输出节奏）。"""
        return cfg_bool(self.config, "合轴模式", "Quickswap Mode", True)

    def find_char(
        self,
        target,
        *,
        exclude: BaseChar | None = None,
        require_switchable: bool = True,
    ) -> BaseChar | None:
        """按角色类、类名或模板规范名（如 'char_cinderella'）在当前队伍中查找协同队友。"""
        if require_switchable and self._switch_backoff_active():
            return None
        downed_slots = set(self.get_downed_slots()) if require_switchable else set()
        for char in getattr(self, "chars", []):
            if char is None or char is exclude:
                continue
            matched = False
            if isinstance(target, type):
                matched = isinstance(char, target)
            elif isinstance(target, tuple) and all(isinstance(item, type) for item in target):
                matched = isinstance(char, target)
            elif isinstance(target, str):
                matched = char.char_name == target or char.name == target
            if not matched:
                continue
            if require_switchable:
                if char.index in downed_slots:
                    continue
                if self._switch_target_blocked(char):
                    continue
                if char.get_switch_priority(current_char=exclude, has_intro=False) <= SwitchPriority.NO:
                    continue
            return char
        return None

    # ---------------- 热键 ----------------

    def load_hotkey(self, force: bool = False) -> dict:
        if self.key_config is not None and not force:
            return self.key_config
        raw = None
        getter = getattr(self, "get_global_config", None)
        if callable(getter):
            for option_name in (COMBAT_HOTKEY_NAME, LEGACY_COMBAT_HOTKEY_NAME):
                try:
                    raw = getter(option_name)
                except Exception:
                    raw = None
                if raw:
                    break
        merged = dict(DEFAULT_HOTKEYS)
        if raw:
            raw_dict = dict(raw)
            for ui_key, internal_key in HOTKEY_UI_TO_INTERNAL:
                val = raw_dict.get(ui_key)
                if val is None or not str(val).strip():
                    val = raw_dict.get(internal_key)
                if val is not None and str(val).strip():
                    merged[internal_key] = val
            for key in ("Extra Key", "Lock Key"):
                val = raw_dict.get(key)
                if val is not None and str(val).strip():
                    merged[key] = val
        self.key_config = merged
        return self.key_config

    def get_action_key(self, action: str) -> str | None:
        key_name = ACTION_KEY_NAMES.get(action)
        if not key_name:
            return None
        key = self.load_hotkey().get(key_name)
        if key is None or not str(key).strip():
            return None
        return str(key)

    def get_switch_key(self, index: int) -> str | None:
        raw = self.load_hotkey().get("Switch Keys", "1,2,3,4")
        if isinstance(raw, (list, tuple)):
            parts = [str(part).strip() for part in raw if str(part).strip()]
        else:
            parts = [part.strip() for part in re.split(r"[,，\s]+", str(raw)) if part.strip()]
        if 0 <= index < len(parts):
            return parts[index]
        return None

    def send_hotkey(self, key: str):
        """按键热键按键盘发送，鼠标键（right/middle/left 等）按鼠标单击发送。"""
        text = str(key).strip()
        if text.lower() in MOUSE_BUTTON_KEYS:
            self.click(-1, -1, key=text.lower())
        else:
            self.send_key(text)

    def _mark_action_sent(self, action: str):
        """记录动作发键时间：盲发动作与处决 F 的 Assumed Action Cooldown 都从这里起算。"""
        self._blind_action_sent_at[str(action or "").strip().lower()] = time.time()

    def send_action_key(self, action: str, char: BaseChar | None = None) -> bool:
        key = self.get_action_key(action)
        if key is None:
            self._warn_once(f"action_key_{action}", f"Combat Hotkey 缺少 {action} 的按键配置")
            return False
        name = str(action or "").strip().lower()
        if name in FLASH_RECOVERY_GUARDED_ACTIONS:
            self.wait_for_flash_recovery()
        self.send_hotkey(key)
        self._mark_action_sent(action)
        return True

    def hold_action_key(self, action: str, duration: float, char: BaseChar | None = None) -> bool:
        """按住一个动作键 duration 秒（用于长按 E 战技等）。

        键盘键走 send_key_down → combat_sleep(duration, stop_on_interrupt=...)（~30fps 轮询闪光，
        途中触发闪避/化解立刻提前松开避免空按）→ finally send_key_up
        （离线桩缺少 down/up 时回退 send_key(down_time=...)）；鼠标键不支持长按，退回点按 send_hotkey()。
        缺按键配置时不发键并返回 False（与 send_action_key 一致）。
        """
        self._last_hold_interrupted = False
        key = self.get_action_key(action)
        if key is None:
            self._warn_once(f"action_key_{action}", f"Combat Hotkey 缺少 {action} 的按键配置")
            return False
        name = str(action or "").strip().lower()
        if name in FLASH_RECOVERY_GUARDED_ACTIONS:
            self.wait_for_flash_recovery()
        text = str(key).strip()
        seconds = max(0.0, float(duration))
        if text.lower() in MOUSE_BUTTON_KEYS:
            self.send_hotkey(text)
            self._mark_action_sent(action)
            return True
        down = getattr(self, "send_key_down", None)
        up = getattr(self, "send_key_up", None)
        if not (callable(down) and callable(up)):
            # 离线桩没有 down/up：退回 ok-script 的 send_key(down_time=...)
            self.send_key(text, down_time=seconds)
            self._mark_action_sent(action)
            return True
        # 长按期间不能整段阻塞：否则 0.9~1.2s 的长按 E 完全看不到红黄闪光。
        # 按下 → combat_sleep(duration)（~30fps 取帧检测闪光；触发化解/闪避立即提前松开）→ finally 松开。
        interrupt_actions = ("dodge", "parry")
        before = self.flash_interrupt_count(interrupt_actions)
        interrupted = False
        self.send_key_down(text)
        self._mark_action_sent(action)
        try:
            try:
                stopped = bool(
                    self.combat_sleep(seconds, stop_on_interrupt=interrupt_actions)
                )
            except TypeError:
                self.combat_sleep(seconds)
                stopped = False
            interrupted = bool(
                stopped or self.flash_interrupt_count(interrupt_actions) > before
            )
        finally:
            self.send_key_up(text)
        self._last_hold_interrupted = interrupted
        if interrupted:
            self._log_info(f"长按 {action} 期间触发闪光化解/闪避，提前松开按键避免空按")
        return True

    def press_switch(self, index: int) -> bool:
        key = self.get_switch_key(index)
        if key is None:
            self._warn_once(f"switch_key_{index}", f"Combat Hotkey 缺少第 {index + 1} 个切换键配置")
            return False
        self.send_hotkey(key)
        return True

    # ---------------- 红黄闪光反应 ----------------

    def flash_reaction_enabled(self) -> bool:
        return cfg_bool(self.config, "红黄闪光化解/闪避", "React to Flash", True)

    def flash_audio_enabled(self) -> bool:
        return cfg_bool(self.config, "闪光提示音辅助", "React to Flash Audio", True)

    def _flash_audio_templates(self) -> dict[str, str]:
        """解析黄/红提示音参考 WAV：支持绝对路径与相对项目根目录/当前目录路径；缺失则跳过。"""
        root = Path(__file__).resolve().parents[2]
        templates: dict[str, str] = {}
        missing: list[str] = []
        for kind, key, default in (
            (KIND_YELLOW, "Flash Audio Yellow Template", DEFAULT_FLASH_AUDIO_YELLOW_TEMPLATE),
            (KIND_RED, "Flash Audio Red Template", DEFAULT_FLASH_AUDIO_RED_TEMPLATE),
        ):
            raw = str(self._cfg(key, default) or "").strip()
            if not raw:
                continue
            candidate = Path(raw)
            if not candidate.is_absolute():
                rooted = root / candidate
                if rooted.exists() or not candidate.exists():
                    candidate = rooted
            if candidate.is_file():
                templates[kind] = str(candidate)
            else:
                missing.append(f"{kind}={raw}")
        if missing and templates:
            self._warn_once(
                "flash_audio_templates_partial",
                f"部分闪光提示音参考样本缺失: {', '.join(missing)}；缺失颜色仅用画面判定",
            )
        return templates

    def _flash_audio_process_name(self) -> str:
        # 进程名归全局设置页「游戏安装」（兼容旧 Game Install）；任务配置不再持有（同 tasks/launcher.py 口径）
        return game_env.game_exe(self)

    def _flash_polling_enabled(self) -> bool:
        return bool(
            self.flash_reaction_enabled()
            or (self.flash_audio_enabled() and self._flash_audio_monitor is not None)
        )

    def _start_flash_audio(self):
        """进入战斗回合时启动 WASAPI 进程回环音频识别；任何不可用只告警一次并退回纯视觉。"""
        if not self.flash_audio_enabled() or self._flash_audio_monitor is not None:
            return
        try:
            hwnd = int(self._window_handle() or 0)
        except Exception:
            hwnd = 0
        if not hwnd:
            self._log_debug("无游戏窗口句柄，跳过闪光音频采集启动")
            return
        templates = self._flash_audio_templates()
        if not templates:
            self._warn_once(
                "flash_audio_templates",
                "未找到闪光提示音参考样本（Flash Audio Yellow/Red Template）；"
                "声音识别未启用，仅用画面闪光判定",
            )
            return
        try:
            from tasks.combat.flash_audio import FlashAudioMonitor
        except Exception as exc:  # noqa: BLE001 - 音频模块缺失不能打断战斗
            self._warn_once("flash_audio_import", f"加载闪光音频识别模块失败，仅用画面判定: {exc}")
            return
        try:
            pitch_ratios = {
                kind: DEFAULT_FLASH_AUDIO_PITCH_RATIOS[kind]
                for kind in templates
                if kind in DEFAULT_FLASH_AUDIO_PITCH_RATIOS
            } or None
            monitor = FlashAudioMonitor(
                templates=templates,
                process_name=self._flash_audio_process_name(),
                hwnd=hwnd,
                exe_path_prefix=game_env.install_root(self) or None,
                sample_rate=DEFAULT_FLASH_AUDIO_SAMPLE_RATE,
                threshold=self._cfg_float("Flash Audio Threshold", DEFAULT_FLASH_AUDIO_THRESHOLD),
                cooldown_seconds=self._cfg_float("Flash Audio Cooldown", DEFAULT_FLASH_AUDIO_COOLDOWN),
                window_seconds=DEFAULT_FLASH_AUDIO_WINDOW_SECONDS,
                hop_seconds=DEFAULT_FLASH_AUDIO_HOP_SECONDS,
                bandpass=DEFAULT_FLASH_AUDIO_BANDPASS,
                pitch_ratios=pitch_ratios,
                spectral_fallback=False,
            )
        except Exception as exc:  # noqa: BLE001
            self._warn_once("flash_audio_init", f"初始化闪光音频识别失败，仅用画面判定: {exc}")
            return
        if not getattr(monitor, "available", False):
            reason = getattr(monitor, "reason", "") or getattr(monitor, "error", "") or "不可用"
            self._warn_once("flash_audio_unavailable", f"闪光音频采集不可用，仅用画面判定: {reason}")
            self._stop_monitor_quietly(monitor)
            return
        reason = ""
        try:
            started = bool(monitor.start())
        except Exception as exc:  # noqa: BLE001
            started = False
            reason = f"{type(exc).__name__}: {exc}"
        if not started:
            reason = reason or getattr(monitor, "reason", "") or "启动失败"
            self._warn_once("flash_audio_start", f"闪光音频采集启动失败，仅用画面判定: {reason}")
            self._stop_monitor_quietly(monitor)
            return
        self._flash_audio_monitor = monitor
        self._flash_audio_error = ""
        self._log_info(
            f"闪光音频识别已启动: 进程={self._flash_audio_process_name()} 模板={sorted(templates)}"
        )

    def _stop_monitor_quietly(self, monitor):
        try:
            monitor.stop()
        except Exception as exc:  # noqa: BLE001
            self._log_debug(f"停止闪光音频采集失败: {exc}")

    def _stop_flash_audio(self):
        monitor = self._flash_audio_monitor
        self._flash_audio_monitor = None
        if monitor is not None:
            self._stop_monitor_quietly(monitor)

    def _flash_action_cooldown(self) -> float:
        try:
            return max(0.05, float(self._cfg("Flash Action Cooldown", DEFAULT_FLASH_ACTION_COOLDOWN)))
        except (TypeError, ValueError):
            return DEFAULT_FLASH_ACTION_COOLDOWN

    def _trigger_flash_action(self, kind: str, source: str, detail: str = "") -> str | None:
        """统一触发黄光右键化解 / 红光 Shift 闪避：视觉与声音同 kind 共用冷却，防止重复按键。"""
        if kind == KIND_YELLOW:
            action, label, word = "parry", "右键化解", "黄光"
        elif kind == KIND_RED:
            action, label, word = "dodge", "Shift 闪避", "红光"
        else:
            return None
        now = time.time()
        last = self._flash_last_action_at.get(kind, 0.0)
        if last > 0 and now - last < self._flash_action_cooldown():
            self._log_debug(f"闪光反应冷却中忽略重复命中: {kind} ({source})")
            return None
        self._flash_last_action_at[kind] = now
        self._flash_hit_count += 1
        if source == "audio":
            self._flash_audio_hits += 1
        counts = getattr(self, "_flash_reaction_counts", None)
        if isinstance(counts, dict):
            counts[action] = int(counts.get(action, 0)) + 1
        last_at = getattr(self, "_last_flash_reaction_at", None)
        if isinstance(last_at, dict):
            last_at[action] = now
        suffix = f" ({source}{detail})" if detail else f" ({source})"
        self._log_info(f"检测到{word}{suffix} → {label}")
        self.send_action_key(action)
        return kind

    def _current_frame(self):
        """取当前帧：ok-script 的 task.frame 是 property（返回 ndarray），兼容可调用 getter。"""
        try:
            value = getattr(self, "frame", None)
        except Exception:  # noqa: BLE001 - 无 frame 属性的 FakeTask / 取帧失败都按无帧处理
            value = None
        if callable(value):
            try:
                value = value()
            except Exception:  # noqa: BLE001
                value = None
        return value

    def detect_combat_flash(self, frame=None):
        """逐帧检测红/黄光闪光；frame 不传时取当前帧（self.frame）。"""
        if frame is None:
            frame = self._current_frame()
        if frame is None:
            return None
        try:
            return self.flash_detector.detect(frame)
        except Exception as exc:  # noqa: BLE001 - 单帧坏数据不能打断战斗循环
            self._warn_once("flash_detect_failed", f"红黄闪光检测失败: {exc}")
            return None

    def react_to_flash(self, frame=None) -> str | None:
        """黄光 → 右键「化解」，红光 → Shift「闪避」；返回命中的 kind 或 None。"""
        detection = self.detect_combat_flash(frame)
        if detection is None:
            return None
        if detection.kind == KIND_YELLOW:
            detail = (
                f" total={detection.yellow.total} row_cov={detection.yellow.row_cov:.2f} "
                f"col_cov={detection.yellow.col_cov:.2f}"
            )
            return self._trigger_flash_action(KIND_YELLOW, "visual", detail)
        if detection.kind == KIND_RED:
            detail = (
                f" total={detection.red.total} row_cov={detection.red.row_cov:.2f} "
                f"col_cov={detection.red.col_cov:.2f}"
            )
            return self._trigger_flash_action(KIND_RED, "visual", detail)
        return None

    def poll_flash_audio(self) -> str | None:
        """取音频线程已检测到的黄/红提示音事件并触发化解/闪避；非黄红事件忽略。"""
        monitor = self._flash_audio_monitor
        if monitor is None:
            return None
        try:
            kinds = monitor.poll_nowait() or []
        except Exception as exc:  # noqa: BLE001 - 音频读取失败不能打断战斗
            self._warn_once("flash_audio_poll", f"读取闪光音频命中失败（忽略）: {exc}")
            return None
        result = None
        for kind in kinds:
            normalized = str(kind or "").strip().lower()
            if normalized not in (KIND_YELLOW, KIND_RED):
                self._log_debug(f"忽略非黄/红提示音音频事件: {kind!r}")
                continue
            hit = self._trigger_flash_action(normalized, "audio")
            if hit and result is None:
                result = hit
        return result

    def _flash_diag_interval(self) -> float:
        try:
            value = float(self._cfg("Flash Diagnostic Seconds", FLASH_DIAG_INTERVAL))
        except (TypeError, ValueError):
            value = FLASH_DIAG_INTERVAL
        return max(0.0, value)

    def _record_flash_metrics(self):
        """记录最近一帧原始指标峰值（检测器暴露 last_metrics 时）；用于复盘阈值/排除区。"""
        metrics = getattr(self.flash_detector, "last_metrics", None)
        if metrics is None:
            return
        red = getattr(metrics, "red", None)
        yellow = getattr(metrics, "yellow", None)
        if red is not None:
            self._flash_peak_red_total = max(self._flash_peak_red_total, int(red.total))
        if yellow is not None:
            self._flash_peak_yellow_total = max(self._flash_peak_yellow_total, int(yellow.total))

    def _maybe_log_flash_diagnostics(self):
        interval = self._flash_diag_interval()
        if interval <= 0:
            return
        now = time.time()
        if not self._flash_diag_last_at:
            self._flash_diag_last_at = now
            self._flash_poll_window = 0
            return
        if now - self._flash_diag_last_at < interval:
            return
        polls = self._flash_poll_window
        self._flash_poll_window = 0
        self._flash_diag_last_at = now
        if polls <= 0:
            return
        self._log_info(
            f"[FLASH] 轮询诊断: {interval:.0f}s 内 {polls} 帧 ({polls / interval:.1f}fps), "
            f"累计 {self._flash_poll_count} 帧, 命中 {self._flash_hit_count} 次 "
            f"(音频 {self._flash_audio_hits} 次), "
            f"峰值 yellow_total={self._flash_peak_yellow_total} red_total={self._flash_peak_red_total}"
        )
        self._flash_peak_yellow_total = 0
        self._flash_peak_red_total = 0

    def _grab_flash_frame(self):
        """取一张新帧用于闪光检测：优先 next_frame()，退路是当前缓存帧。"""
        next_frame = getattr(self, "next_frame", None)
        if callable(next_frame):
            try:
                frame = next_frame()
            except TaskDisabledException:
                raise
            except Exception as exc:  # noqa: BLE001 - 取帧失败退回缓存帧
                self._log_debug(f"闪光检测取帧失败: {exc}")
                frame = None
            if frame is not None:
                return frame
        return self._current_frame()

    def poll_flash(self, frame=None) -> str | None:
        """取最新一帧做红黄闪光检测（视觉）并读取声音识别事件，立即反应；关闭 / 无帧返回 None。

        自动战斗主循环与角色轴等待（BaseChar.sleep → combat_sleep）默认反复调用它，
        约 30fps 逐帧轮询（FLASH_POLL_INTERVAL），抓 0.10~0.13s 的红黄闪光窗口；
        声音识别作为并行通道，画面看不到闪光（视角/遮挡/特效）时也能按键。
        """
        want_visual = self.flash_reaction_enabled()
        want_audio = self._flash_audio_monitor is not None
        if not want_visual and not want_audio:
            return None
        result = None
        if want_visual:
            if frame is None:
                frame = self._grab_flash_frame()
            if frame is not None:
                self._flash_poll_count += 1
                self._flash_poll_window += 1
                result = self.react_to_flash(frame)
                self._record_flash_metrics()
                self._maybe_log_flash_diagnostics()
        if want_audio:
            audio_result = self.poll_flash_audio()
            if result is None:
                result = audio_result
        return result

    def get_execute_handoff_target(self, current_char: BaseChar | None) -> BaseChar | None:
        """非主 C 在场时返回可立刻接手处决的已知主 C；当前已是主 C 或无可用主 C 时返回 None。"""
        if current_char is None or current_char.is_main_dps or self._switch_backoff_active():
            return None
        downed_slots = set(self.get_downed_slots())
        candidates = []
        for char in self.chars:
            if char is None or char is current_char or not char.is_main_dps:
                continue
            if char.char_name is None:
                continue
            if char.index in downed_slots:
                continue
            if self._switch_target_blocked(char):
                continue
            if char.get_switch_priority(current_char=current_char, has_intro=False) <= SwitchPriority.NO:
                continue
            candidates.append(char)
        if not candidates:
            return None
        return self._oldest_switch_target(candidates)

    def check_execute_handoff(self, current_char: BaseChar | None = None, *, force: bool = False) -> None:
        """非主 C 在场检测到处决提示时立即中断当前填充动作并切主 C（节流防拖慢 30fps 闪光轮询）。"""
        if getattr(self, "_switching_char", False):
            return
        performing = getattr(self, "_performing_char", None)
        if performing is None:
            return
        if current_char is not None and current_char is not performing:
            return
        target = self.get_execute_handoff_target(performing)
        if target is None:
            return
        now = time.monotonic()
        if not force and now - getattr(self, "_last_execute_handoff_poll", 0.0) < EXECUTE_HANDOFF_POLL_INTERVAL:
            return
        self._last_execute_handoff_poll = now
        if self.action_available("execute", performing):
            raise ExecuteHandoffException(target)

    def combat_sleep(
        self,
        seconds: float,
        *,
        stop_on_interrupt: tuple[str, ...] | None = None,
    ) -> bool:
        """角色轴等待：睡眠期间按 FLASH_POLL_INTERVAL 取新帧检测红黄闪光，并节流检测处决切主 C。

        角色轴所有 ``self.sleep()`` 都走这里；关闭闪光反应时退化为普通 sleep()（仍检查处决切主 C）。
        传入 ``stop_on_interrupt``（如 ``("dodge", "parry")``）时，一旦等待期间触发对应闪光反应
        就立即返回 True（提前结束蓄力/长按），正常等待结束返回 False。
        """
        interrupt_before = (
            self.flash_interrupt_count(stop_on_interrupt) if stop_on_interrupt else 0
        )
        remaining = max(0.0, float(seconds))
        if remaining <= 0:
            self.check_execute_handoff()
            return bool(
                stop_on_interrupt
                and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before
            )
        if not self._flash_polling_enabled():
            if self.get_execute_handoff_target(getattr(self, "_performing_char", None)) is None:
                self.sleep(remaining)
                return bool(
                    stop_on_interrupt
                    and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before
                )
            deadline = time.monotonic() + remaining
            while True:
                self.check_execute_handoff()
                if stop_on_interrupt and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before:
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.sleep(min(EXECUTE_HANDOFF_POLL_INTERVAL, left))
            return bool(
                stop_on_interrupt
                and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before
            )
        deadline = time.monotonic() + remaining
        while True:
            started = time.monotonic()
            self.poll_flash()
            if stop_on_interrupt and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before:
                return True
            self.check_execute_handoff()
            left = deadline - time.monotonic()
            if left <= 0:
                break
            spent = time.monotonic() - started
            # 检测本身耗时也计入 30fps 周期；检测比周期慢时不 sleep，立刻取下一帧
            self.sleep(min(max(0.0, FLASH_POLL_INTERVAL - spent), left))
        return bool(
            stop_on_interrupt
            and self.flash_interrupt_count(stop_on_interrupt) > interrupt_before
        )

    # ---------------- freeze 感知计时 ----------------

    def add_freeze_duration(self, start: float, duration: float = -1.0, freeze_time: float = 0.1):
        if duration < 0:
            duration = time.time() - start
        if start > 0 and duration > freeze_time:
            current = time.time()
            self.freeze_durations = [item for item in self.freeze_durations if item[0] > current - 60]
            self.freeze_durations.append((start, duration, freeze_time))

    def time_elapsed_accounting_for_freeze(self, start: float, intro_motion_freeze: bool = False) -> float:
        if start < 0:
            return 10000.0
        to_minus = 0.0
        for freeze_start, duration, freeze_time in list(self.freeze_durations):
            if start < freeze_start:
                if intro_motion_freeze:
                    if freeze_time == -100:
                        freeze_time = 0
                elif freeze_time == -100:
                    continue
                to_minus += duration - freeze_time
        return time.time() - start - to_minus

    # ---------------- 角色加载 ----------------

    @staticmethod
    def _char_identity(chars) -> tuple:
        return tuple((char.char_name, char.name) if char is not None else None for char in chars)

    def seed_team_memory(self) -> int:
        """在非战斗画面（主世界/进本前）把能认出的槽位头像记进记忆，返回记住的槽位数。

        战斗中头像变暗（劳伦 0.48~0.59）或切人高亮变化会导致模板匹配丢人；进本前先采一次
        稳定画面，战斗中识别失败时按槽位沿用这里的角色类，而不是回落成通用 BaseChar。
        """
        names = available_character_names(self)
        if not names:
            return 0
        remembered = 0
        for index in range(TEAM_SIZE):
            box = self.char_box(index)
            if box is None:
                continue
            try:
                found = self.find_best_match_in_box(box, names, CHAR_MATCH_THRESHOLD)
            except Exception:
                found = None
            if found is None:
                continue
            info = get_character_info(getattr(found, "name", None))
            if info is not None:
                self._slot_char_memory[index] = info.canonical_name
                remembered += 1
        if remembered:
            self._log_debug(f"队伍头像记忆已更新: {remembered} 个槽位")
        return remembered

    def load_chars(self) -> bool:
        in_team, current_index, count = self.in_team()
        if not in_team or count <= 0:
            return False
        previous_identity = self._char_identity(self.chars)
        old_chars = list(self.chars)
        new_chars: list[BaseChar | None] = [None] * TEAM_SIZE
        for index in range(min(count, TEAM_SIZE)):
            old = old_chars[index] if index < len(old_chars) else None
            fallback = self._slot_char_memory[index] if index < len(self._slot_char_memory) else None
            # 槽位角色已知后不再重复匹配头像（战斗内不会换人）；只有未知槽位才读模板
            box = None if fallback else self.char_box(index)
            char = get_char_by_pos(self, box, index, old, fallback_name=fallback)
            if char is not None:
                name = getattr(char, "char_name", None)
                recorded = self._char_switch_in_history.get(name) if name else None
                if recorded is not None and recorded > char.last_switch_in_time:
                    char.last_switch_in_time = recorded
                buff_recorded = self._char_buff_history.get(name) if name else None
                if buff_recorded is not None and buff_recorded > char.last_buff_time:
                    char.last_buff_time = buff_recorded
            new_chars[index] = char
        self.chars = new_chars
        apply_team_char_classes(self, self.chars, root=self.custom_team_root)
        # 队伍已有已知主 C（如侦探）时，未识别出的槽位兜底 BaseChar 不得冒充第二主 C 抢占站场
        # （2026-12-23 实机：劳伦头像未命中变成 BaseChar(MainDps)，辅助每次回主 C 都切给劳伦硬站 6s）。
        has_known_main_dps = any(
            char is not None and char.char_name is not None and char.is_main_dps
            for char in self.chars
        )
        for char in self.chars:
            if char is not None:
                char.reset_state()
                if has_known_main_dps and type(char) is BaseChar and char.char_name is None:
                    char.set_char_type(CharType.SUB_DPS)
                    char.perform_window = min(char.perform_window, 2.5)
                char.is_current_char = char.index == current_index
                info = get_character_info(char.char_name)
                if info is not None and 0 <= char.index < len(self._slot_char_memory):
                    self._slot_char_memory[char.index] = info.canonical_name
        self.combat_start = time.time()
        self.support_chain_without_intro = 0
        self._opening_rotation_done = False
        self._opening_started = False
        loaded = [char for char in self.chars if char is not None]
        if not loaded:
            return False
        if self._char_identity(self.chars) != previous_identity:
            names = ", ".join(str(char) for char in loaded)
            self._log_info(f"加载队伍角色: {names}")
        return True

    def get_current_char(self, raise_exception: bool = False) -> BaseChar | None:
        for char in self.chars:
            if char is not None and char.is_current_char:
                return char
        if raise_exception:
            in_team = self.in_team()[0]
            if not in_team:
                self.raise_not_in_combat("can not find current char")
            raise NotInCombatException("can not find current char")
        return None

    # ---------------- 切人投票（仿 ok-ww BaseCombatTask） ----------------

    def _oldest_switch_target(self, chars: list[BaseChar]) -> BaseChar | None:
        chars = [char for char in chars if char is not None]
        if not chars:
            return None
        return min(chars, key=lambda char: (char.last_switch_in_time, char.index))

    def _unbuffed_support_target(self, candidates, allow_healer=True) -> BaseChar | None:
        role_order = ("is_healer", "is_sub_dps") if allow_healer else ("is_sub_dps",)
        for role in role_order:
            target = self._oldest_switch_target(
                [char for char in candidates if getattr(char, role) and char.buff_time > 0 and not char.has_buff()]
            )
            if target:
                return target
        return None

    def _switch_rule_3_target(self, candidates, allow_healer=True) -> BaseChar | None:
        unbuffed_support = self._unbuffed_support_target(candidates, allow_healer)
        if unbuffed_support:
            return unbuffed_support
        main_dps = [char for char in candidates if char.is_main_dps]
        if main_dps:
            return self._oldest_switch_target(main_dps)
        return self._oldest_switch_target(candidates)

    def _target_has_switch_cd(self, char: BaseChar) -> bool:
        return char.time_elapsed_accounting_for_freeze(char.last_switch_time) <= 1.0

    def _buff_remaining(self, char: BaseChar) -> float:
        if char.buff_time <= 0 or not char.has_buff():
            return 0.0
        return max(0.0, char.buff_time - char.time_elapsed_accounting_for_freeze(char.last_buff_time))

    def _lowest_buff_remaining_target(self, candidates) -> BaseChar | None:
        buffers = [char for char in candidates if not char.is_main_dps and char.buff_time > 0]
        if not buffers:
            return None
        return min(buffers, key=lambda char: (self._buff_remaining(char), char.last_switch_in_time, char.index))

    def _unbuffed_non_main_target(self, current_char, candidates) -> BaseChar | None:
        if current_char.is_main_dps or current_char.buff_time <= 0:
            return None
        unbuffed_non_main = [
            char for char in candidates
            if not char.is_main_dps and char.buff_time > 0 and not char.has_buff()
        ]
        return self._oldest_switch_target(unbuffed_non_main)

    def _choose_intro_switch_target(self, candidates) -> BaseChar | None:
        unbuffed_support = self._unbuffed_support_target(candidates)
        if unbuffed_support:
            return unbuffed_support
        for char_type in ("is_main_dps", "is_sub_dps", "is_healer"):
            target = self._oldest_switch_target([char for char in candidates if getattr(char, char_type)])
            if target:
                return target
        return None

    def _support_chain_limit_reached(self, current_char: BaseChar) -> bool:
        """辅助角色无入场连续互切上限：按实际非主 C 人数取「人数 - 1」。

        原实现固定 >=1 是 3 人队（1 主 C + 2 辅助）口径；本作 4 人队有 3 个非主 C，
        固定 1 会在一次辅助互切后就回主 C，第 3 个辅助（考狄莱）永远轮不到。
        """
        if current_char.is_main_dps:
            return False
        non_main_count = sum(
            1 for char in getattr(self, "chars", [])
            if char is not None and not char.is_main_dps
        )
        limit = max(1, non_main_count - 1)
        return getattr(self, "support_chain_without_intro", 0) >= limit

    def _record_switch_chain(self, current_char, switch_to, has_intro: bool):
        if has_intro or current_char.is_main_dps or switch_to.is_main_dps:
            self.support_chain_without_intro = 0
        else:
            self.support_chain_without_intro = getattr(self, "support_chain_without_intro", 0) + 1

    def _choose_switch_target_by_buff_time(self, current_char, candidates) -> BaseChar:
        if not candidates:
            return current_char
        if current_char.is_main_dps:
            lowest = self._lowest_buff_remaining_target(candidates)
            if lowest:
                return lowest
        if self._support_chain_limit_reached(current_char):
            main_dps = [char for char in candidates if char.is_main_dps]
            if main_dps:
                return self._oldest_switch_target(main_dps)
        unbuffed_non_main = self._unbuffed_non_main_target(current_char, candidates)
        if unbuffed_non_main:
            return unbuffed_non_main
        if current_char.is_sub_dps or current_char.is_healer:
            main_dps = [char for char in candidates if char.is_main_dps]
            if main_dps:
                return self._oldest_switch_target(main_dps)
        return self._switch_rule_3_target(candidates)

    def _log_switch_candidate(self, char: BaseChar, priority):
        self._log_debug(
            f"switch candidate={char} index={char.index} role={char.char_type} "
            f"priority={priority} buff_active={char.has_buff()} "
            f"buff_remaining={self._buff_remaining(char):.2f}"
        )

    def _log_switch_choice(self, current_char, target, has_intro, reason):
        self._log_info(
            f"switch selection current={current_char}({current_char.char_type}) "
            f"target={target}({target.char_type}) has_intro={has_intro} reason={reason}"
        )
        return target

    def _opening_rotation_sequence(self) -> tuple[str, ...] | None:
        """若当前队伍匹配预置开局起手序列且尚未完成首轮铺拐，返回模板名顺序。"""
        if self._opening_rotation_done or not self.quickswap_enabled():
            return None
        names = [char.char_name for char in self.chars if char is not None and char.char_name]
        if len(names) != TEAM_SIZE:
            return None
        return OPENING_TEAM_SEQUENCES.get(frozenset(names))

    def _opening_rotation_target(self, current_char: BaseChar, candidates: list[BaseChar]) -> BaseChar | None:
        """按预置开局序列选下一个未挂 buff 的辅助（三辅助齐全后标记完成并交回主 C）。"""
        seq = self._opening_rotation_sequence()
        if not seq:
            return None
        by_name = {char.char_name: char for char in self.chars if char is not None and char.char_name}
        candidate_ids = {id(char) for char in candidates}
        for name in seq[:-1]:
            support = by_name.get(name)
            if support is None:
                return None
            if not support.has_buff():
                if id(support) in candidate_ids and not self._target_has_switch_cd(support):
                    return support
                return None
        self._opening_rotation_done = True
        finisher = by_name.get(seq[-1])
        if finisher is not None and id(finisher) in candidate_ids and not self._target_has_switch_cd(finisher):
            return finisher
        return None

    def _maybe_start_opening_rotation(self) -> bool:
        """开战首帧若当前已在主 C 且预置队三辅助均未挂 buff，先切开局辅助避免浪费无拐大招。"""
        if self._opening_started:
            return False
        self._opening_started = True
        seq = self._opening_rotation_sequence()
        if not seq:
            return False
        current = self.get_current_char(raise_exception=False)
        if current is None or current.char_name != seq[-1]:
            return False
        by_name = {char.char_name: char for char in self.chars if char is not None and char.char_name}
        if any(by_name.get(name) is None or by_name[name].has_buff() for name in seq[:-1]):
            return False
        opener = by_name.get(seq[0])
        if (
            opener is None
            or opener is current
            or self._switch_target_blocked(opener)
            or self.is_char_downed(opener.index)
            or opener.healer_full_gauge_switch_locked()
            or opener.get_switch_priority(current_char=current, has_intro=False) <= SwitchPriority.NO
        ):
            return False
        self._log_info(
            f"合轴开局起手：先从 {current} 切 {opener} 铺增益（{' → '.join(seq)}）"
        )
        return self.switch_to_char(current, opener)

    def _choose_switch_target(self, current_char: BaseChar, has_intro: bool,
                              target_low_con: bool = False) -> BaseChar | None:
        candidates = []
        downed_slots = set(self.get_downed_slots())
        for char in self.chars:
            if char is None or char == current_char:
                continue
            if char.index in downed_slots:
                self._log_debug(f"switch skip downed target index={char.index} name={char}")
                continue
            if self._switch_target_blocked(char):
                self._log_debug(f"switch skip blocked target index={char.index} name={char}")
                continue
            candidates.append(char)
        if not candidates:
            return current_char
        prioritized = []
        locked_healers = []
        for char in candidates:
            priority = char.get_switch_priority(
                current_char=current_char, has_intro=has_intro, target_low_con=target_low_con
            )
            if char.healer_full_gauge_switch_locked():
                if priority > SwitchPriority.NO:
                    locked_healers.append(char)
                priority = SwitchPriority.NO
            self._log_switch_candidate(char, priority)
            if priority > SwitchPriority.NO:
                prioritized.append((priority, char))
        if not prioritized:
            if locked_healers and (not current_char.is_healer or has_intro):
                target = min(
                    locked_healers,
                    key=lambda char: (
                        char.HEALER_FULL_GAUGE_SWITCH_LOCKOUT
                        - char.time_elapsed_accounting_for_freeze(char.last_full_gauge_switch_time),
                        char.last_switch_in_time,
                        char.index,
                    ),
                )
                return self._log_switch_choice(current_char, target, has_intro, "healer_lockout_fallback")
            return self._log_switch_choice(current_char, current_char, has_intro, "no_candidate_above_no_priority")
        highest = max(priority for priority, _ in prioritized)
        candidates = [char for priority, char in prioritized if priority == highest]
        if highest < SwitchPriority.MUST:
            opening_target = self._opening_rotation_target(current_char, candidates)
            if opening_target is not None:
                return self._log_switch_choice(current_char, opening_target, has_intro, "opening_rotation_order")
        if has_intro:
            if highest >= SwitchPriority.MUST:
                target = self._oldest_switch_target(candidates) or current_char
                return self._log_switch_choice(current_char, target, has_intro, f"priority_{highest}")
            target = self._choose_intro_switch_target(candidates) or current_char
            if target != current_char and not target.is_main_dps and not target.has_buff():
                reason = f"intro_unbuffed_{target.char_type.value.lower()}"
            else:
                reason = "intro_role_order_main_sub_healer"
            return self._log_switch_choice(current_char, target, has_intro, reason)
        no_cd = [char for char in candidates if not self._target_has_switch_cd(char)]
        if no_cd:
            candidates = no_cd
        chain_limited = self._support_chain_limit_reached(current_char)
        target = self._choose_switch_target_by_buff_time(current_char, candidates)
        if chain_limited and target.is_main_dps:
            reason = "support_chain_limit_return_to_main_dps"
        elif target != current_char and not target.is_main_dps and not target.has_buff():
            reason = f"unbuffed_{target.char_type.value.lower()}"
        elif current_char.is_main_dps and not target.is_main_dps:
            reason = "lowest_support_buff_remaining"
        elif not current_char.is_main_dps and target.is_main_dps:
            reason = "support_buffs_active_return_to_main_dps"
        else:
            reason = "fallback_role_order"
        return self._log_switch_choice(current_char, target, has_intro, reason)

    # ---------------- 切人执行 ----------------

    def _apply_intro_flags(self, current_char, switch_to, has_intro: bool):
        switch_to.has_intro = bool(has_intro)
        switch_to.has_sub_dps_intro = bool(has_intro and current_char.is_sub_dps)

    def _switch_backoff_active(self) -> bool:
        return time.time() < getattr(self, "_next_switch_allowed_at", 0.0)

    def _refresh_switch_frame(self):
        """抓最新一帧供切人状态/奇袭判定使用；开启闪光反应时顺带检测红黄闪光。"""
        next_frame = getattr(self, "next_frame", None)
        frame = None
        if callable(next_frame):
            try:
                frame = next_frame()
            except TaskDisabledException:
                raise
            except Exception as exc:  # noqa: BLE001
                self._log_debug(f"切人取新帧失败（忽略）: {exc}")
                frame = None
        if frame is not None and self._flash_polling_enabled():
            self.poll_flash(frame)
        elif frame is None and self._flash_audio_monitor is not None and self.flash_audio_enabled():
            self.poll_flash_audio()
        return frame

    def switch_next_char(self, current_char: BaseChar, post_action=None, free_intro: bool = False,
                         target_low_con: bool = False, click_on_retry: bool = True) -> bool:
        """切到当前最优角色：读满槽/入场 → 投票 → 发切换键 → 确认头像栏当前下标变化。

        切人确认超时不再结束整轮自动战斗，而是进入冷却并保持当前角色输出（见 _perform_switch）。
        ``click_on_retry=False`` 用于「按住左键蓄力期间切人」合轴，避免重试循环发左键单击提前打断蓄力。
        """
        if self._switch_backoff_active():
            self._log_debug("切人失败冷却中，保持当前角色输出")
            if click_on_retry:
                current_char.continues_normal_attack(0.2)
            return False
        has_intro = bool(free_intro)
        if not has_intro and self.switch_gauge_readout_enabled():
            self._refresh_switch_frame()
        gauge = 1.0 if has_intro else self.get_switch_gauge()
        if not has_intro:
            current_char.current_gauge = gauge
            if self.GAUGE_RECHECK < gauge < GAUGE_FULL_EPSILON:
                self.sleep(0.05)
                self._refresh_switch_frame()
                gauge = self.get_switch_gauge()
                current_char.current_gauge = gauge
            has_intro = gauge >= GAUGE_FULL_EPSILON
        switch_to = self._choose_switch_target(current_char, has_intro, target_low_con=target_low_con)
        if switch_to is None or switch_to == current_char:
            self._log_warning(f"{current_char} 找不到可切换角色，补一段普攻避免连打")
            if click_on_retry:
                current_char.continues_normal_attack(0.2)
            return False
        self._log_info(
            f"switch_next_char {current_char}({current_char.char_type}) -> {switch_to}({switch_to.char_type}) "
            f"has_intro {has_intro} current_gauge {gauge:.2f}"
        )
        return self._perform_switch(
            current_char,
            switch_to,
            has_intro,
            target_low_con=target_low_con,
            post_action=post_action,
            click_on_retry=click_on_retry,
        )

    def switch_to_char(self, current_char: BaseChar, target: BaseChar | None,
                       free_intro: bool = False, post_action=None,
                       click_on_retry: bool = True,
                       time_out: float | None = None,
                       backoff_on_fail: bool = True) -> bool:
        """强制切到指定角色（跳过投票）。"""
        if target is None or target == current_char or self._switch_backoff_active():
            return False
        if not free_intro and self.switch_gauge_readout_enabled():
            self._refresh_switch_frame()
        if self.is_char_downed(target.index):
            self._log_warning(f"目标 {target} 判为阵亡/力竭（头像灰度 + 红弧），不切人")
            return False
        gauge = 1.0 if free_intro else self.get_switch_gauge()
        current_char.current_gauge = gauge
        has_intro = gauge >= GAUGE_FULL_EPSILON
        return self._perform_switch(
            current_char,
            target,
            has_intro,
            post_action=post_action,
            click_on_retry=click_on_retry,
            time_out=time_out,
            backoff_on_fail=backoff_on_fail,
        )

    def _backoff_switch(self, message: str, switch_to: BaseChar | None = None) -> bool:
        """切人未确认/队伍暂失识别时退避：记冷却并保持当前角色输出，不结束整轮战斗。

        超时后按目标短暂屏蔽（SWITCH_TARGET_FAILURE_BLOCK_SECONDS），下次切人换其它目标。
        """
        self._log_warning(message)
        self._switch_failures = getattr(self, "_switch_failures", 0) + 1
        now = time.time()
        cooldown = max(0.2, self._cfg_float("Switch Retry Cooldown", self.SWITCH_FAILURE_COOLDOWN))
        self._next_switch_allowed_at = now + cooldown
        if switch_to is not None:
            until = now + SWITCH_TARGET_FAILURE_BLOCK_SECONDS
            self._switch_target_block_until[switch_to.index] = max(
                self._switch_target_block_until.get(switch_to.index, 0.0), until
            )
        return False

    def _perform_switch(self, current_char: BaseChar, switch_to: BaseChar, has_intro: bool,
                        target_low_con: bool = False, post_action=None,
                        click_on_retry: bool = True,
                        time_out: float | None = None,
                        backoff_on_fail: bool = True) -> bool:
        prev_switching = getattr(self, "_switching_char", False)
        self._switching_char = True
        try:
            return self._perform_switch_body(
                current_char,
                switch_to,
                has_intro,
                target_low_con=target_low_con,
                post_action=post_action,
                click_on_retry=click_on_retry,
                time_out=time_out,
                backoff_on_fail=backoff_on_fail,
            )
        finally:
            self._switching_char = prev_switching

    def _perform_switch_body(self, current_char: BaseChar, switch_to: BaseChar, has_intro: bool,
                             target_low_con: bool = False, post_action=None,
                             click_on_retry: bool = True,
                             time_out: float | None = None,
                             backoff_on_fail: bool = True) -> bool:
        self._apply_intro_flags(current_char, switch_to, has_intro)
        switch_timeout = self.switch_time_out if time_out is None else max(0.01, float(time_out))
        team_lost_timeout = (
            min(self.switch_char_time_out, switch_timeout)
            if time_out is not None
            else self.switch_char_time_out
        )
        start = time.time()
        last_click = 0.0
        while True:
            now = time.time()
            if now - start > switch_timeout:
                if not backoff_on_fail:
                    self._log_info(
                        f"回切 {switch_to} 超时（{now - start:.2f}s，可能仍在切人冷却中），"
                        f"放弃回切并交由 {current_char} 继续输出"
                    )
                    return False
                return self._backoff_switch(
                    f"切换角色超时: {current_char} -> {switch_to} ({now - start:.2f}s)，"
                    "保持当前角色继续输出",
                    switch_to=switch_to,
                )
            # 无论是否开启闪光反应，每轮判读前都先拉取新帧（开启时顺带检测红黄闪光）
            frame = self._refresh_switch_frame()
            in_team, current_index, _ = self.in_team()
            already_switched = bool(in_team) and current_index == switch_to.index
            if not already_switched:
                self.check_combat()
            if in_team and current_index == current_char.index:
                if not has_intro and self.is_switch_gauge_full():
                    self.sleep(0.02)
                    self._refresh_switch_frame()
                    if self.is_switch_gauge_full():
                        has_intro = True
                        switch_to = self._choose_switch_target(
                            current_char, has_intro, target_low_con=target_low_con
                        )
                        if switch_to is None or switch_to == current_char:
                            self._log_warning(f"{current_char} 满槽后找不到可切换角色，补一段普攻")
                            if click_on_retry:
                                current_char.continues_normal_attack(0.2)
                            return False
                        self._log_info(
                            f"switch_next_char refreshed target after intro: {switch_to} has_intro True"
                        )
                self._apply_intro_flags(current_char, switch_to, has_intro)
            if not already_switched and now - last_click > self.SWITCH_MIN_INTERVAL:
                self.press_switch(switch_to.index)
                self.combat_sleep(0.02)
                last_click = now
                if click_on_retry:
                    self._log_debug("switch not detected, send switch key + click")
                    self.click()
                    self.combat_sleep(0.02)
                else:
                    self._log_debug("switch not detected (hold-mouse quickswap), send switch key only")
                    self.combat_sleep(0.01)
                # 关闭闪光反应时 combat_sleep 不会抓新帧：发切换键后显式刷新一次再读 in_team()，
                # 避免用切人前的旧缓存帧误判未切出而多发一遍切换键与重试点击
                frame = self._refresh_switch_frame()
                in_team, current_index, _ = self.in_team()
            if not in_team:
                if time.time() - start > team_lost_timeout:
                    if not backoff_on_fail:
                        self._log_info(
                            f"回切 {switch_to} 时 {team_lost_timeout:.1f}s 未识别到队伍，"
                            f"放弃回切并交由 {current_char} 继续输出"
                        )
                        return False
                    return self._backoff_switch(
                        f"切换角色时 {self.switch_char_time_out:.1f}s 未识别到队伍: "
                        f"{current_char} -> {switch_to}，放弃本次切人并保持当前角色",
                        switch_to=switch_to,
                    )
                if frame is None:
                    self.sleep(0.005)
                continue
            if current_index != switch_to.index:
                if frame is None:
                    self.sleep(0.005)
                continue
            # 确认切换成功：更新双方状态
            self.in_ultimate = False
            self._switch_failures = 0
            self._next_switch_allowed_at = 0.0
            self._switch_target_block_until.pop(switch_to.index, None)
            current_char.switch_out(gauge_full=has_intro)
            switch_to.is_current_char = True
            switch_to.last_switch_in_time = time.time()
            switch_name = getattr(switch_to, "char_name", None)
            if switch_name:
                self._char_switch_in_history[switch_name] = switch_to.last_switch_in_time
            self._record_switch_chain(current_char, switch_to, has_intro)
            if has_intro:
                current_time = time.time()
                self.add_freeze_duration(current_time, switch_to.intro_motion_freeze_duration, -100)
                current_char.last_outro_time = current_time
            break
        if post_action:
            post_action(switch_to, has_intro)
        self._log_info(f"switch_next_char end {time.time() - start:.3f}s")
        return True

    def switch_healer_enabled(self) -> bool:
        return cfg_bool(
            self.config, "战前战后切治疗", "Switch to Healer before and after Combat", False
        )

    def switch_healer(self) -> bool:
        if not self.switch_healer_enabled():
            return False
        current = self.get_current_char(raise_exception=False)
        if current is None or current.is_healer:
            return False
        downed_slots = set(self.get_downed_slots())
        for char in self.chars:
            if (
                char is not None
                and char is not current
                and char.index not in downed_slots
                and char.is_healer
                and char.get_switch_priority(current_char=current, has_intro=False) > SwitchPriority.NO
            ):
                return self.switch_to_char(current, char)
        return False

    # ---------------- 战斗回合（AutoCombatTask 触发与一条龙共用） ----------------

    def combat_round_should_stop(self) -> bool:
        """外部中止钩子：一条龙用它检测副本「战斗失败」页；默认不中止。"""
        return False

    def run_combat_round(self, max_seconds: float | None = None) -> bool:
        """执行一轮自动战斗：战斗中 → 认队伍 → 当前角色 perform() 循环 → 离战/阵亡/超时/停止收尾。

        返回本轮是否真正执行过动作。AutoCombatTask（trigger）与 OneDragonTask 都调用本方法，
        保证两条链路的战斗行为一致；触发器专属的禁用重置逻辑留在 AutoCombatTask。
        """
        self._refresh_stale_window_identity()
        if not self.in_combat():
            # 平时（未战斗）每个触发周期都会走到这里，只有确实残留了上一轮状态才重置，避免刷日志
            if any(char is not None for char in self.chars) or self.freeze_durations:
                self.reset_combat_state("not in combat")
            return False
        if not self.load_chars():
            self._warn_once("team_unready", "战斗中未能识别队伍或读取角色，跳过本轮自动战斗")
            return False

        limit = (
            cfg_float(self.config, "单轮最长战斗（秒）", "Max Combat Seconds", 600.0)
            if max_seconds is None
            else float(max_seconds)
        )
        combat_start = time.time()
        switched_to_healer = False
        ran = False
        self._start_flash_audio()
        stopped_externally = False
        try:
            while self.in_combat():
                if time.time() - combat_start > limit:
                    self._log_warning(f"自动战斗超过 {limit:.0f}s 上限，结束本轮")
                    break
                if self.combat_round_should_stop():
                    stopped_externally = True
                    self._log_info("满足外部停止条件，结束本轮自动战斗")
                    break
                ran = True
                try:
                    # 每轮动作前取新帧做一次红黄闪光检测（角色轴内部 sleep 也会 30fps 轮询）
                    self.poll_flash()
                    if not switched_to_healer:
                        self.switch_healer()
                        switched_to_healer = True
                    if not self._opening_started:
                        self._maybe_start_opening_rotation()
                    current = self.get_current_char(raise_exception=False)
                    if current is None:
                        self._log_warning("找不到当前操作角色，结束本轮自动战斗")
                        break
                    self.poll_flash()
                    current.perform()
                except CharDeadException as exc:
                    self._log_error(f"角色阵亡，结束本轮自动战斗: {exc}")
                    break
                except NotInCombatException as exc:
                    self._log_info(f"退出战斗: {exc}")
                    break
        finally:
            self._stop_flash_audio()

        if ran and not stopped_externally and self.combat_round_should_stop():
            # 失败结算页这类终止画面出现后不再切奶妈/发战斗输入
            stopped_externally = True
        if ran:
            self.combat_end()
            if not stopped_externally and self.switch_healer_enabled():
                self.skip_combat_check = True
                try:
                    self.switch_healer()
                except NotInCombatException as exc:
                    self._log_debug(f"战斗结束切换奶妈跳过: {exc}")
                finally:
                    self.skip_combat_check = False
        return ran

    # ---------------- 战斗状态与收尾 ----------------

    def check_combat(self):
        if self.skip_combat_check:
            return
        if not self.in_combat():
            self.raise_not_in_combat("combat check not in combat")

    def raise_not_in_combat(self, message: str):
        self._in_combat = False
        self._log_debug(f"not in combat: {message}")
        raise NotInCombatException(message)

    def combat_end(self):
        current = self.get_current_char(raise_exception=False)
        if current is not None:
            current.on_combat_end(self.chars)
        self._switch_target_block_until = {}
        self._opening_rotation_done = False
        self._opening_started = False
        for char in self.chars:
            if char is not None:
                char.reset_state()

    def reset_combat_state(self, reason: str = "combat reset"):
        self._log_debug(f"reset combat state: {reason}")
        self.chars = [None] * TEAM_SIZE
        self.freeze_durations = []
        self.in_ultimate = False
        self._in_combat = False
        self.skip_combat_check = False
        # support_chain_without_intro 不清零：触发任务会因脱战/输入守卫每轮调用本方法，
        # 清零会让轮换永远回到第一个辅助（主 C/后排辅助永远轮不到）；主 C 入场时
        # _record_switch_chain 会自然归零。
        self.combat_start = 0.0
        self.flash_detector.reset()
        self._blind_action_sent_at = {}
        self._combat_miss_streak = 0
        self._switch_failures = 0
        self._next_switch_allowed_at = 0.0
        self._switch_target_block_until = {}
        self._flash_poll_count = 0
        self._flash_poll_window = 0
        self._flash_hit_count = 0
        self._flash_diag_last_at = 0.0
        self._flash_peak_red_total = 0
        self._flash_peak_yellow_total = 0
        self._flash_audio_hits = 0
        self._flash_last_action_at = {}
        self._flash_reaction_counts = {"dodge": 0, "parry": 0}
        self._last_flash_reaction_at = {}
        self._last_hold_interrupted = False
        self._performing_char = None
        self._switching_char = False
        self._last_execute_handoff_poll = 0.0
        self._opening_rotation_done = False
        self._opening_started = False
        self._stop_flash_audio()
