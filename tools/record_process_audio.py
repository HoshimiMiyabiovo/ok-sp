"""实机提示音标定录音工具：捕获目标游戏进程树输出音频到 WAV。

用途：2026-12-18 对 B 站 1080p 实战视频的音频取证表明，视频里的黄/红闪光预警音被 BGM/解说/
敌人音效污染，无法分离出稳定模板；需要用本工具在实机（谐振效应训练/战斗教学，BGM/语音调低，
最好同时跑自动战斗/录屏帧号）录到干净的黄/红提示音，再切出 0.05~0.4s 单声道 WAV 放到
assets/sounds/flash_yellow.wav / flash_red.wav（或配置 Flash Audio Yellow/Red Template 指向它）。

执行环境与隐私：
- 需与游戏同权限（管理员）运行；输出 WAV 可能含账号/语音等个人信息，只写 --out 指定路径，
  建议放 .temp/ 下，禁止提交到仓库（.gitignore 已忽略 .temp/）。
- 音频来自 Windows WASAPI per-process loopback（ProcessLoopbackCapture），不写其它文件。

用法（管理员 PowerShell，项目根目录）：
  .venv\\Scripts\\python.exe tools\\record_process_audio.py --seconds 120 --out .temp\\flash_calibration.wav
  # 可选：--process-name 指定 exe，--hwnd / --pid 指定目标，--rate 48000/16000

输出：--out 为 16-bit PCM 单声道 WAV；同名 .json 记录起止 epoch/采样率/目标信息，可与
logs/ok-script.log 的命中时间戳对齐；记录期间日志里的『检测到黄光/红光』时刻可直接用于切模板。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_PROCESS = "SilverPalaceClient-Win64-Shipping.exe"


def _configured_install_root() -> str:
    """读取全局设置页「游戏安装」（兼容旧「Game Install」）里的安装目录（没有/损坏返回空串）。"""
    for filename, keys in (
        ("游戏安装.json", ("游戏安装目录", "Install Root")),
        ("Game Install.json", ("Install Root", "游戏安装目录")),
    ):
        path = ROOT / "configs" / filename
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for key in keys:
            val = str(data.get(key) or "").strip()
            if val:
                return val
    return ""


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description="录制目标游戏进程树输出音频（WASAPI 进程回环）到 WAV")
    parser.add_argument("--process-name", default=DEFAULT_PROCESS, help="目标进程名（默认游戏本体）")
    parser.add_argument("--hwnd", type=int, default=None, help="目标窗口句柄（优先于进程名解析 PID）")
    parser.add_argument("--pid", type=int, default=None, help="直接指定目标 PID")
    parser.add_argument(
        "--install-root",
        default=None,
        help="只匹配该安装根目录下的同名进程（默认读取 configs/游戏安装.json 的游戏安装目录，兼容旧 Game Install.json；留空不做路径消歧）",
    )
    parser.add_argument("--seconds", type=float, default=120.0, help="录制时长秒（默认 120）")
    parser.add_argument("--out", required=True, help="输出 WAV 路径（建议 .temp/ 下）")
    parser.add_argument("--rate", type=int, default=48000, choices=(16000, 48000), help="采样率")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    seconds = max(0.1, float(args.seconds))
    out = Path(args.out)
    if out.suffix.lower() != ".wav":
        out = out.with_suffix(".wav")
    out.parent.mkdir(parents=True, exist_ok=True)
    install_root = args.install_root
    if install_root is None:
        install_root = _configured_install_root()
    install_root = str(install_root or "").strip()

    from tasks.combat.flash_audio import ProcessLoopbackCapture

    capture = ProcessLoopbackCapture(
        process_name=args.process_name,
        hwnd=args.hwnd,
        pid=args.pid,
        exe_path_prefix=install_root or None,
        output_rate=args.rate,
    )
    if not capture.start(timeout=6.0):
        print(f"启动音频采集失败: {capture.error or 'unknown error'}", file=sys.stderr)
        capture.stop()
        return 2
    print(f"开始录制 pid={capture.pid} rate={capture.sample_rate}Hz seconds={seconds:.1f} -> {out}")
    start_epoch = time.time()
    frames = 0
    chunks = 0
    try:
        with wave.open(str(out), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(args.rate)
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and capture.is_alive():
                chunk = capture.read(timeout=0.1)
                if chunk is None or chunk.size == 0:
                    continue
                pcm = np.clip(np.asarray(chunk, dtype=np.float32) * 32767.0, -32768, 32767).astype("<i2")
                wav.writeframes(pcm.tobytes())
                frames += int(pcm.size)
                chunks += 1
    except KeyboardInterrupt:
        print("收到中断，停止录制")
    finally:
        error = capture.error
        capture.stop()
    end_epoch = time.time()
    meta = {
        "process_name": args.process_name,
        "pid": capture.pid,
        "sample_rate": args.rate,
        "frames": frames,
        "seconds": round(frames / float(args.rate), 3),
        "chunks": chunks,
        "start_epoch": round(start_epoch, 6),
        "end_epoch": round(end_epoch, 6),
        "out": str(out),
        "install_root": install_root,
    }
    meta_path = out.with_suffix(out.suffix + ".json")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    if error:
        print(f"采集中断/失败: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
