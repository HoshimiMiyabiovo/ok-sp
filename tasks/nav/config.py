"""实时视觉导航配置与屏幕区域几何工具（零外部依赖）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
from typing import Optional

from tasks.nav.lan_auth import generate_lan_token

DEFAULT_NAV_CONFIG_PATH = Path("configs/nav-config.json")
DEFAULT_PROGRESS_PATH = Path("configs/nav-progress.json")
DEFAULT_BACKUP_DIR = Path("configs/nav-backups")


@dataclass(frozen=True)
class RoiRect:
    """像素矩形区域 (x, y, width, height)。"""

    x: int
    y: int
    width: int
    height: int

    def as_slice(self) -> tuple[slice, slice]:
        return slice(self.y, self.y + self.height), slice(self.x, self.x + self.width)

    def to_dict(self) -> dict[str, int]:
        return {"x": int(self.x), "y": int(self.y), "width": int(self.width), "height": int(self.height)}

    @classmethod
    def from_dict(cls, data: dict) -> "RoiRect":
        return cls(
            x=int(data.get("x", 0)),
            y=int(data.get("y", 0)),
            width=max(1, int(data.get("width", 1))),
            height=max(1, int(data.get("height", 1))),
        )


def clamp_roi(roi: RoiRect, frame_w: int, frame_h: int) -> RoiRect:
    """把矩形裁剪进 [0, frame_w) × [0, frame_h)，保证宽高至少为 1。"""
    fw = max(1, int(frame_w))
    fh = max(1, int(frame_h))
    x = max(0, min(fw - 1, int(roi.x)))
    y = max(0, min(fh - 1, int(roi.y)))
    w = max(1, min(fw - x, int(roi.width)))
    h = max(1, min(fh - y, int(roi.height)))
    return RoiRect(x=x, y=y, width=w, height=h)


def default_minimap_roi(frame_w: int, frame_h: int) -> RoiRect:
    """左上角圆形小地图默认采样区域（按屏幕高度比例适配 16:9 / 21:9）。"""
    size = max(64, int(round(frame_h * 0.215)))
    x = int(round(frame_h * 0.025))
    y = int(round(frame_h * 0.028))
    return clamp_roi(RoiRect(x=x, y=y, width=size, height=size), frame_w, frame_h)


def default_loot_roi(frame_w: int, frame_h: int) -> RoiRect:
    """右侧奖励提示竖列默认采样区域（右锚定按高度缩放，适配 16:9 / 21:9）。"""
    x0 = max(0, int(frame_w) - int(round(frame_h * 0.30)))
    x1 = max(x0 + 32, int(frame_w) - int(round(frame_h * 0.20)))
    y0 = int(round(frame_h * 0.28))
    y1 = int(round(frame_h * 0.64))
    return clamp_roi(RoiRect(x=x0, y=y0, width=x1 - x0, height=y1 - y0), frame_w, frame_h)


@dataclass
class NavConfig:
    """视觉导航与无线副屏配置。默认仅监听本地回环 127.0.0.1。"""

    host: str = "127.0.0.1"
    port: int = 18765
    enable_lan: bool = False
    lan_token: str = field(default_factory=generate_lan_token)
    track_hz: float = 4.0
    confidence_threshold: float = 0.42
    max_jump_px: float = 180.0
    ema_alpha: float = 0.45
    auto_mark_chests: bool = True
    auto_mark_radius_px: float = 65.0
    confirm_mark_radius_px: float = 140.0
    map_image_path: str = ""
    markers_path: str = ""
    progress_path: str = str(DEFAULT_PROGRESS_PATH)
    backup_dir: str = str(DEFAULT_BACKUP_DIR)
    minimap_roi: Optional[dict[str, int]] = None

    @property
    def bind_host(self) -> str:
        return "0.0.0.0" if self.enable_lan else (self.host or "127.0.0.1")

    def ensure_token(self) -> str:
        if not self.lan_token or len(self.lan_token.strip()) < 12:
            self.lan_token = generate_lan_token()
        return self.lan_token

    def to_dict(self) -> dict:
        return asdict(self)


def load_nav_config(path: str | Path = DEFAULT_NAV_CONFIG_PATH) -> NavConfig:
    target = Path(path)
    cfg = NavConfig()
    if not target.is_file():
        return cfg
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cfg
    if not isinstance(raw, dict):
        return cfg
    valid_fields = set(NavConfig.__dataclass_fields__.keys())
    for key, value in raw.items():
        if key in valid_fields and value is not None:
            setattr(cfg, key, value)
    cfg.port = max(0, min(65535, int(cfg.port)))
    cfg.track_hz = max(0.5, min(15.0, float(cfg.track_hz)))
    cfg.confidence_threshold = max(0.1, min(0.95, float(cfg.confidence_threshold)))
    cfg.max_jump_px = max(20.0, float(cfg.max_jump_px))
    cfg.ema_alpha = max(0.05, min(1.0, float(cfg.ema_alpha)))
    cfg.ensure_token()
    return cfg


def save_nav_config(cfg: NavConfig, path: str | Path = DEFAULT_NAV_CONFIG_PATH) -> Path:
    cfg.ensure_token()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(cfg.to_dict(), handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return target
