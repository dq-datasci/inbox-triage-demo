# inbox-triage · AI support-inbox automation with a human in the loop

[![CI](https://github.com/dq-datasci/inbox-triage-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/dq-datasci/inbox-triage-demo/actions/workflows/ci.yml)

A small, production-style demo of the kind of automation I build for clients:

1. **Read** incoming support tickets from a CSV or a **Google Sheet**.
2. **Triage** each one with **Claude**: category, priority, sentiment, a one-line summary and a
   draft reply in the customer's language (English or Spanish). Structured outputs guarantee the
   result always matches the schema.
3. **Human approval:** the most urgent tickets come first; a person approves, edits or skips
   each reply. Angry customers and requests that need information the AI does not have are
   always flagged for a person.
4. **Deliver** approved replies as `.eml` files or as **Gmail drafts** (it never sends email by
   itself).
5. **Report:** a one-page HTML summary for the support lead and a CSV to paste back into the Sheet.

![Triage report](docs/report.png)

> All data in this repository is fictitious (`data/tickets_demo.csv`).

## Run it

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run inbox-triage --engine rules                       # offline, no API key needed
uv run inbox-triage --engine claude --review interactive  # Claude + approve each reply yourself
```

Output in `out/`: `report.html`, `results.csv` and `outbox/*.eml`.

For the Claude engine, sign in with `ant auth login` or set `ANTHROPIC_API_KEY`. Without
credentials, `--engine auto` (the default) falls back to transparent keyword rules, so the demo
always runs.

## Design choices

| Choice | Why |
|---|---|
| Structured outputs (JSON schema) | The model's answer always parses into the `Triage` model: no fragile text parsing |
| Low effort for classification | Simple task: keeps cost and latency down |
| Server-side refusal fallback | If the model declines a ticket, the API retries on a fallback model in the same call |
| Rules as a fallback | API errors, rate limits or refusals never stop the run: the ticket is triaged by rules and flagged for a person |
| Drafts, not sends | A person always presses "Send"; the reply prompt forbids promising refunds, dates or compensation |
| Ports and adapters | Sources (CSV, Google Sheets) and outboxes (files, Gmail drafts) can be swapped without touching the pipeline |

The Google Sheets and Gmail adapters (`uv sync --extra google`) use the standard Sheets v4 and
Gmail v1 endpoints. They are not exercised in CI because they need a real Google account.

## Tests

```bash
uv run pytest -q   # rules, Claude classifier with a mocked client, refusal fallback, end-to-end run
```

---

**ES —** Demo de automatización de una bandeja de soporte: lee tickets de un CSV o de Google
Sheets, los clasifica con Claude (categoría, prioridad, sentimiento, resumen y borrador de
respuesta), pide aprobación humana, deja las respuestas como borradores de Gmail o archivos
`.eml` y genera un informe HTML. Todos los datos son ficticios.

**Author:** [David Quintela](https://dq-datasci.github.io) · License: [MIT](LICENSE)
