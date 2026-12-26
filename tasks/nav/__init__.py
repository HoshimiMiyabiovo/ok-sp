"""白银之城纯视觉实时导航与宝箱标记包（零内存读取、零游戏注入、零输入发送）。"""

from tasks.nav.auto_mark import (
    AutoChestMarker,
    AutoMarkEvent,
    ChestMarker,
    LootDetection,
    LootToastDetector,
    load_markers_json,
    nearby_uncollected,
)
from tasks.nav.config import NavConfig, RoiRect, clamp_roi, default_loot_roi, default_minimap_roi, load_nav_config, save_nav_config
from tasks.nav.lan_auth import (
    LanAuthManager,
    detect_lan_ipv4_candidates,
    generate_lan_token,
    generate_pair_code,
    is_loopback_ip,
    render_pair_card_svg,
    render_qr_svg,
)
from tasks.nav.minimap_tracker import (
    MinimapCalibration,
    MinimapTracker,
    MinimapTrackResult,
    NavPose,
    NavStateMachine,
    build_annular_mask,
    extract_center_heading,
)
from tasks.nav.progress_store import ProgressStore, ProgressValidationError

__all__ = [
    "AutoChestMarker",
    "AutoMarkEvent",
    "ChestMarker",
    "LanAuthManager",
    "LootDetection",
    "LootToastDetector",
    "MinimapCalibration",
    "MinimapTrackResult",
    "MinimapTracker",
    "NavConfig",
    "NavPose",
    "NavStateMachine",
    "ProgressStore",
    "ProgressValidationError",
    "RoiRect",
    "build_annular_mask",
    "clamp_roi",
    "default_loot_roi",
    "default_minimap_roi",
    "detect_lan_ipv4_candidates",
    "extract_center_heading",
    "generate_lan_token",
    "generate_pair_code",
    "is_loopback_ip",
    "load_markers_json",
    "load_nav_config",
    "nearby_uncollected",
    "render_pair_card_svg",
    "render_qr_svg",
    "save_nav_config",
]
