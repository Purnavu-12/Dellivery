# API

The web app forwards same-origin `/api/` to FastAPI. Operations requests require `Authorization: Bearer <OPS_TOKEN>`. Responses containing operational data use no-store caching. The evaluator is an isolated deployment.

| Request | Purpose |
|---|---|
| `GET /health` | Database readiness |
| `GET /api/ops/conversations` | Filtered and paginated sandbox and live queue. `search` matches the AWB or brand. |
| `GET /api/ops/conversations/{id}` | Messages, proposal, writes, and timeline |
| `POST /api/ops/conversations/{id}/take` | Acquire or renew a 15-minute operator lease |
| `POST /api/ops/conversations/{id}/release` | Return the conversation to the workflow |
| `POST /api/ops/conversations/{id}/message` | Queue an operator reply with a valid lease and `{"text":"..."}`. Reuse an optional UUID `request_id` to retry the same submission. |
| `GET /api/ops/messaging` | Read live gate state and readiness |
| `PUT /api/ops/messaging` | Pause or resume live sends with `{"enabled":false}` or `true` |
| `POST /api/ops/live` | Approve one live NDR using `awb`, `destination`, `opted_in:true`, and `approval_reference`. Optional `language` is `en`, `hinglish`, `hi`, or `ta`. |
| `PUT /api/ops/conversations/{id}/outcome` | Record a verified `outcome`, `rescued` flag and `evidence_reference` |
| `GET /api/ops/metrics` | Read live pilot counts, rates, latency and cost. Optional `cohort` selects an earlier cohort. |
| `PUT /api/ops/pilot-cost` | Set total pilot operating cost using nonnegative integer `paise` |
| `GET /api/ops/integrations` | Read configuration state and last activity for the three integrations |
| `POST /api/ops/integrations/tms/check` | Verify sandbox credentials with a read-only TMS request |

The sandbox routes require `SANDBOX_ENABLED=true`. `POST /api/ops/sandbox` accepts `{"awb":"..."}`. `POST /api/ops/sandbox/{id}/messages` accepts `{"text":"..."}`. The TMS webhook requires a trusted relay forwarding the configured `X-Dellivery-Webhook-Secret` and an `ndr.created` event. Use polling if the sandbox cannot supply verifiable events through a trusted relay.

## Customer web chat

With the sandbox enabled, an operator can create or replace the 48-hour link for a sandbox conversation with `POST /api/ops/conversations/{id}/chat-link`, or revoke it with `DELETE` on the same route. The link puts the token in the browser fragment. The chat sends it as a bearer token to `GET /api/chat` for the customer transcript or `POST /api/chat/messages` with `{"text":"...","request_id":"<UUID>"}`. Retry an interrupted send with the same UUID. The server stores only the link digest. Customer links grant access to one sandbox shipment and expire independently of operator access.

## Evaluation contract

With `EVAL_MODE=true`, `POST /api/eval/conversations` accepts `{"awb":"...","tms_api_key":"..."}` and returns `{"conversation_id":"...","messages":[{"text":"..."}]}`. The key is encrypted and scoped to the evaluator conversation. With `EVAL_TOKEN` set, requests require its bearer token.

`POST /api/eval/conversations/{id}/messages` accepts `{"text":"..."}` and returns `{"messages":[{"text":"..."}]}`. It waits for the workflow and any resulting TMS write or reconciliation. The server serializes requests for the same evaluation conversation.

## WhatsApp webhook

Expose `GET /api/whatsapp/webhook` for the provider verification challenge and `POST /api/whatsapp/webhook` for signed events. Dellivery checks the incoming signature, business phone ID, and message ID. Duplicate inbound messages and out-of-order receipts do not create additional actions.
