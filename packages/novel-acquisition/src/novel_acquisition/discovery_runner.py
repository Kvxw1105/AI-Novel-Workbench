from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Isolated Spirit multi-site discovery runner")
    parser.add_argument("--query", required=True)
    parser.add_argument("--site", action="append", default=[])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--site-limit", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=5.0)
    return parser.parse_args()


async def run(args: argparse.Namespace) -> list[dict[str, Any]]:
    try:
        from novel_downloader.plugins.search import search
    except ModuleNotFoundError as exc:
        raise RuntimeError("novel-downloader upstream package is not installed") from exc

    sites: Sequence[str] | None = args.site or None
    results = await search(
        keyword=args.query,
        sites=sites,
        limit=None if args.limit is None else max(1, args.limit),
        per_site_limit=max(1, args.site_limit),
        timeout=max(0.1, args.timeout),
    )
    return [dict(item) for item in results]


def main() -> int:
    args = parse_args()
    try:
        payload = asyncio.run(run(args))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
