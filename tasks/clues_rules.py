"""自动收集线索界面的纯逻辑判定与图像启发式（不抓帧、不点击，离线可测）。

行为口径来自 ok-spa「自动收集线索」任务文档（任务一览页）：
- 识别线索收集界面：16:9 下只在右上角小范围找界面标题「线索」，标题缺失时用右下角
  「寻找线索」提示兜底；非 16:9 保留全帧标题查找；
- 可见线索图标逐个点击（同一位置被多模板/启发式命中只算一个）；
- 没有可见线索且仍在线索界面（标题或寻找线索提示）时按住 S 约 0.8s 移动镜头、松开等约
  0.2s 再识别；已经出现「结束观察」时优先点结束观察、不按 S；
- 收完线索才在右下方找「结束观察」：按钮必须由 OCR 文本确认含「结束观察」（双按钮时取
  右侧那个，不误点「继续观察」）；金色按钮外形不算数，避免月卡「续订」之类误判；
- 线索点击间隔（Clue Click Interval）只约束线索到线索；全局点击冷却约束所有点击；
- 页面不明/离开线索界面/失焦/会话超时/最大搜索次数耗尽时停止发输入。

证据状态：本仓库没有线索收集界面的实机截图夹具；线索图标检测默认走可配置模板特征名
（clue_icon_1/2/3、clue_core，当前 assets/templates 中不存在 → 自动退回颜色/形状启发式），
启发式阈值只在离线合成帧测试过，**未实机取证**；实机校准后补模板或覆盖区域/阈值配置。
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np

# ---- 默认文案/区域（离线假定值，未实机取证；全部可经任务配置覆盖） ----
DEFAULT_TITLE_TEXTS = ("线索", "线索收集")
DEFAULT_HINT_TEXTS = ("寻找线索",)
DEFAULT_END_TEXTS = ("结束观察",)
DEFAULT_CONTINUE_TEXTS = ("继续观察",)
DEFAULT_RISK_KEYWORDS = ("续订", "订阅", "支付", "购买", "消耗", "充值", "解锁", "兑换", "花费", "扣除", "扣费")
DEFAULT_TITLE_REGION = (0.72, 0.00, 1.00, 0.16)   # 16:9 右上角标题
DEFAULT_CONTROL_REGION = (0.60, 0.76, 1.00, 1.00)  # 右下角寻找线索提示 / 结束观察按钮

DEFAULT_TITLE_TEXTS_TEXT = "线索,线索收集"
DEFAULT_HINT_TEXTS_TEXT = "寻找线索"
DEFAULT_END_TEXTS_TEXT = "结束观察"
DEFAULT_CONTINUE_TEXTS_TEXT = "继续观察"
DEFAULT_RISK_KEYWORDS_TEXT = "续订,订阅,支付,购买,消耗,充值,解锁,兑换,花费,扣除,扣费"

# ---- 线索图标模板特征名（可配置；缺失时回落颜色/形状启发式） ----
DEFAULT_CLUE_ICON_FEATURES = "clue_icon_1,clue_icon_2,clue_icon_3,clue_core"

# ---- 颜色/形状启发式（离线合成帧验证，未实机取证） ----
HEURISTIC_MIN_AREA_RATIO = 0.00008
HEURISTIC_MAX_AREA_RATIO = 0.008
HEURISTIC_MIN_SIDE_RATIO = 0.008
HEURISTIC_MAX_SIDE_RATIO = 0.12
HEURISTIC_MIN_FILL = 0.15
HEURISTIC_MIN_ASPECT = 0.30
HEURISTIC_MAX_ASPECT = 3.30
CLUE_MERGE_DISTANCE_RATIO = 0.05

# 动作种类
ACTION_IDLE = "idle"
ACTION_CLICK_CLUE = "click_clue"
ACTION_END_OBSERVATION = "end_observation"
ACTION_SCAN_MOVE = "scan_move"
ACTION_WAIT = "wait"
ACTION_STOP_TIMEOUT = "stop_timeout"
ACTION_STOP_MAX_SCAN = "stop_max_scan"

INPUT_ACTION_KINDS = frozenset({ACTION_CLICK_CLUE, ACTION_END_OBSERVATION, ACTION_SCAN_MOVE})


@dataclass(frozen=True)
class TextBox:
    """与 ok.Box 字段兼容的轻量文本框；规则层不依赖 ok-script 运行时。"""

    x: float
    y: float
    width: float
    height: float
    name: str = ""
    confidence: float = 1.0

    @property
    def cx(self):
        return self.x + self.width / 2.0

    @property
    def cy(self):
        return self.y + self.height / 2.0


@dataclass(frozen=True)
class ClueScene:
    """一帧线索收集界面的结构化读数。"""

    title_boxes: tuple = ()
    hint_boxes: tuple = ()
    end_box: object = None
    continue_boxes: tuple = ()
    risk_boxes: tuple = ()
    clue_targets: tuple = ()
    end_text_verified: bool = False

    @property
    def title_found(self):
        return bool(self.title_boxes)

    @property
    def hint_found(self):
        return bool(self.hint_boxes)

    @property
    def page_confirmed(self):
        """标题 / 寻找线索提示 / 已核文字的结束观察按钮任一命中即确认在线索界面。"""

        return bool(self.title_boxes or self.hint_boxes or self.end_box is not None)

    @property
    def has_clues(self):
        return bool(self.clue_targets)


@dataclass(frozen=True)
class CluesAction:
    kind: str = ACTION_IDLE
    box: object = None
    reason: str = ""

    @property
    def is_input(self):
        return self.kind in INPUT_ACTION_KINDS


@dataclass(frozen=True)
class CluesStep:
    """flow 一次轮询结果：动作建议 + 是否真的发送了输入。"""

    action: CluesAction = CluesAction()
    performed: bool = False


# ---------------- 文本/区域/框工具 ----------------


def compact(text):
    return re.sub(r"\s+", "", str(text or ""))


def split_keywords(raw, default=()):
    """把逗号分隔配置拆成列表；留空回退默认值。"""

    if isinstance(raw, (list, tuple)):
        values = [str(item or "").strip() for item in raw]
    else:
        values = [part.strip() for part in str(raw or "").replace("，", ",").split(",")]
    values = [value for value in values if value]
    if not values:
        return list(default)
    return values


def parse_region(raw, default=None):
    """解析 "x1,y1,x2,y2" 归一化区域；非法输入回退默认值。"""

    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            values = tuple(float(item) for item in raw)
        except (TypeError, ValueError):
            return default
    else:
        parts = [part.strip() for part in str(raw or "").replace("，", ",").split(",")]
        if len(parts) != 4:
            return default
        try:
            values = tuple(float(part) for part in parts)
        except ValueError:
            return default
    x1, y1, x2, y2 = values
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        return default
    return (x1, y1, x2, y2)


def frame_size(frame):
    shape = getattr(frame, "shape", None)
    if shape is None or len(shape) < 2:
        return None
    width, height = int(shape[1]), int(shape[0])
    if width <= 0 or height <= 0:
        return None
    return width, height


def region_pixels(region, width, height):
    x1, y1, x2, y2 = region
    return x1 * width, y1 * height, x2 * width, y2 * height


def to_text_box(box):
    if box is None:
        return None
    if isinstance(box, TextBox):
        return box
    return TextBox(
        float(getattr(box, "x", 0.0)), float(getattr(box, "y", 0.0)),
        float(getattr(box, "width", 0.0)), float(getattr(box, "height", 0.0)),
        str(getattr(box, "name", "") or ""), float(getattr(box, "confidence", 1.0) or 0.0),
    )


def boxes_in_region(boxes, region, frame_size=None):
    items = [to_text_box(box) for box in (boxes or []) if box is not None]
    if region is None or frame_size is None:
        return items
    width, height = frame_size
    x1, y1, x2, y2 = region_pixels(region, width, height)
    return [box for box in items if x1 <= box.cx <= x2 and y1 <= box.cy <= y2]


def dedupe_boxes(boxes, overlap_ratio=0.5):
    ordered = sorted(
        (to_text_box(box) for box in (boxes or []) if box is not None),
        key=lambda box: (-box.confidence, box.y, box.x))
    kept = []
    for box in ordered:
        duplicate = False
        for other in kept:
            if (abs(box.cx - other.cx) <= max(box.width, other.width) * overlap_ratio
                    and abs(box.cy - other.cy) <= max(box.height, other.height) * overlap_ratio):
                duplicate = True
                break
        if not duplicate:
            kept.append(box)
    return sorted(kept, key=lambda box: (box.y, box.x))


def find_exact(boxes, texts, frame_size=None, region=None):
    wanted = {compact(item) for item in texts if compact(item)}
    scoped = boxes_in_region(boxes, region, frame_size)
    return dedupe_boxes([box for box in scoped if compact(box.name) in wanted])


def find_contains(boxes, keywords, frame_size=None, region=None):
    words = [compact(item) for item in keywords if compact(item)]
    scoped = boxes_in_region(boxes, region, frame_size)
    return dedupe_boxes([box for box in scoped
                         if any(word in compact(box.name) for word in words)])


def find_risk_boxes(boxes, risk_keywords, frame_size=None, region=None):
    return find_contains(boxes, risk_keywords, frame_size=frame_size, region=region)


# ---------------- 页面分类与动作决策 ----------------


def classify_clue_scene(title_boxes, control_boxes, frame_size, *,
                        title_texts=DEFAULT_TITLE_TEXTS, hint_texts=DEFAULT_HINT_TEXTS,
                        end_texts=DEFAULT_END_TEXTS, continue_texts=DEFAULT_CONTINUE_TEXTS,
                        risk_keywords=DEFAULT_RISK_KEYWORDS,
                        title_region=DEFAULT_TITLE_REGION,
                        control_region=DEFAULT_CONTROL_REGION,
                        clue_targets=(), restrict_title_region=True):
    """把标题/右下角 OCR 框与线索目标组装成 ClueScene。"""

    title_region_used = title_region if restrict_title_region else None
    titles = find_exact(title_boxes, title_texts, frame_size=frame_size,
                        region=title_region_used)
    hints = find_contains(control_boxes, hint_texts, frame_size=frame_size,
                          region=control_region)
    continues = find_contains(control_boxes, continue_texts, frame_size=frame_size,
                              region=control_region)
    risks = find_risk_boxes(control_boxes, risk_keywords, frame_size=frame_size,
                            region=control_region)
    end_candidates = []
    for box in find_contains(control_boxes, end_texts, frame_size=frame_size,
                             region=control_region):
        text = compact(box.name)
        if any(compact(word) and compact(word) in text for word in risk_keywords):
            continue  # 按钮文案同时含风险词（如扣费/续订）：不当作结束观察
        if any(compact(word) in text for word in end_texts if compact(word)):
            end_candidates.append(box)
    end_box = None
    end_verified = False
    if end_candidates:
        # 双按钮（继续观察/结束观察）取右侧那个；不点左侧继续观察
        end_box = max(end_candidates, key=lambda box: (box.cx, box.cy))
        end_verified = any(compact(word) in compact(end_box.name)
                           for word in end_texts if compact(word))
    targets = tuple(to_text_box(box) for box in (clue_targets or ()) if box is not None)
    return ClueScene(
        title_boxes=tuple(titles),
        hint_boxes=tuple(hints),
        end_box=end_box,
        continue_boxes=tuple(continues),
        risk_boxes=tuple(risks),
        clue_targets=targets,
        end_text_verified=end_verified,
    )


def _elapsed(now, then, interval):
    return then is None or (now - float(then)) >= max(0.0, float(interval))


def _same_target(first, second, tolerance=12.0):
    if first is None or second is None:
        return False
    return (abs(first.cx - second.cx) <= tolerance
            and abs(first.cy - second.cy) <= tolerance)


def _choose_clue_target(targets, last_clicked_target):
    """优先点击尚未刚点过的目标（避免某个误检图标一直占住第一顺位），只剩它时重试。"""

    if last_clicked_target is not None and len(targets) > 1:
        for target in targets:
            if not _same_target(target, last_clicked_target):
                return target
    return targets[0]


def decide_clues_action(scene, *, now, last_clue_click_at=None, last_any_click_at=None,
                        clue_click_interval=1.0, click_cooldown=1.0,
                        scan_moves=0, max_scan_moves=40,
                        session_started_at=None, session_timeout=300.0,
                        end_clicked_at=None, end_retry_interval=5.0,
                        last_clicked_target=None):
    """根据线索界面读数与时间状态给出动作建议（不修改状态）。"""

    if scene is None or not scene.page_confirmed:
        return CluesAction(ACTION_IDLE, reason="不在线索收集界面/页面不明")
    if (session_started_at is not None and session_timeout > 0
            and now - float(session_started_at) >= float(session_timeout)):
        return CluesAction(ACTION_STOP_TIMEOUT, reason="线索会话超时，停止输入")
    if scene.clue_targets:
        if not _elapsed(now, last_any_click_at, click_cooldown):
            return CluesAction(ACTION_WAIT, reason="全局点击冷却中")
        if not _elapsed(now, last_clue_click_at, clue_click_interval):
            return CluesAction(ACTION_WAIT, reason="线索点击间隔未到")
        target = _choose_clue_target(scene.clue_targets, last_clicked_target)
        return CluesAction(ACTION_CLICK_CLUE, box=target,
                           reason="点击可见线索（当前可见 %d 个）" % len(scene.clue_targets))
    if scene.end_box is not None:
        if not scene.end_text_verified:
            return CluesAction(ACTION_WAIT, reason="结束观察按钮未通过文字核对")
        if not _elapsed(now, end_clicked_at, end_retry_interval):
            return CluesAction(ACTION_WAIT, reason="结束观察已点击，等待按钮消失再重试")
        if not _elapsed(now, last_any_click_at, click_cooldown):
            return CluesAction(ACTION_WAIT, reason="全局点击冷却中")
        return CluesAction(ACTION_END_OBSERVATION, box=scene.end_box,
                           reason="无可见线索且已核对按钮文字「结束观察」")
    if max_scan_moves > 0 and scan_moves >= max_scan_moves:
        return CluesAction(ACTION_STOP_MAX_SCAN, reason="达到最大搜索次数，停止移动镜头")
    if not _elapsed(now, last_any_click_at, click_cooldown):
        return CluesAction(ACTION_WAIT, reason="最近点击后等待画面稳定")
    return CluesAction(ACTION_SCAN_MOVE, reason="仍在线索界面且无可见线索，移动镜头搜索")


# ---------------- 线索图标：模板合并 + 颜色/形状启发式 ----------------


def _bright_mask(image):
    """亮暖色（金）或高亮白掩码：线索图标外圈/核心通常是金/白亮色。"""

    if image is None or getattr(image, "ndim", 0) < 2 or image.size == 0:
        return None
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    hsv = cv2.cvtColor(np.ascontiguousarray(image[:, :, :3]), cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    warm = (hue >= 8) & (hue <= 42) & (sat >= 70) & (val >= 170)
    bright = (sat <= 45) & (val >= 225)
    return ((warm | bright).astype("uint8")) * 255


def _center_ignored(box, ignore_regions, size):
    if not ignore_regions:
        return False
    width, height = size
    for region in ignore_regions:
        if region is None:
            continue
        x1, y1, x2, y2 = region_pixels(region, width, height)
        if x1 <= box.cx <= x2 and y1 <= box.cy <= y2:
            return True
    return False


def find_clue_color_targets(frame, *, ignore_regions=(), max_targets=8,
                            min_area_ratio=HEURISTIC_MIN_AREA_RATIO,
                            max_area_ratio=HEURISTIC_MAX_AREA_RATIO,
                            min_side_ratio=HEURISTIC_MIN_SIDE_RATIO,
                            max_side_ratio=HEURISTIC_MAX_SIDE_RATIO):
    """模板缺失时的启发式线索图标检测：亮暖/高亮小连通域（离线合成帧验证）。"""

    size = frame_size(frame)
    if size is None:
        return []
    width, height = size
    mask = _bright_mask(frame)
    if mask is None:
        return []
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    full_area = float(width * height)
    candidates = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if w <= 0 or h <= 0:
            continue
        if x <= 0 or y <= 0 or x + w >= width or y + h >= height:
            continue  # 贴屏幕边，可能是被裁掉一半的图标/UI
        if area < min_area_ratio * full_area or area > max_area_ratio * full_area:
            continue
        if w < min_side_ratio * width or w > max_side_ratio * width:
            continue
        if h < min_side_ratio * height or h > max_side_ratio * height:
            continue
        aspect = w / float(h)
        if aspect < HEURISTIC_MIN_ASPECT or aspect > HEURISTIC_MAX_ASPECT:
            continue
        fill = area / float(w * h)
        if fill < HEURISTIC_MIN_FILL:
            continue
        box = TextBox(float(x), float(y), float(w), float(h), "clue_icon_heuristic",
                      min(1.0, fill))
        if _center_ignored(box, ignore_regions, size):
            continue
        candidates.append(box)
    candidates.sort(key=lambda box: (box.cy, box.cx))
    return candidates[:max(0, int(max_targets))]


def merge_clue_targets(template_boxes, heuristic_boxes, frame_size, *,
                       merge_distance_ratio=CLUE_MERGE_DISTANCE_RATIO, max_targets=8):
    """合并模板命中与启发式目标；同位置只保留一个（模板优先）。"""

    if frame_size is None:
        return ()
    width, height = frame_size
    distance = max(1.0, float(merge_distance_ratio) * min(width, height))
    merged = []
    for source in (template_boxes or (), heuristic_boxes or ()):
        for raw in source:
            box = to_text_box(raw)
            if box is None:
                continue
            duplicate = False
            for other in merged:
                if ((box.cx - other.cx) ** 2 + (box.cy - other.cy) ** 2) <= distance * distance:
                    duplicate = True
                    break
            if not duplicate:
                merged.append(box)
    merged.sort(key=lambda box: (box.cy, box.cx))
    return tuple(merged[:max(0, int(max_targets))])
