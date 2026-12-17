"""待核验操作写盘：结果不明时留下记录，任何后续运行都不得自动清除。

借鉴 Xicheng-Z/ok-sp 的 journal.py 与 yibo/ok-spa 的 estate_guard.py，合并成
一个更简单、可离线测试的实现。核心约定：

1. 点击「可能改游戏状态」的按钮前先写记录（begin），原子写 + fsync；
2. 只有画面明确证明回执才 confirm 删除；证据不足就 mark_uncertain 保留；
3. 只要记录存在，assert_clear() 就拒绝任何新的自动输入——跨运行、跨模块生效；
4. 清除是**人工核对后的显式操作**，不是配置项，脚本永不自动绕过。

本模块只操作 JSON 文件，不抓帧不点击，便于单元测试。
"""

import json
import os
from datetime import datetime
from pathlib import Path

DEFAULT_PENDING_PATH = Path("configs/daily-pending.json")


class PendingOperationError(RuntimeError):
    """存在未核验操作时抛出，调用方必须停止自动输入。"""


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ActionJournal:
    """单文件 pending 账本。路径可注入（测试传临时目录）。"""

    def __init__(self, path=DEFAULT_PENDING_PATH):
        self.path = Path(path)

    # ---------- 门控 ----------

    def has_pending(self):
        return self.path.exists()

    def pending_message(self):
        if not self.path.exists():
            return ""
        record = self._read()
        detail = str(record.get("uncertain") or record.get("expected_effect") or "")
        suffix = f"（{detail}）" if detail else ""
        return f"存在未核验的日常操作记录{suffix}，禁止新的自动输入；请先人工核对后删除该文件。"

    def assert_clear(self):
        message = self.pending_message()
        if message:
            raise PendingOperationError(message)

    # ---------- 写入 ----------

    def begin(self, plan):
        """点击前留痕；已有 pending 时拒绝。返回 token 供 confirm 校验。"""

        self.assert_clear()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        token = f"{plan.module_id}:{plan.action_id}:{os.getpid()}"
        record = {
            "token": token,
            "module_id": plan.module_id,
            "action_id": plan.action_id,
            "target_key": plan.target_key,
            "expected_page": plan.expected_page,
            "expected_effect": plan.expected_effect,
            "created_at": _now(),
            "uncertain": "",
        }
        # 'x' 独占创建：并发/重复 begin 会直接失败，不会覆盖既有 pending。
        with self.path.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        return token

    def confirm(self, token, evidence=""):
        """画面证明回执后删除记录；token 不符或缺证据都保留。"""

        record = self._read()
        if record.get("token") != token:
            raise PendingOperationError("待核验记录与本次回执不匹配，保留原记录。")
        if not str(evidence).strip():
            raise PendingOperationError("缺少核验证据，不能清除待核验记录。")
        self.path.unlink()

    def mark_uncertain(self, token, reason):
        """结果不明：在记录里写明原因，保留文件等待人工处理。"""

        record = self._read()
        if record.get("token") != token:
            return
        record["uncertain"] = str(reason)
        record["updated_at"] = _now()
        self._atomic_write(record)

    # ---------- 内部 ----------

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            # 读不出来一律视为门未开，绝不因为文件损坏就放行。
            raise PendingOperationError("待核验记录无法读取，保留原记录并停止输入。") from error
        if not isinstance(data, dict):
            raise PendingOperationError("待核验记录格式异常，保留原记录并停止输入。")
        return data

    def _atomic_write(self, data):
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self.path)


class NoPendingJournal:
    """只读/离线回放用的空实现，不碰真实 pending 文件。"""

    def has_pending(self):
        return False

    def pending_message(self):
        return ""

    def assert_clear(self):
        return None
