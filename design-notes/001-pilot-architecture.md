# Pilot workflow architecture

Dellivery owns conversation state and the authorization decision. The model can propose intent and allowed structured values. The TMS owns shipment and payment outcomes.

Use PostgreSQL as the durable queue and audit store. A small worker claims due database records. This keeps state updates and job creation in one transaction. Redis coordinates the per-key TMS request budget across API and worker processes. SQLite supports single-process local verification.

Commit a write intent before TMS I/O. Hold a lock on the claimed intent while executing. If the worker is lost after the TMS call, retry the durable intent with its original key. Compare the requested change with available shipment state. Escalate ambiguous results that cannot be proved.

Use one locked database row for the live dispatch gate. A kill or STOP transaction and a provider dispatch acquire that row before checking or changing live state. This orders provider submissions and gate changes. An already accepted provider message may still arrive. Use short provider timeouts and fail closed on uncertain submission.

Run the lost-response integration test, the concurrent queue tests, and a controlled provider send before opening the live gate.
