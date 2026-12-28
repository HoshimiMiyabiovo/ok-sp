"""阶段计划奖励领取的判定规则（纯逻辑 + 红点像素判定；不抓帧、不点击、离线可测）。

未实机验证（offline/planned）：本仓库没有阶段计划页的实机截图/模板；流程口径参考
Els00Qan/ok-sp daily.py、daily_vision.py 与 ok-spa docs/daily：
- 进入阶段计划页后等待卡片条滑动结束，每次只检查最左侧第一个带红点的可领奖励；
- 点击前必须连续两帧观察到同一可领位置（ActionJournal 由任务层在点击前写）；
- 点击后只认「已获得」浮层，或该位置领取按钮在页面上连续两帧消失；
- 回执未确认时不重复点击；红点仍在但按钮识别不到时停下（任务层失败取证）。

坐标/文案全部由任务层配置传入；本模块不含坐标常量、不抓帧、不发输入。
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class StageCandidate:
    """一帧里识别到的一个可点击领取候选（坐标/尺寸为帧像素，has_dot 为红点判定）。"""

    x: float
    y: float
    width: float
    height: float
    has_dot: bool = False
    text: str = ""


@dataclass(frozen=True)
class StageObservation:
    """一帧阶段计划页的结构化观察；frame_valid=False 表示无有效画面。"""

    on_page: bool = False
    candidates: tuple = ()
    reward_overlay: bool = False
    frame_valid: bool = True


def candidate_center(candidate):
    """候选框中心 (x, y) 像素坐标。"""

    return (float(candidate.x) + float(candidate.width) / 2.0,
            float(candidate.y) + float(candidate.height) / 2.0)


def _within(first_center, second_center, tolerance):
    return (abs(first_center[0] - second_center[0]) <= tolerance
            and abs(first_center[1] - second_center[1]) <= tolerance)


def has_any_dot(observation):
    """该帧是否有任意带红点的候选（None 安全）。"""

    if observation is None:
        return False
    return any(bool(candidate.has_dot) for candidate in observation.candidates or ())


def select_leftmost(candidates, tolerance_px=24.0):
    """选出最左侧带红点的可领候选；返回 (candidate, 原因)。

    没有可领候选返回 (None, "")；最左 x 相同但 y 不同（两个不同位置都声称最左可领）
    返回 (None, 原因) —— 证据冲突不猜；同一位置的重复 OCR 框忽略。
    """

    dotted = []
    for candidate in candidates or ():
        if not candidate.has_dot:
            continue
        if float(candidate.width) <= 0 or float(candidate.height) <= 0:
            continue
        dotted.append(candidate)
    if not dotted:
        return None, ""
    dotted.sort(key=lambda item: (candidate_center(item)[0], candidate_center(item)[1]))
    first = dotted[0]
    first_center = candidate_center(first)
    for other in dotted[1:]:
        center = candidate_center(other)
        if (abs(center[0] - first_center[0]) <= tolerance_px
                and abs(center[1] - first_center[1]) > tolerance_px):
            return None, "最左可领位置出现多个不同候选"
    return first, ""


def _valid_claim_frame(observation):
    return bool(observation is not None and observation.frame_valid and observation.on_page
                and not observation.reward_overlay)


def stable_leftmost(prev, curr, tolerance_px=24.0):
    """点前两帧确认：两帧都在阶段计划页且同一最左带红点候选位置一致才返回该候选。"""

    if not (_valid_claim_frame(prev) and _valid_claim_frame(curr)):
        return None
    first, first_reason = select_leftmost(prev.candidates, tolerance_px)
    second, second_reason = select_leftmost(curr.candidates, tolerance_px)
    if first is None or second is None or first_reason or second_reason:
        return None
    if not _within(candidate_center(first), candidate_center(second), tolerance_px):
        return None
    return second


def no_claimable_stable(prev, curr, tolerance_px=24.0):
    """连续两帧都在阶段计划页且没有任何带红点候选 → 确认已处理完（逐张直到无红点）。"""

    if not (_valid_claim_frame(prev) and _valid_claim_frame(curr)):
        return False
    first, first_reason = select_leftmost(prev.candidates, tolerance_px)
    second, second_reason = select_leftmost(curr.candidates, tolerance_px)
    if first_reason or second_reason:
        return False
    return (first is None and second is None
            and not has_any_dot(prev) and not has_any_dot(curr))


def button_present(observation, candidate, tolerance_px=24.0):
    """observation 里是否仍有位于 candidate 同一位置的领取按钮（不看红点）。"""

    if observation is None or candidate is None:
        return False
    target = candidate_center(candidate)
    for item in observation.candidates or ():
        if _within(candidate_center(item), target, tolerance_px):
            return True
    return False


def claim_receipt(before, frames, tolerance_px=24.0, needed_gone_frames=2):
    """点击后的回执判定：返回 (status, detail)，status 为 reward/button_gone/None。

    frames 为点击后的连续观察（按时间顺序）：
    - 任一帧合法且识别到「已获得」浮层 → reward；
    - 页面仍在阶段计划页（无浮层、无无效帧中断）时，点击位置的领取按钮连续
      needed_gone_frames 帧消失 → button_gone；
    - 页面离开 / 帧无效 / 按钮重新出现都会重置连续消失计数。
    """

    if before is None:
        return None, ""
    need = max(1, int(needed_gone_frames))
    gone_streak = 0
    for observation in frames or ():
        if observation is None or not observation.frame_valid:
            gone_streak = 0
            continue
        if observation.reward_overlay:
            return "reward", "识别到「已获得」奖励浮层"
        if not observation.on_page:
            gone_streak = 0
            continue
        if button_present(observation, before, tolerance_px):
            gone_streak = 0
            continue
        gone_streak += 1
        if gone_streak >= need:
            return "button_gone", "领取按钮连续 %d 帧消失" % gone_streak
    return None, ""


def has_red_dot(frame, center, half_width, half_height, min_red_pixels=8,
                min_red=183, max_green=112, max_blue=98):
    """frame 在 center 周围 ±half_width/±half_height 方框内是否有足够红点像素。

    阈值取自参考实现 red()：BGR 中 r>183、g<112、b<98，至少 8 个像素；
    用于判断领取按钮上方/右上方的红点。帧/尺寸无效返回 False（不猜）。
    """

    if frame is None or getattr(frame, "ndim", 0) < 3:
        return False
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return False
    cx, cy = int(round(float(center[0]))), int(round(float(center[1])))
    half_w = max(1, int(round(float(half_width))))
    half_h = max(1, int(round(float(half_height))))
    x1, x2 = max(0, cx - half_w), min(width, cx + half_w)
    y1, y2 = max(0, cy - half_h), min(height, cy + half_h)
    if x2 <= x1 or y2 <= y1:
        return False
    patch = frame[y1:y2, x1:x2, :3].astype(np.int16)
    blue, green, red = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
    count = int(((red > min_red) & (green < max_green) & (blue < max_blue)).sum())
    return count >= max(1, int(min_red_pixels))
