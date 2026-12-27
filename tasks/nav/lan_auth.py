"""局域网无线副屏认证、IP 探测与纯标准库 QR SVG 生成（零外部依赖）。"""

from __future__ import annotations

import hmac
import ipaddress
import secrets
import socket
import threading
import time
from typing import Callable, Optional
from xml.sax.saxutils import escape as xml_escape


def is_loopback_ip(ip: str) -> bool:
    """判断地址是否为本地回环（127.x.x.x / ::1 / localhost）。"""
    text = str(ip or "").strip().lower()
    if text in ("localhost", "::1", ""):
        return text in ("localhost", "::1")
    if text.startswith("::ffff:"):
        text = text[7:]
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def detect_lan_ipv4_candidates() -> list[str]:
    """探测本机可用的私有局域网 IPv4 地址列表（按常用网段优先级排序）。"""
    candidates: set[str] = set()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("192.0.2.1", 80))
            ip = sock.getsockname()[0]
            if ip:
                candidates.add(ip)
        finally:
            sock.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = info[4][0]
            if addr:
                candidates.add(addr)
    except OSError:
        pass

    filtered = []
    for text in candidates:
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            continue
        if ip.version != 4 or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        filtered.append(text)

    def rank(addr: str) -> tuple[int, str]:
        if addr.startswith("192.168."):
            return (0, addr)
        if addr.startswith("10."):
            return (1, addr)
        if addr.startswith("172."):
            return (2, addr)
        return (3, addr)

    return sorted(filtered, key=rank)


def generate_lan_token(length: int = 16) -> str:
    """生成 URL 安全的随机局域网访问令牌。"""
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(secrets.choice(alphabet) for _ in range(max(12, int(length))))


def generate_pair_code() -> str:
    """生成 6 位数字一次性配对码。"""
    return f"{secrets.randbelow(1_000_000):06d}"


class LanAuthManager:
    """双层局域网认证：持久化 token + 6 位配对码（带单 IP 与全局防暴力锁定）。"""

    MAX_IP_FAILS = 5
    LOCKOUT_SECONDS = 60.0
    MAX_GLOBAL_FAILS = 10
    GLOBAL_WINDOW_SECONDS = 60.0

    def __init__(
        self,
        lan_token: str,
        *,
        pair_code: Optional[str] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._lan_token = str(lan_token or generate_lan_token())
        self._pair_code = str(pair_code or generate_pair_code())
        self._clock = clock or time.monotonic
        self._ip_failures: dict[str, int] = {}
        self._ip_lockout_until: dict[str, float] = {}
        self._global_fail_times: list[float] = []

    @property
    def lan_token(self) -> str:
        with self._lock:
            return self._lan_token

    @property
    def pair_code(self) -> str:
        with self._lock:
            return self._pair_code

    def rotate_pair_code(self) -> str:
        with self._lock:
            self._pair_code = generate_pair_code()
            return self._pair_code

    def verify_token(self, candidate: Optional[str]) -> bool:
        if not candidate:
            return False
        with self._lock:
            return hmac.compare_digest(str(candidate).strip(), self._lan_token)

    def attempt_pair(self, code: Optional[str], remote_ip: str) -> tuple[bool, int, str]:
        """校验 6 位配对码或完整 token，返回 ``(ok, http_status, message)``。"""
        now = float(self._clock())
        ip = str(remote_ip or "unknown")
        cleaned = str(code or "").strip()
        with self._lock:
            self._prune_global_failures(now)
            if len(self._global_fail_times) >= self.MAX_GLOBAL_FAILS:
                return False, 429, "全局配对失败次数过多，已锁定"
            until = self._ip_lockout_until.get(ip, 0.0)
            if now < until:
                return False, 429, f"尝试过于频繁，请 {int(until - now) + 1} 秒后重试"
            if cleaned and (
                hmac.compare_digest(cleaned, self._pair_code)
                or hmac.compare_digest(cleaned, self._lan_token)
            ):
                self._ip_failures.pop(ip, None)
                self._ip_lockout_until.pop(ip, None)
                self._global_fail_times.clear()
                return True, 200, "配对成功"
            fails = self._ip_failures.get(ip, 0) + 1
            self._ip_failures[ip] = fails
            self._global_fail_times.append(now)
            if fails >= self.MAX_IP_FAILS:
                self._ip_lockout_until[ip] = now + self.LOCKOUT_SECONDS
                return False, 429, "失败次数过多，该设备已暂时锁定 60 秒"
            return False, 403, "配对码错误"

    def _prune_global_failures(self, now: float) -> None:
        """丢弃超出时间窗的全局失败记录，避免永久锁定。"""
        cutoff = now - self.GLOBAL_WINDOW_SECONDS
        while self._global_fail_times and self._global_fail_times[0] <= cutoff:
            self._global_fail_times.pop(0)


# ---------------- 纯标准库 QR Code（Byte 模式 / ECC-L，版本 1-4） ----------------

_QR_EC_TABLES = {
    # version: (total_codewords, ec_codewords_per_block, alignment_centers)
    1: (26, 7, ()),
    2: (44, 10, (6, 18)),
    3: (70, 15, (6, 22)),
    4: (100, 20, (6, 26)),
}
_QR_CAPACITY_BYTES_L = {1: 17, 2: 32, 3: 53, 4: 78}


def _gf_mul(a: int, b: int) -> int:
    res = 0
    for _ in range(8):
        if b & 1:
            res ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1D
        b >>= 1
    return res


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    root = 1
    for _ in range(degree):
        nxt = [0] * (len(poly) + 1)
        for i, coeff in enumerate(poly):
            nxt[i] ^= coeff
            nxt[i + 1] ^= _gf_mul(coeff, root)
        poly = nxt
        root = _gf_mul(root, 2)
    return poly


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    buf = list(data) + [0] * degree
    for i in range(len(data)):
        factor = buf[i]
        if factor != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], factor)
    return buf[len(data) :]


def _encode_qr_matrix(text: str) -> Optional[list[list[bool]]]:
    payload = text.encode("utf-8")
    version = next((v for v in (1, 2, 3, 4) if len(payload) <= _QR_CAPACITY_BYTES_L[v]), None)
    if version is None:
        return None
    total_cw, ec_cw, align = _QR_EC_TABLES[version]
    data_cw = total_cw - ec_cw
    bits: list[int] = []

    def push(val: int, nbits: int) -> None:
        for shift in range(nbits - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), 8)
    for byte in payload:
        push(byte, 8)
    remaining = data_cw * 8 - len(bits)
    push(0, min(4, remaining))
    while len(bits) % 8 != 0:
        bits.append(0)
    data = [
        int("".join(str(b) for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(data) < data_cw:
        data.append(pad_bytes[idx % 2])
        idx += 1
    codewords = data + _rs_remainder(data, ec_cw)

    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = val
            is_func[r][c] = True

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    dark = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    set_func(r, c, dark)
                else:
                    set_func(r, c, False)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    for i in range(8, size - 8):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    for r in align:
        for c in align:
            if (r == 6 and c == 6) or (r == 6 and c == size - 7) or (r == size - 7 and c == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) in (0, 2)
                    set_func(r + dr, c + dc, dark)

    set_func(size - 8, 8, True)  # dark module
    for i in range(9):
        if not is_func[8][i]:
            set_func(8, i, False)
        if not is_func[i][8]:
            set_func(i, 8, False)
    for i in range(8):
        set_func(8, size - 1 - i, False)
    for i in range(7):
        set_func(size - 1 - i, 8, False)

    # 放置数据比特（mask 0: (r + c) % 2 == 0）
    all_bits: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            all_bits.append((cw >> shift) & 1)
    bit_i = 0
    up = True
    col = size - 1
    while col >= 1:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[row][c]:
                    bit = all_bits[bit_i] if bit_i < len(all_bits) else 0
                    bit_i += 1
                    modules[row][c] = bool(bit ^ (((row + c) % 2) == 0))
        col -= 2
        up = not up

    # 写入 Format Info（ECC-L = 01, Mask 0 = 000）→ 固定 15-bit: 0x77C4
    fmt = 0x77C4
    for i in range(15):
        bit = bool((fmt >> i) & 1)
        if i < 6:
            modules[i][8] = bit
        elif i < 8:
            modules[i + 1][8] = bit
        else:
            modules[size - 15 + i][8] = bit
        if i < 8:
            modules[8][size - i - 1] = bit
        elif i < 9:
            modules[8][15 - i] = bit
        else:
            modules[8][14 - i] = bit
    return modules


def render_qr_svg(text: str, *, scale: int = 5, border: int = 2) -> str:
    """将短文本/URL 编码为纯 SVG 二维码；超长时退回包含文本的合法 SVG 卡片。"""
    matrix = _encode_qr_matrix(str(text or ""))
    if matrix is None:
        safe = xml_escape(str(text or ""))
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120" width="320" height="120">'
            f'<rect width="320" height="120" rx="12" fill="#18181b"/>'
            f'<text x="160" y="54" fill="#fbbf24" font-size="14" text-anchor="middle" font-family="sans-serif">URL过长，请手动输入地址</text>'
            f'<text x="160" y="82" fill="#e4e4e7" font-size="11" text-anchor="middle" font-family="monospace">{safe[:42]}</text>'
            f'</svg>'
        )
    dim = len(matrix)
    full = (dim + border * 2) * scale
    rects = [f'<rect width="{full}" height="{full}" fill="#ffffff"/>']
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                x = (c + border) * scale
                y = (r + border) * scale
                rects.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}" fill="#111111"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {full} {full}" '
        f'width="{full}" height="{full}" shape-rendering="crispEdges">'
        + "".join(rects)
        + "</svg>"
    )


def render_pair_card_svg(url: str, pair_code: str) -> str:
    """生成带二维码、地址与 6 位配对码的暗金风格 SVG 配对卡片。"""
    qr_matrix = _encode_qr_matrix(str(url or ""))
    safe_url = xml_escape(str(url or ""))
    safe_code = xml_escape(str(pair_code or ""))
    body = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 390" width="320" height="390">',
        '<rect width="320" height="390" rx="16" fill="#121318" stroke="#d4af37" stroke-width="2"/>',
        '<text x="160" y="34" fill="#f5d97e" font-size="15" font-weight="bold" text-anchor="middle" font-family="sans-serif">白银之城 · 手机无线副屏</text>',
    ]
    if qr_matrix is not None:
        dim = len(qr_matrix)
        scale = max(3, min(6, 220 // dim))
        qr_px = dim * scale
        ox = (320 - qr_px) // 2
        oy = 52
        body.append(f'<rect x="{ox - 10}" y="{oy - 10}" width="{qr_px + 20}" height="{qr_px + 20}" rx="8" fill="#ffffff"/>')
        for r, row in enumerate(qr_matrix):
            for c, dark in enumerate(row):
                if dark:
                    body.append(
                        f'<rect x="{ox + c * scale}" y="{oy + r * scale}" '
                        f'width="{scale}" height="{scale}" fill="#111111"/>'
                    )
    body.extend([
        f'<text x="160" y="318" fill="#a1a1aa" font-size="11" text-anchor="middle" font-family="monospace">{safe_url[:40]}</text>',
        f'<text x="160" y="352" fill="#f5d97e" font-size="22" font-weight="bold" text-anchor="middle" font-family="monospace" letter-spacing="4">{safe_code}</text>',
        '<text x="160" y="374" fill="#71717a" font-size="11" text-anchor="middle" font-family="sans-serif">6 位配对码（仅局域网访问需要）</text>',
        "</svg>",
    ])
    return "".join(body)
