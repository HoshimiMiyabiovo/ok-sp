"""隐私脱敏：保存/展示副本遮住身份区，OCR 文本写盘前替换 UID/长数字。

参考 Xicheng-Z/ok-sp 的 vision.private_screenshot、yiboTvT/ok-spa 的 screenshot_diagnostic
与 Gloaming02/silverpalace-auto 的 privacy.py。只处理保存/展示副本，识别用原始帧不变。
"""
import re

import numpy as np

# 1080p 基准区域（左, 上, 右, 下），按帧实际尺寸等比映射。只遮身份信息实际出现的区域，
# 口径对齐入库夹具（ok_templates）自身涂黑过的地方：
# - 左下 UID/延迟条 (0, 995, 530, 1080)：主世界/各页夹具通用；
# - 左上头像/昵称框：esc_menu_mail.png 涂黑 (390,58,260,277)、mall_esc_menu.png 涂黑
#   (400,145,245,175)，并集外扩几像素得 (385, 52, 655, 340)。
# 2026-12-21：原先左上整块 (0,0,824,336) 与右上整条 (1430,0,1920,117) 被无差别涂黑，
# 把主世界 HUD 的判据键位（左上 H 键 (322,40)、右上 Alt 键 (1811,91)）也盖掉了：
# 识别/OCR 本就用未遮罩原帧不受影响，但保存的失败取证截图上 HUD 判据位置变黑块，
# 排查时误判「UI 改版」，故收窄到上述真实身份区。
MASK_REGIONS_1080P = (
    (0, 995, 530, 1080),
    (385, 52, 655, 340),
)

# OCR 会把 UID 读成 U丨D / 引D / JID 等；长数字（8 位以上）也按身份号码处理。
# 分数/价格/日期等正常读数不会达到 8 位。
_UID_LABEL = re.compile(r"(?i)(?:UID|U[丨|lI1]D|[引J][I1l]?D)\s*[:：]?\s*\S*")
_LONG_DIGITS = re.compile(r"\d{8,}")


def mask_private_frame(frame, regions=MASK_REGIONS_1080P):
    """返回遮住身份区的帧副本；原帧不修改，识别逻辑继续用原帧。"""
    if frame is None:
        return None
    masked = np.array(frame, copy=True)
    if masked.size == 0 or masked.ndim not in (2, 3):
        return masked
    height, width = masked.shape[:2]
    if height <= 0 or width <= 0:
        return masked
    for left, top, right, bottom in regions:
        x1 = max(0, min(width, left * width // 1920))
        y1 = max(0, min(height, top * height // 1080))
        x2 = max(x1, min(width, (right * width + 1919) // 1920))
        y2 = max(y1, min(height, (bottom * height + 1079) // 1080))
        if x2 <= x1 or y2 <= y1:
            continue
        masked[y1:y2, x1:x2] = 0
        if masked.ndim == 3 and masked.shape[2] == 4:
            masked[y1:y2, x1:x2, 3] = 255
    return masked


def scrub_text(text):
    """把 OCR 文本里的 UID 标签值和 8 位以上长数字替换成占位符。"""
    if text is None:
        return ""
    value = _UID_LABEL.sub("UID:****", str(text))
    return _LONG_DIGITS.sub("<id>", value)
