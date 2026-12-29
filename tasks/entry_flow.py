"""一键登录与小月卡流程（登录页 / 小月卡领取 / 奖励页关闭）。

定位：已以 EntryFlowMixin 接入启动链路（tasks/launcher.py 的 LauncherTask._handle_entry_flow），
同时以 EntryFlowTask（visible=False）注册在 config.py 供隔离调试与单测。

行为依据（参考，未在本工程实机复核）：
- Els00Qan/ok-sp 的 entry.py 与 使用说明.md 的「启动并进入游戏 / 小月卡」段：
  登录页连续两帧确认「已保存脱敏手机号 + 一键登录 + 登录其他账号」后只点一次「一键登录」；
  出现验证码 / 账号输入 / 扫码 / 协议 / 异常提示 → 停下不点、等待手动（绝不输入账号密码）；
  小月卡页要求同时识别到「剩余天数：N」与唯一「点击领取」或「点击空白区域关闭」且无
  购买/支付等风险文案；「点击领取」与「点击空白区域关闭」各最多点一次、最多补点一次；
  进入大世界后若此前没处理过月卡，再等一段宽限时间抓迟到弹窗。
- 识别区域（比例）由参考实现的 1280x720 OCR 坐标换算得到，见 EntryRegions；全部可注入覆盖。
  这些区域/文案来自第三方参考，**未在白银之城当前版本实机核对**，evidence 如实标
  OFFLINE_VERIFIED，任务默认关闭（启用一键登录=False / 自动领取小月卡=False），
  需要实机截图校准并按 AGENTS.md 校准顺序验证后才能放开。

公开 API：
- EntryCue / EntryAction / EntryFlowResult / EntryRegions 数据结构；
- classify_entry_rows(rows, regions=...) 纯识别（输入 (text, x_ratio, y_ratio)）；
- entry_rows_from_boxes(boxes, width, height) 把 ok-script OCR Box 转成归一化行；
- EntryFlowController 纯两帧状态机（plan / mark_clicked，可注入时钟）；
- EntryFlowMixin.run_entry_flow(...) 操作真实窗口（走宿主 click / 输入守卫 / ActionJournal）；
- EntryFlowTask(EntryFlowMixin, GameTaskBase) 独立调试壳（visible=False，已注册于 config.py）。

隐私：脱敏手机号只在 classify_entry_rows 内用于校验与计算 account_key（hash），
EntryCue 不保存也不打印原始脱敏手机号，日志只写「已保存脱敏手机号」。
"""

from dataclasses import dataclass
import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui

ENTRY_MODULE_ID = "entry_flow"
ENTRY_CONFIG_LOGIN_KEY = "启用一键登录"
ENTRY_CONFIG_MONTHLY_KEY = "自动领取小月卡"
ENTRY_CONFIRM_FRAMES = 2
ENTRY_POINT_TOLERANCE = 0.012
ENTRY_TIMEOUT_SECONDS = 120.0
ENTRY_POLL_SECONDS = 0.30
ENTRY_CLICK_SETTLE_SECONDS = 0.5
ENTRY_CLICK_BOX_SIZE = 0.008
ENTRY_MONTHLY_RETRY_DELAY = 2.0
ENTRY_MONTHLY_GIVE_UP = 8.0
ENTRY_WORLD_GRACE_SECONDS = 8.0
ENTRY_UI_TIMEOUT = 15

KIND_SAVED_LOGIN = "saved_login"
KIND_LOGIN_UNCONFIRMED = "login_unconfirmed"
KIND_AUTH = "auth"
KIND_REVIEW = "review"
KIND_MONTHLY = "monthly"
KIND_MONTHLY_CLOSE = "monthly_close"
KIND_IDLE = "idle"

RESULT_COMPLETED = "completed"
RESULT_DISABLED = "disabled"
RESULT_STOPPED = "stopped"
# 不是失败：没有登录/月卡/异常页面、也没有未核验的领取，只是还没确认到主世界（慢加载 / 主世界 HUD 未命中）。
# 2026-12-29 起交回 LauncherTask._enter_game 的 300s 主世界确认；真没进去仍由 _raise_enter_game_failed
# 截图 + 全量 OCR 报错，不再在这里把整次启动判死。
RESULT_TIMEOUT = "timeout"

MONTHLY_LABELS = {KIND_MONTHLY: "点击领取", KIND_MONTHLY_CLOSE: "点击空白区域关闭"}

# 参考实现（Els00Qan/ok-sp entry.py）的模式；OCR 文本已先去空白再匹配。
ENTRY_AUTH_RE = re.compile(
    r"[+]86|密码|验证码|扫码|二维码|登录账号|账号登录|帐号登录|手机登录|手机号|短信登录|实名|人脸验证|扫码登陆|通行证登录|切换登录方式")
ENTRY_REVIEW_RE = re.compile("隐私政策|用户协议|同意并|服务条款|年龄确认|更新失败|网络错误|切换服务器|重新下载|卸载游戏")
ENTRY_RISK_RE = re.compile(
    "购买|支付|充值|续费|订阅|扣除|消耗|兑换|解锁|重新挑战|放弃|选择奖励|营业完成|营业失败|经营评分|完成订单数量")
ENTRY_LOGIN_BLOCK_RE = re.compile("提示|确认|取消|注册|重试|同意|协议|验证|切换账号|是否|支付|购买|异常")
ENTRY_LOGIN_BUTTON_RE = re.compile(r"^一?键登[录陆]$")
ENTRY_OTHER_ACCOUNT_RE = re.compile(r"^登[录陆]其他[账帐]号$")
ENTRY_PHONE_RE = re.compile(r"^1[0-9]{2}[*]{4}[0-9]{4}$")
ENTRY_DAYS_RE = re.compile(r"^剩余天数[:：]?([0-9]{1,4})天?$")
ENTRY_CONTINUE_TEXT = "点击空白处继续"
ENTRY_BARE_LOGIN_TEXTS = frozenset({"登录", "登陆", "立即登录", "一键登录", "注册", "登录其他账号", "登录其他帐号"})


def compact_text(text):
    """去掉 OCR 文本里的所有空白（OCR 可能在字间/数字间插空格）。"""

    return "".join(str(text or "").split())


@dataclass(frozen=True)
class EntryRegions:
    """登录/小月卡识别区域（屏幕比例 x1, y1, x2, y2）。

    默认值由参考实现 entry.py 的 1280x720 中心坐标区域换算：
    - 一键登录 588..692 / 432..475，登录其他账号 560..720 / 477..513；
    - 脱敏手机号 487..595 / 311..340；
    - 剩余天数 575..737 / 174..225；月卡按钮 582..698 / 539..592。
    未在本工程实机校准；需要时在调用 classify_entry_rows 时传入自定义 EntryRegions。
    """

    login: tuple = (588 / 1280, 432 / 720, 692 / 1280, 475 / 720)
    other_account: tuple = (560 / 1280, 477 / 720, 720 / 1280, 513 / 720)
    masked_phone: tuple = (487 / 1280, 311 / 720, 595 / 1280, 340 / 720)
    monthly_days: tuple = (575 / 1280, 174 / 720, 737 / 1280, 225 / 720)
    monthly_action: tuple = (582 / 1280, 539 / 720, 698 / 1280, 592 / 720)


DEFAULT_ENTRY_REGIONS = EntryRegions()


@dataclass(frozen=True)
class EntryCue:
    """一帧的登录/小月卡识别结果。point 为点击点比例坐标；无点击点为空元组。"""

    kind: str = KIND_IDLE
    point: tuple = ()
    account_key: object = None  # 脱敏手机号的 hash，仅用于两帧一致性比较；不保存原文
    days_left: str = ""


@dataclass(frozen=True)
class EntryAction:
    """状态机对一帧输出的动作：click / wait / manual / stop / give_up。"""

    kind: str
    cue_kind: str = KIND_IDLE
    code: str = ""
    reason: str = ""
    point: tuple = ()
    stable: bool = False


@dataclass(frozen=True)
class EntryFlowResult:
    """run_entry_flow 的返回值（识别失败走 _fail_with_evidence 抛错；纯等主世界超时返回 RESULT_TIMEOUT）。"""

    status: str
    reason: str = ""
    login_clicks: int = 0
    monthly_claim_clicks: int = 0
    monthly_close_clicks: int = 0


def entry_rows_from_boxes(boxes, width, height):
    """把 ok-script OCR Box 列表换算成 (text, x_ratio, y_ratio) 中心点行。"""

    try:
        width = float(width)
        height = float(height)
    except (TypeError, ValueError):
        return []
    if width <= 0 or height <= 0:
        return []
    rows = []
    for box in boxes or ():
        text = getattr(box, "name", "")
        try:
            center_x = float(box.x) + float(box.width) / 2.0
            center_y = float(box.y) + float(box.height) / 2.0
        except (AttributeError, TypeError, ValueError):
            continue
        rows.append((str(text), center_x / width, center_y / height))
    return rows


def classify_entry_rows(rows, regions=DEFAULT_ENTRY_REGIONS):
    """纯识别：把归一化 OCR 行分类为 EntryCue。只有正向完整证据才带可点击点。"""

    normalized = []
    for item in rows or ():
        try:
            raw_text, raw_x, raw_y = item[0], item[1], item[2]
        except (TypeError, IndexError):
            continue
        text = compact_text(raw_text)
        if not text:
            continue
        try:
            x = float(raw_x)
            y = float(raw_y)
        except (TypeError, ValueError):
            continue
        normalized.append((text, x, y))
    if not normalized:
        return EntryCue(KIND_IDLE)
    all_text = "".join(text for text, _, _ in normalized)
    if ENTRY_AUTH_RE.search(all_text):
        return EntryCue(KIND_AUTH)
    if ENTRY_REVIEW_RE.search(all_text):
        return EntryCue(KIND_REVIEW)

    def one(pattern, region):
        x1, y1, x2, y2 = region
        points = [(x, y) for text, x, y in normalized
                  if x1 <= x <= x2 and y1 <= y <= y2 and pattern.fullmatch(text)]
        return points[0] if len(points) == 1 else None

    login_point = one(ENTRY_LOGIN_BUTTON_RE, regions.login)
    other_point = one(ENTRY_OTHER_ACCOUNT_RE, regions.other_account)
    if login_point is not None and other_point is not None:
        accounts = [(text, x, y) for text, x, y in normalized if ENTRY_PHONE_RE.fullmatch(text)]
        px1, py1, px2, py2 = regions.masked_phone
        in_region = [(text, x, y) for text, x, y in accounts if px1 <= x <= px2 and py1 <= y <= py2]
        safe_text = all_text.replace("适龄提示", "")
        if (len(accounts) == 1 and len(in_region) == 1
                and not ENTRY_LOGIN_BLOCK_RE.search(safe_text)):
            return EntryCue(KIND_SAVED_LOGIN, point=login_point, account_key=hash(accounts[0][0]))
        return EntryCue(KIND_LOGIN_UNCONFIRMED)
    if any(text in ENTRY_BARE_LOGIN_TEXTS for text, _, _ in normalized):
        return EntryCue(KIND_AUTH)
    if ENTRY_RISK_RE.search(all_text):
        return EntryCue(KIND_IDLE)
    if "点击领取" in all_text or "点击空白区域关闭" in all_text:
        x1, y1, x2, y2 = regions.monthly_days
        days = []
        for text, x, y in normalized:
            if not (x1 <= x <= x2 and y1 <= y <= y2):
                continue
            match = ENTRY_DAYS_RE.fullmatch(text)
            if match:
                days.append(match.group(1))
        if len(days) != 1 or ENTRY_CONTINUE_TEXT in all_text:
            return EntryCue(KIND_IDLE)
        if all_text.count("点击领取") + all_text.count("点击空白区域关闭") != 1:
            return EntryCue(KIND_IDLE)
        for kind, label in ((KIND_MONTHLY, "点击领取"), (KIND_MONTHLY_CLOSE, "点击空白区域关闭")):
            if all_text.count(label) != 1:
                continue
            point = one(re.compile(re.escape(label)), regions.monthly_action)
            if point is not None:
                return EntryCue(kind, point=point, days_left=days[0])
        return EntryCue(KIND_IDLE)
    return EntryCue(KIND_IDLE)


class _CardClickState:
    """小月卡页面的点击计数与时间记录：首次点击 + 最多一次补点。"""

    __slots__ = ("clicks", "first_click_time", "last_click_time", "retried")

    def __init__(self):
        self.clicks = 0
        self.first_click_time = None
        self.last_click_time = None
        self.retried = False

    def register_click(self, now):
        self.clicks += 1
        if self.first_click_time is None:
            self.first_click_time = now
        else:
            self.retried = True
        self.last_click_time = now


class EntryFlowController:
    """纯两帧状态机：输入逐帧 EntryCue，输出动作；不抓帧、不点击、不碰文件。

    - 任意点击都要求连续 confirm_frames（默认 2）帧同身份、同类型、同手机号 hash/剩余天数、
      点击点漂移不超过 point_tolerance；
    - 一键登录整轮只允许一次（login_clicks）；
    - 小月卡「点击领取」与「点击空白区域关闭」各允许首次点击 + 最多一次补点（间隔 >= retry_delay），
      首次点击后 give_up 秒页面仍在则 give_up；
    - 自动领取小月卡关闭时，连续两帧确认月卡页后返回 stop（不再点击）。
    """

    def __init__(self, *, auto_login=False, auto_monthly=False, confirm_frames=ENTRY_CONFIRM_FRAMES,
                 point_tolerance=ENTRY_POINT_TOLERANCE, retry_delay=ENTRY_MONTHLY_RETRY_DELAY,
                 give_up=ENTRY_MONTHLY_GIVE_UP):
        self.auto_login = bool(auto_login)
        self.auto_monthly = bool(auto_monthly)
        self.confirm_frames = max(ENTRY_CONFIRM_FRAMES, int(confirm_frames))
        self.point_tolerance = max(0.0, float(point_tolerance))
        self.retry_delay = max(0.0, float(retry_delay))
        self.give_up = max(0.0, float(give_up))
        self._previous = None
        self._stable_frames = 0
        self._cards = {KIND_MONTHLY: _CardClickState(), KIND_MONTHLY_CLOSE: _CardClickState()}
        self.login_clicks = 0
        self.monthly_claim_clicks = 0
        self.monthly_close_clicks = 0
        self.monthly_seen = False

    def cues_match(self, first, second):
        if first.kind != second.kind:
            return False
        if first.account_key != second.account_key or first.days_left != second.days_left:
            return False
        if len(first.point) != len(second.point):
            return False
        if not first.point:
            return True
        return all(abs(a - b) <= self.point_tolerance for a, b in zip(first.point, second.point))

    def plan(self, cue, now, identity=None):
        """根据当前帧返回 EntryAction；click 后由调用方执行动作再调 mark_clicked。"""

        if cue is None:
            cue = EntryCue(KIND_IDLE)
        previous = self._previous
        self._previous = (identity, cue)
        if previous is not None and previous[0] == identity and self.cues_match(previous[1], cue):
            self._stable_frames += 1
        else:
            self._stable_frames = 1
        stable = self._stable_frames >= self.confirm_frames
        if not stable:
            return EntryAction("wait", cue_kind=cue.kind, code="stabilizing",
                               reason="等待连续 %d 帧确认（当前 %d/%d）" % (
                                   self.confirm_frames, self._stable_frames, self.confirm_frames))
        kind = cue.kind
        if kind == KIND_IDLE:
            return EntryAction("wait", cue_kind=kind, code="idle", stable=True)
        if kind == KIND_AUTH:
            return EntryAction("manual", cue_kind=kind, code="auth_required", stable=True,
                               reason="检测到验证码/账号输入/扫码等登录验证页，已停止自动点击并等待手动处理（不输入账号密码）")
        if kind == KIND_REVIEW:
            return EntryAction("manual", cue_kind=kind, code="review_required", stable=True,
                               reason="检测到用户协议/隐私政策/异常提示，已停止自动点击并等待手动确认")
        if kind == KIND_LOGIN_UNCONFIRMED:
            return EntryAction("manual", cue_kind=kind, code="login_unconfirmed", stable=True,
                               reason="登录页未确认唯一脱敏手机号或按钮位置不清，不点击，等待手动处理")
        if kind == KIND_SAVED_LOGIN:
            if not self.auto_login:
                return EntryAction("manual", cue_kind=kind, code="login_disabled", stable=True,
                                   reason="未启用一键登录（启用一键登录=False），不点击，请手动登录")
            if self.login_clicks >= 1:
                return EntryAction("manual", cue_kind=kind, code="login_clicked_once", stable=True,
                                   reason="已点击一次「一键登录」，不重复点击，等待页面变化或手动处理")
            return EntryAction("click", cue_kind=kind, code="login", point=cue.point, stable=True,
                               reason="连续两帧确认已保存脱敏手机号 +「一键登录」+「登录其他账号」，点击一次「一键登录」")
        if kind in (KIND_MONTHLY, KIND_MONTHLY_CLOSE):
            self.monthly_seen = True
            label = MONTHLY_LABELS[kind]
            if not self.auto_monthly:
                return EntryAction("stop", cue_kind=kind, code="monthly_disabled", stable=True,
                                   reason="自动领取小月卡已关闭；检测到小月卡「%s」页，请手动处理" % label)
            card = self._cards[kind]
            if card.first_click_time is None:
                return EntryAction(
                    "click", cue_kind=kind,
                    code="monthly_claim" if kind == KIND_MONTHLY else "monthly_close",
                    point=cue.point, stable=True,
                    reason="连续两帧确认小月卡「%s」页（剩余天数 %s），点击一次" % (label, cue.days_left))
            if card.clicks == 1:
                if not card.retried and now - card.first_click_time >= self.retry_delay:
                    return EntryAction(
                        "click", cue_kind=kind,
                        code="monthly_claim_retry" if kind == KIND_MONTHLY else "monthly_close_retry",
                        point=cue.point, stable=True,
                        reason="小月卡「%s」页仍在，已等待 %.1fs，补点一次" % (label, now - card.first_click_time))
                return EntryAction("wait", cue_kind=kind, code="monthly_waiting", stable=True,
                                   reason="已点击小月卡「%s」一次，等待页面变化或补点时机" % label)
            if now - card.first_click_time >= self.give_up:
                return EntryAction(
                    "give_up", cue_kind=kind,
                    code="monthly_stuck" if kind == KIND_MONTHLY else "monthly_close_stuck",
                    stable=True,
                    reason="小月卡「%s」页仍在（已点击 %d 次仍无响应），停止重复点击，需手动核对" % (
                        label, card.clicks))
            return EntryAction("wait", cue_kind=kind, code="monthly_waiting", stable=True,
                               reason="已补点小月卡「%s」一次，等待页面变化" % label)
        return EntryAction("wait", cue_kind=kind, code="idle", stable=True)

    def mark_clicked(self, action, now):
        """成功点击后登记计数并清空两帧基线（下一次点击需重新连续两帧确认）。"""

        if action.kind != "click":
            raise ValueError("mark_clicked 只接受 click 动作")
        if action.cue_kind == KIND_SAVED_LOGIN:
            self.login_clicks += 1
        elif action.cue_kind == KIND_MONTHLY:
            self._cards[KIND_MONTHLY].register_click(float(now))
            self.monthly_claim_clicks += 1
        elif action.cue_kind == KIND_MONTHLY_CLOSE:
            self._cards[KIND_MONTHLY_CLOSE].register_click(float(now))
            self.monthly_close_clicks += 1
        else:
            raise ValueError("未知点击类型: %s" % action.cue_kind)
        self._previous = None
        self._stable_frames = 0


ENTRY_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": ENTRY_UI_TIMEOUT,
    ENTRY_CONFIG_LOGIN_KEY: False,
    ENTRY_CONFIG_MONTHLY_KEY: False,
    "Entry Timeout Seconds": ENTRY_TIMEOUT_SECONDS,
    "Entry Poll Seconds": ENTRY_POLL_SECONDS,
    "Entry Click Settle Seconds": ENTRY_CLICK_SETTLE_SECONDS,
    "Entry Click Box Size": ENTRY_CLICK_BOX_SIZE,
    "Monthly Retry Delay Seconds": ENTRY_MONTHLY_RETRY_DELAY,
    "Monthly Give Up Seconds": ENTRY_MONTHLY_GIVE_UP,
    "World Grace Seconds": ENTRY_WORLD_GRACE_SECONDS,
}

ENTRY_CONFIG_DESCRIPTIONS = {
    ENTRY_CONFIG_LOGIN_KEY: "是否自动点击登录页的「一键登录」（默认关闭；只在连续两帧确认已保存脱敏手机号 + 一键登录 + 登录其他账号后点一次，绝不输入账号密码）",
    ENTRY_CONFIG_MONTHLY_KEY: "是否自动领取登录小月卡（默认关闭；关闭时遇到小月卡页会停止并提示手动处理）",
    "Entry Timeout Seconds": "整个一键登录/小月卡流程的总超时秒数（默认 120；纯等主世界超时只记告警并交回 300s 主世界确认，其余仍截图 + 全量 OCR 报错）",
    "Entry Poll Seconds": "识别轮询间隔秒数（默认 0.30；最小 0.05）",
    "Entry Click Settle Seconds": "点击登录/月卡按钮后的等待秒数（默认 0.5）",
    "Entry Click Box Size": "按比例构造点击框的边长（默认 0.008；点击框以 OCR 文字中心为中心）",
    "Monthly Retry Delay Seconds": "小月卡页面首次点击后至少等待多少秒仍停留才补点一次（默认 2.0）",
    "Monthly Give Up Seconds": "小月卡页面首次点击后超过多少秒仍在则停止重复点击并失败取证（默认 8.0）",
    "World Grace Seconds": "首次识别到大世界后额外等待多少秒以捕获迟到的小月卡弹窗（此前已处理过月卡则不等；默认 8.0）",
}


class EntryFlowMixin:
    """一键登录 + 小月卡流程混入：宿主需为 GameTaskBase 子类（提供取帧/OCR/click/输入守卫）。"""

    def run_entry_flow(self, *, clock=None, sleeper=None, timeout=None, attach=True):
        """观察登录/小月卡页面并执行允许的点击，返回 EntryFlowResult。

        - 两个开关（启用一键登录 / 自动领取小月卡）都未开 → 直接返回 disabled，不 attach；
        - 存在 ActionJournal pending → 在任何输入前抛 TaskDisabledException；
        - 超时 / 月卡补点后仍停留 / 需要手动等待超时 → 截图 + 全量 OCR 后抛 TaskDisabledException；
          例外：没有未核验的领取、没有需要人工处理的页面、上一帧是 idle（纯等主世界）时超时返回
          RESULT_TIMEOUT，由启动链交回 300s 主世界确认；
        - 关闭自动领取小月卡时遇到月卡页 → 返回 stopped（不点击），由调用方停止并提示。
        """

        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        auto_login = self._cfg_bool(ENTRY_CONFIG_LOGIN_KEY, False)
        auto_monthly = self._cfg_bool(ENTRY_CONFIG_MONTHLY_KEY, False)
        if not auto_login and not auto_monthly:
            return EntryFlowResult(status=RESULT_DISABLED,
                                   reason="未启用「启用一键登录」/「自动领取小月卡」，跳过")
        self._assert_claim_journal_clear()
        if attach:
            self._attach_game()
        clock = time.monotonic if clock is None else clock
        sleep = self._safe_sleep if sleeper is None else sleeper
        timeout_seconds = float(timeout if timeout is not None else self._cfg_float(
            "Entry Timeout Seconds", ENTRY_TIMEOUT_SECONDS))
        deadline = clock() + max(0.1, timeout_seconds)
        poll = max(0.05, self._cfg_float("Entry Poll Seconds", ENTRY_POLL_SECONDS))
        settle = max(0.0, self._cfg_float("Entry Click Settle Seconds", ENTRY_CLICK_SETTLE_SECONDS))
        grace = max(0.0, self._cfg_float("World Grace Seconds", ENTRY_WORLD_GRACE_SECONDS))
        controller = EntryFlowController(
            auto_login=auto_login, auto_monthly=auto_monthly,
            retry_delay=max(0.0, self._cfg_float("Monthly Retry Delay Seconds", ENTRY_MONTHLY_RETRY_DELAY)),
            give_up=max(0.0, self._cfg_float("Monthly Give Up Seconds", ENTRY_MONTHLY_GIVE_UP)))
        owed_token = None
        world_since = None
        last_manual_code = ""
        last_manual_reason = ""
        last_cue_kind = KIND_IDLE
        while True:
            now = clock()
            if now >= deadline:
                detail = ("；%s" % last_manual_reason) if last_manual_reason else ""
                reason = "一键登录/小月卡流程超时（%.1fs）%s" % (timeout_seconds, detail)
                owed = owed_token is not None
                if owed:
                    self._mark_claim_uncertain(owed_token, "等待小月卡奖励页回执超时")
                    owed_token = None
                if not owed and not last_manual_reason and last_cue_kind == KIND_IDLE:
                    reason += "；没有登录/月卡/异常页面，也没有未核验的领取，交回主世界确认"
                    self.log_info("[一键登录/小月卡] %s" % reason)
                    return EntryFlowResult(
                        status=RESULT_TIMEOUT, reason=reason,
                        login_clicks=controller.login_clicks,
                        monthly_claim_clicks=controller.monthly_claim_clicks,
                        monthly_close_clicks=controller.monthly_close_clicks)
                self._fail_with_evidence(reason, "entry_flow_timeout")
            self._foreground_frame()
            boxes = self._entry_ocr_boxes()
            size = self._entry_frame_size()
            if size is None:
                if owed_token is not None:
                    self._mark_claim_uncertain(owed_token, "无法取得画面尺寸，回执未知")
                    owed_token = None
                self._fail_with_evidence(
                    "无法取得画面尺寸，不能换算登录/小月卡识别区域", "entry_frame_size_missing")
            rows = entry_rows_from_boxes(boxes, size[0], size[1])
            cue = classify_entry_rows(rows)
            last_cue_kind = cue.kind
            action = controller.plan(cue, now)
            if action.kind == "manual":
                if action.code != last_manual_code:
                    self.log_info("[一键登录/小月卡] %s" % action.reason)
                    last_manual_code = action.code
                    last_manual_reason = action.reason
            elif action.kind != "wait":
                last_manual_code = ""
                last_manual_reason = ""
            # 奖励页回执：连续两帧确认「点击空白区域关闭」页后先清账本，再做关闭点击
            if owed_token is not None and cue.kind == KIND_MONTHLY_CLOSE and action.stable:
                self._confirm_claim(
                    owed_token,
                    "点击小月卡「点击领取」后连续两帧核对到「点击空白区域关闭」奖励页（剩余天数可读）")
                owed_token = None
                self.log_info("[一键登录/小月卡] 小月卡奖励页回执核验通过，已清除待核验记录")
            if action.kind == "click":
                click_token = None
                if action.cue_kind == KIND_MONTHLY and owed_token is None:
                    click_token = self._begin_claim(
                        ENTRY_MODULE_ID, "claim_monthly_card", "小月卡",
                        "monthly_claim@%.4f,%.4f" % (action.point[0], action.point[1]),
                        "点击小月卡「点击领取」后出现「点击空白区域关闭」奖励页且剩余天数可读")
                    owed_token = click_token
                try:
                    self._entry_click(action.point, action.cue_kind, settle)
                except TaskDisabledException:
                    if click_token is not None:
                        self._mark_claim_uncertain(
                            click_token, "点击小月卡「点击领取」时任务停止或输入被拒绝")
                    raise
                except Exception as exc:
                    if click_token is not None:
                        self._mark_claim_uncertain(
                            click_token, "点击小月卡「点击领取」过程中异常: %s" % exc)
                    raise
                controller.mark_clicked(action, clock())
                self.log_info("[一键登录/小月卡] 已点击 %s：%s" % (action.cue_kind, action.reason))
            elif action.kind == "stop":
                self.log_info("[一键登录/小月卡] %s" % action.reason)
                if owed_token is not None:
                    self._mark_claim_uncertain(owed_token, action.reason)
                    owed_token = None
                return EntryFlowResult(
                    status=RESULT_STOPPED, reason=action.reason,
                    login_clicks=controller.login_clicks,
                    monthly_claim_clicks=controller.monthly_claim_clicks,
                    monthly_close_clicks=controller.monthly_close_clicks)
            elif action.kind == "give_up":
                if owed_token is not None:
                    self._mark_claim_uncertain(owed_token, action.reason)
                    owed_token = None
                self._fail_with_evidence("[一键登录/小月卡] %s" % action.reason, "entry_monthly_stuck")
            # 主世界判断：只在没有识别到登录/月卡/异常页面时累计；避免 HUD 透过登录层误判
            if cue.kind == KIND_IDLE and action.kind in ("wait", "ignore"):
                is_world = bool(self._is_main_world())
            else:
                is_world = False
            if is_world:
                if world_since is None:
                    world_since = now
            else:
                world_since = None
            if world_since is not None:
                effective_grace = 0.0 if controller.monthly_seen else grace
                if now - world_since >= effective_grace:
                    if owed_token is not None:
                        self._mark_claim_uncertain(owed_token, "已回到主世界但未识别到小月卡奖励页回执")
                        owed_token = None
                        self._fail_with_evidence(
                            "点击小月卡「点击领取」后已回到主世界，但未取得「点击空白区域关闭」奖励页回执，待核验记录已保留",
                            "entry_monthly_unverified")
                    self.log_info(
                        "[一键登录/小月卡] 已确认回到主世界（登录点击 %d 次，小月卡领取 %d 次，奖励页关闭 %d 次）"
                        % (controller.login_clicks, controller.monthly_claim_clicks,
                           controller.monthly_close_clicks))
                    return EntryFlowResult(
                        status=RESULT_COMPLETED, reason="已确认回到主世界",
                        login_clicks=controller.login_clicks,
                        monthly_claim_clicks=controller.monthly_claim_clicks,
                        monthly_close_clicks=controller.monthly_close_clicks)
            sleep(poll)

    def _entry_ocr_boxes(self):
        try:
            boxes = self.ocr(log=False)
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_info("[一键登录/小月卡] OCR 失败: %s" % exc)
            return []
        return list(boxes or [])

    def _entry_frame_size(self):
        """优先取当前帧尺寸；没有帧时退回 ok-script 的 method 尺寸/任务宽高属性。"""

        executor = getattr(self, "executor", None)
        frame = getattr(executor, "frame", None)
        shape = getattr(frame, "shape", None)
        if shape is not None and len(shape) >= 2:
            try:
                width, height = int(shape[1]), int(shape[0])
            except (TypeError, ValueError):
                width, height = 0, 0
            if width > 0 and height > 0:
                return width, height
        method = getattr(executor, "method", None)
        try:
            width = int(getattr(method, "width", 0) or 0)
            height = int(getattr(method, "height", 0) or 0)
            if width <= 0 or height <= 0:
                width = int(getattr(self, "width", 0) or 0)
                height = int(getattr(self, "height", 0) or 0)
        except Exception:
            return None
        if width > 0 and height > 0:
            return width, height
        return None

    def _entry_click(self, point, label, settle):
        self._ensure_foreground()
        size = max(0.002, self._cfg_float("Entry Click Box Size", ENTRY_CLICK_BOX_SIZE))
        box = self.box_of_screen(
            point[0] - size / 2.0, point[1] - size / 2.0,
            width=size, height=size, name="entry_%s" % label)
        self.click(box, after_sleep=settle)


class EntryFlowTask(EntryFlowMixin, GameTaskBase):
    """独立调试壳（visible=False，已注册于 config.py；正式执行由 LauncherTask 驱动）。"""

    module_id = ENTRY_MODULE_ID
    title = "一键登录与小月卡"
    evidence = EvidenceLevel.OFFLINE_VERIFIED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="一键登录与小月卡",
            description="一键登录 / 小月卡领取（未实机）",
            icon="gamepad",
            group="日常",
        )
        self.default_config.update(dict(ENTRY_DEFAULT_CONFIG))
        self.config_description.update(dict(ENTRY_CONFIG_DESCRIPTIONS))
        self.visible = False

    def run(self):
        result = self.run_entry_flow()
        self.log_info("[一键登录/小月卡] 结果: %s %s" % (result.status, result.reason))
        # 调试壳后面没有主世界确认：RESULT_TIMEOUT 对启动链只是降级等待，这里如实报出来
        if result.status in (RESULT_STOPPED, RESULT_TIMEOUT):
            raise TaskDisabledException(result.reason)
        return result
