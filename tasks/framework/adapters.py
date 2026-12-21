"""把页面骨架任务适配成 `DailyOrchestrator` 模块的薄适配器（纯接口，不抓帧不输入）。

`DailyOrchestrator` 约定模块提供 `module_id / title / order / config_key / evidence`
与 `run(context, keep_menu=False) -> ModuleResult`；`PageSkeletonTask` 作为 ok-script
任务，`run()` 必须保持无参签名。适配器只做方法签名转换，证据等级等属性动态透传任务
实例（子类或实机后上调的 evidence 立即生效）。
"""


class SkeletonModuleAdapter:
    def __init__(self, task):
        self.task = task

    @property
    def module_id(self):
        return self.task.module_id

    @property
    def title(self):
        return self.task.title

    @property
    def order(self):
        return self.task.order

    @property
    def config_key(self):
        return self.task.config_key

    @property
    def evidence(self):
        return self.task.evidence

    def run(self, context, *, keep_menu=False):
        return self.task.run_module(context, keep_menu=keep_menu)


def adapt_skeleton_tasks(tasks):
    """批量适配：`adapt_skeleton_tasks([EstateIncomeTask(), ...])`。"""

    return [SkeletonModuleAdapter(task) for task in tasks]
