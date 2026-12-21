# Dellivery pilot calculations

| Metric | Numerator | Denominator | Units |
|---|---|---|---|
| RTO rate | Distinct contacted pilot AWBs with a verified TMS RTO action | Distinct pilot AWBs contacted | Fraction |
| Reattempt success | Distinct AWBs with a successfully delivered reattempt | Distinct pilot AWBs with a customer-confirmed reattempt | Fraction |
| Cost per rescue | Total pilot operating cost converted from paise | Distinct successfully rescued pilot AWBs | INR per shipment |

Delivery or read receipt establishes contact. Operator evidence establishes delivery. A successful rescue requires verified delivery and an applied or reconciled non-return action. Use a single cohort and accounting period. A zero denominator yields no estimate.

At 30 TMS requests per minute and 50 NDRs per page, a 2,000-event feed takes 40 reads. Reserving six requests for priority operations gives a maximum of 24 poll reads per minute. A full first sweep takes more than a minute. Keep webhook intake enabled when the integration can verify it.

Estimate avoided RTO freight as successfully rescued shipments multiplied by the estimated incremental return freight per shipment. This is a planning estimate. For net savings, subtract pilot operating cost and use an observed comparison cohort before attributing all delivered shipments to the pilot.

For an illustrative cost estimate, assume ₹220 in messaging, ₹40 in model usage, ₹2,500 in operations time, and ₹400 in infrastructure for a cohort with 340 confirmed rescues. The estimated cost is ₹3,160 ÷ 340, or **₹9.29 per rescue**. Replace each assumption with the pilot ledger before reporting an actual result.
