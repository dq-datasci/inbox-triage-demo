"""Classifiers. Both return a Triage for a Ticket.

- ClaudeClassifier: Claude API with structured outputs (the result always matches the schema).
- RuleClassifier: keyword rules, no network. Used when there are no API credentials, and as
  the fallback for any ticket the model cannot handle, so the pipeline never stops.
"""

from __future__ import annotations

import json
import logging
from typing import Protocol

from .models import TRIAGE_JSON_SCHEMA, Category, Priority, Ticket, Triage

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """You triage the support inbox of a small online store.
For each ticket decide the category, the priority and the customer's sentiment, write a
one-sentence summary for the support lead, and draft a reply email.

Priority: high when the customer cannot use what they paid for, was charged incorrectly,
or mentions legal action or cancelling; low for compliments and general questions.

The reply goes to a human for approval before it is sent. Write it in the customer's language,
in a warm and concise tone, signed "The Support Team". Never promise refunds, dates or
compensation: say that the team is checking and will follow up. Set needs_human to true when
the reply would need information you do not have (an order status, a refund decision) or when
the customer is very upset."""


class Classifier(Protocol):
    def classify(self, ticket: Ticket) -> Triage: ...


class ClaudeClassifier:
    """Claude API classifier. `client` is an anthropic.Anthropic (injected for testing)."""

    def __init__(self, client, model: str = MODEL, fallback: Classifier | None = None):
        self.client = client
        self.model = model
        self.fallback = fallback or RuleClassifier()

    def classify(self, ticket: Ticket) -> Triage:
        import anthropic

        try:
            return self._classify(ticket)
        except anthropic.RateLimitError:
            log.warning("ticket %s: still rate limited after retries, using rules", ticket.id)
        except anthropic.APIStatusError as e:
            log.warning("ticket %s: API error %s, using rules", ticket.id, e.status_code)
        except anthropic.APIConnectionError:
            log.warning("ticket %s: network error, using rules", ticket.id)
        return self.fallback.classify(ticket).model_copy(update={"needs_human": True})

    def _classify(self, ticket: Ticket) -> Triage:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=4000,
            # Server-side refusal fallback: if this model declines, the API retries on a
            # fallback model chosen for the refusal category inside the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            # Classification is a simple task: low effort keeps cost and latency down.
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": TRIAGE_JSON_SCHEMA},
            },
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": _ticket_prompt(ticket)}],
        )
        if response.stop_reason != "end_turn":
            # refusal (whole fallback chain declined) or max_tokens: keep going with the rules,
            # flagged for a human.
            log.warning("ticket %s: stop_reason=%s, using rules", ticket.id, response.stop_reason)
            triage = self.fallback.classify(ticket)
            return triage.model_copy(update={"needs_human": True})
        text = next(b.text for b in response.content if b.type == "text")
        data = json.loads(text)
        return Triage(**data, source=f"claude:{response.model}")


def _ticket_prompt(ticket: Ticket) -> str:
    return (
        f"<ticket id='{ticket.id}'>\n"
        f"From: {ticket.customer_name}\nSubject: {ticket.subject}\n\n{ticket.body}\n</ticket>"
    )


# --- Offline rules -------------------------------------------------------------------------

_KEYWORDS: dict[Category, tuple[str, ...]] = {
    Category.BILLING: (
        "charge",
        "charged",
        "refund",
        "invoice",
        "payment",
        "cobro",
        "factura",
        "reembolso",
        "cobraron",
    ),
    Category.SHIPPING: (
        "delivery",
        "shipping",
        "package",
        "arrived",
        "tracking",
        "envío",
        "entrega",
        "paquete",
        "llegó",
    ),
    Category.ACCOUNT: (
        "password",
        "login",
        "account",
        "log in",
        "contraseña",
        "cuenta",
        "sesión",
        "subscription",
        "suscripción",
        "cancel",
    ),
    Category.TECHNICAL: (
        "error",
        "crash",
        "bug",
        "not working",
        "doesn't work",
        "app",
        "falla",
        "no funciona",
    ),
    Category.FEEDBACK: (
        "love",
        "great",
        "thank",
        "suggestion",
        "excelente",
        "gracias",
        "sugerencia",
        "encanta",
    ),
}
_URGENT = (
    "twice",
    "double",
    "cancel",
    "lawyer",
    "urgent",
    "immediately",
    "dos veces",
    "cancelar",
    "urgente",
    "abogado",
)
_NEGATIVE = (
    "angry",
    "terrible",
    "worst",
    "unacceptable",
    "disappointed",
    "pésimo",
    "molesto",
    "inaceptable",
    "decepcionado",
    "nadie responde",
    "tercera vez",
    "no one answers",
)
_POSITIVE = ("love", "great", "thank", "excellent", "gracias", "excelente", "encanta")
_SPANISH = (" el ", " la ", " mi ", " que ", " no ", "hola", "gracias")


class RuleClassifier:
    """Keyword-based triage. Transparent and free, but much less accurate than the model."""

    def classify(self, ticket: Ticket) -> Triage:
        text = f" {ticket.subject} {ticket.body} ".lower()
        scores = {cat: sum(k in text for k in kws) for cat, kws in _KEYWORDS.items()}
        best = max(scores, key=scores.get)
        category = best if scores[best] > 0 else Category.OTHER

        sentiment = sum(k in text for k in _POSITIVE) - sum(k in text for k in _NEGATIVE)
        sentiment = max(-2, min(2, sentiment))
        urgent = any(k in text for k in _URGENT)
        if urgent or sentiment <= -2:
            priority = Priority.HIGH
        elif category in (Category.FEEDBACK, Category.OTHER):
            priority = Priority.LOW
        else:
            priority = Priority.MEDIUM

        spanish = sum(k in text for k in _SPANISH) >= 2
        return Triage(
            category=category,
            priority=priority,
            sentiment=sentiment,
            summary=f"{category.value.title()} request: {ticket.subject}",
            reply_draft=_template_reply(ticket.customer_name, category, spanish),
            needs_human=priority is Priority.HIGH or sentiment < 0 or category is Category.OTHER,
            source="rules",
        )


def _template_reply(name: str, category: Category, spanish: bool) -> str:
    first = name.split()[0]
    if spanish:
        return (
            f"Hola {first}:\n\nGracias por escribirnos. Recibimos tu mensaje sobre "
            f"{_ES[category]} y nuestro equipo ya lo está revisando. Te escribiremos en cuanto "
            "tengamos novedades.\n\nSaludos,\nEl equipo de soporte"
        )
    return (
        f"Hi {first},\n\nThanks for reaching out. We received your message about "
        f"{_EN[category]} and our team is already looking into it. We will follow up as soon "
        "as we have an update.\n\nBest regards,\nThe Support Team"
    )


_EN = {
    Category.BILLING: "a billing issue",
    Category.TECHNICAL: "a technical problem",
    Category.ACCOUNT: "your account",
    Category.SHIPPING: "your delivery",
    Category.FEEDBACK: "your feedback",
    Category.OTHER: "your request",
}
_ES = {
    Category.BILLING: "un cobro",
    Category.TECHNICAL: "un problema técnico",
    Category.ACCOUNT: "tu cuenta",
    Category.SHIPPING: "tu envío",
    Category.FEEDBACK: "tus comentarios",
    Category.OTHER: "tu consulta",
}
