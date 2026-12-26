# Deployment

## Development

Copy `.env.example` to an ignored `.env` and populate secrets locally. Run `docker compose up --build`. The console binds to loopback port 3000. PostgreSQL and Redis stay on the Compose network.

For local checks without Docker, set `DATABASE_URL=sqlite:///dellivery.db` and leave `REDIS_URL` empty. Run a single API process with `uv run --env-file .env uvicorn dellivery.api:create_app --factory --no-access-log` and the UI with `npm run dev --prefix apps/web`. For durable jobs use PostgreSQL and run a worker alongside the API. SQLite is for local single-process use.

## Hosted evaluator

Create a standalone Vercel project at the repository root using the FastAPI preset. The entry point in `pyproject.toml` exposes database health and the two evaluator routes. Judge confirmations execute synchronously. The operations console, web chat, WhatsApp callbacks, and worker use the container deployment.

For the judge-facing web app, deploy `apps/web` as a separate Next.js project. Set `DELLIVERY_WEB_MODE=evaluator` and `API_ORIGIN` to the public evaluator origin. This serves `/evaluate` and forwards evaluator requests under `/api/eval/` to the API. The page includes the synthetic operations walkthrough and accepts a sandbox shipment and TMS key for an interactive run.

Set `DATABASE_URL_UNPOOLED` to a direct PostgreSQL connection string for a database dedicated to evaluation. `DATABASE_URL` also works when it is a direct connection. The evaluator relies on session-scoped PostgreSQL advisory locks across requests, so use a direct connection with TLS. Set a separate `FIELD_ENCRYPTION_KEY` in the host's secret store. `EVAL_TOKEN` is optional and needs to match the authentication agreed with the judges. Each judge request to start a conversation provides its own sandbox TMS key.

Set `DELLIVERY_HOSTED_EVALUATOR_URL` to the URL the judges will actually reach, then run `uv run pytest tests/test_sandbox_contract.py -k hosted`. The test uses an isolated TMS sandbox shipment, calls both [evaluation endpoints](api.md#evaluation-contract), and repeats confirmation to verify that the TMS records exactly one update. Set `DELLIVERY_HOSTED_EVALUATOR_TOKEN` only if the deployment expects a token from judges.

## Live settings

| Settings | Purpose |
|---|---|
| `DATABASE_URL`, `POSTGRES_PASSWORD`, `REDIS_URL` | Private PostgreSQL and Redis connections |
| `FIELD_ENCRYPTION_KEY` | Stable Fernet key provisioned in the deployment secret store |
| `OPS_TOKEN`, `OPS_ACTOR` | Designated pilot operator credential and audit identity |
| `OPS_ACCOUNTS` | Secret JSON map from operator IDs to `token` and `role` fields for named accounts |
| `SANDBOX_ENABLED`, `TMS_SANDBOX_URL`, `TMS_SANDBOX_KEY`, `POLL_SANDBOX` | Sandbox and fallback polling |
| `EVAL_MODE`, `EVAL_TOKEN` | Isolated evaluator settings |
| `LIVE_CONFIGURED`, `TMS_LIVE_URL`, `TMS_LIVE_KEY` | Explicit production TMS connection |
| `WHATSAPP_API_VERSION`, `WHATSAPP_PHONE_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | Registered WhatsApp sender and verified callbacks |
| `WHATSAPP_INITIAL_TEMPLATE`, `WHATSAPP_REMINDER_TEMPLATE`, `WHATSAPP_TEMPLATE_LOCALE`, `WHATSAPP_TEMPLATE_VARIANTS` | Approved parameter-free outreach and reminder templates |
| `MODEL_URL`, `MODEL_NAME`, `MODEL_KEY` | Optional HTTPS chat-completions endpoint for redacted intent extraction |
| `PREPAID_BRANDS`, `PAYMENT_LINK_HOSTS` | Comma-separated enabled brands and trusted HTTPS link domains |

`WHATSAPP_TEMPLATE_VARIANTS` is JSON with keys `hinglish`, `hi`, and `ta`. Each entry has `initial`, `reminder` and `locale` strings. Use separately approved Hinglish copy even if that template uses the English locale. Confirm the localized copy, customer opt-in, and business templates before a live send. [WhatsApp Business Messaging Policy](https://whatsappbusiness.com/policy/)

Serve the web app and provider callback over HTTPS behind the deployment’s managed reverse proxy. Limit request body size, disable body logging, redact credentials and query strings, keep the DB and Redis on private networks, and back up the encrypted database and its key using separate access controls. Deploy the worker against the same database. Use a dedicated pilot operator credential and restrict console access through the organization’s identity proxy for live use.

Give each operator a distinct, randomly generated token in `OPS_ACCOUNTS`. Use the `operator` role for the delivery desk and `lead` for the person who approves outreach, resumes live messaging, and records pilot costs. Both roles can pause messaging. Named accounts take precedence over the legacy `OPS_TOKEN`. Keep the map in the deployment secret store.

## Go live

Configure production access and expose the signed callback. Verify a controlled recipient can receive the initial template, send a reply, and issue STOP. Confirm receipt ordering, operator takeover, the kill switch, and TMS idempotency against the production contract. Leave live dispatch paused until there is an approved batch and someone is monitoring the queue.
