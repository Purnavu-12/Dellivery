# Architecture

```mermaid
flowchart LR
    Ops["Operations console"] --> API["FastAPI workflow"]
    Sandbox["Sandbox NDR feed"] --> API
    WhatsApp["WhatsApp"] --> API
    Eval["Evaluation API"] --> API
    API --> DB[("PostgreSQL")]
    Worker["Worker"] --> DB
    Worker --> WhatsApp
    Worker --> TMS["TMS"]
    API --> TMS
    API --> Redis["Redis rate budget"]
    Worker --> Redis
```

The event intake transaction deduplicates on channel, tenant and NDR ID. The live approval route checks current shipment status, operator approval, and opt-in evidence. A live conversation is tied to an authorized business sender and destination. Only one active conversation can use a live destination.

The workflow handles STOP first, then terminal-state, operator, abuse, and irreversible action checks. The model optionally classifies a projection of allowed delivery words. Raw customer messages, phone numbers, and addresses remain local. Dates, slots, permitted actions, address completeness, pincode serviceability, and confirmation are evaluated in policy code. Reply text comes from static templates and validated data.

Each confirmed action is authorized inside a transaction that persists the write intent and canonical operation key. The TMS call runs after that transaction commits. A bounded retry reuses the original key. Reconciliation checks matching shipment fields or timeline evidence. If evidence is inconclusive, operations sees an uncertain write. The worker owns due jobs and the database orders claims.

The live dispatch gate serializes provider submission with pause and STOP updates. The worker rechecks the gate immediately before provider I/O. STOP persists suppression before the TMS opt-out call and cancels queued sends. The provider can still deliver a message it already accepted. A crashed or ambiguous provider submission goes to operations instead of being resent blindly.

Database fields containing keys, customer messages, addresses, replies, and write payloads are encrypted with the configured application key. Event details use controlled metadata, and approvals use opaque digests of their evidence references. Disable infrastructure request-body logging and redact authorization headers and query strings. PostgreSQL is required for live dispatch. SQLite is for local single-process verification.
