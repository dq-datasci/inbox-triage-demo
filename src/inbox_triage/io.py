"""Inputs and outputs (adapters).

Sources:  CsvSource (default, offline) · GoogleSheetSource (optional extra `google`)
Outboxes: FileOutbox writes .eml files (default) · GmailDraftOutbox creates Gmail *drafts*

Nothing here sends email: the Gmail adapter only creates drafts, so a person always presses
"Send". The Google adapters are not exercised in CI (they need a real account); they use
the standard Sheets v4 and Gmail v1 endpoints.
"""

from __future__ import annotations

import base64
import csv
from email.message import EmailMessage
from pathlib import Path

from .models import Ticket, Triage

SENDER = "support@example.com"


class CsvSource:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def tickets(self) -> list[Ticket]:
        with self.path.open(encoding="utf-8", newline="") as f:
            return [Ticket(**row) for row in csv.DictReader(f)]


class GoogleSheetSource:
    """Reads tickets from a Google Sheet whose first row has the Ticket field names."""

    def __init__(self, spreadsheet_id: str, range_: str, credentials):
        from googleapiclient.discovery import build

        self.service = build("sheets", "v4", credentials=credentials)
        self.spreadsheet_id, self.range = spreadsheet_id, range_

    def tickets(self) -> list[Ticket]:
        result = (
            self.service.spreadsheets()
            .values()
            .get(spreadsheetId=self.spreadsheet_id, range=self.range)
            .execute()
        )
        header, *rows = result.get("values", [])
        return [Ticket(**dict(zip(header, row, strict=False))) for row in rows]


def build_email(ticket: Ticket, triage: Triage, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = SENDER
    msg["To"] = f"{ticket.customer_name} <{ticket.customer_email}>"
    msg["Subject"] = f"Re: {ticket.subject}"
    msg["X-Ticket-Id"] = ticket.id
    msg["X-Triage"] = f"{triage.category.value}/{triage.priority.value}"
    msg.set_content(body)
    return msg


class FileOutbox:
    """Writes each approved reply as an .eml file (opens in any mail client)."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def put(self, msg: EmailMessage) -> str:
        path = self.folder / f"{msg['X-Ticket-Id']}.eml"
        path.write_bytes(bytes(msg))
        return str(path)


class GmailDraftOutbox:
    """Creates a Gmail draft per approved reply (scope: gmail.compose). Never sends."""

    def __init__(self, credentials):
        from googleapiclient.discovery import build

        self.service = build("gmail", "v1", credentials=credentials)

    def put(self, msg: EmailMessage) -> str:
        raw = base64.urlsafe_b64encode(bytes(msg)).decode()
        draft = self.service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
        return f"gmail-draft:{draft['id']}"
