# Dellivery demo

The [judge workspace](https://dellivery-judge.vercel.app/evaluate) includes a recording from the synthetic stack and a browser interface for the evaluator API. Use a failed shipment from an isolated TMS sandbox tenant for an interactive run.

1. Sign in to operations. In **Integrations**, show that Web Chat is enabled and run **Test connection** on TMS Sandbox. Live WhatsApp dispatch starts paused.
2. Open a sandbox case from a polled NDR or enter its AWB in **Shipment intake**. Generate a **Customer link** from the shipment details and open it in a separate tab.
3. As the customer, ask for a reattempt in a supported language. Confirm the proposed date and slot in the chat. Show the verified TMS write and its timeline entry in the inbox. A verified update confirms the reattempt was scheduled. Delivery is measured separately.
4. Open a second sandbox case. Take it over in the inbox, write a direct reply, and observe it in the customer tab. Release takeover and review both operator actions in the timeline.
5. Use **Stop messages** in the customer chat and show the opt-out in the operator timeline. Compare outreach, verified outcomes, and rescue metrics in **Pilot reporting**. A controlled WhatsApp send requires the registered sender, approvals, and live TMS access.
6. Run the offline evaluation and review the aggregate breakdown without displaying raw customer data.

If operations reports a wrong reschedule, open the shipment timeline and compare the proposed and confirmed slot with the actual TMS result. If the write is uncertain, reconcile it before authorizing a correction.
