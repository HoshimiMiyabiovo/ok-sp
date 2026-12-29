"""启动器链路与游戏内任务共用的基类：Pynput 抓帧/输入、输入守卫、前台保证、可中断等待与失败取证。"""

from contextlib import contextmanager
import ctypes
import os
import re
import time

import cv2
from ok import BaseTask, TaskDisabledException, og
from ok.device.interaction import PynputInteraction
from ok.feature.Box import Box

from tasks import foreground_guard, game_env, process_guard
from tasks.framework.evidence import ActionPlan
from tasks.framework.journal import ActionJournal, PendingOperationError
from tasks.input_guard import InputGuard
from tasks.privacy import mask_private_frame, scrub_text
from tasks.robust_vision import find_template_matches

# 游戏本体：UE Shipping 进程。引导壳 SilverPalaceClient.exe 拉起它后退出，不能当游戏进程。
# 唯一真相在 tasks/game_env.py（全局设置页「游戏安装」的默认值），这里沿用旧名字导出。
GAME_EXE = game_env.GAME_EXE
HEARTBEAT_INTERVAL = 30
# 主世界 HUD 特征（assets/templates 里的切片名，必须同时命中）：
# 左上 H、右上 Alt、右下 Tab 三个键位提示，来自 ok_templates/main_world.png（UID 已脱敏）
DEFAULT_MAIN_WORLD_FEATURES = "main_world_key_h,main_world_key_alt,main_world_key_tab"
# ESC 菜单已打开的判据：前两个入口文案同时命中（2026-12-27 实机 ESC 菜单：城中大事/待办事项/
# 角色/搭档/商城/破幕/侦探行令/地图/城中动向/背包/委托/阶段计划/同谋/能力映现/地产/银河商港/线索板）
ESC_MENU_MARKER_TEXTS = ("城中大事", "待办事项")
# 进游戏后的抓帧/交互：游戏内 UI 只接受真实输入，Pynput 要求窗口前台
GAME_CAPTURE_CONFIG = {
    "windows": {
        "exe": GAME_EXE,
        "interaction": "Pynput",
        "capture_method": ["WGC", "BitBlt_RenderFull", "BitBlt"],
    }
}

# 游戏内模态按钮的慢速 Pynput 点击口径（2026-12-16 更新弹窗实机；2026-12-20「战斗失败」页
# 「复苏」一次性取证同样用 20 步平滑 + 悬停 0.35s + 按住 0.15s，框中心 960,989@1080p）。
GAME_DIALOG_HOLD_SEC = 0.15

# 2026-12-28 实机（白银之城 ESC 菜单第二页箭头、事务所门口「对话」提示）：这类屏幕提示/翻页
# 按钮用框架 PostMessage click 与不按 Alt 的 Pynput 点击都不生效，必须按住 Alt（显示光标）
# 后用 Pynput 平滑慢点才触发；先按 Alt 约 0.35s 再点，点完 0.15s 松开。
CURSOR_CLICK_KEY = "alt"
CURSOR_CLICK_PRE_SEC = 0.35
CURSOR_CLICK_POST_SEC = 0.15

# 切前台重试上限（秒）。2026-12-25 实机：启动器隐藏窗口占着前台时 ok 的
# bring_to_front 被 Windows 拒绝，而 Pynput 非前台时 TaskExecutor.sleep 只空转不计时，
# next_frame() 会永久阻塞（当天卡 26 分钟）。所以取帧前必须强切成功，重试到上限仍失败
# 就走失败取证退出，绝不带着非前台状态进入 next_frame()。
FOREGROUND_SWITCH_TIMEOUT = 10.0
FOREGROUND_RETRY_INTERVAL = 0.5
# 游戏窗口刚创建时可能暂时 IsWindowVisible=False（标题也为空）；这不同于「被别的窗口
# 占着前台」，不能按 10s 切前台上限立即熔断，也不能死等 26 分钟，单独给窗口显示预算。
WINDOW_VISIBLE_TIMEOUT = 120.0
WINDOW_VISIBLE_LOG_INTERVAL = 15.0


def pynput_slow_click(abs_x, abs_y, hold=GAME_DIALOG_HOLD_SEC, steps=20, step_sleep=0.03, settle=0.35):
    """Pynput 平滑移到屏幕绝对坐标，悬停后按住 hold 秒再松开。

    2026-12-16 实机（1.0.0.28 更新完成弹窗）：pyautogui 单点无反应；Pynput SendInput
    20 步平滑移动 + 悬停 0.35s + 按住 0.15s 正常点中并触发客户端重启。这是游戏内模态
    弹窗的实机口径，不要换成瞬移 + 0.01~0.02s 短按（框架 click 默认值点不中）。
    """
    from pynput.mouse import Button, Controller

    controller = Controller()
    start_x, start_y = controller.position
    for i in range(1, steps + 1):
        x = round(start_x + (abs_x - start_x) * i / steps)
        y = round(start_y + (abs_y - start_y) * i / steps)
        controller.position = (x, y)
        time.sleep(step_sleep)
    controller.position = (abs_x, abs_y)
    time.sleep(settle)
    controller.press(Button.left)
    time.sleep(hold)
    controller.release(Button.left)


# 相对鼠标位移（转镜头）：Win32 mouse_event(MOUSEEVENTF_MOVE)。PynputInteraction.move 是
# SetCursorPos 绝对定位，UE 游戏镜头不认绝对坐标；而裸连发 SendInput/mouse_event 不归中时，
# 光标一旦不在游戏客户区内或同向连发撞到屏幕边缘，后续相对位移会被系统边界截断为 0。
# 参考同生态实机经验：单次相对位移走 mouse_event(MOUSEEVENTF_MOVE)；横向转镜头由
# GameTaskBase.turn_camera_horizontal 按半窗宽拆段、每段前将光标锚定在游戏客户区内并
# 留边距且短暂稳定，转完放回窗口正中，同时全程经 GameTaskBase 输入守卫校验。
_MOUSEEVENTF_MOVE = 0x0001
CAMERA_CURSOR_MARGIN = 8
CAMERA_ANCHOR_SETTLE_SEC = 0.07
CAMERA_CHUNK_PAUSE_SEC = 0.07


def compute_camera_anchor_x(width, dx, margin=CAMERA_CURSOR_MARGIN):
    """返回游戏客户区内最接近中线、且整段 dx 不触碰左右边界的起点 x；放不下返回 None。"""
    width = int(width)
    dx = int(dx)
    margin = max(0, int(margin))
    low = max(margin, margin - dx)
    high = min(width - 1 - margin, width - 1 - margin - dx)
    if low > high:
        return None
    return min(max(width // 2, low), high)


def split_camera_turn_chunks(dx, max_chunk):
    """将大幅横向相对位移拆成多段，每段绝对值不超过 max_chunk，保留符号且总和不变。"""
    dx = int(dx)
    max_chunk = max(1, int(max_chunk))
    if dx == 0:
        return []
    sign = 1 if dx > 0 else -1
    remaining = abs(dx)
    chunks = []
    while remaining > 0:
        part = min(remaining, max_chunk)
        chunks.append(sign * part)
        remaining -= part
    return chunks


def build_l_drag_waypoints(start, end, mode="horizontal_first", elbow_offset=0.0):
    """构造从 start 到 end 的 L 形拖拽三路点（起点、拐点、终点）。"""
    sx, sy = int(round(start[0])), int(round(start[1]))
    ex, ey = int(round(end[0])), int(round(end[1]))
    offset = int(round(elbow_offset))
    resolved = str(mode or "horizontal_first").strip().lower()
    if resolved == "auto":
        resolved = "horizontal_first" if abs(ex - sx) >= abs(ey - sy) else "vertical_first"
    if resolved == "vertical_first":
        elbow = (sx + offset, ey)
    else:
        elbow = (ex, sy + offset)
    return [(sx, sy), elbow, (ex, ey)]


def interpolate_polyline_points(waypoints, steps_per_segment=12):
    """按段对折线路点做线性插值并去除连续重复点。"""
    raw = [(int(round(p[0])), int(round(p[1]))) for p in (waypoints or ())]
    if len(raw) <= 1:
        return raw
    steps = max(1, int(steps_per_segment))
    result = [raw[0]]
    for idx in range(len(raw) - 1):
        ax, ay = raw[idx]
        bx, by = raw[idx + 1]
        for step in range(1, steps + 1):
            px = int(round(ax + (bx - ax) * step / steps))
            py = int(round(ay + (by - ay) * step / steps))
            if (px, py) != result[-1]:
                result.append((px, py))
    return result


def send_relative_mouse_move(dx, dy):
    """用 Win32 mouse_event(MOUSEEVENTF_MOVE) 发送相对鼠标位移；非 Windows 直接拒绝。"""
    if os.name != "nt":
        raise TaskDisabledException("相对鼠标移动只支持 Windows")
    dx, dy = int(dx), int(dy)
    if dx == 0 and dy == 0:
        return True
    try:
        import win32api
        import win32con
        win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, dx, dy, 0, 0)
        return True
    except ImportError:
        ctypes.windll.user32.mouse_event(
            _MOUSEEVENTF_MOVE, ctypes.c_long(dx), ctypes.c_long(dy), 0, 0)
        return True
    except Exception:
        return False


@contextmanager
def delegated_task_run(task):
    """同步调用另一个任务实例的 run() 时使用的标记。

    该实例不在 executor 的 onetime 队列里（`_enabled` 为 False 属常态），
    但输入守卫要看的是「宿主当前任务」是否仍在运行。`AutoStartGameTask`
    调 `LauncherTask.run()` 属于这一类：不标会让 LauncherTask 点击启动器
    按钮时被 `GameTaskBase._is_task_stopped` 误判为 stopped 而拒绝输入。
    """
    depth = getattr(task, "_delegated_call_depth", 0)
    task._delegated_call_depth = depth + 1
    try:
        yield task
    finally:
        task._delegated_call_depth = max(0, depth)


class GameTaskBase(BaseTask):
    """游戏窗口任务的公共工具：配置读取、可中断等待、Pynput 切换、前台取帧与失败取证。"""

    def _cfg_int(self, key, default):
        try:
            return int(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key, default):
        try:
            return float(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _cfg_bool(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")

    # ---------------- 输入守卫 / 窗口身份 ----------------

    def _is_task_stopped(self):
        try:
            if self.exit_is_set():
                return True
            executor = getattr(self, "executor", None)
            if getattr(executor, "paused", False):
                return True
            current = getattr(executor, "current_task", None)
            if current is not None and getattr(current, "_enabled", True) is False:
                return True
            if getattr(self, "_delegated_call_depth", 0) > 0:
                # 被 AutoStartGameTask 这类已启用宿主任务同步调起的实例自己不在
                # executor 的 onetime 队列里（_enabled=False 是常态）：此时以当前
                # 正在执行的任务是否仍在跑为准，不能把宿主任务误判成「已停止」。
                return current is None
            if getattr(self, "_enabled", True) is False:
                return True
            return False
        except Exception:
            return True

    def _is_window_foreground(self):
        try:
            window = self.hwnd
            return bool(window and window.is_foreground())
        except Exception:
            return False

    def _window_handle(self):
        try:
            handle = getattr(self.hwnd, "hwnd", 0)
        except Exception:
            return 0
        return handle if isinstance(handle, int) and handle > 0 else 0

    def _window_identity_ok(self):
        identity = getattr(self, "_window_identity", None)
        if identity is None:
            # 真实窗口必须已经记录身份；单测桩/未绑定窗口没有整型句柄，不拦
            return not self._window_handle()
        hwnd, pid, width, height = identity
        try:
            import win32gui
            import win32process
            if not win32gui.IsWindow(hwnd):
                return False
            if win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                return False
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            return (right - left, bottom - top) == (width, height)
        except Exception:
            return False

    def _capture_window_identity(self):
        hwnd = self._window_handle()
        if not hwnd:
            self._window_identity = None
            return
        try:
            import win32gui
            import win32process
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            self._window_identity = (hwnd, int(pid), int(right - left), int(bottom - top))
        except Exception as exc:
            self._window_identity = None
            self.log_info(f"记录窗口身份失败（后续输入会被守卫拒绝）: {exc}")

    def _refresh_stale_window_identity(self):
        """只在旧窗口句柄已经失效（IsWindow=False）时重新记录身份。

        触发任务（AutoCombatTask）不像一次性任务那样每次走 `_attach_game()`：游戏重启后
        旧句柄销毁、新窗口出现，这里允许换绑；旧窗口还活着但 PID/尺寸/前台变了的场景
        一律维持原身份并让守卫拒绝输入，不放宽校验。
        """
        hwnd = self._window_handle()
        if not hwnd:
            return
        identity = getattr(self, "_window_identity", None)
        if identity is None:
            self._capture_window_identity()
            return
        try:
            import win32gui
            if win32gui.IsWindow(identity[0]):
                return
        except Exception:
            return
        self._capture_window_identity()

    def _input_guard(self):
        guard = getattr(self, "_input_guard_obj", None)
        if guard is None:
            guard = InputGuard(
                stopped=self._is_task_stopped,
                foreground=self._is_window_foreground,
                window_identity=self._window_identity_ok,
            )
            self._input_guard_obj = guard
        return guard

    def _authorize_input(self):
        decision = self._input_guard().check()
        if not decision.ok:
            self.log_info(f"输入守卫拒绝输入: {decision.code} {decision.detail}")
            raise TaskDisabledException(
                f"输入守卫拒绝发送输入（{decision.code}）：{decision.detail}")
        return decision

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
              down_time=0.02, after_sleep=0, key='left', hcenter=False, vcenter=False):
        self._authorize_input()
        return super().click(
            x, y, move_back=move_back, name=name, interval=interval, move=move,
            down_time=down_time, after_sleep=after_sleep, key=key,
            hcenter=hcenter, vcenter=vcenter)

    def slow_click_box(self, box, hold=GAME_DIALOG_HOLD_SEC, click_function=None):
        """游戏内模态按钮的慢速 Pynput 点击：平滑移动 + 悬停 + 按住 hold 秒。

        框中心经当前截图目标的 get_abs_cords 换算成屏幕绝对坐标；非 Pynput（未切交互/测试桩）
        退回框架 click，不绕过交互层直接发输入。_ensure_foreground/_authorize_input 与启动器
        _slow_click_box 同一口径。
        """
        self._ensure_foreground()
        self._authorize_input()
        center_x = int(box.x + box.width / 2)
        center_y = int(box.y + box.height / 2)
        interaction = getattr(self.executor, "interaction", None)
        capture = getattr(interaction, "capture", None)
        get_abs = getattr(capture, "get_abs_cords", None)
        if isinstance(interaction, PynputInteraction) and callable(get_abs):
            abs_x, abs_y = get_abs(center_x, center_y)
            (click_function or pynput_slow_click)(int(abs_x), int(abs_y), hold=hold)
            return True
        return self.click(center_x, center_y, down_time=hold, after_sleep=1)

    def cursor_click_box(self, box, hold=GAME_DIALOG_HOLD_SEC, click_function=None):
        """按住 Alt 显示光标后用 Pynput 平滑点击屏幕提示/翻页按钮（2026-12-28 实机口径）。

        与 slow_click_box 一样先过 _ensure_foreground/_authorize_input；Alt 一定在 finally 松开。
        非 Pynput（单测桩/未切交互）退回框架 click，不绕过交互层。
        """
        self._ensure_foreground()
        self._authorize_input()
        center_x = int(box.x + box.width / 2)
        center_y = int(box.y + box.height / 2)
        interaction = getattr(self.executor, "interaction", None)
        capture = getattr(interaction, "capture", None)
        get_abs = getattr(capture, "get_abs_cords", None)
        if isinstance(interaction, PynputInteraction) and callable(get_abs):
            abs_x, abs_y = get_abs(center_x, center_y)
            self.send_key_down(CURSOR_CLICK_KEY)
            try:
                time.sleep(CURSOR_CLICK_PRE_SEC)
                (click_function or pynput_slow_click)(int(abs_x), int(abs_y), hold=hold)
                time.sleep(CURSOR_CLICK_POST_SEC)
            finally:
                self.send_key_up(CURSOR_CLICK_KEY)
            return True
        return self.click(center_x, center_y, down_time=hold, after_sleep=1)

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        self._authorize_input()
        return super().send_key(key, down_time=down_time, interval=interval, after_sleep=after_sleep)

    def send_key_down(self, key, after_sleep=0):
        self._authorize_input()
        return super().send_key_down(key, after_sleep=after_sleep)

    def send_key_up(self, key, after_sleep=0):
        # 松开按键不拦截：失焦/停止时也必须把已按下的键放开
        return super().send_key_up(key, after_sleep=after_sleep)

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        # 重击（BaseChar.heavy_attack）走 mouse_down/up，按下前同样必须过守卫
        self._authorize_input()
        return super().mouse_down(x, y, name=name, key=key)

    def move(self, x, y):
        self._authorize_input()
        return super().move(x, y)

    def scroll(self, x, y, count):
        # 鼠标滚轮同样是真实输入（2026-12-27：活动面板左栏页签列表要滚动才看得到
        # 「十四日推演」），发之前必须过守卫；count<0 向下滚、>0 向上滚
        self._authorize_input()
        return super().scroll(x, y, count)

    def swipe(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        self._authorize_input()
        return super().swipe(
            from_x, from_y, to_x, to_y,
            duration=duration, after_sleep=after_sleep, settle_time=settle_time,
        )

    def drag_path(self, waypoints, *, hold_start=0.08, step_sleep=0.015,
                  steps_per_segment=12, settle_end=0.12, after_sleep=0.35, key="left"):
        """按多段折线路点执行受守卫的平滑拖拽，确保异常/失焦时一定释放鼠标键。"""
        pts = [(int(round(p[0])), int(round(p[1]))) for p in (waypoints or ())]
        if len(pts) < 2:
            raise ValueError("drag_path 至少需要 2 个路点")
        self._ensure_foreground()
        self._authorize_input()
        steps = max(1, int(steps_per_segment))
        interaction = getattr(getattr(self, "executor", None), "interaction", None)
        capture = getattr(interaction, "capture", None)
        get_abs = getattr(capture, "get_abs_cords", None)
        if isinstance(interaction, PynputInteraction) and callable(get_abs):
            from pynput.mouse import Button, Controller

            button = Button.right if key == "right" else (Button.middle if key == "middle" else Button.left)
            controller = Controller()
            abs_pts = [tuple(int(round(v)) for v in get_abs(x, y)) for x, y in pts]
            controller.position = abs_pts[0]
            if hold_start > 0:
                self._safe_sleep(hold_start)
            controller.press(button)
            try:
                for idx in range(len(abs_pts) - 1):
                    self._authorize_input()
                    seg_pts = interpolate_polyline_points([abs_pts[idx], abs_pts[idx + 1]], steps)
                    for px, py in seg_pts[1:]:
                        controller.position = (px, py)
                        if step_sleep > 0:
                            time.sleep(step_sleep)
                if settle_end > 0:
                    self._safe_sleep(settle_end)
            finally:
                controller.release(button)
            if after_sleep > 0:
                self._safe_sleep(after_sleep)
            return True

        x0, y0 = pts[0]
        self.move(x0, y0)
        if hold_start > 0:
            self._safe_sleep(hold_start)
        self.mouse_down(x0, y0, key=key)
        try:
            for idx in range(len(pts) - 1):
                self._authorize_input()
                seg_pts = interpolate_polyline_points([pts[idx], pts[idx + 1]], steps)
                for px, py in seg_pts[1:]:
                    self.move(px, py)
                    if step_sleep > 0:
                        time.sleep(step_sleep)
            if settle_end > 0:
                self._safe_sleep(settle_end)
        finally:
            self.mouse_up(key=key)
        if after_sleep > 0:
            self._safe_sleep(after_sleep)
        return True

    def move_mouse_relative(self, dx, dy=0):
        """相对移动鼠标：与 click/send_key 一样先过输入守卫，再发 mouse_event 相对位移。"""
        self._authorize_input()
        return send_relative_mouse_move(int(dx), int(dy))

    def turn_camera_horizontal(self, dx):
        """横向转镜头：按半窗宽拆段，每段前归中/安全锚定并稳定后发相对位移，转完回窗口正中。

        避免光标落在游戏窗口外或连发撞边导致相对位移被系统截断为 0；无真实窗口句柄（单测桩）
        时直接委派给 `move_mouse_relative(dx, 0)`。
        """
        dx = int(dx)
        if dx == 0:
            return True
        hwnd = self._window_handle()
        if not hwnd:
            return self.move_mouse_relative(dx, 0)
        self._authorize_input()
        try:
            import win32api
            import win32con
            import win32gui
        except ImportError:
            return self.move_mouse_relative(dx, 0)
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
        except Exception as exc:
            self.log_info(f"读取游戏客户区尺寸失败，无法转镜头: {exc}")
            return False
        width = int(right - left)
        height = int(bottom - top)
        margin = CAMERA_CURSOR_MARGIN
        if width <= 2 * margin + 2 or height <= 2 * margin + 2:
            self.log_info(f"游戏客户区尺寸异常（{width}x{height}），无法转镜头")
            return False
        # 单段位移不超过半个窗口宽减边距，确保每段均可从窗口正中出发且落点不触碰客户区边缘
        max_chunk = max(1, width // 2 - 1 - margin)
        chunks = split_camera_turn_chunks(dx, max_chunk)
        center_client = (width // 2, height // 2)
        for index, part in enumerate(chunks):
            self._authorize_input()
            anchor_x = compute_camera_anchor_x(width, part, margin)
            if anchor_x is None:
                return False
            anchor_client = (anchor_x, height // 2)
            try:
                anchor_screen = win32gui.ClientToScreen(hwnd, anchor_client)
                dest_screen = win32gui.ClientToScreen(hwnd, (anchor_x + part, height // 2))
                center_screen = win32gui.ClientToScreen(hwnd, center_client)
            except Exception as exc:
                self.log_info(f"换算转镜头屏幕坐标失败: {exc}")
                return False
            for label, pt in (("锚点", anchor_screen), ("落点", dest_screen)):
                try:
                    hit = win32gui.WindowFromPoint(pt)
                    if hit and hit != hwnd:
                        root_hit = win32gui.GetAncestor(hit, win32con.GA_ROOT)
                        if root_hit != hwnd:
                            self.log_info(
                                f"转镜头{label}坐标 {pt} 处存在其他窗口(hwnd={hit})，可能遮挡输入")
                except Exception as exc:
                    self.log_debug(f"转镜头{label}遮挡检查失败（忽略）: {exc}")
            try:
                win32api.SetCursorPos(anchor_screen)
            except Exception as exc:
                self.log_info(f"归中鼠标到游戏窗口失败: {exc}")
                return False
            self._safe_sleep(CAMERA_ANCHOR_SETTLE_SEC)
            if not self.move_mouse_relative(part, 0):
                return False
            try:
                win32api.SetCursorPos(center_screen)
            except Exception as exc:
                self.log_info(f"转镜头后归中鼠标失败（忽略）: {exc}")
            if index + 1 < len(chunks):
                self._safe_sleep(CAMERA_CHUNK_PAUSE_SEC)
        return True

    def mouse_up(self, name=None, key="left"):
        # 松开鼠标不拦截：与 send_key_up 同一口径，保证失焦/停止时鼠标能放开
        return super().mouse_up(name=name, key=key)

    # ---------------- 页面 OCR / 文案匹配公共工具 ----------------

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", 15)

    @staticmethod
    def _text_pattern(text):
        # OCR 可能在字间带上空格：按字符拆开、字符间允许空白，整段精确匹配
        chars = [re.escape(char) for char in text if not char.isspace()]
        body = r"\s*".join(chars)
        return re.compile(r"^\s*" + body + r"\s*$")

    @staticmethod
    def _contains_pattern(text):
        # 包含匹配同样容忍字间空格（如「战 斗 失 败」）
        chars = [re.escape(char) for char in text if not char.isspace()]
        return re.compile(r"\s*".join(chars))

    def _find_boxes(self, text):
        return self.ocr(match=self._text_pattern(text), log=False)

    def _find_boxes_containing(self, text):
        return self.ocr(match=self._contains_pattern(text), log=False)

    def _wait_text_box(self, text, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._find_boxes(text)
            if boxes:
                return boxes[0]
            if time.time() >= deadline:
                return None
            self._safe_sleep(1)

    # ---------------- 待核验动作账本（ActionJournal） ----------------

    def _claim_journal(self):
        journal = getattr(self, "_claim_journal_override", None)
        return journal if journal is not None else ActionJournal()

    def _assert_claim_journal_clear(self):
        journal = self._claim_journal()
        try:
            journal.assert_clear()
        except PendingOperationError as exc:
            path = getattr(journal, "path", "configs/daily-pending.json")
            message = f"{exc} 请人工核对游戏内到账后删除 {path} 再运行。"
            # ok-script 的 TaskExecutor 只打印 "TaskDisabledException, continue" 不写异常 message，
            # 上层（GameAuto 模块 runner）只能拿中止行前的日志当失败原因；先落日志再抛，避免原因
            # 被前一行界面日志（2026-12-29 11:31 实机：LauncherTask 被误报成「标题页已消失，游戏进入加载」）顶替。
            try:
                self.log_info(f"待核验记录阻止操作: {message}")
            except Exception:
                pass
            raise TaskDisabledException(message) from exc

    def _begin_claim(self, module_id, action_id, expected_page, target_key, expected_effect):
        plan = ActionPlan(
            module_id=module_id, action_id=action_id, expected_page=expected_page,
            target_key=str(target_key), expected_effect=expected_effect, mutating=True)
        try:
            return self._claim_journal().begin(plan)
        except (PendingOperationError, OSError) as exc:
            raise TaskDisabledException(f"待核验记录阻止新的领取/消耗操作: {exc}") from exc

    def _confirm_claim(self, token, evidence):
        try:
            self._claim_journal().confirm(token, evidence)
        except (PendingOperationError, OSError) as exc:
            raise TaskDisabledException(f"领取回执核验失败，待核验记录保留: {exc}") from exc

    def _mark_claim_uncertain(self, token, reason):
        try:
            self._claim_journal().mark_uncertain(token, reason)
        except Exception as exc:
            self.log_info(f"写入待核验原因失败（原记录保留）: {exc}")

    # ---------------- 截图 / 失败取证 ----------------

    def screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
        raw = self.frame if frame is None else frame
        masked = mask_private_frame(raw) if raw is not None else None
        return super().screenshot(name=name, frame=masked, show_box=show_box, frame_box=frame_box)

    def _main_world_features(self):
        # 显式传入空串 "" 表示跳过主世界确认；键缺省（如精简中文 UI 任务配置）时回退默认三特征
        if "Main World Features" in self.config:
            raw = str(self.config.get("Main World Features") or "")
        else:
            raw = DEFAULT_MAIN_WORLD_FEATURES
        return [part.strip() for part in re.split(r"[,，]", raw) if part.strip()]

    def _is_main_world(self):
        features = self._main_world_features()
        if not features:
            return True
        threshold = self._cfg_float("Main World Threshold", 0.70)
        return all(self.find_one(name, threshold=threshold) for name in features)

    def _wait_main_world(self, timeout, stop_on_esc_menu=False):
        """等主世界 HUD 特征全部命中；超时返回 False。

        stop_on_esc_menu=True 供「逐级按 ESC 退回主世界」的循环使用：ESC 菜单已经打开
        （「城中大事」「待办事项」同时在）就立刻返回 False 让调用方按下一次 ESC，不再干等到
        超时。2026-12-27 实机：待办/漫游等二级页面回主世界要按两次 ESC，第一下停在 ESC 菜单，
        旧实现每次都等满 UI Timeout（15s）才按第二下。
        """
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            if self._is_main_world():
                return True
            if stop_on_esc_menu and self._esc_menu_visible():
                self.log_info("ESC 菜单已打开，继续按 ESC 返回主世界")
                return False
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _esc_menu_visible(self):
        """ESC 菜单是否已打开：入口文案「城中大事」「待办事项」同时命中（2026-12-27 实机 ESC 菜单前两项）。"""
        try:
            boxes = self.ocr(log=False) or []
        except TaskDisabledException:
            raise
        except Exception as exc:  # OCR 自身失败按「没看到菜单」处理，交给主世界等待超时如实失败
            self.log_info(f"ESC 菜单识别失败: {exc}")
            return False
        names = {"".join(str(getattr(box, "name", "")).split()) for box in boxes}
        return all(text in names for text in ESC_MENU_MARKER_TEXTS)

    def _ensure_main_world(self, task_label="任务", screenshot_name="not_main_world"):
        features = self._main_world_features()
        if not features:
            self.log_info("未配置 Main World Features，跳过主世界检查")
            return
        if self._wait_main_world(self._cfg_int("UI Timeout", 15)):
            self.log_info("已确认在主世界")
            return
        self._fail_with_evidence(
            f"{task_label}必须从主世界开始，但未同时命中主世界 HUD 特征"
            f"（{', '.join(features)}）；请先回到主世界再运行", screenshot_name)

    def _safe_sleep(self, seconds):
        # Pynput 下窗口不存在时 should_capture() 为 False，TaskExecutor.sleep 只在前台才计时，
        # 会无限阻塞；进程级等待统一走本方法，check_enabled 保证外部停止仍可中断
        deadline = time.time() + seconds
        while True:
            self.executor.check_enabled()
            remaining = deadline - time.time()
            if remaining <= 0:
                return
            time.sleep(min(0.5, remaining))

    def sleep(self, timeout):
        """覆盖 BaseTask.sleep：click/send_key 的 after_sleep 都走这里（同 ok-hna 的坑）。"""
        self._safe_sleep(timeout)
        return True

    def _wait_window_visible(self, hwnd, timeout=None):
        """等待游戏窗口变成可见（IsWindowVisible=True）；超时按失败出口中止。

        返回已可见的最新 hwnd；若等待期间窗口已进入前台则返回 None（调用方直接放行）。
        """
        limit = WINDOW_VISIBLE_TIMEOUT if timeout is None else max(0.0, float(timeout))
        start = time.time()
        deadline = start + limit
        next_log = start + WINDOW_VISIBLE_LOG_INTERVAL
        self.log_info(
            f"等待游戏窗口显示（最长 {limit:.0f}s；{foreground_guard.describe_foreground(hwnd)}）")
        while True:
            if self.hwnd.is_foreground():
                return None
            current = self._window_handle()
            if current:
                hwnd = current
            if foreground_guard.window_visible(hwnd):
                self.log_info(f"游戏窗口已显示（hwnd={hwnd}，等待 {time.time() - start:.1f}s）")
                return hwnd
            now = time.time()
            if now >= deadline:
                break
            if now >= next_log:
                self.log_info(
                    f"仍在等待游戏窗口显示（已等 {now - start:.0f}s/{limit:.0f}s；"
                    f"{foreground_guard.describe_foreground(hwnd)}）")
                next_log = now + WINDOW_VISIBLE_LOG_INTERVAL
            self._safe_sleep(FOREGROUND_RETRY_INTERVAL)
        reason = (
            f"游戏窗口长时间未显示（hwnd={hwnd}；{foreground_guard.describe_foreground(hwnd)}）。"
            f"等待 {limit:.0f}s 仍处于不可见状态（IsWindowVisible=False），"
            "提前失败以避免取帧永久阻塞")
        self._abort_foreground(hwnd, reason=reason)

    def _ensure_foreground(self, timeout=None, visible_timeout=None):
        """确保游戏窗口在前台；切不过去时强切重试，超时走失败取证退出。

        2026-12-25 实机（卡死 26 分钟）：启动器点「开始游戏」后把自身窗口隐藏
        （IsWindowVisible=False），但 Windows 的 GetForegroundWindow() 仍停在那个隐藏的
        Qt 窗口上；ok 的 bring_to_front（SetForegroundWindow）被拒，Pynput 非前台时
        should_capture()=False → TaskExecutor.sleep 只空转不计时 → next_frame() 永不返回。
        同日 12:16 另一轮实机：游戏刚拉起 20s 时自身窗口还是 IsWindowVisible=False 且
        GetForegroundWindow=0，按 10s 切前台上限立即熔断会误杀。所以先区分：
        目标窗口不可见时先等它自己显示（WINDOW_VISIBLE_TIMEOUT），可见后再走强切前台。
        """
        try:
            if self.hwnd.is_foreground():
                return True
        except Exception:
            # 未绑定窗口对象/测试桩：不做前台约束（保持旧调用路径不炸）
            return True
        hwnd = self._window_handle()
        identity = getattr(self, "_window_identity", None)
        # 未经过 _capture_window_identity() 绑定真实窗口的任务（离线识别测试 TaskTestCase
        # 共用全局 ok.executor，hwnd 可能指向无关窗口；单测桩同理）不做前台约束，
        # 免得测试去切真实窗口/空等前台重试。
        if not hwnd or not identity or int(identity[0]) != hwnd:
            return True
        if not foreground_guard.window_visible(hwnd):
            hwnd = self._wait_window_visible(hwnd, timeout=visible_timeout)
            if hwnd is None:
                return True
        limit = FOREGROUND_SWITCH_TIMEOUT if timeout is None else max(0.0, float(timeout))
        deadline = time.time() + limit
        self.log_info("将游戏窗口切换到前台")
        hidden = foreground_guard.hidden_foreground_hwnd()
        if hidden:
            self.log_info(
                f"检测到隐藏窗口占着前台（hwnd={hidden}），用强制置顶切回游戏窗口 hwnd={hwnd}")
        logged_failure = False
        while True:
            ok = False
            try:
                ok = foreground_guard.force_foreground(hwnd)
            except Exception as exc:
                self.log_info(f"强制切换游戏窗口到前台异常: {exc}")
            if ok or self.hwnd.is_foreground():
                if ok:
                    self.log_info(f"游戏窗口已在前台（hwnd={hwnd}）")
                return True
            if not logged_failure:
                logged_failure = True
                self.log_info(
                    f"切换前台未成功，重试中（{foreground_guard.describe_foreground(hwnd)}）")
            if time.time() >= deadline:
                break
            self._safe_sleep(FOREGROUND_RETRY_INTERVAL)
        self._abort_foreground(hwnd)

    def _abort_foreground(self, hwnd, reason=None):
        """切前台重试耗尽：尽量留证据后退出，避免非前台状态下 next_frame() 永久阻塞。"""
        if not reason:
            reason = (
                f"无法把游戏窗口切到前台（hwnd={hwnd}；{foreground_guard.describe_foreground(hwnd)}）。"
                "疑似启动器/隐藏窗口占着前台；强切前台重试 "
                f"{FOREGROUND_SWITCH_TIMEOUT:.0f}s 仍未成功，提前失败以避免取帧永久阻塞")
        self.log_info(reason)
        # 只有已有缓存帧时才能安全取证：_fail_with_evidence 的 screenshot/OCR 会走
        # self.frame，没有缓存帧时会在 executor.frame 里再次调用 next_frame() 而卡死。
        if getattr(self.executor, "_frame", None) is not None:
            self._fail_with_evidence(reason, "foreground_failed")
        raise TaskDisabledException(reason)

    def _foreground_frame(self):
        self._ensure_foreground()
        self.next_frame()

    def next_frame(self):
        """取帧前保证目标窗口在前台，避免 Pynput 非前台时 next_frame 永久阻塞。

        2026-12-25：启动器隐藏窗口占着前台 → should_capture()=False →
        TaskExecutor.sleep 只空转不计时 → next_frame() 永不返回。所有取帧入口统一过
        这里的 `_ensure_foreground()`（在前台时只是一次 is_foreground 检查）。
        """
        self._ensure_foreground()
        return super().next_frame()

    def _attach_game(self):
        self._ensure_single_game_window()
        self._ensure_capture(GAME_CAPTURE_CONFIG)
        self._ensure_real_input()
        # Pynput 只在前台抓帧/点击，切完截图目标立刻把游戏窗口切到前台。
        # 2026-12-25：启动器隐藏窗口可能占着前台，必须用强切（foreground_guard）。
        try:
            hwnd = self._window_handle()
            if hwnd:
                foreground_guard.force_foreground(hwnd)
            else:
                self.hwnd.bring_to_front()
        except Exception as exc:
            self.log_info(f"切换游戏窗口到前台失败: {exc}")
        try:
            error = og.app.start_controller.check_resolution()
            if error:
                raise TaskDisabledException(error)
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_info(f"分辨率检查跳过: {exc}")
        self._capture_window_identity()
        self.log_info("游戏截图已就绪")

    def _ensure_single_game_window(self):
        try:
            exe_name = game_env.game_exe(self)
            windows = process_guard.visible_windows_for_exe(exe_name)
        except Exception as exc:
            self.log_info(f"多窗口检查跳过: {exc}")
            return
        if len(windows) > 1:
            pids = sorted({pid for pid, _ in windows})
            raise TaskDisabledException(
                f"检测到多个有效游戏窗口（{len(windows)} 个，PID {pids}），"
                "请只保留一个游戏客户端后重试")

    def _ensure_real_input(self, timeout=10):
        """等设备交互真正切到 Pynput（真实鼠标输入），切不到就强制换上。

        同 ok-hna 的 2026-12-05 事故：ensure_capture 里的 set_interaction 只换待用类，
        真正干活的 interaction 实例由 RefreshAdb 线程异步替换，抢在切换前点击会走
        PostMessage —— Qt 启动器会完全忽略。
        """
        device_manager = getattr(self.executor, "device_manager", None)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if isinstance(getattr(self.executor, "interaction", None), PynputInteraction):
                return True
            if device_manager is not None:
                if device_manager.config.get("interaction") == "Pynput":
                    device_manager.config["interaction"] = "PostMessage"
                device_manager.set_interaction("Pynput")
            self._safe_sleep(0.2)
        device_manager = getattr(self.executor, "device_manager", None)
        if device_manager is not None and getattr(device_manager, "hwnd_window", None) is not None:
            try:
                device_manager.win_interaction_class = PynputInteraction
                device_manager.interaction = PynputInteraction(
                    device_manager.capture_method, device_manager.hwnd_window)
                self.log_info("交互后端超时未切换，已直接换上 Pynput 实例")
                return True
            except Exception as exc:
                self.log_info(f"强制切换 Pynput 失败: {exc}")
        self.log_info("交互后端不是 Pynput，点击可能被窗口忽略")
        return False

    def _ensure_capture(self, capture_config, timeout=120):
        last_error = None
        start = time.time()
        while time.time() - start < timeout:
            try:
                self.log_info(f"切换截图目标: {capture_config['windows']['exe']}")
                self.executor.device_manager.ensure_capture(capture_config)
                return
            except Exception as exc:
                last_error = exc
                self.log_info(f"切换截图目标失败，重试中: {exc}")
                self._safe_sleep(2)
        raise TaskDisabledException(f"无法切换到目标窗口: {last_error}")

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        try:
            self.screenshot(screenshot_name)
        except Exception as exc:
            self.log_info(f"失败取证（截图）失败: {exc}")
        try:
            boxes = self.ocr(log=False) or []
            texts = [str(getattr(box, "name", box)) for box in boxes]
            scrubbed = scrub_text(" | ".join(texts))
            self.log_info(f"失败取证全量 OCR（已脱敏）: {scrubbed or '未识别到文字'}")
        except Exception as exc:
            self.log_info(f"失败取证（OCR）失败: {exc}")
        raise TaskDisabledException(reason)

    # ---------------- 模板匹配：原始优先 + 稳健兜底 ----------------

    def find_feature(self, feature_name=None, horizontal_variance=0, vertical_variance=0, threshold=0,
                     use_gray_scale=False, x=-1, y=-1, to_x=-1, to_y=-1, width=-1, height=-1, box=None,
                     canny_lower=0, canny_higher=0, frame_processor=None, template=None,
                     match_method=cv2.TM_CCOEFF_NORMED, screenshot=False, mask_function=None, frame=None,
                     limit=0, target_height=0, robust_fallback=True):
        """先走 ok-script 原匹配；只有未命中且参数为默认形态时，才做亮度/缩放稳健兜底。

        robust_fallback=False 时只返回原匹配结果：整帧搜索（如处决提示）在无目标的
        普通帧上会触发满屏多尺度稳健通道（实测约 1s/帧），调用方需要快速拒绝时可关闭；
        不改变任何阈值/坐标，也不会放宽判定。
        """
        boxes = super().find_feature(
            feature_name=feature_name, horizontal_variance=horizontal_variance,
            vertical_variance=vertical_variance, threshold=threshold,
            use_gray_scale=use_gray_scale, x=x, y=y, to_x=to_x, to_y=to_y, width=width, height=height,
            box=box, canny_lower=canny_lower, canny_higher=canny_higher,
            frame_processor=frame_processor, template=template, match_method=match_method,
            screenshot=screenshot, mask_function=mask_function, frame=frame, limit=limit,
            target_height=target_height)
        if boxes or not isinstance(feature_name, str) or not robust_fallback:
            return boxes
        if (template is not None or use_gray_scale or canny_lower != 0 or canny_higher != 0
                or frame_processor is not None or mask_function is not None
                or target_height > 0 or match_method != cv2.TM_CCOEFF_NORMED):
            return boxes
        image = frame if frame is not None else self.executor.frame
        if image is None or getattr(image, "ndim", 0) < 3:
            return boxes
        feature_set = getattr(self.executor, "feature_set", None)
        if feature_set is None:
            return boxes
        try:
            feature_set.ensure_feature(feature_name)
            feature = feature_set.feature_dict.get(feature_name)
        except Exception:
            return boxes
        if feature is None or getattr(feature, "mask", None) is not None:
            return boxes
        if box is not None and isinstance(box, str):
            try:
                box = self.get_box_by_name(box)
            except Exception:
                return boxes
        resolved_threshold = float(threshold or getattr(feature_set, "default_threshold", 0) or 0.8)
        horizontal = float(horizontal_variance or getattr(feature_set, "default_horizontal_variance", 0))
        vertical = float(vertical_variance or getattr(feature_set, "default_vertical_variance", 0))
        if box is not None:
            search_x1 = max(box.x, 0)
            search_y1 = max(box.y, 0)
            search_x2 = min(box.x + box.width, image.shape[1])
            search_y2 = min(box.y + box.height, image.shape[0])
        elif x != -1 and y != -1:
            frame_height, frame_width, *_ = image.shape
            if width == -1:
                width = to_x - x
            if height == -1:
                height = to_y - y
            search_x1 = round(x * frame_width)
            search_y1 = round(y * frame_height)
            search_x2 = round((x + width) * frame_width)
            search_y2 = round((y + height) * frame_height)
        else:
            frame_set_width = getattr(feature_set, "width", image.shape[1])
            frame_set_height = getattr(feature_set, "height", image.shape[0])
            x_offset = frame_set_width * horizontal
            y_offset = frame_set_height * vertical
            if getattr(feature, "scaling", 1) != 1:
                if horizontal == 0:
                    x_offset = 1
                if vertical == 0:
                    y_offset = 1
            search_x1 = max(0, round(feature.x - x_offset))
            search_y1 = max(0, round(feature.y - y_offset))
            search_x2 = min(frame_set_width, round(feature.x + feature.width + x_offset))
            search_y2 = min(frame_set_height, round(feature.y + feature.height + y_offset))
        search_x1 = max(0, min(int(search_x1), image.shape[1]))
        search_y1 = max(0, min(int(search_y1), image.shape[0]))
        search_x2 = max(search_x1, min(int(search_x2), image.shape[1]))
        search_y2 = max(search_y1, min(int(search_y2), image.shape[0]))
        search_area = image[search_y1:search_y2, search_x1:search_x2, :3]
        if search_area.size == 0:
            return boxes
        try:
            matches = find_template_matches(
                search_area, feature.mat, threshold=resolved_threshold, limit=limit)
        except Exception as exc:
            self.log_info(f"稳健模板兜底失败（忽略）: {exc}")
            return boxes
        return [
            Box(int(match.x + search_x1), int(match.y + search_y1),
                max(1, int(match.width)), max(1, int(match.height)),
                float(match.score), feature_name)
            for match in matches
        ]
