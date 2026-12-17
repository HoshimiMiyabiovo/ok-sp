"""白银之城的启动链路任务（ok-script）。

本文件只做**启动与进程级确认**，不做任何日常流程：日常按钮、主世界 HUD 都还没有
实机截图，宁缺毋滥。已知事实来自 game_auto 仓库 games/silver_palace.py 的静态取证
（2026-12-12），没有实机启动过这款游戏，标注「未取证」的地方接流程前必须先核对。

启动链（取证结论）：
1. `<安装根>\\Launcher.exe` —— asInvoker 引导壳，内部 ShellExecuteExW + runas，
   拉起版本目录里的真启动器后自己退出。**它不是窗口进程**，等它没有意义。
2. `<安装根>\\<版本>\\SilverPalaceLauncherCN.exe` —— requireAdministrator 的 Qt
   启动器，窗口标题「白银之城」。整条链因此必然提权。
3. `SilverPalaceMonitorCN.exe` —— 启动器的子进程，**不是游戏本体**。
4. `Silver Palace\\SilverPalaceClient.exe` —— UE 引导壳，拉起 Shipping 后退出。
5. `SilverPalace\\Binaries\\Win64\\SilverPalaceClient-Win64-Shipping.exe` —— 真客户端。
   本文件的 GAME_EXE 取它。

2026-12-16 实机（1.0.0.28）补两个启动期界面（均由 LauncherTask 处理）：
- 首启热更完成后游戏内弹「提示 / 更新已完成，请重新启动游戏 / 确认」——点确认后
  旧客户端退出、新客户端重启（PID 变化），标题页才会出现。
- 标题页双态：初次显示只有 LOGO 与右侧菜单（公告/设置/登出/修复/退出），没有
  CLICK TO START；点一下画面中部空白唤醒后才出现文案。
实机截图：ok_templates/update_restart_dialog.png、ok_templates/title_screen_idle.png。

⚠️ 客户端带腾讯 ACE 反作弊（内核驱动）。启动器上的点击发生在 Qt 启动器窗口；
2026-12-15 使用者已确认 ACE 对合成输入/读图/OCR 的口径并自担风险，允许启动链路在
游戏标题页发 Pynput 点击；更新完成弹窗在游戏进程内，沿用同一确认口径。
接其它日常流程（进游戏内点击）前仍需由使用者单独确认。
"""

import os
import re
import time

import psutil
import win32gui
from ok import BaseTask, TaskDisabledException
from ok.device.interaction import PynputInteraction
from ok.util.process import execute, is_admin
from tasks import process_guard, taptap
from tasks.game_base import (
    DEFAULT_MAIN_WORLD_FEATURES, GAME_EXE, HEARTBEAT_INTERVAL, GameTaskBase,
)

# 引导壳 SilverPalaceClient.exe 拉起 UE Shipping 后退出，不能当游戏进程
GAME_BOOTSTRAP_EXE = "SilverPalaceClient.exe"
# 安装根引导壳与版本目录真启动器（见模块 docstring 的启动链）
LAUNCHER_STUB_EXE = "Launcher.exe"
LAUNCHER_UI_EXE = "SilverPalaceLauncherCN.exe"
# 启动器窗口标题（Qt 6.9.3，类 Qt693QWindowOwnDCIcon）
LAUNCHER_UI_TITLE = re.compile("白银之城")
# 启动器右下角更新提示：正在更新时不许重复点「开始」
LAUNCHER_UPDATE_PATTERN = re.compile("更新中|正在更新|下载中|资源校验|校验中")

# 注册表卸载项：DisplayName「白银之城」、Publisher Happyelements，键名固定
UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\SilverPalaceLauncherCN"
LAUNCHER_ENV = "GAMEAUTO_SILVER_PALACE_LAUNCHER"

# 点「开始」后的生效判定窗口：游戏进程出现，或启动器窗口自己隐藏，都算点进去了
CLICK_VERIFY_SEC = 20
MAX_START_CLICKS = 3
# 游戏进程起来后停在标题页「CLICK TO START」（实机 OCR 识别成无空格的 CLICKTOSTART），
# 点一下才进加载页；搜索框只取画面中下部中央，避免整帧 OCR 噪音
TITLE_SCREEN_TEXT = "CLICK TO START"
TITLE_SCREEN_REGION = (0.25, 0.55, 0.75, 0.85)
TITLE_SCREEN_TIMEOUT = 300
TITLE_CLICK_VERIFY_SEC = 20
MAX_TITLE_CLICKS = 3
# 等启动器界面（冷启动 + 登录态加载）与等游戏进程（可能先下热更）的上限
LAUNCHER_UI_TIMEOUT = 180
GAME_START_TIMEOUT = 900
# 启动器更新耗时不可预估，靠心跳日志避免被外部日志停滞熔断误杀
UPDATE_WAIT_TIMEOUT = 900
WM_CLOSE = 0x0010

# 标题页 1.0.0.28 双态（2026-12-16 实机）：
# - 待唤醒态：只显示 LOGO 与右侧菜单（公告/设置/登出/修复/退出），没有 CLICK TO START；
#   点一下画面中部空白后才出现文案（实机 1920x1080 点 (960,660) 立即出现）。
# - 就绪态：出现 CLICK TO START（OCR 成 CLICKTOSTART，实机框 (744,742)-(1178,782)）。
# 判定待唤醒态用右侧菜单 OCR：至少命中 2 个菜单词；单个「公告」在启动器主页也有
# （ok_templates/launcher_home.png 里就有一个），不能拿单命中当标题页。
TITLE_MENU_TEXTS = ("公告", "设置", "登出", "修复", "退出")
TITLE_MENU_REGION = (0.9, 0.2, 1.0, 0.95)
TITLE_MENU_MIN_HITS = 2
# 唤醒点击点：标题页中部空白，相对坐标中心 (0.5, 0.61) = 1920x1080 的 (960,660)
TITLE_WAKE_REGION = (0.47, 0.58, 0.53, 0.64)
TITLE_WAKE_HOLD_SEC = 0.15
MAX_TITLE_WAKES = 3

# 首次启动热更完成后的重启弹窗（2026-12-16 实机 1920x1080）：
#   「提示」(964,394) / 「更新已完成，请重新启动游戏」(960,536) / 「确认」文字 (964,713)
# 点「确认」后旧客户端退出、新客户端重启（PID 变化），标题页才会出现。
UPDATE_RESTART_PATTERN = re.compile("更新已完成|重新启动游戏")
UPDATE_CONFIRM_PATTERN = re.compile(r"^\s*确\s*认\s*$")
UPDATE_DIALOG_REGION = (0.25, 0.25, 0.75, 0.8)
# 实机：这个弹窗对 pyautogui 单点（瞬移/零按住）无反应；Pynput SendInput 平滑移动 20 步、
# 悬停 0.35s、按住 0.15s 才点中并触发客户端重启
GAME_DIALOG_HOLD_SEC = 0.15
UPDATE_RESTART_TIMEOUT = 180
MAX_UPDATE_RESTARTS = 3
# 识别到登录/验证码/协议等需人工处理的页面后，额外给多少秒手动处理（手动文案默认留空，
# 需用实机截图取证后填进 Manual Action Texts；不猜文案）
MANUAL_ACTION_TIMEOUT = 600

# 启动器窗口：等进程时按 exe 路径前缀限定在本站安装根，避免命中别的同名程序
LAUNCHER_CAPTURE_CONFIG = {
    "windows": {
        "exe": LAUNCHER_UI_EXE,
        "title": LAUNCHER_UI_TITLE,
        "interaction": "Pynput",
        "capture_method": ["WGC", "BitBlt_RenderFull", "BitBlt"],
    }
}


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


class AutoStartGameTask(BaseTask):
    """任务启动前确保游戏已打开：enable_after_start 会在任何任务之前先执行它。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动拉起游戏"
        self.description = "任务开始前检查游戏进程：未打开时经官方启动器拉起，已打开则跳过"
        self.enable_after_start = True

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的启动链是提权进程，本程序必须以管理员身份启动才能抓帧/点击"
                "（右键程序 → 以管理员身份运行）")
        launcher = self.get_task_by_class(LauncherTask)
        if launcher is None:
            raise TaskDisabledException("启动任务未注册，无法自动拉起游戏")
        try:
            running = launcher._check_existing_game_process()
        except Exception:
            self._abort_pending_tasks()
            raise
        if running:
            self.log_info("游戏已在运行，跳过自动拉起")
            return
        self.log_info("未检测到游戏进程，交给启动任务经官方启动器拉起")
        try:
            launcher.run()
        except Exception:
            self._abort_pending_tasks()
            raise

    def _abort_pending_tasks(self):
        # 拉起失败后同批任务继续跑只会无窗口重复超时，直接停掉
        for task in list(self.executor.onetime_tasks):
            if task is not self and task.enabled:
                task.disable()


class LauncherTask(GameTaskBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "启动游戏"
        self.description = (
            "经官方启动器拉起白银之城、点过标题页并确认主世界 HUD 特征全部命中；"
            "清空「Main World Features」可跳过主世界确认"
        )
        self.default_config.update({
            # 本机绝对路径不进仓库：留空时按 环境变量 → 注册表卸载项 顺序自动定位
            "Launcher Path": "",
            "Game Exe": GAME_EXE,
            # 启动器/登录页上的开始按钮文案；用 / 分隔多个候选
            "Start Button Texts": "开始游戏/进入游戏/点击开始/启动游戏",
            # 游戏标题页文案（空格不敏感）：点到它才从标题页进入加载
            "Title Screen Texts": TITLE_SCREEN_TEXT,
            # 主世界 HUD 特征名（逗号分隔，assets/templates 里的切片名，必须同时命中）。
            # 留空 = 跳过主世界确认（只保证客户端进程已启动、标题页已点击）
            "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
            "Main World Threshold": 0.70,
            "Launcher UI Timeout": LAUNCHER_UI_TIMEOUT,
            "Game Start Timeout": GAME_START_TIMEOUT,
            "Title Screen Timeout": TITLE_SCREEN_TIMEOUT,
            # 僵尸进程默认只检测并明确报错；打开后才强制结束（避免误杀正在启动/加载的游戏）
            "Clean Zombie Processes": False,
            # 官方启动器路径找不到时尝试桌面「白银之城.url」（TapTap 国服快捷方式）
            "Allow TapTap Shortcut": True,
            # 登录/验证码/协议等需人工处理的页面 OCR 文案（/ 或 , 分隔）；默认留空不猜
            "Manual Action Texts": "",
            "Manual Action Timeout": MANUAL_ACTION_TIMEOUT,
        })

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的启动链是提权进程，本程序必须以管理员身份启动才能抓帧/点击"
                "（右键程序 → 以管理员身份运行）")
        if self._check_existing_game_process():
            self.log_info("游戏已在运行，直接接管窗口")
            self._attach_game()
            self._enter_game(already_running=True)
            return

        self._launch_from_launcher()
        self._attach_game()
        self._enter_game()

    # ---------------- 启动器 ----------------

    def _launch_from_launcher(self):
        if self._check_existing_game_process():
            self.log_info("检测到游戏进程已自行启动，直接接管")
            return
        try:
            self._start_launcher()
        except TaskDisabledException as exc:
            configured = str(self.config.get("Launcher Path") or "").strip()
            if configured or not self._cfg_bool("Allow TapTap Shortcut", True):
                raise
            self.log_info(f"官方启动器不可用（{exc}），尝试桌面 TapTap 快捷方式")
            self._start_via_tap_tap(exc)
            self.log_info("已请求 TapTap 启动；登录/验证码/更新请手动完成，等待游戏进程")
            if not self._wait_process(
                    self._game_exe(), self._cfg_int("Game Start Timeout", GAME_START_TIMEOUT),
                    "游戏进程（TapTap 启动）"):
                self._raise_enter_game_failed(
                    "TapTap 启动后等待游戏进程超时；请手动完成登录/验证码/更新，或检查 TapTap 快捷方式")
            return
        if not self._wait_process(
                LAUNCHER_UI_EXE, self._cfg_int("Launcher UI Timeout", LAUNCHER_UI_TIMEOUT),
                "启动器界面", exe_path_prefix=self._launcher_root()):
            self._raise_enter_game_failed(
                "等待启动器界面超时。可能原因：启动器未登录、卡在更新、或 UAC 被拒绝")
        self._ensure_capture(LAUNCHER_CAPTURE_CONFIG)
        self._ensure_real_input()
        self._capture_window_identity()
        self._click_start_until_game_starts()

        self.log_info("等待游戏客户端进程（如有热更会先在启动器里下载）")
        if not self._wait_process(
                self._game_exe(), self._cfg_int("Game Start Timeout", GAME_START_TIMEOUT), "游戏进程"):
            self._raise_enter_game_failed(
                "等待游戏进程超时。请看截图确认：是否卡在更新、登录、公告弹窗或服务端排队")

    def _start_launcher(self):
        if self._find_process(LAUNCHER_UI_EXE, self._launcher_root()):
            self.log_info("启动器界面进程已在运行，直接复用窗口")
            return
        launcher_path = self._resolve_launcher_path()
        self.log_info(f"启动官方启动器: {launcher_path}")
        if not execute(launcher_path):
            raise TaskDisabledException(f"启动器启动失败: {launcher_path}")

    def _start_via_tap_tap(self, reason):
        if not self._cfg_bool("Allow TapTap Shortcut", True):
            raise reason
        path = taptap.desktop_shortcut_path()
        self.log_info(f"核对 TapTap 桌面快捷方式: {path}")
        try:
            url = taptap.request_launch(path)
        except Exception as exc:
            raise TaskDisabledException(f"{reason}；TapTap 兜底也失败: {exc}") from exc
        self.log_info(f"已向 TapTap 发送启动请求: {url}")

    def _resolve_launcher_path(self):
        """按 配置 → 环境变量 → 注册表卸载项 定位安装根的 Launcher.exe。"""
        tried = []
        configured = str(self.config.get("Launcher Path") or "").strip().strip('"')
        if configured:
            tried.append(f"配置 Launcher Path={configured}")
            if os.path.isfile(configured):
                return configured
            raise TaskDisabledException(
                f"配置的启动器路径不存在: {configured}。请在任务配置里改成 <安装根>\\Launcher.exe")
        env_path = os.environ.get(LAUNCHER_ENV, "").strip().strip('"')
        if env_path:
            tried.append(f"环境变量 {LAUNCHER_ENV}={env_path}")
            if os.path.isfile(env_path):
                return env_path
        discovered = self._discover_launcher_from_registry()
        if discovered:
            return discovered
        tried.append("注册表卸载项未找到安装根")
        raise TaskDisabledException(
            "找不到白银之城启动器，请在本任务配置里填「Launcher Path」"
            "（官方安装根的 Launcher.exe）。已尝试: " + "；".join(tried))

    @staticmethod
    def _discover_launcher_from_registry():
        try:
            import winreg
        except ImportError:
            return ""
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, UNINSTALL_KEY, 0, winreg.KEY_READ | view) as key:
                        install_location = ""
                        try:
                            install_location = str(winreg.QueryValueEx(key, "InstallLocation")[0] or "")
                        except OSError:
                            pass
                        icon = ""
                        try:
                            icon = str(winreg.QueryValueEx(key, "DisplayIcon")[0] or "")
                        except OSError:
                            pass
                except OSError:
                    continue
                candidates = []
                if install_location:
                    candidates.append(os.path.join(install_location.strip().strip('"'), LAUNCHER_STUB_EXE))
                if icon:
                    icon_path = icon.split(",")[0].strip().strip('"')
                    candidates.append(os.path.join(os.path.dirname(icon_path), LAUNCHER_STUB_EXE))
                for candidate in candidates:
                    if candidate and os.path.isfile(candidate):
                        return candidate
        return ""

    def _launcher_root(self):
        try:
            return os.path.normcase(os.path.dirname(os.path.abspath(self._resolve_launcher_path())))
        except TaskDisabledException:
            return ""

    def _click_start_until_game_starts(self, verify_timeout=CLICK_VERIFY_SEC,
                                       attempts=MAX_START_CLICKS):
        """点「开始」并确认生效：没反应就重点，最多 attempts 次。"""
        for attempt in range(1, attempts + 1):
            clicked = self._click_start()
            if self._wait_game_started(verify_timeout):
                return True
            if self._launcher_updating():
                self.log_info("启动器正在更新游戏，保持等待（不再重复点击）")
                return False
            if not clicked:
                continue
            if attempt < attempts:
                self.log_info(
                    f"点击「开始」后 {verify_timeout}s 游戏进程未启动、启动器窗口仍在，"
                    f"重新点击（第 {attempt + 1}/{attempts} 次）")
        return False

    def _click_start(self, timeout=180, update_timeout=UPDATE_WAIT_TIMEOUT):
        self.log_info("在启动器中查找开始按钮")
        self.hwnd.bring_to_front()
        start = time.time()
        update_seen_at = None
        last_update_log = 0.0
        manual_deadline = None
        last_manual_log = 0.0
        manual_patterns = self._manual_action_patterns()
        manual_timeout = max(1, self._cfg_int("Manual Action Timeout", MANUAL_ACTION_TIMEOUT))
        texts = self._start_button_texts()
        while True:
            now = time.time()
            if manual_deadline is not None:
                if now >= manual_deadline:
                    self._raise_enter_game_failed(
                        f"识别到需要人工处理的登录/验证码/协议提示后，等待 {manual_timeout}s 仍未出现开始按钮")
            elif update_seen_at is None:
                if now - start >= timeout:
                    self._raise_enter_game_failed(
                        f"启动器界面里没找到开始按钮（候选: {'、'.join(texts)}）。"
                        "如停在登录/验证码/协议/更新页面，请手动处理，或在任务配置的 Manual Action Texts 填入这些页面的 OCR 文案让任务等待人工处理")
            elif now - update_seen_at >= update_timeout:
                raise TaskDisabledException(
                    f"启动器更新游戏超过 {update_timeout}s 未完成，请手动确认更新状态")
            # Pynput 下窗口不在前台时 next_frame 会卡在框架 sleep 上，先切前台再取帧
            if not self.hwnd.is_foreground():
                self.log_info("将启动器窗口切换到前台")
                self.hwnd.bring_to_front()
                self._safe_sleep(0.5)
                continue
            self.next_frame()
            box = self._find_start_box()
            if box is not None:
                if not self.hwnd.is_foreground():
                    self.log_info("将启动器窗口切换到前台")
                    self.hwnd.bring_to_front()
                    self._safe_sleep(0.5)
                    continue
                self.log_info(f"点击启动器按钮: {box.name} {box}")
                self.click(box, after_sleep=2)
                return True
            update = self.ocr(match=LAUNCHER_UPDATE_PATTERN,
                              box=self.box_of_screen(0.55, 0.7, 1.0, 1.0))
            if update:
                if update_seen_at is None:
                    update_seen_at = now
                    last_update_log = now
                    self.log_info("启动器正在更新游戏，等待更新完成后再点开始")
                elif now - last_update_log >= HEARTBEAT_INTERVAL:
                    last_update_log = now
                    self.log_info(f"启动器更新进行中，已等待 {int(now - update_seen_at)}s")
            elif manual_patterns:
                manual = self._manual_action_detected(manual_patterns)
                if manual:
                    if manual_deadline is None:
                        manual_deadline = now + manual_timeout
                        last_manual_log = now
                        self.log_info(
                            f"识别到需要人工处理的提示「{manual.name}」，等待手动完成后继续"
                            f"（最长 {manual_timeout}s；不自动点击或输入登录/验证码/协议）")
                    elif now - last_manual_log >= HEARTBEAT_INTERVAL:
                        last_manual_log = now
                        self.log_info(
                            f"仍在等待人工处理（剩余 {max(0, int(manual_deadline - now))}s）")
            self._safe_sleep(1)

    def _wait_game_started(self, timeout):
        """确认点击生效：游戏进程出现，或启动器窗口自己隐藏（在起游戏/热更）。"""
        start = time.time()
        while time.time() - start < timeout:
            if self._find_process(self._game_exe()):
                return True
            if not self._launcher_window_visible():
                self.log_info("启动器窗口已隐藏，点击已生效，游戏启动中")
                return True
            self._safe_sleep(1)
        return False

    def _launcher_window_visible(self):
        hwnd = getattr(self.hwnd, "hwnd", 0)
        if not hwnd:
            return False
        try:
            return bool(win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd))
        except Exception:
            return False

    def _launcher_updating(self):
        try:
            return bool(self.ocr(match=LAUNCHER_UPDATE_PATTERN,
                                 box=self.box_of_screen(0.55, 0.7, 1.0, 1.0)))
        except Exception as exc:
            self.log_info(f"检查启动器更新状态失败: {exc}")
            return False

    def _manual_action_patterns(self):
        raw = str(self.config.get("Manual Action Texts") or "")
        texts = [part.strip() for part in re.split(r"[/,，、]", raw) if part.strip()]
        return self._text_patterns(texts)

    def _manual_action_detected(self, patterns):
        try:
            boxes = self.ocr(match=patterns, log=False)
        except Exception as exc:
            self.log_info(f"检查人工处理提示失败: {exc}")
            return None
        return boxes[0] if boxes else None

    # ---------------- 进游戏 ----------------

    def _enter_game(self, already_running=False):
        title_handled = self._handle_title_screen(optional=already_running)
        features = self._main_world_features()
        if not features:
            # 没有实机主世界截图就不假装能判定：只保证进程已起、标题页已点，明确告诉使用者下一步
            self.log_info(
                "未配置 Main World Features，跳过主世界确认（任务只保证客户端进程已启动、标题页已点击）。"
                "抓到主世界截图后按 ok_templates + coco_annotations 生成模板，"
                "再把特征名填进任务配置即可启用确认")
            return
        threshold = self._cfg_float("Main World Threshold", 0.70)
        # 点过标题页/处理过更新弹窗说明游戏刚起步，后面是完整加载过程，给足 300s；
        # 只有「已确认在主世界」或未配置特征的快速跳过才用 60s 复核窗口
        deadline = time.time() + (60 if already_running and not title_handled else 300)
        while time.time() < deadline:
            self.next_frame()
            if all(self.find_one(name, threshold=threshold) for name in features):
                self.log_info("已确认进入主世界（配置的 HUD 特征全部命中）")
                return
            self._safe_sleep(1)
        self._raise_enter_game_failed(
            f"配置了主世界特征（{', '.join(features)}）但未在限时内全部命中")

    # ---------------- 标题页 ----------------

    def _handle_title_screen(self, optional=False):
        """点击标题页「CLICK TO START」进入加载页，并处理 1.0.0.28 的两个启动期界面。

        - 首启热更完成弹窗「更新已完成，请重新启动游戏」：点确认 → 旧客户端退出、
          新客户端重启 → 重新绑定抓帧后继续等标题页（不处理会一直卡到标题页超时）。
        - 标题页待唤醒态：右侧菜单可见但没有 CLICK TO START，先点一下画面中部空白
          唤醒（最多 MAX_TITLE_WAKES 次），出现文案后再走原来的点击逻辑。

        新启动（optional=False）必须等到标题页并确认它消失；游戏已在运行时
        （optional=True）若画面既无标题页文案也无待唤醒菜单，按已在加载页/主世界跳过。
        """
        patterns = self._title_screen_patterns()
        texts = "、".join(self._title_screen_texts())
        timeout = self._cfg_int("Title Screen Timeout", TITLE_SCREEN_TIMEOUT)
        start = time.time()
        next_log = start + HEARTBEAT_INTERVAL
        clicks = 0
        wakes = 0
        restarts = 0
        while True:
            box = self._refresh_title_box(patterns)
            if box is None:
                if clicks > 0:
                    # 点完再刷新时标题已消失（含点击延迟生效），按已进入加载处理
                    self.log_info("标题页已消失，游戏进入加载")
                    return True
                confirm = self._find_update_restart_dialog()
                if confirm is not None:
                    restarts += 1
                    if restarts > MAX_UPDATE_RESTARTS:
                        self._raise_enter_game_failed(
                            f"「更新已完成，请重新启动游戏」确认已点 {MAX_UPDATE_RESTARTS} 次仍反复出现")
                    self._handle_update_restart_dialog(confirm, restarts)
                    # 重启后是新客户端/新窗口：标题页等待重新计时，避免热更耗时挤爆原预算
                    start = time.time()
                    next_log = start + HEARTBEAT_INTERVAL
                    wakes = 0
                    continue
                if self._title_menus_visible() and wakes < MAX_TITLE_WAKES:
                    wakes += 1
                    self.log_info(
                        f"标题页待唤醒（右侧菜单可见但无「{texts}」），"
                        f"点击画面唤醒（第 {wakes}/{MAX_TITLE_WAKES} 次）")
                    self._wake_title_screen()
                    self._safe_sleep(1)
                    continue
                if optional:
                    # 游戏已在运行但未必已经进主世界：热更重启后的着色器编译/启动过场里
                    # 既没有标题页文案也没有主世界 HUD（2026-12-17 实机：编译着色器 60s+）。
                    # 已确认在主世界（或未配置主世界特征）才直接跳过；否则像新启动一样
                    # 等标题页出现（待唤醒菜单/更新弹窗照常处理），直到超时再放弃。
                    if self._main_world_confirmed():
                        return False
                    now = time.time()
                    if now - start >= timeout:
                        self.log_info(
                            f"游戏已在运行，但 {int(now - start)}s 内既未确认主世界也未出现"
                            f"标题页「{texts}」，跳过标题页处理")
                        return False
                    if now >= next_log:
                        next_log = now + HEARTBEAT_INTERVAL
                        self.log_info(
                            f"游戏已在运行，等待标题页「{texts}」或主世界确认，"
                            f"已等待 {int(now - start)}s")
                    self._safe_sleep(1)
                    continue
                now = time.time()
                if now - start >= timeout:
                    self._raise_enter_game_failed(
                        f"等待标题页「{texts}」超时（画面里没有识别到该文案）")
                if now >= next_log:
                    next_log = now + HEARTBEAT_INTERVAL
                    self.log_info(f"等待标题页「{texts}」，已等待 {int(now - start)}s")
                self._safe_sleep(1)
                continue
            clicks += 1
            self.log_info(
                f"点击标题页进入游戏: {box.name} {box}（第 {clicks}/{MAX_TITLE_CLICKS} 次）")
            self.click(box, after_sleep=2)
            if self._wait_title_gone(patterns, TITLE_CLICK_VERIFY_SEC):
                self.log_info("标题页已消失，游戏进入加载")
                return True
            if clicks >= MAX_TITLE_CLICKS:
                self._raise_enter_game_failed(
                    f"点击标题页「{texts}」{MAX_TITLE_CLICKS} 次后画面仍在")
            self.log_info(f"点击标题页后 {TITLE_CLICK_VERIFY_SEC}s 标题仍在，重新点击")

    def _main_world_confirmed(self):
        """当前帧是否已满足主世界 HUD 特征（未配置特征时按约定视为已满足）。"""
        features = self._main_world_features()
        if not features:
            return True
        threshold = self._cfg_float("Main World Threshold", 0.70)
        return all(self.find_one(name, threshold=threshold) for name in features)

    def _title_menus_visible(self):
        """标题页右侧菜单（公告/设置/登出/修复/退出）可见。

        1.0.0.28 标题页初次进入处于待唤醒态：只有 LOGO 与右侧菜单、没有 CLICK TO START。
        只在右侧竖条区域 OCR，至少命中 2 个菜单词才判标题页（启动器主页也有单个「公告」）。
        """
        region = self.box_of_screen(*TITLE_MENU_REGION)
        boxes = self.ocr(match=self._title_menu_patterns(), box=region, log=False)
        return len(boxes) >= TITLE_MENU_MIN_HITS

    @staticmethod
    def _title_menu_patterns():
        return LauncherTask._text_patterns(TITLE_MENU_TEXTS)

    def _wake_title_screen(self):
        """标题页待唤醒态：点画面中部空白，让 CLICK TO START 显示出来。"""
        self._ensure_foreground()
        self._slow_click_box(self.box_of_screen(*TITLE_WAKE_REGION), hold=TITLE_WAKE_HOLD_SEC)

    def _find_update_restart_dialog(self):
        """识别「更新已完成，请重新启动游戏」弹窗，返回「确认」文字框（不在弹窗返回 None）。

        必须同时识别到重启提示文案和「确认」按钮才算（只有正文没有确认按钮时不点）。
        """
        region = self.box_of_screen(*UPDATE_DIALOG_REGION)
        boxes = self.ocr(
            match=[UPDATE_RESTART_PATTERN, UPDATE_CONFIRM_PATTERN], box=region, log=False)
        if not boxes:
            return None
        message_seen = any(UPDATE_RESTART_PATTERN.search(b.name or "") for b in boxes)
        confirms = [b for b in boxes if UPDATE_CONFIRM_PATTERN.match(b.name or "")]
        if not message_seen or not confirms:
            return None
        return max(confirms, key=lambda b: b.y)

    def _handle_update_restart_dialog(self, confirm_box, attempt=1):
        """点掉「更新已完成，请重新启动游戏」确认；等旧客户端退出、新客户端重启后重新绑定抓帧。"""
        old_pids = self._game_pids()
        self.log_info(
            f"检测到「更新已完成，请重新启动游戏」弹窗，点击「确认」并等待客户端重启"
            f"（第 {attempt}/{MAX_UPDATE_RESTARTS} 次；旧客户端 PID: {sorted(old_pids) or '未枚举到'}）")
        self._slow_click_box(confirm_box)
        if not self._wait_game_restarted(old_pids, UPDATE_RESTART_TIMEOUT):
            self._raise_enter_game_failed(
                f"点击「更新已完成，请重新启动游戏」确认后 {UPDATE_RESTART_TIMEOUT}s "
                f"内未等到客户端重启（旧 PID: {sorted(old_pids)}）")
        self._attach_game()
        # 切换截图目标/交互实例是异步的（DeviceManager.start 投递到 handler 线程），
        # 停顿 1s 再回标题页轮询，避免拿到旧窗口的陈旧帧
        self._safe_sleep(1)
        self.log_info("客户端重启完成，已重新绑定游戏窗口")

    def _game_pids(self):
        name = self._game_exe().lower()
        pids = set()
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if (proc.info.get("name") or "").lower() == name:
                    pids.add(proc.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return pids

    def _wait_game_restarted(self, old_pids, timeout):
        """等旧客户端全部退出后、新客户端进程出现（PID 与旧集合不相交）。"""
        old_pids = set(old_pids or ())
        start = time.time()
        next_log = start + HEARTBEAT_INTERVAL
        old_gone = not old_pids
        while time.time() - start < timeout:
            pids = self._game_pids()
            if old_pids and not (pids & old_pids):
                old_gone = True
            if old_gone and pids:
                return True
            now = time.time()
            if now >= next_log:
                next_log = now + HEARTBEAT_INTERVAL
                self.log_info(
                    f"等待客户端重启，已等待 {int(now - start)}s"
                    f"（旧进程已退出={old_gone}，当前 PID: {sorted(pids)}）")
            self._safe_sleep(2)
        return False

    def _slow_click_box(self, box, hold=GAME_DIALOG_HOLD_SEC):
        """游戏内弹窗/标题页的慢速 Pynput 点击：平滑移动 + 悬停 + 按住 hold 秒。

        实机 1.0.0.28：更新完成弹窗对 pyautogui 单点无反应，框架 click 的瞬移 + 短按
        也不稳；Pynput SendInput 平滑移动 20 步、悬停 0.35s、按住 0.15s 才点中。
        框内坐标经当前截图目标的 get_abs_cords 换算成屏幕绝对坐标（窗口化时带偏移/缩放）。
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
            pynput_slow_click(int(abs_x), int(abs_y), hold=hold)
        else:
            # 非 Pynput（未切交互/测试桩）：退回框架点击，不绕过交互层直接发输入
            self.click(center_x, center_y, down_time=hold, after_sleep=1)

    def _refresh_title_box(self, patterns):
        self._foreground_frame()
        return self._find_title_box(patterns)

    def _find_title_box(self, patterns=None):
        patterns = patterns or self._title_screen_patterns()
        boxes = self.ocr(match=patterns, box=self._title_screen_region(), log=False)
        if not boxes:
            return None
        return max(boxes, key=lambda b: b.y)

    def _wait_title_gone(self, patterns, timeout):
        start = time.time()
        while time.time() - start < timeout:
            if self._refresh_title_box(patterns) is None:
                return True
            self._safe_sleep(1)
        return False

    def _title_screen_region(self):
        return self.box_of_screen(*TITLE_SCREEN_REGION)

    # ---------------- 通用工具 ----------------

    def _find_start_box(self):
        """在当前帧里找开始按钮（OCR 精确相等会漏掉「开 始 游 戏」这类带空格的识别结果）。"""
        boxes = self.ocr(match=self._start_button_patterns(), log=True)
        if not boxes:
            return None
        # 开始按钮固定在启动器右下角；页面出现多个候选时取最靠下的
        return max(boxes, key=lambda b: b.y)

    def _start_button_patterns(self):
        return self._text_patterns(self._start_button_texts()) or [re.compile(r"^\s*开始游戏\s*$")]

    def _title_screen_patterns(self):
        return self._text_patterns(self._title_screen_texts()) or [
            re.compile(r"^\s*CLICK\s*TO\s*START\s*$")]

    @staticmethod
    def _text_patterns(texts):
        # OCR 会把宽字距文案识别成带空格或不带空格的形式（如「开 始 游 戏」「CLICKTOSTART」），
        # 所以按字符拆开、字符间允许空白
        patterns = []
        for text in texts:
            chars = [re.escape(char) for char in text if not char.isspace()]
            if chars:
                body = r"\s*".join(chars)
                patterns.append(re.compile(r"^\s*" + body + r"\s*$"))
        return patterns

    @staticmethod
    def _split_texts(raw, default):
        texts = [part.strip() for part in re.split(r"[/,，、]", str(raw or "")) if part.strip()]
        return texts or list(default)

    def _start_button_texts(self):
        return self._split_texts(self.config.get("Start Button Texts"), ["开始游戏"])

    def _title_screen_texts(self):
        return self._split_texts(self.config.get("Title Screen Texts"), [TITLE_SCREEN_TEXT])

    def _game_exe(self):
        return str(self.config.get("Game Exe") or GAME_EXE)

    def _find_process(self, exe_name, exe_path_prefix=None):
        matches = self._find_processes(exe_name, exe_path_prefix)
        return matches[0] if matches else None

    def _find_processes(self, exe_name, exe_path_prefix=None):
        matches = []
        for process in psutil.process_iter(["name", "exe"]):
            try:
                if (process.info["name"] or "").lower() != exe_name.lower():
                    continue
                if exe_path_prefix and not self._exe_under(process, exe_path_prefix):
                    continue
                matches.append(process)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return matches

    def _check_existing_game_process(self):
        """返回仍在运行的游戏进程；先识别/处理僵尸进程，避免把残留僵尸当已运行。"""

        processes = self._find_processes(self._game_exe())
        if not processes:
            return None
        zombies = process_guard.detect_zombie_processes(self._game_exe(), processes=processes)
        if zombies:
            self._handle_zombie_processes(zombies)
            dead = {zombie.pid for zombie in zombies}
            processes = [p for p in processes if getattr(p, "pid", None) not in dead]
        return processes[0] if processes else None

    def _handle_zombie_processes(self, zombies):
        descriptions = "；".join(zombie.describe() for zombie in zombies)
        if not self._cfg_bool("Clean Zombie Processes", False):
            raise TaskDisabledException(
                f"检测到疑似僵尸游戏进程：{descriptions}。这通常是上次退出残留的无窗口进程，"
                "继续接管只会等到标题页/主世界超时。请先手动结束该进程再运行；"
                "或在「启动游戏」任务配置里打开 Clean Zombie Processes（默认关闭；开启后只结束"
                "满足无可见窗口/无响应且 1 秒内 CPU 增量 < 5ms 的旧进程）。")
        self.log_info(f"检测到疑似僵尸游戏进程（Clean Zombie Processes 已开启）：{descriptions}")
        failed = []
        for zombie in zombies:
            if process_guard.terminate_process(zombie.pid):
                self.log_info(f"已结束僵尸进程 PID {zombie.pid}")
            else:
                failed.append(zombie.pid)
        if failed:
            raise TaskDisabledException(
                f"僵尸游戏进程无法结束（PID {failed}，可能被反作弊驱动锁死或权限不足），请重启电脑后再试")

    @staticmethod
    def _exe_under(process, exe_path_prefix):
        """进程 exe 是否位于指定目录前缀下（同名程序消歧）。"""
        try:
            exe = process.info.get("exe")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False
        if not exe or not exe_path_prefix:
            return False
        try:
            norm_exe = os.path.normcase(os.path.abspath(exe))
            norm_prefix = os.path.normcase(os.path.abspath(exe_path_prefix)).rstrip("\\") + "\\"
        except OSError:
            return False
        return norm_exe.startswith(norm_prefix)

    def _wait_process(self, exe_name, timeout, description=None, exe_path_prefix=None):
        description = description or exe_name
        start = time.time()
        next_log = start + HEARTBEAT_INTERVAL
        while time.time() - start < timeout:
            if self._find_process(exe_name, exe_path_prefix):
                return True
            now = time.time()
            if now >= next_log:
                next_log = now + HEARTBEAT_INTERVAL
                self.log_info(f"等待{description}，已等待 {int(now - start)}s")
            self._safe_sleep(2)
        return False

    def _raise_enter_game_failed(self, reason):
        self._fail_with_evidence(
            f"{reason}；已尝试保存截图与全量 OCR 文本，请检查启动器是否登录、"
            f"是否卡在更新或 UAC 提权确认",
            "enter_game_failed")
