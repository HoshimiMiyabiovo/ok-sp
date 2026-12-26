"""自动战斗触发任务（对应 ok-ww 的 src/task/AutoCombatTask.py）。

TriggerTask 在后台按 trigger_interval 轮询：检测到战斗中 → 识别队伍角色 →
循环执行当前角色的 perform()，直到离开战斗、角色阵亡、超时或任务被停止。

默认关闭（``_enabled=False``）：战斗内输入属 ACE 口径范围，需由使用者确认后自行在任务页启用。
任务配置页精简为 5 项中文选项（见 AUTO_COMBAT_UI_DEFAULT_CONFIG），其余底层读屏与冷却键走
BaseCombatTask 默认值并兼容旧英文配置。

当前接入策略：
- E/Q 走 Assumed Actions（默认 skill,ultimate）盲发（发键后进入 Assumed Action Cooldown 冷却）；
  2026-12-19 处决提示读屏校准后，execute 取消盲发：F 只在 is_execute_prompt_visible() 命中处决提示
  且发键冷却结束（action_available('execute')）时按；
- 主循环每次迭代与角色轴等待（BaseChar.sleep → combat_sleep / hold_action_key）按 ~30fps
  调 poll_flash()（视觉闪光 + 可选声音提示音）：黄光右键化解、红光 Shift 闪避；
- 战斗回合本体位于 BaseCombatTask.run_combat_round（与 OneDragonTask 共用），带入战滞回
  （DEFAULT_COMBAT_EXIT_FRAMES=12）、头像槽位记忆兜底、切人超时冷却回退与 GameTaskBase 输入守卫。
"""

from __future__ import annotations

import time

from ok import TaskDisabledException, TriggerTask

from tasks.combat.base_task import (
    DEFAULT_COMBAT_CONFIG,
    BaseCombatTask,
)
from tasks.task_ui import apply_task_ui


AUTO_COMBAT_UI_DEFAULT_CONFIG = {
    "释放终结技（大招）": True,
    "合轴模式": True,
    "红黄闪光化解/闪避": True,
    "闪光提示音辅助": True,
    "战前战后切治疗": False,
    "单轮最长战斗（秒）": 600,
}

AUTO_COMBAT_UI_CONFIG_DESCRIPTION = {
    "释放终结技（大招）": "自动战斗期间是否释放终结技（Q）",
    "合轴模式": "启用高上限合轴连招（长按蓄力切人、技能后摇取消、考狄莱/灰姑娘微切合轴）",
    "红黄闪光化解/闪避": "实时检测敌人红黄闪光：黄光右键化解、红光 Shift 闪避",
    "闪光提示音辅助": "叠加游戏声音识别红黄提示音，提高化解与闪避反应速度",
    "战前战后切治疗": "战斗开始前与结束后自动切到治疗角色",
    "单轮最长战斗（秒）": "单轮战斗的最长时长上限，防止异常死循环",
}

AUTO_COMBAT_UI_CONFIG_TYPE = {
    "红黄闪光化解/闪避": {
        "sub_configs": {
            True: ["闪光提示音辅助"],
        },
    },
    "单轮最长战斗（秒）": {"min": 30, "max": 1800, "step": 30},
}


class AutoCombatTask(BaseCombatTask, TriggerTask):
    TRIGGER_INTERVAL = 0.1
    TEAM_MEMORY_SEED_INTERVAL = 1.5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # disable() 里才置 True（重启后重置战斗状态）；配置直接带着 _enabled=true 启动时
        # 不会经过 disable()，不在这里初始化的话 run() 首次调用就 AttributeError。
        self._reset_combat_on_run = False
        self._last_team_seed_at = 0.0
        self.default_config.update(AUTO_COMBAT_UI_DEFAULT_CONFIG)
        self.default_config["_enabled"] = False
        self.trigger_interval = self.TRIGGER_INTERVAL
        apply_task_ui(
            self,
            name="自动战斗",
            description="自动输出 + 红黄闪光化解/闪避",
            icon="gamepad",
        )
        self.config_description.update(AUTO_COMBAT_UI_CONFIG_DESCRIPTION)
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({k: dict(v) for k, v in AUTO_COMBAT_UI_CONFIG_TYPE.items()})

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

    def _maybe_seed_team_memory_out_of_combat(self):
        """脱战（主世界/进本前）在仍有未知槽位时节流预热队伍头像记忆，避免进战后头像变暗漏认。"""
        if not any(slot is None for slot in self._slot_char_memory):
            return
        now = time.monotonic()
        last = getattr(self, "_last_team_seed_at", 0.0)
        if last > 0 and now - last < self.TEAM_MEMORY_SEED_INTERVAL:
            return
        self._last_team_seed_at = now
        if self._current_frame() is None:
            return
        try:
            self.seed_team_memory()
        except TaskDisabledException:
            raise
        except Exception as exc:  # noqa: BLE001
            self._log_debug(f"脱战预热队伍头像记忆失败（忽略）: {exc}")

    def run_auto_combat(self) -> bool:
        # 战斗回合本体在 BaseCombatTask.run_combat_round（与 OneDragonTask 共用）；
        # 这里保留触发器入口名与「未战斗时走 reset_auto_combat」的触发任务口径。
        if not self.in_combat():
            if any(char is not None for char in self.chars) or self.freeze_durations:
                self.reset_auto_combat("not in combat")
            self._maybe_seed_team_memory_out_of_combat()
            return False
        return self.run_combat_round()
