"""flash_audio 离线测试（unittest + mock，不打开真实音频设备、不启动游戏）。

覆盖：WAV 模板读写/重采样、模板 NCC 匹配（噪声/任意 chunk 切分/红黄区分/阈值/冷却/同段去重）、
无模板频谱兜底（频带比/频谱通量）、PID/窗口解析、进程回环采集的失败降级与 fake COM 分块流、
FlashAudioMonitor 的注入/线程/poll_nowait/poll/status/error/stop 幂等限时/reset_cooldown。
所有测试确定性且快速；写 WAV 落在自建临时目录并在 tearDown 清理。
"""

import ctypes
import os
import queue
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks.combat import flash_audio as fa


def make_tmpdir():
    path = os.path.join(tempfile.gettempdir(), f"oksp_flash_audio_{os.getpid()}_{time.time_ns()}")
    os.makedirs(path)
    return path


def tone(freqs, duration, sample_rate=16000, amplitude=0.35, fade=0.008, phases=None):
    if isinstance(freqs, (int, float)):
        freqs = [freqs]
    n = int(round(sample_rate * duration))
    t = np.arange(n, dtype=np.float64) / float(sample_rate)
    x = np.zeros(n, dtype=np.float64)
    for index, freq in enumerate(freqs):
        phase = (phases[index] if phases else 0.0) + 0.37 * index
        x += np.sin(2.0 * np.pi * freq * t + phase)
    x /= float(len(freqs))
    x *= amplitude
    fade_n = min(n // 4, max(1, int(round(fade * sample_rate))))
    if fade_n > 0:
        ramp = np.linspace(0.0, 1.0, fade_n)
        x[:fade_n] *= ramp
        x[-fade_n:] *= ramp[::-1]
    return x.astype(np.float32)


def make_cues(sample_rate=16000):
    yellow = tone((1800.0, 2700.0), 0.12, sample_rate)
    red = tone((700.0, 1100.0, 2300.0), 0.14, sample_rate)
    return yellow, red


def render_stream(events, seconds, sample_rate=16000, noise_amplitude=0.02, seed=7):
    rng = np.random.default_rng(seed)
    n = int(round(sample_rate * seconds))
    stream = rng.normal(0.0, noise_amplitude, n).astype(np.float32)
    for start_seconds, cue, amplitude in events:
        start = int(round(start_seconds * sample_rate))
        scaled = cue.astype(np.float32) * np.float32(amplitude)
        count = min(scaled.size, n - start)
        if count > 0:
            stream[start : start + count] += scaled[:count]
    return stream


def feed_chunks(detector, samples, chunk_sizes):
    events = []
    pos = 0
    index = 0
    n = int(samples.shape[0])
    while pos < n:
        size = int(chunk_sizes[index % len(chunk_sizes)])
        index += 1
        chunk = samples[pos : pos + size]
        count = int(chunk.shape[0])
        if count <= 0:
            break
        pos += count
        kind = detector.process_chunk(chunk)
        if kind is not None:
            events.append((pos / float(detector.sample_rate), kind))
    return events


def wait_until(predicate, timeout=2.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def collect_events(monitor, expected, timeout=2.0):
    events = []
    deadline = time.monotonic() + timeout
    while len(events) < expected and time.monotonic() < deadline:
        events.extend(monitor.poll_nowait())
        if len(events) < expected:
            time.sleep(0.005)
    events.extend(monitor.poll_nowait())
    return events


def wait_poll(monitor, timeout=2.0, nowait=True):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        kind = monitor.poll(timeout=0.0, nowait=nowait)
        if kind is not None:
            return kind
        time.sleep(0.005)
    return monitor.poll(timeout=0.0, nowait=nowait)


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmpdir = make_tmpdir()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def wav_path(self, name):
        return os.path.join(self.tmpdir, name)

    def write_cue_wavs(self, sample_rate=16000):
        yellow, red = make_cues(sample_rate)
        ypath = fa.write_wav_mono(self.wav_path("yellow.wav"), yellow, sample_rate)
        rpath = fa.write_wav_mono(self.wav_path("red.wav"), red, sample_rate)
        return str(ypath), str(rpath), yellow, red


class WavAndResampleTest(TempDirTestCase):
    def test_float32_write_and_load_roundtrip(self):
        sample_rate = 16000
        x = tone([440.0, 880.0], 0.1, sample_rate)
        path = fa.write_wav_mono(self.wav_path("roundtrip.wav"), x, sample_rate)
        loaded, rate = fa.load_wav_mono(path)
        self.assertEqual(rate, sample_rate)
        self.assertEqual(loaded.dtype, np.float32)
        self.assertEqual(loaded.shape, x.shape)
        np.testing.assert_allclose(loaded, x, atol=1e-6)

    def test_pcm16_and_resample_on_load(self):
        sample_rate = 16000
        x = tone([440.0], 0.1, sample_rate)
        path = fa.write_wav_mono(self.wav_path("pcm16.wav"), x, sample_rate, encoding="pcm16")
        loaded, rate = fa.load_wav_mono(path)
        self.assertEqual(rate, sample_rate)
        self.assertLessEqual(float(np.max(np.abs(loaded - x))), 4.0 / 32768.0)
        resampled, new_rate = fa.load_wav_mono(path, 48000)
        self.assertEqual(new_rate, 48000)
        self.assertEqual(resampled.dtype, np.float32)
        self.assertAlmostEqual(resampled.size, loaded.size * 3, delta=3)
        spectrum = np.abs(np.fft.rfft(resampled.astype(np.float64) * np.hanning(resampled.size)))
        freqs = np.fft.rfftfreq(resampled.size, d=1.0 / 48000)
        peak = float(freqs[int(np.argmax(spectrum))])
        self.assertAlmostEqual(peak, 440.0, delta=20.0)

    def test_stereo_and_24bit_pcm_downmix(self):
        sample_rate = 16000
        left = np.array([0.5, -0.5, 0.25, -0.25], dtype=np.float64)
        right = np.array([0.0, 0.5, 0.25, -0.75], dtype=np.float64)
        inter = np.empty(left.size * 2, dtype="<i2")
        inter[0::2] = np.round(left * 32767.0).astype("<i2")
        inter[1::2] = np.round(right * 32767.0).astype("<i2")
        data = inter.tobytes()
        fmt = struct.pack("<HHIIHH", fa.WAVE_FORMAT_PCM, 2, sample_rate, sample_rate * 4, 4, 16)
        blob = (
            b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data)) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(data)) + data
        )
        stereo_path = Path(self.wav_path("stereo.wav"))
        stereo_path.write_bytes(blob)
        mono, rate = fa.load_wav_mono(stereo_path)
        self.assertEqual(rate, sample_rate)
        np.testing.assert_allclose(mono, (left + right) / 2.0, atol=4.0 / 32768.0)
        # 24-bit PCM little-endian signed
        values = [0, 0.5, -0.5, 1.0, -1.0]
        raw = b"".join(
            int(round(v * 8388607.0)).__and__(0xFFFFFF).to_bytes(3, "little") for v in values
        )
        fmt24 = struct.pack("<HHIIHH", fa.WAVE_FORMAT_PCM, 1, sample_rate, sample_rate * 3, 3, 24)
        blob24 = (
            b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt24) + 8 + len(raw)) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt24)) + fmt24
            + b"data" + struct.pack("<I", len(raw)) + raw
        )
        path24 = Path(self.wav_path("pcm24.wav"))
        path24.write_bytes(blob24)
        loaded24, _ = fa.load_wav_mono(path24)
        np.testing.assert_allclose(loaded24, np.array(values, dtype=np.float32), atol=2e-6)

    def test_invalid_wav_inputs_raise_value_error(self):
        bad = Path(self.wav_path("bad.wav"))
        bad.write_bytes(b"not a wav file at all")
        with self.assertRaises(ValueError):
            fa.load_wav_mono(bad)
        fmt = struct.pack("<HHIIHH", 2, 1, 16000, 8000, 1, 4)
        blob = b"RIFF" + struct.pack("<I", 4 + 24 + 16) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", 4) + b"\x00" * 4
        unsupported = Path(self.wav_path("unsupported.wav"))
        unsupported.write_bytes(blob)
        with self.assertRaises(ValueError):
            fa.load_wav_mono(unsupported)
        with self.assertRaises(FileNotFoundError):
            fa.load_wav_mono(self.wav_path("missing.wav"))
        with self.assertRaises(ValueError):
            fa.write_wav_mono(self.wav_path("empty.wav"), np.zeros(0, dtype=np.float32), 16000)
        with self.assertRaises(ValueError):
            fa.write_wav_mono(self.wav_path("nan.wav"), np.array([0.0, np.nan]), 16000)
        with self.assertRaises(ValueError):
            fa.write_wav_mono(self.wav_path("enc.wav"), np.zeros(8, dtype=np.float32), 16000, encoding="mp3")

    def test_resample_audio_and_stream_resampler(self):
        src = tone([1000.0], 0.1, 48000, amplitude=0.5)
        down = fa.resample_audio(src, 48000, 16000)
        self.assertEqual(down.dtype, np.float32)
        self.assertAlmostEqual(down.size, src.size / 3.0, delta=2)
        spectrum = np.abs(np.fft.rfft(down.astype(np.float64) * np.hanning(down.size)))
        freqs = np.fft.rfftfreq(down.size, d=1.0 / 16000)
        self.assertAlmostEqual(float(freqs[int(np.argmax(spectrum))]), 1000.0, delta=40.0)
        same = fa.resample_audio(src, 48000, 48000)
        np.testing.assert_allclose(same, src, atol=1e-6)
        self.assertEqual(fa.resample_audio(np.zeros(0), 16000, 48000).size, 0)
        up = fa.resample_audio(tone([1000.0], 0.05, 16000), 16000, 48000)
        self.assertAlmostEqual(up.size, 0.05 * 48000, delta=3)
        resampler = fa._StreamResampler(48000, 16000)
        pieces = [resampler.process(src[i * 480 : (i + 1) * 480]) for i in range(10)]
        streamed = np.concatenate(pieces)
        self.assertAlmostEqual(streamed.size, (480 * 10) // 3, delta=3)
        self.assertEqual(streamed.dtype, np.float32)
        spectrum2 = np.abs(np.fft.rfft(streamed.astype(np.float64) * np.hanning(streamed.size)))
        freqs2 = np.fft.rfftfreq(streamed.size, d=1.0 / 16000)
        self.assertAlmostEqual(float(freqs2[int(np.argmax(spectrum2))]), 1000.0, delta=50.0)
        with self.assertRaises(ValueError):
            fa.resample_audio(src, 0, 16000)
        with self.assertRaises(ValueError):
            fa.resample_audio(src, 16000, -1)

    def test_decode_packet_and_chunk_assembler(self):
        left = np.array([0.5, -0.5, 1.5, -2.0], dtype=np.float32)
        right = np.array([0.0, 0.5, 2.0, 2.0], dtype=np.float32)
        inter = np.empty(8, dtype="<f4")
        inter[0::2] = left
        inter[1::2] = right
        mono = fa._decode_packet(inter.tobytes(), 4, True, 2)
        np.testing.assert_allclose(mono, np.array([0.25, 0.0, 1.0, 0.0], dtype=np.float32), atol=1e-6)
        pcm = np.array([16384, -16384, 32767, -32768, 0, 0], dtype="<i2")
        mono16 = fa._decode_packet(pcm.tobytes(), 2, False, 2)
        np.testing.assert_allclose(mono16, np.array([0.0, 0.0], dtype=np.float32), atol=1e-4)
        mono16b = fa._decode_packet(np.array([16384, 0], dtype="<i2").tobytes(), 1, False, 2)
        np.testing.assert_allclose(mono16b, np.array([0.25], dtype=np.float32), atol=1e-4)
        bad = np.array([np.nan, np.inf, -np.inf, 0.25], dtype="<f4")
        mono_bad = fa._decode_packet(bad.tobytes(), 4, True, 1)
        self.assertTrue(bool(np.all(np.isfinite(mono_bad))))
        np.testing.assert_allclose(
            mono_bad, np.array([0.0, 1.0, -1.0, 0.25], dtype=np.float32), atol=1e-6
        )
        assembler = fa._ChunkAssembler(4)
        self.assertEqual(assembler.process(np.array([1, 2, 3], dtype=np.float32)), [])
        chunks1 = assembler.process(np.array([4, 5, 6], dtype=np.float32))
        self.assertEqual(len(chunks1), 1)
        np.testing.assert_array_equal(chunks1[0], np.array([1, 2, 3, 4], dtype=np.float32))
        chunks2 = assembler.process(np.array([7, 8, 9, 10, 11], dtype=np.float32))
        self.assertEqual(len(chunks2), 1)
        np.testing.assert_array_equal(chunks2[0], np.array([5, 6, 7, 8], dtype=np.float32))
        self.assertEqual(assembler.process(np.array([], dtype=np.float32)), [])


class TemplateDetectorTest(TempDirTestCase):
    def test_wav_templates_detect_yellow_red_yellow_under_noise_and_irregular_chunks(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream(
            [(0.40, yellow, 1.0), (0.90, red, 1.0), (1.40, yellow, 1.0)], 1.70
        )
        detector = fa.AudioCueDetector(
            {"yellow": ypath, "red": rpath}, sample_rate=16000, cooldown_seconds=0.25
        )
        self.assertEqual(detector.mode, "template")
        events = feed_chunks(detector, stream, [37, 640, 1, 333, 160, 511])
        self.assertEqual([kind for _, kind in events], ["yellow", "red", "yellow"])
        for (when, kind), expected in zip(events, (0.40, 0.90, 1.40)):
            self.assertGreaterEqual(when, expected - 0.01)
            self.assertLessEqual(when, expected + 0.25, f"{kind} detected too late at {when}")
        self.assertGreater(detector.last_scores["yellow"], 0.5)

    def test_chunk_size_invariance(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream([(0.35, yellow, 1.0), (0.85, red, 1.0)], 1.5)
        for sizes in ([160], [320], [960], [17, 223, 800], [4800]):
            with self.subTest(chunk_sizes=sizes):
                detector = fa.AudioCueDetector(
                    {"yellow": ypath, "red": rpath}, sample_rate=16000, cooldown_seconds=0.2
                )
                events = feed_chunks(detector, stream, sizes)
                self.assertEqual([kind for _, kind in events], ["yellow", "red"])

    def test_single_large_chunk_evaluates_each_hop_and_keeps_early_cue(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream([(0.20, yellow, 1.0)], 1.0)
        detector = fa.AudioCueDetector(
            {"yellow": ypath, "red": rpath}, sample_rate=16000, cooldown_seconds=0.25
        )
        # 旧实现把整块直接塞进环形缓冲后只在块尾评估一次，0.20s 的提示音会被丢掉
        self.assertEqual(detector.process_chunk(stream), "yellow")

    def test_red_and_yellow_discrimination(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        red_stream = render_stream([(0.35, red, 1.0)], 0.6)
        det = fa.AudioCueDetector({"yellow": ypath, "red": rpath}, sample_rate=16000)
        events = feed_chunks(det, red_stream, [320])
        self.assertEqual([kind for _, kind in events], ["red"])
        self.assertGreater(det.last_scores["red"], det.last_scores["yellow"])
        self.assertLess(det.last_scores["yellow"], 0.55)
        only_yellow = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000)
        no_events = feed_chunks(only_yellow, red_stream, [320])
        self.assertEqual(no_events, [])
        yellow_stream = render_stream([(0.35, yellow, 1.0)], 0.9)
        self.assertEqual(
            [kind for _, kind in feed_chunks(fa.AudioCueDetector({"yellow": ypath, "red": rpath}, sample_rate=16000), yellow_stream, [320])],
            ["yellow"],
        )

    def test_cooldown_and_same_segment_dedupe(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream([(0.30, yellow, 1.0), (1.00, yellow, 1.0)], 1.7)
        blocked = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000, cooldown_seconds=0.9)
        events_blocked = feed_chunks(blocked, stream, [320])
        self.assertEqual([kind for _, kind in events_blocked], ["yellow"])
        allowed = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000, cooldown_seconds=0.2)
        events_allowed = feed_chunks(allowed, stream, [320])
        self.assertEqual([kind for _, kind in events_allowed], ["yellow", "yellow"])
        # 连续重复的黄光提示音（同段）只触发一次，冷却小于窗口也不重复
        looped = np.tile(yellow, 12)  # 1.44s 连续提示音
        tail = render_stream([(0.75, yellow, 1.0)], 1.2, noise_amplitude=0.01, seed=5)
        combined = np.concatenate([looped, tail])
        dedupe = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000, cooldown_seconds=0.15)
        events = feed_chunks(dedupe, combined, [320])
        self.assertEqual([kind for _, kind in events], ["yellow", "yellow"])
        first_time = events[0][0]
        second_time = events[1][0]
        self.assertLess(first_time, 0.6)
        self.assertGreater(second_time, 1.44 + 0.75)

    def test_noise_only_and_thresholds(self):
        ypath, rpath, _, _ = self.write_cue_wavs()
        noise = render_stream([], 1.5, noise_amplitude=0.03, seed=13)
        det = fa.AudioCueDetector({"yellow": ypath, "red": rpath}, sample_rate=16000)
        self.assertEqual(feed_chunks(det, noise, [320]), [])
        self.assertLess(det.last_scores["yellow"], 0.55)
        self.assertLess(det.last_scores["red"], 0.55)
        stream = render_stream([(0.35, tone((1800.0, 2700.0), 0.12, 16000), 1.0)], 0.9)
        strict = fa.AudioCueDetector(
            {"yellow": ypath, "red": rpath},
            sample_rate=16000,
            thresholds={"yellow": 1.0, "red": 1.0},
        )
        self.assertEqual(feed_chunks(strict, stream, [320]), [])
        per_kind = fa.AudioCueDetector(
            {"yellow": ypath, "red": rpath},
            sample_rate=16000,
            thresholds={"yellow": 1.0},
        )
        red_stream = render_stream([(0.35, make_cues()[1], 1.0)], 0.9)
        self.assertEqual(
            [kind for _, kind in feed_chunks(per_kind, red_stream, [320])], ["red"]
        )

    def test_template_array_48k_wav_resampling_and_48k_stream(self):
        yellow, red = make_cues(16000)
        det_array = fa.AudioCueDetector({"yellow": yellow}, sample_rate=16000)
        stream = render_stream([(0.35, yellow, 1.0)], 0.9)
        self.assertEqual(
            [kind for _, kind in feed_chunks(det_array, stream, [320])], ["yellow"]
        )
        yellow48k = tone((1800.0, 2700.0), 0.12, 48000)
        path48 = fa.write_wav_mono(self.wav_path("yellow48k.wav"), yellow48k, 48000)
        det_from_48k = fa.AudioCueDetector({"yellow": str(path48)}, sample_rate=16000)
        self.assertEqual(
            [kind for _, kind in feed_chunks(det_from_48k, stream, [320])], ["yellow"]
        )
        stream48 = render_stream([(0.35, yellow48k, 1.0)], 0.85, sample_rate=48000)
        det48 = fa.AudioCueDetector({"yellow": str(path48)}, sample_rate=48000)
        events48 = feed_chunks(det48, stream48, [960])
        self.assertEqual([kind for _, kind in events48], ["yellow"])

    def test_reset_cooldown_and_reset(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream([(0.30, yellow, 1.0), (1.05, yellow, 1.0)], 1.7)
        det = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000, cooldown_seconds=5.0)
        first_part = stream[: int(0.85 * 16000)]
        second_part = stream[int(0.85 * 16000) :]
        self.assertEqual([kind for _, kind in feed_chunks(det, first_part, [320])], ["yellow"])
        det.reset_cooldown()
        self.assertEqual([kind for _, kind in feed_chunks(det, second_part, [320])], ["yellow"])
        det.reset()
        self.assertEqual(det.last_scores, {})
        self.assertIsNone(det.process_chunk(np.zeros(100, dtype=np.float32)))
        self.assertEqual([kind for _, kind in feed_chunks(det, stream, [320])], ["yellow"])

    def test_invalid_and_edge_inputs(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        disabled = fa.AudioCueDetector(None, sample_rate=16000, spectral_fallback=False)
        self.assertEqual(disabled.mode, "disabled")
        self.assertIsNone(disabled.process_chunk(None))
        self.assertIsNone(disabled.process_chunk(np.zeros(0, dtype=np.float32)))
        self.assertIsNone(disabled.process_chunk(render_stream([], 0.5)))
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": np.zeros(2000, dtype=np.float32)}, sample_rate=16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": np.ones(2000, dtype=np.float32)}, sample_rate=16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": np.array([0.0], dtype=np.float32)}, sample_rate=16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(
                {"yellow": np.array([0.0, np.nan, 1.0], dtype=np.float32)}, sample_rate=16000
            )
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": np.ones((2, 100), dtype=np.float32)}, sample_rate=16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": self.wav_path("missing.wav")}, sample_rate=16000)
        bad_wav = Path(self.wav_path("bad.wav"))
        bad_wav.write_bytes(b"junk")
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": str(bad_wav)}, sample_rate=16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, threshold=0.0)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, threshold=1.5)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, cooldown_seconds=-1.0)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, release_ratio=0.0)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, hop_seconds=0.0)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, sample_rate=0)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector({"yellow": ypath}, thresholds={"blue": 0.5})
        det = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000)
        self.assertIsNone(det.process_chunk(None))
        self.assertIsNone(det.process_chunk(np.zeros(0, dtype=np.float32)))
        det.process_chunk(np.array([np.nan, np.inf, -np.inf, 0.1] * 80, dtype=np.float32))
        with self.assertRaises(ValueError):
            det.process_chunk(np.zeros((2, 2, 2), dtype=np.float32))
        with self.assertRaises(ValueError):
            det.process_chunk("not audio")
        stereo_stream = render_stream([(0.35, yellow, 1.0)], 0.9)
        stereo_frames = np.stack([stereo_stream, stereo_stream], axis=1)
        det_stereo = fa.AudioCueDetector({"yellow": ypath}, sample_rate=16000)
        self.assertEqual(
            [kind for _, kind in feed_chunks(det_stereo, stereo_frames, [320])], ["yellow"]
        )
        with self.assertRaises(ValueError):
            fa.AudioCueDetector("not-a-mapping", sample_rate=16000)


class SpectralFallbackTest(TempDirTestCase):
    def test_transient_detected_and_noise_ignored(self):
        detector = fa.AudioCueDetector(None, sample_rate=16000, cooldown_seconds=0.25)
        self.assertEqual(detector.mode, "spectral")
        burst = tone([2500.0], 0.05, 16000, amplitude=0.3, fade=0.002)
        stream = render_stream([(0.35, burst, 1.0), (0.95, burst, 1.0)], 1.5, noise_amplitude=0.02)
        events = feed_chunks(detector, stream, [160, 320, 500])
        self.assertEqual([kind for _, kind in events], ["cue", "cue"])
        for (when, _kind), expected in zip(events, (0.35, 0.95)):
            self.assertGreaterEqual(when, expected)
            self.assertLessEqual(when, expected + 0.25)
        noise = render_stream([], 1.5, noise_amplitude=0.03, seed=11)
        clean = fa.AudioCueDetector(None, sample_rate=16000)
        self.assertEqual(feed_chunks(clean, noise, [160]), [])
        self.assertIsNotNone(clean.last_spectral)
        self.assertLess(clean.last_spectral.flux, 0.40)

    def test_band_ratio_and_flux_configuration(self):
        config = fa.SpectralConfig(
            band_rules=(fa.BandRatioRule(2000.0, 3000.0, 0.85),),
            flux_threshold=0.35,
            min_rms=0.004,
        )
        detector = fa.AudioCueDetector(
            None, sample_rate=16000, spectral_kind="yellow", spectral_config=config
        )
        burst_2500 = tone([2500.0], 0.05, 16000, amplitude=0.3, fade=0.002)
        stream_ok = render_stream([(0.35, burst_2500, 1.0)], 0.9, noise_amplitude=0.02)
        self.assertEqual(
            [kind for _, kind in feed_chunks(detector, stream_ok, [160])], ["yellow"]
        )
        burst_500 = tone([500.0], 0.05, 16000, amplitude=0.3, fade=0.002)
        stream_bad_band = render_stream([(0.35, burst_500, 1.0)], 0.9, noise_amplitude=0.02)
        detector2 = fa.AudioCueDetector(
            None, sample_rate=16000, spectral_kind="yellow", spectral_config=config
        )
        self.assertEqual(feed_chunks(detector2, stream_bad_band, [160]), [])
        high_flux = fa.AudioCueDetector(
            None,
            sample_rate=16000,
            spectral_config={"flux_threshold": 1.01, "band_rules": [{"low_hz": 2000.0, "high_hz": 3000.0, "min_ratio": 0.5}]},
        )
        self.assertEqual(feed_chunks(high_flux, stream_ok, [160]), [])
        with self.assertRaises(ValueError):
            fa.SpectralConfig(band_rules=())
        with self.assertRaises(ValueError):
            fa.BandRatioRule(3000.0, 2000.0, 0.5)
        with self.assertRaises(ValueError):
            fa.SpectralConfig(hop_seconds=0.05, frame_seconds=0.02)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(None, spectral_config={"unknown_key": 1})
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(None, spectral_config={"band_rules": [{"low_hz": 5}]})
        spectral = fa.SpectralCueDetector(16000, config)
        spectral_clip = render_stream(
            [(0.07, burst_2500, 0.8)], 0.20, noise_amplitude=0.02
        )
        metrics = spectral.analyze(spectral_clip)
        self.assertIsInstance(metrics, fa.SpectralMetrics)
        self.assertTrue(metrics.detected)
        self.assertGreaterEqual(metrics.rms, 0.004)
        self.assertEqual(len(metrics.band_ratios), 1)
        self.assertTrue(spectral.detect(spectral_clip))
        self.assertFalse(spectral.detect(np.zeros(0, dtype=np.float32)))

    def test_spectral_fallback_disabled_returns_none(self):
        detector = fa.AudioCueDetector(None, sample_rate=16000, spectral_fallback=False)
        burst = tone([2500.0], 0.05, 16000, amplitude=0.3)
        stream = render_stream([(0.35, burst, 1.0)], 0.9)
        self.assertEqual(feed_chunks(detector, stream, [160]), [])


class CaptureHelpersTest(unittest.TestCase):
    def test_resolve_target_pid_explicit_and_process_name(self):
        self.assertEqual(fa.resolve_target_pid(pid=123), 123)
        with self.assertRaises(fa.ProcessNotFoundError):
            fa.resolve_target_pid(pid=0)
        with self.assertRaises(fa.ProcessNotFoundError):
            fa.resolve_target_pid(process_name="   ")
        procs = [
            SimpleNamespace(info={"pid": 200, "name": "Game.exe"}),
            SimpleNamespace(info={"pid": 120, "name": "game.exe"}),
            SimpleNamespace(info={"pid": 300, "name": "other.exe"}),
            SimpleNamespace(info={"pid": 400, "name": None}),
            SimpleNamespace(info=None, pid=500),
        ]
        procs[4].name = lambda: "GAME.EXE"
        with mock.patch.object(fa.psutil, "process_iter", return_value=procs) as mocked:
            self.assertEqual(fa.resolve_target_pid(process_name="Game.exe"), 120)
            self.assertEqual(fa.resolve_target_pid(process_name="game.exe"), 120)
            mocked.assert_called()
        with mock.patch.object(fa.psutil, "process_iter", return_value=procs):
            with self.assertRaises(fa.ProcessNotFoundError) as ctx:
                fa.resolve_target_pid(process_name="missing.exe")
            self.assertIn("missing.exe", str(ctx.exception))
        with mock.patch.object(fa.psutil, "process_iter", side_effect=RuntimeError("psutil boom")):
            with self.assertRaises(fa.ProcessNotFoundError):
                fa.resolve_target_pid(process_name="Game.exe")
        assets = ROOT / "assets"
        good_exe = str(assets / "templates" / "Game.exe")
        other_exe = str(ROOT / "tasks" / "Game.exe")
        procs_with_exe = [
            SimpleNamespace(info={"pid": 700, "name": "Game.exe", "exe": other_exe}),
            SimpleNamespace(info={"pid": 800, "name": "Game.exe", "exe": good_exe}),
            SimpleNamespace(info={"pid": 900, "name": "Game.exe"}),
        ]
        with mock.patch.object(fa.psutil, "process_iter", return_value=procs_with_exe):
            self.assertEqual(
                fa.resolve_target_pid(process_name="Game.exe", exe_path_prefix=str(assets)),
                800,
            )
        with mock.patch.object(fa.psutil, "process_iter", return_value=procs_with_exe):
            with self.assertRaises(fa.ProcessNotFoundError) as ctx:
                fa.resolve_target_pid(
                    process_name="Game.exe", exe_path_prefix=str(ROOT / "missing")
                )
            self.assertIn("under", str(ctx.exception))

    def test_resolve_target_pid_hwnd_and_foreground_window(self):
        with mock.patch.object(fa, "_get_window_pid", return_value=321) as mocked:
            self.assertEqual(fa.resolve_target_pid(hwnd=555), 321)
            mocked.assert_called_once_with(555)
        with mock.patch.object(fa, "_get_window_pid", return_value=0):
            with self.assertRaises(fa.ProcessNotFoundError):
                fa.resolve_target_pid(hwnd=555)
        with self.assertRaises(fa.ProcessNotFoundError):
            fa.resolve_target_pid(hwnd=0)
        with mock.patch.object(fa, "_get_foreground_window", return_value=777), mock.patch.object(
            fa, "_get_window_pid", return_value=888
        ) as mocked_pid:
            self.assertEqual(fa.resolve_target_pid(), 888)
            mocked_pid.assert_called_once_with(777)
        with mock.patch.object(fa, "_get_foreground_window", return_value=0):
            with self.assertRaises(fa.ProcessNotFoundError):
                fa.resolve_target_pid()

    def test_native_event_helpers_set_win32_types(self):
        if fa.wintypes is None:
            self.skipTest("Windows wintypes unavailable")

        class FakeFunc:
            def __init__(self, result):
                self.result = result
                self.restype = None
                self.argtypes = None
                self.calls = []

            def __call__(self, *args):
                self.calls.append(args)
                return self.result

        create = FakeFunc(4242)
        wait = FakeFunc(0)
        close = FakeFunc(1)
        k32 = SimpleNamespace(CreateEventW=create, WaitForSingleObject=wait, CloseHandle=close)
        with mock.patch.object(fa, "_get_kernel32", return_value=k32):
            self.assertEqual(fa._native_create_event(), 4242)
            self.assertEqual(create.restype, fa.wintypes.HANDLE)
            self.assertEqual(create.argtypes[1:3], [fa.wintypes.BOOL, fa.wintypes.BOOL])
            fa._native_wait_event(4242, 20)
            self.assertEqual(wait.restype, fa.wintypes.DWORD)
            self.assertEqual(wait.argtypes, [fa.wintypes.HANDLE, fa.wintypes.DWORD])
            self.assertEqual(wait.calls, [(4242, 20)])
            fa._native_close_event(4242)
            self.assertEqual(close.restype, fa.wintypes.BOOL)
            self.assertEqual(close.argtypes, [fa.wintypes.HANDLE])
            self.assertEqual(close.calls, [(4242,)])

    def test_probe_process_loopback_variants(self):
        with mock.patch.object(fa.sys, "platform", "linux"):
            ok, reason = fa.probe_process_loopback()
            self.assertFalse(ok)
            self.assertIn("Windows", reason)
        with mock.patch.object(fa.sys, "platform", "win32"), mock.patch.object(
            fa, "comtypes", object()
        ), mock.patch.object(fa, "wintypes", object()), mock.patch.object(
            fa.sys, "getwindowsversion", create=True, return_value=SimpleNamespace(build=17763)
        ), mock.patch.object(fa, "_get_activate_fn", return_value=lambda: None):
            ok, reason = fa.probe_process_loopback()
            self.assertFalse(ok)
            self.assertIn("19041", reason)
            self.assertIn("17763", reason)
        with mock.patch.object(fa.sys, "platform", "win32"), mock.patch.object(
            fa, "comtypes", object()
        ), mock.patch.object(fa, "wintypes", object()), mock.patch.object(
            fa.sys, "getwindowsversion", create=True, return_value=SimpleNamespace(build=19045)
        ), mock.patch.object(
            fa, "_get_activate_fn", side_effect=fa.AudioCaptureError("mmdevapi missing for test")
        ):
            ok, reason = fa.probe_process_loopback()
            self.assertFalse(ok)
            self.assertIn("mmdevapi missing", reason)
        with mock.patch.object(fa.sys, "platform", "win32"), mock.patch.object(
            fa, "comtypes", object()
        ), mock.patch.object(fa, "wintypes", object()), mock.patch.object(
            fa.sys, "getwindowsversion", create=True, return_value=SimpleNamespace(build=19045)
        ), mock.patch.object(fa, "_get_activate_fn", return_value=lambda: None):
            ok, reason = fa.probe_process_loopback()
            self.assertTrue(ok)
            self.assertEqual(reason, "")

    def test_constructor_validation_and_initial_state(self):
        with self.assertRaises(ValueError):
            fa.ProcessLoopbackCapture(output_rate=0)
        with self.assertRaises(ValueError):
            fa.ProcessLoopbackCapture(chunk_ms=0)
        with self.assertRaises(ValueError):
            fa.ProcessLoopbackCapture(queue_size=0)
        with self.assertRaises(ValueError):
            fa.ProcessLoopbackCapture(start_timeout=0)
        with self.assertRaises(ValueError):
            fa.ProcessLoopbackCapture(process_check_interval=0)
        capture = fa.ProcessLoopbackCapture(pid=123, output_rate=16000, chunk_ms=20)
        self.assertEqual(capture.sample_rate, 16000)
        self.assertIsNone(capture.error)
        self.assertFalse(capture.is_alive())
        self.assertIsNone(capture.read(0))
        self.assertIsNone(capture.read(0.01))
        capture.stop()

    def test_capture_start_graceful_failures(self):
        with mock.patch.object(
            fa, "probe_process_loopback", return_value=(False, "platform=linux unsupported")
        ):
            capture = fa.ProcessLoopbackCapture(pid=123)
            self.assertFalse(capture.start())
            self.assertIn("platform=linux unsupported", capture.error)
            self.assertFalse(capture.is_alive())
            self.assertIsNone(capture.read(0))
            capture.stop()
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "resolve_target_pid", side_effect=fa.ProcessNotFoundError("process not found: 'Missing.exe'")
        ):
            capture = fa.ProcessLoopbackCapture(process_name="Missing.exe")
            self.assertFalse(capture.start())
            self.assertIn("process not found", capture.error)
            self.assertIsNone(capture.pid)
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "_com_initialize"
        ), mock.patch.object(fa, "_com_uninitialize") as uninit_mock, mock.patch.object(
            fa,
            "_activate_audio_client",
            side_effect=fa.AudioCaptureError(
                "WASAPI process loopback activation failed (HRESULT 0x80070490); no audio device"
            ),
        ):
            capture = fa.ProcessLoopbackCapture(pid=4321, start_timeout=1.0)
            started_at = time.monotonic()
            self.assertFalse(capture.start())
            self.assertLess(time.monotonic() - started_at, 1.5)
            self.assertIn("0x80070490", capture.error)
            self.assertIn("activation failed", capture.error)
            self.assertFalse(capture.is_alive())
            self.assertEqual(capture.pid, 4321)
            capture.stop()
            capture.stop()
            self.assertTrue(uninit_mock.called)
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "_com_initialize"
        ), mock.patch.object(fa, "_com_uninitialize"), mock.patch.object(
            fa, "_activate_audio_client", side_effect=fa.AudioCaptureError("injected resolver failure")
        ) as activator:
            capture = fa.ProcessLoopbackCapture(pid_resolver=lambda: 777, start_timeout=1.0)
            self.assertFalse(capture.start())
            self.assertEqual(capture.pid, 777)
            activator.assert_called_once()
            call_args = activator.call_args.args
            self.assertEqual(call_args[0], 777)

    def _fake_audio_client(self, packets, fmt="float32"):
        capture_client = FakeCaptureClient(packets)
        audio_client = FakeAudioClient(capture_client)
        return audio_client, capture_client

    def test_capture_streams_mono_chunks_with_fake_com(self):
        frames = 480  # 10ms @ 48kHz
        pattern = np.linspace(-0.8, 0.8, frames, dtype=np.float32)
        p0 = make_packet(pattern, np.zeros(frames, dtype=np.float32), frames=frames)
        p1 = make_packet(pattern, pattern, frames=frames)
        p2 = make_packet(np.zeros(frames, dtype=np.float32), np.zeros(frames, dtype=np.float32), frames=frames, flags=fa.AUDCLNT_BUFFERFLAGS_SILENT)
        p3 = make_packet(np.full(frames, 0.8, dtype=np.float32), np.zeros(frames, dtype=np.float32), frames=frames)
        audio_client, capture_client = self._fake_audio_client([p0, p1, p2, p3])
        expected = np.concatenate(
            [pattern * 0.5, (pattern + pattern) / 2.0, np.zeros(frames, dtype=np.float32), np.full(frames, 0.4, dtype=np.float32)]
        ).astype(np.float32)
        capture = fa.ProcessLoopbackCapture(
            pid=4242, output_rate=48000, chunk_ms=20, queue_size=8, start_timeout=1.0
        )
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "_com_initialize"
        ), mock.patch.object(fa, "_com_uninitialize") as uninit_mock, mock.patch.object(
            fa, "_native_create_event", return_value=99
        ), mock.patch.object(
            fa, "_native_wait_event", side_effect=lambda handle, ms: time.sleep(0.001)
        ), mock.patch.object(fa, "_native_close_event") as close_mock, mock.patch.object(
            fa, "_target_process_alive", return_value=True
        ), mock.patch.object(
            fa, "_activate_audio_client", return_value=audio_client
        ):
            self.assertTrue(capture.start())
            self.assertEqual(capture.pid, 4242)
            self.assertTrue(capture.is_alive())
            first = capture.read(timeout=1.0)
            second = capture.read(timeout=1.0)
            self.assertIsNotNone(first)
            self.assertIsNotNone(second)
            self.assertEqual(first.dtype, np.float32)
            self.assertEqual(first.shape, (960,))
            self.assertEqual(second.shape, (960,))
            np.testing.assert_allclose(np.concatenate([first, second]), expected, atol=1e-5)
            self.assertIsNone(capture.read(timeout=0.02))
            self.assertEqual(audio_client.started, 1)
            self.assertEqual(len(capture_client.release_calls), 4)
            capture.stop(timeout=1.0)
            self.assertFalse(capture.is_alive())
            self.assertIsNone(capture.error)
            self.assertGreaterEqual(audio_client.stopped, 1)
            self.assertTrue(close_mock.called)
            self.assertTrue(uninit_mock.called)

    def test_capture_16k_downsample_with_fake_com(self):
        frames = 480
        t = np.arange(4 * frames, dtype=np.float64) / 48000.0
        signal = (0.4 * np.sin(2.0 * np.pi * 1000.0 * t)).astype(np.float32)
        packets = []
        for index in range(4):
            segment = signal[index * frames : (index + 1) * frames]
            packets.append(make_packet(segment, segment, frames=frames))
        audio_client, _capture_client = self._fake_audio_client(packets)
        capture = fa.ProcessLoopbackCapture(
            pid=4343, output_rate=16000, chunk_ms=20, start_timeout=1.0
        )
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "_com_initialize"
        ), mock.patch.object(fa, "_com_uninitialize"), mock.patch.object(
            fa, "_native_create_event", return_value=7
        ), mock.patch.object(
            fa, "_native_wait_event", side_effect=lambda handle, ms: time.sleep(0.001)
        ), mock.patch.object(fa, "_native_close_event"), mock.patch.object(
            fa, "_target_process_alive", return_value=True
        ), mock.patch.object(
            fa, "_activate_audio_client", return_value=audio_client
        ):
            self.assertTrue(capture.start())
            chunks = []
            deadline = time.monotonic() + 2.0
            while len(chunks) < 2 and time.monotonic() < deadline:
                chunk = capture.read(timeout=0.5)
                if chunk is not None:
                    chunks.append(chunk)
            capture.stop(timeout=1.0)
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertEqual(chunk.dtype, np.float32)
            self.assertEqual(chunk.shape, (320,))
        combined = np.concatenate(chunks)
        spectrum = np.abs(np.fft.rfft(combined.astype(np.float64) * np.hanning(combined.size)))
        freqs = np.fft.rfftfreq(combined.size, d=1.0 / 16000)
        self.assertAlmostEqual(float(freqs[int(np.argmax(spectrum))]), 1000.0, delta=80.0)
        self.assertGreater(float(np.sqrt(np.mean(combined.astype(np.float64) ** 2))), 0.1)

    def test_capture_process_exit_sets_error(self):
        frames = 480
        packets = [make_packet(np.zeros(frames, dtype=np.float32), np.zeros(frames, dtype=np.float32), frames=frames)]
        audio_client, _capture_client = self._fake_audio_client(packets)
        capture = fa.ProcessLoopbackCapture(
            pid=4545, process_check_interval=0.02, start_timeout=1.0
        )
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa, "_com_initialize"
        ), mock.patch.object(fa, "_com_uninitialize"), mock.patch.object(
            fa, "_native_create_event", return_value=3
        ), mock.patch.object(
            fa, "_native_wait_event", side_effect=lambda handle, ms: time.sleep(0.002)
        ), mock.patch.object(fa, "_native_close_event"), mock.patch.object(
            fa, "_target_process_alive", return_value=False
        ), mock.patch.object(
            fa, "_activate_audio_client", return_value=audio_client
        ):
            self.assertTrue(capture.start())
            self.assertTrue(wait_until(lambda: not capture.is_alive(), timeout=1.0))
            self.assertIn("target process exited", capture.error or "")
            self.assertIn("4545", capture.error or "")
            capture.stop(timeout=1.0)


class FakeCaptureClient:
    def __init__(self, packets):
        self._packets = packets
        self._index = 0
        self._current = None
        self.release_calls = []

    def GetNextPacketSize(self):
        if self._current is not None:
            return self._current["frames"]
        if self._index >= len(self._packets):
            return 0
        return self._packets[self._index]["frames"]

    def GetBuffer(self):
        if self._current is None:
            self._current = self._packets[self._index]
            self._index += 1
        packet = self._current
        return packet["ptr"], packet["frames"], packet["flags"], 0, 0

    def ReleaseBuffer(self, frames):
        self.release_calls.append(int(frames))
        self._current = None


class FakeAudioClient:
    def __init__(self, capture_client):
        self.capture_client = capture_client
        self.initialize_calls = []
        self.event_handle = None
        self.started = 0
        self.stopped = 0

    def Initialize(self, *args):
        self.initialize_calls.append(args)

    def SetEventHandle(self, handle):
        self.event_handle = handle

    def GetService(self, riid):
        return self.capture_client

    def Start(self):
        self.started += 1

    def Stop(self):
        self.stopped += 1


def make_packet(left, right, *, frames=None, flags=0):
    channel_data = np.empty(left.size * 2, dtype="<f4")
    channel_data[0::2] = left
    channel_data[1::2] = right
    raw = channel_data.tobytes()
    buffer = ctypes.create_string_buffer(raw, len(raw))
    return {
        "ptr": ctypes.addressof(buffer),
        "frames": int(left.size if frames is None else frames),
        "flags": int(flags),
        "buffer": buffer,
    }


class FakeCapture:
    def __init__(self, chunks=None, *, fail_start=False, error=None, die_after_chunks=False):
        self._chunks = list(chunks or [])
        self._index = 0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._alive = False
        self.fail_start = fail_start
        self._error = error
        self.die_after_chunks = die_after_chunks
        self.start_calls = 0
        self.stop_calls = 0
        self.start_kwargs = None

    @property
    def error(self):
        return self._error

    def start(self):
        self.start_calls += 1
        if self.fail_start:
            if not self._error:
                self._error = "fake capture failed to start"
            return False
        self._alive = True
        return True

    def stop(self):
        self.stop_calls += 1
        self._alive = False
        self._stop_event.set()

    def is_alive(self):
        return bool(self._alive and not self._stop_event.is_set())

    def read(self, timeout=0.0):
        with self._lock:
            if self._index < len(self._chunks):
                chunk = self._chunks[self._index]
                self._index += 1
                return chunk
        if self.die_after_chunks:
            self._alive = False
            if not self._error:
                self._error = "fake capture stream dropped"
            return None
        self._stop_event.wait(min(max(float(timeout or 0.0), 0.001), 0.02))
        return None


class QueueCapture:
    def __init__(self):
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._alive = False
        self.error = None
        self.stop_calls = 0

    def start(self):
        self._alive = True
        return True

    def stop(self):
        self.stop_calls += 1
        self._alive = False
        self._stop.set()

    def is_alive(self):
        return bool(self._alive and not self._stop.is_set())

    def read(self, timeout=0.0):
        try:
            return self._queue.get(timeout=max(0.001, float(timeout or 0.0)))
        except queue.Empty:
            return None

    def feed(self, chunk):
        self._queue.put(np.asarray(chunk, dtype=np.float32))


class SlowCapture:
    def __init__(self):
        self.release = threading.Event()
        self._alive = False
        self._stop = threading.Event()
        self.error = None
        self.stop_calls = 0

    def start(self):
        self._alive = True
        return True

    def stop(self):
        self.stop_calls += 1
        self._alive = False
        self._stop.set()

    def is_alive(self):
        return bool(self._alive and not self._stop.is_set())

    def read(self, timeout=0.0):
        self.release.wait(0.5)
        return None


class CaptureFactory:
    def __init__(self, captures=None):
        self.captures = list(captures or [])
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(dict(kwargs))
        if self.captures:
            capture = self.captures.pop(0)
        else:
            capture = FakeCapture()
        capture.start_kwargs = dict(kwargs)
        return capture


class RecordingDetector:
    sample_rate = 16000

    def __init__(self, hits_by_chunk=None, default_kind=None):
        self.chunks = []
        self.reset_calls = 0
        self.reset_cooldown_calls = 0
        self.hits_by_chunk = list(hits_by_chunk or [])
        self.default_kind = default_kind
        self._lock = threading.Lock()

    def process_chunk(self, chunk):
        with self._lock:
            index = len(self.chunks)
            self.chunks.append(np.asarray(chunk).copy())
        if index < len(self.hits_by_chunk):
            return self.hits_by_chunk[index]
        return self.default_kind

    def reset(self):
        self.reset_calls += 1

    def reset_cooldown(self):
        self.reset_cooldown_calls += 1


class MonitorTest(TempDirTestCase):
    def test_unavailable_support_probe_and_stop_idempotent(self):
        ypath, _rpath, _y, _r = self.write_cue_wavs()
        monitor = fa.FlashAudioMonitor(
            templates={"yellow": ypath},
            support_probe=lambda: (False, "Windows build 19041+ required (test)"),
        )
        self.assertEqual(monitor.status, "unavailable")
        self.assertFalse(monitor.available)
        self.assertFalse(monitor.is_running)
        self.assertIn("19041", monitor.error or "")
        self.assertIn("19041", monitor.reason)
        self.assertFalse(monitor.start(process_name="Game.exe"))
        self.assertEqual(monitor.status, "unavailable")
        monitor.stop()
        monitor.stop()
        self.assertEqual(monitor.status, "unavailable")
        self.assertFalse(monitor.available)

    def test_probe_exception_and_invalid_templates_degrade_gracefully(self):
        def broken_probe():
            raise RuntimeError("probe boom")

        ypath, _rpath, _y, _r = self.write_cue_wavs()
        monitor = fa.FlashAudioMonitor(
            templates={"yellow": ypath}, support_probe=broken_probe
        )
        self.assertEqual(monitor.status, "unavailable")
        self.assertFalse(monitor.available)
        self.assertIn("probe boom", monitor.error or "")
        self.assertFalse(monitor.start())
        monitor.stop()
        missing = self.wav_path("missing_template.wav")
        bad = fa.FlashAudioMonitor(
            templates={"yellow": missing}, support_probe=lambda: (True, "")
        )
        self.assertEqual(bad.status, "unavailable")
        self.assertFalse(bad.available)
        self.assertIn("failed to load", bad.error or "")
        self.assertFalse(bad.start())
        disabled = fa.FlashAudioMonitor(
            templates=None, spectral_fallback=False, support_probe=lambda: (True, "")
        )
        self.assertEqual(disabled.status, "unavailable")
        self.assertIn("no prompt-audio templates", disabled.error or "")
        self.assertFalse(disabled.start())
        disabled.stop()

    def test_injected_capture_and_detector_poll_api_and_stop(self):
        capture = QueueCapture()
        factory = CaptureFactory([capture])
        detector = RecordingDetector(hits_by_chunk=["yellow", None, "red", "yellow"])
        monitor = fa.FlashAudioMonitor(
            detector=detector,
            capture_factory=factory,
            process_name="Game.exe",
            hwnd=101,
            sample_rate=16000,
            chunk_ms=20,
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor.available)
        self.assertEqual(monitor.status, "stopped")
        self.assertTrue(monitor.start())
        self.assertEqual(monitor.status, "running")
        self.assertTrue(monitor.is_running)
        self.assertTrue(monitor.available)
        self.assertIsNone(monitor.error)
        self.assertEqual(len(factory.calls), 1)
        call = factory.calls[0]
        self.assertEqual(call["process_name"], "Game.exe")
        self.assertEqual(call["hwnd"], 101)
        self.assertIsNone(call["pid"])
        self.assertEqual(call["output_rate"], 16000)
        self.assertEqual(call["chunk_ms"], 20.0)
        self.assertGreaterEqual(detector.reset_calls, 1)
        chunk1 = np.full(320, 0.1, dtype=np.float32)
        capture.feed(chunk1)
        self.assertEqual(collect_events(monitor, 1), ["yellow"])
        np.testing.assert_allclose(detector.chunks[0], chunk1)
        self.assertEqual(monitor.poll_nowait(), [])
        capture.feed(np.full(320, 0.2, dtype=np.float32))
        self.assertTrue(wait_until(lambda: len(detector.chunks) >= 2, timeout=1.0))
        self.assertEqual(monitor.poll_nowait(), [])
        capture.feed(np.full(320, 0.3, dtype=np.float32))
        self.assertEqual(wait_poll(monitor, timeout=1.0, nowait=True), "red")
        capture.feed(np.full(320, 0.4, dtype=np.float32))
        self.assertEqual(monitor.poll(timeout=1.0), "yellow")
        started = time.monotonic()
        self.assertIsNone(monitor.poll(timeout=0.05))
        self.assertLess(time.monotonic() - started, 0.4)
        self.assertEqual(monitor.poll_nowait(), [])
        monitor.reset_cooldown()
        self.assertGreaterEqual(detector.reset_cooldown_calls, 1)
        resets_before = detector.reset_calls
        monitor.reset()
        self.assertGreater(detector.reset_calls, resets_before)
        capture.feed(np.full(320, 0.5, dtype=np.float32))
        # hits_by_chunk 已耗尽，默认返回 None
        self.assertTrue(wait_until(lambda: len(detector.chunks) >= 5, timeout=1.0))
        self.assertEqual(monitor.poll_nowait(), [])
        monitor.stop()
        self.assertEqual(monitor.status, "stopped")
        self.assertFalse(monitor.is_running)
        self.assertTrue(monitor.available)
        stop_calls_after_first_stop = capture.stop_calls
        self.assertGreaterEqual(stop_calls_after_first_stop, 1)
        monitor.stop()
        self.assertEqual(capture.stop_calls, stop_calls_after_first_stop)
        self.assertTrue(monitor.available)

    def test_start_overrides_process_name_and_hwnd(self):
        capture = QueueCapture()
        factory = CaptureFactory([capture])
        detector = RecordingDetector()
        monitor = fa.FlashAudioMonitor(
            detector=detector,
            capture_factory=factory,
            process_name="Default.exe",
            pid=111,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor.start(process_name="Override.exe", hwnd=222))
        call = factory.calls[0]
        self.assertEqual(call["process_name"], "Override.exe")
        self.assertEqual(call["hwnd"], 222)
        self.assertEqual(call["pid"], 111)
        self.assertTrue(monitor.start())  # 已运行：幂等返回 True
        self.assertEqual(len(factory.calls), 1)
        monitor.stop()

    def test_real_detector_integration_with_fake_capture(self):
        ypath, rpath, yellow, red = self.write_cue_wavs()
        stream = render_stream([(0.35, yellow, 1.0), (0.90, red, 1.0)], 1.55)
        chunks = [stream[i : i + 320] for i in range(0, stream.size, 320)]
        capture = FakeCapture(chunks)
        factory = CaptureFactory([capture])
        monitor = fa.FlashAudioMonitor(
            templates={"yellow": ypath, "red": rpath},
            capture_factory=factory,
            process_name="Game.exe",
            sample_rate=16000,
            cooldown_seconds=0.25,
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor.available)
        self.assertTrue(monitor.start())
        events = collect_events(monitor, 2, timeout=3.0)
        self.assertEqual(events, ["yellow", "red"])
        monitor.stop()
        self.assertEqual(monitor.status, "stopped")
        self.assertFalse(monitor.is_running)
        self.assertTrue(monitor.available)
        self.assertGreaterEqual(capture.stop_calls, 1)

    def test_monitor_spectral_fallback_mode_emits_cue(self):
        burst = tone([2500.0], 0.05, 16000, amplitude=0.3, fade=0.002)
        stream = render_stream([(0.35, burst, 1.0)], 0.95, noise_amplitude=0.02)
        chunks = [stream[i : i + 320] for i in range(0, stream.size, 320)]
        capture = FakeCapture(chunks)
        monitor = fa.FlashAudioMonitor(
            capture_factory=CaptureFactory([capture]),
            sample_rate=16000,
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertEqual(monitor.detector.mode, "spectral")
        self.assertTrue(monitor.start())
        self.assertEqual(collect_events(monitor, 1, timeout=3.0), ["cue"])
        monitor.stop()

    def test_start_failure_and_factory_exception_graceful(self):
        failing = FakeCapture(fail_start=True, error="no audio device (HRESULT 0x80070490)")
        good = FakeCapture([np.zeros(320, dtype=np.float32)])
        factory = CaptureFactory([failing, good])
        detector = RecordingDetector()
        monitor = fa.FlashAudioMonitor(
            detector=detector,
            capture_factory=factory,
            process_name="Game.exe",
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertFalse(monitor.start())
        self.assertEqual(monitor.status, "error")
        self.assertFalse(monitor.available)
        self.assertIn("0x80070490", monitor.error or "")
        self.assertIn("0x80070490", monitor.reason)
        self.assertFalse(monitor.is_running)
        monitor.stop()
        self.assertEqual(monitor.status, "error")
        self.assertTrue(monitor.start())
        self.assertEqual(monitor.status, "running")
        self.assertTrue(monitor.available)
        monitor.stop()
        self.assertEqual(monitor.status, "stopped")
        def broken_factory(**kwargs):
            raise RuntimeError("factory boom")
        broken = fa.FlashAudioMonitor(
            detector=RecordingDetector(),
            capture_factory=broken_factory,
            support_probe=lambda: (True, ""),
        )
        self.assertFalse(broken.start())
        self.assertEqual(broken.status, "error")
        self.assertIn("factory boom", broken.error or "")
        self.assertFalse(broken.available)
        broken.stop()

    def test_monitor_pid_resolution_failure_with_real_capture_class(self):
        ypath, _rpath, _y, _r = self.write_cue_wavs()
        monitor = fa.FlashAudioMonitor(
            templates={"yellow": ypath},
            process_name="NoSuchGame.exe",
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        with mock.patch.object(fa, "probe_process_loopback", return_value=(True, "")), mock.patch.object(
            fa,
            "resolve_target_pid",
            side_effect=fa.ProcessNotFoundError("process not found: 'NoSuchGame.exe'"),
        ):
            self.assertFalse(monitor.start())
        self.assertEqual(monitor.status, "error")
        self.assertFalse(monitor.available)
        self.assertFalse(monitor.is_running)
        self.assertIn("process not found", monitor.error or "")
        self.assertIn("NoSuchGame.exe", monitor.reason)
        monitor.stop()
        self.assertEqual(monitor.status, "error")

    def test_auto_restart_after_stream_drop_and_exhaustion(self):
        chunk = np.linspace(0.1, 0.5, 320, dtype=np.float32)
        first = FakeCapture([chunk], die_after_chunks=True, error="stream dropped (test)")
        second = FakeCapture([chunk])
        factory = CaptureFactory([first, second])
        detector = RecordingDetector(default_kind="yellow")
        monitor = fa.FlashAudioMonitor(
            detector=detector,
            capture_factory=factory,
            auto_restart=True,
            max_restarts=1,
            restart_delay=0.01,
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor.start())
        events = collect_events(monitor, 2, timeout=2.0)
        self.assertEqual(events, ["yellow", "yellow"])
        self.assertTrue(wait_until(lambda: monitor.status == "running", timeout=1.0))
        self.assertGreaterEqual(len(factory.calls), 2)
        self.assertGreaterEqual(first.stop_calls, 1)
        self.assertGreaterEqual(detector.reset_calls, 2)
        monitor.stop()
        first2 = FakeCapture([chunk], die_after_chunks=True, error="drop one")
        second2 = FakeCapture(fail_start=True, error="restart failed (test)")
        factory2 = CaptureFactory([first2, second2])
        monitor2 = fa.FlashAudioMonitor(
            detector=RecordingDetector(default_kind="red"),
            capture_factory=factory2,
            auto_restart=True,
            max_restarts=1,
            restart_delay=0.01,
            read_timeout=0.005,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor2.start())
        self.assertTrue(wait_until(lambda: monitor2.status == "error", timeout=2.0))
        self.assertFalse(monitor2.available)
        self.assertFalse(monitor2.is_running)
        self.assertIn("restart failed", monitor2.error or "")
        self.assertIn("restart failed", monitor2.reason)
        monitor2.stop()
        self.assertEqual(monitor2.status, "error")

    def test_stop_is_idempotent_and_join_is_time_bounded(self):
        slow = SlowCapture()
        factory = CaptureFactory([slow])
        detector = RecordingDetector()
        monitor = fa.FlashAudioMonitor(
            detector=detector,
            capture_factory=factory,
            read_timeout=0.01,
            stop_timeout=1.0,
            support_probe=lambda: (True, ""),
        )
        self.assertTrue(monitor.start())
        self.assertTrue(wait_until(lambda: monitor.status == "running", timeout=1.0))
        started = time.monotonic()
        monitor.stop(timeout=0.05)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.35)
        self.assertEqual(monitor.status, "stopping")
        self.assertFalse(monitor.available)
        slow.release.set()
        self.assertTrue(wait_until(lambda: monitor.status == "stopped", timeout=1.0))
        self.assertTrue(monitor.available)
        monitor.stop()
        monitor.stop()
        self.assertEqual(monitor.status, "stopped")
        self.assertGreaterEqual(slow.stop_calls, 1)


class PitchInvariantTemplateTest(unittest.TestCase):
    """带通与多音高变体库（RandomPitch）回归 + 实入库黄/红主模板自检。"""

    def test_pitch_ratios_and_bandpass_detect_shifted_cue(self):
        sr = 16000
        yellow, red = make_cues(sr)
        # 2.5% 变调会让固定单模板 NCC 大幅掉分，而开启 pitch_ratios 后应稳定命中
        shifted_len = int(round(yellow.size / 0.975))
        shifted = np.interp(
            np.linspace(0.0, yellow.size - 1, shifted_len),
            np.arange(yellow.size),
            yellow,
        ).astype(np.float32)
        stream = render_stream([(0.20, shifted, 1.0)], seconds=0.70, sample_rate=sr, noise_amplitude=0.01)
        det_fixed = fa.AudioCueDetector(
            templates={"yellow": yellow, "red": red},
            sample_rate=sr,
            threshold=0.55,
            window_seconds=0.16,
            hop_seconds=0.02,
            spectral_fallback=False,
        )
        det_bank = fa.AudioCueDetector(
            templates={"yellow": yellow, "red": red},
            sample_rate=sr,
            threshold=0.55,
            window_seconds=0.16,
            hop_seconds=0.02,
            bandpass=(1000.0, 5000.0),
            pitch_ratios={"yellow": (0.96, 0.975, 0.99, 1.0, 1.015), "red": (0.98, 1.0, 1.02)},
            spectral_fallback=False,
        )
        self.assertEqual(feed_chunks(det_fixed, stream, [320]), [])
        hits = feed_chunks(det_bank, stream, [320])
        self.assertEqual([kind for _, kind in hits], ["yellow"])

    def test_invalid_bandpass_and_pitch_ratios_raise(self):
        yellow, _ = make_cues(16000)
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(templates={"yellow": yellow}, sample_rate=16000, bandpass=(5000, 1000))
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(templates={"yellow": yellow}, sample_rate=16000, bandpass=(1000, 9000))
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(templates={"yellow": yellow}, sample_rate=16000, pitch_ratios={"other": (1.0,)})
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(templates={"yellow": yellow}, sample_rate=16000, pitch_ratios=())
        with self.assertRaises(ValueError):
            fa.AudioCueDetector(templates={"yellow": yellow}, sample_rate=16000, pitch_ratios=(0.2,))

    def test_shipped_silver_palace_templates_match_and_separate(self):
        y_path = ROOT / "assets" / "sounds" / "flash_yellow.wav"
        r_path = ROOT / "assets" / "sounds" / "flash_red.wav"
        if not (y_path.is_file() and r_path.is_file()):
            self.skipTest("shipped flash audio templates not present")
        sr = 16000
        y_wav, _ = fa.load_wav_mono(y_path, sr)
        r_wav, _ = fa.load_wav_mono(r_path, sr)
        from tasks.combat.base_task import (
            DEFAULT_FLASH_AUDIO_BANDPASS,
            DEFAULT_FLASH_AUDIO_PITCH_RATIOS,
            DEFAULT_FLASH_AUDIO_THRESHOLD,
        )
        det = fa.AudioCueDetector(
            templates={"yellow": y_path, "red": r_path},
            sample_rate=sr,
            threshold=DEFAULT_FLASH_AUDIO_THRESHOLD,
            cooldown_seconds=0.40,
            window_seconds=0.16,
            hop_seconds=0.02,
            bandpass=DEFAULT_FLASH_AUDIO_BANDPASS,
            pitch_ratios=DEFAULT_FLASH_AUDIO_PITCH_RATIOS,
            spectral_fallback=False,
        )
        y_shifted = fa._resample_pitch(y_wav, 0.980).astype(np.float32)
        r_shifted = fa._resample_pitch(r_wav, 1.010).astype(np.float32)
        stream = render_stream(
            [(0.20, y_shifted, 1.0), (1.00, r_shifted, 1.0)],
            seconds=1.60,
            sample_rate=sr,
            noise_amplitude=0.015,
            seed=11,
        )
        hits = feed_chunks(det, stream, [320])
        self.assertEqual([kind for _, kind in hits], ["yellow", "red"])


if __name__ == "__main__":
    unittest.main()
