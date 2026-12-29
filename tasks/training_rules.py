"""实战锻炼（历练）领奖的纯逻辑：进度/倒计时、领奖弹窗选项与精力、选中态像素、回执核验。

实机取证（2026-12-20 使用者 4 张 1919x1079 截图，脱敏夹具在 ok_templates/）：
- training_claim_world.png：通关回到主世界，远处沙漏上方是「历练」书页徽记 + 距离「6m」；
- training_claim_prompt.png：走近到 3m，画面中央出现「F 领取奖励」交互提示；
- training_claim_dialog.png：「领取奖励」弹窗——可消耗精力领取对应奖励，请确认是否领取；
  x1「消耗 x30 获取奖励」（蓝底选中，默认）/ x2「消耗 x60 获取2倍奖励」；
  底部「放弃奖励」/「领取奖励」；右上角精力 120/240；
- training_claim_success.png：「历练成功」结算页——「获得」奖励、「消耗：30」、
  「退出历练」/「再来一次」。

本模块只做解析/判定，不抓帧不点击；点击与动作账本由 tasks/training_claim.py 负责。
"""

import re

import numpy as np

# 选项行选中态：实机弹窗截图里，选中行（x1/30）在选项文字所在条带
# （x 30%~72%，文字中心上下 4.5% 屏高）的「蓝底」像素占比 0.925，未选中行 0.003；
# 因此阈值 0.30 且必须领先第二名 0.20 才认，判不出返回 -1 交上层重试/失败取证。
OPTION_BLUE_DIFF = 15
OPTION_BLUE_MIN = 40
OPTION_SAMPLE_X = (0.30, 0.72)
OPTION_SAMPLE_HALF_HEIGHT = 0.045
OPTION_SELECTED_THRESHOLD = 0.30
OPTION_SELECTED_MARGIN = 0.20

_PROGRESS = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")
_FRACTION_ONLY = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*$")
_COUNTDOWN = re.compile(r"^\s*(\d{1,2})\s*[:：]\s*(\d{2})(?:[.:：]\s*(\d{1,2}))?\s*$")
_STAMINA = re.compile(r"^\s*(\d{1,4})\s*/\s*(\d{1,4})\s*$")
_COST = re.compile(r"消耗[^\d]{0,4}(\d{1,3})")
_OPTION = re.compile(r"消耗\s*[xX×*]?\s*(\d{1,3})\s*获取(?:\s*(\d)\s*倍)?\s*奖励")
_DIGIT_NOISE = str.maketrans({"O": "0", "o": "0"})


def _texts(values):
    return [str(value or "") for value in (values or [])]


def _valid_progress(kills, total):
    if total <= 0 or total > 99 or kills < 0 or kills > total:
        return None
    return {"kills": int(kills), "total": int(total)}


def parse_progress(texts):
    """解析副本内「击败所有敌人：N/10」→ {'kills': N, 'total': 10}；读不清返回 None。"""
    texts = _texts(texts)
    label_present = any(("击败" in text or "所有敌人" in text) for text in texts)
    for text in texts:
        if not ("击败" in text or "所有敌人" in text):
            continue
        match = _PROGRESS.search(text)
        if match:
            result = _valid_progress(int(match.group(1)), int(match.group(2)))
            if result:
                return result
    if label_present:
        for text in texts:
            match = _FRACTION_ONLY.match(text)
            if match:
                result = _valid_progress(int(match.group(1)), int(match.group(2)))
                if result:
                    return result
    return None


def parse_countdown(texts):
    """解析副本顶部倒计时（实机 OCR 形如 02:27.35）→ 剩余秒数；读不清返回 None。"""
    for text in _texts(texts):
        match = _COUNTDOWN.match(text)
        if not match:
            continue
        minutes, seconds = int(match.group(1)), int(match.group(2))
        if minutes > 59 or seconds > 59:
            continue
        return minutes * 60 + seconds
    return None


def parse_stamina(texts):
    """解析「当前/上限」精力（如 120/240）→ (120, 240)；读不清或同帧矛盾返回 None。"""
    values = []
    for text in _texts(texts):
        match = _STAMINA.match(text.translate(_DIGIT_NOISE))
        if not match:
            continue
        current, maximum = int(match.group(1)), int(match.group(2))
        if maximum <= 0 or current > maximum:
            continue
        values.append((current, maximum))
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def parse_cost(texts):
    """解析「消耗：30」（容忍空格/中文冒号/OCR 噪点如「消耗：.30」）→ 30；读不清/矛盾返回 None。"""
    values = []
    for text in _texts(texts):
        if "消耗" not in text:
            continue
        match = _COST.search(text)
        if match:
            values.append(int(match.group(1)))
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def parse_option(text):
    """解析领奖弹窗选项文案：x1 消耗 x30 → (1, 30)；x2 消耗 x60 获取2倍 → (2, 60)。"""
    match = _OPTION.search(str(text or ""))
    if not match:
        return None
    cost = int(match.group(1))
    multiplier = int(match.group(2)) if match.group(2) else 1
    if cost <= 0 or multiplier <= 0:
        return None
    return multiplier, cost


def option_highlight_scores(frame, option_boxes):
    """按选项文字框所在条带统计「蓝底高亮」像素占比；没帧/空列表返回全 0。"""
    boxes = list(option_boxes or [])
    if frame is None or getattr(frame, "ndim", 0) < 3 or not boxes:
        return [0.0 for _ in boxes]
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return [0.0 for _ in boxes]
    x0 = max(0, int(round(OPTION_SAMPLE_X[0] * width)))
    x1 = min(width, int(round(OPTION_SAMPLE_X[1] * width)))
    scores = []
    for box in boxes:
        cy = box.y + box.height / 2.0
        y0 = max(0, int(round(cy - OPTION_SAMPLE_HALF_HEIGHT * height)))
        y1 = min(height, int(round(cy + OPTION_SAMPLE_HALF_HEIGHT * height)))
        if x1 <= x0 or y1 <= y0:
            scores.append(0.0)
            continue
        patch = frame[y0:y1, x0:x1, :3].astype(np.int16)
        blue = patch[:, :, 0]
        red = patch[:, :, 2]
        highlight = (blue - red > OPTION_BLUE_DIFF) & (blue > OPTION_BLUE_MIN)
        scores.append(float(highlight.mean()))
    return scores


def selected_option(scores, threshold=OPTION_SELECTED_THRESHOLD, margin=OPTION_SELECTED_MARGIN):
    """由蓝底占比判定被选中的选项下标（0 起）；不确定返回 -1（上层不得猜）。"""
    values = list(scores or [])
    if not values:
        return -1
    ranked = sorted(range(len(values)), key=lambda i: values[i], reverse=True)
    top = ranked[0]
    top_score = values[top]
    second_score = values[ranked[1]] if len(ranked) > 1 else 0.0
    if top_score >= threshold and (top_score - second_score) >= margin:
        return top
    return -1


def is_training_success_page(texts, success_text="历练成功", exit_text="退出历练"):
    """是否「历练成功」结算页（标题 + 「退出历练」按钮都在；文案可由配置覆盖）。"""
    texts = _texts(texts)
    return (any(success_text in text for text in texts)
            and any(exit_text in text for text in texts))


def count_double_badges(texts):
    """统计结算页「获得」区的「双倍」角标数（2026-12-29 实机 x2 结算页 3~4 个；x1 结算无）。"""
    return sum(1 for text in _texts(texts) if "双倍" in text)


def verify_claim_receipt(success, result_cost, expected_cost, stamina_before,
                         double_badges=0, base_cost=None):
    """核验领奖回执：结算页出现 + 消耗数值等于所选选项 + 领奖前精力足够。返回 (ok, reason)。

    2026-12-29 实机 x2（消耗 x60）：结算页「消耗」仍显示基础档 30（游戏文案），但「获得」区
    出现「双倍」角标（11:19 结算页 3 个、12:15 实机结算页 4 个；x1 结算无此角标）、场景精力
    实扣 60（11:19 轮 240→约 210/185 含自然恢复；12:15 轮弹窗 189/240 → 下一轮场景 129/240）。
    仅当所选档位 = 基础档×2、结算页读到基础档消耗且出现「双倍」角标时，按 x2 回执采信；
    其余不一致一律失败（不重复领取）。
    """
    if not success:
        return False, "未识别到「历练成功」结算页"
    if result_cost is None:
        return False, "「历练成功」页未读到「消耗」数值"
    if not stamina_before or len(stamina_before) != 2:
        return False, "领奖弹窗未读到精力读数"
    current, maximum = stamina_before
    if expected_cost is None:
        return False, "未确定所选选项的消耗数值"
    if current < expected_cost:
        return False, f"领奖前精力不足（{current}/{maximum} < {expected_cost}）"
    if result_cost != expected_cost:
        doubled_ok = (
            base_cost is not None
            and int(expected_cost) == int(base_cost) * 2
            and int(result_cost) == int(base_cost)
            and int(double_badges or 0) > 0)
        if not doubled_ok:
            return False, f"结算页「消耗：{result_cost}」与所选选项消耗 {expected_cost} 不一致"
    return True, ""


# ---------------- 历练增强（难度/周本）纯解析 ----------------
# 以下页面文案与格式来自参考实现（Els00Qan/ok-sp daily_vision.py 的 detail_title / bill /
# weekly_no_reward / weekly_returned_to_detail），在本工程尚未实机取证（PLANNED）；
# 上层一律把文案/坐标做成配置项，解析失败返回 None 交上层失败取证，不猜。

_TIER_LABELS = ("一阶", "二阶", "三阶", "四阶", "五阶", "六阶")
_TIER_INDEX = {label: index + 1 for index, label in enumerate(_TIER_LABELS)}
_TITLE_TIER = re.compile(
    r"^\s*(?P<name>.+?)\s*[·•.・\-—_:：]?\s*(?P<tier>" + "|".join(_TIER_LABELS) + r")\s*$")
_TIER_ONLY = re.compile(r"^\s*(?P<tier>" + "|".join(_TIER_LABELS) + r")\s*$")
_WEEKLY_QUOTA = re.compile(
    r"(?:本周|本日)?[^0-9]{0,12}次数[^0-9]{0,6}(?P<remaining>\d{1,2})\s*/\s*(?P<maximum>\d{1,2})")
_WEEKLY_FRACTION = re.compile(r"^\s*(?P<remaining>\d{1,2})\s*/\s*(?P<maximum>\d{1,2})\s*$")


def parse_tier_label(text):
    """解析单个阶数文案（一阶~六阶）→ 1-6；读不清返回 None。"""
    match = _TIER_ONLY.match(str(text or "").replace(" ", ""))
    return _TIER_INDEX.get(match.group("tier")) if match else None


def parse_difficulty_title(texts):
    """从历练详情页标题读 (副本名, 阶数 1-6)；支持「名·三阶」单框或「名」「三阶」分框。

    参考 Els00Qan daily_vision.py detail_title：OCR 可能把阶数细笔画吞掉，这里不做推断，
    读不清返回 None，由上层失败取证，不按请求难度反推当前难度。
    """
    values = [str(text or "").replace(" ", "") for text in _texts(texts)]
    for text in values:
        match = _TITLE_TIER.match(text)
        if match:
            name = match.group("name").strip("·•.・-—_:：")
            if name:
                return name, _TIER_INDEX[match.group("tier")]
    tier = None
    for text in values:
        match = _TIER_ONLY.match(text)
        if match:
            tier = _TIER_INDEX[match.group("tier")]
            break
    if tier is None:
        return None
    for text in values:
        if _TIER_ONLY.match(text):
            continue
        candidate = text.strip("·•.・-—_:：")
        if candidate and not any(char.isdigit() for char in candidate):
            return candidate, tier
    return None


def parse_weekly_quota(texts):
    """解析重案回顾「本周可收取奖励次数:N/M」→ (剩余, 上限)；读不清或同帧矛盾返回 None。"""
    values = []
    texts = _texts(texts)
    for text in texts:
        normalized = text.replace("：", ":").replace("／", "/")
        match = _WEEKLY_QUOTA.search(normalized)
        if match:
            remaining, maximum = int(match.group("remaining")), int(match.group("maximum"))
            if maximum > 0 and 0 <= remaining <= maximum:
                values.append((remaining, maximum))
    if not values:
        # 文案与分数被 OCR 拆成两个框：必须有「次数」标签框 + 一个纯分数框。
        if any("次数" in text for text in texts):
            for text in texts:
                match = _WEEKLY_FRACTION.match(text.replace("／", "/"))
                if match:
                    remaining, maximum = int(match.group("remaining")), int(match.group("maximum"))
                    if maximum > 0 and 0 <= remaining <= maximum:
                        values.append((remaining, maximum))
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def weekly_no_reward_prompt(texts, hint_text="次数已满"):
    """是否周本「可获得奖励次数已满」确认弹窗（只认提示文案，不点按钮）。"""
    hint = str(hint_text or "次数已满")
    return any(hint in str(text or "") for text in _texts(texts))


def parse_training_option(text):
    """解析领奖弹窗选项文案；兼容周本单档 x1 与普通两档。返回 (倍率, 消耗) 或 None。"""
    return parse_option(text)
