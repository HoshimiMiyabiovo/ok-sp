"""只读核验任务：整窗 OCR / 按模块筛选巡检，不点击、不采集敏感信息。

借鉴 Xicheng-Z/ok-sp 的 ScreenReadTask.py 与 inspection.py，去掉它依赖的
qt kit/预览弹窗，改成用 ok-script 的 info_set/log 输出，符合本工程约定。

零风险点：
- 只调用 next_frame()/ocr()，不调用 click()/send_key()；
- 明确标注「观察到 ≠ 日常已完成」，OCR 文本只做展示，不推进任何状态；
- 不读 UID/昵称/充值等个人信息做判定（OCR 结果仅展示，且提示使用者注意）；
- 2026-12-17 实机：新进程/无界面跑时设备还没绑到游戏窗口，next_frame() 拿不到画面；
  现在和日常任务一样先 `_attach_game()`（切 WGC 截图目标到游戏 exe）再取帧，
  仍受「游戏内抓帧需提权会话」约束，非管理员诚实失败。

开发者只读工具（任务页隐藏，visible=False）：需要时用 MCP 调用 / 临时把 visible 置回 True；
或按模块名跑巡检收集样本，确认识别可靠后再决定要不要给对应页面补实机夹具、上自动模块。
任务页手动区当前保留「一条龙」「历练清体力」「启动游戏」「皇家骑术竞技赛」，触发区保留「自动战斗」「自动推进剧情」「自动收集线索」。
"""

import re

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase
from tasks.privacy import scrub_text
from tasks.task_ui import apply_task_ui

# 巡检模块名 → 判定该模块页面是否出现所需的 OCR 文案（全部命中才算观察到）。
# 文案来自本工程已取证页面；新页面要先补 ok_templates 夹具再往这里加。
INSPECTION_MODULES = {
    "待办事项": ("待办事项", "城中漫游"),
    "邮箱": ("领取全部", "删除已读"),
    "历练页": ("培养目标", "日常筹备", "潜质探索"),
    "ESC 菜单": ("城中大事", "待办事项"),
}


def text_pattern(text):
    """OCR 可能在字间带空格：按字符拆开、字符间允许空白，整串匹配。"""

    chars = [re.escape(char) for char in text if not char.isspace()]
    return re.compile(r"^\s*" + r"\s*".join(chars) + r"\s*$")


class ScreenReadTask(GameTaskBase):
    """整窗 OCR，只读展示识别到的文字块；不做任何点击。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="当前画面 OCR（只读）",
            description="整窗 OCR 只读识别，不点击",
            icon="scan",
            group="只读巡检",
        )
        self.default_config.update({
            "最低置信度（%）": 60,
            "同时预览截图": True,
        })
        # 开发者只读工具：不占任务页入口
        self.visible = False
        self.config_type["最低置信度（%）"] = {"min": 1, "max": 100}

    def validate_config(self, key, value):
        if key == "最低置信度（%）" and not 1 <= float(value) <= 100:
            return "置信度应在 1 到 100 之间"
        return None

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "只读抓帧/OCR 需要管理员会话（右键程序 → 以管理员身份运行）")
        self._attach_game()
        self._foreground_frame()
        frame = self.frame
        if frame is None or not getattr(frame, "size", None):
            self.log_error("没有收到画面，请检查绑定、窗口状态和截图方式。")
            return
        threshold = float(self.config.get("最低置信度（%）", 60)) / 100
        boxes = self.ocr(frame=frame, threshold=threshold, log=False)
        texts = [getattr(box, "name", str(box)) for box in boxes]
        self.info_set("识别文字块数", len(texts))
        if self.config.get("同时预览截图", True):
            self.screenshot("inspection_screen")
        # 只读展示；不把 OCR 结果写入任何状态判定。
        self.info_set("识别文字（仅供核对，观察到≠已完成）", scrub_text("\n".join(texts)) or "未识别到文字")
        self.log_info(f"只读 OCR 完成，共 {len(texts)} 个文字块；未发送任何输入。")


class DailyInspectionTask(GameTaskBase):
    """按模块名巡检：逐模块识别页面文案，只报告「观察到/未确认」，不点击。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="日常只读巡检",
            description="按模块识别页面，只读不点击",
            icon="monitor",
            group="只读巡检",
        )
        self.evidence = EvidenceLevel.OFFLINE_VERIFIED
        self.default_config.update({
            "巡检模块": ",".join(INSPECTION_MODULES),
            "最低置信度（%）": 60,
        })
        # 开发者只读工具：不占任务页入口
        self.visible = False

    def _selected_modules(self):
        raw = str(self.config.get("巡检模块") or "")
        names = [name.strip() for name in re.split(r"[,，]", raw) if name.strip()]
        return names or list(INSPECTION_MODULES)

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "只读抓帧/OCR 需要管理员会话（右键程序 → 以管理员身份运行）")
        self._attach_game()
        self._foreground_frame()
        frame = self.frame
        if frame is None or not getattr(frame, "size", None):
            self.log_error("没有收到画面，无法巡检。")
            return
        threshold = float(self.config.get("最低置信度（%）", 60)) / 100
        boxes = self.ocr(frame=frame, threshold=threshold, log=False)
        seen = set(getattr(box, "name", "") for box in boxes)
        for name in self._selected_modules():
            markers = INSPECTION_MODULES.get(name)
            if markers is None:
                self.info_set(name, "未配置该模块的判定文案，跳过")
                continue
            matched = [m for m in markers if any(text_pattern(m).search(text) for text in seen)]
            if len(matched) == len(markers):
                self.info_set(name, f"观察到（命中 {len(matched)} 个文案，仅表示页面出现，不代表日常完成）")
            else:
                self.info_set(name, f"未确认（命中 {len(matched)}/{len(markers)}，只读不点击）")
        self.log_info("只读巡检完成，未发送任何输入。")
