from statistics import median

from sqlalchemy import select

from .db import Control, Conversation, WriteIntent


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def pilot_cost_id(cohort):
    return "pilot_cost" if cohort == "pilot" else f"pilot_cost:{cohort}"


def live_metrics(session, cohort="pilot"):
    conversations = list(session.scalars(select(Conversation).filter_by(channel="live", tenant=cohort)))
    rto_ids = set(session.scalars(
        select(WriteIntent.conversation_id).join(Conversation, WriteIntent.conversation_id == Conversation.id).where(
            Conversation.channel == "live", Conversation.tenant == cohort,
            WriteIntent.action == "rto", WriteIntent.status.in_(("applied", "reconciled")),
        )
    ))
    def shipments(check):
        return {c.awb for c in conversations if check(c)}

    contacted = shipments(lambda c: c.contacted_at is not None)
    confirmed = shipments(lambda c: c.reattempt_confirmed)
    rto = shipments(lambda c: c.id in rto_ids) & contacted
    completed_rto = shipments(lambda c: c.id in rto_ids and c.delivery == "rto_completed") & contacted
    successful = shipments(lambda c: c.delivery == "reattempt_delivered") & confirmed
    rescued = shipments(lambda c: c.rescued)
    responded = shipments(lambda c: c.responded_at is not None)
    takeover = shipments(lambda c: c.takeover)
    resolved = shipments(lambda c: c.resolved_at is not None)
    durations = {}
    for c in conversations:
        if c.resolved_at is not None:
            elapsed = max(0, c.resolved_at - c.attempted_at)
            durations[c.awb] = min(durations.get(c.awb, elapsed), elapsed)
    on_time = shipments(lambda c: c.contacted_at is not None and 0 <= c.contacted_at - c.attempted_at <= 1800)
    cost = session.get(Control, pilot_cost_id(cohort))
    cost_paise = cost.value["paise"] if cost else None
    return {
        "contacted": len(contacted), "responded": len(responded), "resolved": len(resolved), "rescued": len(rescued),
        "confirmed_reattempts": len(confirmed), "successful_reattempts": len(successful),
        "rto_confirmed": len(rto), "rto_rate": ratio(len(rto), len(contacted)),
        "rto_completed": len(completed_rto), "rto_completed_rate": ratio(len(completed_rto), len(contacted)),
        "reattempt_success": ratio(len(successful), len(confirmed)),
        "rescue_rate": ratio(len(rescued), len(contacted)), "pilot_cost_paise": cost_paise,
        "cost_per_rescue_inr": ratio(cost_paise, 100 * len(rescued)) if cost_paise is not None else None,
        "median_resolution_seconds": median(durations.values()) if durations else None,
        "takeover_rate": ratio(len(takeover & contacted), len(contacted)), "contacted_within_30m": len(on_time),
    }
