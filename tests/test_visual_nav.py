"""实时视觉导航与手机无线副屏离线测试（合成底图/奖励检测/进度备份/鉴权/回环 HTTP+WS）。"""

import base64
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks.nav.auto_mark import (
    AutoChestMarker,
    ChestMarker,
    LootDetection,
    LootToastDetector,
    nearby_uncollected,
)
from tasks.nav.lan_auth import LanAuthManager, is_loopback_ip, render_pair_card_svg, render_qr_svg
from tasks.nav.minimap_tracker import (
    MinimapTracker,
    MinimapTrackResult,
    NavStateMachine,
    extract_center_heading,
)
from tasks.nav.progress_store import ProgressStore
from tasks.nav.server import NavCompanionServer
from tasks.nav_task import VisualNavTask


def make_tmpdir(tag: str) -> Path:
    path = ROOT / ".temp" / f"nav_test_{tag}_{os.getpid()}_{time.time_ns()}"
    os.makedirs(path, exist_ok=True)
    return path


def make_synthetic_map(size: int = 800) -> np.ndarray:
    """生成带确定性不对称几何纹理的合成大地图。"""
    rng = np.random.default_rng(42)
    img = np.full((size, size, 3), 24, dtype=np.uint8)
    for _ in range(180):
        x1, y1 = int(rng.integers(0, size)), int(rng.integers(0, size))
        x2, y2 = int(rng.integers(0, size)), int(rng.integers(0, size))
        color = tuple(int(c) for c in rng.integers(80, 240, size=3))
        cv2.line(img, (x1, y1), (x2, y2), color, int(rng.integers(2, 5)))
    for _ in range(45):
        cx, cy = int(rng.integers(30, size - 30)), int(rng.integers(30, size - 30))
        r = int(rng.integers(12, 34))
        color = tuple(int(c) for c in rng.integers(100, 255, size=3))
        cv2.circle(img, (cx, cy), r, color, 2)
    return img


def make_heading_minimap(angle_deg: float, size: int = 160) -> np.ndarray:
    """合成带指定朝向高亮视野锥体的小地图。"""
    img = np.full((size, size, 3), 30, dtype=np.uint8)
    c = size // 2
    # 0=北(上), 90=东(右), 180=南(下), 270=西(左)
    # OpenCV ellipse: 0°=右(+x), -90°=上(-y) → cv_angle = angle_deg - 90
    cv_angle = angle_deg - 90.0
    cv2.ellipse(img, (c, c), (int(size * 0.30), int(size * 0.30)), 0, cv_angle - 18, cv_angle + 18, (80, 220, 255), -1)
    return img


class MinimapTrackerTest(unittest.TestCase):
    def test_calibrate_and_track_synthetic_map(self):
        big = make_synthetic_map(720)
        cx, cy, half = 360, 280, 75
        crop = big[cy - half : cy + half, cx - half : cx + half].copy()
        tracker = MinimapTracker(big, confidence_threshold=0.45)

        cal = tracker.calibrate(crop, scales=(0.9, 1.0, 1.1))
        self.assertTrue(cal.success)
        self.assertAlmostEqual(cal.map_x, cx, delta=3.0)
        self.assertAlmostEqual(cal.map_y, cy, delta=3.0)

        res = tracker.track(crop, last_pos=(cx + 15, cy - 10))
        self.assertTrue(res.valid)
        self.assertAlmostEqual(res.map_x, cx, delta=3.0)
        self.assertAlmostEqual(res.map_y, cy, delta=3.0)

    def test_heading_estimation_cardinal_directions(self):
        for expected in (0.0, 90.0, 180.0, 270.0):
            mini = make_heading_minimap(expected)
            got = extract_center_heading(mini)
            self.assertIsNotNone(got)
            diff = min(abs(got - expected), 360.0 - abs(got - expected))
            self.assertLessEqual(diff, 15.0, f"expected={expected}, got={got}")

    def test_state_machine_ema_jump_guard_and_lost(self):
        sm = NavStateMachine(ema_alpha=0.5, max_jump_px=100.0, lost_after_frames=2)
        p1 = sm.update(MinimapTrackResult(True, 100.0, 100.0, 90.0, 0.9), timestamp=1.0)
        self.assertEqual(p1.state, "tracking")
        p2 = sm.update(MinimapTrackResult(True, 120.0, 100.0, 90.0, 0.9), timestamp=1.2)
        self.assertAlmostEqual(p2.map_x, 110.0)
        # 单帧异常大跳变被抑制
        p3 = sm.update(MinimapTrackResult(True, 500.0, 500.0, 90.0, 0.9), timestamp=1.4)
        self.assertEqual(p3.lost_frames, 1)
        self.assertAlmostEqual(p3.map_x, 110.0)
        # 连续 2 帧异常进入 lost
        p4 = sm.update(MinimapTrackResult(False, 0.0, 0.0, None, 0.1), timestamp=1.6)
        self.assertEqual(p4.state, "lost")


class AutoMarkTest(unittest.TestCase):
    def test_lookback_auto_mark_confirm_and_cooldown(self):
        markers = [
            ChestMarker("c1", "广场宝箱", 100.0, 100.0, "爵区"),
            ChestMarker("c2", "偏远宝箱", 200.0, 100.0, "爵区"),
            ChestMarker("c3", "重叠A", 400.0, 400.0, "工坊"),
            ChestMarker("c4", "重叠B", 410.0, 405.0, "工坊"),
        ]
        am = AutoChestMarker(markers, lookback_sec=1.6, cooldown_sec=6.0, auto_radius_px=65.0, confirm_radius_px=140.0)
        am.record_pose(105.0, 100.0, 0.90, timestamp=10.0)
        am.record_pose(260.0, 260.0, 0.90, timestamp=11.6)  # 当前已走远，应回溯到 t=10.0

        det = LootToastDetector().detect_from_texts(["反应釜晶体 x5", "声望 +20"])
        self.assertTrue(det.detected)
        ev = am.evaluate_loot(det, set(), timestamp=11.6)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.mode, "auto")
        self.assertEqual(ev.marker_id, "c1")

        # 冷却期内不重复触发
        self.assertIsNone(am.evaluate_loot(det, set(), timestamp=14.0))

        # 重叠双点应保守降级为 confirm
        am.record_pose(404.0, 402.0, 0.95, timestamp=20.0)
        ev2 = am.evaluate_loot(det, {"c1"}, timestamp=21.6)
        self.assertIsNotNone(ev2)
        self.assertEqual(ev2.mode, "confirm")
        self.assertIn("重叠", ev2.reason)

        # 偏远单点也降级为 confirm
        am.record_pose(280.0, 100.0, 0.95, timestamp=30.0)
        ev3 = am.evaluate_loot(det, {"c1"}, timestamp=31.6)
        self.assertIsNotNone(ev3)
        self.assertEqual(ev3.mode, "confirm")

    def test_nearby_uncollected_sorted(self):
        markers = [
            ChestMarker("a", "远", 300, 0),
            ChestMarker("b", "近", 30, 0),
            ChestMarker("c", "已清", 5, 0),
        ]
        top = nearby_uncollected(0, 0, markers, {"c"}, limit=5)
        self.assertEqual([item["id"] for item in top], ["b", "a"])


class ProgressStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir("progress")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_atomic_backup_recovery_and_undo_protects_manual(self):
        path = self.tmp / "progress.json"
        bdir = self.tmp / "backups"
        store = ProgressStore(path, bdir, max_backups=10, backup_interval_sec=0.0)
        e_auto = store.mark("c1", source="auto")
        self.assertIn("c1", store.collected_ids())
        # 手动修改同一条目后，撤销自动标点应保护新状态
        time.sleep(0.01)
        store.mark("c1", source="manual")
        res = store.undo(e_auto.entry_id)
        self.assertTrue(res["ok"])
        self.assertIn("c1", res["protected"])
        self.assertIn("c1", store.collected_ids())

        # Gucia 导入导出保留扩展字段并触发备份
        count = store.import_gucia_json({"collected": ["c2", "c3"], "notes": {"c2": "二楼"}})
        self.assertEqual(count, 2)
        exported = store.export_gucia_json()
        self.assertEqual(exported["notes"]["c2"], "二楼")

        # 破坏主文件后应自动从备份恢复
        path.write_text("{broken json", encoding="utf-8")
        recovered = ProgressStore(path, bdir)
        self.assertIsNotNone(recovered.recovered_from)
        self.assertTrue(path.with_suffix(".json.corrupt").is_file())


class LanAuthAndQrTest(unittest.TestCase):
    def test_pair_code_lockout_and_qr_svg(self):
        now = {"t": 0.0}
        auth = LanAuthManager("TestToken1234567", pair_code="123456", clock=lambda: now["t"])
        self.assertTrue(is_loopback_ip("127.0.0.1"))
        self.assertFalse(is_loopback_ip("192.168.1.20"))
        self.assertEqual(auth.attempt_pair("123456", "192.168.1.20")[0], True)
        for _ in range(4):
            ok, code, _ = auth.attempt_pair("000000", "192.168.1.20")
            self.assertFalse(ok)
            self.assertEqual(code, 403)
        ok, code, _ = auth.attempt_pair("000000", "192.168.1.20")
        self.assertFalse(ok)
        self.assertEqual(code, 429)

        svg = render_qr_svg("http://192.168.1.5:18765/pair")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        card = render_pair_card_svg("http://192.168.1.5:18765/pair", "123456")
        card_root = ET.fromstring(card)
        self.assertTrue(card_root.tag.endswith("svg"))


class NavServerLoopbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir("server")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ws_handshake_and_exchange(self, port: int, marker_id: str) -> list[dict]:
        sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            sock.sendall(req)
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += sock.recv(4096)
            self.assertIn(b"101 Switching Protocols", buf)
            rest = buf.split(b"\r\n\r\n", 1)[1]

            def read_exact(n: int) -> bytes:
                nonlocal rest
                while len(rest) < n:
                    chunk = sock.recv(4096)
                    if not chunk:
                        raise AssertionError("ws closed early")
                    rest += chunk
                out, rest = rest[:n], rest[n:]
                return out

            def read_json() -> dict:
                b1, b2 = read_exact(2)
                length = b2 & 0x7F
                if length == 126:
                    length = struct.unpack("!H", read_exact(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", read_exact(8))[0]
                return json.loads(read_exact(length).decode("utf-8"))

            def send_json(obj: dict) -> None:
                payload = json.dumps(obj).encode("utf-8")
                mask = os.urandom(4)
                head = bytearray([0x81, 0x80 | len(payload)]) + mask
                masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                sock.sendall(bytes(head) + masked)

            messages = [read_json(), read_json()]  # snapshot + progress
            send_json({"type": "mark", "marker_id": marker_id})
            messages.append(read_json())  # updated progress broadcast
            return messages
        finally:
            sock.close()

    def test_rest_and_websocket_sync_on_ephemeral_port(self):
        store = ProgressStore(self.tmp / "p.json", self.tmp / "b")
        server = NavCompanionServer(
            host="127.0.0.1",
            port=0,
            enable_lan=False,
            progress_store=store,
            markers=[ChestMarker("m1", "测试宝箱", 100, 200, "测试区")],
        )
        server.start()
        try:
            port = server.actual_port
            self.assertGreater(port, 0)
            with urlopen(f"http://127.0.0.1:{port}/api/state", timeout=3.0) as resp:
                state = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(state["markers_count"], 1)

            msgs = self._ws_handshake_and_exchange(port, "m1")
            self.assertEqual(msgs[0]["type"], "snapshot")
            self.assertEqual(msgs[2]["type"], "progress")
            self.assertIn("m1", msgs[2]["collected"])

            req = Request(
                f"http://127.0.0.1:{port}/api/progress/undo",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=3.0) as resp:
                undone = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(undone["ok"])
            self.assertNotIn("m1", store.collected_ids())
        finally:
            server.stop()


class VisualNavTaskReadOnlyTest(unittest.TestCase):
    def test_process_nav_frame_never_sends_game_input(self):
        tmp = make_tmpdir("task")
        try:
            task = object.__new__(VisualNavTask)
            task.config = dict(
                监听端口=0,
                开启手机无线副屏=False,
                宝箱自动标记=True,
                底图文件路径="",
                宝箱标点文件路径="",
            )
            task.logs = []
            task.log_info = lambda msg: task.logs.append(msg)
            task._nav_tracker = MinimapTracker()
            task._nav_sm = NavStateMachine()
            task._nav_detector = LootToastDetector()
            task._nav_auto_marker = AutoChestMarker([ChestMarker("t1", "测试", 100, 100)])
            task._nav_progress = ProgressStore(tmp / "p.json", tmp / "b")
            task._nav_server = None
            task._nav_loaded_map = ""
            task._nav_loaded_markers = ""

            frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            task.click = lambda *a, **k: (_ for _ in ()).throw(AssertionError("read-only must not click"))
            task.send_key = lambda *a, **k: (_ for _ in ()).throw(AssertionError("read-only must not send_key"))
            pose, event = task.process_nav_frame(frame, start_server=False)
            self.assertIsNotNone(pose)
            self.assertIsNone(event)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
