"""Command line: `uv run inbox-triage --help`."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .classify import ClaudeClassifier, RuleClassifier
from .io import CsvSource, FileOutbox
from .pipeline import (
    APPROVED,
    PENDING,
    interactive_reviewer,
    run,
    safe_only_reviewer,
    write_csv,
    write_report,
)


def _has_claude_credentials() -> bool:
    # API key, auth token, or a profile from `ant auth login` (stored under ~/.config/anthropic).
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="inbox-triage", description=__doc__)
    p.add_argument("--input", default="data/tickets_demo.csv", help="CSV of tickets")
    p.add_argument("--out", default="out", help="Folder for replies (.eml), results.csv and report.html")
    p.add_argument(
        "--engine",
        choices=["auto", "claude", "rules"],
        default="auto",
        help="auto = Claude when credentials exist, otherwise offline rules",
    )
    p.add_argument(
        "--review",
        choices=["interactive", "safe-only"],
        default="safe-only",
        help="interactive = approve/edit each reply; safe-only = auto-approve only replies not flagged",
    )
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    use_claude = args.engine == "claude" or (args.engine == "auto" and _has_claude_credentials())
    if use_claude:
        import anthropic

        classifier = ClaudeClassifier(anthropic.Anthropic())
        print("Engine: Claude API")
    else:
        classifier = RuleClassifier()
        print("Engine: offline rules (no API credentials found)")

    out = Path(args.out)
    tickets = CsvSource(args.input).tickets()
    reviewer = interactive_reviewer if args.review == "interactive" else safe_only_reviewer
    results = run(tickets, classifier, reviewer, FileOutbox(out / "outbox"))
    write_csv(results, out / "results.csv")
    write_report(results, out / "report.html")

    approved = sum(r.status == APPROVED for r in results)
    pending = sum(r.status == PENDING for r in results)
    print(f"\n{len(results)} tickets · {approved} replies approved · {pending} waiting for a person")
    print(f"Report: {out / 'report.html'}  ·  Results: {out / 'results.csv'}  ·  Replies: {out / 'outbox'}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
