import email
import json
from types import SimpleNamespace

from inbox_triage.classify import ClaudeClassifier, RuleClassifier
from inbox_triage.io import CsvSource, FileOutbox
from inbox_triage.models import Category, Priority, Ticket, Triage
from inbox_triage.pipeline import APPROVED, PENDING, run, safe_only_reviewer, write_csv, write_report

T = Ticket(
    id="T-1",
    received_at="2026-12-01 08:00",
    customer_name="Ana Torres",
    customer_email="ana@example.com",
    subject="Me cobraron dos veces",
    body="Hola, me cobraron dos veces el pedido y necesito un reembolso urgente.",
)


def test_rules_billing_urgent_spanish():
    tr = RuleClassifier().classify(T)
    assert tr.category is Category.BILLING
    assert tr.priority is Priority.HIGH
    assert tr.needs_human
    assert tr.reply_draft.startswith("Hola Ana")


def test_rules_feedback_is_low_and_safe():
    t = T.model_copy(update={"subject": "Love it", "body": "Thank you, the collection is great!"})
    tr = RuleClassifier().classify(t)
    assert tr.category is Category.FEEDBACK and tr.priority is Priority.LOW
    assert tr.sentiment > 0 and not tr.needs_human
    assert tr.reply_draft.startswith("Hi Ana")


def _fake_client(payload=None, stop_reason="end_turn"):
    text = json.dumps(payload or {})
    response = SimpleNamespace(
        stop_reason=stop_reason, model="claude-opus-5-5", content=[SimpleNamespace(type="text", text=text)]
    )
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return response

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    return client, calls


def test_claude_classifier_parses_structured_output_and_sends_schema():
    payload = {
        "category": "billing",
        "priority": "high",
        "sentiment": -1,
        "summary": "Double charge on an order.",
        "reply_draft": "Hola Ana, ...",
        "needs_human": True,
    }
    client, calls = _fake_client(payload)
    tr = ClaudeClassifier(client).classify(T)
    assert tr.category is Category.BILLING and tr.source == "claude:claude-opus-5-5"
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default"


def test_claude_refusal_falls_back_to_rules_and_flags_human():
    client, _ = _fake_client(stop_reason="refusal")
    tr = ClaudeClassifier(client).classify(T)
    assert tr.source == "rules" and tr.needs_human


def test_end_to_end_offline(tmp_path):
    tickets = CsvSource("data/tickets_demo.csv").tickets()
    results = run(tickets, RuleClassifier(), safe_only_reviewer, FileOutbox(tmp_path / "outbox"))
    assert len(results) == 12
    # Most urgent first.
    assert results[0].triage.priority is Priority.HIGH
    approved = [r for r in results if r.status == APPROVED]
    assert approved and all(not r.triage.needs_human for r in approved)
    assert any(r.status == PENDING for r in results)
    # Every approved reply is a valid email addressed to the customer.
    for r in approved:
        msg = email.message_from_bytes((tmp_path / "outbox" / f"{r.ticket.id}.eml").read_bytes())
        assert r.ticket.customer_email in msg["To"] and msg["Subject"].startswith("Re: ")
    write_csv(results, tmp_path / "results.csv")
    write_report(results, tmp_path / "report.html")
    assert "triage report" in (tmp_path / "report.html").read_text()


def test_triage_rejects_unknown_fields():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Triage(
            category="billing",
            priority="high",
            sentiment=0,
            summary="s",
            reply_draft="r",
            needs_human=False,
            surprise=1,
        )
