"""自动战斗触发任务（对应 ok-ww 的 src/task/AutoCombatTask.py）。

TriggerTask 在后台按 trigger_interval 轮询：检测到战斗中 → 识别队伍角色 →
循环执行当前角色的 perform()，直到离开战斗、角色阵亡、超时或任务被停止。

默认关闭（``_enabled=False``）：游戏内战斗界面尚未实机校准，且战斗内输入属 ACE
口径范围，需由使用者确认后自行在任务页启用并补齐 BaseCombatTask 的读屏扩展点。

2026-12-18 使用者要求实际接入 E/Q/F 与红黄闪光判定：
- E/Q 走 Assumed Actions 盲发（发键后进入 Assumed Action Cooldown 冷却，防连按）；
  2026-12-19 处决提示读屏校准后，execute 取消盲发：E/Q 仍按 Assumed Actions 盲发，
  F 只在 is_execute_prompt_visible() 命中处决提示且发键冷却结束（action_available('execute')）时按；
- 主循环每次迭代与角色轴所有等待（BaseChar.sleep → combat_sleep）按 ~30fps 取新帧
  poll_flash()：黄光右键化解、红光 Shift 闪避。
- 2026-12-18 下午：战斗回合本体抽到 BaseCombatTask.run_combat_round，本任务只做触发入口；
  入战检测带滞回（Combat Exit Frames）、头像按槽位记忆兜底、切人超时改为冷却回退当前角色输出，
  且所有输入经 GameTaskBase 输入守卫（见 base_task.py）。
"""

from __future__ import annotations

from ok import TaskDisabledException, TriggerTask

from tasks.combat.base_task import (
    DEFAULT_COMBAT_CONFIG,
    BaseCombatTask,
)
from tasks.task_ui import apply_task_ui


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
        apply_task_ui(
            self,
            name="自动战斗",
            description="自动输出 + 红黄闪光化解/闪避",
            icon="gamepad",
        )
        self.config_description.update({
            "Combat Features": (
                "模板特征名（逗号分隔），任一命中即视为战斗中；默认玩家血条/菱形/E/Q 图标，"
                "清空则永不触发"
            ),
            "Combat Feature Threshold": "Combat Features 的模板匹配阈值",
            "Combat Exit Frames": (
                "入战滞回：已判定战斗中时连续多少帧未命中战斗特征才判定退出（默认 3，"
                "过滤掉血/状态变化导致的模板瞬时掉帧；进入战斗仍是首帧命中即生效）"
            ),
            "Ammo Full Feature": (
                "主角满子弹（六格弹药全亮）的模板特征名；默认 combat_player_ammo_full，"
                "清空 = 不识别（is_player_ammo_full 恒 False）；阈值同上"
            ),
            "Energy Full Feature": (
                "主角能量条（重力势能）满的模板特征名；默认 combat_player_energy_full，"
                "清空 = 不识别（is_player_energy_full 恒 False）；阈值同上"
            ),
            "Execute Prompt Feature": (
                "处决提示读屏模板名（F 键帽 + 红白圆环校验；默认 combat_execute_prompt，"
                "源图 ok_templates/combat_execute_prompt.png）；清空 = 不识别"
                "（is_execute_prompt_visible 恒 False，也不会按 F）；阈值复用 Combat Feature Threshold；"
                "action_available('execute')/try_execute 仅在识别到提示且发键冷却结束时按 F"
            ),
            "Max Combat Seconds": "单轮自动战斗最长秒数（熔断上限，防止战斗检测失效时死循环）",
            "Use Ultimate": "是否释放终结技/大招（Q）",
            "Switch to Healer before and after Combat": "战斗开始前/结束后切到治疗角色",
            "Switch Retry Cooldown": (
                "切人确认超时/队伍暂失识别后保持当前角色输出并等待多少秒再尝试切人（默认 2）"
            ),
            "Assumed Actions": (
                "读屏未校准前盲发（视为可用）的动作，逗号分隔；默认 skill,ultimate"
                "（E 技能 / Q 大招）。execute（F 处决）已改为处决提示读屏门控，不允许盲发"
                "（旧配置里残留 execute 也会被忽略）；留空 = E/Q 也走 action_available（当前恒 False）"
            ),
            "Assumed Action Cooldown": (
                "同一动作两次按键的最小间隔秒（默认 0.5；盲发 E/Q 与处决 F 共用；"
                "只是盲发防连按间隔，不是游戏内技能 CD）"
            ),
            "React to Flash": (
                "自动战斗期间逐帧检测红黄闪光：黄光右键化解、红光 Shift 闪避（默认开）"
            ),
            "Flash Diagnostic Seconds": (
                "闪光轮询诊断日志间隔秒（默认 5，0 关闭）：定期记录轮询帧数/命中次数/颜色像素峰值，"
                "便于实机核对是否在轮询以及阈值是否匹配画面"
            ),
            "Flash Action Cooldown": (
                "视觉与声音同一 kind 的最小反应间隔秒（默认 0.35），防同一段闪光重复按键"
            ),
            "React to Flash Audio": (
                "是否启用声音提示音通道（默认开）；模板/采集不可用时告警一次并退回纯视觉"
            ),
            "Flash Audio Yellow Template": (
                "黄光提示音参考 WAV 路径（默认 assets/sounds/flash_yellow.wav；支持相对项目根或绝对路径）"
            ),
            "Flash Audio Red Template": (
                "红光提示音参考 WAV 路径（默认 assets/sounds/flash_red.wav；支持相对项目根或绝对路径）"
            ),
            "Flash Audio Threshold": (
                "提示音模板 NCC 命中阈值（默认 0.45；当前默认模板为 2026-12-19 视频去变调标定值）"
            ),
            "Flash Audio Cooldown": "同一提示音两次触发的最小间隔秒（默认 0.40）",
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
        # 战斗回合本体在 BaseCombatTask.run_combat_round（与 OneDragonTask 共用）；
        # 这里保留触发器入口名与「未战斗时走 reset_auto_combat」的触发任务口径。
        if not self.in_combat():
            if any(char is not None for char in self.chars) or self.freeze_durations:
                self.reset_auto_combat("not in combat")
            return False
        return self.run_combat_round()
