"""剧情推进/跳过与剧情梗概页的纯逻辑判定（不抓帧、不点击，离线可测）。

职责划分：
- 本模块接收「OCR 文本框 + 归一化区域 + 开关」，输出结构化视图与动作建议；不持有任何
  实机点击坐标，点击框一律来自 OCR/模板命中框的坐标。
- 点击/按键/全局冷却/确认观察计时/鼠标指针唤醒由 tasks/quest_flow.py 负责。

行为口径来自 ok-spa 任务文档（自动推进剧情）与参考实现 Els00Qan/ok-sp、vision.py、quest.py
的 UI 文案/流程（只作行为参考，未拷贝代码）：
- 默认推进对话：右下角有推进提示就点击；只有字幕没有推进提示时发空格；字幕旁有选项则
  保留手动选择（不点推进提示、不发空格）；
- 默认不跳过剧情；开启「跳过剧情」后才点跳过按钮，并识别「跳过剧情」确认框里的确认按钮；
  确认框/剧情梗概页带奖励、支付、消耗等风险文案时绝不确认；
- 点击首次跳过按钮后进入确认观察阶段（flow 至少观察 4 秒）：期间只接受确认框确认按钮或
  「剧情梗概」页的「跳过剧情」，不再点首次跳过按钮、不发空格；
- 识别「剧情梗概」页（标题 + 继续观看 + 跳过剧情）：开启跳过点右侧「跳过剧情」，否则自动
  推进时点左侧「继续观看」；布局/文案不全或带风险文案时不点。

证据状态（重要）：本仓库没有剧情对话/确认框/剧情梗概的实机截图夹具，以下区域默认值与
颜色形状启发式阈值只在离线合成帧上验证过（offline），未实机取证；实机校准后必须通过
配置覆盖区域/模板，不要凭猜测放宽风险文案或确认按钮唯一性。
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np

# ---- 默认文案（来自 ok-spa 文档与参考实现 vision.py 的 UI 文案；可按实机 OCR 配置覆盖） ----
DEFAULT_RISK_KEYWORDS = ("奖励", "支付", "消耗", "购买", "充值", "解锁", "兑换", "花费", "扣除", "扣费")
DEFAULT_SKIP_TEXTS = ("跳过", "跳过剧情", "跳过动画", "跳过对话", "跳过Esc", "Esc跳过")
DEFAULT_CONFIRM_TEXTS = ("确认", "确定", "确认跳过")
DEFAULT_ADVANCE_TEXTS = ("点击继续", "点击屏幕继续", "点击空白处继续", "下一句", "点击推进", "继续对话")
CONTROL_TEXTS = ("自动", "自动播放", "对话记录", "历史对话", "回顾", "对话回顾", "对话历史", "自动对话")
SUMMARY_TITLE_TEXT = "剧情梗概"
SUMMARY_WATCH_TEXT = "继续观看"
SUMMARY_SKIP_TEXT = "跳过剧情"
CONFIRM_PROMPT_KEYWORD = "跳过"
CONFIRM_CONTEXT_WORDS = ("剧情", "对话", "动画", "演出")

# 确认观察阶段最短秒数（ok-spa 文档：至少 4 秒，避免短暂确认弹窗被轮询错过）
MIN_CONFIRM_OBSERVE_SEC = 4.0
DEFAULT_OBSERVE_SEC = 4.0

# ---- 默认归一化检测区域（相对帧宽高 0..1，离线假定值，未实机取证） ----
DEFAULT_ADVANCE_REGION = (0.78, 0.80, 0.99, 0.99)   # 右下角推进提示
DEFAULT_SUBTITLE_REGION = (0.10, 0.78, 0.90, 0.98)  # 底部字幕
DEFAULT_OPTION_REGION = (0.58, 0.32, 0.99, 0.74)    # 字幕旁/右侧选项区
DEFAULT_TOP_REGION = (0.00, 0.00, 1.00, 0.20)       # 顶部跳过/自动等控件
DEFAULT_DIALOG_REGION = (0.16, 0.18, 0.84, 0.88)    # 中央确认弹窗
DEFAULT_SUMMARY_REGION = (0.08, 0.10, 0.96, 0.98)   # 剧情梗概页

# ---- 右下角推进提示颜色/形状启发式（离线合成帧验证；模板缺失时兜底） ----
ADVANCE_SHAPE_MIN_AREA_RATIO = 0.00008
ADVANCE_SHAPE_MAX_AREA_RATIO = 0.004
ADVANCE_SHAPE_MIN_SIDE_RATIO = 0.006
ADVANCE_SHAPE_MAX_SIDE_RATIO = 0.09
ADVANCE_SHAPE_MIN_FILL = 0.12
ADVANCE_SHAPE_MIN_ASPECT = 0.25
ADVANCE_SHAPE_MAX_ASPECT = 4.0

# 动作种类（flow 按 kind 决定点击/空格/计时）
ACTION_IDLE = "idle"
ACTION_ADVANCE_CLICK = "advance_click"
ACTION_ADVANCE_SPACE = "advance_space"
ACTION_WAIT_OPTIONS = "wait_options"
ACTION_SKIP = "skip"
ACTION_SUMMARY_SKIP = "summary_skip"
ACTION_SUMMARY_WATCH = "summary_watch"
ACTION_CONFIRM_SKIP = "confirm_skip"
ACTION_WAIT_CONFIRM = "wait_confirm"
ACTION_CONFIRM_BLOCKED_RISK = "confirm_blocked_risk"
ACTION_SUMMARY_BLOCKED_RISK = "summary_blocked_risk"
ACTION_WAIT = "wait"

INPUT_ACTION_KINDS = frozenset({
    ACTION_ADVANCE_CLICK, ACTION_ADVANCE_SPACE, ACTION_SKIP,
    ACTION_SUMMARY_SKIP, ACTION_SUMMARY_WATCH, ACTION_CONFIRM_SKIP,
})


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
class ConfirmDialog:
    """「跳过剧情」确认弹窗读数：提示框、唯一确认按钮、风险文案框。"""

    prompt_box: object = None
    confirm_box: object = None
    risk_boxes: tuple = ()
    reason: str = ""

    @property
    def accepted(self):
        """提示框命中且确认按钮唯一、无任何风险文案时才允许确认。"""

        return self.confirm_box is not None and not self.risk_boxes


@dataclass(frozen=True)
class SummaryView:
    """「剧情梗概」页识别结果（标题/继续观看/跳过剧情）。"""

    title_box: object = None
    watch_box: object = None
    skip_box: object = None
    risk_boxes: tuple = ()
    layout_ok: bool = False
    reason: str = ""
    title_found: bool = False

    @property
    def present(self):
        return bool(self.title_found or self.title_box is not None)

    @property
    def complete(self):
        return (self.title_box is not None and self.watch_box is not None
                and self.skip_box is not None)


@dataclass(frozen=True)
class StoryView:
    """一帧剧情画面的结构化读数（全部字段都是只读识别结果）。"""

    exploration: bool = False
    subtitle_boxes: tuple = ()
    option_boxes: tuple = ()
    advance_boxes: tuple = ()
    skip_boxes: tuple = ()
    top_control_boxes: tuple = ()
    confirm_dialog: object = None
    summary: object = None

    @property
    def has_subtitle(self):
        return bool(self.subtitle_boxes)

    @property
    def has_options(self):
        return bool(self.option_boxes)

    @property
    def story_context(self):
        """是否存在剧情 UI 信号；启发式推进提示只在有剧情语境时采信，避免菜单误点。"""

        return bool(self.subtitle_boxes or self.option_boxes or self.advance_boxes
                    or self.skip_boxes or self.top_control_boxes
                    or self.confirm_dialog is not None or self.summary is not None)


@dataclass(frozen=True)
class QuestAction:
    """规则层给出的下一步动作建议（不修改任何状态）。"""

    kind: str = ACTION_IDLE
    box: object = None
    reason: str = ""
    enters_confirm_phase: bool = False

    @property
    def is_input(self):
        return self.kind in INPUT_ACTION_KINDS


@dataclass(frozen=True)
class QuestStep:
    """flow 一次轮询的结果：建议动作 + 是否真的发送了输入。"""

    action: QuestAction = QuestAction()
    performed: bool = False


# ---------------- 文本/区域/框工具 ----------------


def compact(text):
    """去掉 OCR 字间空白；整段匹配都先归一化。"""

    return re.sub(r"\s+", "", str(text or ""))


def split_keywords(raw, default=()):
    """把逗号分隔的配置文本拆成列表；留空回退默认值（风险文案不可被清空）。"""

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
    """返回 (宽, 高)；帧无效返回 None。"""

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
    """把 ok.Box / 任意带 x,y,width,height,name 的对象转成 TextBox。"""

    if box is None:
        return None
    if isinstance(box, TextBox):
        return box
    return TextBox(
        float(getattr(box, "x", 0.0)), float(getattr(box, "y", 0.0)),
        float(getattr(box, "width", 0.0)), float(getattr(box, "height", 0.0)),
        str(getattr(box, "name", "") or ""), float(getattr(box, "confidence", 1.0) or 0.0),
    )


def box_center(box):
    item = to_text_box(box)
    return item.cx, item.cy


def clamp_confirm_observe_seconds(value):
    """确认观察秒数下限强制 4 秒（配置写小了也不缩短观察窗口）。"""

    try:
        seconds = float(value)
    except (TypeError, ValueError):
        seconds = DEFAULT_OBSERVE_SEC
    return max(MIN_CONFIRM_OBSERVE_SEC, seconds)


def contains_risk(text, risk_keywords):
    """文本是否包含任一风险文案（奖励/支付/消耗等）。"""

    body = compact(text)
    return any(compact(word) in body for word in risk_keywords if compact(word))


def boxes_in_region(boxes, region, frame_size=None):
    """筛出中心点落在归一化区域内的文本框；region 为 None 时不过滤。"""

    items = [to_text_box(box) for box in (boxes or []) if box is not None]
    if region is None or frame_size is None:
        return items
    width, height = frame_size
    x1, y1, x2, y2 = region_pixels(region, width, height)
    return [box for box in items if x1 <= box.cx <= x2 and y1 <= box.cy <= y2]


def dedupe_boxes(boxes, overlap_ratio=0.5):
    """合并同位置重复框（OCR 重复输出/模板与 OCR 重框），保留高置信度者。"""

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
    """区域内的整段精确匹配（容忍 OCR 字间空格）。"""

    wanted = {compact(item) for item in texts if compact(item)}
    scoped = boxes_in_region(boxes, region, frame_size)
    return dedupe_boxes([box for box in scoped if compact(box.name) in wanted])


def find_contains(boxes, keywords, frame_size=None, region=None):
    """区域内的包含匹配。"""

    words = [compact(item) for item in keywords if compact(item)]
    scoped = boxes_in_region(boxes, region, frame_size)
    return dedupe_boxes([box for box in scoped
                         if any(word in compact(box.name) for word in words)])


def find_risk_boxes(boxes, risk_keywords, frame_size=None, region=None):
    return find_contains(boxes, risk_keywords, frame_size=frame_size, region=region)


def find_skip_boxes(boxes, frame_size, *, region=DEFAULT_TOP_REGION, skip_texts=DEFAULT_SKIP_TEXTS):
    """顶部区域内的跳过按钮（仅精确文案，不猜图标坐标）。"""

    return find_exact(boxes, skip_texts, frame_size=frame_size, region=region)


def find_advance_boxes(boxes, frame_size, *, region=DEFAULT_ADVANCE_REGION,
                       advance_texts=DEFAULT_ADVANCE_TEXTS):
    return find_exact(boxes, advance_texts, frame_size=frame_size, region=region)


def find_top_control_boxes(boxes, frame_size, *, region=DEFAULT_TOP_REGION):
    wanted = {compact(item) for item in CONTROL_TEXTS}
    scoped = boxes_in_region(boxes, region, frame_size)
    return dedupe_boxes([box for box in scoped if compact(box.name) in wanted])


def find_subtitle_boxes(boxes, frame_size, *, region=DEFAULT_SUBTITLE_REGION, min_chars=4):
    """底部字幕：至少 min_chars 个字符，排除顶部控件同款短词。"""

    scoped = boxes_in_region(boxes, region, frame_size)
    result = []
    for box in scoped:
        text = compact(box.name)
        if len(text) < min_chars or text in CONTROL_TEXTS:
            continue
        result.append(box)
    return dedupe_boxes(result)


def find_option_boxes(boxes, frame_size, *, region=DEFAULT_OPTION_REGION, excluded_texts=()):
    """字幕旁的选项：右侧区域内 >=2 字的文本框（排除控件/按钮文案）。"""

    excluded = {compact(item) for item in excluded_texts if compact(item)} | set(CONTROL_TEXTS)
    scoped = boxes_in_region(boxes, region, frame_size)
    result = []
    for box in scoped:
        text = compact(box.name)
        if len(text) < 2 or text in excluded:
            continue
        result.append(box)
    return dedupe_boxes(result)


def find_confirm_dialog(boxes, frame_size, *, dialog_region=DEFAULT_DIALOG_REGION,
                        confirm_texts=DEFAULT_CONFIRM_TEXTS, risk_keywords=DEFAULT_RISK_KEYWORDS):
    """识别「跳过剧情」确认框；没有跳过语境提示时返回 None。"""

    scoped = boxes_in_region(boxes, dialog_region, frame_size)
    if not scoped:
        return None
    prompts = [
        box for box in scoped
        if CONFIRM_PROMPT_KEYWORD in compact(box.name)
        and any(word in compact(box.name) for word in CONFIRM_CONTEXT_WORDS)
    ]
    if not prompts:
        return None
    prompts = dedupe_boxes(prompts)
    prompt = prompts[0]
    confirms = find_exact(scoped, confirm_texts)
    risks = find_risk_boxes(scoped, risk_keywords)
    if risks:
        return ConfirmDialog(prompt_box=prompt, confirm_box=None, risk_boxes=tuple(risks),
                             reason="确认框含风险文案，未确认")
    if len(confirms) != 1:
        return ConfirmDialog(prompt_box=prompt, confirm_box=None, risk_boxes=(),
                             reason="确认按钮不唯一（%d 个），未确认" % len(confirms))
    return ConfirmDialog(prompt_box=prompt, confirm_box=confirms[0], risk_boxes=(), reason="")


def find_summary(boxes, frame_size, *, summary_region=DEFAULT_SUMMARY_REGION,
                 title_text=SUMMARY_TITLE_TEXT, watch_text=SUMMARY_WATCH_TEXT,
                 skip_text=SUMMARY_SKIP_TEXT, risk_keywords=DEFAULT_RISK_KEYWORDS):
    """识别「剧情梗概」页：标题以「剧情梗概」开头 + 左「继续观看」右「跳过剧情」。

    只有标题存在才返回 SummaryView；按钮缺失/重复或布局不符时 layout_ok=False，
    上层只记录等待、不点击。
    """

    width, height = frame_size
    scoped = boxes_in_region(boxes, summary_region, frame_size)
    if not scoped:
        return None
    title_key = compact(title_text)
    titles = dedupe_boxes([box for box in scoped if title_key and compact(box.name).startswith(title_key)])
    if not titles:
        return None
    risks = find_risk_boxes(scoped, risk_keywords)
    watches = find_exact(scoped, (watch_text,))
    skips = find_exact(scoped, (skip_text,))
    title = titles[0] if len(titles) == 1 else None
    watch = watches[0] if len(watches) == 1 else None
    skip = skips[0] if len(skips) == 1 else None
    layout_ok = False
    reason = ""
    if title is None or watch is None or skip is None:
        reason = "剧情梗概页要素不完整（标题/继续观看/跳过剧情 需各唯一）"
    else:
        row_tolerance = 0.06 * height
        title_above = title.cy < min(watch.cy, skip.cy)
        same_row = abs(watch.cy - skip.cy) <= row_tolerance
        ordered = watch.cx < skip.cx
        if title_above and same_row and ordered:
            layout_ok = True
        else:
            reason = "剧情梗概页布局不符（标题在上、继续观看在左、跳过剧情在右）"
    return SummaryView(title_box=title, watch_box=watch, skip_box=skip,
                       risk_boxes=tuple(risks), layout_ok=layout_ok, reason=reason,
                       title_found=True)


def classify_story_view(boxes, frame_size, *, skip_texts=DEFAULT_SKIP_TEXTS,
                        advance_texts=DEFAULT_ADVANCE_TEXTS, confirm_texts=DEFAULT_CONFIRM_TEXTS,
                        risk_keywords=DEFAULT_RISK_KEYWORDS,
                        advance_region=DEFAULT_ADVANCE_REGION,
                        subtitle_region=DEFAULT_SUBTITLE_REGION,
                        option_region=DEFAULT_OPTION_REGION,
                        top_region=DEFAULT_TOP_REGION,
                        dialog_region=DEFAULT_DIALOG_REGION,
                        summary_region=DEFAULT_SUMMARY_REGION,
                        advance_template=None, skip_template=None, exploration=False):
    """把一帧 OCR 框（+可选模板命中框）组装成 StoryView。"""

    if exploration:
        return StoryView(exploration=True)
    excluded = tuple(skip_texts) + tuple(advance_texts) + tuple(confirm_texts)
    summary = find_summary(boxes, frame_size, summary_region=summary_region,
                           risk_keywords=risk_keywords)
    confirm_dialog = find_confirm_dialog(boxes, frame_size, dialog_region=dialog_region,
                                         confirm_texts=confirm_texts, risk_keywords=risk_keywords)
    if (summary is not None and summary.present and confirm_dialog is not None
            and confirm_dialog.confirm_box is None):
        # 剧情梗概页的「跳过剧情」按钮本身落在弹窗识别区，不能当确认框提示（否则永远等确认）
        confirm_dialog = None
    top_controls = find_top_control_boxes(boxes, frame_size, region=top_region)
    subtitles = find_subtitle_boxes(boxes, frame_size, region=subtitle_region)
    options = find_option_boxes(boxes, frame_size, region=option_region, excluded_texts=excluded)
    advances = list(find_advance_boxes(boxes, frame_size, region=advance_region,
                                       advance_texts=advance_texts))
    if advance_template is not None:
        advances.append(to_text_box(advance_template))
    advances = dedupe_boxes(advances)
    skips = list(find_skip_boxes(boxes, frame_size, region=top_region, skip_texts=skip_texts))
    if skip_template is not None:
        skips.append(to_text_box(skip_template))
    skips = dedupe_boxes(skips)
    return StoryView(
        exploration=False,
        subtitle_boxes=tuple(subtitles),
        option_boxes=tuple(options),
        advance_boxes=tuple(advances),
        skip_boxes=tuple(skips),
        top_control_boxes=tuple(top_controls),
        confirm_dialog=confirm_dialog,
        summary=summary,
    )


def decide_quest_action(view, *, skip_story, auto_advance, confirm_pending=False,
                        confirm_clicks=0, max_confirm_clicks=3):
    """根据当前视图与开关给出动作建议；不修改状态、不考虑冷却。"""

    if view is None or view.exploration:
        return QuestAction(ACTION_IDLE, reason="角色控制/探索界面，不触发")
    if not skip_story and not auto_advance:
        return QuestAction(ACTION_IDLE, reason="自动推进与跳过剧情均已关闭")

    if confirm_pending:
        dialog = view.confirm_dialog
        if dialog is not None:
            if dialog.risk_boxes:
                return QuestAction(ACTION_CONFIRM_BLOCKED_RISK, reason=dialog.reason or "确认框含风险文案")
            if dialog.accepted:
                if confirm_clicks >= max_confirm_clicks:
                    return QuestAction(ACTION_WAIT_CONFIRM, reason="本阶段确认点击次数已达上限")
                return QuestAction(ACTION_CONFIRM_SKIP, box=dialog.confirm_box,
                                   reason="确认框无风险文案且确认按钮唯一")
            return QuestAction(ACTION_WAIT_CONFIRM, reason=dialog.reason or "等待有效确认框")
        summary = view.summary
        if skip_story and summary is not None and summary.present:
            if summary.risk_boxes:
                return QuestAction(ACTION_SUMMARY_BLOCKED_RISK, reason="剧情梗概页含风险文案")
            if summary.complete and summary.layout_ok:
                if confirm_clicks >= max_confirm_clicks:
                    return QuestAction(ACTION_WAIT_CONFIRM, reason="本阶段跳过点击次数已达上限")
                return QuestAction(ACTION_SUMMARY_SKIP, box=summary.skip_box,
                                   reason="确认观察阶段：剧情梗概页右侧跳过剧情")
        # 确认观察阶段：不点首次跳过按钮、不推进对话，只等待确认框/剧情梗概
        return QuestAction(ACTION_WAIT_CONFIRM, reason="确认观察阶段：等待确认弹窗")

    # 正常阶段：看到确认框但没有我们刚点跳过按钮的前置记录 → 绝不确认、不发输入
    if view.confirm_dialog is not None:
        return QuestAction(ACTION_WAIT_CONFIRM,
                           reason="未由本任务触发跳过却出现确认框，等待手动处理")
    summary = view.summary
    if summary is not None and summary.present:
        if summary.risk_boxes:
            return QuestAction(ACTION_SUMMARY_BLOCKED_RISK, reason="剧情梗概页含风险文案")
        if summary.complete and summary.layout_ok:
            if skip_story:
                return QuestAction(ACTION_SUMMARY_SKIP, box=summary.skip_box,
                                   reason="剧情梗概页：点右侧跳过剧情",
                                   enters_confirm_phase=True)
            if auto_advance:
                return QuestAction(ACTION_SUMMARY_WATCH, box=summary.watch_box,
                                   reason="剧情梗概页：自动推进点继续观看")
        return QuestAction(ACTION_WAIT, reason=summary.reason or "剧情梗概页要素不完整")

    # 跳过按钮优先于对话推进（跳过剧情开启时才点）
    if skip_story and view.skip_boxes:
        if len(view.skip_boxes) == 1:
            return QuestAction(ACTION_SKIP, box=view.skip_boxes[0],
                               reason="点击跳过剧情按钮，进入确认观察阶段",
                               enters_confirm_phase=True)
        return QuestAction(ACTION_WAIT, reason="跳过按钮候选不唯一（%d 个）" % len(view.skip_boxes))

    # 选项存在时保留手动选择：不点推进提示也不发空格
    if view.option_boxes:
        if auto_advance:
            return QuestAction(ACTION_WAIT_OPTIONS, reason="字幕旁有选项，保留手动选择")
        return QuestAction(ACTION_IDLE, reason="存在对话选项且自动推进关闭")

    if auto_advance:
        if view.advance_boxes:
            if len(view.advance_boxes) == 1:
                return QuestAction(ACTION_ADVANCE_CLICK, box=view.advance_boxes[0],
                                   reason="点击右下角推进提示")
            return QuestAction(ACTION_WAIT, reason="推进提示候选不唯一（%d 个）" % len(view.advance_boxes))
        if view.subtitle_boxes:
            return QuestAction(ACTION_ADVANCE_SPACE, reason="识别到剧情字幕但无推进提示，发送空格")
    return QuestAction(ACTION_IDLE, reason="未检测到剧情推进信号")


def confirm_phase_should_hold(view, *, skip_story, confirm_clicks, max_confirm_clicks):
    """确认观察阶段满 4 秒后，若仍有一个可点的确认框/剧情梗概跳过则继续守候。"""

    if view is None or view.exploration or confirm_clicks >= max_confirm_clicks:
        return False
    dialog = view.confirm_dialog
    if dialog is not None:
        return bool(dialog.accepted)
    summary = view.summary
    if skip_story and summary is not None and summary.present:
        return bool(not summary.risk_boxes and summary.complete and summary.layout_ok)
    return False


# ---------------- 颜色/形状启发式（模板缺失时兜底；离线合成帧验证） ----------------


def _bright_mask(image):
    """亮暖色（金）或高亮白掩码：剧情推进图标通常是金/白小图形。"""

    if image is None or getattr(image, "ndim", 0) < 2 or image.size == 0:
        return None
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    hsv = cv2.cvtColor(np.ascontiguousarray(image[:, :, :3]), cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    warm = (hue >= 8) & (hue <= 42) & (sat >= 70) & (val >= 170)
    bright = (sat <= 45) & (val >= 225)
    return ((warm | bright).astype("uint8")) * 255


def _blob_candidates(mask, size, *, origin=(0, 0), min_area_ratio, max_area_ratio,
                     min_side_ratio, max_side_ratio, min_fill, min_aspect, max_aspect):
    """在掩码里找尺寸/填充率/长宽比合格的连通域，返回 [(TextBox, 面积)]。"""

    width, height = size
    if mask is None or mask.size == 0:
        return []
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    mask_height, mask_width = mask.shape[:2]
    full_area = float(width * height)
    candidates = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if w <= 0 or h <= 0:
            continue
        # 贴区域/画面边缘的连通域可能是被裁切的一半图标，不采信
        if x <= 0 or y <= 0 or x + w >= mask_width or y + h >= mask_height:
            continue
        if area < min_area_ratio * full_area or area > max_area_ratio * full_area:
            continue
        if w < min_side_ratio * width or w > max_side_ratio * width:
            continue
        if h < min_side_ratio * height or h > max_side_ratio * height:
            continue
        aspect = w / float(h)
        if aspect < min_aspect or aspect > max_aspect:
            continue
        fill = area / float(w * h)
        if fill < min_fill:
            continue
        box = TextBox(float(x + origin[0]), float(y + origin[1]), float(w), float(h),
                      "blob", min(1.0, fill))
        candidates.append((box, area))
    return candidates


def find_advance_prompt_shape(frame, region=DEFAULT_ADVANCE_REGION, *,
                              min_area_ratio=ADVANCE_SHAPE_MIN_AREA_RATIO,
                              max_area_ratio=ADVANCE_SHAPE_MAX_AREA_RATIO,
                              min_side_ratio=ADVANCE_SHAPE_MIN_SIDE_RATIO,
                              max_side_ratio=ADVANCE_SHAPE_MAX_SIDE_RATIO):
    """在右下角区域找亮暖色/高亮小图形作为推进提示（模板缺失时的离线兜底）。"""

    size = frame_size(frame)
    if size is None or region is None:
        return None
    width, height = size
    x1, y1, x2, y2 = region_pixels(region, width, height)
    left, top = max(0, int(round(x1))), max(0, int(round(y1)))
    right, bottom = min(width, int(round(x2))), min(height, int(round(y2)))
    if right - left < 2 or bottom - top < 2:
        return None
    crop = frame[top:bottom, left:right]
    mask = _bright_mask(crop)
    candidates = _blob_candidates(
        mask, size, origin=(left, top), min_area_ratio=min_area_ratio,
        max_area_ratio=max_area_ratio, min_side_ratio=min_side_ratio,
        max_side_ratio=max_side_ratio, min_fill=ADVANCE_SHAPE_MIN_FILL,
        min_aspect=ADVANCE_SHAPE_MIN_ASPECT, max_aspect=ADVANCE_SHAPE_MAX_ASPECT)
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[1], item[0].cx + item[0].cy), reverse=True)
    box = candidates[0][0]
    return TextBox(box.x, box.y, box.width, box.height,
                   "quest_advance_prompt_heuristic", box.confidence)
