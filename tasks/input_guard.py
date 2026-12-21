"""只读输入守卫：每次合成输入前检查能不能发（借鉴 ok-spa/Els00Qan 的 input guard 思路）。

在每次点击/按键前以只读方式确认：
- 任务没有被停止或暂停；
- 目标窗口仍在前台；
- 窗口身份没有变化（句柄/PID/客户区尺寸与绑定窗口一致）。

2026-12-20 使用者口径（实机 08:37:03）：外部按住鼠标左键/键盘不再触发 user_busy 让位停止。
当时脚本只发右键化解，左键来自外部却把一条龙停了；现在只要任务未停止、游戏窗口仍在前台、
窗口身份未变就继续发送输入。失焦/停止/换窗口仍 fail closed：返回拒绝，调用方不得发送输入。
本模块不发送任何输入，也不依赖 ok-script，便于离线测试。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class GuardDecision:
    ok: bool
    code: str = ""
    detail: str = ""

    @classmethod
    def allow(cls):
        return cls(True)

    @classmethod
    def deny(cls, code, detail):
        return cls(False, code, detail)


class InputGuard:
    """决定此刻能否再发一次合成输入；不发送输入。"""

    def __init__(self, *, stopped, foreground, window_identity=None):
        self._stopped = stopped
        self._foreground = foreground
        self._window_identity = window_identity or (lambda: True)

    def check(self):
        try:
            if self._stopped():
                return GuardDecision.deny("stopped", "任务已停止或被暂停；未发送输入。")
            if not self._foreground():
                return GuardDecision.deny("not_foreground", "游戏窗口不在前台；未发送输入。")
            if not self._window_identity():
                return GuardDecision.deny(
                    "window_changed", "游戏窗口句柄/PID/客户区尺寸已变化；未发送输入。")
        except Exception as error:
            return GuardDecision.deny(
                "guard_error", f"输入守卫检查失败（{type(error).__name__}）；未发送输入。")
        return GuardDecision.allow()
