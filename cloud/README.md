# SnapTriage on Vercel

[Open a guest workspace](https://snaptriage.vercel.app/) · [Check API health](https://snaptriage.vercel.app/api/health) · [Browser-only fallback](https://parsa-saadati.github.io/SnapTriage/)

The public deployment is for synthetic reports. Visitors can create, inspect, claim, release, resolve and reopen tickets. The inbox, timeline, citations and metrics belong to the current guest. Tabs in the same browser profile share the cookie.

## Request lifecycle

1. FastAPI issues a one-hour Secure, HttpOnly, SameSite=Strict cookie. Opening the form creates no storage object.
2. Tesseract reads a PNG or JPEG locally. The UI posts JSON with the description, log, extracted text and an idempotency key. The server requires same-origin POSTs and a custom header, caps the body at 24 KiB and masks common credential patterns. Do not rely on masking to anonymize personal data.
3. The server runs the shared Python evidence, decision and routing modules synchronously. A rule selects the matching versioned document by ID. Insufficient or conflicting evidence goes to human review. Guests have no credentials for external AI or GitHub delivery.
4. A successful write creates an encrypted, immutable snapshot in a private Vercel Blob store. The cookie binds the workspace, snapshot number and original expiry. The server checks ticket revisions and rejects competing writes. A session allows up to five tickets, 20 total writes and 160,000 encrypted bytes per snapshot. Refreshing the page preserves the current session.
5. The daily cron requests `/api/cleanup` with the server-only cron secret. It removes snapshots under `guest-v1/` older than 65 minutes. Expiry ends access independently of cleanup. Storage outages or missed runs may delay deletion. Check cron logs after deployment.

For long-lived teams, PostgreSQL, pgvector, Redis, worker retries and optional integrations, use the [Docker deployment](../README.md#run-locally).

## Reproduce the deployment

Use Python 3.13 and Node 24. From the repository root in an isolated Python environment run

```sh
python -m pip install -r cloud/requirements.txt
python -m unittest cloud.test_guest -v
python cloud/stage.py .local/guest-source
```

The staging script requires a new directory. It copies only the source manifest and documents referenced by the catalog. Deploy the staged directory as the project root using the Vercel CLI or the deployments API. The build, routes, security headers and daily schedule are in [vercel.json](vercel.json). The public repository does not automatically publish changes to this project.

- Choose a personal Hobby project and create a dedicated **private** Blob store. Connect its `BLOB_READ_WRITE_TOKEN` to the project. Set `SNAPTRIAGE_SESSION_KEY` to a fresh Fernet key and `CRON_SECRET` to a separate, randomly generated secret of at least 32 bytes. Keep both production values sensitive and server-only. Rotating the session key invalidates active sessions.
- Configure one fixed-window WAF rule for paths beginning with `/v1/`, `/docs/`, `/api/` or equal to `/api`. Limit each IP to 40 requests per 60 seconds. Browser cookies are disposable, so per-session limits alone cannot bound total use.
- Monitor [Hobby limits](https://vercel.com/docs/plans/hobby) and [Blob usage](https://vercel.com/docs/vercel-blob/usage-and-pricing). Each saved version consumes a write. Reading a saved workspace uses a Blob read. Keep the Pages fallback available when the quota is exhausted.

For a live smoke test, install the web dependencies and use Chrome. The test creates four synthetic tickets and changes their state. The local unit tests use an in-memory store.

```sh
npm ci --prefix web
GUEST_URL=https://snaptriage.vercel.app/ node cloud/test.mjs
```
