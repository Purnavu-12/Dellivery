# Dellivery

Dellivery helps the operations desk rescue cash-on-delivery shipments after a failed attempt. It supports delivery conversations in English, Hinglish, Hindi, and Tamil, collects explicit confirmation, and records the outcome in the transport management system (TMS). Operators can take over conversations and pause all live sends from the console.

![Dellivery operations console with synthetic pilot data](docs/operations-console.png)

[Judge workspace and sandbox walkthrough](https://dellivery-judge.vercel.app/evaluate) · [Hosted evaluator health](https://dellivery-evaluator.vercel.app/health) · [Evaluator API contract](docs/api.md#evaluation-contract)

## Local setup

Install Docker with Compose. Copy `.env.example` to `.env` and set `FIELD_ENCRYPTION_KEY` and a strong `OPS_TOKEN`. With Python 3.12 and uv, generate the encryption key locally using `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Save the value directly in the ignored environment file.

Run `docker compose up --build` and open `http://localhost:3000`. Sign in with the operations token. See the [deployment guide](docs/deployment.md) for environment settings and a local setup without Docker.

### Keyless evaluator demo

After `uv sync --locked` and `npm ci --prefix apps/web`, run each command in its own PowerShell window from the repository root.

```powershell
uv run --frozen --no-env-file python -m dellivery.demo
```

```powershell
$env:DELLIVERY_EVAL_DEMO = 'true'
npm run dev --prefix apps/web -- --hostname 127.0.0.1
```

Open [the local evaluator](http://127.0.0.1:3000/evaluate) and select **Try keyless demo**. Request `tomorrow morning`, or request `Monday morning` if today is Saturday in India. Confirm the proposal with `YES`. The demo uses the current date in India Standard Time and the same delivery rules as the evaluator, including no Sunday deliveries. Shipment data and TMS writes are simulated and kept in memory. The regular **Open shipment** form uses the existing key-required evaluator.

## Architecture

FastAPI owns the workflow and API. PostgreSQL stores shipment conversations, encrypted sensitive fields, opt-outs, jobs, write intents, and audit events. A worker sends outbound messages and applies confirmed TMS operations. Redis coordinates the upstream request budget. The Next.js console exposes intake, takeover, timelines, delivery outcomes, metrics, and live messaging controls. [Architecture](docs/architecture.md) · [API](docs/api.md)

## Test and evaluate

```text
uv sync
uv run pytest
uv run python -m tests.eval.replay BaseFiles/sample_conversations.jsonl
npm ci --prefix apps/web
npm run build --prefix apps/web
npm exec --prefix apps/web -- playwright install chromium
npm run test:e2e --prefix apps/web
```

The replay uses a fixed IST clock and isolated synthetic shipments. It prints aggregate results by language, NDR reason, and action. Bring the pilot pack separately. The replay does not send WhatsApp messages, call the live TMS, or print customer turns.

The local Playwright suite starts Next.js, FastAPI, and a synthetic TMS with a temporary SQLite database. It checks both evaluator routes and the browser chat flow through confirmation, reconciliation, and the operations timeline. It needs no provider credentials. Setting `DELLIVERY_E2E_BASE_URL` runs only the mocked browser checks against that preview.

With `RUN_TMS_CONTRACT=true`, the contract test provisions an isolated synthetic tenant in the TMS sandbox, repeats one write with the same key, and checks the shipment timeline. For the dispatch concurrency test, set `DELLIVERY_TEST_POSTGRES_URL` to a fresh isolated PostgreSQL database. [Evaluation results](docs/evaluation.md)

## Demonstrate and operate

Set `SANDBOX_ENABLED=true` and supply a sandbox-tenant key. Open an AWB in **Shipment intake**, then generate a **Customer link** from the inbox to open the shipment chat in a second tab. Operators can take over and reply directly from the inbox. **Integrations** shows the state of Web Chat, TMS Sandbox, and WhatsApp Business. Enable `EVAL_MODE` only in the isolated evaluator deployment. [Demo script](docs/demo-script.md) · [Runbook](docs/runbook.md)

Live dispatch starts paused. Sender permissions, approved language templates, production TMS access, the operations-approved shipment list, opt-in evidence, and a controlled recipient smoke test are prerequisites for launch. Operator evidence records delivery outcomes. Carrier delivery updates do not yet populate the dashboard automatically.
