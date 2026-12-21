#!/usr/bin/env python3
"""命令行导出诊断包（脱敏 ZIP）：封装 tasks.diagnostics.export_diagnostics。

用法示例：
    python tools/export_diagnostics.py
    python tools/export_diagnostics.py --output <路径.zip> --log <日志文件> --include-screenshots

默认输出到系统临时目录的 ok-sp-diagnostics-<时间>.zip；日志默认取仓库 logs/ 下的
`assistant.log` 或最新 `ok-script.log` 尾部（最多 2 MiB）；截图默认不打包。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tasks.diagnostics import (  # noqa: E402
    LOG_TAIL_LIMIT,
    export_diagnostics,
)


def build_parser():
    parser = argparse.ArgumentParser(
        description="导出脱敏后的 ok-sp 诊断包 ZIP（manifest + 日志尾部 + 配置 + 环境信息）")
    parser.add_argument("--output", "-o", default=None, help="输出 ZIP 路径（默认系统临时目录）")
    parser.add_argument("--repo-root", default=None, help="仓库根目录（默认：本脚本所在仓库）")
    parser.add_argument("--log", default=None, help="显式指定日志文件（默认 logs/ 下自动选择）")
    parser.add_argument("--config-dir", default=None, help="配置目录（默认 <仓库>/configs）")
    parser.add_argument("--include-screenshots", action="store_true",
                        help="显式包含最近截图（先做 UID 预览脱敏；默认不包含）")
    parser.add_argument("--screenshots-dir", default=None, help="截图目录（默认 <仓库>/screenshots）")
    parser.add_argument("--recent-operations-file", default=None, help="可选：附加最近操作日志文本文件")
    parser.add_argument("--log-tail-limit", type=int, default=LOG_TAIL_LIMIT,
                        help="日志尾部字节上限（默认 2097152 = 2 MiB）")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印导出摘要")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    recent_ops = None
    if args.recent_operations_file:
        try:
            recent_ops = Path(args.recent_operations_file).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print("读取最近操作日志失败: %s" % type(exc).__name__, file=sys.stderr)
            return 2
    try:
        result = export_diagnostics(
            output_path=args.output,
            repo_root=args.repo_root,
            log_path=args.log,
            config_dir=args.config_dir,
            include_screenshots=args.include_screenshots,
            screenshots_dir=args.screenshots_dir,
            recent_operations=recent_ops,
            log_tail_limit=args.log_tail_limit,
        )
    except Exception as exc:
        print("诊断包导出失败: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({
            "path": result.path,
            "size_bytes": result.size_bytes,
            "entries": list(result.entries),
            "warnings": list(result.warnings),
        }, ensure_ascii=False))
    else:
        print("诊断包已导出: %s" % result.path)
        print("条目数: %d，大小: %d 字节" % (len(result.entries), result.size_bytes))
        for warning in result.warnings:
            print("警告: %s" % warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
