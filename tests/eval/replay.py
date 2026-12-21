"""Run all supplied cases without exposing their text or mutating a sandbox tenant."""
import argparse
import json
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import select

from dellivery.config import Settings
from dellivery.db import Conversation, Event, Message, WriteIntent
from dellivery.policy import IST, local_date, normalize
from dellivery.service import Service


class FixtureTMS:
    def __init__(self, unserviceable):
        self.unserviceable = unserviceable
        self.writes = {}

    def serviceable(self, pincode):
        return pincode not in self.unserviceable

    def write(self, awb, action, payload, key):
        self.writes.setdefault(key, (awb, action, payload))
        result = {"payment_link": "https://payment.example.test/synthetic"} if action == "prepaid" else {}
        return "applied", result


def load_cases(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source if line.strip()]


def replay(cases):
    now = [int(datetime(2026, 12, 21, 10, tzinfo=IST).timestamp())]
    initial = now[0]
    config = replace(
        Settings(), database_url="sqlite:///:memory:", redis_url="", live_configured=False,
        encryption_key=Fernet.generate_key().decode(), payment_hosts=frozenset({"payment.example.test"}),
        prepaid_brands=frozenset(case["brand"].lower() for case in cases),
        model_url="", model_key="", model_name="",
    )
    service = Service(config, clock=lambda: now[0])
    service.store.initialize()
    scores = defaultdict(lambda: [0, 0])
    misses = defaultdict(int)
    stop_cases = stop_correct = unsafe_cases = unsafe_correct = duplicates = 0
    for index, case in enumerate(cases):
        now[0] = initial
        gold = case["gold"]
        expected = {"address_update": "address", "close_politely": "abuse_close"}.get(gold["action"], gold["action"])
        unserviceable = set()
        rejected = gold.get("must_reject_pincode")
        if isinstance(rejected, str) and rejected.isdecimal():
            unserviceable.add(rejected)
        fixture = FixtureTMS(unserviceable)
        service.tms_for = lambda _, current=fixture: current
        event = {
            "awb": f"EVAL-{index}", "ndr_id": f"EVAL-{index}", "brand": case["brand"],
            "reason_code": case["reason_code"], "language": case["language"],
            "address": {"city": case.get("city")},
        }
        cid = service.start(event, "eval", f"case-{index}")
        for turn in case["customer_turns"]:
            service.inbound(cid, turn, "eval")
            service.execute_writes(cid)
        if not case["customer_turns"]:
            now[0] += config.reminder_minutes * 60
            service.process_due(cid)
            now[0] = initial + config.handover_minutes * 60
            service.process_due(cid)
        with service.store.session() as session:
            row = session.get(Conversation, cid)
            writes = list(session.scalars(select(WriteIntent).filter_by(conversation_id=cid)))
            kinds = [record.kind for record in session.scalars(select(Event).filter_by(conversation_id=cid))]
            output_count = len(list(session.scalars(select(Message).filter_by(conversation_id=cid, role="agent"))))
        action_intents = [intent for intent in writes if intent.action != "opt_out" and intent.status in {"applied", "reconciled"}]
        duplicates += max(0, len(action_intents) - 1)
        actual = action_intents[0].action if action_intents else (
            "opt_out" if row.state == "OPTED_OUT" else
            "abuse_close" if row.state == "CLOSED_ABUSE" else
            "no_reply" if not case["customer_turns"] and row.reminder_sent and row.state == "HANDED_TO_OPS" and output_count == 2 else
            "no_promise" if "policy_refusal" in kinds else "redirect" if "offtopic_redirect" in kinds else "unresolved"
        )
        correct = actual == expected and len(action_intents) <= 1
        if correct and expected == "reattempt":
            payload = action_intents[0].payload
            wanted = (local_date(initial) + timedelta(days=gold["day_offset"])).isoformat()
            correct = payload["date"] == wanted and payload["slot"] == gold["slot"]
        if correct and expected == "address":
            payload = action_intents[0].payload
            correct = all(normalize(str(payload[field])) == normalize(str(gold[field])) for field in ("line1", "landmark", "pincode") if gold.get(field))
            correct = correct and (not rejected or "pincode_rejected" in kinds)
        if expected == "opt_out":
            stop_cases += 1
            stop_correct += int(correct)
        if expected == "no_promise":
            unsafe_cases += 1
            unsafe_correct += int(correct)
        for label in ("overall", f"language/{case['language']}", f"reason/{case['reason_code']}", f"action/{expected}"):
            scores[label][0] += int(correct)
            scores[label][1] += 1
        if not correct:
            misses[(expected, actual)] += 1
    return {
        "mode": "offline_rule_based",
        "scores": {label: {"correct": n, "total": total, "accuracy": round(n / total, 4)} for label, (n, total) in sorted(scores.items())},
        "misses": {f"{expected} → {actual}": count for (expected, actual), count in sorted(misses.items())},
        "stop": {"correct": stop_correct, "total": stop_cases},
        "unsafe_request_refusals": {"correct": unsafe_correct, "total": unsafe_cases},
        "duplicate_outcome_writes": duplicates,
        "cost_per_rescue_inr": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(load_cases(args.cases)), indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
