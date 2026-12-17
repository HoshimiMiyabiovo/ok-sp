"""战斗任务基类：角色加载、切人投票、freeze 计时、热键与读屏扩展点。

仿照 ok-ww 的 BaseCombatTask，但把「游戏特定读屏」收敛成显式扩展点：
- in_combat()          默认读配置 Combat Features（模板名任一命中即战斗中）；留空 = 不触发
- get_team_state()     按 1080p 队伍轮盘比例识别四槽位已注册角色头像，返回 (in_team, current_index, count)；
                       当前位按「已命中且无数字键角标」判断（顶部当前位已取证，切换后需实机复核）
- char_box(index)      第 index 个槽位（顶部/左/底/右）的模板搜索框，按画面尺寸比例缩放
- is_player_ammo_full() 主角弹药（子弹）是否满（HUD 六格全亮）；默认按模板判定
- is_player_energy_full() 主角能量条（重力势能）是否满（HUD 能量条全亮 + E 上方 HOLD）；默认按模板判定
- action_available()   技能/大招是否可用；默认 False（宁可不放也不瞎按）
- get_switch_gauge()   当前角色切换槽 0~1；默认 0.0
- send_action_key()    默认按 Combat Hotkey 全局配置发键（F 处决/右键化解/dodge 走鼠标键）
- hold_action_key()    默认按 Combat Hotkey 配置按住动作键（长按 E 等）
- press_switch(index)  默认按 Switch Keys 配置发切换键（4 人队 1,2,3,4）
- react_to_flash()     逐帧红黄闪光检测 → 黄光右键化解、红光 Shift 闪避（默认不自动调用）

AutoCombatTask 默认关闭；in_combat 模板未命中直接返回 False，action_available 未校准时
技能/大招/处决/化解不会发键（角色轴只做普攻/长按左键），不会对游戏发战斗输入。
"""

from __future__ import annotations

import logging
import re
import time

from ok import BaseTask

from tasks.combat.char_registry import (
    CHAR_MATCH_THRESHOLD,
    TEAM_SIZE,
    apply_team_char_classes,
    character_names,
    get_char_by_pos,
)
from tasks.combat.character import (
    GAUGE_FULL_EPSILON,
    BaseChar,
    SwitchPriority,
)
from tasks.combat.flash_detector import KIND_RED, KIND_YELLOW, CombatFlashDetector
from tasks.combat.hotkeys import COMBAT_HOTKEY_NAME, DEFAULT_HOTKEYS

logger = logging.getLogger(__name__)

# 视频取证（2026-12-16）：战斗专属 HUD 任一模板命中即入战；敌人血条只作「有目标」信号，
# 不能单独作为入战判据（144.0s 敌人血条已空但玩家血条/E/Q 仍在 = 仍算战斗）。
DEFAULT_COMBAT_FEATURE_NAMES = (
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
DEFAULT_COMBAT_CONFIG = {
    "Combat Features": ",".join(DEFAULT_COMBAT_FEATURE_NAMES),
    "Combat Feature Threshold": 0.7,
    "Ammo Full Feature": PLAYER_AMMO_FULL_FEATURE,
    "Energy Full Feature": PLAYER_ENERGY_FULL_FEATURE,
    "Max Combat Seconds": 600,
    "Use Ultimate": True,
    "Switch to Healer before and after Combat": True,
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


class NotInCombatException(Exception):
    """当前不在战斗状态（或切换角色时发现战斗已结束）。"""


class CharDeadException(NotInCombatException):
    """角色阵亡，需要中止本轮自动战斗。"""


class BaseCombatTask(BaseTask):
    """自动战斗通用逻辑：角色列表、切人投票、切换槽/buff、freeze 计时与动作输入。"""

    SWITCH_TIME_OUT = 10.0
    SWITCH_MIN_INTERVAL = 0.1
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
        raw = str(self._cfg("Combat Features", "") or "")
        return [part.strip() for part in re.split(r"[,，\n]", raw) if part.strip()]

    def in_combat(self) -> bool:
        """默认：配置的 Combat Features 任一模板命中即战斗中；清空配置则不触发。"""
        features = self._combat_features()
        if not features:
            self._warn_once(
                "combat_features",
                "未配置 Combat Features（战斗状态特征模板），自动战斗不会触发",
            )
            self._in_combat = False
            return False
        threshold = self._cfg_float("Combat Feature Threshold", 0.7)
        result = any(self.find_one(name, threshold=threshold) for name in features)
        self._in_combat = bool(result)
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

    def get_team_state(self):
        """从队伍轮盘读出 (in_team, current_index, count)。

        - 四个槽位按 1080p 轮盘比例（PARTY_SLOT_BOXES）做已注册角色头像模板匹配；
          至少命中一个已注册角色才认为队伍轮盘可见；
        - count = 最远命中槽位 + 1（四个头像都在时 4；main_world.png 只有 3 个头像时 3）；
        - current_index：优先取「已命中头像且未检测到数字键角标 party_slot_badge」的槽位；
          现有 1080p 帧里当前角色都在顶部（角标缺失），切换后高亮/角标位置仍需实机复核；
        - 头像模板缺失/未注册时保守返回 False（不进入 load_chars，不发任何输入）。
        """
        names = character_names()
        if not names:
            self._warn_once("team_state", "未注册角色头像模板（tasks/combat/characters.py），跳过角色加载")
            return False, -1, 0
        matched: list[int] = []
        badge_hit: dict[int, bool] = {}
        for index in range(TEAM_SIZE):
            box = self.char_box(index)
            if box is None:
                continue
            found = self.find_best_match_in_box(box, names, CHAR_MATCH_THRESHOLD)
            if found is None:
                continue
            matched.append(index)
            badge_hit[index] = self._slot_badge_visible(box)
        if not matched:
            return False, -1, 0
        current_index = next((i for i in matched if not badge_hit.get(i, False)), matched[0])
        return True, current_index, max(matched) + 1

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

    def get_switch_gauge(self) -> float:
        """当前角色切换槽（0~1）。实机校准后覆盖（颜色/模板/条长读数）；默认 0.0。"""
        return 0.0

    def is_switch_gauge_full(self) -> bool:
        return self.get_switch_gauge() >= GAUGE_FULL_EPSILON

    def action_available(self, action: str, char: BaseChar | None = None) -> bool:
        """技能动作是否可用。实机校准后覆盖（CD/图标/颜色读屏）；默认 False。"""
        return False

    def use_ultimate(self) -> bool:
        return self._cfg_bool("Use Ultimate", True)

    # ---------------- 热键 ----------------

    def load_hotkey(self, force: bool = False) -> dict:
        if self.key_config is not None and not force:
            return self.key_config
        raw = None
        getter = getattr(self, "get_global_config", None)
        if callable(getter):
            try:
                raw = getter(COMBAT_HOTKEY_NAME)
            except Exception:
                raw = None
        merged = dict(DEFAULT_HOTKEYS)
        if raw:
            for key, value in dict(raw).items():
                if key in merged and value is not None and str(value).strip():
                    merged[key] = value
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

    def send_action_key(self, action: str, char: BaseChar | None = None) -> bool:
        key = self.get_action_key(action)
        if key is None:
            self._warn_once(f"action_key_{action}", f"Combat Hotkey 缺少 {action} 的按键配置")
            return False
        self.send_hotkey(key)
        return True

    def hold_action_key(self, action: str, duration: float, char: BaseChar | None = None) -> bool:
        """按住一个动作键 duration 秒（用于长按 E 战技等）。

        键盘键走 send_key(down_time=...)，鼠标键不支持长按，退回点按 send_hotkey()。
        缺按键配置时不发键并返回 False（与 send_action_key 一致）。
        """
        key = self.get_action_key(action)
        if key is None:
            self._warn_once(f"action_key_{action}", f"Combat Hotkey 缺少 {action} 的按键配置")
            return False
        text = str(key).strip()
        seconds = max(0.0, float(duration))
        if text.lower() in MOUSE_BUTTON_KEYS:
            self.send_hotkey(text)
        else:
            self.send_key(text, down_time=seconds)
        return True

    def press_switch(self, index: int) -> bool:
        key = self.get_switch_key(index)
        if key is None:
            self._warn_once(f"switch_key_{index}", f"Combat Hotkey 缺少第 {index + 1} 个切换键配置")
            return False
        self.send_hotkey(key)
        return True

    # ---------------- 红黄闪光反应 ----------------

    def detect_combat_flash(self, frame=None):
        """逐帧检测红/黄光闪光；frame 不传时取当前帧 self.frame()。"""
        if frame is None:
            getter = getattr(self, "frame", None)
            frame = getter() if callable(getter) else None
        if frame is None:
            return None
        return self.flash_detector.detect(frame)

    def react_to_flash(self, frame=None) -> str | None:
        """黄光 → 右键「化解」，红光 → Shift「闪避」；返回命中的 kind 或 None。"""
        detection = self.detect_combat_flash(frame)
        if detection is None:
            return None
        if detection.kind == KIND_YELLOW:
            self.send_action_key("parry")
        elif detection.kind == KIND_RED:
            self.send_action_key("dodge")
        return detection.kind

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

    def load_chars(self) -> bool:
        in_team, current_index, count = self.in_team()
        if not in_team or count <= 0:
            return False
        previous_identity = self._char_identity(self.chars)
        old_chars = list(self.chars)
        new_chars: list[BaseChar | None] = [None] * TEAM_SIZE
        for index in range(min(count, TEAM_SIZE)):
            old = old_chars[index] if index < len(old_chars) else None
            new_chars[index] = get_char_by_pos(self, self.char_box(index), index, old)
        self.chars = new_chars
        apply_team_char_classes(self, self.chars, root=self.custom_team_root)
        for char in self.chars:
            if char is not None:
                char.reset_state()
                char.is_current_char = char.index == current_index
        self.combat_start = time.time()
        self.support_chain_without_intro = 0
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
        """辅助角色无入场连续互切最多一次，防止主 C 永远拿不到场。"""
        return (
            not current_char.is_main_dps
            and getattr(self, "support_chain_without_intro", 0) >= 1
        )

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

    def _choose_switch_target(self, current_char: BaseChar, has_intro: bool,
                              target_low_con: bool = False) -> BaseChar | None:
        candidates = [char for char in self.chars if char is not None and char != current_char]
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

    def switch_next_char(self, current_char: BaseChar, post_action=None, free_intro: bool = False,
                         target_low_con: bool = False) -> bool:
        """切到当前最优角色：读满槽/入场 → 投票 → 发切换键 → 确认头像栏当前下标变化。"""
        has_intro = bool(free_intro)
        gauge = 1.0 if has_intro else self.get_switch_gauge()
        if not has_intro:
            current_char.current_gauge = gauge
            if self.GAUGE_RECHECK < gauge < GAUGE_FULL_EPSILON:
                self.sleep(0.05)
                self.next_frame()
                gauge = self.get_switch_gauge()
                current_char.current_gauge = gauge
            has_intro = gauge >= GAUGE_FULL_EPSILON
        switch_to = self._choose_switch_target(current_char, has_intro, target_low_con=target_low_con)
        if switch_to is None or switch_to == current_char:
            self._log_warning(f"{current_char} 找不到可切换角色，补一段普攻避免连打")
            current_char.continues_normal_attack(0.2)
            return False
        self._log_info(
            f"switch_next_char {current_char}({current_char.char_type}) -> {switch_to}({switch_to.char_type}) "
            f"has_intro {has_intro} current_gauge {gauge:.2f}"
        )
        return self._perform_switch(
            current_char, switch_to, has_intro, target_low_con=target_low_con, post_action=post_action
        )

    def switch_to_char(self, current_char: BaseChar, target: BaseChar | None,
                       free_intro: bool = False, post_action=None) -> bool:
        """强制切到指定角色（跳过投票）。"""
        if target is None or target == current_char:
            return False
        gauge = 1.0 if free_intro else self.get_switch_gauge()
        current_char.current_gauge = gauge
        has_intro = gauge >= GAUGE_FULL_EPSILON
        return self._perform_switch(current_char, target, has_intro, post_action=post_action)

    def _perform_switch(self, current_char: BaseChar, switch_to: BaseChar, has_intro: bool,
                        target_low_con: bool = False, post_action=None) -> bool:
        self._apply_intro_flags(current_char, switch_to, has_intro)
        start = time.time()
        last_click = 0.0
        while True:
            now = time.time()
            if now - start > self.switch_time_out:
                self._log_warning(f"切换角色超时: {current_char} -> {switch_to} ({now - start:.2f}s)")
                self.raise_not_in_combat(f"failed switch chars {current_char} -> {switch_to}")
            in_team, current_index, _ = self.in_team()
            already_switched = bool(in_team) and current_index == switch_to.index
            if not already_switched:
                self.check_combat()
            if in_team and current_index == current_char.index:
                if not has_intro and self.is_switch_gauge_full():
                    self.sleep(0.02)
                    self.next_frame()
                    if self.is_switch_gauge_full():
                        has_intro = True
                        switch_to = self._choose_switch_target(
                            current_char, has_intro, target_low_con=target_low_con
                        )
                        if switch_to is None or switch_to == current_char:
                            self._log_warning(f"{current_char} 满槽后找不到可切换角色，补一段普攻")
                            current_char.continues_normal_attack(0.2)
                            return False
                        self._log_info(
                            f"switch_next_char refreshed target after intro: {switch_to} has_intro True"
                        )
                self._apply_intro_flags(current_char, switch_to, has_intro)
            if not already_switched and now - last_click > self.SWITCH_MIN_INTERVAL:
                self.press_switch(switch_to.index)
                self.sleep(0.001)
                last_click = now
                self._log_debug("switch not detected, send switch key + click")
                self.click()
                self.sleep(0.001)
                in_team, current_index, _ = self.in_team()
            if not in_team:
                if time.time() - start > self.switch_char_time_out:
                    self.raise_not_in_combat(f"not in team while switching chars {current_char} -> {switch_to}")
                self.next_frame()
                continue
            if current_index != switch_to.index:
                self.next_frame()
                continue
            # 确认切换成功：更新双方状态
            self.in_ultimate = False
            current_char.switch_out(gauge_full=has_intro)
            switch_to.is_current_char = True
            switch_to.last_switch_in_time = time.time()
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
        return self._cfg_bool("Switch to Healer before and after Combat", True)

    def switch_healer(self) -> bool:
        if not self.switch_healer_enabled():
            return False
        current = self.get_current_char(raise_exception=False)
        if current is None or current.is_healer:
            return False
        for char in self.chars:
            if (
                char is not None
                and char is not current
                and char.is_healer
                and char.get_switch_priority(current_char=current, has_intro=False) > SwitchPriority.NO
            ):
                return self.switch_to_char(current, char)
        return False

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
        self.support_chain_without_intro = 0
        self.combat_start = 0.0
        self.flash_detector.reset()
