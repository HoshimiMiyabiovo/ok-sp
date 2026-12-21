"""皇家骑术竞技赛判定规则（纯逻辑隔离：规则/控制器可离线测，不直接发输入）。

行为参考（只读，未复制代码/素材）：
- Xicheng-Z/ok-sp 的 README / TEST-RESULT.txt（AGPL 公开版仅文档可作行为参考）：
  赛道仅支持「白日大道教堂北区」；单场两圈，冲线后释放按键；结算页已核实
  「重新挑战」按钮；领取消耗 25 行程（实测 235→210）、奖励入账（25000）。
  docs/activities.md 在参考副本中缺失，具体文案/界面未取证。
- Els00Qan/ok-sp 旧版已移除「皇家骑术竞技赛」，无可用实现细节。
- 本工程红线：不猜坐标/文案，文案全部走配置；未配置时拒绝发键或停止，
  任务默认关闭，所有流程标注 offline/planned 未实机验证。

按键口径（任务需求）：W 前进、A/D 转向、绿条满时按住 Shift 加速；
低余量/停滞/标记消失松开 Shift；倒计时/结算/终点释放全部按键。
"""

import re
from dataclasses import dataclass
from typing import Iterable, Optional

import cv2
import numpy as np

SUPPORTED_TRACKS = ("白日大道教堂北区",)
DEFAULT_LAPS = 2
MAX_LAPS = 10
CLAIM_COST = 25
MIN_CLAIM_COUNT = 0
MAX_CLAIM_COUNT = 10
DEFAULT_CLAIM_COUNT = 0
# 结算页「重新挑战」：Xicheng-Z 实录核实过的唯一按钮文案。
DEFAULT_RESTART_TEXT = "重新挑战"
# 绿条/加速默认阈值（离线规则默认值，未实机校准）
DEFAULT_BOOST_FULL_THRESHOLD = 0.90
DEFAULT_BOOST_RELEASE_THRESHOLD = 0.30
DEFAULT_STALL_SECONDS = 1.5
DEFAULT_STEER_DEADZONE = 0.08
# 绿条区域配置非法/为空时不做绿条读数（不猜区域、不按 Shift）。
GREEN_H_MIN = 35
GREEN_H_MAX = 90
GREEN_S_MIN = 70
GREEN_V_MIN = 70


def normalize_text(text) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def normalize_texts(texts: Iterable) -> list:
    result = []
    for text in texts or ():
        value = normalize_text(text)
        if value:
            result.append(value)
    return result


def validate_track(track) -> Optional[str]:
    """返回错误描述；None 表示赛道受支持。"""

    value = normalize_text(track)
    if not value:
        return "Race Track 未配置（仅支持 %s）" % SUPPORTED_TRACKS[0]
    if value not in SUPPORTED_TRACKS:
        return "Race Track=%s 不受支持（仅支持 %s）" % (track, SUPPORTED_TRACKS[0])
    return None


def validate_laps(laps) -> Optional[int]:
    try:
        value = int(laps)
    except (TypeError, ValueError):
        return None
    if not 1 <= value <= MAX_LAPS:
        return None
    return value


def validate_claim_count(count) -> Optional[int]:
    try:
        value = int(count)
    except (TypeError, ValueError):
        return None
    if not MIN_CLAIM_COUNT <= value <= MAX_CLAIM_COUNT:
        return None
    return value


def parse_countdown(texts) -> Optional[int]:
    """倒计时数字：只认单独成框的 1-5，避免把 HUD 其它数字当倒计时。"""

    found = []
    for text in normalize_texts(texts):
        if re.fullmatch(r"[1-5]", text):
            found.append(int(text))
    if not found:
        return None
    if len(set(found)) != 1:
        return None
    return found[0]


def classify_phase(texts, *, start_text="", countdown_text="", finish_text="",
                   result_text="") -> str:
    """按配置文案识别阶段：result / finish / start / countdown / unknown。

    文案留空即禁用该阶段识别；不会凭猜测的默认文案判定。
    """

    norm = normalize_texts(texts)

    def present(label):
        token = normalize_text(label)
        return bool(token) and any(token in text for text in norm)

    if present(result_text):
        return "result"
    if present(finish_text):
        return "finish"
    if present(start_text):
        return "start"
    if present(countdown_text) or parse_countdown(texts) is not None:
        return "countdown"
    return "unknown"


def parse_region(raw):
    """解析归一化绿条区域「x1,y1,x2,y2」(0..1)；非法返回 None。"""

    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        parts = [p for p in re.split(r"[,，\s]+", str(raw).strip()) if p]
    if len(parts) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(part) for part in parts)
    except (TypeError, ValueError):
        return None
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        return None
    return (x1, y1, x2, y2)


def green_bar_fill_ratio(frame, region) -> Optional[float]:
    """在配置区域内按绿色像素列的覆盖比例估计绿条余量（0..1）。

    区域未配置/非法或帧无效返回 None（上层不得据此按 Shift）；
    未检测到绿色返回 0.0。该读数与阈值均未实机校准，需实机调参。
    """

    area = parse_region(region)
    if area is None or frame is None:
        return None
    shape = getattr(frame, "shape", None)
    if not shape or len(shape) < 2:
        return None
    height, width = int(shape[0]), int(shape[1])
    if height <= 0 or width <= 0:
        return None
    x1, y1, x2, y2 = area
    left = max(0, min(width, int(round(x1 * width))))
    right = max(0, min(width, int(round(x2 * width))))
    top = max(0, min(height, int(round(y1 * height))))
    bottom = max(0, min(height, int(round(y2 * height))))
    if right <= left or bottom <= top:
        return None
    crop = frame[top:bottom, left:right]
    if getattr(crop, "ndim", 0) != 3 or crop.shape[2] < 3:
        return None
    hsv = cv2.cvtColor(np.ascontiguousarray(crop[:, :, :3]), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (GREEN_H_MIN, GREEN_S_MIN, GREEN_V_MIN),
                       (GREEN_H_MAX, 255, 255))
    columns = np.count_nonzero(mask, axis=0) > 0
    if not columns.any():
        return 0.0
    return float(np.count_nonzero(columns)) / float(columns.size)


def decide_steer(offset, deadzone=DEFAULT_STEER_DEADZONE) -> Optional[str]:
    """视觉/标记偏移（-1..1，左负右正）→ left/right/center；None 保持未知。"""

    if offset is None:
        return None
    try:
        value = float(offset)
    except (TypeError, ValueError):
        return None
    if value != value:  # NaN
        return None
    try:
        zone = max(0.0, float(deadzone))
    except (TypeError, ValueError):
        zone = DEFAULT_STEER_DEADZONE
    if value < -zone:
        return "left"
    if value > zone:
        return "right"
    return "center"


def parse_labeled_text(texts, label) -> Optional[str]:
    """取同一个 OCR 框里「标签」之后的内容（用于成绩等非纯数字读数）。"""

    token = normalize_text(label)
    if not token:
        return None
    for text in normalize_texts(texts):
        if token not in text:
            continue
        rest = text.split(token, 1)[1].lstrip(":：|｜=")
        if rest:
            return rest
    return None


def parse_labeled_number(texts, label) -> Optional[int]:
    """取同一 OCR 框里「标签」后的首个整数（允许千分位逗号）；读不清返回 None。"""

    token = normalize_text(label)
    if not token:
        return None
    for text in normalize_texts(texts):
        if token not in text:
            continue
        rest = text.split(token, 1)[1]
        match = re.search(r"[+-]?\d[\d,]*", rest)
        if not match:
            continue
        digits = match.group(0).replace(",", "")
        try:
            return int(digits)
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class RaceResultView:
    """结算页一帧的结构化读数（未读出的字段为 None）。"""

    score: Optional[str] = None
    cost: Optional[int] = None
    reward: Optional[int] = None
    travel: Optional[int] = None
    currency: Optional[int] = None
    claim_visible: bool = False


@dataclass(frozen=True)
class RaceClaimCheck:
    ok: bool
    reason: str = ""


def parse_result_view(texts, *, score_label="", cost_label="", reward_label="",
                      travel_label="", currency_label="", claim_text="") -> RaceResultView:
    """从结算页 OCR 文本解析成绩/预览（只按配置标签取值，不猜文案）。"""

    score = parse_labeled_text(texts, score_label)
    cost = parse_labeled_number(texts, cost_label)
    reward = parse_labeled_number(texts, reward_label)
    travel = parse_labeled_number(texts, travel_label)
    currency = parse_labeled_number(texts, currency_label)
    claim_token = normalize_text(claim_text)
    claim_visible = bool(claim_token) and any(
        claim_token in text for text in normalize_texts(texts))
    return RaceResultView(
        score=score, cost=cost, reward=reward, travel=travel,
        currency=currency, claim_visible=claim_visible)


def check_claim(view: Optional[RaceResultView], expected_cost=CLAIM_COST) -> RaceClaimCheck:
    """点「领取」前核对：成绩可读 + 消耗预览==25 + 奖励预览可读 + 行程足够 + 余额可读。"""

    if view is None:
        return RaceClaimCheck(False, "没有结算页读数")
    if not view.claim_visible:
        return RaceClaimCheck(False, "未识别到领取按钮文案")
    if not view.score:
        return RaceClaimCheck(False, "成绩读不清")
    if view.cost is None:
        return RaceClaimCheck(False, "消耗预览读不清")
    if int(view.cost) != int(expected_cost):
        return RaceClaimCheck(
            False, "消耗预览 %s 与预期 %d 不符" % (view.cost, int(expected_cost)))
    if view.reward is None or int(view.reward) <= 0:
        return RaceClaimCheck(False, "奖励预览读不清或非正数")
    if view.travel is None:
        return RaceClaimCheck(False, "行程余额读不清")
    if int(view.travel) < int(expected_cost):
        return RaceClaimCheck(
            False, "行程余额 %s 不足 %d" % (view.travel, int(expected_cost)))
    if view.currency is None:
        return RaceClaimCheck(False, "货币余额读不清，无法核验领取回执")
    return RaceClaimCheck(True, "")


def verified_claim(before: Optional[RaceResultView], after: Optional[RaceResultView],
                   expected_cost=CLAIM_COST) -> bool:
    """领取回执：行程恰好扣 25、货币恰好增加领取前预览的奖励值。"""

    if before is None or after is None:
        return False
    if None in (before.travel, before.currency, before.reward,
                after.travel, after.currency):
        return False
    if int(before.reward) <= 0:
        return False
    return (int(after.travel) == int(before.travel) - int(expected_cost)
            and int(after.currency) == int(before.currency) + int(before.reward))


# ---------------- 按键状态与竞速控制器 ----------------

class HeldKeys:
    """维护已按下的键集合，按差分产生 press/release，避免重复按/漏松开。"""

    def __init__(self):
        self.held = set()

    def update(self, desired):
        wanted = set(desired)
        press = sorted(wanted - self.held)
        release = sorted(self.held - wanted)
        self.held = wanted
        return press, release

    def release_all(self):
        release = sorted(self.held)
        self.held = set()
        return release


@dataclass(frozen=True)
class RaceVision:
    """可注入的视觉读数（默认无提供者时为 None/unknown，不猜转向标记）。"""

    steer: Optional[str] = None          # left / right / center / None
    marker_present: Optional[bool] = None
    progress: Optional[float] = None     # 单调进度（圈数/距离/百分比均可）
    finish_crossed: bool = False


@dataclass(frozen=True)
class RaceObservation:
    phase: str = "unknown"
    green_ratio: Optional[float] = None
    marker_present: Optional[bool] = None
    steer: Optional[str] = None
    progress: Optional[float] = None
    finish_crossed: bool = False


@dataclass(frozen=True)
class RaceCommand:
    phase: str = "unknown"
    hold_w: bool = False
    steer: Optional[str] = None
    boost: bool = False
    lap: int = 0
    done: bool = False
    reason: str = ""

    def desired_keys(self) -> set:
        keys = set()
        if self.hold_w:
            keys.add("w")
        if self.steer == "left":
            keys.add("a")
        elif self.steer == "right":
            keys.add("d")
        if self.boost:
            keys.add("shift")
        return keys


class RaceController:
    """一场比赛的状态机（默认两圈；离线可测）。

    - 倒计时/开始/终点/结算不按任何键；
    - 比赛中始终按住 W，按注入的 steer 按 A/D；
    - 绿条 >= full 且标记显式存在（True）且未停滞时按 Shift；绿条 <= release、
      标记消失/未知（非 True）或停滞时松开 Shift（滞回；无视觉提供者时不加速）；
    - 识别到终点（finish 阶段首次进入或 finish_crossed 边沿）计一圈；
      达到圈数后 done=True 并释放全部按键；结算页 result 直接 done。
    """

    def __init__(self, laps=DEFAULT_LAPS, boost_full=DEFAULT_BOOST_FULL_THRESHOLD,
                 boost_release=DEFAULT_BOOST_RELEASE_THRESHOLD,
                 stall_seconds=DEFAULT_STALL_SECONDS):
        parsed = validate_laps(laps)
        if parsed is None:
            raise ValueError("圈数非法: %s" % laps)
        self.laps = parsed
        self.boost_full = float(boost_full)
        self.boost_release = float(boost_release)
        self.stall_seconds = max(0.1, float(stall_seconds))
        self.lap = 0
        self.done = False
        self.boost_active = False
        self.stalled = False
        self.seen_countdown = False
        self.racing_started = False
        self.last_phase = ""
        self._last_progress = None
        self._last_progress_at = None

    def _release(self, phase, reason=""):
        self.boost_active = False
        return RaceCommand(phase=phase, hold_w=False, steer=None, boost=False,
                           lap=self.lap, done=self.done, reason=reason)

    def observe(self, now, observation: RaceObservation) -> RaceCommand:
        phase = str(getattr(observation, "phase", "unknown") or "unknown")
        if phase == "result":
            self.last_phase = phase
            self.done = True
            return self._release(phase, "到达结算页")
        if phase == "start":
            self.last_phase = phase
            return self._release(phase, "起步页等待开始")
        if phase == "countdown":
            self.seen_countdown = True
            self.last_phase = phase
            return self._release(phase, "倒计时等待")
        if phase == "finish":
            entered = self.last_phase != "finish"
            if getattr(observation, "finish_crossed", False) or entered:
                self.lap += 1
            self.last_phase = phase
            if self.lap >= self.laps:
                self.done = True
                return self._release(phase, "完成 %d 圈" % self.laps)
            # 圈间冲线：本帧释放，下一帧继续比赛
            self.stalled = False
            return self._release(phase, "通过终点，继续下一圈")
        if phase != "racing":
            self.last_phase = phase
            return self._release(phase, "等待比赛开始/加载")
        self.racing_started = True
        self.last_phase = phase
        if getattr(observation, "finish_crossed", False):
            self.lap += 1
            if self.lap >= self.laps:
                self.done = True
                return self._release("racing", "冲线完成 %d 圈" % self.laps)
            return self._release("racing", "冲线通过，继续下一圈")
        # 停滞判定：进度可读时，超过 stall_seconds 没有增长视为停滞
        progress = getattr(observation, "progress", None)
        if progress is not None:
            try:
                value = float(progress)
            except (TypeError, ValueError):
                value = None
            if value is not None:
                if (self._last_progress is None
                        or value > self._last_progress + 1e-9):
                    self._last_progress = value
                    self._last_progress_at = now
                    self.stalled = False
                elif self._last_progress_at is not None:
                    if now - self._last_progress_at >= self.stall_seconds:
                        self.stalled = True
        # 加速滞回：满绿条开，低余量/标记消失/停滞关
        green = getattr(observation, "green_ratio", None)
        marker = getattr(observation, "marker_present", None)
        reason = ""
        if self.boost_active:
            if green is None:
                self.boost_active = False
                reason = "绿条读数丢失"
            elif float(green) <= self.boost_release:
                self.boost_active = False
                reason = "绿条余量低"
            elif marker is not True:
                self.boost_active = False
                reason = "标记消失/未知"
            elif self.stalled:
                self.boost_active = False
                reason = "进度停滞"
        else:
            # 标记必须显式存在（True）才允许加速；默认无视觉提供者时 marker=None 不猜
            if (green is not None and float(green) >= self.boost_full
                    and marker is True and not self.stalled):
                self.boost_active = True
                reason = "绿条满加速"
        steer = observation.steer
        if steer not in ("left", "right"):
            steer = None
        return RaceCommand(phase="racing", hold_w=True, steer=steer,
                           boost=self.boost_active, lap=self.lap,
                           done=False, reason=reason)
