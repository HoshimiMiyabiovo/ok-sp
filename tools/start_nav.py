#!/usr/bin/env python3
"""独立启动白银之城实时视觉导航副屏服务（只读零输入，支持电脑与手机无线副屏）。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks.nav.auto_mark import load_markers_json
from tasks.nav.config import DEFAULT_BACKUP_DIR, DEFAULT_PROGRESS_PATH, load_nav_config, save_nav_config
from tasks.nav.progress_store import ProgressStore
from tasks.nav.server import NavCompanionServer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="白银之城实时视觉导航副屏服务")
    parser.add_argument("--host", default="", help="监听地址（默认读配置或 127.0.0.1）")
    parser.add_argument("--port", type=int, default=0, help="监听端口（默认读配置或 18765）")
    parser.add_argument("--lan", action="store_true", help="开启手机无线副屏（局域网访问 + 配对码）")
    parser.add_argument("--markers", default="", help="宝箱/探索标点 JSON 文件路径")
    parser.add_argument("--progress", default=str(DEFAULT_PROGRESS_PATH), help="收集进度 JSON 路径")
    parser.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_DIR), help="进度滚动备份目录")
    args = parser.parse_args(argv)

    cfg = load_nav_config()
    if args.host:
        cfg.host = args.host
    if args.port > 0:
        cfg.port = args.port
    if args.lan:
        cfg.enable_lan = True
    save_nav_config(cfg)

    markers = load_markers_json(args.markers) if args.markers else []
    progress = ProgressStore(args.progress, args.backup_dir)
    server = NavCompanionServer(
        host=cfg.host,
        port=cfg.port,
        enable_lan=cfg.enable_lan,
        lan_token=cfg.lan_token,
        progress_store=progress,
        markers=markers,
    )
    server.start()
    print(f"本机副屏地址：{server.local_url}")
    if server.enable_lan:
        for url in server.lan_urls:
            print(f"手机无线副屏：{url}")
        print(f"6 位配对码：{server.auth.pair_code}")
    print("按 Ctrl+C 停止服务。")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
