"""咖啡工坊视觉识别核心（改编自 Qian0318/sp-auto-coffee 的 coffee_bot.py，MIT License）。

来源与许可：
- 上游仓库：https://github.com/Qian0318/sp-auto-coffee （MIT，Copyright (c) 2026 千）
- 上游 LICENSE / README / config.json / assets/signatures/*.png 原样保留在
  third_party/spcoffee/；来源与改动说明见同目录 NOTICE.md。
- 本文件只保留「纯视觉识别 + 配置模型」：SIFT 特征匹配识别入口（标题/开始制作按钮）、
  步骤（step1~step4）、左侧目标槽位与右侧候选卡片、候选选中标记、火候条（step3）、
  牛奶打发条（step4 箭头/色块）与结算结束特征。
- 上游的屏幕抓取（mss）、窗口查找/聚焦（pywin32/psutil）与直接键鼠输入（pyautogui）
  全部删除：ok-sp 的流程层（tasks/coffee_flow.py）统一从 executor 帧取图，并通过
  GameTaskBase 的输入守卫（click/send_key/mouse_down/mouse_up）发送操作。
- 识别算法、ROI、坐标、阈值与上游 config.json 保持一致，不在这里放宽任何判定；
  坐标基准仍是 config.json 的 baseline_size（2730x1536），流程层用
  CoffeeConfig.relative_point() 换算成屏幕比例再交给 box_of_screen。

术语对应（沿用上游）：
- 步骤 (Step)：一次选择阶段（step1 咖啡豆&杯型 / step2 配料选择 / step3 布粉火候 /
  step4 牛奶打发）。
- 目标 (Target)：左侧订单区要求满足的图标。
- 候选 (Candidate)：右侧可点击的配方选项。
- 推进 (Advance)：按 Space 从当前步骤进入下一步骤。
- 识别队列 (Recognition queue)：step1 识别当前订单行时记录整行图标特征，step2 直接取用，
  避免订单行上移过渡时漏选。
- 结束特征 (End marker)：结算/评分界面中用于停止制作循环的视觉标志。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Sequence

import cv2
import numpy as np

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = PACKAGE_DIR / "config.json"


class BotError(RuntimeError):
    """脚本无法继续执行时抛出（配置/模板可读但画面不符合预期）。"""


class ConfigError(BotError):
    """配置文件或模板文件不合法。"""


# ---------------------------------------------------------------------------
# 图像读取与归一化
# ---------------------------------------------------------------------------


def imread_color(path: Path) -> np.ndarray:
    """支持中文路径的 BGR 读取（上游同实现：np.fromfile + cv2.imdecode）。"""

    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ConfigError(f"无法读取图片：{path}")
    return image


def imread_gray(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ConfigError(f"无法读取图片：{path}")
    return image


def normalize_frame(
    frame: np.ndarray,
    baseline: tuple[int, int],
    aspect_tolerance: float,
) -> np.ndarray:
    """校验 16:9 比例并缩放到基准尺寸（上游同实现）。"""

    if frame is None or getattr(frame, "size", 0) == 0:
        raise BotError("截图内容为空。")
    height, width = frame.shape[:2]
    base_width, base_height = baseline
    expected = base_width / base_height
    actual = width / height
    if abs(actual - expected) / expected > aspect_tolerance:
        raise BotError(
            f"画面比例不符合要求：当前为 {width}x{height}，"
            f"需要接近 {base_width}x{base_height} 的 16:9 全屏画面。"
        )
    if (width, height) != baseline:
        interpolation = cv2.INTER_AREA if width > base_width else cv2.INTER_CUBIC
        frame = cv2.resize(frame, baseline, interpolation=interpolation)
    return frame


# ---------------------------------------------------------------------------
# 配置模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @classmethod
    def from_value(cls, value: Sequence[int], label: str = "矩形") -> "Rect":
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            raise ConfigError(f"{label} 必须是 [x, y, width, height] 四个整数。")
        try:
            x, y, w, h = (int(v) for v in value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{label} 含有非整数值。") from exc
        if w <= 0 or h <= 0:
            raise ConfigError(f"{label} 的宽高必须大于 0。")
        return cls(x, y, w, h)

    def crop(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        if self.x < 0 or self.y < 0 or self.x + self.w > width or self.y + self.h > height:
            raise BotError(
                f"识别区域超出画面：{self.x},{self.y},{self.w},{self.h}；"
                f"画面为 {width}x{height}。"
            )
        return image[self.y : self.y + self.h, self.x : self.x + self.w]


@dataclass(frozen=True)
class SiftSettings:
    nfeatures: int = 1000
    contrast_threshold: float = 0.02
    edge_threshold: float = 10.0
    ratio_test: float = 0.75


@dataclass(frozen=True)
class Signature:
    name: str
    template_path: Path
    roi: Rect
    min_good_matches: int
    upscale: float = 1.0


@dataclass(frozen=True)
class Candidate:
    name: str
    category: str
    rect: Rect
    click: tuple[int, int]


@dataclass(frozen=True)
class FireControlDef:
    bar: Rect
    target_line_threshold: int
    fill_threshold: int
    release_lead_pixels: int
    max_hold_seconds: float


@dataclass(frozen=True)
class TimingControlDef:
    arrow_template_path: Path
    arrow_roi: Rect
    arrow_match_threshold: float
    arrow_mask_value_min: int
    arrow_mask_saturation_max: int
    bar: Rect
    target_brightness_threshold: int
    arrow_hit_margin_pixels: int
    min_press_interval_seconds: float
    target_change_pixels: int
    max_step_seconds: float
    signature_miss_frames: int


@dataclass(frozen=True)
class StepDef:
    name: str
    title: str
    signature: Signature
    action: str
    candidates: tuple[Candidate, ...]
    target_slots: Optional[tuple[Rect, ...]]
    required_categories: tuple[str, ...]
    advance_key: str
    wait_for: str
    transition_timeout_seconds: float
    fire_control: Optional[FireControlDef]
    timing_control: Optional[TimingControlDef]
    next_row_target_slots: Optional[tuple[Rect, ...]] = None


@dataclass(frozen=True)
class EndDef:
    signature: Optional[Signature]


@dataclass(frozen=True)
class EntryDef:
    title_signature: Signature
    start_button_signature: Signature
    click: tuple[int, int]
    start_button_alternatives: tuple[Signature, ...] = ()

    def buttons(self) -> tuple[Signature, ...]:
        """按顺序返回开始按钮签名：下标 0 为日常按钮，1+ 为备选（峰值）按钮。"""

        return (self.start_button_signature, *self.start_button_alternatives)


@dataclass(frozen=True)
class MarkerSettings:
    right_inset: int
    top_offset: int
    width: int
    height: int
    min_p90: int
    click_confirm_timeout_seconds: float


@dataclass(frozen=True)
class CoffeeConfig:
    """从上游 config.json 解析出的识别配置（去掉窗口/抓屏/启动倒计时等上游运行参数）。"""

    root: Path
    baseline: tuple[int, int]
    aspect_tolerance: float
    entry: EntryDef
    sift: SiftSettings
    target_slots: tuple[Rect, ...]
    target_min_good_matches: int
    target_min_margin: int
    target_upscale: float
    marker_settings: MarkerSettings
    steps: tuple[StepDef, ...]
    end: EndDef

    def normalize(self, frame: np.ndarray) -> np.ndarray:
        return normalize_frame(frame, self.baseline, self.aspect_tolerance)

    def relative_point(self, point: tuple[int, int]) -> tuple[float, float]:
        """把基准坐标（config.json 的 2730x1536 体系）换算成屏幕比例 (0..1)。"""

        width, height = self.baseline
        return (point[0] / width, point[1] / height)

    def relative_box(self, rect: Rect) -> tuple[float, float, float, float]:
        """把基准矩形换算成屏幕比例矩形 (x, y, w, h)。"""

        width, height = self.baseline
        return (rect.x / width, rect.y / height, rect.w / width, rect.h / height)

    def step_by_name(self, name: str) -> Optional[StepDef]:
        for step in self.steps:
            if step.name == name:
                return step
        return None


def _as_float(mapping: dict[str, Any], key: str, default: float) -> float:
    value = mapping.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {key} 必须是数字。") from exc


def _as_int(mapping: dict[str, Any], key: str, default: int) -> int:
    value = mapping.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {key} 必须是整数。") from exc


def _ensure_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} 必须是对象。")
    return value


def _parse_signature(
    raw: dict[str, Any],
    name: str,
    root: Path,
    *,
    default_upscale: float = 1.0,
) -> Signature:
    template_value = raw.get("template")
    if not isinstance(template_value, str) or not template_value.strip():
        raise ConfigError(f"{name} 的 signature.template 不能为空。")
    template_path = (root / template_value).resolve()
    if not template_path.is_file():
        raise ConfigError(f"{name} 的特征模板不存在：{template_path}")
    roi_value = raw.get("roi", [0, 0, 2730, 1536])
    roi = Rect.from_value(roi_value, f"{name}.signature.roi")
    min_good = _as_int(raw, "min_good_matches", 30)
    if min_good <= 0:
        raise ConfigError(f"{name} 的 min_good_matches 必须大于 0。")
    upscale = _as_float(raw, "upscale", default_upscale)
    if upscale <= 0:
        raise ConfigError(f"{name} 的 upscale 必须大于 0。")
    return Signature(name, template_path, roi, min_good, upscale)


def load_config(config_path: str | Path) -> CoffeeConfig:
    """读取上游 config.json（保留全部识别项校验；窗口/抓屏字段不参与解析）。"""

    path = Path(config_path).resolve()
    if not path.is_file():
        raise ConfigError(f"配置文件不存在：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"无法读取配置文件 {path}：{exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("配置文件根节点必须是对象。")

    root = path.parent
    baseline_value = raw.get("baseline_size", [2730, 1536])
    if not isinstance(baseline_value, (list, tuple)) or len(baseline_value) != 2:
        raise ConfigError("baseline_size 必须是 [width, height]。")
    baseline = (int(baseline_value[0]), int(baseline_value[1]))
    if baseline[0] <= 0 or baseline[1] <= 0:
        raise ConfigError("baseline_size 的宽高必须大于 0。")

    capture = _ensure_mapping(raw.get("capture", {}), "capture")
    aspect_tolerance = _as_float(capture, "aspect_tolerance", 0.01)
    if aspect_tolerance <= 0:
        raise ConfigError("aspect_tolerance 必须大于 0。")

    sift_raw = _ensure_mapping(raw.get("sift", {}), "sift")
    sift = SiftSettings(
        nfeatures=_as_int(sift_raw, "nfeatures", 1000),
        contrast_threshold=_as_float(sift_raw, "contrast_threshold", 0.02),
        edge_threshold=_as_float(sift_raw, "edge_threshold", 10.0),
        ratio_test=_as_float(sift_raw, "ratio_test", 0.75),
    )
    if sift.nfeatures <= 0 or not (0 < sift.ratio_test < 1):
        raise ConfigError("sift 配置不合法。")

    entry_raw = _ensure_mapping(raw.get("entry"), "entry")
    entry_title = _parse_signature(
        _ensure_mapping(entry_raw.get("title"), "entry.title"), "entry.title", root
    )
    entry_start_button = _parse_signature(
        _ensure_mapping(entry_raw.get("start_button"), "entry.start_button"),
        "entry.start_button", root,
    )
    button_alternatives_raw = entry_raw.get("start_button_alternatives", [])
    if not isinstance(button_alternatives_raw, list):
        raise ConfigError("entry.start_button_alternatives 必须是数组。")
    entry_start_button_alternatives = tuple(
        _parse_signature(
            _ensure_mapping(value, f"entry.start_button_alternatives[{index}]"),
            f"entry.start_button_alternatives[{index}]",
            root,
        )
        for index, value in enumerate(button_alternatives_raw)
    )
    entry_click_raw = entry_raw.get("click")
    if not isinstance(entry_click_raw, (list, tuple)) or len(entry_click_raw) != 2:
        raise ConfigError("entry.click 必须是 [x, y]。")
    entry_click = (int(entry_click_raw[0]), int(entry_click_raw[1]))
    entry = EntryDef(
        entry_title,
        entry_start_button,
        entry_click,
        entry_start_button_alternatives,
    )

    slots_raw = raw.get("target_slots")
    if not isinstance(slots_raw, list) or not slots_raw:
        raise ConfigError("target_slots 必须是非空数组。")
    target_slots = tuple(
        Rect.from_value(value, f"target_slots[{index}]")
        for index, value in enumerate(slots_raw)
    )

    target_matching = _ensure_mapping(raw.get("target_matching", {}), "target_matching")
    target_min_good = _as_int(target_matching, "min_good_matches", 25)
    target_min_margin = _as_int(target_matching, "min_margin", 8)
    target_upscale = _as_float(target_matching, "upscale", 2.0)
    if target_min_good <= 0:
        raise ConfigError("target_matching.min_good_matches 必须大于 0。")
    if target_min_margin < 0:
        raise ConfigError("target_matching.min_margin 不能为负数。")
    if target_upscale <= 0:
        raise ConfigError("target_matching.upscale 必须大于 0。")

    marker_raw = _ensure_mapping(raw.get("selection_marker", {}), "selection_marker")
    marker_settings = MarkerSettings(
        right_inset=_as_int(marker_raw, "right_inset", 52),
        top_offset=_as_int(marker_raw, "top_offset", 3),
        width=_as_int(marker_raw, "width", 48),
        height=_as_int(marker_raw, "height", 48),
        min_p90=_as_int(marker_raw, "min_p90", 190),
        click_confirm_timeout_seconds=_as_float(
            marker_raw, "click_confirm_timeout_seconds", 1.0
        ),
    )
    if (
        marker_settings.right_inset <= 0
        or marker_settings.top_offset < 0
        or marker_settings.width <= 0
        or marker_settings.height <= 0
    ):
        raise ConfigError("selection_marker 的区域参数必须是正数（top_offset 可为 0）。")
    if not (0 <= marker_settings.min_p90 <= 255):
        raise ConfigError("selection_marker.min_p90 必须在 0–255 之间。")
    if marker_settings.click_confirm_timeout_seconds <= 0:
        raise ConfigError("selection_marker.click_confirm_timeout_seconds 必须大于 0。")

    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        raise ConfigError("steps 必须是非空数组。")
    steps: list[StepDef] = []
    seen_step_names: set[str] = set()
    for index, step_value in enumerate(steps_raw):
        step_raw = _ensure_mapping(step_value, f"steps[{index}]")
        name_value = step_raw.get("name")
        if not isinstance(name_value, str) or not name_value.strip():
            raise ConfigError(f"steps[{index}].name 不能为空。")
        name = name_value.strip()
        if name in seen_step_names:
            raise ConfigError(f"步骤名重复：{name}")
        seen_step_names.add(name)

        signature = _parse_signature(
            _ensure_mapping(step_raw.get("signature"), f"{name}.signature"), name, root
        )
        action = str(step_raw.get("action", "advance_only")).strip()
        if action not in {
            "match_and_advance",
            "advance_only",
            "hold_to_target",
            "timed_press",
        }:
            raise ConfigError(
                f"{name}.action 只支持 match_and_advance、advance_only、"
                "hold_to_target 或 timed_press。"
            )

        candidates_raw = step_raw.get("candidates", [])
        if not isinstance(candidates_raw, list):
            raise ConfigError(f"{name}.candidates 必须是数组。")
        candidates: list[Candidate] = []
        seen_candidate_names: set[str] = set()
        for c_index, candidate_value in enumerate(candidates_raw):
            candidate_raw = _ensure_mapping(
                candidate_value, f"{name}.candidates[{c_index}]"
            )
            candidate_name = str(candidate_raw.get("name", "")).strip()
            category = str(candidate_raw.get("category", "")).strip()
            if not candidate_name or not category:
                raise ConfigError(
                    f"{name}.candidates[{c_index}] 的 name 和 category 不能为空。"
                )
            if candidate_name in seen_candidate_names:
                raise ConfigError(f"{name} 中候选名重复：{candidate_name}")
            seen_candidate_names.add(candidate_name)
            rect = Rect.from_value(
                candidate_raw.get("rect"), f"{name}.{candidate_name}.rect"
            )
            click_value = candidate_raw.get("click")
            if not isinstance(click_value, (list, tuple)) or len(click_value) != 2:
                raise ConfigError(f"{name}.{candidate_name}.click 必须是 [x, y]。")
            click = (int(click_value[0]), int(click_value[1]))
            candidates.append(Candidate(candidate_name, category, rect, click))

        target_slots_raw = step_raw.get("target_slots")
        if target_slots_raw is None:
            step_target_slots = None
        else:
            if not isinstance(target_slots_raw, list) or not target_slots_raw:
                raise ConfigError(f"{name}.target_slots 必须是非空数组。")
            step_target_slots = tuple(
                Rect.from_value(value, f"{name}.target_slots[{slot_index}]")
                for slot_index, value in enumerate(target_slots_raw)
            )
        next_row_slots_raw = step_raw.get("next_row_target_slots")
        if next_row_slots_raw is None:
            step_next_row_target_slots = None
        else:
            if not isinstance(next_row_slots_raw, list) or not next_row_slots_raw:
                raise ConfigError(f"{name}.next_row_target_slots 必须是非空数组。")
            step_next_row_target_slots = tuple(
                Rect.from_value(value, f"{name}.next_row_target_slots[{slot_index}]")
                for slot_index, value in enumerate(next_row_slots_raw)
            )
        required_raw = step_raw.get("required_categories", [])
        if not isinstance(required_raw, list):
            raise ConfigError(f"{name}.required_categories 必须是数组。")
        required_categories = tuple(str(value).strip() for value in required_raw)
        known_categories = {candidate.category for candidate in candidates}
        for category in required_categories:
            if category not in known_categories:
                raise ConfigError(
                    f"{name}.required_categories 中的 {category!r} 没有对应的候选项。"
                )

        if action == "match_and_advance" and not candidates:
            raise ConfigError(f"{name} 使用 match_and_advance 时必须有候选。")
        fire_control: Optional[FireControlDef] = None
        if action == "hold_to_target":
            hold_raw = _ensure_mapping(
                step_raw.get("hold_control"), f"{name}.hold_control"
            )
            bar = Rect.from_value(hold_raw.get("bar"), f"{name}.hold_control.bar")
            target_line_threshold = _as_int(hold_raw, "target_line_threshold", 60)
            fill_threshold = _as_int(hold_raw, "fill_threshold", 90)
            release_lead_pixels = _as_int(hold_raw, "release_lead_pixels", 12)
            max_hold_seconds = _as_float(hold_raw, "max_hold_seconds", 5.0)
            if target_line_threshold <= 0:
                raise ConfigError(
                    f"{name}.hold_control.target_line_threshold 必须大于 0。"
                )
            if fill_threshold <= 0:
                raise ConfigError(f"{name}.hold_control.fill_threshold 必须大于 0。")
            if release_lead_pixels < 0:
                raise ConfigError(
                    f"{name}.hold_control.release_lead_pixels 不能为负数。"
                )
            if max_hold_seconds <= 0:
                raise ConfigError(f"{name}.hold_control.max_hold_seconds 必须大于 0。")
            fire_control = FireControlDef(
                bar=bar,
                target_line_threshold=target_line_threshold,
                fill_threshold=fill_threshold,
                release_lead_pixels=release_lead_pixels,
                max_hold_seconds=max_hold_seconds,
            )
        timing_control: Optional[TimingControlDef] = None
        if action == "timed_press":
            timing_raw = _ensure_mapping(
                step_raw.get("timing_control"), f"{name}.timing_control"
            )
            arrow_template_value = timing_raw.get("arrow_template")
            if not isinstance(arrow_template_value, str) or not arrow_template_value.strip():
                raise ConfigError(f"{name}.timing_control.arrow_template 不能为空。")
            arrow_template_path = (root / arrow_template_value).resolve()
            if not arrow_template_path.is_file():
                raise ConfigError(
                    f"{name}.timing_control.arrow_template 不存在：{arrow_template_path}"
                )
            arrow_roi = Rect.from_value(
                timing_raw.get("arrow_roi"), f"{name}.timing_control.arrow_roi"
            )
            bar = Rect.from_value(timing_raw.get("bar"), f"{name}.timing_control.bar")
            arrow_match_threshold = _as_float(timing_raw, "arrow_match_threshold", 0.85)
            arrow_mask_value_min = _as_int(timing_raw, "arrow_mask_value_min", 165)
            arrow_mask_saturation_max = _as_int(
                timing_raw, "arrow_mask_saturation_max", 90
            )
            target_brightness_threshold = _as_int(
                timing_raw, "target_brightness_threshold", 175
            )
            arrow_hit_margin_pixels = _as_int(
                timing_raw, "arrow_hit_margin_pixels", 4
            )
            min_press_interval_seconds = _as_float(
                timing_raw, "min_press_interval_seconds", 0.12
            )
            target_change_pixels = _as_int(timing_raw, "target_change_pixels", 15)
            max_step_seconds = _as_float(timing_raw, "max_step_seconds", 60.0)
            signature_miss_frames = _as_int(
                timing_raw, "signature_miss_frames", 2
            )
            if not (0 < arrow_match_threshold <= 1):
                raise ConfigError(
                    f"{name}.timing_control.arrow_match_threshold 必须在 0–1 之间。"
                )
            for field_name, field_value in (
                ("arrow_mask_value_min", arrow_mask_value_min),
                ("arrow_mask_saturation_max", arrow_mask_saturation_max),
                ("target_brightness_threshold", target_brightness_threshold),
            ):
                if not (0 <= field_value <= 255):
                    raise ConfigError(
                        f"{name}.timing_control.{field_name} 必须在 0–255 之间。"
                    )
            if arrow_hit_margin_pixels < 0:
                raise ConfigError(
                    f"{name}.timing_control.arrow_hit_margin_pixels 不能为负数。"
                )
            if min_press_interval_seconds < 0:
                raise ConfigError(
                    f"{name}.timing_control.min_press_interval_seconds 不能为负数。"
                )
            if target_change_pixels < 0:
                raise ConfigError(
                    f"{name}.timing_control.target_change_pixels 不能为负数。"
                )
            if max_step_seconds <= 0:
                raise ConfigError(
                    f"{name}.timing_control.max_step_seconds 必须大于 0。"
                )
            if signature_miss_frames < 1:
                raise ConfigError(
                    f"{name}.timing_control.signature_miss_frames 必须至少为 1。"
                )
            timing_control = TimingControlDef(
                arrow_template_path=arrow_template_path,
                arrow_roi=arrow_roi,
                arrow_match_threshold=arrow_match_threshold,
                arrow_mask_value_min=arrow_mask_value_min,
                arrow_mask_saturation_max=arrow_mask_saturation_max,
                bar=bar,
                target_brightness_threshold=target_brightness_threshold,
                arrow_hit_margin_pixels=arrow_hit_margin_pixels,
                min_press_interval_seconds=min_press_interval_seconds,
                target_change_pixels=target_change_pixels,
                max_step_seconds=max_step_seconds,
                signature_miss_frames=signature_miss_frames,
            )

        advance_key = str(step_raw.get("advance_key", "space")).strip()
        if not advance_key:
            raise ConfigError(f"{name}.advance_key 不能为空。")
        wait_for = str(step_raw.get("wait_for", "end")).strip()
        if not wait_for:
            raise ConfigError(f"{name}.wait_for 不能为空。")
        transition_timeout = _as_float(step_raw, "transition_timeout_seconds", 20.0)
        if transition_timeout <= 0:
            raise ConfigError(f"{name}.transition_timeout_seconds 必须大于 0。")

        steps.append(
            StepDef(
                name=name,
                title=str(step_raw.get("title", name)),
                signature=signature,
                action=action,
                candidates=tuple(candidates),
                target_slots=step_target_slots,
                next_row_target_slots=step_next_row_target_slots,
                required_categories=required_categories,
                advance_key=advance_key,
                wait_for=wait_for,
                transition_timeout_seconds=transition_timeout,
                fire_control=fire_control,
                timing_control=timing_control,
            )
        )

    step_names = {step.name for step in steps}
    for step in steps:
        if step.wait_for != "end" and step.wait_for not in step_names:
            raise ConfigError(
                f"{step.name}.wait_for={step.wait_for!r} 不是已定义步骤或 'end'。"
            )

    end_raw = _ensure_mapping(raw.get("end", {}), "end")
    end_signature: Optional[Signature] = None
    end_template = end_raw.get("template")
    if end_template:
        end_signature = _parse_signature(end_raw, "end", root)
    end = EndDef(signature=end_signature)

    base_width, base_height = baseline
    for rect in target_slots:
        if rect.x + rect.w > base_width or rect.y + rect.h > base_height:
            raise ConfigError("target_slots 中有区域超出基准画面。")
    for step in steps:
        if (
            step.signature.roi.x + step.signature.roi.w > base_width
            or step.signature.roi.y + step.signature.roi.h > base_height
        ):
            raise ConfigError(f"{step.name} 的 signature.roi 超出基准画面。")
        if step.target_slots is not None:
            for rect in step.target_slots:
                if rect.x + rect.w > base_width or rect.y + rect.h > base_height:
                    raise ConfigError(f"{step.name}.target_slots 中有区域超出基准画面。")
        if step.next_row_target_slots is not None:
            for rect in step.next_row_target_slots:
                if rect.x + rect.w > base_width or rect.y + rect.h > base_height:
                    raise ConfigError(
                        f"{step.name}.next_row_target_slots 中有区域超出基准画面。"
                    )
        if step.fire_control is not None:
            bar = step.fire_control.bar
            if bar.x + bar.w > base_width or bar.y + bar.h > base_height:
                raise ConfigError(f"{step.name}.hold_control.bar 超出基准画面。")
        if step.timing_control is not None:
            timing = step.timing_control
            for label, rect in (("arrow_roi", timing.arrow_roi), ("bar", timing.bar)):
                if rect.x + rect.w > base_width or rect.y + rect.h > base_height:
                    raise ConfigError(
                        f"{step.name}.timing_control.{label} 超出基准画面。"
                    )
        for candidate in step.candidates:
            if (
                candidate.rect.x + candidate.rect.w > base_width
                or candidate.rect.y + candidate.rect.h > base_height
            ):
                raise ConfigError(
                    f"{step.name}.{candidate.name}.rect 超出基准画面。"
                )
            if not (0 <= candidate.click[0] < base_width):
                raise ConfigError(f"{step.name}.{candidate.name}.click 的 x 越界。")
            if not (0 <= candidate.click[1] < base_height):
                raise ConfigError(f"{step.name}.{candidate.name}.click 的 y 越界。")
            marker_x = candidate.rect.x + candidate.rect.w - marker_settings.right_inset
            marker_y = candidate.rect.y + marker_settings.top_offset
            if (
                marker_x < candidate.rect.x
                or marker_y < candidate.rect.y
                or marker_x + marker_settings.width > candidate.rect.x + candidate.rect.w
                or marker_y + marker_settings.height > candidate.rect.y + candidate.rect.h
            ):
                raise ConfigError(
                    f"{step.name}.{candidate.name} 的选中标记区域超出候选卡片。"
                )
    if end.signature is not None:
        roi = end.signature.roi
        if roi.x + roi.w > base_width or roi.y + roi.h > base_height:
            raise ConfigError("end.signature.roi 超出基准画面。")
    for signature in (
        entry.title_signature,
        entry.start_button_signature,
        *entry.start_button_alternatives,
    ):
        roi = signature.roi
        if roi.x + roi.w > base_width or roi.y + roi.h > base_height:
            raise ConfigError(f"{signature.name}.roi 超出基准画面。")
    if not (0 <= entry.click[0] < base_width and 0 <= entry.click[1] < base_height):
        raise ConfigError("entry.click 超出基准画面。")

    return CoffeeConfig(
        root=root,
        baseline=baseline,
        aspect_tolerance=aspect_tolerance,
        entry=entry,
        sift=sift,
        target_slots=target_slots,
        target_min_good_matches=target_min_good,
        target_min_margin=target_min_margin,
        target_upscale=target_upscale,
        marker_settings=marker_settings,
        steps=tuple(steps),
        end=end,
    )


@lru_cache(maxsize=2)
def _cached_config(path_text: str) -> CoffeeConfig:
    return load_config(path_text)


def default_config() -> CoffeeConfig:
    """加载 third_party/spcoffee/config.json（进程内缓存；模板缺失会抛 ConfigError）。"""

    return _cached_config(str(DEFAULT_CONFIG_PATH))


# ---------------------------------------------------------------------------
# 特征匹配与分析（与上游 Analyzer 同算法）
# ---------------------------------------------------------------------------


class FeatureMatcher:
    def __init__(self, settings: SiftSettings) -> None:
        self.settings = settings
        self.sift = cv2.SIFT_create(
            nfeatures=settings.nfeatures,
            contrastThreshold=settings.contrast_threshold,
            edgeThreshold=settings.edge_threshold,
        )
        self.matcher = cv2.BFMatcher(cv2.NORM_L2)

    def descriptors(self, gray: np.ndarray, upscale: float = 1.0) -> Optional[np.ndarray]:
        if upscale != 1.0:
            gray = cv2.resize(
                gray, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC
            )
        _, descriptor = self.sift.detectAndCompute(gray, None)
        return descriptor

    def good_matches(
        self, target: Optional[np.ndarray], frame: Optional[np.ndarray]
    ) -> int:
        if target is None or frame is None or len(target) < 2 or len(frame) < 2:
            return 0
        try:
            pairs = self.matcher.knnMatch(target, frame, k=2)
        except cv2.error:
            return 0
        return sum(
            1
            for pair in pairs
            if len(pair) == 2
            and pair[0].distance < self.settings.ratio_test * pair[1].distance
        )


@dataclass(frozen=True)
class TargetMatch:
    slot_index: int
    candidate_index: int
    candidate: Candidate
    good_matches: int
    runner_up_matches: int


@dataclass(frozen=True)
class RecordedOrderRow:
    """step1 识别时记录的一整行图标（不只是当前步骤能匹配到的目标）。"""

    source_step: str
    icons: tuple[tuple[int, int, Optional[np.ndarray]], ...]


@dataclass(frozen=True)
class Observation:
    step: Optional[StepDef]
    step_scores: dict[str, int]
    end_score: int
    is_end: bool
    target_matches: tuple[TargetMatch, ...] = ()
    marker_states: tuple[bool, ...] = ()

    def missing_required_categories(self) -> tuple[str, ...]:
        if self.step is None:
            return ()
        matched = {match.candidate.category for match in self.target_matches}
        return tuple(
            category
            for category in self.step.required_categories
            if category not in matched
        )

    @property
    def clicks(self) -> tuple[tuple[int, int], ...]:
        return tuple(match.candidate.click for match in self.target_matches)


@dataclass(frozen=True)
class EntryObservation:
    """入口/营业菜单识别结果。

    button_index：命中的开始按钮签名下标（0 = start_button 日常，1+ = 备选/峰值），
    未命中为 -1。上游只有 button_ok 布尔值，这里补充下标供流程层区分当前营业模式
    （config.json 里日常/峰值使用两张不同的「开始制作」按钮模板）。
    """

    title_matches: int
    button_matches: int
    title_ok: bool
    button_ok: bool
    button_index: int = -1
    button_name: str = ""

    @property
    def is_menu(self) -> bool:
        return self.title_ok and self.button_ok


class CoffeeAnalyzer:
    def __init__(self, config: CoffeeConfig) -> None:
        self.config = config
        self.matcher = FeatureMatcher(config.sift)
        self._step_descriptors: dict[str, np.ndarray] = {}
        for step in config.steps:
            descriptor = self._load_signature(step.signature)
            self._step_descriptors[step.name] = descriptor
        self._entry_title_descriptor = self._load_signature(config.entry.title_signature)
        self._entry_button_descriptors: tuple[
            tuple[Signature, np.ndarray], ...
        ] = tuple(
            (signature, self._load_signature(signature))
            for signature in config.entry.buttons()
        )
        self._candidate_descriptors: dict[str, tuple[Optional[np.ndarray], ...]] = {}
        self._recorded_order_row: Optional[RecordedOrderRow] = None
        self._arrow_templates: dict[Path, tuple[np.ndarray, np.ndarray]] = {}
        self._step_frame_cache: dict[Rect, tuple[np.ndarray, Optional[np.ndarray]]] = {}
        self._end_descriptor: Optional[np.ndarray] = None
        if config.end.signature is not None:
            self._end_descriptor = self._load_signature(config.end.signature)
        for step in config.steps:
            if step.timing_control is not None:
                self._get_arrow_template(step.timing_control)

    def _load_signature(self, signature: Signature) -> np.ndarray:
        image = imread_gray(signature.template_path)
        descriptor = self.matcher.descriptors(image, signature.upscale)
        if descriptor is None:
            raise ConfigError(f"特征模板没有可用特征点：{signature.template_path}")
        return descriptor

    def _check_baseline(self, frame: np.ndarray) -> None:
        expected = (self.config.baseline[1], self.config.baseline[0])
        if frame is None or getattr(frame, "ndim", 0) < 2:
            raise BotError("分析画面为空。")
        if frame.shape[:2] != expected:
            raise BotError(
                f"分析画面尺寸应为 {self.config.baseline[0]}x{self.config.baseline[1]}，"
                f"实际为 {frame.shape[1]}x{frame.shape[0]}。"
            )

    def analyze(
        self,
        frame: np.ndarray,
        *,
        skip_actions_for_step: Optional[str] = None,
    ) -> Observation:
        self._check_baseline(frame)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # 先判断步骤；步骤画面不会同时是结算画面，只有没有步骤时才做结束特征识别，
        # 避免在每次循环里重复付出这部分匹配成本。
        step, step_scores = self._detect_step(gray)
        end_score = 0
        is_end = False
        if (
            step is None
            and self._end_descriptor is not None
            and self.config.end.signature is not None
        ):
            end_gray = self.config.end.signature.roi.crop(gray)
            end_frame_descriptor = self.matcher.descriptors(end_gray)
            end_score = self.matcher.good_matches(
                self._end_descriptor, end_frame_descriptor
            )
            is_end = end_score >= self.config.end.signature.min_good_matches

        target_matches: tuple[TargetMatch, ...] = ()
        marker_states: tuple[bool, ...] = ()
        if (
            step is not None
            and step.action == "match_and_advance"
            and not is_end
            and step.name != skip_actions_for_step
        ):
            candidate_descriptors = self._get_candidate_descriptors(gray, step)
            marker_states = self._marker_states(gray, step)
            recorded_row = self._recorded_order_row
            if recorded_row is not None and recorded_row.source_step != step.name:
                target_matches = self._match_recorded_targets(step, candidate_descriptors)
            else:
                target_matches = self._match_targets(gray, step, candidate_descriptors)
            if target_matches:
                self._remember_candidate_descriptors(step, candidate_descriptors)

        return Observation(
            step=step,
            step_scores=step_scores,
            end_score=end_score,
            is_end=is_end,
            target_matches=target_matches,
            marker_states=marker_states,
        )

    def detect_entry(self, frame: np.ndarray) -> EntryObservation:
        self._check_baseline(frame)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        def score(signature: Signature, descriptor: np.ndarray) -> int:
            frame_descriptor = self.matcher.descriptors(signature.roi.crop(gray))
            return self.matcher.good_matches(descriptor, frame_descriptor)

        title_score = score(self.config.entry.title_signature, self._entry_title_descriptor)
        button_results = tuple(
            (signature, score(signature, descriptor))
            for signature, descriptor in self._entry_button_descriptors
        )
        button_scores = tuple(button_score for _, button_score in button_results)
        button_score = max(button_scores, default=0)
        passed = [
            (index, signature, button_score)
            for index, (signature, button_score) in enumerate(button_results)
            if button_score >= signature.min_good_matches
        ]
        best_index = -1
        best_name = ""
        if passed:
            best_index, best_signature, _ = max(passed, key=lambda item: item[2])
            best_name = best_signature.name
        return EntryObservation(
            title_matches=title_score,
            button_matches=button_score,
            title_ok=title_score >= self.config.entry.title_signature.min_good_matches,
            button_ok=bool(passed),
            button_index=best_index,
            button_name=best_name,
        )

    def _detect_step(self, gray: np.ndarray) -> tuple[Optional[StepDef], dict[str, int]]:
        frame_descriptors: dict[Rect, Optional[np.ndarray]] = {}
        scores: dict[str, int] = {}
        selected: Optional[StepDef] = None
        selected_score = 0
        for step in self.config.steps:
            roi = step.signature.roi
            if roi not in frame_descriptors:
                frame_descriptors[roi] = self._step_frame_descriptor(gray, roi)
            score = self.matcher.good_matches(
                self._step_descriptors[step.name], frame_descriptors[roi]
            )
            scores[step.name] = score
            if score >= step.signature.min_good_matches and score > selected_score:
                selected = step
                selected_score = score
        return selected, scores

    def _step_frame_descriptor(
        self, gray: np.ndarray, roi: Rect
    ) -> Optional[np.ndarray]:
        crop = roi.crop(gray)
        cached = self._step_frame_cache.get(roi)
        if cached is not None and np.array_equal(cached[0], crop):
            return cached[1]
        descriptor = self.matcher.descriptors(crop)
        self._step_frame_cache[roi] = (crop.copy(), descriptor)
        return descriptor

    def _get_candidate_descriptors(
        self, gray: np.ndarray, step: StepDef
    ) -> tuple[Optional[np.ndarray], ...]:
        cached = self._candidate_descriptors.get(step.name)
        if cached is not None:
            return cached
        return tuple(
            self.matcher.descriptors(
                candidate.rect.crop(gray), upscale=self.config.target_upscale
            )
            for candidate in step.candidates
        )

    def _remember_candidate_descriptors(
        self, step: StepDef, candidate_descriptors: tuple[Optional[np.ndarray], ...]
    ) -> None:
        if all(descriptor is not None for descriptor in candidate_descriptors):
            # 只有至少匹配成功一次后才缓存，避免把过渡动画里尚未完整渲染的候选卡片
            # 当成稳定特征。
            self._candidate_descriptors[step.name] = candidate_descriptors

    def marker_rect(self, candidate: Candidate) -> Rect:
        settings = self.config.marker_settings
        return Rect(
            candidate.rect.x + candidate.rect.w - settings.right_inset,
            candidate.rect.y + settings.top_offset,
            settings.width,
            settings.height,
        )

    def _marker_states(self, gray: np.ndarray, step: StepDef) -> tuple[bool, ...]:
        """选中标记：读取右侧候选的圆点或方框是否点亮。"""

        states: list[bool] = []
        for candidate in step.candidates:
            crop = self.marker_rect(candidate).crop(gray)
            states.append(self.marker_lit(crop))
        return tuple(states)

    def marker_lit(self, gray_crop: np.ndarray) -> bool:
        if gray_crop.size == 0:
            return False
        p90 = float(np.percentile(gray_crop, 90))
        return p90 >= self.config.marker_settings.min_p90

    def detect_fire_target_y(
        self, frame: np.ndarray, control: FireControlDef
    ) -> Optional[int]:
        """精确火候线：在空的火候条中找出最亮的一段横线（step3 布粉）。"""

        bar = control.bar
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        rows = gray[bar.y : bar.y + bar.h, bar.x : bar.x + bar.w].mean(axis=1)
        above = rows >= control.target_line_threshold
        best_peak = -1.0
        best_y: Optional[int] = None
        index = 0
        while index < len(above):
            if not above[index]:
                index += 1
                continue
            end = index
            while end < len(above) and above[end]:
                end += 1
            peak_index = index + int(np.argmax(rows[index:end]))
            peak = float(rows[peak_index])
            if peak > best_peak:
                best_peak = peak
                best_y = bar.y + peak_index
            index = end
        return best_y

    def detect_fire_fill_top(
        self, bar_frame: np.ndarray, control: FireControlDef
    ) -> Optional[int]:
        """火候条：从底部向上找连续填充区域的最高行（返回基准画面 y）。"""

        gray = cv2.cvtColor(bar_frame, cv2.COLOR_BGR2GRAY)
        rows = gray.mean(axis=1)
        if rows.size == 0 or rows[-1] < control.fill_threshold:
            return None
        index = rows.size - 1
        while index >= 0 and rows[index] >= control.fill_threshold:
            index -= 1
        return control.bar.y + index + 1

    def _get_arrow_template(
        self, control: TimingControlDef
    ) -> tuple[np.ndarray, np.ndarray]:
        cached = self._arrow_templates.get(control.arrow_template_path)
        if cached is not None:
            return cached
        template_bgr = imread_color(control.arrow_template_path)
        if (
            template_bgr.shape[1] > control.arrow_roi.w
            or template_bgr.shape[0] > control.arrow_roi.h
        ):
            raise ConfigError(
                f"Step4 的箭头模板大于 arrow_roi：{control.arrow_template_path}"
            )
        hsv = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2HSV)
        mask = (
            (hsv[:, :, 2] > control.arrow_mask_value_min)
            & (hsv[:, :, 1] < control.arrow_mask_saturation_max)
        ).astype(np.uint8) * 255
        if not mask.any():
            raise ConfigError(
                f"Step4 的箭头模板没有符合亮度/饱和度阈值的像素：{control.arrow_template_path}"
            )
        template_gray = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2GRAY)
        result = (template_gray, mask)
        self._arrow_templates[control.arrow_template_path] = result
        return result

    def step_signature_score(self, step: StepDef, crop_bgr: np.ndarray) -> int:
        """step4 的步骤特征：用底部右侧牛奶打发图标判断当前步骤。"""

        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        frame_descriptor = self.matcher.descriptors(gray)
        return self.matcher.good_matches(
            self._step_descriptors[step.name], frame_descriptor
        )

    def detect_step4_arrow_y(
        self, arrow_frame: np.ndarray, control: TimingControlDef
    ) -> Optional[int]:
        """箭头：在打发条左侧自动上下移动的白色标记（返回基准画面 y）。"""

        template_gray, mask = self._get_arrow_template(control)
        gray = cv2.cvtColor(arrow_frame, cv2.COLOR_BGR2GRAY)
        try:
            result = cv2.matchTemplate(gray, template_gray, cv2.TM_CCORR_NORMED, mask=mask)
        except cv2.error:
            return None
        if not np.isfinite(result).all():
            # OpenCV 的带 mask TM_CCORR_NORMED 在零能量窗口会产出 NaN，minMaxLoc 会给出
            # 伪位置；先把非有限值压到 -1，避免黑帧/纯色帧被误判成命中。
            result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, score, _, location = cv2.minMaxLoc(result)
        if not np.isfinite(score) or score < control.arrow_match_threshold:
            return None
        return control.arrow_roi.y + location[1] + template_gray.shape[0] // 2

    def detect_step4_color_block(
        self, bar_frame: np.ndarray, control: TimingControlDef
    ) -> Optional[tuple[int, int]]:
        """色块：打发条内部随机位置的亮色目标区域（返回基准画面 y 起止）。"""

        gray = cv2.cvtColor(bar_frame, cv2.COLOR_BGR2GRAY)
        rows = gray.mean(axis=1)
        rows_above = rows >= control.target_brightness_threshold
        groups: list[tuple[int, int]] = []
        start: Optional[int] = None
        for index, above in enumerate(rows_above):
            if above and start is None:
                start = index
            elif not above and start is not None:
                if index - start >= 10:
                    groups.append((start, index - 1))
                start = None
        if start is not None and len(rows_above) - start >= 10:
            groups.append((start, len(rows_above) - 1))
        if not groups:
            return None
        group_start, group_end = max(groups, key=lambda group: group[1] - group[0])
        return control.bar.y + group_start, control.bar.y + group_end

    def _match_targets(
        self,
        gray: np.ndarray,
        step: StepDef,
        candidate_descriptors: tuple[Optional[np.ndarray], ...],
        target_slots_override: Optional[tuple[Rect, ...]] = None,
    ) -> tuple[TargetMatch, ...]:
        if target_slots_override is not None:
            target_slots = target_slots_override
        else:
            target_slots = (
                step.target_slots
                if step.target_slots is not None
                else self.config.target_slots
            )
        if not target_slots:
            return ()

        target_descriptors = tuple(
            (
                slot_index,
                self.matcher.descriptors(
                    slot.crop(gray), upscale=self.config.target_upscale
                ),
            )
            for slot_index, slot in enumerate(target_slots)
        )
        return self._match_target_descriptors(
            step, candidate_descriptors, target_descriptors
        )

    def _match_target_descriptors(
        self,
        step: StepDef,
        candidate_descriptors: tuple[Optional[np.ndarray], ...],
        target_descriptors: Sequence[tuple[int, Optional[np.ndarray]]],
    ) -> tuple[TargetMatch, ...]:
        best_by_candidate: dict[int, TargetMatch] = {}
        for slot_index, target_descriptor in target_descriptors:
            if target_descriptor is None or len(target_descriptor) < 2:
                continue
            scored: list[tuple[int, int]] = []
            for candidate_index, candidate_descriptor in enumerate(candidate_descriptors):
                score = self.matcher.good_matches(target_descriptor, candidate_descriptor)
                scored.append((score, candidate_index))
            if not scored:
                continue
            scored.sort(reverse=True)
            best_score, best_index = scored[0]
            runner_up = scored[1][0] if len(scored) > 1 else 0
            if best_score < self.config.target_min_good_matches:
                continue
            if best_score - runner_up < self.config.target_min_margin:
                continue
            candidate = step.candidates[best_index]
            existing = best_by_candidate.get(best_index)
            if existing is not None and existing.good_matches >= best_score:
                continue
            best_by_candidate[best_index] = TargetMatch(
                slot_index=slot_index,
                candidate_index=best_index,
                candidate=candidate,
                good_matches=best_score,
                runner_up_matches=runner_up,
            )

        matches = sorted(
            best_by_candidate.values(),
            key=lambda match: (match.slot_index, match.candidate_index),
        )
        return tuple(matches)

    def record_order_row(
        self,
        frame: np.ndarray,
        source_step: str,
        target_slots: Sequence[Rect],
    ) -> int:
        """记录当前订单行全部图标槽位的特征，供后续步骤直接取目标。"""

        self._check_baseline(frame)
        if not target_slots:
            self._recorded_order_row = None
            return 0
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        icons = tuple(
            (
                slot_index,
                slot.x,
                self.matcher.descriptors(
                    slot.crop(gray), upscale=self.config.target_upscale
                ),
            )
            for slot_index, slot in enumerate(target_slots)
        )
        self._recorded_order_row = RecordedOrderRow(source_step, icons)
        return sum(1 for _, _, descriptor in icons if descriptor is not None)

    def clear_recorded_order_row(self) -> None:
        self._recorded_order_row = None

    def _match_recorded_targets(
        self,
        step: StepDef,
        candidate_descriptors: tuple[Optional[np.ndarray], ...],
    ) -> tuple[TargetMatch, ...]:
        recorded = self._recorded_order_row
        if recorded is None:
            return ()
        target_slots = (
            step.target_slots
            if step.target_slots is not None
            else self.config.target_slots
        )
        if not target_slots:
            return ()
        # 记录时保存整行图标；取用时只按当前步骤的目标槽位列取，避免把咖啡豆等
        # 非当前步骤图标误当成 step2 目标。
        descriptors_by_x = {x: descriptor for _, x, descriptor in recorded.icons}
        target_descriptors = tuple(
            (slot_index, descriptors_by_x.get(slot.x))
            for slot_index, slot in enumerate(target_slots)
        )
        return self._match_target_descriptors(
            step, candidate_descriptors, target_descriptors
        )

    def match_next_row_targets(
        self, frame: np.ndarray, step: StepDef
    ) -> tuple[TargetMatch, ...]:
        """行移除过渡中，按下一行目标槽位提前匹配排队订单。"""

        if step.next_row_target_slots is None:
            return ()
        self._check_baseline(frame)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        candidate_descriptors = self._get_candidate_descriptors(gray, step)
        matches = self._match_targets(
            gray,
            step,
            candidate_descriptors,
            target_slots_override=step.next_row_target_slots,
        )
        if matches:
            self._remember_candidate_descriptors(step, candidate_descriptors)
        return matches


# 上游类名别名：便于对照 MIT 上游代码/接口阅读。
Analyzer = CoffeeAnalyzer
AppConfig = CoffeeConfig
