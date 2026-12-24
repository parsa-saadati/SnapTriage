# Operating SnapTriage

## Install and upgrade

The [quick start](../README.md#run-locally) starts PostgreSQL 17 with pgvector, Redis, a Python API and a separate worker. The one-shot initializer applies numbered migrations, refreshes the product index and grants runtime database permissions. Database passwords are generated in private Docker volumes. Preserve the PostgreSQL data volume together with its associated secret volumes. The API and worker have a separate login without schema administration or operator creation privileges.

- Check `docker compose ps` and `GET /health/ready`. The HTTP probe checks database connectivity. Worker health uses a heartbeat. Watch queued work and retry counts independently.
- Set `SNAPTRIAGE_PORT` if the loopback port is in use. Run `docker compose up --build -d --wait` after an upgrade. Take a verified backup before migrations. Keep the prior image and configuration for rollback.
- Put a TLS reverse proxy in front of the loopback service for network access. Restrict access to trusted staff, including the interactive API documentation. Keep PostgreSQL and Redis on their internal network. Avoid logging authorization headers, forms, search terms and uploaded evidence.
- The API ignores proxy headers. Its Redis windows allow ten sign-in attempts and five image requests per minute per observed client address. Clients behind a shared proxy can share this budget. Apply per-client controls at the trusted edge and plan capacity before rollout.
- Start with one worker. To add capacity use `docker compose up -d --scale worker=2`. Account for a copy of the encoder and OCR working memory per worker. The queue leases a stage for 45 seconds with renewal. After three failed attempts a job can go to human review.

## Manage access

Accounts are created by an administrator with Docker access. Usernames are globally unique. A session lasts eight hours. Passwords are hashed with scrypt. Only session token digests persist in PostgreSQL.

```sh
docker compose run --rm --no-deps init python -m snaptriage.auth alice support
docker compose run --rm --no-deps init python -m snaptriage.auth dana support --role lead
docker compose run --rm --no-deps init python -m snaptriage.auth alice support --disable
docker compose run --rm --no-deps init python -m snaptriage.auth alice support --reset
```

Disabling blocks sign-in. Resetting reactivates the account with a new password. Both operations revoke existing sessions. Neither changes the role or the environment. A lead can release tickets held by an unavailable operator.

Tickets, actions, exports and ticket metrics use the signed-in operator's environment. Every operator in that environment can see the tickets and approve eligible exports. Leads also see model usage and can manage another operator's assignments. The catalog, index costs and integration settings are shared. Use separate deployments when this policy is inappropriate.

## Data handling

The API accepts a UTF-8 description up to 8 KiB, a log up to 32 KiB and one PNG or JPEG up to 5 MiB and 16 million pixels. Images are decoded and re-encoded. Common bearer credentials and password or API key assignments are masked in submitted text before persistence. This is a limited filter. Remove personal data and secrets yourself, including anything visible in screenshots. Existing data from earlier versions is unchanged.

By default the worker runs Tesseract for Persian and English, ONNX MiniLM for document retrieval, and local rules for triage. The initial build downloads model files from a pinned revision and verifies their hashes.

| Setting | Effect |
| --- | --- |
| `SNAPTRIAGE_TRIAGE=gemini` | Sends the description, selected evidence and candidate document excerpts for structured analysis when server checks allow it |
| `SNAPTRIAGE_VISION=gemini` | Sends the re-encoded image for visual analysis |
| `GEMINI_API_KEY` and `SNAPTRIAGE_GEMINI_MODEL` | Required for enabled Gemini stages. Provide an available model ID for your account |
| `SNAPTRIAGE_PRICES_JSON` | Optional mapping keyed by model ID. Each entry takes `version`, `input`, `cached` and `output` in USD per million tokens. Unpriced calls remain unknown |
| `SNAPTRIAGE_GITHUB_REPO` and `SNAPTRIAGE_GITHUB_TOKEN` | Enable REST delivery to one `owner/repository` using a scoped token with issue read/write access |

Supply integration secrets through the deployment environment. Never commit them. Limit Docker access because operators of the host can inspect container settings. Recreate services after changing configuration. Keep external processing off until the data transfer is approved.

### GitHub delivery

A Ready ticket needs a Critical outcome corroborated by the server's incident checks. Review the destination, issue body and labels before approval. The body includes the ticket UUID, rule-generated summary, team, line references and next step. Raw logs and screenshots stay out of the issue. An approval queues an immutable preview for the worker. If the remote response is lost, the worker looks for a ticket marker. Check the target repository before authorizing a retry of an uncertain delivery. Resolving a ticket does not close an external issue.

## Backup, recovery and retention

Run the following from the repository root with Python and the Compose project available. Choose an unused archive path and a new database name. Use a completed ticket that still has evidence. Keep it unchanged during verification.

```sh
python scripts/database_backup.py backup .local/support.dump
python scripts/database_backup.py restore .local/support.dump restored_support
python scripts/database_backup.py verify restored_support TICKET_UUID
```

The archive excludes active sessions. It still includes sensitive data and password hashes. Encrypt and restrict backups, store a copy outside the host and test restoration regularly. Verification compares a digest of the ticket, image, history, actions, model calls and exports. The restore command creates an independent database and omits ACLs. For a cutover, pause writers and workers, verify the restored data and point the initializer, API and worker at the restored database. Run the initializer to reapply grants before admitting traffic. Reconcile pending exports before enabling delivery.

`docker compose exec api python -m snaptriage.retention --days 30` **permanently** clears descriptions, logs, images and extracted evidence for tickets whose analysis ended more than 30 days ago. It uses processing time even for unresolved reports. Review your retention policy before scheduling this command. Action records, identifiers, delivery receipts, backups and remote issues have independent lifetimes.

## Public playground

GitHub Pages publishes only the generated playground/dist directory. Its build selects the shared decision code, rules and public documents explicitly. Review changes to the product catalog before publishing. Private deployments should keep internal documents outside this public repository.

To reproduce the Pages build from the repository root with Node 24, Python 3.11+ and Chrome installed, run the following.

```sh
npm ci --prefix web
npm ci --prefix playground --ignore-scripts
npm run build --prefix web -- --mode playground --base ./ --outDir ../playground/dist --emptyOutDir
python playground/build.py
python -m http.server 18840 --bind 127.0.0.1 --directory playground/dist
```

Run `node playground/test.mjs` in another terminal. The test exercises synthetic data, checks for unexpected requests, then reloads the tab to verify that reports disappear. Production builds use commit-pinned Python source from the repository, locked npm dependencies and Python wheels verified against the Pyodide package manifest.

## Testing

- `python scripts/ci.py` creates a disposable Compose project, checks the runtime role, runs integration tests, validates the reference and acceptance sets, then verifies backup and recovery. No provider credentials are needed.
- For a browser check, install Chrome and run `npm ci --prefix web` to install the test dependencies. Provide `SNAPTRIAGE_TEST_USER` and `SNAPTRIAGE_TEST_PASSWORD` for a disposable lead account on the default port. Run `node web/test/workbench.mjs`. This creates a synthetic ticket, checks retry behavior, ownership, filters and mobile layout, and never approves publication.
- The test datasets are synthetic. Benchmark cases are deliberately excluded from the runtime image. Test new services against representative, de-identified examples before enabling automation.
