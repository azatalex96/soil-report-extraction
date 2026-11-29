"""Command line: `soilx extract` and `soilx eval`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from soilx.llm import ExtractionError
from soilx.pipeline import extract


def _pages(text: str | None) -> list[int] | None:
    return [int(p) for p in text.split(",")] if text else None


def _cmd_extract(args: argparse.Namespace) -> int:
    try:
        proposal = extract(args.files, model=args.model, effort=args.effort, method=args.method,
                           pages=_pages(args.pages))
    except (ExtractionError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = Path(args.output) if args.output else Path(f"{Path(args.files[0]).stem}.proposal.json")
    out.write_text(proposal.model_dump_json(indent=2), encoding="utf-8")
    ms = proposal.measurements
    ok = sum(m.review.status == "auto_ok" for m in ms)
    cost = f"${proposal.run.cost_usd:.4f}" if proposal.run else "n/a"
    print(f"{proposal.report.lab_name or 'unknown lab'}: {len(ms)} measurements "
          f"({ok} auto_ok, {len(ms) - ok} needs_review), {len(proposal.advice)} advice, "
          f"{len(proposal.issues)} issues, cost {cost} -> {out}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from soilx.matrix import run_eval_cli  # imported lazily: eval-only dependencies
    return run_eval_cli(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="soilx", description="Soil lab report extraction")
    sub = parser.add_subparsers(dest="command", required=True)

    ex = sub.add_parser("extract", help="extract one report (one PDF, or one or more photos)")
    ex.add_argument("files", nargs="+")
    ex.add_argument("--model", default="claude-opus-5-5")
    ex.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ex.add_argument("--method", default="vision", choices=["vision", "text"])
    ex.add_argument("--pages", help="comma-separated 1-based PDF pages, e.g. 1,7")
    ex.add_argument("-o", "--output", help="output JSON path (default: <first file stem>.proposal.json)")
    ex.set_defaults(func=_cmd_extract)

    ev = sub.add_parser("eval", help="run the model/method comparison and score against the answer keys")
    ev.add_argument("--config", action="append", help="config name(s) to run (default: full matrix)")
    ev.add_argument("--split", default="all", choices=["dev", "heldout", "all"])
    ev.add_argument("--force", action="store_true", help="ignore cached model responses")
    ev.add_argument("--dry-run", action="store_true", help="print planned runs and estimated cost only")
    ev.add_argument("--workers", type=int, default=4)
    ev.set_defaults(func=_cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv()
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
