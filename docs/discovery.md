# Dellivery pilot discovery

The NDR desk currently calls from a spreadsheet. Many customers are reached after the courier has started the return process. A failed first attempt creates an NDR. A return to origin (RTO) costs the brand roughly ₹150–200 in freight.

## Users and first release

- Customers get delivery help in English, Hinglish, Hindi, or Tamil. A confirmed response can schedule a reattempt, correct an address, switch an eligible order to prepaid, or confirm a return.
- Operators review the queue, take over chats, and stop live outreach. The pilot starts from an operations-approved list for one brand with verified contact permission.
- The operations lead sees contact, resolution, RTO, rescue, reattempt success, and cost. The evaluator has separate endpoints and an isolated sandbox.
- Automatic production intake and automatic delivery-outcome imports are outside the first cohort. Webhook and polling intake run against the sandbox.

## Four-week targets

| Measure | Definition | Target |
|---|---|---|
| RTO rate | RTO-confirmed shipments ÷ pilot shipments contacted | Below 24% |
| Reattempt success | Successfully delivered reattempts ÷ confirmed reattempts | Above 70% |
| Time to resolve | Median elapsed time from failed attempt to verified TMS outcome | Under two hours |
| Cost per rescue | Total pilot operating cost ÷ successfully rescued shipments | Review against ₹10 |
| Outreach latency | Failed attempt to first WhatsApp delivery or read receipt | Within 30 minutes |

All shipment counts use distinct AWBs within the live pilot. A zero denominator gives an unavailable rate. Successfully rescued means a delivered shipment with a confirmed non-return rescue action. A customer confirmation alone does not establish delivery.

## Week one

Record the failed-attempt, approval, provider acceptance, delivery receipt, response, and write timestamps. Check the first approved batch against TMS outcomes daily. Report delayed approvals separately from message delivery delays. Reconcile the operations evidence with the shipment result before counting a rescue. Enter pilot operating costs in INR and reconcile the amount with the cost ledger.

Any duplicate reschedule, unsafe promise, or missed STOP blocks promotion beyond the controlled batch. Sender onboarding, TMS access, and verified opt-in can delay the first live send. The sandbox remains available during a live messaging pause.
