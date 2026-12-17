"""启动器链路与游戏内任务共用的基类：Pynput 抓帧/输入、输入守卫、前台保证、可中断等待与失败取证。"""

import re
import time

import cv2
from ok import BaseTask, TaskDisabledException, og
from ok.device.interaction import PynputInteraction
from ok.feature.Box import Box

from tasks import process_guard
from tasks.framework.evidence import ActionPlan
from tasks.framework.journal import ActionJournal, PendingOperationError
from tasks.input_guard import InputGuard, held_user_controls
from tasks.privacy import mask_private_frame, scrub_text
from tasks.robust_vision import find_template_matches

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

    # ---------------- 输入守卫 / 窗口身份 ----------------

    def _is_task_stopped(self):
        try:
            if self.exit_is_set():
                return True
            if getattr(self, "_enabled", True) is False:
                return True
            executor = getattr(self, "executor", None)
            if getattr(executor, "paused", False):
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

    def _user_controls_probe(self):
        try:
            if not self._window_handle():
                return ()  # 没有真实窗口句柄（单测桩/未绑定窗口）：跳过系统键探测
            return held_user_controls()
        except Exception:
            return ("unknown",)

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

    def _input_guard(self):
        guard = getattr(self, "_input_guard_obj", None)
        if guard is None:
            guard = InputGuard(
                stopped=self._is_task_stopped,
                foreground=self._is_window_foreground,
                user_controls=self._user_controls_probe,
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

    def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
        self._authorize_input()
        return super().send_key(key, down_time=down_time, interval=interval, after_sleep=after_sleep)

    def send_key_down(self, key, after_sleep=0):
        self._authorize_input()
        return super().send_key_down(key, after_sleep=after_sleep)

    def send_key_up(self, key, after_sleep=0):
        # 松开按键不拦截：失焦/停止时也必须把已按下的键放开
        return super().send_key_up(key, after_sleep=after_sleep)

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
            raise TaskDisabledException(
                f"{exc} 请人工核对游戏内到账后删除 {path} 再运行。") from exc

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
        self._ensure_single_game_window()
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
        self._capture_window_identity()
        self.log_info("游戏截图已就绪")

    def _ensure_single_game_window(self):
        try:
            exe_name = str(self.config.get("Game Exe") or GAME_EXE)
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
                     limit=0, target_height=0):
        """先走 ok-script 原匹配；只有未命中且参数为默认形态时，才做亮度/缩放稳健兜底。"""
        boxes = super().find_feature(
            feature_name=feature_name, horizontal_variance=horizontal_variance,
            vertical_variance=vertical_variance, threshold=threshold,
            use_gray_scale=use_gray_scale, x=x, y=y, to_x=to_x, to_y=to_y, width=width, height=height,
            box=box, canny_lower=canny_lower, canny_higher=canny_higher,
            frame_processor=frame_processor, template=template, match_method=match_method,
            screenshot=screenshot, mask_function=mask_function, frame=frame, limit=limit,
            target_height=target_height)
        if boxes or not isinstance(feature_name, str):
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
