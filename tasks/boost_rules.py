"""补活跃纯逻辑规则（阈值/城中漫游读数/绿色消耗品筛选与核对；不抓帧不点击；offline/planned）。

未实机验证：本仓库没有补活跃相关实机截图；阈值与行为口径参考 Els00Qan/ok-sp daily.py、
daily_roam.py 与 使用说明.md：
- 只有活跃<100 且今日精力消耗<150 才补活跃；读数缺失/冲突一律跳过不猜；
- 峰值咖啡：仅当活跃<100、精力消耗<150 且「累计消耗10点空闲行程」任务未完成（进度 0..9）
  时做一局「峰值营业」5 份共 10 点空闲行程；咖啡流程由上层注入回调，缺省跳过；
- 绿色消耗品：仅当「使用任意1个消耗品」进度为 0/1 时前往背包；按物品格子底色筛绿色品质，
  选库存最多者使用 1 个（数量并列取上到下/左到右第一个），并核对库存减少 1；
- 背包详情需确认分类「消耗品」与数量 xN 与所选库存一致；弹窗「取消/确认」需无数量/购买/
  支付/兑换/出售/丢弃/分解/全部使用等风险文案才允许确认。
所有坐标/区域/文案参数由任务层配置传入；本模块只做纯计算与像素规则。
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np

ACTIVITY_TARGET = 100
ENERGY_TARGET = 150
LEISURE_TARGET = 10
ITEM_TARGET = 1
COFFEE_ROUNDS = 1
COFFEE_PORTIONS = 5
COFFEE_LEISURE_POINTS = 10

ENERGY_TASK_TITLE = "累计消耗150点精力"
LEISURE_TASK_TITLE = "累计消耗10点空闲行程"
ITEM_TASK_TITLE = "使用任意1个消耗品"

# 参考 daily_roam.tasks：1280x720 基准的读数区域 (x1,y1,x2,y2) 换算成 0..1 比例
ROAM_ACTIVITY_REGION = (204.0 / 1280.0, 511.0 / 720.0, 307.0 / 1280.0, 572.0 / 720.0)
ROAM_ROWS_REGION = (350.0 / 1280.0, 191.0 / 720.0, 628.0 / 1280.0, 577.0 / 720.0)
ROAM_BUTTONS_REGION = (964.0 / 1280.0, 193.0 / 720.0, 1090.0 / 1280.0, 577.0 / 720.0)

# 进度行相对标题行中心的 y 偏移（参考 39..55 @720）；按钮相对标题行中心的 y 偏移（14..28 @720）
ROW_PROGRESS_OFFSET = (39.0 / 720.0, 55.0 / 720.0)
ROW_BUTTON_OFFSET = (14.0 / 720.0, 28.0 / 720.0)
ROAM_BUTTON_TEXT = "前往"

# 绿色品质物品格子：参考 daily_roam.green_food 的 1280x720 网格（x0,y0,dx,dy,cols,rows）
BAG_GRID_BASE = (76, 135, 96, 110, 9, 5)
GREEN_HSV_LOW = (57, 55, 46)
GREEN_HSV_HIGH = (86, 180, 172)
GREEN_MIN_PIXELS = 285
GREEN_STRIP_MAX_MEDIAN = 76
# 参考 daily_roam.food_details：物品右侧详情（分类 / 数量）区域比例
BAG_DETAIL_TITLE_REGION = (929.0 / 1280.0, 91.0 / 720.0, 1145.0 / 1280.0, 151.0 / 720.0)
BAG_DETAIL_AMOUNT_REGION = (929.0 / 1280.0, 180.0 / 720.0, 1026.0 / 1280.0, 226.0 / 720.0)
BAG_BACK_POINT = (1182.0 / 1280.0, 41.0 / 720.0)

PROGRESS_PATTERN = re.compile(r"进度(\d{1,3})/(\d{1,3})")
STACK_PATTERN = re.compile(r"[1-9]\d{0,3}")
ITEM_AMOUNT_PATTERN = re.compile(r"^[xX×](\d+)$")
ITEM_CATEGORY_TEXT = "消耗品"
DIALOG_CANCEL_TEXT = "取消"
DIALOG_CONFIRM_TEXT = "确认"
FOOD_DIALOG_FORBIDDEN = ("数量", "购买", "支付", "兑换", "出售", "丢弃", "分解",
                         "消耗金币", "全部使用")


@dataclass(frozen=True)
class OcrItem:
    """纯逻辑用 OCR 条目（也可直接传 ok-script Box/SimpleNamespace）。"""

    text: str
    x: float
    y: float
    width: float = 0.0
    height: float = 0.0


@dataclass(frozen=True)
class RoamView:
    """城中漫游页读数：activity 活跃分，progress 进度各 0..total 或 None，item_go 为比例点。"""

    activity: object = None
    energy: object = None
    leisure: object = None
    item: object = None
    item_go: object = None
    valid: bool = True


@dataclass(frozen=True)
class GreenItem:
    """背包绿色品质物品候选：格位中心像素 (x, y) 与库存数量（None=读不清）。"""

    x: float
    y: float
    count: object = None


def normalize_ocr(text):
    return re.sub(r"\s+", "", str(text or ""))


def _item_text(item):
    raw = getattr(item, "name", None)
    if raw is None:
        raw = getattr(item, "text", "")
    return normalize_ocr(raw)


def _item_center(item):
    try:
        return (float(item.x) + float(getattr(item, "width", 0.0)) / 2.0,
                float(item.y) + float(getattr(item, "height", 0.0)) / 2.0)
    except (AttributeError, TypeError, ValueError):
        return None


def _in_region(center, region, width, height):
    if center is None:
        return False
    x1, y1, x2, y2 = region
    return x1 * width <= center[0] <= x2 * width and y1 * height <= center[1] <= y2 * height


def default_roam_targets(energy_title=ENERGY_TASK_TITLE, leisure_title=LEISURE_TASK_TITLE,
                         item_title=ITEM_TASK_TITLE):
    """任务标题 → (key, total) 映射（已去空白，供 parse_roam_view 使用）。"""

    return {
        normalize_ocr(energy_title): ("energy", ENERGY_TARGET),
        normalize_ocr(leisure_title): ("leisure", LEISURE_TARGET),
        normalize_ocr(item_title): ("item", ITEM_TARGET),
    }


def parse_activity(texts):
    """活动分 OCR 文本列表 → 0..100；多个冲突值或非数字返回 None（不猜）。"""

    values = []
    for raw in texts or ():
        text = normalize_ocr(raw)
        if not re.fullmatch(r"\d{1,3}", text):
            continue
        value = int(text)
        values.append(min(value, ACTIVITY_TARGET))
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def parse_progress(text):
    """解析「进度N/M」；N<=M 且 M>0 才有效，否则 None。"""

    match = PROGRESS_PATTERN.search(normalize_ocr(text))
    if not match:
        return None
    done, total = int(match.group(1)), int(match.group(2))
    if total <= 0 or done > total:
        return None
    return done, total


def parse_roam_view(items, width, height,
                    activity_region=ROAM_ACTIVITY_REGION,
                    rows_region=ROAM_ROWS_REGION,
                    buttons_region=ROAM_BUTTONS_REGION,
                    targets=None,
                    progress_offset=ROW_PROGRESS_OFFSET,
                    button_offset=ROW_BUTTON_OFFSET,
                    button_text=ROAM_BUTTON_TEXT):
    """把一帧 OCR 条目解析成 RoamView（按 y 配对标题与进度/按钮，不按 OCR 顺序）。"""

    if width <= 0 or height <= 0:
        return RoamView(valid=False)
    target_map = default_roam_targets() if targets is None else dict(targets)
    entries = list(items or ())
    activity_texts = [_item_text(item) for item in entries
                      if _in_region(_item_center(item), activity_region, width, height)]
    activity = parse_activity(activity_texts)
    rows = [(item, _item_center(item), _item_text(item)) for item in entries]
    rows = [(item, center, text) for item, center, text in rows
            if _in_region(center, rows_region, width, height)]
    button_rows = [(item, center, text) for item, center, text in
                   ((item, _item_center(item), _item_text(item)) for item in entries)
                   if _in_region(center, buttons_region, width, height)]
    title_rows = [(text, center, item) for item, center, text in rows if text in target_map]
    parsed_progress = []
    for item, center, text in rows:
        progress = parse_progress(text)
        if progress is not None:
            parsed_progress.append((center, progress))
    found = {}
    conflicted = set()
    item_row = None
    for text, center, _item in title_rows:
        key, total = target_map[text]
        low = progress_offset[0] * height
        high = progress_offset[1] * height
        matches = [progress for pcenter, progress in parsed_progress
                   if progress[1] == int(total)
                   and low <= pcenter[1] - center[1] <= high]
        if key == "item":
            item_row = (center, _item)
        if len(matches) != 1:
            continue
        value = matches[0][0]
        if key in found and found[key] != value:
            conflicted.add(key)
        found[key] = value
    for key in conflicted:
        found[key] = None
    item_value = found.get("item")
    item_go = None
    if item_row is not None and item_value == 0:
        title_center, _title_item = item_row
        button_center = None
        low = button_offset[0] * height
        high = button_offset[1] * height
        buttons = []
        for item, center, text in button_rows:
            if text != normalize_ocr(button_text):
                continue
            if not _in_region(center, buttons_region, width, height):
                continue
            if low <= center[1] - title_center[1] <= high:
                buttons.append(center)
        if len(buttons) == 1:
            button_center = buttons[0]
            item_go = (button_center[0] / float(width), button_center[1] / float(height))
    return RoamView(
        activity=activity,
        energy=found.get("energy"),
        leisure=found.get("leisure"),
        item=item_value,
        item_go=item_go,
        valid=True,
    )


def requires_boost(activity, energy_spent, activity_target=ACTIVITY_TARGET,
                   energy_target=ENERGY_TARGET):
    """活跃<100 且今日精力消耗<150 才补；缺失/非法/负值返回 False（跳过不猜）。"""

    if activity is None or energy_spent is None:
        return False
    try:
        activity_value = int(activity)
        energy_value = int(energy_spent)
    except (TypeError, ValueError):
        return False
    if activity_value < 0 or energy_value < 0:
        return False
    return activity_value < int(activity_target) and energy_value < int(energy_target)


def coffee_plan(activity, energy_spent, leisure_progress):
    """峰值咖啡判定：需补活跃且空闲行程任务未完成（0<=进度<10）→ 一局 5 份 10 点。"""

    if not requires_boost(activity, energy_spent):
        return None
    if leisure_progress is None:
        return None
    try:
        leisure = int(leisure_progress)
    except (TypeError, ValueError):
        return None
    if not 0 <= leisure < LEISURE_TARGET:
        return None
    return {
        "mode": "peak",
        "rounds": COFFEE_ROUNDS,
        "portions": COFFEE_PORTIONS,
        "leisure_points": COFFEE_LEISURE_POINTS,
    }


def coffee_needed(activity, energy_spent, leisure_progress):
    return coffee_plan(activity, energy_spent, leisure_progress) is not None


def item_needed(activity, energy_spent, item_progress):
    """绿色消耗品判定：需补活跃且「使用任意1个消耗品」进度恰为 0/1。"""

    if not requires_boost(activity, energy_spent):
        return False
    if item_progress is None:
        return False
    try:
        value = int(item_progress)
    except (TypeError, ValueError):
        return False
    return value == 0


def plan_boost(activity, energy_spent, leisure_progress, item_progress,
               allow_coffee=True, allow_item=True):
    """返回按顺序执行的补活跃动作（每项最多一次）：先 coffee 后 item；不满足阈值返回 []。"""

    if not requires_boost(activity, energy_spent):
        return []
    actions = []
    if allow_coffee and coffee_needed(activity, energy_spent, leisure_progress):
        actions.append("coffee")
    if allow_item and item_needed(activity, energy_spent, item_progress):
        actions.append("item")
    return actions


def bag_slot_centers(width, height, grid=BAG_GRID_BASE):
    """把参考网格换算到当前帧，返回按上到下/左到右排列的格位中心像素列表。"""

    if width <= 0 or height <= 0:
        return []
    x0, y0, dx, dy, cols, rows = grid
    sx, sy = float(width) / 1280.0, float(height) / 720.0
    centers = []
    for row in range(int(rows)):
        for col in range(int(cols)):
            centers.append(((x0 + dx * col) * sx, (y0 + dy * row) * sy))
    return centers


def green_slots(frame, grid=BAG_GRID_BASE, hsv_low=GREEN_HSV_LOW, hsv_high=GREEN_HSV_HIGH,
                min_pixels=GREEN_MIN_PIXELS, strip_max_median=GREEN_STRIP_MAX_MEDIAN):
    """按格子底色色带筛绿色品质物品，返回 [(x, y)] 像素中心（上到下、左到右）。

    色带区域参考 daily_roam.green_food：格位中心 (x,y)@1280x720 的 y+24..y+33、x-35..x+27；
    库存暗条 y+37..y+46、x-34..x-15 的 V 通道中位数 < strip_max_median。
    阈值按当前帧缩放（色带像素数按面积比例）。
    """

    if frame is None or getattr(frame, "ndim", 0) < 3:
        return []
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return []
    sx, sy = float(width) / 1280.0, float(height) / 720.0
    try:
        hsv = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)
    except cv2.error:
        return []
    x0, y0, dx, dy, cols, rows = grid
    need_pixels = max(1.0, float(min_pixels) * sx * sy)
    result = []
    for row in range(int(rows)):
        for col in range(int(cols)):
            base_x = x0 + dx * col
            base_y = y0 + dy * row
            bx1 = max(0, int(round((base_x - 35) * sx)))
            bx2 = min(width, int(round((base_x + 27) * sx)))
            by1 = max(0, int(round((base_y + 24) * sy)))
            by2 = min(height, int(round((base_y + 33) * sy)))
            tx1 = max(0, int(round((base_x - 34) * sx)))
            tx2 = min(width, int(round((base_x - 15) * sx)))
            ty1 = max(0, int(round((base_y + 37) * sy)))
            ty2 = min(height, int(round((base_y + 46) * sy)))
            if bx2 <= bx1 or by2 <= by1 or tx2 <= tx1 or ty2 <= ty1:
                continue
            band = hsv[by1:by2, bx1:bx2]
            count = int(cv2.countNonZero(cv2.inRange(band, hsv_low, hsv_high)))
            if count <= need_pixels:
                continue
            strip = hsv[ty1:ty2, tx1:tx2, 2]
            if strip.size == 0:
                continue
            if float(np.median(strip)) < float(strip_max_median):
                result.append((base_x * sx, base_y * sy))
    return result


def parse_stack_count(texts):
    """库存数量 OCR 文本 → 正整数；缺失/冲突/非法返回 None。"""

    values = []
    for raw in texts or ():
        text = normalize_ocr(raw)
        if STACK_PATTERN.fullmatch(text):
            values.append(int(text))
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def choose_green_item(items):
    """从绿色候选里选库存最多者；任一候选库存未知返回 None（可能最大，不能猜）。

    items 顺序为上到下/左到右，数量并列取先出现者。
    """

    entries = list(items or ())
    if not entries:
        return None
    best = None
    best_count = -1
    for item in entries:
        if item.count is None:
            return None
        try:
            count = int(item.count)
        except (TypeError, ValueError):
            return None
        if count <= 0:
            return None
        if count > best_count:
            best = item
            best_count = count
    return GreenItem(x=best.x, y=best.y, count=best_count)


def verified_after_use(before_items, after_items, chosen):
    """核对使用 1 个后的库存：选中格位仍在绿色候选则数量 -1；用光则格位消失且候选少 1。"""

    if chosen is None or chosen.count is None:
        return False
    try:
        before_count = int(chosen.count)
    except (TypeError, ValueError):
        return False
    if before_count < 1:
        return False
    before_entries = list(before_items or ())
    after_entries = list(after_items or ())
    match = None
    for item in after_entries:
        try:
            if (abs(float(item.x) - float(chosen.x)) <= 24.0
                    and abs(float(item.y) - float(chosen.y)) <= 24.0):
                match = item
                break
        except (AttributeError, TypeError, ValueError):
            continue
    if before_count == 1:
        return match is None and len(after_entries) == len(before_entries) - 1
    if match is None or match.count is None:
        return False
    try:
        return int(match.count) == before_count - 1
    except (TypeError, ValueError):
        return False


def stock_decremented(before_count, after_count):
    """库存是否恰好减少 1（None/非法返回 False）。"""

    if before_count is None or after_count is None:
        return False
    try:
        before, after = int(before_count), int(after_count)
    except (TypeError, ValueError):
        return False
    return before >= 1 and after == before - 1


def item_detail_valid(title_texts, amount_texts, expected_count,
                      category_text=ITEM_CATEGORY_TEXT):
    """右侧物品详情核对：分类含「消耗品」且数量文案 xN 与所选库存一致。"""

    category = normalize_ocr(category_text)
    if not category or expected_count is None:
        return False
    titles = [normalize_ocr(text) for text in title_texts or () if normalize_ocr(text)]
    if not any(category in text for text in titles):
        return False
    amounts = [normalize_ocr(text) for text in amount_texts or () if normalize_ocr(text)]
    if len(amounts) != 1:
        return False
    match = ITEM_AMOUNT_PATTERN.fullmatch(amounts[0])
    if not match:
        return False
    return int(match.group(1)) == int(expected_count)


def dialog_confirm_points(buttons, effect_texts=(), forbidden=FOOD_DIALOG_FORBIDDEN,
                          y_tolerance=12.0, cancel_text=DIALOG_CANCEL_TEXT,
                          confirm_text=DIALOG_CONFIRM_TEXT):
    """使用弹窗判定：返回 (cancel_box, confirm_box) 或 None。

    要求恰好两个按钮（取消在左、确认在右、同一行）且效果文案无风险词；
    出现 数量/购买/支付/兑换/出售/丢弃/分解/消耗金币/全部使用 一律不确认。
    """

    effect = "".join(normalize_ocr(text) for text in effect_texts or ())
    for word in forbidden or ():
        normalized = normalize_ocr(word)
        if normalized and normalized in effect:
            return None
    entries = list(buttons or ())
    cancel_text = normalize_ocr(cancel_text)
    confirm_text = normalize_ocr(confirm_text)
    cancels = [item for item in entries if _item_text(item) == cancel_text]
    confirms = [item for item in entries if _item_text(item) == confirm_text]
    if len(entries) != 2 or len(cancels) != 1 or len(confirms) != 1:
        return None
    cancel, confirm = cancels[0], confirms[0]
    try:
        if float(cancel.x) >= float(confirm.x):
            return None
        if abs(float(cancel.y) - float(confirm.y)) > float(y_tolerance):
            return None
    except (AttributeError, TypeError, ValueError):
        return None
    return cancel, confirm
