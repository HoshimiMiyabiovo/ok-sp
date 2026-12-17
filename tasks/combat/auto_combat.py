"""自动战斗触发任务（对应 ok-ww 的 src/task/AutoCombatTask.py）。

TriggerTask 在后台按 trigger_interval 轮询：检测到战斗中 → 识别队伍角色 →
循环执行当前角色的 perform()，直到离开战斗、角色阵亡、超时或任务被停止。

默认关闭（``_enabled=False``）：游戏内战斗界面尚未实机校准，且战斗内输入属 ACE
口径范围，需由使用者确认后自行在任务页启用并补齐 BaseCombatTask 的读屏扩展点。
"""

from __future__ import annotations

import time

from ok import TaskDisabledException, TriggerTask

from tasks.combat.base_task import (
    DEFAULT_COMBAT_CONFIG,
    BaseCombatTask,
    CharDeadException,
    NotInCombatException,
)


class AutoCombatTask(BaseCombatTask, TriggerTask):
    TRIGGER_INTERVAL = 0.1

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # disable() 里才置 True（重启后重置战斗状态）；配置直接带着 _enabled=true 启动时
        # 不会经过 disable()，不在这里初始化的话 run() 首次调用就 AttributeError。
        self._reset_combat_on_run = False
        self.default_config.update(DEFAULT_COMBAT_CONFIG)
        self.default_config["_enabled"] = False
        self.trigger_interval = self.TRIGGER_INTERVAL
        self.name = "自动战斗"
        self.description = (
            "战斗中自动循环切换角色输出（4 人队；读屏扩展点实机校准后启用；"
            "默认关闭，不向游戏发送任何输入）"
        )
        self.config_description.update({
            "Combat Features": (
                "模板特征名（逗号分隔），任一命中即视为战斗中；默认玩家血条/菱形/E/Q 图标，"
                "清空则永不触发"
            ),
            "Combat Feature Threshold": "Combat Features 的模板匹配阈值",
            "Ammo Full Feature": (
                "主角满子弹（六格弹药全亮）的模板特征名；默认 combat_player_ammo_full，"
                "清空 = 不识别（is_player_ammo_full 恒 False）；阈值同上"
            ),
            "Energy Full Feature": (
                "主角能量条（重力势能）满的模板特征名；默认 combat_player_energy_full，"
                "清空 = 不识别（is_player_energy_full 恒 False）；阈值同上"
            ),
            "Max Combat Seconds": "单轮自动战斗最长秒数（熔断上限，防止战斗检测失效时死循环）",
            "Use Ultimate": "是否释放终结技/大招",
            "Switch to Healer before and after Combat": "战斗开始前/结束后切到治疗角色",
        })

    def disable(self):
        self._reset_combat_on_run = True
        super().disable()

    def reset_auto_combat(self, reason: str):
        self._reset_combat_on_run = False
        self.reset_combat_state(reason)

    def run(self):
        if self._reset_combat_on_run:
            self.reset_auto_combat("auto combat restarted")
        try:
            return self.run_auto_combat()
        except TaskDisabledException:
            self.reset_auto_combat("auto combat disabled")
            raise

    def run_auto_combat(self) -> bool:
        if not self.in_combat():
            # 平时（未战斗）每个触发周期都会走到这里，只有确实残留了上一轮状态才重置，避免刷日志
            if any(char is not None for char in self.chars) or self.freeze_durations:
                self.reset_auto_combat("not in combat")
            return False
        if not self.load_chars():
            self._warn_once("team_unready", "战斗中未能识别队伍或读取角色，跳过本轮自动战斗")
            return False

        max_seconds = self._cfg_float("Max Combat Seconds", 600.0)
        combat_start = time.time()
        switched_to_healer = False
        ran = False
        while self.in_combat():
            if time.time() - combat_start > max_seconds:
                self._log_warning(f"自动战斗超过 {max_seconds:.0f}s 上限，结束本轮")
                break
            ran = True
            try:
                if not switched_to_healer:
                    self.switch_healer()
                    switched_to_healer = True
                current = self.get_current_char(raise_exception=False)
                if current is None:
                    self._log_warning("找不到当前操作角色，结束本轮自动战斗")
                    break
                current.perform()
            except CharDeadException as exc:
                self._log_error(f"角色阵亡，结束本轮自动战斗: {exc}")
                break
            except NotInCombatException as exc:
                self._log_info(f"退出战斗: {exc}")
                break

        if ran:
            self.combat_end()
            if self.switch_healer_enabled():
                self.skip_combat_check = True
                try:
                    self.switch_healer()
                except NotInCombatException as exc:
                    self._log_debug(f"战斗结束切换奶妈跳过: {exc}")
                finally:
                    self.skip_combat_check = False
        return ran
