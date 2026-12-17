"""一键日常编排：只编排已有模块，不实现第二套截图/OCR/输入。

借鉴 Xicheng-Z/ok-sp 的 orchestrator.py。核心安全约定：
- 未确认自动执行授权 → 一个输入都不发；
- 存在 pending → 全停；
- 模块证据等级不够（未实机验证）→ 标 NOT_IMPLEMENTED，禁止自动输入；
- 任一步「结果不明」或「没回主世界」→ 后续模块全部停止，不再发输入。

模块是普通对象，提供 module_id/title/order/evidence 与 run(context) -> ModuleResult。
本类纯逻辑，可离线测试；context 由上层任务注入（含 journal/授权/时钟）。
"""

from time import monotonic

from .evidence import AUTO_EVIDENCE, ModuleResult, ModuleStatus, result_of


class DailyOrchestrator:
    def __init__(self, modules, context, *, clock=monotonic):
        self.modules = sorted(modules, key=lambda m: getattr(m, "order", 100))
        self.context = context
        self.clock = clock
        self.results = []

    def _enabled(self, module):
        config = getattr(self.context, "config", {}) or {}
        key = getattr(module, "config_key", getattr(module, "title", module.module_id))
        return bool(config.get(key, False))  # 默认关闭，与工程「未启用不跑」一致

    def _authorized(self):
        config = getattr(self.context, "config", {}) or {}
        return bool(config.get("自动执行授权", False))

    def _journal(self):
        return getattr(self.context, "journal", None)

    def _has_pending(self):
        journal = self._journal()
        return journal is not None and journal.has_pending()

    def run(self):
        self.results = []
        enabled = [m for m in self.modules if self._enabled(m)]

        if not self._authorized():
            for module in enabled:
                self.results.append(result_of(
                    module, ModuleStatus.NOT_AUTHORIZED, "未确认自动执行授权，未发送任何输入。"))
            return self._finish()

        if self._has_pending():
            message = self._journal().pending_message()
            for module in enabled:
                self.results.append(result_of(module, ModuleStatus.UNCERTAIN, message))
            return self._finish(pending=True, note=message)

        if not enabled:
            return self._finish(note="没有启用任何模块，未执行。")

        deadline = None
        config = getattr(self.context, "config", {}) or {}
        try:
            timeout = float(config.get("总超时（秒）", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        if timeout > 0:
            deadline = self.clock() + timeout

        stopped = False
        for index, module in enumerate(enabled):
            if stopped:
                self.results.append(result_of(module, ModuleStatus.PENDING, "前序步骤停止，未执行。"))
                continue
            if self._has_pending():
                message = self._journal().pending_message()
                self.results.append(result_of(module, ModuleStatus.UNCERTAIN, message))
                self._finish_note = message
                stopped = True
                continue
            if deadline is not None and self.clock() >= deadline:
                self.results.append(result_of(module, ModuleStatus.FAILED, "超过总超时，未执行。"))
                stopped = True
                continue

            evidence = getattr(module, "evidence", None)
            if evidence not in AUTO_EVIDENCE:
                self.results.append(result_of(
                    module, ModuleStatus.NOT_IMPLEMENTED,
                    "尚未实机验证整条闭环，禁止自动输入；只读识别请用独立巡检入口。"))
                continue

            # 模块可能是「保留菜单交接」优化，但只在下一步也实机验证过时才允许。
            following = enabled[index + 1] if index + 1 < len(enabled) else None
            keep_menu = (
                getattr(module, "supports_menu", False) is True
                and following is not None
                and getattr(following, "supports_menu", False) is True
                and getattr(following, "evidence", None) in AUTO_EVIDENCE
            )
            try:
                result = module.run(self.context, keep_menu=keep_menu)
            except Exception as error:  # 单个模块失败不能带崩整条链
                result = result_of(module, ModuleStatus.FAILED, f"{type(error).__name__}: {error}")

            if not isinstance(result, ModuleResult):
                result = result_of(module, ModuleStatus.FAILED, "模块返回了无效结果。")
            if keep_menu and result.status not in (
                    ModuleStatus.COMPLETED, ModuleStatus.SKIPPED):
                result.returned_home = False
            if result.returned_home is False and not getattr(module, "supports_menu", False):
                pass  # 下面按结果统一判定
            self.results.append(result)

            if result.status is ModuleStatus.UNCERTAIN or result.pending:
                self._finish_note = f"{result.display_name()} 结果不明，停止后续自动输入。"
                stopped = True
            elif result.returned_home is not True and not getattr(result, "returned_menu", False):
                # 没确认回主世界就交接，下一个模块会从错误的页面起步。
                self._finish_note = f"{result.display_name()} 未确认返回主界面，停止后续自动模块。"
                stopped = True

        pending = self._has_pending() or any(r.pending for r in self.results)
        note = getattr(self, "_finish_note", "")
        return self._finish(pending=pending, note=note)

    def _finish(self, *, pending=False, note=""):
        if pending:
            status = "uncertain"
        elif any(r.status is ModuleStatus.FAILED for r in self.results):
            status = "failed"
        elif any(r.status in (ModuleStatus.PARTIAL, ModuleStatus.NOT_IMPLEMENTED,
                              ModuleStatus.NOT_AUTHORIZED) for r in self.results):
            status = "partial"
        elif all(r.status in (ModuleStatus.COMPLETED, ModuleStatus.SKIPPED, ModuleStatus.COOLDOWN)
                 for r in self.results) and self.results:
            status = "completed"
        else:
            status = "no_work"
        return {
            "status": status,
            "pending": pending,
            "note": note,
            "modules": [r for r in self.results],
        }
