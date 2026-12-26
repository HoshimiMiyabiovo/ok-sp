#!/usr/bin/env python3
"""红藤秘弈离线建议 CLI（支持 --kurati-flush、E_s 策略与 68 位情报商查询）。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks import vine_rules
from tasks.vine import informants


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="红藤秘弈离线手牌策略建议工具")
    parser.add_argument("--hand", required=False, default="", help="手牌文本，如 'AM KM 3M 4M 2F 5F 8F 9F'")
    parser.add_argument("--need", type=int, default=1000, help="当前回合目标分差（默认 1000）")
    parser.add_argument("--role", default="06", help="角色编号 01-06（默认 06 库拉蒂）")
    parser.add_argument(
        "--strategy",
        choices=("classic", "enhanced", "flush", "e_s"),
        default="classic",
        help="策略模式（默认 classic）",
    )
    parser.add_argument("--plays", type=int, default=3, help="剩余出牌次数")
    parser.add_argument("--discards", type=int, default=3, help="剩余弃牌次数")
    parser.add_argument("--knowers", default="", help="已持有知情者名（逗号分隔）")
    parser.add_argument("--kurati-flush", action="store_true", help="库拉蒂启用主动弃牌追同族策略")
    parser.add_argument("--list-informants", action="store_true", help="列出全部 68 位情报商")
    args = parser.parse_args(argv)

    if args.list_informants:
        items = [
            {"name": t.name, "category": t.category, "weight": t.base_weight, "desc": t.desc}
            for t in informants.all_informants()
        ]
        print(json.dumps({"count": len(items), "informants": items}, ensure_ascii=False, indent=2))
        return 0

    if not args.hand:
        parser.error("必须提供 --hand 或使用 --list-informants")

    knowers = [name.strip() for name in args.knowers.replace("，", ",").split(",") if name.strip()]
    state = {
        "cards": args.hand,
        "plays": args.plays,
        "disc": args.discards,
        "knowers": knowers,
        "role_id": args.role,
        "kurati_flush": args.kurati_flush,
    }
    decision = vine_rules.decide_hand(
        state,
        role_id=args.role,
        need=args.need,
        strategy=args.strategy,
        kurati_flush=args.kurati_flush,
    )
    print(
        json.dumps(
            {
                "action": decision.action,
                "cards": list(decision.cards),
                "hand_type": decision.hand_type,
                "score": decision.score,
                "reason": decision.reason,
                "kurati_flush": bool(args.kurati_flush),
                "strategy": args.strategy,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
