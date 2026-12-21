"""预览隐私遮挡：只在用户可见预览/截图上对左下 UID 区做马赛克并标注「UID 已隐藏」。

ok-script 3.0.13 的 GUI 预览/截图路径调研（离线读 `.venv/Lib/site-packages/ok` 源码）：
1. `ok/core/screenshot.py::Screenshot.to_pil_image` 在保存任务截图/诊断页截图时先对帧副本应用
   `blur_area` 与 `og.config.get("screenshot_processor")`；`ok/ui/qt/shell/diagnostics.py::capture` 与
   `ok/ui/qt/tasks/TemplateTab.py::save_template_screenshot` 也走同一 `screenshot_processor` 钩子。
   `TaskExecutor.next_frame()` 返回给识别/OCR 的 `self._frame` 不经过该钩子，因此改的只是预览副本。
2. 诊断页（`ok/ui/qt/debug/diagnosis_page.py`）展示的是 `screenshots/` 下的 PNG；任务截图已由
   `GameTaskBase.screenshot()` 经 `mask_private_frame` 涂黑身份区。
3. 实时叠加层是 `ok/ui/overlay/win32_gdi.py` 的 `Win32GdiOverlay`：支持 `draw(key, callback)` 自定义
   画笔与 `blur_area` 叠加补丁；旧 `OverlayWidget.paint_uid_cover` 只盖右下且已无调用方，没有现成的
   左下 UID 标注钩子。

因此本模块提供：
- `redact_preview_frame(frame)`：接收一帧副本，返回左下 UID 区域马赛克 + 「UID 已隐藏」标签的预览副本，
  永不修改传入的识别帧；签名与 `screenshot_processor` 兼容（单参数）。
- `install(config=None, overlay=None)`：把脱敏处理器挂到 ok 配置的 `screenshot_processor`（自动串联已有
  处理器），并可选给 `Win32GdiOverlay` 注册自定义画笔；不修改任何任务/识别逻辑。
- `redact_preview_frame_with_info` / `PreviewRedaction`：返回坐标与标签绘制结果，便于单测与取证。

接线方式（由 lead 在 `config.py` 或启动处调用，本模块不修改配置文件）：
  `from tasks.preview_privacy import install as install_preview_privacy`
  在构造完 `config` 字典后调用 `install_preview_privacy(config)`（或直接把 `config["screenshot_processor"]`
  设为 `redact_preview_frame`）；GUI 运行时若已有 overlay 再传 `overlay=...`，未实机验证。
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os

import numpy as np

from tasks.privacy import MASK_REGIONS_1080P

logger = logging.getLogger(__name__)

SCREENSHOT_PROCESSOR_KEY = "screenshot_processor"
OVERLAY_PAINTER_KEY = "uid_privacy"
UID_HIDDEN_LABEL = "UID 已隐藏"
# 与 tasks/privacy.py 的 MASK_REGIONS_1080P 对齐：第一项即左下 UID/延迟区 (0, 995, 530, 1080)。
UID_REGION_1080P = MASK_REGIONS_1080P[0]
PREVIEW_REGIONS_1080P = MASK_REGIONS_1080P
# 预览马赛克块大小比例：区域高度的 1/5（1080p 下约 17px 方块）。
MOSAIC_DIVISIONS = 5


@dataclass(frozen=True)
class PreviewRedaction:
    """一次预览脱敏的结果；frame 是副本，label_rect/masked_rects 均为 (x1, y1, x2, y2)。"""

    frame: object
    label: str = UID_HIDDEN_LABEL
    label_rect: tuple = ()
    masked_rects: tuple = ()
    label_drawn: bool = False
    mosaic: bool = True


@dataclass(frozen=True)
class InstallResult:
    """`install()` 的结果；previous 是安装前的 screenshot_processor（可为 None）。"""

    installed: bool
    chained: bool
    previous: object = None
    overlay_installed: bool = False
    message: str = ""


def _scale_region(width, height, region):
    """把 1080p 基准区域等比映射到当前帧（与 privacy.mask_private_frame 同一取整口径）。"""
    left, top, right, bottom = region
    x1 = max(0, min(width, left * width // 1920))
    y1 = max(0, min(height, top * height // 1080))
    x2 = max(x1, min(width, (right * width + 1919) // 1920))
    y2 = max(y1, min(height, (bottom * height + 1079) // 1080))
    return x1, y1, x2, y2


def _mosaic_rect(image, x1, y1, x2, y2):
    """把 image[y1:y2, x1:x2] 原地替换为块平均马赛克（支持灰度 / BGR / BGRA）。"""
    region = image[y1:y2, x1:x2]
    height, width = region.shape[:2]
    if height <= 0 or width <= 0:
        return
    block = max(4, int(round(max(1, height) / MOSAIC_DIVISIONS)))
    block = max(1, min(block, max(1, min(height, width) // 2) or 1))
    rows, cols = height // block, width // block
    if rows < 1 or cols < 1:
        mean = region.reshape(-1, region.shape[2]).mean(axis=0) if region.ndim == 3 else region.mean()
        region[...] = np.asarray(mean, dtype=region.dtype)
        return
    body = region[:rows * block, :cols * block]
    if region.ndim == 3:
        channels = region.shape[2]
        blocks = body.reshape(rows, block, cols, block, channels).mean(axis=(1, 3))
        up = np.repeat(np.repeat(blocks, block, axis=0), block, axis=1)
    else:
        blocks = body.reshape(rows, block, cols, block).mean(axis=(1, 3))
        up = np.repeat(np.repeat(blocks, block, axis=0), block, axis=1)
    region[:rows * block, :cols * block] = up.astype(region.dtype)
    if rows * block < height:
        region[rows * block:, :] = region[rows * block - 1:rows * block, :]
    if cols * block < width:
        region[:, cols * block:] = region[:, cols * block - 1:cols * block]


def _fill_rect(image, x1, y1, x2, y2, value=18):
    """原地填一块不透明深色底（BGRA 同时把 alpha 置 255）。"""
    if image.ndim == 2:
        image[y1:y2, x1:x2] = value
        return
    image[y1:y2, x1:x2, :3] = value
    if image.shape[2] == 4:
        image[y1:y2, x1:x2, 3] = 255


def label_font_path():
    """查找可渲染中文的字体（只用 WINDIR 环境变量拼接，不写本机绝对路径）；找不到返回 None。"""
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or ""
    if not windir:
        return None
    fonts_dir = os.path.join(windir, "Fonts")
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "msjh.ttc"):
        path = os.path.join(fonts_dir, name)
        if os.path.isfile(path):
            return path
    return None


def _load_label_font(size):
    try:
        from PIL import ImageFont
    except Exception:
        return None
    path = label_font_path()
    if path:
        try:
            return ImageFont.truetype(path, max(8, int(size)))
        except Exception as exc:
            logger.debug("加载标签字体失败: %s", exc)
    try:
        return ImageFont.load_default(max(8, int(size)))
    except Exception:
        return None


def _default_label_renderer(image, label, rect):
    """在预览副本的 rect 上画深色标签底并写「UID 已隐藏」；返回是否成功渲染文字。"""
    x1, y1, x2, y2 = rect
    if x2 <= x1 or y2 <= y1:
        return False
    _fill_rect(image, x1, y1, x2, y2, 18)
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return False
    font = _load_label_font(max(10, int((y2 - y1) * 0.72)))
    if font is None:
        return False
    try:
        if image.ndim == 2:
            canvas = Image.fromarray(image, mode="L")
            color = 240
        else:
            rgb = np.ascontiguousarray(image[:, :, :3][:, :, ::-1])
            canvas = Image.fromarray(rgb, mode="RGB")
            color = (240, 240, 240)
        draw = ImageDraw.Draw(canvas)
        bbox = draw.textbbox((0, 0), label, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        tx = x1 + max(2, (x2 - x1 - text_w) // 2)
        ty = y1 + max(1, (y2 - y1 - text_h) // 2 - bbox[1])
        draw.text((tx, ty), label, font=font, fill=color)
        rendered = np.asarray(canvas)
        if image.ndim == 2:
            image[:, :] = rendered
        else:
            image[:, :, :3] = rendered[:, :, ::-1]
            if image.shape[2] == 4:
                image[:, :, 3] = 255
        return True
    except Exception as exc:
        logger.debug("绘制预览标签失败（只保留底色）: %s", exc)
        return False


def redact_preview_frame_with_info(frame, *, regions=PREVIEW_REGIONS_1080P,
                                  label=UID_HIDDEN_LABEL, mosaic=True, label_renderer=None):
    """返回预览脱敏副本与元信息；输入帧（识别帧）绝不被修改。"""
    if frame is None:
        return PreviewRedaction(None, label=label, mosaic=mosaic)
    if not isinstance(frame, np.ndarray) or frame.size == 0 or frame.ndim not in (2, 3):
        return PreviewRedaction(frame, label=label, mosaic=mosaic)
    result = np.array(frame, copy=True)
    height, width = result.shape[:2]
    rects = []
    for region in regions or ():
        x1, y1, x2, y2 = _scale_region(width, height, region)
        if x2 <= x1 or y2 <= y1:
            continue
        rects.append((x1, y1, x2, y2))
        if mosaic:
            _mosaic_rect(result, x1, y1, x2, y2)
        else:
            _fill_rect(result, x1, y1, x2, y2, 0)
    label_rect = ()
    label_drawn = False
    if rects:
        x1, y1, x2, y2 = rects[0]
        region_h, region_w = y2 - y1, x2 - x1
        font_size = max(10, int(round(region_h * 0.34)))
        band_h = min(region_h, font_size + 8)
        band_w = min(region_w, max(font_size * 6, region_w // 2))
        lx1 = x1 + max(2, font_size // 6)
        ly1 = y1 + max(2, (region_h - band_h) // 2)
        lx2 = min(x2, lx1 + band_w)
        ly2 = min(y2, ly1 + band_h)
        if lx2 > lx1 and ly2 > ly1:
            label_rect = (lx1, ly1, lx2, ly2)
            renderer = label_renderer or _default_label_renderer
            try:
                label_drawn = bool(renderer(result, label, label_rect))
            except Exception as exc:
                logger.warning("预览标签绘制失败（忽略）: %s", exc)
                label_drawn = False
    return PreviewRedaction(
        frame=result, label=label, label_rect=label_rect, masked_rects=tuple(rects),
        label_drawn=label_drawn, mosaic=bool(mosaic))


def redact_preview_frame(frame, **kwargs):
    """screenshot_processor 兼容入口：返回脱敏预览副本；原帧不变。"""
    return redact_preview_frame_with_info(frame, **kwargs).frame


def make_chained_processor(previous=None, *, redactor=redact_preview_frame):
    """把已有 screenshot_processor 串在预览脱敏前面；对原本帧先 copy 再处理。"""

    def process(frame):
        if frame is None:
            return None
        working = frame
        if callable(previous):
            source = frame.copy() if isinstance(frame, np.ndarray) else frame
            working = previous(source)
        if working is None:
            return None
        return redactor(working)

    process._preview_privacy_installed = True
    process._preview_previous = previous if callable(previous) else None
    return process


def resolve_config():
    """尝试拿 ok 运行时配置字典；配置尚未初始化时返回 None（不抛异常）。"""
    try:
        from ok import og
    except Exception:
        return None
    for holder in (og, getattr(og, "app", None)):
        if holder is None:
            continue
        config = getattr(holder, "config", None)
        if config is not None and hasattr(config, "get") and hasattr(config, "__setitem__"):
            return config
    return None


def resolve_overlay():
    """尝试拿当前 ok 叠加层对象（有 draw 方法才返回）；没有则返回 None。"""
    try:
        from ok import og
    except Exception:
        return None
    for holder in (getattr(og, "app", None), og, getattr(og, "headless_app", None)):
        if holder is None:
            continue
        overlay = getattr(holder, "overlay_window", None)
        if overlay is not None and callable(getattr(overlay, "draw", None)):
            return overlay
    return None


def overlay_uid_painter(canvas, overlay=None):
    """Win32GdiOverlay 自定义画笔：在左下 UID 区画不透明深色块并写标签（离线实现，未实机验证）。

    只影响叠加层绘制内存 DC，不触碰抓帧/识别帧；非 Windows / 缺 hdc 时安全返回 False。
    """
    try:
        if os.name != "nt":
            return False
        hdc = getattr(canvas, "hdc", None)
        if not hdc:
            return False
        ratio = float(getattr(canvas, "ratio", 1.0) or 1.0)
        phys_w = int(getattr(overlay, "_width", 0) or 0) if overlay is not None else 0
        phys_h = int(getattr(overlay, "_height", 0) or 0) if overlay is not None else 0
        if phys_w <= 0 or phys_h <= 0:
            phys_w, phys_h = int(round(1920 * ratio)), int(round(1080 * ratio))
        left, top, right, bottom = _scale_region(phys_w, phys_h, UID_REGION_1080P)
        if right <= left or bottom <= top:
            return False
        import ctypes
        gdi32 = ctypes.windll.gdi32
        gdi32.CreateSolidBrush.argtypes = [ctypes.c_uint32]
        gdi32.CreateSolidBrush.restype = ctypes.c_void_p
        gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi32.SelectObject.restype = ctypes.c_void_p
        gdi32.GetStockObject.argtypes = [ctypes.c_int]
        gdi32.GetStockObject.restype = ctypes.c_void_p
        gdi32.Rectangle.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.Rectangle.restype = ctypes.c_int
        gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        gdi32.DeleteObject.restype = ctypes.c_int
        # 覆盖层把非零 RGB 像素视为不透明；COLORREF 0x00141414 为深灰而非纯黑。
        brush = gdi32.CreateSolidBrush(0x00141414)
        old_brush = gdi32.SelectObject(hdc, brush)
        old_pen = gdi32.SelectObject(hdc, gdi32.GetStockObject(8))  # NULL_PEN
        gdi32.Rectangle(hdc, int(left), int(top), int(right), int(bottom))
        gdi32.SelectObject(hdc, old_brush)
        gdi32.SelectObject(hdc, old_pen)
        gdi32.DeleteObject(brush)
        text = getattr(canvas, "text", None)
        if callable(text):
            text(left / ratio + 6, top / ratio + 4, UID_HIDDEN_LABEL, color=(240, 240, 240))
        return True
    except Exception as exc:
        logger.warning("overlay UID 遮挡绘制失败（忽略）: %s", exc)
        return False


def install_overlay_hook(overlay, *, key=OVERLAY_PAINTER_KEY):
    """给 Win32GdiOverlay 注册常驻自定义画笔；失败只记日志返回 False。"""
    if overlay is None or not callable(getattr(overlay, "draw", None)):
        return False
    try:
        overlay.draw(key, overlay_uid_painter, duration=None)
        return True
    except Exception as exc:
        logger.warning("注册 overlay UID 遮挡画笔失败（忽略）: %s", exc)
        return False


def remove_overlay_hook(overlay, *, key=OVERLAY_PAINTER_KEY):
    """移除已注册的 overlay 画笔；不存在/失败返回 False。"""
    clear = getattr(overlay, "clear_draw", None)
    if not callable(clear):
        return False
    try:
        clear(key)
        return True
    except Exception:
        return False


def install(config=None, overlay=None, *, redactor=redact_preview_frame):
    """把预览 UID 遮挡挂进 ok 配置（`screenshot_processor`）并可选注册 overlay 画笔。

    `config` 可显式传入 `config.py` 的配置字典；省略时尝试取 `og.config`。
    重复调用幂等；已有 `screenshot_processor` 会被保留并串联在前面。
    """
    cfg = config if config is not None else resolve_config()
    overlay_obj = overlay if overlay is not None else resolve_overlay()
    overlay_installed = install_overlay_hook(overlay_obj) if overlay_obj is not None else False
    if cfg is None:
        return InstallResult(False, False, None, overlay_installed, "ok 配置尚未初始化，未安装 screenshot_processor")
    existing = cfg.get(SCREENSHOT_PROCESSOR_KEY)
    if callable(existing) and getattr(existing, "_preview_privacy_installed", False):
        return InstallResult(True, True, getattr(existing, "_preview_previous", None),
                             overlay_installed, "已安装（幂等跳过重复串联）")
    previous = existing if callable(existing) else None
    wrapper = make_chained_processor(previous, redactor=redactor)
    try:
        cfg[SCREENSHOT_PROCESSOR_KEY] = wrapper
    except Exception as exc:
        return InstallResult(False, bool(previous), previous, overlay_installed,
                             "写入 %s 失败: %s" % (SCREENSHOT_PROCESSOR_KEY, type(exc).__name__))
    return InstallResult(
        True, bool(previous), previous, overlay_installed,
        "%s 已安装%s" % (SCREENSHOT_PROCESSOR_KEY, "（已串联原处理器）" if previous else ""))


__all__ = [
    "MOSAIC_DIVISIONS", "OVERLAY_PAINTER_KEY", "PREVIEW_REGIONS_1080P", "SCREENSHOT_PROCESSOR_KEY",
    "UID_HIDDEN_LABEL", "UID_REGION_1080P", "InstallResult", "PreviewRedaction",
    "install", "install_overlay_hook", "label_font_path", "make_chained_processor",
    "overlay_uid_painter", "redact_preview_frame", "redact_preview_frame_with_info",
    "remove_overlay_hook", "resolve_config", "resolve_overlay",
]
