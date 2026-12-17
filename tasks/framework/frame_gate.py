"""拒绝把重复/过期帧当成两次独立证据（纯逻辑，不依赖图像库）。

借鉴 Xicheng-Z/ok-sp 的 FrameGate：ok-script 的 next_frame() 在采集到同一帧时
也会刷新时间戳，所以「同一张画面被读两次」必须靠调用方记住上一次的帧标识，
否则会把一次点击误判成两次成功回执。

上层任务在每次读帧后调用 accept(frame_stamp)：
- stamp 单调递增才接受；
- stamp 相同或倒退就拒绝，视为没有新证据。
"""

import time


class StaleFrameError(RuntimeError):
    """画面未更新，不能作为新证据。"""


class FrameGate:
    """单调递增门控。stamp 可以是帧时间戳、帧序号或任何单调量。"""

    def __init__(self):
        self._last = None

    def accept(self, stamp):
        if stamp is None:
            raise StaleFrameError("没有画面，停止读取。")
        if not isinstance(stamp, (int, float)) or stamp <= 0:
            raise StaleFrameError("画面缺少有效时间戳，停止读取。")
        if self._last is not None and stamp <= self._last:
            raise StaleFrameError("重复或过期画面，不能作为新证据。")
        self._last = stamp
        return stamp

    def reset(self):
        """切到新页面/新任务时重置基线。"""

        self._last = None


class WallClockGate(FrameGate):
    """没有帧时间戳时的退化实现：用单调时钟强制最小间隔。

    注意这只是「时间上像是新帧」，不是真正的画面变化证明；只读识别可以用，
    涉及状态变更的回执必须注入真实帧 stamp。
    """

    def __init__(self, min_interval=0.35):
        super().__init__()
        self.min_interval = min_interval

    def tick(self):
        now = time.monotonic()
        if self._last is not None and now - self._last < self.min_interval:
            raise StaleFrameError("距上次取帧太近，停止读取。")
        self._last = now
        return now
