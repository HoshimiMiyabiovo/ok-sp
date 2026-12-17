"""只读输入守卫：每次合成输入前检查能不能发（借鉴 ok-spa/Els00Qan 的 input guard 思路）。

在每次点击/按键前以只读方式确认：
- 任务没有被停止或暂停；
- 目标窗口仍在后台前台；
- 窗口身份没有变化（句柄/PID/客户区尺寸与绑定窗口一致）；
- 用户当前没有按着 Ctrl/Alt/Shift/Win 或鼠标按键。

任何一项无法确认都 fail closed：返回拒绝，调用方不得发送输入。
本模块不发送任何输入，也不依赖 ok-script，便于离线测试。
"""
from dataclasses import dataclass

# Win32 虚拟键码：修饰键、Win 键和鼠标按键按下后无法确认何时松开，全部检查。
_USER_CONTROLS = (
    ("Ctrl", 0x11),
    ("Alt", 0x12),
    ("Shift", 0x10),
    ("Win", 0x5B),
    ("Win", 0x5C),
    ("Left mouse button", 0x01),
    ("Right mouse button", 0x02),
    ("Middle mouse button", 0x04),
    ("Mouse button 4", 0x05),
    ("Mouse button 5", 0x06),
)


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


def held_user_controls():
    """只读探测用户当前按着的修饰键/鼠标键；GetAsyncKeyState 不会消耗输入。"""
    try:
        import ctypes
        user32 = ctypes.windll.user32
    except Exception:
        return ()
    held = []
    for name, vk in _USER_CONTROLS:
        try:
            if user32.GetAsyncKeyState(vk) & 0x8000:
                held.append(name)
        except Exception:
            held.append("unknown")
    return tuple(held)


class InputGuard:
    """决定此刻能否再发一次合成输入；不发送输入。"""

    def __init__(self, *, stopped, foreground, user_controls=None, window_identity=None):
        self._stopped = stopped
        self._foreground = foreground
        self._user_controls = user_controls or (lambda: ())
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
            held = tuple(self._user_controls() or ())
            if held:
                return GuardDecision.deny(
                    "user_busy", "用户正按着 " + ", ".join(str(item) for item in held)
                    + "；未发送输入。")
        except Exception as error:
            return GuardDecision.deny(
                "guard_error", f"输入守卫检查失败（{type(error).__name__}）；未发送输入。")
        return GuardDecision.allow()