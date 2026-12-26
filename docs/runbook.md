# Pilot runbook

## Pause outreach

Choose **Pause all live sends** in the console. The authenticated emergency-control route also accepts `PUT /api/ops/messaging` with `{"enabled":false}`. The persisted pause applies to initial messages, reminders, bot replies, and operator replies. An in-flight provider request may complete before the pause response. A message already accepted by the provider may still arrive. The pause preserves sandbox, evaluation, reply ingestion, and TMS reconciliation.

Review queued outreach and check live configuration before resuming. Check the failed and uncertain queues when a provider or TMS error resolves. Avoid manual rescheduling until the previous TMS result is verified.

When **Integrations** shows a stale background worker, check the worker process and database connection. The due-job count includes work held during a messaging pause. After restarting, confirm the heartbeat is current and review any failed or uncertain writes before resuming.

## TMS errors

- **Pending** means that a confirmed change is waiting for a worker or request budget.
- **Applied** means the TMS returned success. **Reconciled** means a follow-up shipment read proved the requested result.
- **Uncertain** requires checking the TMS shipment and timeline before any further action. Retain the existing idempotency key when recovering the same operation.
- A failed or uncertain opt-out keeps the local block active. The worker retries synchronization after five minutes with the original operation key. If the previous result was uncertain, it checks the shipment before sending another write. Opt-outs that remain unverified stay visible in the failed or uncertain queue. Verify provider and TMS opt-outs before closing the operations incident.

## Pilot reporting

Record verified carrier results in the conversation. In Pilot reporting, enter total pilot operating costs in INR for the same cohort and period. Report denominator counts with the rates. Sandbox and evaluation traffic is excluded.

Set `PILOT_BRAND` to the approved brand name and `PILOT_COHORT` to the identifier for the reporting period before the first approval. Use a new cohort ID when starting a new period. Earlier reports remain available through `GET /api/ops/metrics?cohort=<id>`. A confirmed return represents TMS authorization. Record **Return completed** after verifying the carrier outcome.

Do not export conversation bodies to shared support threads or logs. Use the shipment reference in an authorized system to investigate private details.
