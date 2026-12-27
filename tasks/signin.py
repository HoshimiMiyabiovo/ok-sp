"""活动签到（开幕签到 / 十四日推演 7 格）自动流程：主世界 → 活动签到页 → 「待领取」格 → 回主世界。

与 tasks/flow_modules.py 的 SignInFlowTask（骨架）关系：
- SignInFlowTask 仍是未接入读数的骨架（evidence=PLANNED、默认隐藏、read_view 默认 None）；
- 本文件 SignInTask 继承它的默认配置键与规则映射接口，并在叶子类上实现骨架钩子
  read_view/decide/verify/point_key_for/action_effect 与 run_module，补齐入口、OCR 读数、
  两帧回执与回主世界；
- SignInFlowMixin 只依赖 GameTaskBase 提供的取帧/OCR/click/输入守卫/账本/失败取证，
  可被一条龙任务（实验性日常项目「活动签到」）或其他宿主混入调用 run_signin_flow()；
  骨架裸名钩子与 run_module 不下沉到 Mixin，避免与 RoamGiftFlowMixin 在一条龙 MRO 中同名遮蔽。

证据与安全口径（如实标注）：
- 规则层复用 tasks/sign_rules.py 纯函数（sign_decision / sign_verified），支持多格同领
  （Sign Multi Ready 默认 True，适配 2026-12-24 实机「十四日推演」点 08 格一次领完 08–11）；
- 2026-12-24 已提权实机取证（夹具 ok_templates/signin_before.png / signin_after.png，
  入口 ESC → 城中大事 → 十四日推演）；**2026-12-27 提权实机验收**（evidence=LIVE_VERIFIED）：
  主世界 F1 直达签到页 → 读 6「已领取」+1「待领取」→ 点第 14 格 → 新道具展示页（「点击空白处
  继续」，OCR 偶读成「点击空自处继续」）→「已获得」浮层（「点击空白区域关闭」，道具
  「午间梦之谜」x1 到账）→ 回签到页连续两帧 7 格全「已领取」；复跑走「无可领格 skip」并 ESC
  回主世界。校准常量已并入 SIGNIN_EXTRA_DEFAULTS（单一真相仍是 SIGNIN_CALIBRATED_DEFAULTS）。
- 实机踩到的三个坑（都已修）：①本机旧 configs/SignInTask.json 按未校准的旧默认值生成，
  标题文案不含「十四日推演」且盖在校准值前面 → 页面判不出来（现由 ui_config 的
  _CALIBRATION_RESETS 启动时删旧默认值键 + 一条龙里校准常量后置）；②F1 打开的是「上次选中」
  的页签，签到领完后选中页变成「成长叙事」，「十四日推演」被顶部标题栏遮住或在列表底部，
  要滚动左栏才看得到（`_signin_find_panel_tab_with_scroll`，经守卫的滚轮）；③面板开着时按
  ESC 是关面板不是开菜单，入口回退前先确认回到主世界（`_signin_back_to_main_world_for_fallback`）。
- 不猜坐标：入口必须显式配置 Sign Entry Texts（OCR 文案，唯一命中才点）或
  Sign Entry Point（比例坐标）；点击点取当帧「待领取」格 OCR 框中心（显式配置 Sign Claim Point 覆盖）；
  左栏页签兜底只认 Sign Panel Tab Rect 区域（默认 0,0.08,0.20,0.95）内唯一命中的
  Sign Panel Tab Texts 文案（校准值「十四日推演」「一四日推演」「四日推演」），避免误点右上同名标题，
  且一次打开流程最多点一次；左栏区域内的同名文字也不作为签到页标题（避免别的活动页误判签到页）；
- 点前写 ActionJournal（module_id=signin, action_id=claim），点后要求连续两帧
  （FrameGate 拒绝重复旧帧）满足 sign_verified 状态跃迁才 confirm；失败 mark_uncertain 并保留 pending。
  回执等待期间只认两种中间页（新道具展示页 /「已获得」浮层），各最多点一次提示文案框。

流程：
  主世界 →（可选 Sign Entry Open Key 按键打开活动页，如 F1；直达签到页则不再点击）→
  （未直达时兜底：活动面板已打开但停在别的页签，在左栏 Sign Panel Tab Rect 区域内找唯一命中的
   Sign Panel Tab Texts 页签点一次再等页面，视野里没有就先向下、最后向上滚动左栏重找；仍未到达再
   回退：先确认回到主世界（面板开着先 ESC 关掉），可选 Sign Entry Open Esc 先按 ESC →
   点击活动入口，再试一次页签）→ 等待签到页标题 +
  状态文案 → OCR 读出 7 格「已领取/待领取/待签到」→ sign_rules 有序状态机判定 →
  可领才点；全已领/未来活动期（skip）或状态冲突（unknown）不点；
  → 领取后点掉中间页并连续两帧核对状态跃迁 → ESC 逐级退回并确认主世界。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import sign_rules
from tasks.flow_base import POINT_BOX_SIZE
from tasks.flow_modules import SignInFlowTask
from tasks.framework.evidence import EvidenceLevel, ModuleResult, ModuleStatus
from tasks.framework.frame_gate import FrameGate, StaleFrameError
from tasks.framework.journal import PendingOperationError
from tasks.reward_pages import REWARD_PAGE_EXTRA_SEC, RewardPageMixin
from tasks.task_ui import apply_task_ui

SIGNIN_MODULE_ID = "signin"
SIGNIN_CONFIG_KEY = "启用活动签到"
SIGNIN_PAGE_NAME = "活动签到"
SIGNIN_RULES_PAGE = "签到"
SIGNIN_VERIFY_FRAMES = 2
DEFAULT_SIGN_TITLE_TEXTS = ("活动签到", "开幕签到", "签到")
DEFAULT_SIGN_ROW_TOLERANCE = 0.06
DEFAULT_SIGN_VERIFY_TIMEOUT = 8.0
DEFAULT_SIGN_VERIFY_POLL_SECONDS = 0.6
DEFAULT_SIGN_ESC_SETTLE_SECONDS = 1.2
DEFAULT_SIGN_MAX_EXIT_ESCAPES = 4
DEFAULT_SIGN_CLAIM_SETTLE_SECONDS = 0.8
DEFAULT_SIGN_UI_TIMEOUT = 15
# 领取后的中间页（新道具展示页 →「已获得」浮层）口径见 tasks/reward_pages.py（2026-12-27 实机取证，
# 签到与漫游足迹礼盒共用）。
# 活动面板左栏页签列表滚动（2026-12-27 实机）：约 12 个页签只显示 8 行，打开时自动滚到当前
# 选中的页签；Pynput 滚轮约 19px/格、一行约 108px，6 格≈1 行。滚动点取左栏列表中部
# (0.096, 0.555)；先向下滚到列表底部，最后几次再向上兜底，都有界。
SIGNIN_PANEL_SCROLL_POINT = (0.096, 0.555)
SIGNIN_PANEL_SCROLL_CLICKS = 6
SIGNIN_PANEL_SCROLL_SETTLE = 0.8
SIGNIN_PANEL_UP_SCROLLS = 3
SIGNIN_PANEL_MAX_SCROLLS = 10
# 活动面板的左上标题（F1 与 ESC→城中大事 打开的是同一个面板）；面板已开却持续
# SIGNIN_PANEL_OPEN_GRACE 秒还不是签到页，就提前转入页签/入口回退，不干等 UI Timeout
SIGNIN_PANEL_TITLE_TEXTS = ("城中大事",)
SIGNIN_PANEL_OPEN_GRACE = 3.0

SIGNIN_OPEN_KEY_RE = re.compile(r"^(?:f[1-9]|f1[0-2]|[a-z0-9])$")
SIGNIN_PANEL_TAB_RECT = (0.0, 0.08, 0.20, 0.95)
SIGNIN_PANEL_TAB_RECT_TEXT = "0,0.08,0.20,0.95"

SIGNIN_CALIBRATED_DEFAULTS = {
    # 2026-12-24 实机 1920x1080 WGC 取证（夹具 ok_templates/signin_before.png / signin_after.png）：
    # 入口 = ESC → 城中大事（默认选中「十四日推演」）；7 格底部状态条 OCR 置信度 0.994–1.000。
    # 2026-12-26 使用者口径：主世界按 F1 打开活动，活动页里能看到「十四日推演」签到；
    # 优先按 F1 直达，未直达再回退到 12-24 的 ESC → 城中大事 点击入口。
    # 2026-12-26 20:32 补充口径：F1 打开的活动面板可能默认停在别的页签（截图只证明「十四日推演」
    # 当前选中，不能证明是默认页）→ 面板已打开但不在签到页时，只在左栏区域 (0,0.08,0.20,0.95)
    # 内找唯一命中的「十四日推演」点一次再等页面，避免点右上同名标题。
    # 实机夹具 signin_before.png 左栏页签 OCR 曾把首字「十」误读成「一」（"一四日推演" 0.95），
    # signin_after.png 为「十四日推演」，故校准文案同时列出两个变体。
    # 2026-12-27 实机：列表滚动后左栏底部页签又漏读首字成「四日推演」，一并列入。
    "Sign Entry Open Key": "f1",
    "Sign Entry Open Esc": True,
    "Sign Entry Texts": "城中大事",
    "Sign Panel Tab Texts": "十四日推演,一四日推演,四日推演",
    "Sign Panel Tab Rect": SIGNIN_PANEL_TAB_RECT_TEXT,
    "Sign Page Title Texts": "十四日推演,活动签到,开幕签到,签到",
    "Sign Multi Ready": True,
}

SIGNIN_EXTRA_DEFAULTS = {
    "Sign Entry Open Key": "",
    "Sign Entry Texts": "",
    "Sign Entry Point": "",
    "Sign Entry Open Esc": False,
    "Sign Panel Tab Texts": "",
    "Sign Panel Tab Rect": SIGNIN_PANEL_TAB_RECT_TEXT,
    "Sign Page Title Texts": "活动签到,开幕签到,签到",
    "Sign Done Text": sign_rules.DONE,
    "Sign Ready Text": sign_rules.READY,
    "Sign Wait Text": sign_rules.WAIT,
    "Sign Cell Rects": "",
    "Sign Row Tolerance": DEFAULT_SIGN_ROW_TOLERANCE,
    "Sign Multi Ready": True,
    "Sign Verify Timeout": DEFAULT_SIGN_VERIFY_TIMEOUT,
    "Sign Verify Poll Seconds": DEFAULT_SIGN_VERIFY_POLL_SECONDS,
    "Sign Esc Settle Seconds": DEFAULT_SIGN_ESC_SETTLE_SECONDS,
    "Sign Max Exit Escapes": DEFAULT_SIGN_MAX_EXIT_ESCAPES,
}
# 2026-12-27：校准常量并入默认配置（单一真相仍是上面的 SIGNIN_CALIBRATED_DEFAULTS）。
# 起因是提权实机暴露的合并坑：一条龙用「校准常量 → 子任务本地 json」的顺序叠加，而
# configs/SignInTask.json 是早先按旧默认值生成的（Sign Page Title Texts 不含页面真实标题
# 「十四日推演」、Sign Entry Open Esc=False），子任务文件的旧值把校准值盖掉，页面明明是
# 签到页却连等三次 15s 判「未进入」。并入默认值后新装机默认即可用；本机旧 json 里仍等于
# 旧默认值的键由 tasks/ui_config.py 的 _CALIBRATION_RESETS 启动时一次性删键重置。
SIGNIN_EXTRA_DEFAULTS.update(SIGNIN_CALIBRATED_DEFAULTS)

SIGNIN_EXTRA_DESCRIPTIONS = {
    "Sign Entry Open Key": "可选的按键入口：主世界按该键打开活动页（如 f1，仅支持 F1–F12 或单个字母/数字键）；按完先等签到页直接出现，没到再回退点击 Sign Entry Texts / Sign Entry Point；默认 f1（留空则不按键）",
    "Sign Entry Texts": "主世界（或先按 ESC 后的菜单）里活动签到入口的 OCR 文案，多个用逗号分隔；必须唯一命中一个 OCR 框才点击；与 Sign Entry Open Key / Sign Entry Point 至少配一个（默认 城中大事）",
    "Sign Entry Point": "活动签到入口的兜底点击坐标（屏幕比例 x,y，如 0.85,0.30）；仅在没有命中 Sign Entry Texts 时使用；默认空拒绝点击",
    "Sign Entry Open Esc": "定位活动入口前是否先按一次 ESC 打开菜单（默认 True：入口「城中大事」在 ESC 菜单里；入口在主世界直接可见时关掉）",
    "Sign Panel Tab Texts": "活动面板已打开但不在签到页时，左栏页签的 OCR 文案（逗号分隔；默认 十四日推演,一四日推演,四日推演，后两个是实机 OCR 漏读/误读首字的变体；留空关闭此兜底）；只在 Sign Panel Tab Rect 区域内唯一命中才点击一次并等待签到页，视野里没有时先滚动左栏再找",
    "Sign Panel Tab Rect": "左栏页签筛选区域（屏幕比例 x1,y1,x2,y2，默认 0,0.08,0.20,0.95）；只认该区域内的页签命中，避免误点右上同名标题",
    "Sign Page Title Texts": "签到页标题 OCR 文案（逗号分隔，默认 十四日推演,活动签到,开幕签到,签到；左栏区域内的同名文字只算页签不算标题）",
    "Sign Done Text": "已领取格的 OCR 文案（默认 已领取，按实机页面文案校准）",
    "Sign Ready Text": "待领取格的 OCR 文案（默认 待领取，按实机页面文案校准）",
    "Sign Wait Text": "待签到格的 OCR 文案（默认 待签到，按实机页面文案校准）",
    "Sign Cell Rects": "可选：7 格区域的屏幕比例矩形 x1,y1,x2,y2，按 01..07 顺序用 ; 分隔；空则按全屏 OCR 状态文案的 7 个框按行/列排序",
    "Sign Claim Point": "可选：唯一「待领取」格的点击坐标覆盖（屏幕比例 x,y）；空则使用当帧该格 OCR 框中心",
    "Sign Row Tolerance": "未配置 Sign Cell Rects 时按行聚类 OCR 框的纵向容差（帧高比例，默认 0.06）",
    "Sign Multi Ready": "2026-12-24 实机「十四日推演」：多日未领时出现多个「待领取」（如 08–11），点击任意一格会全部领为「已领取」；默认 True 兼容多格同领，设 False 退回仅唯一「待领取」严格模式",
    "Sign Verify Timeout": "点击后等待连续两帧回执的超时秒数（默认 8.0）",
    "Sign Verify Poll Seconds": "点击后回执轮询间隔秒数（默认 0.6）",
    "Sign Esc Settle Seconds": "按 ESC 后的等待秒数（入口菜单/退出页面，默认 1.2）",
    "Sign Max Exit Escapes": "领取结束后最多按 ESC 退回主世界的次数（默认 4）",
    "Claim Settle Seconds": "点击领取后等待画面回执的秒数（默认 0.8）",
}


class SignInFlowMixin(RewardPageMixin):
    """活动签到流程混入：只依赖 GameTaskBase 的取帧/OCR/click/输入守卫/账本/失败取证。"""

    module_id = SIGNIN_MODULE_ID
    title = SIGNIN_PAGE_NAME
    config_key = SIGNIN_CONFIG_KEY
    order = 20
    reward_page_label = "活动签到"
    # 2026-12-27 提权实机验收：F1 直达 / 页签滚动回退 / 读格 / 领取 / 中间页 / 回主世界全链通过
    evidence = EvidenceLevel.LIVE_VERIFIED
    page_name = SIGNIN_PAGE_NAME
    page_unavailable_reason = ""  # 2026-12-27 实机验收通过，入口/7 格读数/回执已取证

    # ---------------- 配置读取 / 解析 ----------------

    @staticmethod
    def _signin_norm(text):
        return "".join(str(text or "").split())

    def _signin_cfg_text(self, key, default):
        raw = self.config.get(key)
        if raw is None or str(raw).strip() == "":
            return self._signin_norm(default)
        return self._signin_norm(raw)

    def _signin_cfg_texts(self, key, default=()):
        raw = self.config.get(key)
        if raw is None or str(raw).strip() == "":
            values = list(default or ())
        else:
            values = str(raw).replace("，", ",").split(",")
        texts = []
        for value in values:
            text = self._signin_norm(value)
            if text and text not in texts:
                texts.append(text)
        return tuple(texts)

    def _signin_state_texts(self):
        return (
            self._signin_cfg_text("Sign Done Text", sign_rules.DONE),
            self._signin_cfg_text("Sign Ready Text", sign_rules.READY),
            self._signin_cfg_text("Sign Wait Text", sign_rules.WAIT),
        )

    @staticmethod
    def _signin_parse_point(raw):
        if raw is None:
            return None
        text = str(raw).strip().replace("，", ",")
        if not text:
            return None
        parts = [part.strip() for part in text.split(",")]
        if len(parts) != 2:
            return None
        try:
            x = float(parts[0])
            y = float(parts[1])
        except ValueError:
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    @staticmethod
    def _signin_parse_open_key(raw):
        """解析按键入口：仅接受 f1–f12 或单个字母/数字键，返回小写键名；非法返回 None。"""

        text = str(raw or "").strip().lower()
        if not text:
            return None
        if SIGNIN_OPEN_KEY_RE.fullmatch(text) is None:
            return None
        return text

    @staticmethod
    def _signin_validate_point(value):
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            return None
        try:
            x, y = float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    @staticmethod
    def _signin_parse_rects(raw, expected_count):
        text = str(raw or "").strip().replace("；", ";").replace("|", ";").replace("\n", ";")
        if not text:
            return None
        parts = [part.strip() for part in text.split(";") if part.strip()]
        if len(parts) != expected_count:
            return None
        rects = []
        for part in parts:
            fields = [field.strip() for field in part.replace("，", ",").split(",")]
            if len(fields) != 4:
                return None
            try:
                x1, y1, x2, y2 = (float(field) for field in fields)
            except ValueError:
                return None
            if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
                return None
            rects.append((x1, y1, x2, y2))
        return tuple(rects)

    def _signin_panel_tab_region(self):
        raw = str(self.config.get("Sign Panel Tab Rect") or "").strip()
        if not raw:
            return SIGNIN_PANEL_TAB_RECT
        rects = self._signin_parse_rects(raw, 1)
        if not rects:
            return None
        return rects[0]

    def _signin_config_problem(self):
        texts = self._signin_cfg_texts("Sign Entry Texts")
        open_key_raw = str(self.config.get("Sign Entry Open Key") or "").strip()
        open_key = self._signin_parse_open_key(open_key_raw)
        if open_key_raw and open_key is None:
            return "Sign Entry Open Key 格式非法（仅支持 F1–F12 或单个字母/数字键，如 f1）"
        point_raw = str(self.config.get("Sign Entry Point") or "").strip()
        point = self._signin_parse_point(point_raw)
        if point_raw and point is None:
            return "Sign Entry Point 格式非法（需屏幕比例 x,y）"
        if not texts and point is None and open_key is None:
            return "未配置活动签到入口（Sign Entry Open Key / Sign Entry Texts / Sign Entry Point）"
        done_text, ready_text, wait_text = self._signin_state_texts()
        if not done_text or not ready_text or not wait_text:
            return "签到状态文案未配置完整（Sign Done/Ready/Wait Text）"
        if len({done_text, ready_text, wait_text}) != 3:
            return "签到状态文案重复（Sign Done/Ready/Wait Text 需互不相同）"
        cells_raw = str(self.config.get("Sign Cell Rects") or "").strip()
        if cells_raw and self._signin_parse_rects(cells_raw, 7) is None:
            return "Sign Cell Rects 格式非法（需 7 个 x1,y1,x2,y2 矩形，以 ; 分隔）"
        claim_raw = str(self.config.get("Sign Claim Point") or "").strip()
        if claim_raw and self._signin_parse_point(claim_raw) is None:
            return "Sign Claim Point 格式非法（需屏幕比例 x,y）"
        panel_rect_raw = str(self.config.get("Sign Panel Tab Rect") or "").strip()
        if panel_rect_raw and self._signin_parse_rects(panel_rect_raw, 1) is None:
            return "Sign Panel Tab Rect 格式非法（需屏幕比例 x1,y1,x2,y2）"
        return ""

    # ---------------- OCR 工具 ----------------

    def _signin_ocr_boxes(self):
        try:
            boxes = self.ocr(log=False)
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_info("[活动签到] OCR 失败: %s" % exc)
            return []
        return list(boxes or [])

    def _signin_frame_size(self):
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

    @staticmethod
    def _signin_box_center(box):
        return float(box.x) + float(box.width) / 2.0, float(box.y) + float(box.height) / 2.0

    def _signin_box_in_rect(self, box, rect, size):
        cx, cy = self._signin_box_center(box)
        rx = cx / float(size[0])
        ry = cy / float(size[1])
        x1, y1, x2, y2 = rect
        return x1 <= rx <= x2 and y1 <= ry <= y2

    def _signin_frame_stamp(self):
        executor = getattr(self, "executor", None)
        stamp = getattr(executor, "_last_frame_time", None)
        if isinstance(stamp, (int, float)) and stamp > 0:
            return float(stamp)
        return time.monotonic()

    def _signin_ratio_box(self, point, name):
        size = POINT_BOX_SIZE
        return self.box_of_screen(
            point[0] - size / 2.0, point[1] - size / 2.0,
            width=size, height=size, name=name)

    def _signin_claim_settle(self):
        return max(0.0, self._cfg_float("Claim Settle Seconds", DEFAULT_SIGN_CLAIM_SETTLE_SECONDS))

    # ---------------- 页面识别 / 读数 ----------------

    def _signin_state_map(self):
        done_text, ready_text, wait_text = self._signin_state_texts()
        if not done_text or not ready_text or not wait_text:
            return None
        if len({done_text, ready_text, wait_text}) != 3:
            return None
        return {
            done_text: sign_rules.DONE,
            ready_text: sign_rules.READY,
            wait_text: sign_rules.WAIT,
        }

    def _signin_title_visible(self, normalized, title_texts, size):
        """页面标题是否命中；左栏页签区域内的同名文字只算页签，不算签到页标题。"""

        rect = self._signin_panel_tab_region()
        for box, text in normalized:
            if text not in title_texts:
                continue
            if size is not None and rect is not None and self._signin_box_in_rect(box, rect, size):
                continue
            return True
        return False

    def _signin_is_page(self, boxes=None):
        boxes = self._signin_ocr_boxes() if boxes is None else boxes
        if not boxes:
            return False
        title_texts = set(self._signin_cfg_texts("Sign Page Title Texts", DEFAULT_SIGN_TITLE_TEXTS))
        state_map = self._signin_state_map()
        if not title_texts or state_map is None:
            return False
        size = self._signin_frame_size()
        normalized = []
        for box in boxes:
            text = self._signin_norm(getattr(box, "name", ""))
            if text:
                normalized.append((box, text))
        if not self._signin_title_visible(normalized, title_texts, size):
            return False
        state_texts = set(state_map)
        return any(text in state_texts for _, text in normalized)

    def _signin_order_state_boxes(self, state_hits, size):
        if len(state_hits) != 7:
            return None
        tolerance = max(0.0, self._cfg_float("Sign Row Tolerance", DEFAULT_SIGN_ROW_TOLERANCE))
        tolerance_px = tolerance * size[1]
        items = []
        for box, state in state_hits:
            cx, cy = self._signin_box_center(box)
            items.append((cy, cx, box, state))
        items.sort(key=lambda item: (item[0], item[1]))
        rows = []
        for item in items:
            if not rows or abs(item[0] - rows[-1][0][0]) > tolerance_px:
                rows.append([item])
            else:
                rows[-1].append(item)
        ordered = []
        for row in rows:
            for item in sorted(row, key=lambda entry: entry[1]):
                ordered.append((item[2], item[3]))
        return ordered if len(ordered) == 7 else None

    def _signin_read_view(self):
        """读取签到页：标题 + 7 格状态；结构不完整/无尺寸返回空视图或 None，绝不猜。"""

        boxes = self._signin_ocr_boxes()
        # 紧随其后（同一帧、未取新帧）的中间页处理复用这批框，省掉一次整窗 OCR（约 0.4s）
        self._signin_last_ocr_boxes = list(boxes)
        if not boxes:
            return None
        size = self._signin_frame_size()
        if size is None:
            return None
        title_texts = set(self._signin_cfg_texts("Sign Page Title Texts", DEFAULT_SIGN_TITLE_TEXTS))
        state_map = self._signin_state_map()
        if not title_texts or state_map is None:
            return sign_rules.SignView()
        normalized = []
        for box in boxes:
            text = self._signin_norm(getattr(box, "name", ""))
            if text:
                normalized.append((box, text))
        title_ok = self._signin_title_visible(normalized, title_texts, size)
        state_hits = [(box, state_map[text]) for box, text in normalized if text in state_map]
        states = ()
        ready_boxes = []
        if title_ok and size is not None:
            cells_raw = str(self.config.get("Sign Cell Rects") or "").strip()
            if cells_raw:
                rects = self._signin_parse_rects(cells_raw, 7)
                ordered = None
                if rects is not None:
                    ordered = []
                    for rect in rects:
                        inside = [(box, state) for box, state in state_hits
                                  if self._signin_box_in_rect(box, rect, size)]
                        if len(inside) != 1:
                            ordered = None
                            break
                        ordered.append(inside[0])
                if ordered is not None and len(ordered) == 7:
                    states = tuple(state for _, state in ordered)
                    ready_boxes = [box for box, state in ordered if state == sign_rules.READY]
            elif len(state_hits) == 7:
                ordered = self._signin_order_state_boxes(state_hits, size)
                if ordered is not None:
                    states = tuple(state for _, state in ordered)
                    ready_boxes = [box for box, state in ordered if state == sign_rules.READY]
        claim_point = None
        static_point = self._signin_parse_point(self.config.get("Sign Claim Point"))
        if title_ok and len(states) == 7:
            dynamic_point = None
            if size is not None and (
                len(ready_boxes) == 1
                or (self._signin_allow_multi_ready() and len(ready_boxes) >= 1)
            ):
                cx, cy = self._signin_box_center(ready_boxes[0])
                dynamic_point = (cx / float(size[0]), cy / float(size[1]))
            claim_point = static_point if static_point is not None else dynamic_point
        return sign_rules.SignView(
            page=SIGNIN_RULES_PAGE if title_ok else "",
            states=states if title_ok else (),
            claim_point=claim_point)

    # ---------------- 规则映射（复用 sign_rules 纯函数） ----------------

    def _signin_allow_multi_ready(self):
        return self._cfg_bool("Sign Multi Ready", True)

    def _signin_decide(self, view):
        if view is None:
            return "unknown"
        return sign_rules.sign_decision(view, allow_multi_ready=self._signin_allow_multi_ready())

    def _signin_verify(self, before, after, action):
        if action != "claim" or before is None or after is None:
            return False
        return sign_rules.sign_verified(before, after, allow_multi_ready=self._signin_allow_multi_ready())

    def _signin_point_key_for(self, action):
        return "Sign Claim Point" if action == "claim" else None

    def _signin_action_effect(self, action):
        if self._signin_allow_multi_ready():
            return "所有「待领取」格变为「已领取」，其余「已领取/待签到」格不变"
        return "恰好唯一「待领取」格变为「已领取」，其余 6 格不变"

    def _signin_claim_point(self, view):
        static_point = self._signin_parse_point(self.config.get("Sign Claim Point"))
        if static_point is not None:
            return static_point
        return self._signin_validate_point(getattr(view, "claim_point", None))

    # ---------------- 入口 / 页面等待 ----------------

    def _signin_find_entry_box(self, texts):
        boxes = self._signin_ocr_boxes()
        hits = []
        for box in boxes:
            text = self._signin_norm(getattr(box, "name", ""))
            if any(entry in text for entry in texts):
                hits.append(box)
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            self.log_info("[活动签到] 入口文案命中 %d 个 OCR 框（需唯一），拒绝点击" % len(hits))
        return None

    def _signin_find_panel_tab_box(self):
        """在左栏区域里找唯一命中的活动页签 OCR 框；区域内 0 个或多个都返回 None。"""

        texts = self._signin_cfg_texts("Sign Panel Tab Texts")
        if not texts:
            return None
        rect = self._signin_panel_tab_region()
        if rect is None:
            self.log_info("[活动签到] Sign Panel Tab Rect 配置非法，拒绝点击左栏页签")
            return None
        size = self._signin_frame_size()
        if size is None:
            self.log_info("[活动签到] 缺少画面尺寸，无法限定左栏页签区域，拒绝点击")
            return None
        hits = []
        for box in self._signin_ocr_boxes():
            text = self._signin_norm(getattr(box, "name", ""))
            if not text:
                continue
            if any(tab in text for tab in texts) and self._signin_box_in_rect(box, rect, size):
                hits.append(box)
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            self.log_info("[活动签到] 左栏页签文案命中 %d 个 OCR 框（需唯一），拒绝点击" % len(hits))
        return None

    def _signin_try_panel_tab(self, state):
        """面板已打开但不在签到页：左栏区域唯一命中页签点一次（视野里没有就先滚动左栏），再等签到页。"""

        if state.get("panel_tab_clicked"):
            return False
        box = self._signin_find_panel_tab_with_scroll()
        if box is None:
            return False
        rect = self._signin_panel_tab_region()
        self.log_info(
            "[活动签到] 面板已打开但不在签到页，点击左栏区域 %s 内唯一命中的页签「%s」一次"
            % (rect, getattr(box, "name", "")))
        state["panel_tab_clicked"] = True
        self._ensure_foreground()
        self.click(box, after_sleep=self._signin_claim_settle())
        if self._signin_wait_page():
            self.log_info("[活动签到] 点击左栏页签后已进入活动签到页")
            return True
        self.log_info("[活动签到] 点击左栏页签后未进入活动签到页")
        return False

    def _signin_scroll_panel(self, clicks):
        """在活动面板左栏页签列表上滚动鼠标滚轮（经输入守卫的 GameTaskBase.scroll）。"""
        size = POINT_BOX_SIZE
        box = self.box_of_screen(
            SIGNIN_PANEL_SCROLL_POINT[0] - size / 2.0, SIGNIN_PANEL_SCROLL_POINT[1] - size / 2.0,
            width=size, height=size, name="signin_panel_scroll")
        self._ensure_foreground()
        self.scroll(box.x + box.width // 2, box.y + box.height // 2, clicks)
        self._safe_sleep(SIGNIN_PANEL_SCROLL_SETTLE)

    def _signin_find_panel_tab_with_scroll(self):
        """左栏找唯一命中的页签；当前视野没有就滚动左栏再找（有界）。

        2026-12-27 实机：活动面板左栏约 12 个页签只显示 8 行，打开时自动滚到当前选中的
        页签（签到领完后选中页变成「成长叙事」），「十四日推演」一条被顶部标题栏遮住、
        另一条在列表底部，都要滚动才看得到。先向下滚到列表底部（最后 SIGNIN_PANEL_UP_SCROLLS
        次向上兜底别的滚动位置）；滚到底/顶是空操作。
        """
        for index in range(SIGNIN_PANEL_MAX_SCROLLS + 1):
            self._foreground_frame()
            box = self._signin_find_panel_tab_box()
            if box is not None:
                return box
            if index >= SIGNIN_PANEL_MAX_SCROLLS:
                break
            # 先向下（实机：列表顶部的同名页签被标题栏遮住认不出，底部那条滚下去就露出来），
            # 最后几次再向上兜底别的滚动位置
            down_first = SIGNIN_PANEL_MAX_SCROLLS - SIGNIN_PANEL_UP_SCROLLS
            clicks = SIGNIN_PANEL_SCROLL_CLICKS if index >= down_first else -SIGNIN_PANEL_SCROLL_CLICKS
            self.log_info("[活动签到] 左栏当前视野没有签到页签，滚动左栏 %s %d 格后重找（第 %d/%d 次）"
                          % ("向上" if clicks > 0 else "向下", abs(clicks), index + 1, SIGNIN_PANEL_MAX_SCROLLS))
            self._signin_scroll_panel(clicks)
        return None

    def _signin_wait_page(self, timeout=None, panel_grace=0.0):
        """等签到页出现。

        panel_grace>0：活动面板已经打开（左上「城中大事」标题在）却持续这么久还不是签到页，
        就不再干等到 UI Timeout，提前返回 False 交给页签/入口回退（面板停在别的页签时
        省下十几秒；页面内容比标题晚出的 1~2s 动画仍在宽限内）。
        """
        wait = self._ui_timeout() if timeout is None else timeout
        deadline = time.time() + max(0.0, float(wait))
        panel_seen_at = None
        while True:
            self._foreground_frame()
            boxes = self._signin_ocr_boxes()
            if self._signin_is_page(boxes):
                return True
            now = time.time()
            if panel_grace and now < deadline:
                panel_open = any(
                    self._signin_norm(getattr(box, "name", "")) == text
                    for box in boxes for text in SIGNIN_PANEL_TITLE_TEXTS)
                if panel_open:
                    if panel_seen_at is None:
                        panel_seen_at = now
                    elif now - panel_seen_at >= float(panel_grace):
                        self.log_info(
                            "[活动签到] 活动面板已打开 %.0fs 仍不是签到页，提前转入页签/入口回退"
                            % (now - panel_seen_at))
                        return False
                else:
                    panel_seen_at = None
            if now >= deadline:
                return False
            self._safe_sleep(1)

    def _signin_back_to_main_world_for_fallback(self, settle):
        """入口回退前确认在主世界；面板还开着就先按一次 ESC 关掉（有界，失败取证）。"""
        if self._wait_main_world(1):
            return True
        self.log_info("[活动签到] 活动面板仍开着，先按 ESC 退回主世界再走入口回退")
        self._ensure_foreground()
        self.send_key("esc", after_sleep=settle)
        if self._wait_main_world(self._ui_timeout()):
            self.log_info("[活动签到] 已退回主世界")
            return True
        self._fail_with_evidence(
            "活动签到入口回退：按 ESC 关闭活动面板后未能确认回到主世界",
            "signin_fallback_not_main_world")

    def _signin_open_page(self):
        texts = self._signin_cfg_texts("Sign Entry Texts")
        point = self._signin_parse_point(self.config.get("Sign Entry Point"))
        open_key = self._signin_parse_open_key(self.config.get("Sign Entry Open Key"))
        settle = max(0.0, self._cfg_float("Sign Esc Settle Seconds", DEFAULT_SIGN_ESC_SETTLE_SECONDS))
        tab_state = {"panel_tab_clicked": False}
        if open_key is not None:
            self._ensure_foreground()
            self.log_info("[活动签到] 按 %s 打开活动入口" % open_key.upper())
            self.send_key(open_key, after_sleep=settle)
            if self._signin_wait_page(panel_grace=SIGNIN_PANEL_OPEN_GRACE):
                self.log_info("[活动签到] 按 %s 后直接进入活动签到页" % open_key.upper())
                return
            self.log_info(
                "[活动签到] 按 %s 后未直接进入活动签到页，先在左栏找页签（视野里没有就滚动），"
                "未成功再回退入口点击" % open_key.upper())
            if self._signin_try_panel_tab(tab_state):
                return
        # 回退入口点击：按过打开键时面板可能还开着（此时按 ESC 是关面板而不是打开菜单），
        # 所以先确认回到主世界，再按 ESC 打开菜单（2026-12-27 实机：面板开着直接 ESC
        # 关掉了面板，随后在主世界找不到「城中大事」入口）。没按过键则是从主世界直接进来，不必查。
        if open_key is not None:
            self._signin_back_to_main_world_for_fallback(settle)
        if self._cfg_bool("Sign Entry Open Esc", False):
            self._ensure_foreground()
            self.log_info("[活动签到] 按 ESC 打开入口菜单")
            self.send_key("esc", after_sleep=settle)
        target = None
        if texts:
            deadline = time.time() + max(0.0, float(self._ui_timeout()))
            while True:
                self._foreground_frame()
                target = self._signin_find_entry_box(texts)
                if target is not None:
                    break
                if time.time() >= deadline:
                    break
                self._safe_sleep(1)
        if target is None and point is not None:
            target = self._signin_ratio_box(point, "signin_entry")
        if target is None:
            if open_key is not None:
                reason = ("按 %s 打开活动入口后未进入活动签到页，回退入口未配置或未命中"
                          "（Sign Entry Texts / Sign Entry Point）" % open_key.upper())
            else:
                reason = "未识别到活动签到入口（Sign Entry Texts / Sign Entry Point 未命中或命中不唯一）"
            self._fail_with_evidence(reason, "signin_entry_not_found")
        self.log_info("[活动签到] 点击活动签到入口: %s" % getattr(target, "name", target))
        self._ensure_foreground()
        self.click(target, after_sleep=self._signin_claim_settle())
        if not self._signin_wait_page(panel_grace=SIGNIN_PANEL_OPEN_GRACE):
            if self._signin_try_panel_tab(tab_state):
                self.log_info("[活动签到] 已进入活动签到页")
                return
            self._fail_with_evidence(
                "点击活动签到入口后未进入活动签到页（未识别到标题文案与状态文案）",
                "signin_page_failed")
        self.log_info("[活动签到] 已进入活动签到页")

    def _signin_leave_to_main_world(self, screenshot_name="signin_return_main_world_failed"):
        if not self._main_world_features():
            self.log_info("[活动签到] 未配置 Main World Features，跳过返回主世界确认")
            return True
        if self._wait_main_world(1):
            self.log_info("[活动签到] 已确认在主世界")
            return True
        settle = max(0.0, self._cfg_float("Sign Esc Settle Seconds", DEFAULT_SIGN_ESC_SETTLE_SECONDS))
        max_escapes = max(1, self._cfg_int("Sign Max Exit Escapes", DEFAULT_SIGN_MAX_EXIT_ESCAPES))
        for attempt in range(1, max_escapes + 1):
            self._ensure_foreground()
            self.log_info("[活动签到] 按 ESC 退出活动签到页/菜单（第 %d/%d 次）" % (attempt, max_escapes))
            self.send_key("esc", after_sleep=settle)
            # 停在 ESC 菜单时立刻按下一下，不干等 UI Timeout（2026-12-27 实机）
            if self._wait_main_world(self._ui_timeout(), stop_on_esc_menu=True):
                self.log_info("[活动签到] 已确认回到主世界")
                return True
        self._fail_with_evidence(
            "活动签到结束后未能确认回到主世界（主世界 HUD 特征未全部命中）", screenshot_name)

    # ---------------- 结果 / 主流程 ----------------

    def _signin_result(self, status, note, **fields):
        """构造 ModuleResult；不依赖宿主是否有 module_id/evidence 属性（便于混入一条龙）。"""

        return ModuleResult(
            module_id=SIGNIN_MODULE_ID,
            status=status,
            title=SIGNIN_PAGE_NAME,
            evidence=getattr(self, "evidence", EvidenceLevel.OFFLINE_VERIFIED),
            note=note,
            **fields)

    def _signin_note_result(self, status, note, **fields):
        self.log_info("[活动签到] %s" % note)
        return self._signin_result(status, note, **fields)

    def _signin_verify_two_frames(self, before, gate):
        """点击后轮询新帧：连续 SIGNIN_VERIFY_FRAMES 帧通过 sign_verified 才算回执。"""

        timeout = max(0.0, self._cfg_float("Sign Verify Timeout", DEFAULT_SIGN_VERIFY_TIMEOUT))
        poll = max(0.0, self._cfg_float("Sign Verify Poll Seconds", DEFAULT_SIGN_VERIFY_POLL_SECONDS))
        deadline = time.time() + timeout
        hits = 0
        fresh_seen = False
        saw_view = False
        dismissed = set()
        while True:
            self._foreground_frame()
            try:
                gate.accept(self._signin_frame_stamp())
                fresh_seen = True
            except StaleFrameError:
                view = None
            else:
                view = self._signin_read_view()
                if view is not None:
                    saw_view = True
                if view is not None and self._signin_verify(before, view, "claim"):
                    hits += 1
                    if hits >= SIGNIN_VERIFY_FRAMES:
                        return view, ""
                else:
                    hits = 0
                    # 回执未通过：先看是不是领取后的中间页（新道具展示页 /「已获得」浮层），
                    # 是就点掉再继续等；点过一次仍不出现合规回执就按超时如实失败
                    if self._signin_dismiss_post_claim_pages(dismissed):
                        deadline += REWARD_PAGE_EXTRA_SEC
            if time.time() >= deadline:
                if not fresh_seen:
                    return None, "stale_frame"
                if not saw_view:
                    return None, "after_view_missing"
                return None, "verify_failed"
            if poll > 0:
                self._safe_sleep(poll)

    def _signin_dismiss_post_claim_pages(self, dismissed):
        """点掉领取后的中间页（新道具展示页 →「已获得」浮层）；返回本次是否发了点击。

        复用同帧刚读过的 OCR 框（`_signin_last_ocr_boxes`），口径在 tasks/reward_pages.py：
        `dismissed` 记录已点过的页面种类，同一次领取里每种最多点一次；只认提示文案框且须
        唯一命中，读不到就不点。
        """
        boxes = getattr(self, "_signin_last_ocr_boxes", None)
        if not boxes:
            return False
        return self._reward_dismiss_post_claim_pages(boxes, dismissed)

    def run_signin_flow(self, context=None, *, keep_menu=False, respect_enable_flag=True):
        """活动签到主流程：返回 ModuleResult；未启用/未配置不发送任何输入。"""

        del keep_menu
        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if respect_enable_flag and not self._cfg_bool(SIGNIN_CONFIG_KEY, False):
            return self._signin_note_result(
                ModuleStatus.SKIPPED, "未启用（%s=False），跳过" % SIGNIN_CONFIG_KEY)
        journal = getattr(context, "journal", None)
        try:
            if journal is not None:
                journal.assert_clear()
            else:
                self._assert_claim_journal_clear()
        except PendingOperationError as exc:
            raise TaskDisabledException(
                "%s 请人工核对到账后清理待核验记录再运行。" % exc) from exc
        problem = self._signin_config_problem()
        if problem:
            return self._signin_note_result(
                ModuleStatus.NOT_IMPLEMENTED, "%s，未发送输入" % problem)

        self._attach_game()
        self._ensure_main_world(SIGNIN_PAGE_NAME, "signin_not_main_world")
        self._signin_open_page()
        gate = FrameGate()
        self._foreground_frame()
        try:
            gate.accept(self._signin_frame_stamp())
        except StaleFrameError:
            self._signin_leave_to_main_world()
            return self._signin_note_result(
                ModuleStatus.UNCONFIRMED, "取不到有效页面帧时间戳，未发送输入",
                returned_home=True)
        before = self._signin_read_view()
        if before is None:
            self._signin_leave_to_main_world()
            return self._signin_note_result(
                ModuleStatus.UNCONFIRMED, "活动签到页读数缺失/不完整，未发送输入",
                returned_home=True)
        action = self._signin_decide(before)
        if action in (None, "", "skip"):
            self._signin_leave_to_main_world()
            return self._signin_note_result(
                ModuleStatus.SKIPPED, "7 格签到无可领格（skip），未发送输入",
                returned_home=True)
        if action != "claim":
            self._signin_leave_to_main_world()
            return self._signin_note_result(
                ModuleStatus.UNCONFIRMED, "7 格签到状态证据不足/冲突（unknown），未发送输入",
                returned_home=True)
        point = self._signin_claim_point(before)
        if point is None:
            self._signin_leave_to_main_world()
            return self._signin_note_result(
                ModuleStatus.NOT_IMPLEMENTED,
                "页面读数未给出唯一「待领取」格坐标且未配置 Sign Claim Point，拒绝点击",
                returned_home=True)

        target_key = "signin_claim@%.4f,%.4f" % (point[0], point[1])
        token = self._begin_claim(
            SIGNIN_MODULE_ID, "claim", SIGNIN_PAGE_NAME, target_key,
            self._signin_action_effect("claim"))
        settle = self._signin_claim_settle()
        try:
            self._ensure_foreground()
            box = self._signin_ratio_box(point, "signin_claim")
            self.log_info("[活动签到] 点击唯一「待领取」格: %.4f,%.4f" % (point[0], point[1]))
            self.click(box, after_sleep=settle)
        except TaskDisabledException:
            self._mark_claim_uncertain(token, "点击「待领取」格时任务停止或输入被拒绝")
            raise
        except Exception as exc:
            self._mark_claim_uncertain(token, "点击「待领取」格过程中异常: %s" % exc)
            raise
        after, reason = self._signin_verify_two_frames(before, gate)
        if after is None:
            self._mark_claim_uncertain(token, "点击「待领取」格后未取得连续两帧合规回执: %s" % reason)
            code = "signin_stale_frame" if reason == "stale_frame" else "signin_verify_failed"
            self._fail_with_evidence(
                "活动签到：点击唯一「待领取」格后未能连续 %d 帧核对到该格变为「已领取」（%s）"
                % (SIGNIN_VERIFY_FRAMES, reason), code)
        self._confirm_claim(
            token,
            "点击唯一「待领取」格后连续 %d 帧核对：该格变为「已领取」，其余 6 格不变"
            % SIGNIN_VERIFY_FRAMES)
        self.log_info("[活动签到] 领取回执核验通过（连续 %d 帧），已清除待核验记录" % SIGNIN_VERIFY_FRAMES)
        self._signin_leave_to_main_world()
        return self._signin_result(
            ModuleStatus.COMPLETED, "claim 已执行且连续两帧回执核验通过",
            actions=1, verified_actions=1, returned_home=True)


class SignInTask(SignInFlowMixin, SignInFlowTask):
    """活动签到任务（默认关闭、任务页隐藏、evidence=LIVE_VERIFIED）。

    继承 SignInFlowTask 的骨架默认配置与规则映射接口；配置键「启用活动签到」与骨架共用，
    但类名不同（configs/SignInTask.json 独立）；2026-12-24 实机取证、2026-12-27 提权实机验收
    （见 SIGNIN_CALIBRATED_DEFAULTS 与模块 docstring），校准常量已并入默认配置。
    日常入口是一条龙「实验性日常项目 → 活动签到」；本壳只用于单跑/调试。

    骨架钩子（read_view/decide/verify/point_key_for/action_effect）与 run_module 只暴露在
    叶子类，不下沉到 SignInFlowMixin，避免与 RoamGiftFlowMixin 在一条龙 MRO 中同名遮蔽。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="活动签到",
            description="活动签到 7 格领奖",
            icon="calendar",
            group="日常",
        )
        self.default_config.update(dict(SIGNIN_EXTRA_DEFAULTS))
        self.config_description.update(dict(SIGNIN_EXTRA_DESCRIPTIONS))
        self.visible = False

    def read_view(self):
        return self._signin_read_view()

    def decide(self, view):
        return self._signin_decide(view)

    def verify(self, before, after, action):
        return self._signin_verify(before, after, action)

    def point_key_for(self, action):
        return self._signin_point_key_for(action)

    def action_effect(self, action):
        return self._signin_action_effect(action)

    def run_module(self, context=None, *, keep_menu=False):
        return self.run_signin_flow(context=context, keep_menu=keep_menu)

    def run(self):
        result = self.run_module()
        self.log_info("[活动签到] 执行结果: %s %s" % (result.status.value, result.note))
        return result
