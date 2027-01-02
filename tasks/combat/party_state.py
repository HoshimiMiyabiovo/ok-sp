"""队伍轮盘状态读屏：阵亡/力竭（downed）= 头像灰度 + 外圈饱和红弧（纯只读，不发送任何输入）。

2026-12-31 使用者口径：自动化脚本的阵亡判据采用「头像区域饱和度低（呈灰度）+ 外圈有红色弧」
两个信号同时成立；单看红色像素会把整圈红色描边或红色头发（阿芙等）的彩色头像误报（旧
``slot_is_exhausted`` 只看红弧几何，2026-12-21 因此从战斗主链路摘除）。

判定口径：
- 红弧（沿用 2026-12-19 实机取证）：槽位框右半内「高 >= 0.40H、宽 <= 0.40W、高 >= 1.6 宽、
  归一化面积 >= 80」的饱和红色连通域（1080p 约 24x59 px）；
- 头像灰度（2026-12-31 新增）：槽位框中心内盘（圆心=框中心，半径=0.26*min(W,H)）剔除红弧
  像元后，RGB 色度（max-min）均值 <= 10 且无彩色像元（色度 <= 10、亮度 >= 35）占比 >= 0.60。

夹具实测（内盘 mean_chroma / 无彩色占比，1080p 参考槽位框）：
- ``ok_templates/combat_party_exhausted.png``（2026-12-19 实机）：
  * 4 号考狄莱：头像灰度（≈2.9 / 0.77）+ 右侧红弧 → 阵亡；
  * 1 号侦探：整圈红色描边、头像仍彩色（≈31.1 / 0.09）→ 不判阵亡（旧红弧判定的误报来源）；
  * 2 号劳伦当前位 / 3 号阿芙：彩色无红弧 → 正常。
- ``ok_templates/combat_execute_prompt.png``（2026-12-19 同一时刻的处决提示帧）：
  * 4 号考狄莱：头像灰度 + 右侧红弧 → 阵亡；
  * 1 号侦探（当前位）：彩色 + 右侧红弧 → 不判阵亡：旧 ``slot_is_exhausted`` 只看红弧，
    两帧的 1 号侦探都会被它命中，这正是 2026-12-21 摘除旧判定要排除的误报。
- ``ok_templates/combat_party_downed_1231.png``（2026-12-31 使用者实机截图，左下 UID 已涂黑）：
  * 3 号槽位：头像灰度（≈6.7 / 0.82）+ 右侧红弧、无数字角标 → 阵亡；
  * 1/2/4 号：彩色无红弧 → 正常（当前位=1 号，2/4 号角标命中）。
- 其余全量夹具（party_hud*.png / main_world*.png / combat_hud*.png / daily_training_combat.png /
  combat_out_of_combat.jpg / 闪光视频帧）四槽位全部不命中：彩色槽位 mean_chroma 最低 ≈11.7、
  无彩色占比最高 ≈0.36，与灰度槽位完全分离。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

# ---- 红弧判据（HSV 饱和红；OpenCV H: 0-179, S/V: 0-255；取力竭红弧实测口径）----
EXHAUSTED_RED_HUE_LOW = 10
EXHAUSTED_RED_HUE_HIGH = 170
EXHAUSTED_RED_SAT_MIN = 140
EXHAUSTED_RED_VAL_MIN = 120
# 竖向弧标几何门槛（相对槽位框宽高）
EXHAUSTED_ARC_MIN_CENTER_X = 0.55
EXHAUSTED_ARC_MIN_HEIGHT = 0.40
EXHAUSTED_ARC_MAX_WIDTH = 0.40
EXHAUSTED_ARC_MIN_ASPECT = 1.6
# 归一化到参考槽位框（115x112）的红色像素面积门槛
EXHAUSTED_ARC_MIN_AREA = 80.0
EXHAUSTED_REFERENCE_BOX_AREA = 115.0 * 112.0

# ---- 头像灰度判据（2026-12-31；槽位框中心内盘，1080p 约 29px 半径）----
PORTRAIT_DISC_CENTER = (0.50, 0.50)
PORTRAIT_DISC_RADIUS_RATIO = 0.26
# 像元色度（max(R,G,B) - min(R,G,B)）不超过该值视为无彩色（纯灰）
PORTRAIT_ACHROMATIC_CHROMA_MAX = 10
# 过暗像元（阴影/黑描边）不参与无彩色占比，避免黑块被当成灰度头像
PORTRAIT_ACHROMATIC_MIN_VALUE = 35
# 全量夹具实测：灰度槽位 mean_chroma 2.9~6.7、无彩色占比 0.77~0.82；
# 彩色槽位 mean_chroma 最低 11.7、无彩色占比最高 0.36（两个判据都有明显余量）
PORTRAIT_GRAY_MEAN_CHROMA_MAX = 10.0
PORTRAIT_GRAY_ACHROMATIC_MIN = 0.60


@dataclass(frozen=True)
class SlotDownedState:
    """单个队伍槽位的阵亡/力竭读屏结果（红弧与头像灰度同时成立才算阵亡）。"""

    red_arc: bool
    portrait_gray: bool
    mean_chroma: float = 0.0
    achromatic_frac: float = 0.0
    arc_box: tuple[int, int, int, int] | None = None

    @property
    def downed(self) -> bool:
        return self.red_arc and self.portrait_gray


def _box_rect(box):
    """取 Box/tuple 的 (x, y, w, h)；字段缺失或非法返回 None。"""
    if box is None:
        return None
    x = getattr(box, "x", None)
    y = getattr(box, "y", None)
    w = getattr(box, "width", None)
    h = getattr(box, "height", None)
    if x is None or y is None or w is None or h is None:
        if isinstance(box, (tuple, list)) and len(box) >= 4:
            x, y, w, h = box[:4]
        else:
            return None
    try:
        x, y, w, h = int(x), int(y), int(w), int(h)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _crop_slot(frame, box) -> np.ndarray | None:
    """裁出槽位框内画面；frame/box 非法或裁出空图返回 None。"""
    if frame is None:
        return None
    try:
        if getattr(frame, "ndim", 0) < 3 or frame.shape[0] <= 0 or frame.shape[1] <= 0:
            return None
    except Exception:
        return None
    rect = _box_rect(box)
    if rect is None:
        return None
    x, y, w, h = rect
    frame_h, frame_w = frame.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(frame_w, x + w), min(frame_h, y + h)
    if x2 <= x1 or y2 <= y1:
        return None
    try:
        crop = frame[y1:y2, x1:x2]
    except Exception:
        return None
    if crop.size == 0 or crop.ndim < 3 or crop.shape[2] < 3:
        return None
    return crop


def _red_mask(crop: np.ndarray) -> np.ndarray:
    """槽位框内的饱和红掩码（H 0-179 / S,V 0-255）。"""
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    return (
        ((hue <= EXHAUSTED_RED_HUE_LOW) | (hue >= EXHAUSTED_RED_HUE_HIGH))
        & (sat >= EXHAUSTED_RED_SAT_MIN)
        & (val >= EXHAUSTED_RED_VAL_MIN)
    )


def _find_red_arc(crop: np.ndarray) -> tuple[int, int, int, int] | None:
    """在槽位框内找力竭红弧连通域；命中返回 (cx, cy, cw, ch)，否则 None。"""
    mask = _red_mask(crop)
    if not bool(mask.any()):
        return None
    num, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    crop_w, crop_h = crop.shape[1], crop.shape[0]
    area_scale = EXHAUSTED_REFERENCE_BOX_AREA / float(crop_w * crop_h)
    for index in range(1, num):
        cx, cy, cw, ch, area = (int(v) for v in stats[index])
        if cx + cw / 2.0 < EXHAUSTED_ARC_MIN_CENTER_X * crop_w:
            continue
        if ch < EXHAUSTED_ARC_MIN_HEIGHT * crop_h:
            continue
        if cw > EXHAUSTED_ARC_MAX_WIDTH * crop_w:
            continue
        if ch < EXHAUSTED_ARC_MIN_ASPECT * cw:
            continue
        if area * area_scale < EXHAUSTED_ARC_MIN_AREA:
            continue
        return cx, cy, cw, ch
    return None


def _portrait_gray_metrics(crop: np.ndarray) -> tuple[float, float] | None:
    """头像内盘色度统计：返回 (色度均值, 无彩色像元占比)，无有效像素返回 None。"""
    crop_h, crop_w = crop.shape[:2]
    cx = crop_w * PORTRAIT_DISC_CENTER[0]
    cy = crop_h * PORTRAIT_DISC_CENTER[1]
    radius = PORTRAIT_DISC_RADIUS_RATIO * min(crop_w, crop_h)
    if radius <= 0:
        return None
    yy, xx = np.mgrid[0:crop_h, 0:crop_w]
    disc = ((xx - cx) ** 2 + (yy - cy) ** 2) <= radius * radius
    # 红弧像元不计入灰度统计（弧本身是饱和红，会把低饱和度结果拉高）
    sel = disc & ~_red_mask(crop)
    if not bool(sel.any()):
        return None
    b = crop[:, :, 0].astype(np.int16)
    g = crop[:, :, 1].astype(np.int16)
    r = crop[:, :, 2].astype(np.int16)
    hi = np.maximum(np.maximum(b, g), r)
    lo = np.minimum(np.minimum(b, g), r)
    chroma = (hi - lo)[sel].astype(np.float32)
    value = hi[sel].astype(np.float32)
    mean_chroma = float(chroma.mean())
    achromatic = float(((chroma <= PORTRAIT_ACHROMATIC_CHROMA_MAX)
                        & (value >= PORTRAIT_ACHROMATIC_MIN_VALUE)).mean())
    return mean_chroma, achromatic


def inspect_slot(frame, box) -> SlotDownedState | None:
    """读单个槽位：返回红弧/头像灰度/阵亡状态与诊断指标；frame/box 非法返回 None。"""
    crop = _crop_slot(frame, box)
    if crop is None:
        return None
    try:
        arc_box = _find_red_arc(crop)
        metrics = _portrait_gray_metrics(crop)
    except Exception:
        return None
    mean_chroma, achromatic = metrics if metrics is not None else (0.0, 0.0)
    portrait_gray = (
        metrics is not None
        and mean_chroma <= PORTRAIT_GRAY_MEAN_CHROMA_MAX
        and achromatic >= PORTRAIT_GRAY_ACHROMATIC_MIN
    )
    return SlotDownedState(
        red_arc=arc_box is not None,
        portrait_gray=portrait_gray,
        mean_chroma=mean_chroma,
        achromatic_frac=achromatic,
        arc_box=arc_box,
    )


def slot_portrait_is_gray(frame, box) -> bool:
    """槽位头像区域是否呈灰度（内盘低色度 + 无彩色像元占比达标）。"""
    state = inspect_slot(frame, box)
    return bool(state is not None and state.portrait_gray)


def slot_is_exhausted(frame, box) -> bool:
    """槽位框内是否检测到力竭红弧标（2026-12-19 旧口径，仅红弧几何）。

    保留用于历史夹具回归；判阵亡请用 ``slot_is_downed``（红弧 + 头像灰度），
    旧口径会把整圈红色描边的彩色头像（如 combat_party_exhausted.png 的 1 号侦探）判成力竭。
    """
    state = inspect_slot(frame, box)
    return bool(state is not None and state.red_arc)


def slot_is_downed(frame, box) -> bool:
    """槽位是否阵亡/力竭：头像呈灰度且外圈有饱和红色弧标（两者同时成立）。"""
    state = inspect_slot(frame, box)
    return bool(state is not None and state.downed)


def downed_slot_indices(frame, boxes) -> list[int]:
    """扫描整排槽位框，返回判为阵亡/力竭的槽位下标（升序）；非法槽位自动跳过。"""
    if frame is None or boxes is None:
        return []
    downed: list[int] = []
    for index, box in enumerate(boxes):
        if slot_is_downed(frame, box):
            downed.append(index)
    return downed
