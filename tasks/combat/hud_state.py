"""战斗 HUD 状态读屏：E/Q 技能冷却（暗化/数字/亮圈）、血条护盾与灰姑娘淬火态（纯只读）。

2026-12-26 依据本机 1080p 实机夹具（ok_templates/combat_hud*.png、daily_training_combat.png、
combat_execute_prompt.png、combat_party_exhausted.png）与 1080p 实战视频帧（BV1rAS3zCEky，
灰姑娘+考狄莱+馨西亚二世+库拉蒂，27 帧全分离验证）建立几何与颜色口径：

1. **[Q] 键帽锚点定位（兼容不同 HUD 安全区边距）**：
   - 实机帧存在两种右下技能栏水平边距（标准 [Q] 中心约 x=1661，宽边距约 x=1720，y 均约 991），
     但 [Q] 键帽与 Q/E 圆形技能图标的相对偏移恒定：
     ``Q 圆心 = Q 键帽中心 + (+41, -9)``，``E 圆心 = Q 圆心 + (+108, -90)``（按 1920x1080 缩放）。
   - 用仓库已有模板 ``assets/templates/combat_ultimate_q_1920x1080_1651_982.png`` 在右下小条带内
     匹配 [Q] 键帽，找不到锚点（非战斗/大招动画/遮挡）时统一返回 None（安全回退盲发，不误杀）。
2. **E 战技就绪 vs 冷却/不可用**：
   - 就绪态 E 图标内部有高对比白色图标（``e_white >= 0.035`` 且 ``e_p95 >= 200``；27 帧实测 0.076~0.442）；
   - 冷却/不可用态整圆暗化（27 帧实测 ``e_white == 0.000``、``e_p95 <= 168``）。
3. **Q 终结技三态（ready / quenched / cooldown）**：
   - ``ready``（一段 Q 就绪）：外环强发光 + 内圆高亮度（``q_bright >= 0.20``、``q_ring_glow >= 0.18``、
     ``q_ring_p85 >= 210``；实测 8 帧 ``q_ring_glow`` 0.269~0.857）；
   - ``quenched``（灰姑娘淬火态二段 Q「马车」图标）：中下方金色长枪条可见（``cinderella_bar >= 0.12``）
     且 Q 内圆呈现清晰白色马车图标（``q_white >= 0.075``）而无一段 Q 强光晕（``q_ring_glow < 0.18``；
     实测 7 帧 ``q_white`` 0.131~0.161，非淬火读秒 ``4.7``/``5.0`` 仅 0.036~0.044）；
   - ``cooldown``（数字 CD 读秒或充能中暗圆）：其余状态（实测 12 帧 ``q_ring_glow <= 0.073``）。
4. **血条金色护盾覆盖（库拉蒂等护盾）**：
   - 玩家血条左 1/3 区域（1920x1080 参考 ``x=785..900, y=997..1011``）在无护盾时为纯白/银灰
     （实测 7 帧 ``shield_gold == 0.000``），有护盾时叠加醒目金黄色护盾层（实测 19 帧 ``0.285~0.664``）。

注意：E 冷却/护盾/灰姑娘淬火态的阈值包含 B 站 1080p 实战视频标定样本，尚未在所有分辨率与本机
灰姑娘/库拉蒂实机录屏中逐一复核；帧异常或无 [Q] 锚点时一律保守返回 None。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

HUD_REFERENCE_SIZE = (1920.0, 1080.0)

# [Q] 键帽搜索区（覆盖标准 x≈1651 与宽边距 x≈1709 两种 HUD 布局）
Q_KEYCAP_SEARCH_BOX = (1625.0, 965.0, 1750.0, 1020.0)
Q_KEYCAP_TEMPLATE_NAME = "combat_ultimate_q_1920x1080_1651_982.png"
Q_KEYCAP_MATCH_THRESHOLD = 0.48

# [Q] 键帽中心 → Q/E 圆形技能图标中心的恒定相对偏移（1920x1080 参考像素）
Q_CIRCLE_OFFSET = (41.0, -9.0)
E_FROM_Q_CIRCLE_OFFSET = (108.0, -90.0)

E_INNER_RADIUS = 24.0
E_RING_RANGE = (26.0, 38.0)
Q_INNER_RADIUS = 26.0
Q_RING_RANGE = (28.0, 42.0)

# 阈值（基于 7 帧实机夹具 + 20 帧 1080p 视频全分离区间中值）
E_READY_WHITE_MIN = 0.035
E_READY_P95_MIN = 200.0

Q_READY_BRIGHT_MIN = 0.20
Q_READY_RING_GLOW_MIN = 0.18
Q_READY_RING_P85_MIN = 210.0

CINDERELLA_BAR_BOX = (760.0, 920.0, 1160.0, 990.0)
CINDERELLA_BAR_GOLD_MIN = 0.12
QUENCHED_Q_WHITE_MIN = 0.075

SHIELD_HP_LEFT_BOX = (785.0, 997.0, 900.0, 1011.0)
SHIELD_GOLD_MIN = 0.08

ULTIMATE_STATE_READY = "ready"
ULTIMATE_STATE_QUENCHED = "quenched"
ULTIMATE_STATE_COOLDOWN = "cooldown"

_Q_TEMPLATE_CACHE: np.ndarray | None = None


@dataclass(frozen=True)
class CombatHudState:
    q_anchor: tuple[float, float]
    q_anchor_confidence: float
    skill_ready: bool
    ultimate_state: str
    cinderella_quenched: bool
    has_shield: bool
    e_white: float = 0.0
    e_p95: float = 0.0
    q_white: float = 0.0
    q_bright: float = 0.0
    q_ring_glow: float = 0.0
    q_ring_p85: float = 0.0
    shield_gold: float = 0.0
    cinderella_bar: float = 0.0

    @property
    def ultimate_ready(self) -> bool:
        return self.ultimate_state in (ULTIMATE_STATE_READY, ULTIMATE_STATE_QUENCHED)


def _as_bgr_frame(frame) -> np.ndarray | None:
    if frame is None:
        return None
    try:
        arr = np.asarray(frame)
    except Exception:  # noqa: BLE001
        return None
    if arr.ndim != 3 or arr.shape[0] <= 0 or arr.shape[1] <= 0 or arr.shape[2] < 3:
        return None
    if arr.shape[2] > 3:
        arr = arr[:, :, :3]
    if arr.dtype != np.uint8:
        if arr.dtype.kind == "f" and float(arr.max()) <= 1.5:
            arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
        else:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
    return arr


def _load_q_keycap_template() -> np.ndarray | None:
    """加载 [Q] 键帽模板；失败不缓存（资产后置就位时下次调用还能重试）。"""
    global _Q_TEMPLATE_CACHE
    if _Q_TEMPLATE_CACHE is not None:
        return _Q_TEMPLATE_CACHE
    root = Path(__file__).resolve().parents[2]
    candidate = root / "assets" / "templates" / Q_KEYCAP_TEMPLATE_NAME
    if not candidate.is_file():
        return None
    tpl = cv2.imread(str(candidate), cv2.IMREAD_GRAYSCALE)
    if tpl is None or tpl.size <= 0:
        return None
    _Q_TEMPLATE_CACHE = tpl
    return _Q_TEMPLATE_CACHE


def find_q_keycap_anchor(frame, template: np.ndarray | None = None) -> tuple[float, float, float] | None:
    """在右下技能栏搜索 [Q] 键帽，返回 (cx, cy, confidence)；未找到返回 None。"""
    bgr = _as_bgr_frame(frame)
    if bgr is None:
        return None
    tpl = template if template is not None else _load_q_keycap_template()
    if tpl is None or getattr(tpl, "size", 0) <= 0:
        return None
    h, w = bgr.shape[:2]
    sx = w / HUD_REFERENCE_SIZE[0]
    sy = h / HUD_REFERENCE_SIZE[1]
    x0 = max(0, int(round(Q_KEYCAP_SEARCH_BOX[0] * sx)))
    y0 = max(0, int(round(Q_KEYCAP_SEARCH_BOX[1] * sy)))
    x1 = min(w, int(round(Q_KEYCAP_SEARCH_BOX[2] * sx)))
    y1 = min(h, int(round(Q_KEYCAP_SEARCH_BOX[3] * sy)))
    if x1 <= x0 or y1 <= y0:
        return None
    strip = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    th = max(6, int(round(tpl.shape[0] * sy)))
    tw = max(6, int(round(tpl.shape[1] * sx)))
    if strip.shape[0] < th or strip.shape[1] < tw:
        return None
    resized = cv2.resize(tpl, (tw, th)) if (tpl.shape[0] != th or tpl.shape[1] != tw) else tpl
    res = cv2.matchTemplate(strip, resized, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if float(max_val) < Q_KEYCAP_MATCH_THRESHOLD:
        return None
    cx = x0 + max_loc[0] + tw / 2.0
    cy = y0 + max_loc[1] + th / 2.0
    return float(cx), float(cy), float(max_val)


def _circle_stats(
    bgr: np.ndarray,
    cx: float,
    cy: float,
    sx: float,
    sy: float,
    inner_r: float,
    ring_range: tuple[float, float],
) -> tuple[float, float, float, float, float]:
    h, w = bgr.shape[:2]
    rad = int(round(ring_range[1] * max(sx, sy))) + 2
    x0 = max(0, int(round(cx)) - rad)
    x1 = min(w, int(round(cx)) + rad)
    y0 = max(0, int(round(cy)) - rad)
    y1 = min(h, int(round(cy)) + rad)
    if x1 <= x0 or y1 <= y0:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dist = np.sqrt(((xx - cx) / sx) ** 2 + ((yy - cy) / sy) ** 2)
    inner = dist <= inner_r
    ring = (dist >= ring_range[0]) & (dist <= ring_range[1])
    if not inner.any() or not ring.any():
        return 0.0, 0.0, 0.0, 0.0, 0.0
    in_white = float(((val >= 215) & (sat <= 85))[inner].mean())
    in_bright = float((val >= 215)[inner].mean())
    in_p95 = float(np.percentile(val[inner], 95))
    ring_glow = float(((val >= 200) & ((sat <= 90) | (sat >= 95)))[ring].mean())
    ring_p85 = float(np.percentile(val[ring], 85))
    return in_white, in_bright, in_p95, ring_glow, ring_p85


def _measure_shield_gold(bgr: np.ndarray, sx: float, sy: float) -> float:
    h, w = bgr.shape[:2]
    x0 = max(0, int(round(SHIELD_HP_LEFT_BOX[0] * sx)))
    y0 = max(0, int(round(SHIELD_HP_LEFT_BOX[1] * sy)))
    x1 = min(w, int(round(SHIELD_HP_LEFT_BOX[2] * sx)))
    y1 = min(h, int(round(SHIELD_HP_LEFT_BOX[3] * sy)))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    mask = (hue >= 14) & (hue <= 34) & (sat >= 55) & (val >= 165)
    return float(mask.mean())


def _measure_cinderella_bar(bgr: np.ndarray, sx: float, sy: float) -> float:
    h, w = bgr.shape[:2]
    x0 = max(0, int(round(CINDERELLA_BAR_BOX[0] * sx)))
    y0 = max(0, int(round(CINDERELLA_BAR_BOX[1] * sy)))
    x1 = min(w, int(round(CINDERELLA_BAR_BOX[2] * sx)))
    y1 = min(h, int(round(CINDERELLA_BAR_BOX[3] * sy)))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    mask = (hue >= 10) & (hue <= 28) & (sat >= 120) & (val >= 150)
    return float(mask.mean())


def inspect_combat_hud(
    frame,
    *,
    q_anchor: tuple[float, float] | None = None,
    template: np.ndarray | None = None,
) -> CombatHudState | None:
    """分析一帧战斗画面，返回 E/Q 就绪与冷却、灰姑娘淬火态与玩家护盾状态；非战斗/无锚点返回 None。"""
    bgr = _as_bgr_frame(frame)
    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    sx = w / HUD_REFERENCE_SIZE[0]
    sy = h / HUD_REFERENCE_SIZE[1]
    if q_anchor is not None:
        qkx, qky = float(q_anchor[0]), float(q_anchor[1])
        qconf = 1.0
    else:
        found = find_q_keycap_anchor(bgr, template=template)
        if found is None:
            return None
        qkx, qky, qconf = found

    qcx = qkx + Q_CIRCLE_OFFSET[0] * sx
    qcy = qky + Q_CIRCLE_OFFSET[1] * sy
    ecx = qcx + E_FROM_Q_CIRCLE_OFFSET[0] * sx
    ecy = qcy + E_FROM_Q_CIRCLE_OFFSET[1] * sy

    e_white, _e_bright, e_p95, _e_rg, _e_rv = _circle_stats(
        bgr, ecx, ecy, sx, sy, E_INNER_RADIUS, E_RING_RANGE
    )
    q_white, q_bright, _q_p95, q_ring_glow, q_ring_p85 = _circle_stats(
        bgr, qcx, qcy, sx, sy, Q_INNER_RADIUS, Q_RING_RANGE
    )
    shield_gold = _measure_shield_gold(bgr, sx, sy)
    cinderella_bar = _measure_cinderella_bar(bgr, sx, sy)

    skill_ready = e_white >= E_READY_WHITE_MIN and e_p95 >= E_READY_P95_MIN
    if (
        q_bright >= Q_READY_BRIGHT_MIN
        and q_ring_glow >= Q_READY_RING_GLOW_MIN
        and q_ring_p85 >= Q_READY_RING_P85_MIN
    ):
        ultimate_state = ULTIMATE_STATE_READY
    elif (
        cinderella_bar >= CINDERELLA_BAR_GOLD_MIN
        and q_white >= QUENCHED_Q_WHITE_MIN
        and q_ring_glow < Q_READY_RING_GLOW_MIN
    ):
        ultimate_state = ULTIMATE_STATE_QUENCHED
    else:
        ultimate_state = ULTIMATE_STATE_COOLDOWN

    return CombatHudState(
        q_anchor=(qkx, qky),
        q_anchor_confidence=qconf,
        skill_ready=skill_ready,
        ultimate_state=ultimate_state,
        cinderella_quenched=(ultimate_state == ULTIMATE_STATE_QUENCHED),
        has_shield=(shield_gold >= SHIELD_GOLD_MIN),
        e_white=e_white,
        e_p95=e_p95,
        q_white=q_white,
        q_bright=q_bright,
        q_ring_glow=q_ring_glow,
        q_ring_p85=q_ring_p85,
        shield_gold=shield_gold,
        cinderella_bar=cinderella_bar,
    )


def is_skill_ready(frame) -> bool | None:
    state = inspect_combat_hud(frame)
    return None if state is None else state.skill_ready


def get_ultimate_state(frame) -> str | None:
    state = inspect_combat_hud(frame)
    return None if state is None else state.ultimate_state


def is_cinderella_quenched(frame) -> bool | None:
    state = inspect_combat_hud(frame)
    return None if state is None else state.cinderella_quenched


def has_player_shield(frame) -> bool | None:
    state = inspect_combat_hud(frame)
    return None if state is None else state.has_shield
