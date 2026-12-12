"""The workflow: read tickets -> triage -> human approval -> outbox -> report."""

from __future__ import annotations

import csv
import html
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .classify import Classifier
from .io import build_email
from .models import Priority, Ticket, Triage

APPROVED, PENDING, SKIPPED = "approved", "pending_human", "skipped"
PRIORITY_ORDER = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2}


@dataclass
class Result:
    ticket: Ticket
    triage: Triage
    status: str = PENDING
    reply: str = ""
    delivered_to: str = ""


# A reviewer gets (ticket, triage) and returns (status, final reply text).
Reviewer = Callable[[Ticket, Triage], tuple[str, str]]


def safe_only_reviewer(ticket: Ticket, triage: Triage) -> tuple[str, str]:
    """Approves only replies the classifier marked as safe; the rest wait for a person."""
    if triage.needs_human:
        return PENDING, triage.reply_draft
    return APPROVED, triage.reply_draft


def interactive_reviewer(ticket: Ticket, triage: Triage) -> tuple[str, str]:
    print("\n" + "=" * 72)
    print(f"[{triage.priority.value.upper()}] {triage.category.value} · {ticket.subject}")
    print(f"From: {ticket.customer_name}  ·  sentiment {triage.sentiment:+d}  ·  {triage.source}")
    print(f"Summary: {triage.summary}")
    if triage.needs_human:
        print("⚠  The classifier flagged this reply for human review.")
    print("-" * 72 + f"\n{triage.reply_draft}\n" + "-" * 72)
    while True:
        choice = input("[a]pprove  [e]dit  [s]kip  [l]eave pending > ").strip().lower()
        if choice == "a":
            return APPROVED, triage.reply_draft
        if choice == "s":
            return SKIPPED, ""
        if choice == "l":
            return PENDING, triage.reply_draft
        if choice == "e":
            print("Type the new reply. End with a line containing only a dot (.)")
            lines = []
            while (line := input()) != ".":
                lines.append(line)
            return APPROVED, "\n".join(lines)


def run(tickets: list[Ticket], classifier: Classifier, reviewer: Reviewer, outbox) -> list[Result]:
    results = [Result(t, classifier.classify(t)) for t in tickets]
    # Review the most urgent first.
    results.sort(key=lambda r: (PRIORITY_ORDER[r.triage.priority], r.ticket.received_at))
    for r in results:
        r.status, r.reply = reviewer(r.ticket, r.triage)
        if r.status == APPROVED:
            r.delivered_to = outbox.put(build_email(r.ticket, r.triage, r.reply))
    return results


def write_csv(results: list[Result], path: str | Path) -> None:
    """Flat results, ready to paste back into a Sheet."""
    fields = [
        "id",
        "received_at",
        "customer_name",
        "subject",
        "category",
        "priority",
        "sentiment",
        "summary",
        "needs_human",
        "status",
        "source",
        "delivered_to",
    ]
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in results:
            w.writerow(
                {
                    "id": r.ticket.id,
                    "received_at": r.ticket.received_at,
                    "customer_name": r.ticket.customer_name,
                    "subject": r.ticket.subject,
                    "category": r.triage.category.value,
                    "priority": r.triage.priority.value,
                    "sentiment": r.triage.sentiment,
                    "summary": r.triage.summary,
                    "needs_human": r.triage.needs_human,
                    "status": r.status,
                    "source": r.triage.source,
                    "delivered_to": r.delivered_to,
                }
            )


def write_report(results: list[Result], path: str | Path) -> None:
    """One-page HTML summary for the support lead."""
    n = len(results)
    by_cat = Counter(r.triage.category.value for r in results)
    by_status = Counter(r.status for r in results)
    high = sum(r.triage.priority is Priority.HIGH for r in results)
    avg_sent = sum(r.triage.sentiment for r in results) / n if n else 0
    mx = max(by_cat.values(), default=1)

    bars = "".join(
        f"<tr><td>{html.escape(c)}</td><td><div class='bar' style='width:{v / mx * 85:.0f}%'>{v}</div></td></tr>"
        for c, v in by_cat.most_common()
    )
    rows = "".join(
        f"<tr class='{r.status}'><td>{html.escape(r.ticket.id)}</td>"
        f"<td><span class='pill {r.triage.priority.value}'>{r.triage.priority.value}</span></td>"
        f"<td>{r.triage.category.value}</td><td>{r.triage.sentiment:+d}</td>"
        f"<td>{html.escape(r.triage.summary)}</td><td>{r.status.replace('_', ' ')}</td></tr>"
        for r in results
    )
    kpis = [
        ("Tickets", n),
        ("High priority", high),
        ("Replies approved", by_status[APPROVED]),
        ("Waiting for a person", by_status[PENDING]),
        ("Avg. sentiment", f"{avg_sent:+.1f}"),
    ]
    kpi_html = "".join(f"<div class='kpi'><b>{v}</b><span>{k}</span></div>" for k, v in kpis)

    Path(path).write_text(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Support inbox · triage report</title><style>
body{{font-family:system-ui,"Segoe UI",sans-serif;margin:32px auto;max-width:1000px;color:#1b2336;padding:0 16px}}
h1{{margin-bottom:4px}} .muted{{color:#66708a}}
.kpis{{display:flex;gap:12px;flex-wrap:wrap;margin:24px 0}}
.kpi{{flex:1;min-width:150px;background:#f3f6fb;border-radius:12px;padding:14px 16px}}
.kpi b{{display:block;font-size:28px}} .kpi span{{color:#66708a;font-size:14px}}
table{{border-collapse:collapse;width:100%;margin-top:12px}} td,th{{padding:8px;border-bottom:1px solid #e4e8f0;text-align:left;font-size:14px}}
.bar{{background:#3a7bd5;color:#fff;border-radius:6px;padding:2px 8px;min-width:24px}}
.pill{{border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600}}
.high{{background:#fde2e1;color:#a4161a}} .medium{{background:#fff1d6;color:#8a5a00}} .low{{background:#e3f4e8;color:#1e6b34}}
tr.pending_human td{{background:#fffaf0}}
</style></head><body>
<h1>Support inbox · triage report</h1>
<p class="muted">Generated by inbox-triage. Replies are only delivered after human approval.</p>
<div class="kpis">{kpi_html}</div>
<h2>Tickets by category</h2><table>{bars}</table>
<h2>All tickets (most urgent first)</h2>
<table><tr><th>ID</th><th>Priority</th><th>Category</th><th>Sentiment</th><th>Summary</th><th>Status</th></tr>{rows}</table>
</body></html>""",
        encoding="utf-8",
    )
