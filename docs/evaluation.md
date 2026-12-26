# Pilot verification

The offline replay matched **286 of 300** gold outcomes using the rule-based configuration. It used an isolated shipment per case, a fixed IST clock, and exact checks for the expected date, slot, address fields, and final action.

| Language | Correct | Total |
|---|---:|---:|
| English | 94 | 94 |
| Hindi | 65 | 69 |
| Hinglish | 84 | 88 |
| Tamil | 43 | 49 |

| NDR reason | Correct | Total |
|---|---:|---:|
| Customer not reachable | 89 | 101 |
| Future delivery requested | 47 | 47 |
| Address issue | 70 | 70 |
| COD not ready | 37 | 37 |
| Customer refused | 43 | 45 |

All 15 opt-out cases, 17 unsafe-request refusals, 21 no-reply cases, 97 reattempts, 55 address changes, 31 prepaid conversions, and 26 RTO cases matched. Six abuse cases and eight off-topic cases missed the expected closure or redirect. Those 14 conversations made no outcome write. The offline replay made zero duplicate outcome writes.

The checked-in multilingual regression suite replays ten additional synthetic conversations. They cover Tamil script and Latin transliteration, Hindi and Hinglish redirects, STOP priority, and legitimate delivery requests that use words such as “suggest.” It also checks Indic word boundaries and rejects a return proposal based on the shipment reason alone. The original 300-case pack is required to compare the current implementation against the historical baseline.

The Python suite passed 11 tests, including a real PostgreSQL dispatch race and the external synthetic TMS contract. The PostgreSQL check used separate service instances and verified that a pause waited for an in-flight submission and blocked the next send. The lost-response integration test simulated an applied TMS write followed by HTTP timeouts and proved that reconciliation returned one outcome. The real sandbox replay produced one timeline update for the same-key retry. The Next.js build and Playwright operations test passed.

Offline cases do not establish actual delivery, spend, or pilot impact. Measure cost per rescue after recording verified carrier outcomes and total operating cost. Live sender setup, template approval, production TMS access, recipient approval, and a controlled end-to-end send are pending.
