"""红黄闪光提示音的音频采集与检测（WASAPI 进程回环 + 模板/频谱检测）。

Windows 上通过 ``ActivateAudioInterfaceAsync`` + ``AUDIOCLIENT_ACTIVATION_PARAMS``
（``PROCESS_LOOPBACK``，默认 ``INCLUDE_TARGET_PROCESS_TREE``）捕获**目标游戏进程树输出**的
音频（WASAPI process loopback，虚拟设备 ``VAD\\Process_Loopback``）。它捕获的是目标进程树
正在渲染到音频引擎的输出，**不依赖系统默认输出设备**，也不会录到其它应用、麦克风或人声；
不需要“立体声混音”，不向磁盘写任何音频文件，只在内存里产出单声道 float32 PCM 分块
（默认 48kHz；可配 ``output_rate=16000`` 有状态下采样到 16kHz）。

检测能力（``AudioCueDetector``）：
1. 模板匹配：加载黄/红提示音 WAV 参考样本（纯 numpy 解析，支持 16kHz/48kHz、PCM
   8/16/24/32-bit 与 IEEE float32/64、单/多声道，加载时重采样到分析采样率），对持续采集流
   用环形缓冲 + FFT 归一化互相关（NCC，零均值/单位能量）滑动匹配；按 kind 配置阈值、
   全局最小触发间隔（冷却）与同段去重（命中后锁存，分数回落到 threshold*release_ratio
   以下才重新武装，持续长音不会反复触发）；返回 ``'yellow'`` / ``'red'`` 或 ``None``。
   **模板 WAV 建议格式：16kHz 或 48kHz、单声道（mono）、float32（PCM16 也可）**，时长
   建议与目标提示音一致（约 0.05~0.4s；默认检测窗口 0.30s，模板更长时自动扩窗）。
   ``write_wav_mono()`` 仅用于离线生成参考样本/测试，采集链路从不写音频文件。
2. 无模板瞬态/频带事件检测（``SpectralCueDetector`` / ``spectral_fallback``）：未配模板时
   作为沙箱诊断/兜底，可配置频带能量比规则（``BandRatioRule``）与归一化频谱通量阈值
   （幅度谱单位化后的半平方欧氏距离，连续帧最大变化）；命中返回 ``spectral_kind``
   （默认 ``'cue'``，不冒充 yellow/red，避免未标定的兜底信号直接触发战斗按键）。

高层封装 ``FlashAudioMonitor``：
- 构造可注入 ``capture_factory`` / ``detector`` / ``process_name`` / ``hwnd`` / ``pid`` /
  ``templates``（WAV 路径映射）/ 阈值等；所有可调参数有默认值；
- ``start(process_name=None, hwnd=None, pid=None)`` 起后台线程持续采集+检测；内部解析 PID
  失败、非 Windows、旧系统、无设备、激活失败都会优雅降级，写入 ``status`` / ``error`` /
  ``reason``，不抛未处理异常；``start()`` 返回是否成功进入运行态；
- 命中 kind 进入线程安全队列：``poll_nowait()`` 返回自上次调用以来命中的 kind 列表，
  ``poll(timeout=0.0, nowait=False)`` 返回单个 kind 或 ``None``；
- ``stop()`` 幂等且 join 限时；``reset_cooldown()`` 清空冷却/去重锁存；``reset()`` 同时清事件队列。

离线测试见 ``tests/test_flash_audio.py``（不打开真实音频设备、不启动游戏）。本模块只做音频
采集与判定，不发送任何游戏输入。当前在 ``BaseCombatTask`` 中的接入方式：
- ``run_combat_round()`` 入口由 ``_start_flash_audio()`` 按需构造并启动 ``FlashAudioMonitor``
  （16kHz / window=0.16s / hop=0.02s / threshold=0.45 / bandpass=(1500,6000) / 17 档 pitch_ratios /
  ``spectral_fallback=False``；模板默认 ``assets/sounds/flash_yellow.wav`` 与 ``flash_red.wav``），
  失败仅告警一次并继续走视觉闪光判定，回合结束/异常在 ``finally`` 里 ``stop()``；
- 主循环与 ``combat_sleep`` 里通过 ``poll_flash()`` 并行消费音频队列与视觉检测：
  ``yellow`` → ``parry``、``red`` → ``dodge``（走输入守卫，未知 kind 如 ``'cue'`` 忽略），
  视觉与声音共用 ``Flash Action Cooldown``（0.35s）防止重复按键。
"""

from __future__ import annotations

import ctypes
import math
import os
import queue
import struct
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from ok import Logger

try:  # pragma: no cover - 非 Windows 下 wintypes 可能不可用
    from ctypes import wintypes
except Exception:  # pragma: no cover
    wintypes = None

try:  # pragma: no cover - comtypes 仅 Windows 安装
    import comtypes
    from comtypes import COMMETHOD, COMObject, GUID, IUnknown
    from comtypes.hresult import S_OK
except Exception:  # pragma: no cover
    comtypes = None
    COMMETHOD = COMObject = GUID = IUnknown = None
    S_OK = 0

logger = Logger.get_logger(__name__)

KIND_RED = "red"
KIND_YELLOW = "yellow"
KIND_SPECTRAL = "cue"
DEFAULT_SAMPLE_RATE = 48000
WASAPI_RENDER_RATE = 48000
MIN_PROCESS_LOOPBACK_BUILD = 19041

# Windows SDK audioclientactivationparams.h / audiosessiontypes.h / mmreg.h 常量
AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0
PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE = 1
VT_BLOB = 65
VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
INIT_STREAM_FLAGS = (
    AUDCLNT_STREAMFLAGS_LOOPBACK
    | AUDCLNT_STREAMFLAGS_EVENTCALLBACK
    | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
)
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_IEEE_FLOAT = 0x0003
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
LOW_LATENCY_BUFFER_HNS = 50_000
FALLBACK_BUFFER_HNS = 200_000

_IAUDIO_CAPTURE_CLIENT_IID = "{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"
_IAUDIO_CLIENT_IID = "{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"
_IACTIVATE_OPERATION_IID = "{72A22D78-CDE4-431D-B8CC-843A71199B6D}"
_IACTIVATE_HANDLER_IID = "{41D949AB-9862-444A-80F6-C261334DA5EB}"
_IAGILE_OBJECT_IID = "{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}"


class FlashAudioError(RuntimeError):
    """音频提示音模块异常基类。"""


class AudioCaptureError(FlashAudioError):
    """进程回环采集不可用、激活失败或采集流中断。"""


class ProcessNotFoundError(AudioCaptureError):
    """无法解析目标窗口/进程名对应的 PID。"""


# ============================================================================
# WAV 读写与重采样（纯 numpy/struct）
# ============================================================================


def _validate_sample_rate(value: Any) -> int:
    rate = int(value)
    if rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {value!r}")
    return rate


def _validate_positive(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a positive number, got {value!r}")
    return number


def _validate_non_negative(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be a non-negative number, got {value!r}")
    return number


def _validate_threshold(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number) or not (0.0 < number <= 1.0):
        raise ValueError(f"{name} must be in (0, 1], got {value!r}")
    return number


def _design_lowpass_kernel(cutoff_cycles_per_sample: float, taps: int = 15) -> np.ndarray:
    if taps <= 1:
        return np.ones(1, dtype=np.float64)
    n = np.arange(taps, dtype=np.float64) - (taps - 1) / 2.0
    kernel = 2.0 * cutoff_cycles_per_sample * np.sinc(2.0 * cutoff_cycles_per_sample * n)
    kernel *= np.hamming(taps)
    total = float(kernel.sum())
    if total != 0.0:
        kernel /= total
    return kernel


class _StreamResampler:
    """有状态流式重采样：线性插值，降采样前加 15-tap 低通抗混叠（够提示音检测用）。"""

    def __init__(self, src_rate: int, dst_rate: int):
        self.src_rate = _validate_sample_rate(src_rate)
        self.dst_rate = _validate_sample_rate(dst_rate)
        self._step = self.src_rate / float(self.dst_rate)
        self._kernel = None
        self._hist = np.empty(0, dtype=np.float64)
        if self.dst_rate < self.src_rate:
            cutoff = 0.45 * self.dst_rate / float(self.src_rate)
            self._kernel = _design_lowpass_kernel(cutoff, 15)
            self._hist = np.zeros(len(self._kernel) - 1, dtype=np.float64)
        self._buf = np.empty(0, dtype=np.float64)
        self._pos = 0.0

    def process(self, samples: Any) -> np.ndarray:
        x = np.asarray(samples, dtype=np.float64).reshape(-1)
        if x.size == 0:
            return np.empty(0, dtype=np.float32)
        if self._kernel is not None:
            ext = np.concatenate((self._hist, x))
            filtered = np.convolve(ext, self._kernel, mode="valid")
            self._hist = ext[-(len(self._kernel) - 1):].copy()
            x = filtered
        if x.size == 0:
            return np.empty(0, dtype=np.float32)
        buf = np.concatenate((self._buf, x)) if self._buf.size else x
        last = buf.size - 1
        if self._pos > last + 1e-12:
            self._buf = buf
            return np.empty(0, dtype=np.float32)
        count = int(math.floor((last - self._pos) / self._step + 1e-9)) + 1
        positions = self._pos + np.arange(count, dtype=np.float64) * self._step
        i0 = np.clip(np.floor(positions).astype(np.int64), 0, last)
        i1 = np.minimum(i0 + 1, last)
        frac = positions - i0
        out = buf[i0] * (1.0 - frac) + buf[i1] * frac
        new_pos = self._pos + count * self._step
        drop = min(int(math.floor(new_pos)), buf.size - 1)
        self._buf = buf[drop:].copy()
        self._pos = new_pos - drop
        return out.astype(np.float32)


def resample_audio(samples: Any, src_rate: int, dst_rate: int) -> np.ndarray:
    """离线单声道重采样（线性插值 + 降采样低通），返回 float32。"""
    src = _validate_sample_rate(src_rate)
    dst = _validate_sample_rate(dst_rate)
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    if x.size == 0:
        return np.empty(0, dtype=np.float32)
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    if src == dst:
        return np.ascontiguousarray(x, dtype=np.float32)
    return _StreamResampler(src, dst).process(x)


def load_wav_mono(
    path: str | os.PathLike[str], sample_rate: int | None = None
) -> tuple[np.ndarray, int]:
    """读取 WAV 为单声道 float32，返回 ``(samples, rate)``。

    支持 PCM 8/16/24/32-bit、IEEE float32/64、WAVE_FORMAT_EXTENSIBLE（PCM/float 子格式）与
    多声道混单；``sample_rate`` 不为 None 时重采样到该采样率。损坏/不支持的文件抛 ValueError。
    """
    target_rate = _validate_sample_rate(sample_rate) if sample_rate is not None else None
    raw = Path(path).read_bytes()
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"not a RIFF/WAVE file: {path}")
    fmt_chunk = None
    data_bytes = None
    pos = 12
    total = len(raw)
    while pos + 8 <= total:
        chunk_id = raw[pos:pos + 4]
        (chunk_size,) = struct.unpack_from("<I", raw, pos + 4)
        body_start = pos + 8
        body_end = body_start + chunk_size
        if chunk_id == b"fmt ":
            if chunk_size < 16 or body_end > total:
                raise ValueError(f"corrupt WAV fmt chunk: {path}")
            fmt_chunk = raw[body_start:body_end]
        elif chunk_id == b"data":
            if body_end > total:
                raise ValueError(f"truncated WAV data chunk: {path}")
            data_bytes = raw[body_start:body_end]
        elif body_end > total:
            break
        pos = body_end + (chunk_size & 1)
    if fmt_chunk is None or data_bytes is None:
        raise ValueError(f"WAV is missing fmt/data chunk: {path}")
    format_tag, channels, rate, _byte_rate, _block_align, bits = struct.unpack_from(
        "<HHIIHH", fmt_chunk, 0
    )
    if format_tag == WAVE_FORMAT_EXTENSIBLE:
        if len(fmt_chunk) < 40:
            raise ValueError(f"truncated WAVE_FORMAT_EXTENSIBLE chunk: {path}")
        (format_tag,) = struct.unpack_from("<H", fmt_chunk, 24)
    if channels < 1 or rate < 1 or bits < 8 or bits % 8 != 0:
        raise ValueError(f"invalid WAV format (channels={channels}, rate={rate}, bits={bits}): {path}")
    bytes_per_sample = bits // 8
    frame_bytes = bytes_per_sample * channels
    frames = len(data_bytes) // frame_bytes
    if frames <= 0:
        raise ValueError(f"WAV contains no audio frames: {path}")
    usable = data_bytes[: frames * frame_bytes]
    if format_tag == WAVE_FORMAT_PCM:
        if bits == 8:
            samples = (np.frombuffer(usable, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
        elif bits == 16:
            samples = np.frombuffer(usable, dtype="<i2").astype(np.float64) / 32768.0
        elif bits == 24:
            b = np.frombuffer(usable, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            vals = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            vals = np.where(vals & 0x800000, vals - 0x1000000, vals)
            samples = vals.astype(np.float64) / 8388608.0
        elif bits == 32:
            samples = np.frombuffer(usable, dtype="<i4").astype(np.float64) / 2147483648.0
        else:
            raise ValueError(f"unsupported PCM bit depth {bits}: {path}")
    elif format_tag == WAVE_FORMAT_IEEE_FLOAT:
        if bits == 32:
            samples = np.frombuffer(usable, dtype="<f4").astype(np.float64)
        elif bits == 64:
            samples = np.frombuffer(usable, dtype="<f8").astype(np.float64)
        else:
            raise ValueError(f"unsupported float bit depth {bits}: {path}")
    else:
        raise ValueError(f"unsupported WAV format tag 0x{format_tag:04X}: {path}")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    samples = np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=-1.0)
    samples = np.clip(samples, -1.0, 1.0).astype(np.float32)
    out_rate = int(rate)
    if target_rate is not None and target_rate != out_rate:
        samples = resample_audio(samples, out_rate, target_rate)
        out_rate = target_rate
    return np.ascontiguousarray(samples, dtype=np.float32), out_rate


def write_wav_mono(
    path: str | os.PathLike[str],
    samples: Any,
    sample_rate: int = 16000,
    *,
    encoding: str = "float32",
) -> Path:
    """把单声道样本写成 WAV（离线生成模板/测试用；采集链路不会调用）。

    默认写 32-bit IEEE float mono WAV（推荐模板格式）；``encoding='pcm16'`` 写 16-bit PCM。
    """
    rate = _validate_sample_rate(sample_rate)
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    if x.size == 0:
        raise ValueError("samples must not be empty")
    if not np.all(np.isfinite(x)):
        raise ValueError("samples contain non-finite values")
    x = np.clip(x, -1.0, 1.0)
    if encoding == "float32":
        format_tag, bits = WAVE_FORMAT_IEEE_FLOAT, 32
        payload = x.astype("<f4").tobytes()
    elif encoding == "pcm16":
        format_tag, bits = WAVE_FORMAT_PCM, 16
        payload = np.round(x * 32767.0).astype("<i2").tobytes()
    else:
        raise ValueError(f"unsupported WAV encoding: {encoding!r}")
    block_align = bits // 8
    byte_rate = rate * block_align
    fmt = struct.pack("<HHIIHH", format_tag, 1, rate, byte_rate, block_align, bits)
    pad = b"\x00" if len(payload) & 1 else b""
    riff_size = 4 + 8 + len(fmt) + 8 + len(payload) + len(pad)
    blob = (
        b"RIFF"
        + struct.pack("<I", riff_size)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(payload))
        + payload
        + pad
    )
    out = Path(path)
    out.write_bytes(blob)
    return out


# ============================================================================
# 无模板频谱特征检测（诊断/兜底）
# ============================================================================


@dataclass(frozen=True)
class BandRatioRule:
    """频带能量占比规则：瞬态帧在 [low_hz, high_hz] 的能量 / 总能量 >= min_ratio。"""

    low_hz: float
    high_hz: float
    min_ratio: float = 0.35

    def __post_init__(self):
        if float(self.low_hz) < 0 or float(self.high_hz) <= float(self.low_hz):
            raise ValueError(f"invalid band rule [{self.low_hz}, {self.high_hz}] Hz")
        if not (0.0 < float(self.min_ratio) <= 1.0):
            raise ValueError(f"band min_ratio must be in (0, 1], got {self.min_ratio!r}")


@dataclass(frozen=True)
class SpectralConfig:
    """无模板瞬态/频带事件检测参数（所有阈值都可配置）。"""

    frame_seconds: float = 0.02
    hop_seconds: float = 0.01
    window_seconds: float = 0.16
    band_rules: tuple[BandRatioRule, ...] = (BandRatioRule(800.0, 5000.0, 0.35),)
    flux_threshold: float = 0.40
    min_rms: float = 0.004

    def __post_init__(self):
        _validate_positive(self.frame_seconds, "frame_seconds")
        _validate_positive(self.hop_seconds, "hop_seconds")
        _validate_positive(self.window_seconds, "window_seconds")
        if float(self.hop_seconds) > float(self.frame_seconds):
            raise ValueError("spectral hop_seconds must not exceed frame_seconds")
        _validate_non_negative(self.flux_threshold, "flux_threshold")
        _validate_non_negative(self.min_rms, "min_rms")
        rules = tuple(self.band_rules)
        if not rules:
            raise ValueError("spectral band_rules must not be empty")
        for rule in rules:
            if not isinstance(rule, BandRatioRule):
                raise ValueError(f"band_rules items must be BandRatioRule, got {rule!r}")
        object.__setattr__(self, "band_rules", rules)


def _coerce_spectral_config(
    value: SpectralConfig | Mapping[str, Any] | None,
) -> SpectralConfig:
    if value is None:
        return SpectralConfig()
    if isinstance(value, SpectralConfig):
        return value
    if isinstance(value, Mapping):
        data = dict(value)
        rules = data.get("band_rules")
        if rules is not None:
            parsed: list[BandRatioRule] = []
            for item in rules:
                try:
                    if isinstance(item, BandRatioRule):
                        parsed.append(item)
                    elif isinstance(item, Mapping):
                        parsed.append(
                            BandRatioRule(
                                float(item["low_hz"]),
                                float(item["high_hz"]),
                                float(item.get("min_ratio", 0.35)),
                            )
                        )
                    elif isinstance(item, (tuple, list)) and len(item) == 3:
                        parsed.append(BandRatioRule(float(item[0]), float(item[1]), float(item[2])))
                    else:
                        raise ValueError(f"invalid band rule: {item!r}")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"invalid band rule {item!r}: {exc}") from exc
            data["band_rules"] = tuple(parsed)
        try:
            return SpectralConfig(**data)
        except TypeError as exc:
            raise ValueError(f"invalid spectral_config keys: {exc}") from exc
    raise ValueError("spectral_config must be SpectralConfig, mapping, or None")


@dataclass(frozen=True)
class SpectralMetrics:
    detected: bool
    rms: float
    flux: float
    band_ratios: tuple[float, ...]
    frames: int


class SpectralCueDetector:
    """无模板瞬态检测器：归一化幅度谱通量 + 频带能量比 + 最小 RMS。

    flux 定义：每帧幅度谱除以自身 L2 范数（静音帧为零向量）后，相邻帧的
    ``0.5 * ||u_t - u_{t-1}||^2``（范围 0~1）；取窗口内连续帧最大值对应的帧计算各频带
    能量占比；rms >= min_rms、最大 flux >= flux_threshold 且所有频带规则同时满足才判命中。
    """

    def __init__(
        self,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        config: SpectralConfig | Mapping[str, Any] | None = None,
    ):
        self.sample_rate = _validate_sample_rate(sample_rate)
        self.config = _coerce_spectral_config(config)
        self.frame_samples = max(8, int(round(self.config.frame_seconds * self.sample_rate)))
        self.hop_samples = max(1, int(round(self.config.hop_seconds * self.sample_rate)))
        if self.hop_samples > self.frame_samples:
            raise ValueError("spectral hop_seconds must not exceed frame_seconds")
        self.window_samples = max(
            self.frame_samples + self.hop_samples,
            int(round(self.config.window_seconds * self.sample_rate)),
        )
        self._window = np.hanning(self.frame_samples).astype(np.float64)
        self._freqs = np.fft.rfftfreq(self.frame_samples, d=1.0 / self.sample_rate)

    @property
    def min_samples(self) -> int:
        return self.frame_samples + self.hop_samples

    def _empty_metrics(self, rms: float = 0.0, frames: int = 0) -> SpectralMetrics:
        return SpectralMetrics(
            detected=False,
            rms=float(rms),
            flux=0.0,
            band_ratios=tuple(0.0 for _ in self.config.band_rules),
            frames=int(frames),
        )

    def analyze(self, samples: Any) -> SpectralMetrics:
        x = np.asarray(samples, dtype=np.float64).reshape(-1)
        if x.size > self.window_samples:
            x = x[-self.window_samples :]
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
        if x.size == 0:
            return self._empty_metrics()
        rms = float(np.sqrt(np.mean(x * x)))
        if x.size < self.min_samples:
            return self._empty_metrics(rms, 0)
        frames = np.lib.stride_tricks.sliding_window_view(x, self.frame_samples)[:: self.hop_samples]
        if frames.shape[0] < 2:
            return self._empty_metrics(rms, int(frames.shape[0]))
        spectra = np.abs(np.fft.rfft(frames * self._window, axis=1))
        norms = np.linalg.norm(spectra, axis=1, keepdims=True)
        unit = np.where(norms > 1e-12, spectra / np.maximum(norms, 1e-12), 0.0)
        flux_scores = 0.5 * np.sum((unit[1:] - unit[:-1]) ** 2, axis=1)
        best = int(np.argmax(flux_scores))
        flux = float(flux_scores[best])
        frame_index = best + 1
        power = spectra[frame_index] ** 2
        total = float(power.sum())
        ratios: list[float] = []
        for rule in self.config.band_rules:
            mask = (self._freqs >= float(rule.low_hz)) & (self._freqs <= float(rule.high_hz))
            energy = float(power[mask].sum()) if bool(np.any(mask)) else 0.0
            ratios.append(energy / total if total > 0.0 else 0.0)
        detected = bool(
            rms >= self.config.min_rms
            and flux >= self.config.flux_threshold
            and all(
                ratio >= rule.min_ratio
                for ratio, rule in zip(ratios, self.config.band_rules)
            )
        )
        return SpectralMetrics(detected, rms, flux, tuple(ratios), int(frames.shape[0]))

    def detect(self, samples: Any) -> bool:
        return self.analyze(samples).detected


# ============================================================================
# 模板 / 频谱提示音检测器
# ============================================================================


def _prepare_template(samples: Any, kind: str) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    if x.size < 2:
        raise ValueError(f"template {kind!r} is too short ({x.size} samples)")
    if not np.all(np.isfinite(x)):
        raise ValueError(f"template {kind!r} contains non-finite values")
    zero_mean = x - float(x.mean())
    norm = float(np.linalg.norm(zero_mean))
    if norm < 1e-8:
        raise ValueError(f"template {kind!r} is silent or constant")
    return np.ascontiguousarray(zero_mean / norm, dtype=np.float64)


def _kind_priority(kind: str) -> int:
    if kind == KIND_RED:
        return 2
    if kind == KIND_YELLOW:
        return 1
    return 0


def _coerce_bandpass(value: tuple[float, float] | Sequence[float] | None, sample_rate: int) -> tuple[float, float] | None:
    if value is None:
        return None
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"bandpass must be (low_hz, high_hz) or None, got {value!r}")
    low = float(value[0])
    high = float(value[1])
    nyquist = sample_rate / 2.0
    if not (math.isfinite(low) and math.isfinite(high)) or low < 0.0 or high <= low or high > nyquist:
        raise ValueError(f"invalid bandpass ({low}, {high}) for sample_rate={sample_rate}")
    return (low, high)


def _coerce_pitch_ratios(
    value: Sequence[float] | Mapping[str, Sequence[float]] | None,
    kinds: Sequence[str],
) -> dict[str, tuple[float, ...]]:
    if value is None:
        return {kind: (1.0,) for kind in kinds}
    def _parse_seq(seq: Any, label: str) -> tuple[float, ...]:
        if isinstance(seq, (str, bytes)) or not isinstance(seq, Sequence):
            raise ValueError(f"{label} must be a sequence of positive floats, got {seq!r}")
        ratios: list[float] = []
        for item in seq:
            ratio = _validate_positive(item, label)
            if not (0.5 <= ratio <= 2.0):
                raise ValueError(f"{label} values must be in [0.5, 2.0], got {ratio!r}")
            ratios.append(ratio)
        if not ratios:
            raise ValueError(f"{label} must not be empty")
        return tuple(ratios)
    if isinstance(value, Mapping):
        for kind in value:
            if kind not in kinds:
                raise ValueError(f"pitch_ratios contains unknown template kind: {kind!r}")
        return {
            kind: _parse_seq(value[kind], f"pitch_ratios[{kind!r}]") if kind in value else (1.0,)
            for kind in kinds
        }
    shared = _parse_seq(value, "pitch_ratios")
    return {kind: shared for kind in kinds}


def _apply_bandpass_fft(samples: np.ndarray, sample_rate: int, bandpass: tuple[float, float]) -> np.ndarray:
    """零相位理想 FFT 带通（与模板预处理保持同一口径，去除 BGM 低频轰鸣与无关高频）。"""
    n = int(samples.size)
    if n < 2:
        return np.ascontiguousarray(samples, dtype=np.float64)
    low, high = bandpass
    freqs = np.fft.rfftfreq(n, d=1.0 / float(sample_rate))
    mask = (freqs >= low) & (freqs <= high)
    spectrum = np.fft.rfft(samples)
    return np.ascontiguousarray(np.fft.irfft(spectrum * mask, n=n), dtype=np.float64)


def _resample_pitch(samples: np.ndarray, ratio: float) -> np.ndarray:
    """按 pitch ratio 线性重采样模板（len / ratio => 音高乘 ratio），应对游戏 RandomPitch。"""
    if abs(ratio - 1.0) < 1e-6:
        return np.ascontiguousarray(samples, dtype=np.float64)
    new_len = max(8, int(round(int(samples.size) / float(ratio))))
    idx = np.linspace(0.0, float(samples.size - 1), new_len, dtype=np.float64)
    return np.ascontiguousarray(np.interp(idx, np.arange(samples.size, dtype=np.float64), samples), dtype=np.float64)


def _ncc_score(window: np.ndarray, template: np.ndarray, min_rms: float) -> float:
    """滑动归一化互相关最高分（模板已零均值且 L2 范数为 1）。"""
    n = int(window.size)
    m = int(template.size)
    if m == 0 or n < m:
        return 0.0
    energy = float(np.dot(window, window))
    if energy <= 0.0 or math.sqrt(energy / n) < float(min_rms):
        return 0.0
    spectrum = np.fft.rfft(window, n) * np.conj(np.fft.rfft(template, n))
    corr = np.fft.irfft(spectrum, n)[: n - m + 1]
    cs = np.empty(n + 1, dtype=np.float64)
    cs[0] = 0.0
    np.cumsum(window, out=cs[1:])
    cs2 = np.empty(n + 1, dtype=np.float64)
    cs2[0] = 0.0
    np.cumsum(window * window, out=cs2[1:])
    win_sum = cs[m:] - cs[: n - m + 1]
    win_sq = cs2[m:] - cs2[: n - m + 1]
    variance = win_sq - (win_sum * win_sum) / float(m)
    denom = np.sqrt(np.maximum(variance, 0.0))
    valid = denom > 1e-12
    if not bool(np.any(valid)):
        return 0.0
    scores = np.zeros_like(corr)
    scores[valid] = corr[valid] / denom[valid]
    best = float(np.max(scores))
    return max(-1.0, min(1.0, best))


def _ncc_bank_max_score(
    sig_fft: np.ndarray,
    nfft: int,
    n_samples: int,
    cs: np.ndarray,
    cs2: np.ndarray,
    bank: Sequence[tuple[int, np.ndarray]],
) -> float:
    """共享窗口 FFT 与前缀和，对单个 kind 的多音高模板组取最高滑动 NCC。"""
    best = 0.0
    for m, tpl_conj in bank:
        if n_samples < m:
            continue
        corr = np.fft.irfft(sig_fft * tpl_conj, nfft)[: n_samples - m + 1]
        win_sum = cs[m:] - cs[: n_samples - m + 1]
        win_sq = cs2[m:] - cs2[: n_samples - m + 1]
        variance = win_sq - (win_sum * win_sum) / float(m)
        denom = np.sqrt(np.maximum(variance, 0.0))
        valid = denom > 1e-12
        if not bool(np.any(valid)):
            continue
        score = float(np.max(corr[valid] / denom[valid]))
        if score > best:
            best = score
    return max(-1.0, min(1.0, best))


class AudioCueDetector:
    """红黄提示音检测器：WAV 模板 NCC 匹配（可选带通与多音高变体库）+ 可选无模板频谱兜底。

    输入为单声道 float 样本分块（``process_chunk``/``feed``），内部环形缓冲跨 chunk 拼流，
    每 hop 评估一次；冷却与去重按音频时间轴（累计样本数/采样率）计算，离线喂数据也确定。
    ``bandpass`` 与 ``pitch_ratios`` 均为可选参数：白银之城实测黄/红提示音均带 ±2%~3% 随机
    变调（Wwise/UE RandomPitch），开启带通 (1500, 6000) 与 pitch_ratios 变体库可把召回从
    ~5% 提升到黄 75.3% / 红 97.0%（5 段录像流式验证，跨色误报 0）；未传入时保持原样全频单模板 NCC。
    非线程安全：单线程调用；FlashAudioMonitor 内部用锁串行化访问。
    """

    def __init__(
        self,
        templates: Mapping[str, str | os.PathLike[str] | np.ndarray] | None = None,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        threshold: float = 0.55,
        thresholds: Mapping[str, float] | None = None,
        cooldown_seconds: float = 0.5,
        release_ratio: float = 0.70,
        window_seconds: float | None = None,
        hop_seconds: float = 0.01,
        min_rms: float = 1e-4,
        bandpass: tuple[float, float] | Sequence[float] | None = None,
        pitch_ratios: Sequence[float] | Mapping[str, Sequence[float]] | None = None,
        spectral_fallback: bool = True,
        spectral_kind: str = KIND_SPECTRAL,
        spectral_config: SpectralConfig | Mapping[str, Any] | None = None,
    ):
        self.sample_rate = _validate_sample_rate(sample_rate)
        self.threshold = _validate_threshold(threshold, "threshold")
        self.cooldown_seconds = _validate_non_negative(cooldown_seconds, "cooldown_seconds")
        if not (0.0 < float(release_ratio) <= 1.0):
            raise ValueError(f"release_ratio must be in (0, 1], got {release_ratio!r}")
        self.release_ratio = float(release_ratio)
        self.hop_seconds = _validate_positive(hop_seconds, "hop_seconds")
        self.hop_samples = max(1, int(round(self.hop_seconds * self.sample_rate)))
        self.min_rms = _validate_non_negative(min_rms, "min_rms")
        self.bandpass = _coerce_bandpass(bandpass, self.sample_rate)
        self.spectral_fallback = bool(spectral_fallback)
        self.spectral_kind = str(spectral_kind).strip() if spectral_kind is not None else ""
        if not self.spectral_kind:
            raise ValueError("spectral_kind must be a non-empty string")
        raw_templates = dict(templates) if templates else {}
        self.templates: dict[str, np.ndarray] = {}
        raw_loaded: dict[str, np.ndarray] = {}
        for kind, source in raw_templates.items():
            if not isinstance(kind, str) or not kind.strip():
                raise ValueError(f"template kind must be a non-empty string, got {kind!r}")
            samples = self._load_template(kind, source)
            if self.bandpass is not None:
                samples = _apply_bandpass_fft(samples, self.sample_rate, self.bandpass)
            raw_loaded[kind] = samples
            self.templates[kind] = _prepare_template(samples, kind)
        self.pitch_ratios = _coerce_pitch_ratios(pitch_ratios, list(self.templates))
        self._use_bank = bool(
            self.bandpass is not None
            or any(len(rs) > 1 or abs(rs[0] - 1.0) >= 1e-6 for rs in self.pitch_ratios.values())
        )
        threshold_map = {kind: self.threshold for kind in self.templates}
        if thresholds:
            for kind, value in thresholds.items():
                if kind not in self.templates:
                    raise ValueError(f"thresholds contains unknown template kind: {kind!r}")
                threshold_map[kind] = _validate_threshold(value, f"thresholds[{kind!r}]")
        self.thresholds = threshold_map
        self._spectral_detector: SpectralCueDetector | None = None
        if not self.templates and self.spectral_fallback:
            self._spectral_detector = SpectralCueDetector(self.sample_rate, spectral_config)
        max_template_len = 0
        min_template_len = 0
        variant_arrays: dict[str, list[np.ndarray]] = {}
        if self.templates:
            lens: list[int] = []
            for kind, base_samples in raw_loaded.items():
                if self._use_bank:
                    variants = [
                        _prepare_template(_resample_pitch(base_samples, r), kind)
                        for r in self.pitch_ratios[kind]
                    ]
                else:
                    variants = [self.templates[kind]]
                variant_arrays[kind] = variants
                lens.extend(int(arr.size) for arr in variants)
            max_template_len = max(lens)
            min_template_len = min(lens)
        spectral_window = (
            self._spectral_detector.window_samples if self._spectral_detector is not None else 0
        )
        requested = 0
        if window_seconds is not None:
            requested = int(round(_validate_positive(window_seconds, "window_seconds") * self.sample_rate))
        if self.templates:
            base = requested or int(round(0.30 * self.sample_rate))
            capacity = max(base, max_template_len + self.hop_samples, spectral_window)
        else:
            capacity = max(requested, spectral_window, self.hop_samples)
        self.window_samples = max(1, int(capacity))
        # 变体库模式预计算统一 FFT 长度与共轭频谱，单次 evaluate 只做一次窗口 rfft
        self._bank_nfft = 1
        self._bank_ffts: dict[str, list[tuple[int, np.ndarray]]] = {}
        if self._use_bank and self.templates:
            need = self.window_samples + max_template_len
            self._bank_nfft = 1 << int(math.ceil(math.log2(max(2, need))))
            for kind, variants in variant_arrays.items():
                self._bank_ffts[kind] = [
                    (int(arr.size), np.conj(np.fft.rfft(arr, self._bank_nfft)))
                    for arr in variants
                ]
        if self.templates:
            self._min_needed = min_template_len
        elif self._spectral_detector is not None:
            self._min_needed = self._spectral_detector.min_samples
        else:
            self._min_needed = 1
        self._buffer = np.zeros(self.window_samples, dtype=np.float64)
        self.last_scores: dict[str, float] = {}
        self.last_spectral: SpectralMetrics | None = None
        self._write_pos = 0
        self._filled = 0
        self._total_samples = 0
        self._since_eval = 0
        self._last_trigger_time = -math.inf
        self._latched: set[str] = set()

    def _load_template(
        self, kind: str, source: str | os.PathLike[str] | np.ndarray
    ) -> np.ndarray:
        if isinstance(source, (str, os.PathLike)):
            path = os.fspath(source)
            if not path:
                raise ValueError(f"template {kind!r} path is empty")
            try:
                samples, _rate = load_wav_mono(path, self.sample_rate)
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"failed to load {kind!r} template WAV {path!r}: {exc}"
                ) from exc
            return np.asarray(samples, dtype=np.float64)
        if isinstance(source, (np.ndarray, list, tuple)):
            arr = np.asarray(source, dtype=np.float64)
            if arr.ndim != 1:
                raise ValueError(f"template {kind!r} array must be 1-D mono samples")
            return arr
        raise ValueError(
            f"template {kind!r} must be a WAV path or 1-D numpy array, got {type(source).__name__}"
        )

    @property
    def has_templates(self) -> bool:
        return bool(self.templates)

    @property
    def mode(self) -> str:
        if self.templates:
            return "template"
        if self._spectral_detector is not None:
            return "spectral"
        return "disabled"

    def reset(self) -> None:
        """清空环形缓冲、时间轴、冷却与去重锁存（保留已加载模板）。"""
        self._buffer.fill(0.0)
        self._write_pos = 0
        self._filled = 0
        self._total_samples = 0
        self._since_eval = 0
        self._last_trigger_time = -math.inf
        self._latched.clear()
        self.last_scores = {}
        self.last_spectral = None

    def reset_cooldown(self) -> None:
        """只清冷却与去重锁存，保留当前环形缓冲。"""
        self._last_trigger_time = -math.inf
        self._latched.clear()

    def _append(self, samples: np.ndarray) -> None:
        n = int(samples.size)
        cap = self.window_samples
        if n >= cap:
            self._buffer[:] = samples[-cap:]
            self._write_pos = 0
            self._filled = cap
            return
        end = self._write_pos + n
        if end <= cap:
            self._buffer[self._write_pos : end] = samples
        else:
            first = cap - self._write_pos
            self._buffer[self._write_pos :] = samples[:first]
            self._buffer[: end - cap] = samples[first:]
        self._write_pos = end % cap
        self._filled = min(cap, self._filled + n)

    def _current_window(self) -> np.ndarray:
        if self._filled < self.window_samples:
            return self._buffer[: self._filled]
        if self._write_pos == 0:
            return self._buffer.copy()
        return np.concatenate((self._buffer[self._write_pos :], self._buffer[: self._write_pos]))

    def process_chunk(self, chunk: Any) -> str | None:
        """喂入一个单声道音频分块，命中返回 kind（'yellow'/'red'/spectral_kind），否则 None。

        ``None``/空数组直接返回 None；NaN/Inf 按 0/±1 清理；2-D (frames, channels) 按通道均值
        混单；其它非法维度抛 ValueError。未配置模板且关闭频谱兜底时恒返回 None。
        按累计样本每满一个 ``hop_samples`` 评估一次：大块输入会在内部按 hop 边界逐段评估，
        不再只检查块尾；单次调用跨多个 hop 时返回首个命中（其余命中不补发）。
        """
        if chunk is None:
            return None
        try:
            arr = np.asarray(chunk, dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"audio chunk must be numeric samples: {exc}") from exc
        if arr.size == 0:
            return None
        if arr.ndim == 2:
            arr = arr.mean(axis=1)
        elif arr.ndim != 1:
            raise ValueError("audio chunk must be 1-D mono samples (or 2-D frames x channels)")
        if not bool(np.all(np.isfinite(arr))):
            arr = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=-1.0)
        arr = np.ascontiguousarray(arr, dtype=np.float64)
        total = int(arr.size)
        first_hit: str | None = None
        offset = 0
        while offset < total:
            remaining = total - offset
            until_hop = self.hop_samples - self._since_eval
            if until_hop <= 0:
                until_hop = self.hop_samples
            step = min(remaining, until_hop)
            self._append(arr[offset : offset + step])
            self._total_samples += step
            self._since_eval += step
            offset += step
            if self._filled < self._min_needed or self._since_eval < self.hop_samples:
                continue
            self._since_eval = 0
            hit = self._evaluate(self._current_window())
            if hit is not None and first_hit is None:
                first_hit = hit
        return first_hit

    feed = process_chunk

    def _evaluate(self, window: np.ndarray) -> str | None:
        now = self._total_samples / float(self.sample_rate)
        candidates: list[tuple[float, int, str]] = []
        if self.templates:
            scores: dict[str, float] = {}
            if self._use_bank:
                work = (
                    _apply_bandpass_fft(window, self.sample_rate, self.bandpass)
                    if self.bandpass is not None
                    else window
                )
                n_samples = int(work.size)
                energy = float(np.dot(work, work))
                if n_samples > 0 and energy > 0.0 and math.sqrt(energy / n_samples) >= self.min_rms:
                    sig_fft = np.fft.rfft(work, self._bank_nfft)
                    cs = np.empty(n_samples + 1, dtype=np.float64)
                    cs[0] = 0.0
                    np.cumsum(work, out=cs[1:])
                    cs2 = np.empty(n_samples + 1, dtype=np.float64)
                    cs2[0] = 0.0
                    np.cumsum(work * work, out=cs2[1:])
                    for kind in self.templates:
                        score = _ncc_bank_max_score(
                            sig_fft, self._bank_nfft, n_samples, cs, cs2, self._bank_ffts[kind]
                        )
                        scores[kind] = score
                        cutoff = self.thresholds[kind]
                        if kind in self._latched and score < cutoff * self.release_ratio:
                            self._latched.discard(kind)
                        if score >= cutoff and kind not in self._latched:
                            candidates.append((score, _kind_priority(kind), kind))
                else:
                    for kind in self.templates:
                        scores[kind] = 0.0
                        self._latched.discard(kind)
            else:
                for kind, template in self.templates.items():
                    score = _ncc_score(window, template, self.min_rms)
                    scores[kind] = score
                    cutoff = self.thresholds[kind]
                    if kind in self._latched and score < cutoff * self.release_ratio:
                        self._latched.discard(kind)
                    if score >= cutoff and kind not in self._latched:
                        candidates.append((score, _kind_priority(kind), kind))
            self.last_scores = scores
            self.last_spectral = None
        elif self._spectral_detector is not None:
            metrics = self._spectral_detector.analyze(window)
            self.last_spectral = metrics
            self.last_scores = {}
            kind = self.spectral_kind
            if kind in self._latched and not metrics.detected:
                self._latched.discard(kind)
            if metrics.detected and kind not in self._latched:
                candidates.append((1.0, _kind_priority(kind), kind))
        else:
            self.last_scores = {}
            self.last_spectral = None
        if not candidates:
            return None
        if now - self._last_trigger_time < self.cooldown_seconds - 1e-12:
            # 冷却期内出现的提示音按抑制处理并锁存，冷却结束后不会因残留窗口延迟补触发
            for _score, _prio, blocked_kind in candidates:
                self._latched.add(blocked_kind)
            return None
        _score, _prio, kind = max(candidates)
        self._latched.add(kind)
        self._last_trigger_time = now
        return kind


# ============================================================================
# Windows COM / WASAPI 进程回环采集
# ============================================================================


if comtypes is not None and wintypes is not None:
    class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(ctypes.Structure):
        _fields_ = [
            ("TargetProcessId", wintypes.DWORD),
            ("ProcessLoopbackMode", ctypes.c_int),
        ]

    class _AUDIOCLIENT_ACTIVATION_UNION(ctypes.Union):
        _fields_ = [("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS)]

    class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("ActivationType", ctypes.c_int),
            ("u", _AUDIOCLIENT_ACTIVATION_UNION),
        ]

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.ULONG), ("pBlobData", ctypes.c_void_p)]

    class PROPVARIANT_BLOB(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.USHORT),
            ("wReserved1", wintypes.USHORT),
            ("wReserved2", wintypes.USHORT),
            ("wReserved3", wintypes.USHORT),
            ("blob", _BLOB),
        ]

    class WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEFORMATEXTENSIBLE(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("Format", WAVEFORMATEX),
            ("wValidBitsPerSample", wintypes.WORD),
            ("dwChannelMask", wintypes.DWORD),
            ("SubFormat", GUID),
        ]

    KSDATAFORMAT_SUBTYPE_IEEE_FLOAT = GUID("{00000003-0000-0010-8000-00AA00389B71}")
    SPEAKER_FRONT_LEFT_RIGHT = 0x3

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID(_IAUDIO_CAPTURE_CLIENT_IID)
        _methods_ = (
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetBuffer",
                (["out"], ctypes.POINTER(ctypes.c_void_p), "ppData"),
                (["out"], ctypes.POINTER(wintypes.UINT), "pNumFramesToRead"),
                (["out"], ctypes.POINTER(wintypes.DWORD), "pdwFlags"),
                (["out"], ctypes.POINTER(ctypes.c_ulonglong), "pu64DevicePosition"),
                (["out"], ctypes.POINTER(ctypes.c_ulonglong), "pu64QPCPosition"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "ReleaseBuffer",
                (["in"], wintypes.UINT, "NumFramesRead"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetNextPacketSize",
                (["out"], ctypes.POINTER(wintypes.UINT), "pNumFramesInNextPacket"),
            ),
        )

    class IAudioClient(IUnknown):
        _iid_ = GUID(_IAUDIO_CLIENT_IID)
        _methods_ = (
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "Initialize",
                (["in"], ctypes.c_int, "ShareMode"),
                (["in"], wintypes.DWORD, "StreamFlags"),
                (["in"], ctypes.c_longlong, "hnsBufferDuration"),
                (["in"], ctypes.c_longlong, "hnsPeriodicity"),
                (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
                (["in"], ctypes.POINTER(GUID), "AudioSessionGuid"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetBufferSize",
                (["out"], ctypes.POINTER(wintypes.UINT), "pNumBufferFrames"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetStreamLatency",
                (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsLatency"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetCurrentPadding",
                (["out"], ctypes.POINTER(wintypes.UINT), "pNumPaddingFrames"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "IsFormatSupported",
                (["in"], ctypes.c_int, "ShareMode"),
                (["in"], ctypes.POINTER(WAVEFORMATEX), "pFormat"),
                (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppClosestMatch"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetMixFormat",
                (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)), "ppDeviceFormat"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetDevicePeriod",
                (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsDefaultDevicePeriod"),
                (["out"], ctypes.POINTER(ctypes.c_longlong), "phnsMinimumDevicePeriod"),
            ),
            COMMETHOD([], comtypes.HRESULT, "Start"),
            COMMETHOD([], comtypes.HRESULT, "Stop"),
            COMMETHOD([], comtypes.HRESULT, "Reset"),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "SetEventHandle",
                (["in"], wintypes.HANDLE, "eventHandle"),
            ),
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetService",
                (["in"], ctypes.POINTER(GUID), "riid"),
                (["out"], ctypes.POINTER(ctypes.POINTER(IAudioCaptureClient)), "ppv"),
            ),
        )

    class IActivateAudioInterfaceAsyncOperation(IUnknown):
        _iid_ = GUID(_IACTIVATE_OPERATION_IID)
        _methods_ = (
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "GetActivateResult",
                (["out"], ctypes.POINTER(ctypes.c_int), "activateResult"),
                (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "activatedInterface"),
            ),
        )

    class IActivateAudioInterfaceCompletionHandler(IUnknown):
        _iid_ = GUID(_IACTIVATE_HANDLER_IID)
        _methods_ = (
            COMMETHOD(
                [],
                comtypes.HRESULT,
                "ActivateCompleted",
                (
                    ["in"],
                    ctypes.POINTER(IActivateAudioInterfaceAsyncOperation),
                    "activateOperation",
                ),
            ),
        )

    class IAgileObject(IUnknown):
        _iid_ = GUID(_IAGILE_OBJECT_IID)
        _methods_ = ()

    def _make_float_extensible_format():
        wfx = WAVEFORMATEXTENSIBLE()
        fmt = wfx.Format
        fmt.wFormatTag = WAVE_FORMAT_EXTENSIBLE
        fmt.nChannels = 2
        fmt.nSamplesPerSec = WASAPI_RENDER_RATE
        fmt.wBitsPerSample = 32
        fmt.nBlockAlign = 2 * 4
        fmt.nAvgBytesPerSec = WASAPI_RENDER_RATE * fmt.nBlockAlign
        fmt.cbSize = 22
        wfx.wValidBitsPerSample = 32
        wfx.dwChannelMask = SPEAKER_FRONT_LEFT_RIGHT
        wfx.SubFormat = KSDATAFORMAT_SUBTYPE_IEEE_FLOAT
        return wfx

    def _make_float_format():
        fmt = WAVEFORMATEX()
        fmt.wFormatTag = WAVE_FORMAT_IEEE_FLOAT
        fmt.nChannels = 2
        fmt.nSamplesPerSec = WASAPI_RENDER_RATE
        fmt.wBitsPerSample = 32
        fmt.nBlockAlign = 2 * 4
        fmt.nAvgBytesPerSec = WASAPI_RENDER_RATE * fmt.nBlockAlign
        fmt.cbSize = 0
        return fmt

    def _make_pcm16_format():
        fmt = WAVEFORMATEX()
        fmt.wFormatTag = WAVE_FORMAT_PCM
        fmt.nChannels = 2
        fmt.nSamplesPerSec = WASAPI_RENDER_RATE
        fmt.wBitsPerSample = 16
        fmt.nBlockAlign = 2 * 2
        fmt.nAvgBytesPerSec = WASAPI_RENDER_RATE * fmt.nBlockAlign
        fmt.cbSize = 0
        return fmt

    _FORMAT_TIERS = (
        (_make_float_extensible_format, True, 32),
        (_make_float_format, True, 32),
        (_make_pcm16_format, False, 16),
    )
else:
    _FORMAT_TIERS = ()


def _hresult_hex(value: Any) -> str:
    try:
        return f"0x{int(value) & 0xFFFFFFFF:08X}"
    except Exception:
        return str(value)


def _hresult_failed(value: Any) -> bool:
    try:
        return (int(value) & 0xFFFFFFFF) >= 0x80000000
    except Exception:
        return True


def _exception_hresult(exc: BaseException) -> int:
    value = getattr(exc, "hresult", None)
    if isinstance(value, int):
        return value
    if exc.args and isinstance(exc.args[0], int):
        return int(exc.args[0])
    return -1


def _describe_exception(exc: BaseException) -> str:
    hresult = getattr(exc, "hresult", None)
    if isinstance(hresult, int):
        text = getattr(exc, "text", None) or str(exc)
        return f"{type(exc).__name__} HRESULT {_hresult_hex(hresult)}: {text}"
    return f"{type(exc).__name__}: {exc}"


if comtypes is not None and wintypes is not None:
    class _AudioActivationHandler(COMObject):
        _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

        def __init__(self):
            super().__init__()
            self.completed = threading.Event()
            self.activate_hr: int | None = None
            self.audio_client: Any = None

        def IActivateAudioInterfaceCompletionHandler_ActivateCompleted(
            self, this, activateOperation
        ):
            try:
                result = activateOperation.GetActivateResult()
                hr, unknown = result[0], result[1]
                self.activate_hr = int(hr)
                if not _hresult_failed(hr) and unknown is not None:
                    self.audio_client = unknown.QueryInterface(IAudioClient)
            except Exception as exc:
                self.activate_hr = _exception_hresult(exc)
            finally:
                self.completed.set()
            return S_OK


_MMDEVAPI_LOCK = threading.Lock()
_MMDEVAPI_DLL = None
_MMDEVAPI_FN = None


def _get_activate_fn():
    global _MMDEVAPI_DLL, _MMDEVAPI_FN
    if comtypes is None or wintypes is None:
        raise AudioCaptureError(
            "comtypes is not available; Windows WASAPI process loopback is unsupported"
        )
    if sys.platform != "win32":
        raise AudioCaptureError(f"WASAPI process loopback requires Windows (platform={sys.platform})")
    if _MMDEVAPI_FN is not None:
        return _MMDEVAPI_FN
    with _MMDEVAPI_LOCK:
        if _MMDEVAPI_FN is None:
            try:
                dll = ctypes.WinDLL("mmdevapi")
            except OSError as exc:
                raise AudioCaptureError(f"failed to load mmdevapi.dll: {exc}") from exc
            fn = getattr(dll, "ActivateAudioInterfaceAsync", None)
            if fn is None:
                raise AudioCaptureError("mmdevapi.dll does not export ActivateAudioInterfaceAsync")
            fn.restype = ctypes.c_long
            fn.argtypes = [
                wintypes.LPCWSTR,
                ctypes.POINTER(GUID),
                ctypes.c_void_p,
                ctypes.POINTER(IActivateAudioInterfaceCompletionHandler),
                ctypes.POINTER(ctypes.POINTER(IActivateAudioInterfaceAsyncOperation)),
            ]
            _MMDEVAPI_DLL = dll
            _MMDEVAPI_FN = fn
    return _MMDEVAPI_FN


def _activate_audio_client(
    pid: int, include_tree: bool = True, timeout_s: float = 5.0
):
    if comtypes is None or wintypes is None:
        raise AudioCaptureError("comtypes is not available; cannot use WASAPI process loopback")
    fn = _get_activate_fn()
    params = AUDIOCLIENT_ACTIVATION_PARAMS()
    params.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK
    params.ProcessLoopbackParams.TargetProcessId = int(pid)
    params.ProcessLoopbackParams.ProcessLoopbackMode = (
        PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE
        if include_tree
        else PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE
    )
    prop = PROPVARIANT_BLOB()
    prop.vt = VT_BLOB
    prop.blob.cbSize = ctypes.sizeof(params)
    prop.blob.pBlobData = ctypes.cast(ctypes.byref(params), ctypes.c_void_p)
    handler = _AudioActivationHandler()
    operation = ctypes.POINTER(IActivateAudioInterfaceAsyncOperation)()
    iid = IAudioClient._iid_
    try:
        hr = fn(
            VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
            ctypes.byref(iid),
            ctypes.cast(ctypes.byref(prop), ctypes.c_void_p),
            handler,
            ctypes.byref(operation),
        )
    except Exception as exc:
        raise AudioCaptureError(
            f"ActivateAudioInterfaceAsync call failed: {_describe_exception(exc)}"
        ) from exc
    if _hresult_failed(hr):
        raise AudioCaptureError(
            f"ActivateAudioInterfaceAsync failed: HRESULT {_hresult_hex(hr)}"
        )
    timeout = max(0.1, float(timeout_s))
    if not handler.completed.wait(timeout):
        raise AudioCaptureError(
            f"timed out after {timeout:.1f}s waiting for audio interface activation"
        )
    if handler.activate_hr is None:
        raise AudioCaptureError("audio interface activation completed without a result")
    if _hresult_failed(handler.activate_hr):
        raise AudioCaptureError(
            "WASAPI process loopback activation failed "
            f"(HRESULT {_hresult_hex(handler.activate_hr)}); "
            "check that an audio output device is available and the target process is valid"
        )
    if handler.audio_client is None:
        raise AudioCaptureError("audio activation returned no IAudioClient interface")
    return handler.audio_client


def probe_process_loopback() -> tuple[bool, str]:
    """探测当前系统是否支持 WASAPI 进程回环，返回 ``(available, reason)``。"""
    if sys.platform != "win32":
        return False, f"WASAPI process loopback requires Windows (platform={sys.platform})"
    if comtypes is None or wintypes is None:
        return False, "comtypes is not available (required for WASAPI process loopback)"
    build = 0
    try:
        version = sys.getwindowsversion()
        build = int(getattr(version, "build", 0) or 0)
    except Exception:
        build = 0
    if 0 < build < MIN_PROCESS_LOOPBACK_BUILD:
        return False, (
            f"WASAPI process loopback requires Windows 10 build {MIN_PROCESS_LOOPBACK_BUILD}+"
            f" (current build {build})"
        )
    try:
        _get_activate_fn()
    except AudioCaptureError as exc:
        return False, str(exc)
    return True, ""


# ============================================================================
# PID / 窗口解析
# ============================================================================


def _get_kernel32():
    if wintypes is None:
        raise AudioCaptureError("Windows ctypes.wintypes is unavailable")
    if sys.platform != "win32":
        raise AudioCaptureError(f"Win32 kernel32 calls require Windows (platform={sys.platform})")
    try:
        return ctypes.WinDLL("kernel32", use_last_error=True)
    except OSError as exc:
        raise AudioCaptureError(f"failed to load kernel32.dll: {exc}") from exc


def _get_window_pid(hwnd: int) -> int:
    if wintypes is None or sys.platform != "win32":
        raise AudioCaptureError(f"cannot resolve window {hwnd!r}: not running on Windows")
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        fn = user32.GetWindowThreadProcessId
        fn.restype = wintypes.DWORD
        fn.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        pid = wintypes.DWORD(0)
        fn(wintypes.HWND(int(hwnd)), ctypes.byref(pid))
        return int(pid.value)
    except Exception as exc:
        raise AudioCaptureError(
            f"GetWindowThreadProcessId failed for hwnd={hwnd!r}: {exc}"
        ) from exc


def _get_foreground_window() -> int:
    if wintypes is None or sys.platform != "win32":
        return 0
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        fn = user32.GetForegroundWindow
        fn.restype = wintypes.HWND
        fn.argtypes = []
        return int(fn() or 0)
    except Exception:
        return 0


def _process_name_matches(candidate_name: str | None, wanted: str) -> bool:
    if not candidate_name:
        return False
    base = os.path.basename(str(candidate_name)).lower()
    target = os.path.basename(str(wanted)).lower()
    return base == target


def _exe_under_prefix(process: Any, info: Any, exe_path_prefix: str) -> bool:
    """进程 exe 是否位于指定目录前缀下（同名程序消歧，与 launcher._exe_under 同口径）。"""
    exe = None
    if isinstance(info, dict):
        exe = info.get("exe")
    if not exe:
        try:
            exe = process.exe()
        except Exception:
            exe = None
    if not exe:
        return False
    try:
        norm_exe = os.path.normcase(os.path.abspath(str(exe)))
        norm_prefix = (
            os.path.normcase(os.path.abspath(str(exe_path_prefix))).rstrip("\\/") + os.sep
        )
    except (OSError, ValueError):
        return False
    return norm_exe.startswith(norm_prefix)


def resolve_target_pid(
    process_name: str | None = None,
    *,
    hwnd: int | None = None,
    pid: int | None = None,
    exe_path_prefix: str | None = None,
) -> int:
    """解析目标 PID：显式 ``pid`` > ``hwnd`` > ``process_name`` > 当前前台窗口。

    ``exe_path_prefix`` 只在按 ``process_name`` 匹配时做同名进程消歧：只接受可执行文件位于
    该目录前缀下的进程（例如全局设置页「游戏安装」的「游戏安装目录」）；取不到 exe 路径的进程按不匹配处理。
    """
    if pid is not None:
        value = int(pid)
        if value <= 0:
            raise ProcessNotFoundError(f"invalid target pid: {pid!r}")
        return value
    if hwnd is not None:
        handle = int(hwnd)
        if handle <= 0:
            raise ProcessNotFoundError(f"invalid window handle: {hwnd!r}")
        resolved = _get_window_pid(handle)
        if resolved <= 0:
            raise ProcessNotFoundError(f"no process is associated with window handle {handle}")
        return resolved
    if process_name is not None:
        wanted = str(process_name).strip()
        if not wanted:
            raise ProcessNotFoundError("process_name is empty")
        prefix = str(exe_path_prefix).strip() if exe_path_prefix else ""
        matches: list[int] = []
        try:
            iterator = psutil.process_iter(
                attrs=["pid", "name", "exe"] if prefix else ["pid", "name"]
            )
        except Exception as exc:
            raise ProcessNotFoundError(f"failed to enumerate processes: {exc}") from exc
        for proc in iterator:
            try:
                info = getattr(proc, "info", None)
                if isinstance(info, dict):
                    name = info.get("name")
                    raw_pid = info.get("pid")
                    if raw_pid is None:
                        raw_pid = getattr(proc, "pid", None)
                    candidate_pid = int(raw_pid)
                else:
                    name = proc.name()
                    candidate_pid = int(getattr(proc, "pid"))
            except (psutil.Error, KeyError, TypeError, ValueError, AttributeError):
                continue
            if candidate_pid <= 0:
                continue
            if not _process_name_matches(name, wanted):
                continue
            if prefix and not _exe_under_prefix(proc, info, prefix):
                continue
            matches.append(candidate_pid)
        if not matches:
            suffix = f" under {prefix}" if prefix else ""
            raise ProcessNotFoundError(f"process not found: {wanted!r}{suffix}")
        matches.sort()
        if len(matches) > 1:
            logger.debug(
                f"multiple processes named {wanted!r} matched; using pid={matches[0]} (all={matches})"
            )
        return matches[0]
    foreground = _get_foreground_window()
    if foreground <= 0:
        raise ProcessNotFoundError(
            "no foreground window; pass process_name, hwnd, or pid explicitly"
        )
    resolved = _get_window_pid(foreground)
    if resolved <= 0:
        raise ProcessNotFoundError(
            f"no process is associated with foreground window {foreground}"
        )
    return resolved


def _target_process_alive(pid: int, process_name: str | None = None) -> bool:
    try:
        if not psutil.pid_exists(int(pid)):
            return False
    except Exception:
        return True
    if process_name:
        try:
            proc = psutil.Process(int(pid))
            if not proc.is_running():
                return False
            name = proc.name()
            if name and not _process_name_matches(name, process_name):
                return False
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return False
        except psutil.AccessDenied:
            return True
        except Exception:
            return True
    return True


# ============================================================================
# 采集线程与读接口
# ============================================================================


def _com_initialize() -> None:
    if comtypes is None:
        raise AudioCaptureError("comtypes is not available; WASAPI process loopback is unsupported")
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except Exception as exc:
        raise AudioCaptureError(f"COM initialization failed: {_describe_exception(exc)}") from exc


def _com_uninitialize() -> None:
    if comtypes is None:
        return
    try:
        comtypes.CoUninitialize()
    except Exception:
        pass


def _native_create_event():
    k32 = _get_kernel32()
    create_event = k32.CreateEventW
    create_event.restype = wintypes.HANDLE
    create_event.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    handle = create_event(None, False, False, None)
    if not handle:
        raise AudioCaptureError(
            f"CreateEventW failed: {ctypes.WinError(ctypes.get_last_error())}"
        )
    return handle


def _native_wait_event(handle: Any, timeout_ms: int) -> None:
    try:
        k32 = _get_kernel32()
        wait = k32.WaitForSingleObject
        wait.restype = wintypes.DWORD
        wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        wait(handle, int(timeout_ms))
    except Exception:
        pass


def _native_close_event(handle: Any) -> None:
    if not handle:
        return
    try:
        close = _get_kernel32().CloseHandle
        close.restype = wintypes.BOOL
        close.argtypes = [wintypes.HANDLE]
        close(handle)
    except Exception:
        pass


def _pointer_to_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, ctypes.c_void_p):
        return int(value.value or 0)
    try:
        return int(value)
    except Exception:
        return 0


def _decode_packet(raw: bytes, frames: int, is_float: bool, channels: int) -> np.ndarray:
    channels = max(1, int(channels))
    if is_float:
        samples = np.frombuffer(raw, dtype="<f4")
    else:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / np.float32(32768.0)
    available = min(int(frames), samples.size // channels)
    if available <= 0:
        return np.zeros(0, dtype=np.float32)
    frame_array = samples[: available * channels].reshape(available, channels)
    if channels == 1:
        mono = np.array(frame_array[:, 0], dtype=np.float32, copy=True)
    else:
        mono = np.ascontiguousarray(frame_array.mean(axis=1, dtype=np.float32), dtype=np.float32)
    # 损坏的 float 包可能带 NaN/Inf；在进重采样器前清理，避免污染其有状态历史
    np.nan_to_num(mono, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    np.clip(mono, -1.0, 1.0, out=mono)
    return mono


class _ChunkAssembler:
    """把任意长度 PCM 拼成固定帧数的 chunk（不足留在 pending）。"""

    def __init__(self, chunk_frames: int):
        self.chunk_frames = max(1, int(chunk_frames))
        self._pending = np.empty(0, dtype=np.float32)

    def process(self, samples: Any) -> list[np.ndarray]:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return []
        buf = np.concatenate((self._pending, x)) if self._pending.size else x
        count = int(buf.size // self.chunk_frames)
        chunks: list[np.ndarray] = []
        for index in range(count):
            start = index * self.chunk_frames
            chunks.append(
                np.ascontiguousarray(buf[start : start + self.chunk_frames], dtype=np.float32)
            )
        self._pending = buf[count * self.chunk_frames :].copy()
        return chunks


def _open_audio_client(
    pid: int, include_tree: bool, activation_timeout: float, stop_event: threading.Event
):
    if not _FORMAT_TIERS:
        raise AudioCaptureError("WASAPI format definitions are unavailable (comtypes missing)")
    errors: list[str] = []
    for make_format, is_float, bits in _FORMAT_TIERS:
        channels = 2
        block_align = channels * (bits // 8)
        label = "float32" if is_float else "pcm16"
        for buffer_hns in (LOW_LATENCY_BUFFER_HNS, FALLBACK_BUFFER_HNS):
            if stop_event.is_set():
                raise AudioCaptureError("capture stopped during initialization")
            audio_client = _activate_audio_client(pid, include_tree, activation_timeout)
            fmt = make_format()
            fmt_ptr = ctypes.cast(ctypes.byref(fmt), ctypes.POINTER(WAVEFORMATEX))
            try:
                audio_client.Initialize(
                    AUDCLNT_SHAREMODE_SHARED,
                    INIT_STREAM_FLAGS,
                    ctypes.c_longlong(buffer_hns),
                    ctypes.c_longlong(0),
                    fmt_ptr,
                    None,
                )
                logger.debug(
                    f"process loopback initialized: {label} buffer={buffer_hns // 10_000}ms pid={pid}"
                )
                return audio_client, is_float, channels, block_align
            except Exception as exc:
                errors.append(
                    f"{label}/buffer={buffer_hns // 10_000}ms: {_describe_exception(exc)}"
                )
                audio_client = None
    detail = "; ".join(errors) if errors else "no format attempted"
    raise AudioCaptureError(f"IAudioClient.Initialize failed for all formats: {detail}")


class ProcessLoopbackCapture:
    """WASAPI 进程树回环采集：后台线程采集，``read(timeout)`` 取浮点单声道分块。

    输出为单声道 float32 PCM（范围约 [-1, 1]），采样率 ``output_rate``（默认 48000，可设
    16000 由内部流式重采样下采样）；chunk 长度 ``chunk_ms``（默认 20ms）。不写任何音频文件。
    生命周期：``start() -> read(timeout) 循环 -> stop()``；`is_alive()`/`error`/`pid` 查询状态。
    目标进程退出、音频设备失效或激活失败都会写入 ``error`` 并让线程结束，不抛未处理异常。
    """

    def __init__(
        self,
        process_name: str | None = None,
        *,
        hwnd: int | None = None,
        pid: int | None = None,
        exe_path_prefix: str | None = None,
        output_rate: int = DEFAULT_SAMPLE_RATE,
        include_process_tree: bool = True,
        chunk_ms: float = 20.0,
        queue_size: int = 64,
        start_timeout: float = 5.0,
        process_check_interval: float = 0.5,
        wait_timeout_ms: int = 20,
        pid_resolver: Callable[[], Any] | None = None,
    ):
        self.process_name = str(process_name) if process_name is not None else None
        self.hwnd = int(hwnd) if hwnd is not None else None
        self._configured_pid = int(pid) if pid is not None else None
        self.exe_path_prefix = str(exe_path_prefix).strip() if exe_path_prefix else None
        self.output_rate = _validate_sample_rate(output_rate)
        self.include_process_tree = bool(include_process_tree)
        self.chunk_ms = _validate_positive(chunk_ms, "chunk_ms")
        self.queue_size = int(queue_size)
        if self.queue_size < 1:
            raise ValueError(f"queue_size must be >= 1, got {queue_size!r}")
        self.start_timeout = _validate_positive(start_timeout, "start_timeout")
        self.process_check_interval = _validate_positive(
            process_check_interval, "process_check_interval"
        )
        self.wait_timeout_ms = max(1, int(wait_timeout_ms))
        self._pid_resolver = pid_resolver
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._started_event: threading.Event | None = None
        self._queue: queue.Queue[np.ndarray] | None = None
        self._error: str | None = None
        self._stream_running = False
        self._started_ok = False
        self._resolved_pid: int | None = None
        self._chunk_frames = max(
            1, int(round(self.output_rate * float(self.chunk_ms) / 1000.0))
        )

    @property
    def sample_rate(self) -> int:
        return self.output_rate

    @property
    def pid(self) -> int | None:
        with self._lock:
            return self._resolved_pid

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    def _set_error(self, message: str) -> None:
        with self._lock:
            self._error = str(message) if message else None

    def _resolve_pid(self) -> int:
        if self._pid_resolver is not None:
            resolved = self._pid_resolver()
            if resolved is None:
                raise ProcessNotFoundError("pid_resolver returned None")
            value = int(resolved)
            if value <= 0:
                raise ProcessNotFoundError(f"pid_resolver returned invalid pid: {resolved!r}")
            return value
        return resolve_target_pid(
            self.process_name,
            hwnd=self.hwnd,
            pid=self._configured_pid,
            exe_path_prefix=self.exe_path_prefix,
        )

    def start(self, timeout: float | None = None) -> bool:
        """解析 PID、启动采集线程并等待首帧音频流就绪；失败返回 False 并写入 error。"""
        with self._lock:
            if (
                self._thread is not None and self._thread.is_alive()
                and self._stream_running and self._error is None
            ):
                return True
        supported, reason = probe_process_loopback()
        if not supported:
            self._set_error(reason or "WASAPI process loopback is unavailable")
            return False
        try:
            resolved_pid = self._resolve_pid()
        except Exception as exc:
            self._set_error(str(exc) or f"failed to resolve target pid: {exc}")
            return False
        stop_event = threading.Event()
        started_event = threading.Event()
        new_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=self.queue_size)
        thread = threading.Thread(
            target=self._worker,
            args=(resolved_pid, stop_event, started_event),
            name="process-loopback-capture",
            daemon=True,
        )
        with self._lock:
            self._resolved_pid = resolved_pid
            self._error = None
            self._stream_running = False
            self._started_ok = False
            self._stop_event = stop_event
            self._started_event = started_event
            self._queue = new_queue
            self._thread = thread
        try:
            thread.start()
        except Exception as exc:
            self._set_error(f"failed to start capture thread: {exc}")
            return False
        wait_timeout = self.start_timeout if timeout is None else max(0.0, float(timeout))
        if not started_event.wait(wait_timeout):
            stop_event.set()
            thread.join(timeout=0.2)
            self._set_error(
                f"timed out after {wait_timeout:.1f}s waiting for WASAPI process loopback to start"
            )
            return False
        with self._lock:
            ok = bool(self._started_ok and self._error is None and thread.is_alive())
            if not ok and self._error is None:
                self._error = "WASAPI process loopback capture failed to start"
        return ok

    def stop(self, timeout: float = 1.0) -> None:
        """请求停止并限时 join 采集线程；幂等。"""
        with self._lock:
            stop_event = self._stop_event
            thread = self._thread
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout)))

    def is_alive(self) -> bool:
        with self._lock:
            return bool(
                self._stream_running and self._started_ok and self._error is None
                and self._thread is not None and self._thread.is_alive()
                and (self._stop_event is None or not self._stop_event.is_set())
            )

    def read(self, timeout: float | None = 0.0) -> np.ndarray | None:
        """读取一个单声道 float32 chunk；超时/停止/失败返回 None。timeout=None 阻塞到有数据或停止。"""
        q = self._queue
        if q is None:
            return None
        if timeout is None:
            while True:
                try:
                    return q.get(timeout=0.05)
                except queue.Empty:
                    if not self.is_alive():
                        try:
                            return q.get_nowait()
                        except queue.Empty:
                            return None
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                try:
                    return q.get_nowait()
                except queue.Empty:
                    return None
            try:
                return q.get(timeout=min(remaining, 0.05))
            except queue.Empty:
                if not self.is_alive():
                    try:
                        return q.get_nowait()
                    except queue.Empty:
                        return None

    def _push_chunk(self, chunk: np.ndarray) -> None:
        q = self._queue
        if q is None or chunk is None or chunk.size == 0:
            return
        try:
            q.put_nowait(chunk)
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            try:
                q.put_nowait(chunk)
            except queue.Full:
                pass

    def _worker(
        self,
        pid: int,
        stop_event: threading.Event,
        started_event: threading.Event,
    ) -> None:
        audio_client = None
        capture_client = None
        event_handle = None
        com_ready = False
        try:
            _com_initialize()
            com_ready = True
            if stop_event.is_set():
                return
            audio_client, is_float, channels, block_align = _open_audio_client(
                pid, self.include_process_tree, self.start_timeout, stop_event
            )
            event_handle = _native_create_event()
            audio_client.SetEventHandle(event_handle)
            capture_client = audio_client.GetService(
                ctypes.byref(IAudioCaptureClient._iid_)
            )
            audio_client.Start()
            if stop_event.is_set():
                return
            with self._lock:
                self._stream_running = True
                self._started_ok = True
                self._error = None
            started_event.set()
            resampler = _StreamResampler(WASAPI_RENDER_RATE, self.output_rate)
            assembler = _ChunkAssembler(self._chunk_frames)
            next_process_check = time.monotonic() + self.process_check_interval
            while not stop_event.is_set():
                if time.monotonic() >= next_process_check:
                    if not _target_process_alive(pid, self.process_name):
                        raise AudioCaptureError(f"target process exited (pid={pid})")
                    next_process_check = time.monotonic() + self.process_check_interval
                packet_frames = int(capture_client.GetNextPacketSize())
                if packet_frames <= 0:
                    _native_wait_event(event_handle, self.wait_timeout_ms)
                    continue
                while packet_frames > 0 and not stop_event.is_set():
                    frames = 0
                    data_ptr, frames, flags, _device_pos, _qpc_pos = capture_client.GetBuffer()
                    try:
                        frames = int(frames)
                        if frames > 0:
                            if (int(flags) & AUDCLNT_BUFFERFLAGS_SILENT) or _pointer_to_int(data_ptr) == 0:
                                mono = np.zeros(frames, dtype=np.float32)
                            else:
                                raw = ctypes.string_at(
                                    _pointer_to_int(data_ptr), frames * block_align
                                )
                                mono = _decode_packet(raw, frames, is_float, channels)
                            converted = resampler.process(mono)
                            for chunk in assembler.process(converted):
                                self._push_chunk(chunk)
                    finally:
                        capture_client.ReleaseBuffer(int(frames))
                    packet_frames = int(capture_client.GetNextPacketSize())
        except Exception as exc:
            if not stop_event.is_set():
                if isinstance(exc, AudioCaptureError):
                    message = str(exc)
                else:
                    message = f"WASAPI process loopback capture failed: {_describe_exception(exc)}"
                self._set_error(message)
        finally:
            with self._lock:
                self._stream_running = False
                if not self._started_ok and self._error is None:
                    self._error = "WASAPI process loopback capture stopped before starting"
            if audio_client is not None:
                try:
                    audio_client.Stop()
                except Exception:
                    pass
            capture_client = None
            audio_client = None
            if event_handle is not None:
                _native_close_event(event_handle)
            if com_ready:
                _com_uninitialize()
            started_event.set()


# ============================================================================
# 高层监控封装：后台采集线程 + 检测 + 线程安全事件队列
# ============================================================================


class FlashAudioMonitor:
    """持续采集目标进程树输出音频并检测红黄提示音的事件监控器。

    典型用法：
        monitor = FlashAudioMonitor(
            templates={"yellow": "assets/sounds/flash_yellow.wav", "red": "assets/sounds/flash_red.wav"},
            process_name="SilverPalaceClient-Win64-Shipping.exe",
            threshold=0.45,
        )
        monitor.start()  # 内部解析 PID、起后台线程；失败返回 False 并给出 status/error
        hits = monitor.poll_nowait()  # 自上次调用以来命中的 kind 列表
        monitor.stop()

    构造函数（括号内为默认值；均可省略/可注入）：
    - ``templates``：``{kind: wav路径或1-D数组}``，典型为 yellow/red 两个模板；
    - ``detector``：已有 ``AudioCueDetector``（或带 process_chunk/reset 的同形对象），传入时
      忽略其余检测参数；
    - ``capture_factory``：采集工厂（默认 ``ProcessLoopbackCapture``），测试可注入 fake；
    - ``process_name`` / ``hwnd`` / ``pid``：默认目标（``start()`` 可覆盖）；
      ``exe_path_prefix`` 按进程名解析 PID 时只接受该目录前缀下的同名进程（同名消歧）；
    - ``sample_rate=48000``、``threshold=0.55``、``thresholds=None``、``cooldown_seconds=0.5``、
      ``release_ratio=0.70``、``window_seconds=None``、``hop_seconds=0.01``、``min_rms=1e-4``、
      ``spectral_fallback=True``、``spectral_kind='cue'``、``spectral_config=None``；
    - ``chunk_ms=20``、``queue_size=256``、``auto_restart=True``、``max_restarts=2``、
      ``restart_delay=0.5``、``read_timeout=0.05``、``start_timeout=6.0``、``stop_timeout=2.0``、
      ``support_probe=None``（默认 ``probe_process_loopback``）。
    """

    def __init__(
        self,
        templates: Mapping[str, str | os.PathLike[str] | np.ndarray] | None = None,
        *,
        detector: Any = None,
        capture_factory: Callable[..., Any] | None = None,
        process_name: str | None = None,
        hwnd: int | None = None,
        pid: int | None = None,
        exe_path_prefix: str | None = None,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        threshold: float = 0.55,
        thresholds: Mapping[str, float] | None = None,
        cooldown_seconds: float = 0.5,
        release_ratio: float = 0.70,
        window_seconds: float | None = None,
        hop_seconds: float = 0.01,
        min_rms: float = 1e-4,
        bandpass: tuple[float, float] | Sequence[float] | None = None,
        pitch_ratios: Sequence[float] | Mapping[str, Sequence[float]] | None = None,
        spectral_fallback: bool = True,
        spectral_kind: str = KIND_SPECTRAL,
        spectral_config: SpectralConfig | Mapping[str, Any] | None = None,
        chunk_ms: float = 20.0,
        queue_size: int = 256,
        auto_restart: bool = True,
        max_restarts: int = 2,
        restart_delay: float = 0.5,
        read_timeout: float = 0.05,
        start_timeout: float = 6.0,
        stop_timeout: float = 2.0,
        support_probe: Callable[[], tuple[bool, str]] | None = None,
    ):
        self.templates = templates
        self.process_name = str(process_name) if process_name is not None else None
        self.hwnd = int(hwnd) if hwnd is not None else None
        self._configured_pid = int(pid) if pid is not None else None
        self.exe_path_prefix = str(exe_path_prefix).strip() if exe_path_prefix else None
        self.capture_factory = capture_factory
        self.chunk_ms = _validate_positive(chunk_ms, "chunk_ms")
        self.queue_size = int(queue_size)
        if self.queue_size < 1:
            raise ValueError(f"queue_size must be >= 1, got {queue_size!r}")
        self.auto_restart = bool(auto_restart)
        self.max_restarts = max(0, int(max_restarts))
        self.restart_delay = _validate_non_negative(restart_delay, "restart_delay")
        self.read_timeout = _validate_positive(read_timeout, "read_timeout")
        self.start_timeout = _validate_positive(start_timeout, "start_timeout")
        self.stop_timeout = _validate_non_negative(stop_timeout, "stop_timeout")
        self._support_probe = support_probe
        self._detector_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._events: queue.Queue[str] = queue.Queue(maxsize=self.queue_size)
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._capture: Any = None
        self._status = "stopped"
        self._error: str | None = None
        self._support_ok = False
        self._detector: Any = None
        self._detector_error: str | None = None
        self._start_result: bool | None = None
        self.sample_rate = int(sample_rate)
        if detector is not None:
            if not callable(getattr(detector, "process_chunk", None) or getattr(detector, "feed", None)):
                self._detector_error = "injected detector has no callable process_chunk()/feed()"
            else:
                self._detector = detector
                self.sample_rate = int(getattr(detector, "sample_rate", self.sample_rate))
        else:
            try:
                self._detector = AudioCueDetector(
                    templates=templates,
                    sample_rate=self.sample_rate,
                    threshold=threshold,
                    thresholds=thresholds,
                    cooldown_seconds=cooldown_seconds,
                    release_ratio=release_ratio,
                    window_seconds=window_seconds,
                    hop_seconds=hop_seconds,
                    min_rms=min_rms,
                    bandpass=bandpass,
                    pitch_ratios=pitch_ratios,
                    spectral_fallback=spectral_fallback,
                    spectral_kind=spectral_kind,
                    spectral_config=spectral_config,
                )
                self.sample_rate = int(self._detector.sample_rate)
            except Exception as exc:
                self._detector_error = f"invalid audio cue detector configuration: {exc}"
        if self._detector is not None and getattr(self._detector, "mode", None) == "disabled":
            self._detector_error = "no prompt-audio templates configured and spectral fallback disabled"
            self._detector = None
        support_ok, support_reason = self._probe_current_support()
        self._support_ok = support_ok
        if self._detector is None:
            self._status = "unavailable"
            self._error = self._detector_error or "audio cue detector is not configured"
        elif not support_ok:
            self._status = "unavailable"
            self._error = (
                f"audio capture unavailable: {support_reason}"
                if support_reason else "audio capture unavailable"
            )
        else:
            self._status = "stopped"
            self._error = None

    # ---------------- 状态查询 ----------------

    @property
    def status(self) -> str:
        """stopped / starting / running / reconnecting / stopping / error / unavailable。"""
        with self._state_lock:
            return self._status

    @property
    def error(self) -> str | None:
        with self._state_lock:
            return self._error

    @property
    def available(self) -> bool:
        """采集支持且检测器可用、当前无致命错误时为 True。"""
        with self._state_lock:
            return bool(
                self._detector is not None
                and self._support_ok
                and self._status in ("stopped", "starting", "running")
            )

    @property
    def reason(self) -> str:
        """不可用/失败原因说明；可用时为空字符串。"""
        with self._state_lock:
            if self._status in ("stopped", "starting", "running"):
                return ""
            return self._error or ""

    @property
    def is_running(self) -> bool:
        with self._state_lock:
            return bool(
                self._status == "running"
                and self._thread is not None
                and self._thread.is_alive()
            )

    @property
    def detector(self) -> Any:
        return self._detector

    def _probe_current_support(self) -> tuple[bool, str]:
        probe = self._support_probe or probe_process_loopback
        try:
            result = probe()
        except Exception as exc:
            return False, f"support probe failed: {type(exc).__name__}: {exc}"
        if isinstance(result, tuple) and len(result) == 2:
            return bool(result[0]), str(result[1] or "")
        return bool(result), ""

    # ---------------- 启停 ----------------

    def start(
        self,
        process_name: str | None = None,
        hwnd: int | None = None,
        pid: int | None = None,
    ) -> bool:
        """起后台线程持续采集+检测；成功进入运行态返回 True，失败返回 False 并更新 status/error。"""
        with self._state_lock:
            if (
                self._thread is not None and self._thread.is_alive()
                and self._status in ("running", "reconnecting", "starting")
            ):
                return True
            if self._detector is None:
                self._status = "unavailable"
                self._error = self._detector_error or "audio cue detector is not configured"
                return False
        support_ok, support_reason = self._probe_current_support()
        with self._state_lock:
            self._support_ok = support_ok
            if not support_ok:
                self._status = "unavailable"
                self._error = (
                    f"audio capture unavailable: {support_reason}"
                    if support_reason else "audio capture unavailable"
                )
                return False
        target_name = process_name if process_name is not None else self.process_name
        target_hwnd = hwnd if hwnd is not None else self.hwnd
        target_pid = pid if pid is not None else self._configured_pid
        stop_event = threading.Event()
        started_event = threading.Event()
        thread = threading.Thread(
            target=self._worker,
            args=(target_name, target_hwnd, target_pid, stop_event, started_event),
            name="flash-audio-monitor",
            daemon=True,
        )
        with self._state_lock:
            self._stop_event = stop_event
            self._thread = thread
            self._capture = None
            self._status = "starting"
            self._error = None
            self._start_result = None
        try:
            thread.start()
        except Exception as exc:
            with self._state_lock:
                self._status = "error"
                self._error = f"failed to start audio monitor thread: {type(exc).__name__}: {exc}"
                self._thread = None
                self._stop_event = None
            return False
        if not started_event.wait(self.start_timeout):
            stop_event.set()
            with self._state_lock:
                capture = self._capture
                if self._status in ("starting", "running", "stopping"):
                    self._status = "error"
                if self._error is None:
                    self._error = (
                        f"timed out after {self.start_timeout:.1f}s waiting for audio capture to start"
                    )
            if capture is not None:
                self._safe_capture_stop(capture)
            if thread is not threading.current_thread():
                thread.join(timeout=min(self.stop_timeout, 0.5))
            return False
        with self._state_lock:
            return bool(self._start_result)

    def stop(self, timeout: float | None = None) -> None:
        """请求停止并限时 join；幂等。"""
        join_timeout = self.stop_timeout if timeout is None else max(0.0, float(timeout))
        with self._state_lock:
            stop_event = self._stop_event
            thread = self._thread
            capture = self._capture
            active = self._status in ("starting", "running", "reconnecting", "stopping")
        if stop_event is not None:
            stop_event.set()
        if capture is not None:
            self._safe_capture_stop(capture)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=join_timeout)
        with self._state_lock:
            thread_alive = thread is not None and thread.is_alive()
            if self._thread is thread and not thread_alive:
                self._thread = None
                self._stop_event = None
                self._capture = None
            if active and not thread_alive:
                if self._status in ("starting", "running", "reconnecting", "stopping"):
                    self._status = "stopped"
                    self._error = None
            elif active and thread_alive:
                self._status = "stopping"

    # ---------------- 事件与检测器状态 ----------------

    def _push_event(self, kind: str) -> None:
        try:
            self._events.put_nowait(kind)
        except queue.Full:
            try:
                self._events.get_nowait()
            except queue.Empty:
                pass
            try:
                self._events.put_nowait(kind)
            except queue.Full:
                pass

    def _drain_events(self) -> list[str]:
        items: list[str] = []
        while True:
            try:
                items.append(self._events.get_nowait())
            except queue.Empty:
                return items

    def poll_nowait(self) -> list[str]:
        """返回自上次调用以来命中的 kind 列表（yellow/red/cue/...），无事件返回空列表。"""
        return self._drain_events()

    def poll(self, timeout: float = 0.0, *, nowait: bool = False) -> str | None:
        """取一个命中 kind；``nowait=True`` 或 ``timeout<=0`` 非阻塞，否则最多等 timeout 秒。"""
        if nowait:
            try:
                return self._events.get_nowait()
            except queue.Empty:
                return None
        wait = max(0.0, float(timeout)) if timeout is not None else 0.0
        if wait <= 0.0:
            try:
                return self._events.get_nowait()
            except queue.Empty:
                return None
        try:
            return self._events.get(timeout=wait)
        except queue.Empty:
            return None

    def _reset_detector(self, full: bool) -> None:
        detector = self._detector
        if detector is None:
            return
        with self._detector_lock:
            fn = None
            if full:
                fn = getattr(detector, "reset", None)
            if not callable(fn):
                fn = getattr(detector, "reset_cooldown", None)
            if callable(fn):
                try:
                    fn()
                except Exception as exc:
                    logger.warning(
                        f"audio cue detector reset failed: {type(exc).__name__}: {exc}"
                    )

    def reset_cooldown(self) -> None:
        """清空检测器冷却与去重锁存（保留事件队列与环形缓冲）。"""
        self._reset_detector(full=False)

    def reset(self) -> None:
        """清空事件队列与检测器全部状态。"""
        self._drain_events()
        self._reset_detector(full=True)

    # ---------------- 采集线程 ----------------

    def _create_capture(self, process_name, hwnd, pid) -> Any:
        factory = self.capture_factory or ProcessLoopbackCapture
        return factory(
            process_name=process_name,
            hwnd=hwnd,
            pid=pid,
            exe_path_prefix=self.exe_path_prefix,
            output_rate=self.sample_rate,
            chunk_ms=self.chunk_ms,
        )

    @staticmethod
    def _safe_capture_stop(capture: Any) -> None:
        try:
            stop = getattr(capture, "stop", None)
            if callable(stop):
                stop()
        except Exception:
            pass

    @staticmethod
    def _capture_alive(capture: Any) -> bool:
        fn = getattr(capture, "is_alive", None)
        if not callable(fn):
            return True
        try:
            return bool(fn())
        except Exception:
            return False

    @staticmethod
    def _capture_error(capture: Any) -> str | None:
        try:
            err = getattr(capture, "error", None)
        except Exception:
            return None
        return str(err) if err else None

    def _pump(self, capture: Any, stop_event: threading.Event) -> str | None:
        detector = self._detector
        detector_errors = 0
        while not stop_event.is_set():
            try:
                chunk = capture.read(self.read_timeout)
            except Exception as exc:
                return f"audio read failed: {type(exc).__name__}: {exc}"
            if chunk is None:
                if not self._capture_alive(capture):
                    return self._capture_error(capture) or "audio capture stopped"
                continue
            try:
                with self._detector_lock:
                    kind = detector.process_chunk(chunk)
            except Exception as exc:
                detector_errors += 1
                if detector_errors <= 3:
                    logger.warning(
                        f"audio cue detector error: {type(exc).__name__}: {exc}"
                    )
                continue
            if kind:
                self._push_event(str(kind))
        return None

    def _worker(
        self,
        process_name: str | None,
        hwnd: int | None,
        pid: int | None,
        stop_event: threading.Event,
        started_event: threading.Event,
    ) -> None:
        first_attempt = True
        restarts_used = 0
        while not stop_event.is_set():
            capture = None
            started = False
            err: str | None = None
            try:
                capture = self._create_capture(process_name, hwnd, pid)
                started = bool(capture.start())
                if started and not self._capture_alive(capture):
                    started = False
                    err = self._capture_error(capture) or "audio capture is not alive after start"
                elif not started:
                    err = self._capture_error(capture) or "audio capture failed to start"
            except Exception as exc:
                started = False
                err = f"audio capture setup failed: {type(exc).__name__}: {exc}"
                if capture is not None:
                    detail = self._capture_error(capture)
                    if detail:
                        err = f"{err} ({detail})"
            if not started:
                if capture is not None:
                    self._safe_capture_stop(capture)
                if first_attempt:
                    with self._state_lock:
                        self._status = "error"
                        self._error = str(err or "audio capture failed to start")
                        self._capture = None
                        self._start_result = False
                        if self._thread is threading.current_thread():
                            self._thread = None
                        self._stop_event = None
                    started_event.set()
                    return
                if not self.auto_restart or restarts_used >= self.max_restarts:
                    with self._state_lock:
                        self._status = "error"
                        self._error = str(err or "audio capture failed to restart")
                        self._capture = None
                        if self._thread is threading.current_thread():
                            self._thread = None
                        self._stop_event = None
                    started_event.set()
                    return
                restarts_used += 1
                with self._state_lock:
                    self._status = "reconnecting"
                    self._error = str(err or "audio capture failed to restart")
                if stop_event.wait(self.restart_delay):
                    break
                continue
            if stop_event.is_set():
                self._safe_capture_stop(capture)
                break
            with self._state_lock:
                self._capture = capture
                self._status = "running"
                self._error = None
            self._reset_detector(full=True)
            if first_attempt:
                first_attempt = False
                with self._state_lock:
                    self._start_result = True
            started_event.set()
            pump_error = self._pump(capture, stop_event)
            self._safe_capture_stop(capture)
            with self._state_lock:
                if self._capture is capture:
                    self._capture = None
            if stop_event.is_set():
                break
            err = pump_error or self._capture_error(capture) or "audio capture stopped unexpectedly"
            if not self.auto_restart or restarts_used >= self.max_restarts:
                with self._state_lock:
                    self._status = "error"
                    self._error = str(err)
                break
            restarts_used += 1
            with self._state_lock:
                self._status = "reconnecting"
                self._error = str(err)
            if stop_event.wait(self.restart_delay):
                break
        with self._state_lock:
            if stop_event.is_set() and self._status not in ("error", "unavailable"):
                self._status = "stopped"
                self._error = None
            self._capture = None
            if self._thread is threading.current_thread():
                self._thread = None
                self._stop_event = None
        started_event.set()
