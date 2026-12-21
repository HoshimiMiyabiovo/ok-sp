"""诊断包导出：manifest + 日志尾部 + 脱敏配置 + 环境信息（默认不含截图）。

用途：用户反馈问题时一键导出可分享的 ZIP，同时避免泄露隐私。硬性口径：
- 本机绝对路径（Windows 盘符路径、UNC、file://、/Users|/home|/root）一律替换为 <local-path>；
- token / password / secret / CDK / cookie / session / webhook / 手机号 / UID / 邮箱等一律脱敏；
- 配置 JSON 损坏不崩：记为 `_parse_error` 并附带脱敏后的预览，manifest 标注 errors；
- 日志只取尾部，默认上限 2 MiB（`LOG_TAIL_LIMIT`），截断时加标记并保证归档体积不超过上限；
- 截图默认不打包（`include_screenshots=False`）；显式开启时也先经 `preview_privacy.redact_preview_frame`
  做 UID 马赛克，不直接塞原图；
- 支持函数调用 `export_diagnostics(...)` 与命令行 `tools/export_diagnostics.py`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import tempfile
import zipfile

from tasks.privacy import scrub_text as _scrub_uid_text

MANIFEST_NAME = "manifest.json"
LOG_ENTRY_NAME = "assistant.log"
LOG_TAIL_LIMIT = 2 * 1024 * 1024
MAX_CONFIG_BYTES = 1024 * 1024
MAX_CONFIG_PREVIEW = 1200
MAX_RECENT_OPS_BYTES = 256 * 1024
SCREENSHOT_LIMIT = 5
SCREENSHOT_MAX_BYTES = 8 * 1024 * 1024
DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent

# ---------- 脱敏规则 ----------
# 私钥块：拆开写避免仓库卫生检查把正则源码当成真实私钥头。
_PRIVATE_KEY_RE = re.compile(
    "-----BE" + "GIN [A-Z0-9 ]*PRIV" + "ATE KEY" + r"(?: BLOCK)?" + "-----"
    r".*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.DOTALL)
_FILE_URI_RE = re.compile(r"(?i)\bfile://[^\s\"'<>]+")
_URL_USERINFO_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^/\s:@]+)(?::([^/\s@]*))?@")
_TOKEN_RES = (
    re.compile(r"(?i)\bgh[pousr]_[A-Za-z0-9_]{8,}\b"),
    re.compile(r"(?i)\bgithub_pat_[A-Za-z0-9_]{8,}\b"),
    re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
)
_AUTH_HEADER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_SECRET_KEY_WORDS = (
    r"access[_-]?token|refresh[_-]?token|auth[_-]?token|client[_-]?secret|secret[_-]?key|"
    r"token|password|passwd|passphrase|pwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"cookie|session(?:[_-]?id)?|authorization|webhook(?:[_-]?url)?|cdk"
)
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)(?P<kq>[\"']?)(?P<key>" + _SECRET_KEY_WORDS + r")(?P=kq)"
    r"(?P<sep>\s*[:=：]\s*)"
    r"(?:(?P<vq>[\"'])(?P<qval>.*?)(?P=vq)|(?P<uval>[^\s\"',;&}\]]+))")
_CDK_LABEL_RE = re.compile(r"(?i)\b(cdk)(\s+)([A-Za-z0-9][A-Za-z0-9_-]{3,})")
_CN_SECRET_RE = re.compile(
    r"(密码|口令|令牌|密钥|验证码|卡密|手机号|手机号码|账号|帐号)\s*[:：=]\s*[^\s，,;；]+")
_QUOTED_WIN_PATH_RE = re.compile(
    r"(?P<q>[\"'])(?P<path>[A-Za-z]:[\\/][^\"'\r\n]*)(?P=q)")
_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s\"'<>|,;]*")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+\\[^\s\"'<>|,;]*")
_HOME_POSIX_RE = re.compile(
    r"(?<![A-Za-z0-9_.:/])/(?:Users|home|root|tmp|var|opt|mnt|etc|srv)/[^\s\"'<>|,;]*")
_EMAIL_RE = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d{4}){2}(?!\d)")
_LANDLINE_RE = re.compile(r"(?<![\d-])0\d{2,3}-\d{7,8}(?!\d)")

_SENSITIVE_KEY_EXACT = {
    "token", "password", "passwd", "pwd", "passphrase", "secret", "cdk", "cookie",
    "session", "sessionid", "session_id", "authorization", "auth", "phone", "mobile",
    "telephone", "uid", "userid", "user_id", "account", "username", "email", "webhook",
    "webhookurl", "webhook_url", "credential", "credentials", "signature", "license",
    "serial", "key", "apikey", "api_key", "accesskey", "access_key", "privatekey",
    "private_key", "nickname", "nick_name",
}
_SENSITIVE_KEY_WORDS = (
    "password", "passwd", "passphrase", "secret", "token", "cdk", "cookie", "session",
    "authorization", "webhook", "credential", "private_key", "privatekey", "api_key",
    "apikey", "access_key", "accesskey", "nickname", "手机", "密码", "口令", "令牌",
    "密钥", "卡密", "验证码", "账号", "帐号", "昵称",
)
_SENSITIVE_KEY_TOKENS = {
    "token", "password", "passwd", "pwd", "secret", "cdk", "cookie", "session", "auth",
    "authorization", "phone", "mobile", "telephone", "uid", "userid", "account",
    "username", "email", "webhook", "credential", "credentials", "nickname", "signature",
}


def _replace_secret_assign(match):
    prefix = match.group("kq") + match.group("key") + match.group("kq") + match.group("sep")
    if match.group("vq"):
        quote = match.group("vq")
        return prefix + quote + "<redacted>" + quote
    return prefix + "<redacted>"


def is_sensitive_key(key):
    """判断配置键名是否属于凭据/隐私字段（保留 Combat Hotkey 等正常键）。"""
    if key is None:
        return False
    normalized = re.sub(r"[\s\-]+", "_", str(key).strip().lower())
    if not normalized:
        return False
    if normalized in _SENSITIVE_KEY_EXACT:
        return True
    if any(word in normalized for word in _SENSITIVE_KEY_WORDS):
        return True
    return any(tok in _SENSITIVE_KEY_TOKENS for tok in normalized.split("_"))


def scrub_sensitive_text(text):
    """脱敏任意文本（路径/凭据/手机号/邮箱/UID）；返回新字符串，不做原地修改。"""
    if text is None:
        return ""
    value = str(text)
    value = _PRIVATE_KEY_RE.sub("<private-key>", value)
    value = _FILE_URI_RE.sub("file://<local-path>", value)
    value = _URL_USERINFO_RE.sub(r"\1<redacted>@", value)
    for pattern in _TOKEN_RES:
        value = pattern.sub("<token>", value)
    value = _AUTH_HEADER_RE.sub(r"\1 <redacted>", value)
    value = _SECRET_ASSIGN_RE.sub(_replace_secret_assign, value)
    value = _CDK_LABEL_RE.sub(r"\1\2<redacted>", value)
    value = _CN_SECRET_RE.sub(r"\1:<redacted>", value)
    value = _QUOTED_WIN_PATH_RE.sub(r"\g<q><local-path>\g<q>", value)
    value = _WIN_PATH_RE.sub("<local-path>", value)
    value = _UNC_PATH_RE.sub("<local-path>", value)
    value = _HOME_POSIX_RE.sub("<local-path>", value)
    value = _EMAIL_RE.sub("<email>", value)
    value = _PHONE_RE.sub("<phone>", value)
    value = _LANDLINE_RE.sub("<phone>", value)
    return _scrub_uid_text(value)


def scrub_sensitive_data(value, key=None):
    """递归脱敏 JSON 结构；敏感键直接替换为 <redacted>；8 位以上整数按 ID 处理。"""
    if key is not None and is_sensitive_key(key):
        return "<redacted>"
    if isinstance(value, dict):
        return {scrub_sensitive_text(str(k)): scrub_sensitive_data(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub_sensitive_data(item) for item in value]
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return scrub_sensitive_text(value)
    if isinstance(value, int):
        if len(str(abs(value))) >= 8:
            return "<id>"
        return value
    if isinstance(value, float):
        return value
    return scrub_sensitive_text(str(value))


def _ok_script_version():
    try:
        from importlib import metadata
    except Exception:
        return "unknown"
    for name in ("ok-script", "ok_script", "ok"):
        try:
            version = metadata.version(name)
        except Exception:
            continue
        if version:
            return str(version)
    return "unknown"


def _app_version(repo_root):
    try:
        text = (Path(repo_root) / "config.py").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "unknown"
    match = re.search(r"(?m)^version\s*=\s*[\"']([^\"']+)[\"']", text)
    return match.group(1) if match else "unknown"


def collect_environment(repo_root=None):
    """收集可分享的环境信息（不含用户名、主机名、绝对路径）。"""
    env = {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "cpu_count": os.cpu_count(),
        "ok_script_version": _ok_script_version(),
        "app_version": _app_version(repo_root or DEFAULT_REPO_ROOT),
    }
    try:
        import psutil
        env["memory_total_gb"] = round(psutil.virtual_memory().total / float(1024 ** 3), 1)
    except Exception:
        pass
    try:
        import cv2
        env["opencv_version"] = str(getattr(cv2, "__version__", "unknown"))
    except Exception:
        pass
    return scrub_sensitive_data(env)


def load_sanitized_config(path, *, max_bytes=MAX_CONFIG_BYTES, preview_bytes=MAX_CONFIG_PREVIEW):
    """读取并脱敏单个配置 JSON；返回 (data, error)。损坏/过大不抛异常。"""
    path = Path(path)
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return {"_parse_error": type(exc).__name__}, "read_error:%s" % type(exc).__name__
    if len(raw_bytes) > max_bytes:
        preview = raw_bytes[:preview_bytes].decode("utf-8", errors="replace")
        return {"_parse_error": "too_large", "_raw_preview": scrub_sensitive_text(preview)}, "too_large"
    raw = raw_bytes.decode("utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except Exception as exc:
        return {
            "_parse_error": type(exc).__name__,
            "_raw_preview": scrub_sensitive_text(raw[:preview_bytes]),
        }, "parse_error:%s" % type(exc).__name__
    return scrub_sensitive_data(data), None


def sanitize_config_file(path, **kwargs):
    """只返回脱敏后的配置数据（损坏时带 `_parse_error` 的对象）。"""
    return load_sanitized_config(path, **kwargs)[0]


def select_log_file(logs_dir=None, explicit=None):
    """选日志：显式路径优先；否则 logs/assistant.log → logs/ok-script.log → 最新日期日志。"""
    if explicit is not None:
        path = Path(explicit)
        return path if path.is_file() else None
    folder = Path(logs_dir) if logs_dir is not None else DEFAULT_REPO_ROOT / "logs"
    if not folder.is_dir():
        return None
    for name in ("assistant.log", "ok-script.log"):
        candidate = folder / name
        if candidate.is_file():
            return candidate
    dated = [p for p in folder.glob("ok-script.*.log") if p.is_file()]
    if not dated:
        return None
    try:
        return max(dated, key=lambda p: p.stat().st_mtime)
    except OSError:
        return sorted(dated)[-1]


def _trim_utf8_tail(data, keep):
    if keep <= 0:
        return b""
    body = data[-keep:]
    for skip in range(min(4, len(body))):
        try:
            body[skip:].decode("utf-8")
            return body[skip:]
        except UnicodeDecodeError:
            continue
    return body.decode("utf-8", errors="ignore").encode("utf-8")[:keep]


def read_log_tail(path, limit=LOG_TAIL_LIMIT):
    """读取并脱敏日志尾部；返回 (bytes, original_bytes, truncated)，保证 bytes ≤ limit。"""
    limit = int(limit)
    if limit < 1:
        raise ValueError("limit must be >= 1")
    path = Path(path)
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        original = handle.tell()
        start = max(0, original - limit)
        handle.seek(start)
        raw = handle.read()
    text = scrub_sensitive_text(raw.decode("utf-8", errors="replace"))
    data = text.encode("utf-8", errors="replace")
    if len(data) > limit:
        data = _trim_utf8_tail(data, limit)
    truncated = start > 0
    if truncated:
        marker = ("[... 日志已截断，仅保留末尾 %d 字节 ...]\n" % limit).encode("utf-8")
        if len(marker) > limit:
            marker = marker[:limit]
        body = _trim_utf8_tail(data, max(0, limit - len(marker)))
        data = marker + body
    return data, original, truncated


@dataclass
class DiagnosticsResult:
    """导出结果：zip 路径、大小、条目名与脱敏后的 manifest 副本。"""

    path: str
    size_bytes: int
    entries: tuple = ()
    manifest: dict = field(default_factory=dict)
    warnings: tuple = ()


def _format_created_at(now):
    if now is None:
        stamp = datetime.now().astimezone()
        return stamp.isoformat(timespec="seconds"), stamp.strftime("%Y%m%d-%H%M%S")
    if isinstance(now, datetime):
        stamp = now
        return stamp.isoformat(timespec="seconds"), stamp.strftime("%Y%m%d-%H%M%S")
    text = str(now)
    digits = re.sub(r"\D", "", text)[:14]
    return text, digits or "diagnostics"


def _safe_screenshot_name(index, path):
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(path).stem).strip("._") or "shot"
    return "screenshots/%02d_%s.png" % (index, stem[:50])


def _collect_screenshots(folder, warnings):
    folder = Path(folder)
    if not folder.is_dir():
        warnings.append("截图目录不存在，未包含截图")
        return {}
    suffixes = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in suffixes]
    if not files:
        return {}
    try:
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        files.sort()
    collected = {}
    try:
        import cv2
        import numpy as np
        from tasks.preview_privacy import redact_preview_frame
    except Exception as exc:
        warnings.append("截图脱敏组件不可用，未包含截图: %s" % type(exc).__name__)
        return {}
    for path in files[:SCREENSHOT_LIMIT]:
        try:
            if path.stat().st_size > SCREENSHOT_MAX_BYTES:
                warnings.append("跳过大截图: %s" % path.name)
                continue
            raw = np.frombuffer(path.read_bytes(), dtype=np.uint8)
            image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
            if image is None:
                warnings.append("截图解码失败: %s" % path.name)
                continue
            redacted = redact_preview_frame(image)
            ok, encoded = cv2.imencode(".png", redacted)
            if not ok:
                warnings.append("截图编码失败: %s" % path.name)
                continue
            collected[_safe_screenshot_name(len(collected) + 1, path)] = encoded.tobytes()
        except Exception as exc:
            warnings.append("截图处理失败: %s (%s)" % (path.name, type(exc).__name__))
    return collected


def export_diagnostics(output_path=None, *, repo_root=None, log_path=None, config_dir=None,
                       include_screenshots=False, screenshots_dir=None, recent_operations=None,
                       log_tail_limit=LOG_TAIL_LIMIT, now=None):
    """导出诊断包 ZIP，返回 `DiagnosticsResult`。

    `recent_operations` 可传字符串或字符串列表（可选，写入 `recent_operations.txt` 并脱敏）。
    `include_screenshots` 默认 False；显式开启时也只写入经预览 UID 脱敏后的截图。
    """
    root = Path(repo_root).resolve() if repo_root is not None else DEFAULT_REPO_ROOT
    folder = Path(config_dir) if config_dir is not None else root / "configs"
    created_at, slug = _format_created_at(now)
    if output_path is None:
        out = Path(tempfile.gettempdir()) / ("ok-sp-diagnostics-%s.zip" % slug)
    else:
        out = Path(output_path)
    warnings = []
    entries = {}
    config_names = []
    config_errors = []
    pending_present = False

    if folder.is_dir():
        pending_present = (folder / "daily-pending.json").is_file()
        for path in sorted(folder.glob("*.json")):
            if not path.is_file():
                continue
            data, error = load_sanitized_config(path)
            name = "configs/%s" % path.name
            config_names.append(name)
            if error:
                config_errors.append("%s (%s)" % (path.name, error))
                warnings.append("配置损坏或无法读取: %s" % path.name)
            # data 已递归脱敏（含键名）；这里不再对整段 JSON 文本二次套 UID 正则，
            # 否则 `"UID": ...` 这类键会被 privacy.scrub_text 改坏引号导致 JSON 不可解析。
            text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
            entries[name] = text.encode("utf-8")
    else:
        warnings.append("配置目录不存在，未包含任务配置")

    log_meta = {"source": None, "included_bytes": 0, "original_bytes": 0,
                "truncated": False, "tail_limit_bytes": int(log_tail_limit)}
    log_file = select_log_file(root / "logs", explicit=log_path)
    if log_file is None:
        warnings.append("未找到可用日志文件")
    else:
        try:
            data, original, truncated = read_log_tail(log_file, limit=log_tail_limit)
            entries[LOG_ENTRY_NAME] = data
            log_meta.update({
                "source": log_file.name,
                "included_bytes": len(data),
                "original_bytes": int(original),
                "truncated": bool(truncated),
            })
        except Exception as exc:
            warnings.append("读取日志失败: %s (%s)" % (log_file.name, type(exc).__name__))

    if recent_operations is not None:
        if isinstance(recent_operations, (list, tuple)):
            ops_text = "\n".join(str(item) for item in recent_operations)
        else:
            ops_text = str(recent_operations)
        data = scrub_sensitive_text(ops_text).encode("utf-8", errors="replace")
        if len(data) > MAX_RECENT_OPS_BYTES:
            data = _trim_utf8_tail(data, MAX_RECENT_OPS_BYTES)
        entries["recent_operations.txt"] = data

    screenshot_entries = {}
    if include_screenshots:
        shot_dir = Path(screenshots_dir) if screenshots_dir is not None else root / "screenshots"
        screenshot_entries = _collect_screenshots(shot_dir, warnings)
        entries.update(screenshot_entries)

    manifest = {
        "schema": "ok-sp-diagnostics/1",
        "created_at": created_at,
        "app": "ok-sp",
        "environment": collect_environment(root),
        "log": log_meta,
        "configs": {
            "included": list(config_names),
            "errors": list(config_errors),
            "pending_operation_ledger": bool(pending_present),
        },
        "recent_operations_included": "recent_operations.txt" in entries,
        "screenshots": {
            "included": bool(screenshot_entries),
            "count": len(screenshot_entries),
            "default_off": True,
        },
        "files": [{"name": name, "bytes": len(data)} for name, data in entries.items()],
        "warnings": [scrub_sensitive_text(item) for item in warnings],
    }
    manifest = scrub_sensitive_data(manifest)
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    ordered = [(MANIFEST_NAME, manifest_bytes), *entries.items()]
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_name(out.name + ".tmp")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in ordered:
                archive.writestr(name, data)
        os.replace(temp, out)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise
    return DiagnosticsResult(
        path=str(out), size_bytes=out.stat().st_size,
        entries=tuple(name for name, _ in ordered),
        manifest=manifest, warnings=tuple(str(item) for item in manifest["warnings"]))


__all__ = [
    "DEFAULT_REPO_ROOT", "LOG_ENTRY_NAME", "LOG_TAIL_LIMIT", "MANIFEST_NAME",
    "DiagnosticsResult", "collect_environment", "export_diagnostics", "is_sensitive_key",
    "load_sanitized_config", "read_log_tail", "sanitize_config_file",
    "scrub_sensitive_data", "scrub_sensitive_text", "select_log_file",
]
