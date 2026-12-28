"""TapTap 国服桌面快捷方式的校验与启动请求（官方启动器路径找不到时的兜底）。

只读取并核对桌面「白银之城.url」的内容是否匹配已知 TapTap 协议，不执行快捷方式文件中
读取到的任意路径/参数；启动后登录、验证码与更新仍由使用者手动完成。
"""
import os
from pathlib import Path

TAPTAP_URL = ('taptap://taptap.com/app?app_id=754910&auto_launch=true'
              '&ch_src=desktop---&game_type=pc&platform=pc')
SHORTCUT_NAME = "白银之城.url"
MAX_SHORTCUT_BYTES = 4096


def validate_shortcut(path):
    """校验 .url 文件：仅 internet shortcut 且 URL 完全等于已核对的 TapTap 协议。"""
    file_path = Path(path)
    try:
        if not file_path.is_file() or file_path.stat().st_size > MAX_SHORTCUT_BYTES:
            return False
        data = file_path.read_bytes()
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sections = [line for line in lines if line.startswith("[")]
    urls = [line for line in lines if line.partition("=")[0].strip().lower() == "url"]
    return (lines[:1] == sections == ["[InternetShortcut]"]
            and urls == ["URL=" + TAPTAP_URL])


def desktop_directory():
    """返回当前用户桌面目录（支持被 OneDrive/组策略重定向的情况）。"""
    try:
        import ctypes
        buffer = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x10, 0, 0, buffer) == 0 and buffer.value:
            return buffer.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def desktop_shortcut_path():
    return os.path.join(desktop_directory(), SHORTCUT_NAME)


def _open_url(url):
    try:
        os.startfile(url)
        return True
    except Exception:
        return False


def request_launch(shortcut_path=None, open_url=None):
    """校验桌面快捷方式并发送一次 TapTap 启动协议；成功返回所用 URL。"""
    path = shortcut_path or desktop_shortcut_path()
    if not validate_shortcut(path):
        raise RuntimeError(f"未找到匹配的 TapTap 桌面快捷方式（{path}），请手动打开官方启动器或游戏")
    opener = open_url or _open_url
    if not opener(TAPTAP_URL):
        raise RuntimeError("TapTap 未接受启动请求，请手动打开游戏")
    return TAPTAP_URL
