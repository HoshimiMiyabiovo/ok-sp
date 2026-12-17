"""启动器链路与游戏内任务共用的基类：Pynput 抓帧/输入、前台保证、可中断等待与失败取证。"""

import re
import time

from ok import BaseTask, TaskDisabledException, og
from ok.device.interaction import PynputInteraction

# 游戏本体：UE Shipping 进程。引导壳 SilverPalaceClient.exe 拉起它后退出，不能当游戏进程
GAME_EXE = "SilverPalaceClient-Win64-Shipping.exe"
HEARTBEAT_INTERVAL = 30
# 主世界 HUD 特征（assets/templates 里的切片名，必须同时命中）：
# 左上 H、右上 Alt、右下 Tab 三个键位提示，来自 ok_templates/main_world.png（UID 已脱敏）
DEFAULT_MAIN_WORLD_FEATURES = "main_world_key_h,main_world_key_alt,main_world_key_tab"
# 进游戏后的抓帧/交互：游戏内 UI 只接受真实输入，Pynput 要求窗口前台
GAME_CAPTURE_CONFIG = {
    "windows": {
        "exe": GAME_EXE,
        "interaction": "Pynput",
        "capture_method": ["WGC", "BitBlt_RenderFull", "BitBlt"],
    }
}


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

    def _main_world_features(self):
        raw = str(self.config.get("Main World Features") or "")
        return [part.strip() for part in re.split(r"[,，]", raw) if part.strip()]

    def _is_main_world(self):
        features = self._main_world_features()
        if not features:
            return True
        threshold = self._cfg_float("Main World Threshold", 0.70)
        return all(self.find_one(name, threshold=threshold) for name in features)

    def _wait_main_world(self, timeout):
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            if self._is_main_world():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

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

    def _ensure_foreground(self):
        if not self.hwnd.is_foreground():
            self.log_info("将游戏窗口切换到前台")
            self.hwnd.bring_to_front()
            self._safe_sleep(0.5)

    def _foreground_frame(self):
        self._ensure_foreground()
        self.next_frame()

    def _attach_game(self):
        self._ensure_capture(GAME_CAPTURE_CONFIG)
        self._ensure_real_input()
        # Pynput 只在前台抓帧/点击，切完截图目标立刻把游戏窗口切到前台
        try:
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
        self.log_info("游戏截图已就绪")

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
            self.ocr(log=True)
        except Exception as exc:
            self.log_info(f"失败取证（截图/OCR）失败: {exc}")
        raise TaskDisabledException(reason)
