# Pilot runbook

## Pause outreach

Choose **Pause all live sends** in the console. The authenticated emergency-control route also accepts `PUT /api/ops/messaging` with `{"enabled":false}`. The persisted pause applies to initial messages, reminders, bot replies, and operator replies. An in-flight provider request may complete before the pause response. A message already accepted by the provider may still arrive. The pause preserves sandbox, evaluation, reply ingestion, and TMS reconciliation.

Review queued outreach and check live configuration before resuming. Check the failed and uncertain queues when a provider or TMS error resolves. Avoid manual rescheduling until the previous TMS result is verified.

## TMS errors

- **Pending** means that a confirmed change is waiting for a worker or request budget.
- **Applied** means the TMS returned success. **Reconciled** means a follow-up shipment read proved the requested result.
- **Uncertain** requires checking the TMS shipment and timeline before any further action. Retain the existing idempotency key when recovering the same operation.
- An uncertain opt-out write never lifts the local block. Verify the provider and TMS opt-outs before closing the operations incident.

## Pilot reporting

Record verified carrier results in the conversation. In Pilot reporting, enter total pilot operating costs in INR for the same cohort and period. Report denominator counts with the rates. Sandbox and evaluation traffic is excluded.

Do not export conversation bodies to shared support threads or logs. Use the shipment reference in an authorized system to investigate private details.
