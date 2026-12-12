"""Domain models: what comes in (Ticket), what the classifier decides (Triage)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Category(StrEnum):
    BILLING = "billing"
    TECHNICAL = "technical"
    ACCOUNT = "account"
    SHIPPING = "shipping"
    FEEDBACK = "feedback"
    OTHER = "other"


class Priority(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Ticket(BaseModel):
    id: str
    received_at: str
    customer_name: str
    customer_email: str
    subject: str
    body: str


class Triage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category
    priority: Priority
    sentiment: int = Field(ge=-2, le=2, description="-2 very negative ... 2 very positive")
    summary: str = Field(description="One sentence summary for the support lead")
    reply_draft: str = Field(description="Reply email body, ready for a human to approve")
    needs_human: bool = Field(description="True when the reply must not be sent without edits")
    source: str = Field(default="", description="Which classifier produced this result")


# JSON schema sent to the API (structured outputs): written by hand so it stays a flat,
# strict object with every field required.
TRIAGE_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": [c.value for c in Category]},
        "priority": {"type": "string", "enum": [p.value for p in Priority]},
        "sentiment": {"type": "integer", "enum": [-2, -1, 0, 1, 2]},
        "summary": {"type": "string"},
        "reply_draft": {"type": "string"},
        "needs_human": {"type": "boolean"},
    },
    "required": ["category", "priority", "sentiment", "summary", "reply_draft", "needs_human"],
    "additionalProperties": False,
}
