"""页面骨架统一基类（2026-12-19 完善）：读屏 → 规则判定 → 坐标点击 → 回执核验 → 账本落盘。

原先 7 个骨架任务各自只做「开关/坐标检查 + 打印未实现」，`estate_rules` / `sign_rules` /
`detective_rules` 这些纯逻辑只在离线测试里用，没有接进任务流程。现在统一由
`PageSkeletonTask` 提供一条完整、但**默认不接线**的骨架管线：

1. 默认关闭（`启用Xxx=False`）、坐标留空、`evidence=PLANNED`、任务页隐藏（原红线不变）；
2. `page_unavailable_reason` 非空（页面读数/进入页面未实机取证）→ 在 attach 和任何输入前
   直接返回 `NOT_IMPLEMENTED`，一个键都不发；
3. 只有子类覆写 `read_view()`（从 OCR/模板读数构造结构化视图并清空 unavailable 说明）
   才进入决策；`read_view()` 返回 None 同样拒绝输入（`UNCONFIRMED`）；
4. 决策与回执一律调用规则模块的纯函数（子类 `decide` / `verify` 只做映射，不写第二套判定）；
5. 点击前必须：对应坐标已配置（坐标解析同旧实现）+ `ActionJournal` pending；点击后取新帧
   并用 `FrameGate` 拒绝复用旧帧，`verify` 通过才 `confirm`；读数缺失/校验失败
   `mark_uncertain` + 截图 + 全量 OCR 后如实失败；
6. `tasks.framework.adapters.SkeletonModuleAdapter` 把骨架接进 `DailyOrchestrator`：
   `evidence=PLANNED` 时编排器仍直接标 `NOT_IMPLEMENTED` 且不调用模块。

接新页面实机取证的顺序不变：确认 ACE 口径 → 截图补 `ok_templates/` 夹具 → 覆写
`read_view()`（必要时补坐标/文案配置）→ 单独手跑验证 → 最后才上调 `evidence`。
"""

import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.framework.evidence import EvidenceLevel, ModuleStatus, result_of
from tasks.framework.frame_gate import FrameGate, StaleFrameError
from tasks.framework.journal import PendingOperationError
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase

# 点击点框（屏幕比例半宽/半高），与旧骨架的 0.004 一致
POINT_BOX_SIZE = 0.004
DEFAULT_CLAIM_SETTLE_SEC = 0.8


class PageSkeletonTask(GameTaskBase):
    """页面骨架共用流程：子类填 `read_view` / `decide` / `verify` / `point_key_for`。"""

    module_id = "skeleton"
    title = "页面骨架"
    order = 100
    config_key = "启用骨架"
    evidence = EvidenceLevel.PLANNED
    page_name = "骨架页"
    # 非空 → 页面读数/导航尚未实机取证，run_module 在 attach/输入前直接拒绝
    page_unavailable_reason = "页面读数与进入页面流程未实机取证（骨架占位）"
    default_settle_seconds = DEFAULT_CLAIM_SETTLE_SEC

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 未取证骨架默认不在任务页显示；实机取证完成后置回 True
        self.visible = False

    # ---------------- 配置 ----------------

    def skeleton_defaults(self, extra=None):
        """合并骨架公共配置与各页面自己的开关/坐标项，并补配置说明。"""

        defaults = {
            self.config_key: False,
            "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
            "Main World Threshold": 0.70,
            "UI Timeout": 15,
            "Claim Settle Seconds": self.default_settle_seconds,
        }
        defaults.update(extra or {})
        self.default_config.update(defaults)
        self.config_description.update({
            self.config_key: (
                f"是否启用「{self.page_name}」骨架（默认关闭；需先实机取证读数、坐标与回执，"
                "单独手跑通过后才上调 evidence）"),
            "Claim Settle Seconds": "点击领取后等待画面回执的秒数（默认 0.8）",
        })

    def _require_admin(self):
        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")

    def _configured_point(self, key):
        """从配置读一个点击点 (x, y)（屏幕比例 0..1）；未配置/非法返回 None。"""

        raw = str(self.config.get(key) or "").strip()
        if not raw:
            return None
        parts = [p.strip() for p in raw.replace("，", ",").split(",")]
        if len(parts) != 2:
            return None
        try:
            x, y = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        return (x, y)

    # ---------------- 子类钩子（默认一律拒绝输入） ----------------

    def read_view(self):
        """当前页面的结构化读数；未接入/读数不完整必须返回 None。"""
        return None

    def decide(self, view):
        """返回动作名（如 claim / milestone / income / gift:60）或 skip / unknown。"""
        return "unknown"

    def verify(self, before, after, action):
        """回执核验：只认前后两帧读数的显式变化，规则来自 *_rules 纯函数。"""
        return False

    def point_key_for(self, action):
        """该动作对应的点击坐标配置键；未配置/未知动作返回 None。"""
        return None

    def action_effect(self, action):
        return f"{self.page_name} {action} 回执（前后读数核验）"

    # ---------------- 骨架管线 ----------------

    def _fresh_stamp(self):
        executor = getattr(self, "executor", None)
        stamp = getattr(executor, "_last_frame_time", None)
        if isinstance(stamp, (int, float)) and stamp > 0:
            return float(stamp)
        return time.monotonic()

    def _gate(self):
        gate = getattr(self, "_skeleton_frame_gate", None)
        if gate is None:
            gate = FrameGate()
            self._skeleton_frame_gate = gate
        return gate

    def _note_result(self, status, note, **fields):
        self.log_info(f"[{self.page_name}] {note}")
        return result_of(self, status, note, **fields)

    def run_module(self, context=None, *, keep_menu=False):
        """执行一次骨架模块并返回 ModuleResult（编排器与手动 run() 共用）。"""

        self._require_admin()
        if not self._cfg_bool(self.config_key, False):
            return self._note_result(
                ModuleStatus.SKIPPED, f"未启用（{self.config_key}=False），跳过")

        journal = getattr(context, "journal", None)
        try:
            if journal is not None:
                journal.assert_clear()
            else:
                self._assert_claim_journal_clear()
        except PendingOperationError as exc:
            raise TaskDisabledException(
                f"{exc} 请人工核对到账后清理待核验记录再运行。") from exc

        reason = str(self.page_unavailable_reason or "").strip()
        if reason:
            return self._note_result(
                ModuleStatus.NOT_IMPLEMENTED, f"未实机取证：{reason}；未发送输入")

        self._attach_game()
        self._ensure_main_world(self.page_name, f"{self.module_id}_not_main_world")

        gate = self._gate()
        gate.reset()
        self._foreground_frame()
        try:
            gate.accept(self._fresh_stamp())
        except StaleFrameError:
            return self._note_result(
                ModuleStatus.UNCONFIRMED, "取不到有效页面帧时间戳，未发送输入")

        before = self.read_view()
        if before is None:
            return self._note_result(
                ModuleStatus.UNCONFIRMED, "页面读数缺失/不完整，未发送输入",
                returned_home=bool(self._is_main_world()))

        action = self.decide(before)
        if action in (None, "", "skip"):
            return self._note_result(
                ModuleStatus.SKIPPED, "规则判定无需领取（skip），未发送输入",
                returned_home=bool(self._is_main_world()))
        if action == "unknown":
            return self._note_result(
                ModuleStatus.UNCONFIRMED, "页面读数证据不足/冲突（unknown），未发送输入",
                returned_home=bool(self._is_main_world()))

        point_key = self.point_key_for(action)
        point = self._configured_point(point_key) if point_key else None
        if point is None:
            return self._note_result(
                ModuleStatus.NOT_IMPLEMENTED,
                f"未配置坐标 {point_key or '（无对应配置键）'}，拒绝点击并跳过",
                returned_home=bool(self._is_main_world()))

        settle = max(0.0, self._cfg_float("Claim Settle Seconds", self.default_settle_seconds))
        token = self._begin_claim(
            self.module_id, str(action), self.page_name, point_key,
            self.action_effect(action))
        try:
            self._ensure_foreground()
            box = self.box_of_screen(
                point[0], point[1], width=POINT_BOX_SIZE, height=POINT_BOX_SIZE,
                name=f"{self.module_id}_{action}")
            self.click(box, after_sleep=settle)
            self._foreground_frame()
            gate.accept(self._fresh_stamp())
            after = self.read_view()
        except TaskDisabledException:
            self._mark_claim_uncertain(token, "点击后、核验回执前任务停止或输入被拒绝")
            raise
        except StaleFrameError:
            self._mark_claim_uncertain(token, "点击后画面未更新（仍是旧帧），无法核验回执")
            self._fail_with_evidence(
                f"[{self.page_name}] 点击 {point_key} 后画面帧没有更新，无法核验回执",
                f"{self.module_id}_stale_frame")
        except Exception as exc:
            self._mark_claim_uncertain(token, f"点击后处理回执异常: {exc}")
            raise

        if after is None:
            self._mark_claim_uncertain(token, "点击后页面读数缺失，无法核验回执")
            self._fail_with_evidence(
                f"[{self.page_name}] 点击 {point_key} 后未取得页面读数，无法核验回执",
                f"{self.module_id}_unverified")
        if not self.verify(before, after, action):
            self._mark_claim_uncertain(token, "前后读数未通过回执规则")
            self._fail_with_evidence(
                f"[{self.page_name}] 点击 {point_key} 后的画面回执与规则不符（{action}）",
                f"{self.module_id}_verify_failed")

        self._confirm_claim(token, f"{self.page_name} {action} 回执核验通过")
        self.log_info(f"[{self.page_name}] {action} 回执核验通过，已清除待核验记录")
        returned_home = bool(self._is_main_world())
        return result_of(
            self, ModuleStatus.COMPLETED, f"{action} 已执行且回执核验通过",
            actions=1, verified_actions=1, returned_home=returned_home)

    def run(self):
        result = self.run_module()
        self.log_info(f"[{self.page_name}] 骨架执行结果: {result.status.value} {result.note}")
        return result
