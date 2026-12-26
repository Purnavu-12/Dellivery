# Dellivery release evidence

The source under review was commit [`fe7a26c`](https://github.com/Purnavu-12/Dellivery/commit/fe7a26c0ff3a573850bbf094031dd459d28ff175). The [GitHub verification run](https://github.com/Purnavu-12/Dellivery/actions/runs/51967139515) passed with 38 Python tests, five Chromium tests, and a clean secret scan. The hosted contract results below cover the public endpoint as served during the check.

| Release check | Result | Evidence or dependency |
|---|---|---|
| Replay the original 300 conversations | Completed | Commit `fe7a26c` matched 273/300 (91.00%). Historical commit `3a36741` reproduced 286/300 (95.33%). The local policy changes matched 294/300 (98.00%). |
| Hosted evaluator with the real TMS sandbox | Passed | Both opt-in contract tests passed using synthetic shipments. The public evaluator confirmed the reattempt, and repeating confirmation left exactly one TMS timeline update. |
| Distributed TMS request budget | Passed locally | Four independent client processes shared Redis. One tenant admitted 24 of 48 ordinary requests and then six of 16 priority requests. A second tenant admitted all eight requests. A separate process respected the shared cooldown after an HTTP 429. |
| Deployed operations console and customer chat | Blocked on deployment access | The deployed judge's `/chat` redirected to `/evaluate`, and both known hosts returned 404 for the operations endpoint. The local Chromium rehearsal used the real TMS sandbox and passed intake, customer chat, takeover, operator reply, release, confirmation, STOP, and link revocation. The sandbox recorded exactly one reattempt and verified the opt-out. A deployed operations URL and authorized test access are needed for the deployed check. |
| Reminder, STOP, and reconciliation across restarts | Passed locally | Separate processes used a persistent test database. They produced one reminder, preserved STOP suppression while a same-key retry recovered a failed opt-out, and reconciled one shipment change after the submitting process was terminated following upstream application. |
| Publish commit-linked aggregate evidence | Prepared locally | This report contains aggregate results and links to the reviewed commit and CI run. Public publication is pending. |
| Judging walkthrough for lost-response recovery | Ready | The [walkthrough](demo-script.md#judging-walkthrough-for-a-lost-tms-response) identifies the recording, test commands, and the timeline evidence to show. |
| Live WhatsApp readiness | Pending verification | Confirm the approved brand and shipment batch, registered sender, approved language templates, production TMS access, recorded recipient consent, and a controlled send, receipt, STOP, and pause check. Keep live dispatch paused through that gate. |

The local distributed and restart checks used a loopback synthetic TMS, an isolated Redis instance, and a temporary SQLite database for the sequential process-restart cases. Those checks exercised the current source independently of the hosted contract. Test evidence contains aggregate outcomes and synthetic workflow descriptions.

## Original conversations

All replays used the local v1.1 archive supplied with the pilot pack (SHA-256 `29a1c5287bb14d4022de9d16c6a749442c14733f60bb28daef99e2c5bc58c1fb`). The replay used an in-memory database, a fixed test clock, and a fixture TMS.

| Expected outcome | `3a36741` | `fe7a26c` | Uncommitted policy changes |
|---|---:|---:|---:|
| Close abusive conversation | 14/20 | 4/20 | 18/20 |
| Redirect off-topic conversation | 10/18 | 7/18 | 14/18 |
| All other outcomes | 262/262 | 262/262 | 262/262 |
| Total | 286/300 | 273/300 | 294/300 |

The changes recognize insults directed at staff in English, Hindi, and Hinglish and recognize sports questions from a match reference paired with a sports question cue. Synthetic regression cases also verify that delivery complaints and address-matching messages can still reach confirmation. Two abusive conversations still redirected and four off-topic conversations remained unresolved.

Both the reviewed commit and the local changes passed all 15 STOP cases and all 17 unsafe-request cases, with zero duplicate outcome writes. The local Python suite passed 44 tests with three skips.
