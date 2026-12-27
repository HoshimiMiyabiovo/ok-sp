"""领取后的中间页处理（2026-12-27 提权实机取证）：多个领取类日常流程共用。

白银之城点「领取」后不会直接回到原页面，而是先弹 0~2 个中间页：
1. **新道具展示页**：全屏道具卡（左上「新」+ 道具名），底部「点击空白处继续」。
   仅在奖励含首次获得的道具时出现（实机：活动签到第 14 天「午间梦之谜」）；
   OCR 偶把「白」读成「自」（实机 conf 0.93），两个变体都认。
2. **「已获得」奖励浮层**：顶部「已获得」+ 中间物品与数量 + 底部「点击空白区域关闭」
   （实机：签到、漫游足迹礼盒 20 档）。

口径：只认提示文案框且须唯一命中，同一次领取里每种页面最多点一次（调用方传 `dismissed`
集合记录）；读不到就不点，交给各流程的回执超时如实失败并保留待核验账本。点掉中间页后
原页面才重新可见，回执等待按 REWARD_PAGE_EXTRA_SEC 顺延。

用法：领取类流程混入 `RewardPageMixin`，在「点后轮询回执」的循环里，读数未通过回执时调用
`_reward_dismiss_post_claim_pages(同帧 OCR 框, dismissed)`；返回 True 表示点了中间页。
邮箱 / 商城 / 侦探行令 / 阶段计划各自已有的浮层关闭逻辑保持不变（它们的回执判据不同）。
"""

REWARD_REVEAL_CONTINUE_HINTS = ("点击空白处继续", "点击空自处继续")
REWARD_OVERLAY_TEXT = "已获得"
REWARD_CLOSE_HINT = "点击空白区域关闭"
# 每点掉一个中间页，回执等待顺延的秒数（展示页/浮层各带 1~2s 动画）
REWARD_PAGE_EXTRA_SEC = 4.0
DEFAULT_CLAIM_SETTLE_SECONDS = 0.8


def reward_page_texts(boxes, norm):
    """OCR 框 → [(box, 去空白文案)]。"""
    out = []
    for box in boxes or []:
        text = norm(getattr(box, "name", ""))
        if text:
            out.append((box, text))
    return out


def find_reward_page(normalized):
    """在一帧的 [(box, 文案)] 里找中间页；返回 (提示框, 种类) 或 (None, "")。

    先认新道具展示页（它的「点击空白处继续」更具体），再认「已获得」浮层
    （须标题与关闭提示同时命中——签到/漫游页自身没有关闭提示，不会误触）。
    """
    hits = [box for box, text in normalized if text in REWARD_REVEAL_CONTINUE_HINTS]
    if len(hits) == 1:
        return hits[0], "reveal"
    titles = [box for box, text in normalized if text == REWARD_OVERLAY_TEXT]
    hints = [box for box, text in normalized if REWARD_CLOSE_HINT in text]
    if titles and len(hints) == 1:
        return hints[0], "reward"
    return None, ""


class RewardPageMixin:
    """领取后中间页处理；只依赖宿主的 OCR 框、log_info、_ensure_foreground、click、_cfg_float。"""

    reward_page_label = "领取"

    def _reward_page_settle(self):
        return max(0.0, self._cfg_float("Claim Settle Seconds", DEFAULT_CLAIM_SETTLE_SECONDS))

    def _reward_dismiss_post_claim_pages(self, boxes, dismissed):
        """点掉同帧 OCR 框里的中间页；`dismissed` 记录已点过的种类（每种最多一次）。返回是否点了。"""
        if not boxes:
            return False
        target, kind = find_reward_page(reward_page_texts(boxes, self._reward_page_norm))
        if target is None or kind in dismissed:
            return False
        dismissed.add(kind)
        self._ensure_foreground()
        name = getattr(target, "name", "")
        if kind == "reveal":
            self.log_info("[%s] 领取后出现新道具展示页，点击「%s」继续" % (self.reward_page_label, name))
        else:
            self.log_info("[%s] 领取后出现「已获得」奖励浮层，点击「%s」关闭" % (self.reward_page_label, name))
        self.click(target, after_sleep=self._reward_page_settle())
        return True

    @staticmethod
    def _reward_page_norm(text):
        return "".join(str(text or "").split())
