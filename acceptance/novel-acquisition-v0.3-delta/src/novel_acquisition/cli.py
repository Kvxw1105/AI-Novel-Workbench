from __future__ import annotations

import argparse
import json
from pathlib import Path

from .discovery import DiscoveryService
from .service import AcquisitionService
from .verification import verify_live_sources


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novel-acquire", description="Acquire and normalize novel source material")
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="Discover books through replaceable upstream search providers")
    search.add_argument("query", help="Book title, author, or other search keyword")
    search.add_argument("--site", "-s", action="append", default=[], help="Restrict discovery to one or more Spirit site keys")
    search.add_argument("--limit", type=int, default=20, help="Maximum total results")
    search.add_argument("--site-limit", type=int, default=10, help="Maximum results per site")
    search.add_argument("--timeout", type=float, default=5.0, help="Per-site upstream search timeout")

    ingest = sub.add_parser("ingest", help="Acquire a local source, public HTML page, Spirit cache, or spirit:// locator")
    ingest.add_argument("source")
    ingest.add_argument("--output", default="./data", help="Output root directory")

    inspect_cmd = sub.add_parser("inspect", help="Print a compact summary of a manifest.json")
    inspect_cmd.add_argument("manifest")

    verify_live = sub.add_parser(
        "verify-live",
        help="Run the final two-source live Spirit acceptance gate and emit machine-readable evidence",
    )
    verify_live.add_argument("sources", nargs="+", help="At least two distinct spirit://<site>/<book_id> locators")
    verify_live.add_argument("--output", default="./live-verification-data", help="Canonical output root")
    verify_live.add_argument("--report", default="./live-verification-report.json", help="JSON evidence report")
    verify_live.add_argument("--min-chapters", type=int, default=2)
    verify_live.add_argument(
        "--ack-authorized",
        action="store_true",
        help="Confirm the selected sources are public-domain, freely accessible, or otherwise authorized for this verification",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "search":
        payload = DiscoveryService().search(
            args.query,
            sites=args.site or None,
            limit=max(1, args.limit),
            per_site_limit=max(1, args.site_limit),
            timeout=max(0.1, args.timeout),
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if payload["results"] else (1 if payload["errors"] else 0)
    if args.command == "ingest":
        service = AcquisitionService(Path(args.output))
        path = service.ingest(args.source)
        print(path)
        return 0
    if args.command == "inspect":
        payload = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        summary = {
            "book_id": payload["book_id"],
            "title": payload["title"],
            "chapter_count": len(payload.get("chapters", [])),
            "adapter": (payload.get("source") or {}).get("adapter"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    if args.command == "verify-live":
        if not args.ack_authorized:
            parser.error("verify-live requires --ack-authorized")
        report = verify_live_sources(
            list(args.sources),
            output_root=Path(args.output),
            min_chapters=max(2, args.min_chapters),
        )
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "PASS" else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
