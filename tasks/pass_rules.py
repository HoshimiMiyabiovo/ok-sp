"""侦探行令页签的判定规则（像素度量 + 纯逻辑，离线可测）。

实机取证（2026-12-19 使用者两张 1919x1079 截图，脱敏夹具
`ok_templates/pass_tabs_chron.png` / `pass_tabs_track.png`，只裁了顶部页签条）：
侦探行令顶部图标行固定为 `[Q] 奖章(行录) 书页星(纪事) 纸笔(未取证) [E]`，
**被选中的页签外面套一圈金环**，两张截图上三个图标的中心完全一致：

    奖章(行录) x=0.4161 / 书页星(纪事) x=0.4630 / 纸笔 x=0.5120，y=0.0589

金环判据实测（半宽取屏宽 2%，即 1919 图上 38px 见方，按比例换算）：

    选中页签 0.2194 / 0.2296；未选中 0.0000 / 0.0145（未选中的奖章底色偏暖，留余量）

所以阈值 0.08 且必须领先第二名 0.05 才认；两个高分或全部低分都返回 ""（未知），
由上层重试/取证，不靠猜。帧格式按工程口径当 BGR（ok-script / cv2），
蓝色通道下标因此是 0；夹具是 PIL 读出的 RGB，下标 2，两条路径都在 tests/test_pass.py 里测。

只判定，不点击；点击由 tasks/detective_pass.py 负责。
"""

import numpy as np

# 三个页签的标识：行录（等级奖励轨道）/ 纪事（当日记事等任务）/ 纸笔（未取证，不点）
TRACK = "track"
CHRON = "chron"
BOOK = "book"

# 页签中心比例（1919x1079 实机截图实测），顺序同画面从左到右
TAB_RATIO = {
    TRACK: (0.4161, 0.0589),
    CHRON: (0.4630, 0.0589),
    BOOK: (0.5120, 0.0589),
}

# 金环取样方框的半宽（相对屏幕宽度）= 2%
TAB_SAMPLE_HALF_RATIO = 0.020
GOLD_THRESHOLD = 0.08
GOLD_MARGIN = 0.05

# 游戏帧（ok-script/cv2）是 BGR；PIL 夹具是 RGB
BGR_BLUE_INDEX = 0
RGB_BLUE_INDEX = 2


def tab_centers(width, height, tab_ratio=None):
    """把页签比例换算成像素中心：{页签: (x, y)}。"""

    ratio = TAB_RATIO if tab_ratio is None else tab_ratio
    return {name: (int(rx * width), int(ry * height)) for name, (rx, ry) in ratio.items()}


def gold_ratio(pixels, center, half, blue_index=BGR_BLUE_INDEX):
    """取 center 周围 (2*half)^2 的方框，返回「金色像素」占比。

    金色 = 最亮通道 >120、最亮与最暗差 >40、且蓝色通道是最暗的那个通道；
    这样中性白字/灰色未选中图标都被排除（实测未选中 0.0000~0.0145）。
    """

    if pixels is None or getattr(pixels, "ndim", 0) < 3:
        return 0.0
    height, width, _ = pixels.shape
    half = max(1, int(half))
    x, y = int(center[0]), int(center[1])
    x0, x1 = max(0, x - half), min(width, x + half)
    y0, y1 = max(0, y - half), min(height, y + half)
    if x0 >= x1 or y0 >= y1:
        return 0.0
    patch = pixels[y0:y1, x0:x1, :3].astype(np.int16)
    brightest = patch.max(axis=2)
    darkest = patch.min(axis=2)
    blue = patch[:, :, blue_index]
    gold = (brightest > 120) & ((brightest - darkest) > 40) & (blue == darkest)
    return float(gold.mean())


def tab_gold_scores(frame, blue_index=BGR_BLUE_INDEX, half_ratio=TAB_SAMPLE_HALF_RATIO,
                    tab_ratio=None):
    """整帧 → {页签: 金环占比}；帧不可用时返回 {}。"""

    if frame is None or getattr(frame, "ndim", 0) < 3:
        return {}
    height, width = frame.shape[0], frame.shape[1]
    half = max(1, int(half_ratio * width))
    return {
        name: gold_ratio(frame, center, half, blue_index=blue_index)
        for name, center in tab_centers(width, height, tab_ratio).items()
    }


def active_tab(scores, threshold=GOLD_THRESHOLD, margin=GOLD_MARGIN):
    """由金环占比判定当前页签：唯一高分才返回页签名，否则 ""（未知，交上层重试/取证）。"""

    if not scores:
        return ""
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    top_name, top_score = ordered[0]
    second_score = ordered[1][1] if len(ordered) > 1 else 0.0
    if top_score >= threshold and (top_score - second_score) >= margin:
        return top_name
    return ""
