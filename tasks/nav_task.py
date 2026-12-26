"""实时视觉导航与宝箱标记触发任务（100% 只读被动视觉，零游戏输入）。

特性：
- 继承 ``GameTaskBase`` + ``TriggerTask``，默认 ``_enabled=False``，任务页触发区可见；
- **绝不发送任何键盘或鼠标输入**，只读截帧进行小地图定位、朝向估计与右侧奖励提示识别；
- 默认仅监听 ``127.0.0.1``；开启「开启手机无线副屏」后才监听 ``0.0.0.0`` 并启用 Token + 6 位配对码；
- 参考 MIT 项目 ``666181/silver-palace-nav``（详见 ``tasks/nav/THIRD_PARTY.md``）。
"""

from __future__ import annotations

import time

from ok import TriggerTask

from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase
from tasks.nav.auto_mark import AutoChestMarker, LootToastDetector, load_markers_json
from tasks.nav.config import (
    DEFAULT_BACKUP_DIR,
    DEFAULT_PROGRESS_PATH,
    default_loot_roi,
    default_minimap_roi,
)
from tasks.nav.minimap_tracker import MinimapTracker, NavStateMachine
from tasks.nav.progress_store import ProgressStore
from tasks.nav.server import NavCompanionServer
from tasks.task_ui import apply_task_ui
from tasks.ui_config import cfg_bool, cfg_int, cfg_str

TRIGGER_INTERVAL = 0.25


class VisualNavTask(GameTaskBase, TriggerTask):
    """纯视觉小地图定位、宝箱自动标点与手机无线副屏服务（只读零输入）。"""

    module_id = "visual_nav"
    title = "实时视觉导航"
    evidence = EvidenceLevel.OFFLINE_VERIFIED
    evidence_note = "离线合成地图/奖励检测与回环 HTTP/WS 测试通过；未实机校准底图"
    live_verified = False
    TRIGGER_INTERVAL = TRIGGER_INTERVAL

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="实时视觉导航",
            description="纯视觉小地图导航与手机副屏",
            icon="monitor",
            group="只读巡检",
        )
        self.default_config.update({
            "监听端口": 18765,
            "开启手机无线副屏": False,
            "宝箱自动标记": True,
            "识别频率（Hz）": "4.0",
            "底图文件路径": "",
            "宝箱标点文件路径": "",
        })
        self.config_description.update({
            "监听端口": "本地副屏网页监听端口（默认 18765）",
            "开启手机无线副屏": "开启后允许同局域网手机扫码配对访问（需 6 位配对码）",
            "宝箱自动标记": "识别右侧奖励提示后自动标清最近未清点位（位置模糊时改为确认弹窗）",
            "识别频率（Hz）": "小地图定位与朝向刷新频率（2.5 / 4.0 / 7.0 Hz）",
            "底图文件路径": "可选的参考大地图图片路径（留空则仅输出朝向与标点管理）",
            "宝箱标点文件路径": "可选的宝箱/探索点位列表路径（留空则使用空点位表）",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "监听端口": {"min": 1024, "max": 65535, "step": 1},
            "识别频率（Hz）": {"type": "drop_down", "options": ["2.5", "4.0", "7.0"]},
        })
        self.trigger_interval = TRIGGER_INTERVAL
        self._nav_tracker: MinimapTracker | None = None
        self._nav_sm: NavStateMachine | None = None
        self._nav_detector: LootToastDetector | None = None
        self._nav_auto_marker: AutoChestMarker | None = None
        self._nav_progress: ProgressStore | None = None
        self._nav_server: NavCompanionServer | None = None
        self._nav_loaded_map = ""
        self._nav_loaded_markers = ""
        self._last_nav_tick = 0.0
        self.visible = True

    def _ensure_nav_components(self, *, start_server: bool = True):
        if self._nav_progress is None:
            self._nav_progress = ProgressStore(DEFAULT_PROGRESS_PATH, DEFAULT_BACKUP_DIR)
        if self._nav_tracker is None:
            self._nav_tracker = MinimapTracker()
        if self._nav_sm is None:
            self._nav_sm = NavStateMachine()
        if self._nav_detector is None:
            self._nav_detector = LootToastDetector()
        if self._nav_auto_marker is None:
            self._nav_auto_marker = AutoChestMarker()

        map_path = cfg_str(self.config, "底图文件路径", None, "")
        if map_path and map_path != self._nav_loaded_map:
            if self._nav_tracker.load_map_file(map_path):
                self._nav_loaded_map = map_path
                self.log_info(f"实时视觉导航：已加载参考底图 {map_path}")

        markers_path = cfg_str(self.config, "宝箱标点文件路径", None, "")
        if markers_path and markers_path != self._nav_loaded_markers:
            loaded = load_markers_json(markers_path)
            self._nav_auto_marker.set_markers(loaded)
            self._nav_loaded_markers = markers_path
            if self._nav_server is not None:
                self._nav_server.set_markers(loaded)
            self.log_info(f"实时视觉导航：已加载 {len(loaded)} 个标点")

        if start_server and self._nav_server is None:
            port = max(1024, min(65535, cfg_int(self.config, "监听端口", None, 18765)))
            enable_lan = cfg_bool(self.config, "开启手机无线副屏", None, False)
            self._nav_server = NavCompanionServer(
                port=port,
                enable_lan=enable_lan,
                progress_store=self._nav_progress,
                markers=self._nav_auto_marker.markers,
                command_handler=self._handle_nav_command,
            )
            try:
                self._nav_server.start()
                self.log_info(
                    f"实时视觉导航副屏已启动：{self._nav_server.local_url}"
                    + (f"（局域网配对码：{self._nav_server.auth.pair_code}）" if enable_lan else "")
                )
            except OSError as exc:
                self.log_info(f"实时视觉导航副屏启动失败：{exc}")
                self._nav_server = None

    def _handle_nav_command(self, cmd: str, _payload: dict) -> dict:
        if cmd == "toggle_pause" and self._nav_sm is not None:
            return {"paused": self._nav_sm.toggle_pause()}
        if cmd == "recalibrate_scale" and self._nav_sm is not None:
            self._nav_sm.reset()
            return {"reset": True}
        return {"ignored": True}

    def process_nav_frame(self, frame, *, ocr_texts=None, timestamp: float | None = None, start_server: bool = False):
        """单帧只读处理（绝不发送键鼠输入；方便离线测试直接调用）。"""
        self._ensure_nav_components(start_server=start_server)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        ts = time.time() if timestamp is None else float(timestamp)
        h, w = frame.shape[:2]
        mini_roi = default_minimap_roi(w, h)
        ys, xs = mini_roi.as_slice()
        minimap = frame[ys, xs]

        result = self._nav_tracker.track(minimap, last_pos=self._nav_sm.last_position)
        pose = self._nav_sm.update(result, timestamp=ts)
        if pose.state == "tracking" and pose.map_x is not None and pose.map_y is not None:
            self._nav_auto_marker.record_pose(pose.map_x, pose.map_y, pose.confidence, timestamp=ts)

        event = None
        if cfg_bool(self.config, "宝箱自动标记", None, True):
            loot_roi = default_loot_roi(w, h)
            det = self._nav_detector.detect_frame(frame, roi=loot_roi, ocr_texts=ocr_texts)
            if det.detected:
                event = self._nav_auto_marker.evaluate_loot(
                    det, self._nav_progress.collected_ids(), timestamp=ts
                )
                if event is not None:
                    if self._nav_server is not None:
                        self._nav_server.publish_auto_mark(event)
                    elif event.mode == "auto":
                        self._nav_progress.mark(event.marker_id, source="auto")

        if self._nav_server is not None:
            self._nav_server.publish_pose(pose.to_dict())
        return pose, event

    def disable(self):
        if self._nav_server is not None:
            self._nav_server.stop()
            self._nav_server = None
        super().disable()

    def run(self):
        try:
            hz = float(cfg_str(self.config, "识别频率（Hz）", None, "4.0"))
        except ValueError:
            hz = 4.0
        hz = max(0.5, min(15.0, hz))
        self.trigger_interval = 1.0 / hz
        now = time.time()
        if now - self._last_nav_tick < self.trigger_interval:
            return False
        self._last_nav_tick = now
        frame = getattr(self, "frame", None)
        if frame is None:
            return False
        self.process_nav_frame(frame, start_server=True)
        return True
