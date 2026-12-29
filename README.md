# SnapTriage

[![Integration](https://github.com/parsa-saadati/SnapTriage/actions/workflows/ci.yml/badge.svg)](https://github.com/parsa-saadati/SnapTriage/actions/workflows/ci.yml)

A Persian-first support inbox that turns a customer report, a technical log and an optional screenshot into an evidence-backed engineering handoff. Operators can check the source, claim the ticket, share a verified incident with GitHub and record the resolution.

**[Live app](https://snaptriage.vercel.app/)** · [Browser-only fallback](https://parsa-saadati.github.io/SnapTriage/) · [Watch the 41-second walkthrough](https://raw.githubusercontent.com/parsa-saadati/SnapTriage/main/docs/media/snaptriage.mp4) · [Operations guide](docs/operations.md) · [Routing rules](config/routes.json) · [Integration tests](tests)

[![Payment callback incident with a log citation, severity, owner and processing timeline in the Persian interface](docs/media/triage.png)](docs/media/snaptriage.mp4)

## Try a ticket without signing in

Open the [live guest workspace](https://snaptriage.vercel.app/) and click **ثبت و تحلیل** to analyze the prefilled payment incident. Change the log, choose another scenario, or attach a screenshot. Try **قبول مسئولیت** to claim a ticket and **ثبت حل مشکل** to resolve it.

The live app calls a [FastAPI backend on Vercel](cloud/README.md). Reload the page to see the saved ticket, open the supporting document, or check **پایش سرویس** for session metrics. A guest workspace lasts one hour and allows five tickets and 20 writes including creation. Use synthetic data only. OCR runs in your browser. The description, log and extracted text go to the server. Encrypted snapshots are stored in private Blob storage and scheduled for daily cleanup. Guest access excludes external AI calls and GitHub publishing.

If the hosting quota is exhausted, use the [browser-only fallback](https://parsa-saadati.github.io/SnapTriage/). The Pages build runs the same Python decision and evidence modules in a Web Worker using Pyodide. Tesseract.js reads Persian and English screenshots locally. The first run loads the Python runtime, and the OCR language files load on demand. Only public sample documents are included. Up to 50 reports live in memory in the current page and disappear on reload. Use synthetic data.

The [Docker installation](#run-locally) adds authenticated multi-user access, durable PostgreSQL jobs, semantic retrieval, usage metrics and optional Gemini and GitHub delivery. Both public editions select documents by verified rule ID.

## A payment incident, end to end

A customer reports that orders fail after checkout. The support engineer attaches this service summary.

```text
window=5m distinct_customers=76 total_orders=100 callback_failed_orders=92 endpoint=/payment/callback status=500
```

1. The API stores the ticket and a queued job in one PostgreSQL transaction. The caller gets HTTP 202 and a polling URL.
2. A worker extracts the failing line, looks up the payment documentation and checks the reported impact. The numbers support **Critical · Backend**. An isolated HTTP 500 has different impact.
3. The operator can inspect the evidence and the suggested next step. A separate approval sends a sanitized summary to a configured GitHub repository. A draft customer reply stays in the workbench.
4. An operator claims and resolves the ticket. Each action records the actor, time and revision. Reopening returns the ticket to the unassigned queue.

If the evidence is inconsistent or insufficient, the ticket goes to **Needs Human Review** with a follow-up question. Team and severity remain unset. The service relies on the evidence submitted by the operator. It has no direct access to payment or monitoring systems.

## Run locally

Use Docker with Compose v2. The first build downloads dependencies and a checksum-verified multilingual encoder. The default runtime uses local OCR, retrieval and decision rules. External API keys are optional.

```sh
git clone https://github.com/parsa-saadati/SnapTriage.git
cd SnapTriage
docker compose up --build -d --wait
docker compose run --rm --no-deps init python -m snaptriage.auth support.lead support --role lead
```

Choose a password of 12–256 characters at the prompt. Open the [workbench](http://127.0.0.1:18764/), sign in and choose **ثبت تیکت**. Enter a description, paste the example above in **لاگ فنی** and select **ثبت و تحلیل**. You can also use [Swagger UI](http://127.0.0.1:18764/docs). A fresh database has no default accounts or tickets.

The interface is Persian and right-to-left. Logs, identifiers and API fields retain their original format. A ticket needs a description plus a log, a PNG/JPEG screenshot, or both.

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript] --> API[FastAPI]
  Client[Support integration] --> API
  API -->|sessions, tickets, approvals| DB[(PostgreSQL + pgvector)]
  API -->|rate limits| Redis[(Redis)]
  Worker[Python worker] <-->|leases, results, events| DB
  Worker --> Local[Tesseract + MiniLM]
  Worker -. optional .-> Gemini[Gemini]
  Worker -. approved incidents .-> Issues[GitHub Issues]
```

| Concern | Implementation |
| --- | --- |
| Durable processing | [Worker leases](snaptriage/queue.py) use row locks and `SKIP LOCKED`. A heartbeat renews ownership. A stale worker cannot finalize a reassigned job. |
| Evidence | [Retrieval](snaptriage/retrieval.py) ranks document sections with multilingual embeddings and technical terms. [Validation](snaptriage/decision.py) checks evidence and document references on the server. |
| Operator concurrency | [Workflow](snaptriage/workflow.py) locks the ticket and requires the last observed revision. A stale claim returns 409. Human resolution and processing status are independent. |
| Delivery | [GitHub outbox](snaptriage/github.py) binds approval to the preview and repository. It records the receipt and reconciles ambiguous responses before another create attempt. |
| Operations | [Lead metrics](snaptriage/usage.py) report queue time, processing latency, review volume, retries, model usage and known costs. Unknown costs are counted separately. |

## API integration

Sign in with a form POST to `/v1/auth/login` using `username` and `password`. Send the returned access token as a bearer token. This example uses a token already held in the local environment.

```sh
curl -fsS http://127.0.0.1:18764/v1/tickets \
  -H "Authorization: Bearer $SNAPTRIAGE_TOKEN" \
  -H "Idempotency-Key: helpdesk-4821-v1" \
  -F 'description=Upload failed when attaching a receipt' \
  -F 'log_text=service=storage code=QUOTA_EXCEEDED'
```

Repeat a request with the same key and payload to recover the existing ticket. Changing the payload under the same key returns 409. Keys are scoped to the authenticated environment.

| Method and path | Purpose |
| --- | --- |
| `GET /v1/tickets/{id}` | Poll for the decision, evidence, processing history and action revision |
| `GET /v1/tickets?scope=mine&q=upload` | Search by text or ID prefix and filter by ownership, team, severity or status |
| `POST /v1/tickets/{id}/actions` | Submit `{"action":"claim","revision":0}`, then use the returned revision for subsequent actions |
| `GET /v1/tickets/{id}/github-issue` | Inspect eligibility, preview and delivery state |
| `POST /v1/tickets/{id}/github-issue` | Approve the reviewed digest |
| `GET /v1/metrics?days=7` | Read environment metrics as a lead |

## Adapt it to a service

Add a service and error-code pair to [routes.json](config/routes.json). The same rule handles `service=storage code=QUOTA_EXCEEDED` and `{"service":"storage","code":"QUOTA_EXCEEDED"}`. Set a hypothesis, next action, team and severity. Rebuild and restart the worker after changes. Invalid rules and duplicate pairs fail startup.

The bundled domain covers payments, billing, subscriptions and checkout. Teams are currently Backend, Frontend and Billing. Configured rules support Low and Medium. Critical escalation uses separate server-side checks. Add Markdown documents to [the product catalog](docs/product/catalog.json), bump their versions and rebuild to refresh the index. See [integration settings and operating boundaries](docs/operations.md).

## Verification

Run the same workflow as GitHub Actions with Docker Compose, Python 3.11+ and PowerShell 7 available on the host.

```sh
python scripts/ci.py
```

The suite creates disposable volumes, exercises the live HTTP API and OCR worker, checks concurrent requests and database privileges, tests GitHub delivery using a mock transport, and verifies a ticket after a database restore. CI runs offline after the build.

The local reference run matched team and severity on **16 of 17** decidable synthetic reports for each metric. The expected document appeared in the first three results for **16 of 16** linked cases. All four critical incidents and all three review cases were identified. These are small, domain-specific regression sets used during development. The [seven additional acceptance cases](evaluation/acceptance-fa.json) check the full outcome. See [evaluation notes in Persian](evaluation/README.md).

## Deployment scope

Compose binds to loopback. For a shared installation, start with the [operations guide](docs/operations.md) for TLS, account lifecycle, data handling, approved exports, backup and recovery. Each deployment shares a document catalog and one GitHub destination across its environments. Use independent stacks for organizations with separate trust boundaries.
