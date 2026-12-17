"""证据等级、模块状态与动作回执的数据结构（纯逻辑，不依赖 ok-script）。

借鉴 Xicheng-Z/ok-sp 的 contracts.py：核心是「没有实机证据的模块不许发输入」。
本工程红线（AGENTS.md）：未取证的页面只做只读识别，故 AUTO_EVIDENCE 只包含
显式标注为实机验证过的等级，PLANNED/BLOCKED 一律禁止自动输入。
"""

from dataclasses import dataclass, field
from enum import Enum


class EvidenceLevel(str, Enum):
    """模块当前具备的验证等级，只能由实机取证上调，不能凭猜测上调。"""

    BLOCKED = "blocked"            # 未取证/被红线挡住，禁止自动输入
    PLANNED = "planned"            # 只写了流程，未跑过
    OFFLINE_VERIFIED = "offline"   # 离线夹具/回放验证，未实机
    LIVE_PARTIAL = "live_partial"  # 实机跑通过部分步骤
    LIVE_VERIFIED = "live_verified"  # 实机整条闭环验证过


# 只有实机验证过的等级才允许自动点击；离线验证仅够只读识别。
AUTO_EVIDENCE = frozenset({EvidenceLevel.LIVE_PARTIAL, EvidenceLevel.LIVE_VERIFIED})
READONLY_EVIDENCE = frozenset({EvidenceLevel.OFFLINE_VERIFIED} | AUTO_EVIDENCE)


class ModuleStatus(str, Enum):
    PENDING = "pending"
    NOT_AUTHORIZED = "not_authorized"
    NOT_IMPLEMENTED = "not_implemented"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    COOLDOWN = "cooldown"
    PARTIAL = "partial"
    UNCONFIRMED = "unconfirmed"
    UNCERTAIN = "uncertain"
    FAILED = "failed"
    NOT_RETURNED = "not_returned"


@dataclass(frozen=True)
class ActionPlan:
    """一次待提交动作。坐标不在这里保存，必须由新鲜帧重新确认。"""

    module_id: str
    action_id: str
    expected_page: str
    target_key: str
    expected_effect: str
    mutating: bool = False
    timeout: float = 5.0


@dataclass(frozen=True)
class ActionReceipt:
    action_id: str
    dispatched: bool
    verified: bool = False
    uncertain: bool = False
    message: str = ""


@dataclass
class ModuleResult:
    module_id: str
    status: ModuleStatus
    title: str = ""
    evidence: EvidenceLevel = EvidenceLevel.PLANNED
    actions: int = 0
    verified_actions: int = 0
    returned_home: bool | None = None
    note: str = ""
    pending: bool = False

    def display_name(self) -> str:
        return self.title or self.module_id


def result_of(module, status, note="", **fields):
    """按模块声明的证据等级快速构造结果，避免各模块手写重复字段。"""

    return ModuleResult(
        module_id=module.module_id,
        status=status,
        title=getattr(module, "title", ""),
        evidence=getattr(module, "evidence", EvidenceLevel.PLANNED),
        note=note,
        **fields,
    )
