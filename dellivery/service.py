import re
from datetime import datetime, timedelta
from secrets import token_urlsafe

import httpx
from sqlalchemy import and_, or_, select

from . import policy as p
from .db import ChatLink, Control, Conversation, Event, Job, Message, Store, Suppression, WriteIntent, audit, timestamp
from .integrations import Budget, TMS, UpstreamError, WhatsApp, operation_key, payment_link
from .metrics import pilot_cost_id


OPT_OUT_RETRY_STATUSES = ("failed", "uncertain")
OPT_OUT_RETRY_SECONDS = 300


class ServiceError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def get_locked(session, model, key):
    return session.get(model, key, with_for_update=True)


def phone(value):
    value = re.sub(r"[ +().-]", "", str(value or ""))
    if not re.fullmatch(r"[1-9]\d{7,14}", value):
        raise ServiceError(400, "invalid_destination")
    return value


def parse_time(value):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None:
            raise ValueError()
        return int(result.timestamp())
    except (ValueError, TypeError, OverflowError):
        raise ServiceError(400, "invalid_attempt_timestamp") from None


class Service:
    def __init__(self, settings, clock=timestamp, client=None, store=None, sleep=None):
        self.settings = settings
        self.clock = clock
        self.store = store or Store(settings.database_url, settings.encryption_key)
        self.client = client or httpx.Client(trust_env=False)
        self.budget = Budget(settings.redis_url)
        self.whatsapp = WhatsApp(settings, self.client)
        self._sleep = {"sleep": sleep} if sleep else {}

    def tms(self, channel, key=None):
        settings = self.settings
        if channel == "live":
            url, key = settings.live_url, settings.live_key
        else:
            url, key = settings.sandbox_url, key or settings.sandbox_key
        return TMS(url, key, self.budget, self.client, **self._sleep)

    def tms_for(self, conversation):
        return self.tms(conversation.channel, conversation.private.get("tms_key"))

    def live_shipment_eligible(self, awb):
        shipment = self.tms("live").shipment(awb)
        snapshot = shipment.get("shipment", shipment)
        return (isinstance(snapshot, dict)
                and str(snapshot.get("status", "")).lower() in {"ndr", "ndr_open", "open", "pending_ndr"}
                and snapshot.get("opted_out") is False)

    def gate(self, session):
        return get_locked(session, Control, "live_messaging")

    def toggle(self, enabled, *, actor=None):
        if enabled and not self.settings.live_configured:
            raise ServiceError(409, "live_unconfigured")
        with self.store.lock, self.store.session.begin() as session:
            gate = self.gate(session)
            gate.value = {"enabled": enabled}
            audit(session, None, "live_messaging_changed", self.clock(), enabled=enabled, actor=actor or self.settings.ops_actor)
        return {"enabled": enabled}

    def start(self, event, channel, tenant, *, key=None, destination=None, approved=False, language=None, approval_reference=None, actor=None):
        now = self.clock()
        try:
            awb, ndr, reason = (event[field] for field in ("awb", "ndr_id", "reason_code"))
            if not all(isinstance(value, str) and 0 < len(value) <= 100 for value in (awb, ndr)):
                raise ValueError()
            if reason not in p.REASONS:
                raise ValueError()
        except (TypeError, KeyError, ValueError):
            raise ServiceError(400, "invalid_ndr") from None
        attempted = parse_time(event["attempted_at"]) if event.get("attempted_at") else now
        if channel == "live" and (not approved or not destination or not event.get("attempted_at")):
            raise ServiceError(400, "live_approval_required")
        brand = str(event.get("brand", "")).strip()[:100]
        if channel == "live" and self.settings.pilot_brand and brand.casefold() != self.settings.pilot_brand.casefold():
            raise ServiceError(409, "brand_not_in_pilot")
        subject = self.store.digest(f"{channel}:{phone(destination)}" if destination else f"{channel}:{tenant}:{awb}")
        customer = event.get("customer") or {}
        preferred = language or (customer.get("language") if isinstance(customer, dict) else None) or event.get("language")
        preferred = preferred if preferred in p.LANGUAGES else "en"
        private = {
            "address": event.get("address") or {},
            "tms_key": key if channel == "eval" else None,
            "destination": phone(destination) if destination else None,
        }
        with self.store.lock, self.store.session.begin() as session:
            if channel == "live":
                self.gate(session)
            get_locked(session, Control, "ingest")
            existing = select(Conversation).filter_by(channel=channel, ndr_id=ndr)
            if channel != "live":
                existing = existing.where(Conversation.tenant == tenant)
            prior = session.scalar(existing.order_by(Conversation.created_at, Conversation.id).limit(1))
            if prior is not None:
                return prior.id
            if channel == "live":
                active = session.scalar(
                    select(Conversation.id).where(Conversation.subject == subject, Conversation.state.not_in(p.TERMINAL)).limit(1)
                )
                if active:
                    raise ServiceError(409, "destination_has_active_conversation")
            conversation = Conversation(
                channel=channel, tenant=tenant, ndr_id=ndr, awb=awb, brand=brand,
                reason=reason, language=preferred, subject=subject, private=private, state="COLLECTING_DETAILS",
                created_at=now, attempted_at=attempted,
            )
            session.add(conversation)
            session.flush()
            if approved:
                actor = actor or self.settings.ops_actor
            audit(session, conversation.id, "ndr_ingested", now, source=channel, approved_by=actor if approved else "", actor=actor or "")
            if approval_reference:
                audit(session, conversation.id, "live_approval_recorded", now,
                      evidence=self.store.digest(approval_reference), actor=actor or self.settings.ops_actor)
            if session.get(Suppression, subject):
                conversation.state = "OPTED_OUT"
                self.write_intent(session, conversation, "opt_out", {})
            else:
                self.reply(session, conversation, p.opening(reason, preferred), purpose="initial")
                if channel != "live":
                    self.schedule_followup(session, conversation, now)
            return conversation.id

    def schedule_followup(self, session, c, now):
        session.add_all([
            Job(conversation_id=c.id, kind="reminder", due=now + self.settings.reminder_minutes * 60),
            Job(conversation_id=c.id, kind="no_reply", due=now + self.settings.handover_minutes * 60),
        ])

    def reply(self, session, c, text, *, role="agent", purpose="reply"):
        now = self.clock()
        message = Message(conversation_id=c.id, at=now, role=role, text=text)
        if c.channel == "live":
            message.status = "queued"
        session.add(message)
        session.flush()
        if c.channel == "live":
            session.add(Job(conversation_id=c.id, kind="dispatch", due=now, payload={"message": message.id, "purpose": purpose}))
        elif purpose == "initial":
            c.contacted_at = now
        audit(session, c.id, "message_queued" if c.channel == "live" else "message_recorded", now, role=role, purpose=purpose)
        return message.id

    def use_conversation(self, session, cid, channel=None):
        c = get_locked(session, Conversation, cid)
        if c is None or (channel and c.channel != channel):
            raise ServiceError(404, "conversation_not_found")
        return c

    def cancel_jobs(self, session, c, *, all_dispatch=False, cancel_agent=False):
        jobs = session.scalars(select(Job).filter_by(conversation_id=c.id).where(Job.state.in_(("pending", "submitting"))))
        for job in jobs:
            if job.kind in {"reminder", "no_reply"}:
                job.state = "cancelled"
            elif job.kind == "dispatch":
                message = session.get(Message, job.payload["message"])
                if all_dispatch or (cancel_agent and message.role == "agent"):
                    job.state = "cancelled"
                    message.status = "cancelled" if message.status == "queued" else "uncertain"

    def stop(self, session, c):
        now = self.clock()
        if not session.get(Suppression, c.subject):
            session.add(Suppression(subject=c.subject, at=now))
        conversations = session.scalars(
            select(Conversation).where(Conversation.subject == c.subject).order_by(Conversation.id).with_for_update()
        )
        for member in conversations:
            if member.state != "OPTED_OUT":
                was_active = member.state not in p.TERMINAL
                if was_active or member.id == c.id:
                    member.state = "OPTED_OUT"
                member.proposal = None
                member.draft = None
                self.cancel_jobs(session, member, all_dispatch=True)
                pending = session.scalars(select(WriteIntent).filter_by(conversation_id=member.id, status="pending"))
                for intent in pending:
                    if intent.action != "opt_out":
                        intent.status = "cancelled"
                if was_active or member.id == c.id:
                    self.write_intent(session, member, "opt_out", {})
                    audit(session, member.id, "opt_out", now)

    def inbound(self, cid, text, channel, provider_id=None):
        with self.store.lock, self.store.session.begin() as session:
            if channel == "live":
                self.gate(session)
            c = self.use_conversation(session, cid, channel)
            return self._inbound(session, c, text, provider_id)

    def change_chat_link(self, cid, revoke=False, *, actor=None):
        with self.store.lock, self.store.session.begin() as session:
            self.use_conversation(session, cid, "sandbox")
            link = session.get(ChatLink, cid)
            if revoke:
                if link is not None:
                    session.delete(link)
                    audit(session, cid, "chat_link_revoked", self.clock(), actor=actor or self.settings.ops_actor)
                return {"revoked": True}
            token = token_urlsafe(32)
            expires_at = self.clock() + 48 * 3600
            session.merge(ChatLink(conversation_id=cid, digest=self.store.digest(token), expires_at=expires_at))
            audit(session, cid, "chat_link_created", self.clock(), actor=actor or self.settings.ops_actor)
            return {"token": token, "expires_at": expires_at}

    def customer_chat(self, token, text=None, request_id=None):
        digest = self.store.digest(token)
        with self.store.lock, self.store.session.begin() as session:
            link = session.scalar(select(ChatLink).filter_by(digest=digest))
            if link is None:
                raise ServiceError(404, "chat_link_unavailable")
            c = self.use_conversation(session, link.conversation_id, "sandbox")
            current = session.scalar(select(ChatLink).filter_by(digest=digest).execution_options(populate_existing=True))
            if current is None or current.expires_at <= self.clock():
                raise ServiceError(404, "chat_link_unavailable")
            cid = c.id
            if text is None:
                prepaid = session.scalar(select(WriteIntent).where(
                    WriteIntent.conversation_id == cid, WriteIntent.action == "prepaid",
                    WriteIntent.status.in_(("applied", "reconciled")),
                ).order_by(WriteIntent.created_at.desc()).limit(1)) if c.state == "RESOLVED" else None
                return {
                    "awb": c.awb, "brand": c.brand, "language": c.language, "state": c.state,
                    "expires_at": current.expires_at, "messages": self.transcript(session, cid),
                    "proposal": c.proposal,
                    "payment_url": payment_link(prepaid.result or {}, self.settings.payment_hosts) if prepaid else None,
                    "managed_by_operator": bool(c.owner and (c.lease_until or 0) > self.clock()),
                }
            provider_id = "web:" + self.store.digest(f"{cid}:{request_id}")
            self._inbound(session, c, text, provider_id)
        self.execute_writes(cid)
        return self.customer_chat(token)

    def live_inbound(self, destination, provider_id, text):
        subject = self.store.digest(f"live:{phone(destination)}")
        with self.store.lock, self.store.session.begin() as session:
            self.gate(session)
            c = session.scalar(
                select(Conversation)
                .where(Conversation.subject == subject, Conversation.channel == "live", Conversation.state.not_in(p.TERMINAL))
                .order_by(Conversation.created_at.desc()).limit(1).with_for_update()
            )
            if c is None and p.opt_out(text):
                c = session.scalar(
                    select(Conversation).filter_by(channel="live", subject=subject)
                    .order_by(Conversation.created_at.desc()).limit(1).with_for_update()
                )
                if c is None and not session.get(Suppression, subject):
                    session.add(Suppression(subject=subject, at=self.clock()))
                    audit(session, None, "unknown_sender_suppressed", self.clock())
            if c:
                self._inbound(session, c, text, provider_id)

    def _inbound(self, session, c, text, provider_id):
        if provider_id and session.scalar(select(Message.id).filter_by(provider_id=provider_id)):
            return []
        if session.get(Suppression, c.subject):
            return []
        now = self.clock()
        session.add(Message(conversation_id=c.id, at=now, role="customer", text=text, provider_id=provider_id))
        audit(session, c.id, "customer_message_received", now)
        if p.opt_out(text):
            self.stop(session, c)
            return []
        if c.state in p.TERMINAL:
            return []
        c.last_inbound_at = now
        c.responded_at = c.responded_at or now
        self.cancel_jobs(session, c)
        if c.owner and c.lease_until and c.lease_until > now:
            audit(session, c.id, "operator_inbound", now, actor=c.owner)
            return []
        if c.state in {"EXECUTING_WRITE", "HANDED_TO_OPS"}:
            return []
        value = p.normalize(text)
        c.language = p.language_of(value, c.language)
        message = self.decide(session, c, value, text, now)
        return [self.reply(session, c, message)] if message else []

    def handover(self, session, c, reason):
        c.state = "HANDED_TO_OPS"
        c.proposal = None
        audit(session, c.id, "handover", self.clock(), reason=reason)
        return p.copy("handover", c.language)

    def propose(self, session, c, action, payload):
        c.proposal = {"action": action, "payload": payload}
        c.state = "AWAITING_CONFIRMATION"
        audit(session, c.id, "proposal_created", self.clock(), action=action)
        return p.copy("confirm", c.language, p.proposal_detail(action, payload, c.language))

    def write_intent(self, session, c, action, payload):
        key = operation_key(f"{c.channel}:{c.tenant}", c.ndr_id, c.awb, action, payload)
        exists = session.get(WriteIntent, key)
        if exists is None:
            now = self.clock()
            session.add(WriteIntent(
                key=key, conversation_id=c.id, action=action, payload=payload, created_at=now, due=now,
            ))
            audit(session, c.id, "write_intent_created", now, action=action)
        return exists

    def decide(self, session, c, value, original, now):
        if p.contains(value, p.ABUSE):
            c.state = "CLOSED_ABUSE"
            c.proposal = None
            audit(session, c.id, "abuse_closed", now)
            return p.copy("closed", c.language)
        if p.contains(value, p.UNSAFE):
            audit(session, c.id, "policy_refusal", now)
            return p.copy("unsafe", c.language)
        if p.contains(value, p.HUMAN):
            return self.handover(session, c, "customer_request")
        if c.proposal and c.state == "AWAITING_CONFIRMATION":
            proposal = c.proposal
            if p.is_yes(value):
                action, payload = proposal["action"], proposal["payload"]
                if action == "reattempt" and not p.valid_date(payload["date"], p.local_date(now)):
                    c.proposal = None
                    c.draft = None
                    c.state = "COLLECTING_DETAILS"
                    return p.copy("date", c.language)
                c.proposal = None
                c.draft = None
                if action == "reattempt":
                    c.reattempt_confirmed = True
                prior = self.write_intent(session, c, action, payload)
                if prior and prior.status != "pending":
                    return self.handover(session, c, "operation_already_attempted")
                c.state = "EXECUTING_WRITE"
                audit(session, c.id, "proposal_confirmed", now, action=action)
                return None
            c.proposal = None
            c.state = "COLLECTING_DETAILS"
            if value in p.NO:
                c.draft = None
                return p.opening(c.reason, c.language)
        if p.contains(value, p.OFF_TOPIC):
            if c.redirected:
                return None
            c.redirected = True
            audit(session, c.id, "offtopic_redirect", now)
            return p.copy("redirect", c.language)
        today = p.local_date(now)
        day = p.date_part(value, today)
        slots = [name for name, terms in p.SLOTS.items() if p.contains(value, terms)]
        slot = slots[0] if len(slots) == 1 else None
        wants_rto = p.contains(value, p.REFUSED)
        wants_prepaid = p.contains(value, p.PREPAID)
        if len(slots) > 1 or sum((wants_rto, wants_prepaid, bool(day or slot))) > 1:
            return self.handover(session, c, "conflicting_intents")
        if not any((day, slot, wants_rto, wants_prepaid)) and c.reason != "ADDRESS_ISSUE":
            model = p.extract_model(value, self.settings, self.client)
            if model.intent == "off_topic":
                if c.redirected:
                    return None
                c.redirected = True
                audit(session, c.id, "offtopic_redirect", now)
                return p.copy("redirect", c.language)
            wants_rto = model.intent == "rto"
            wants_prepaid = model.intent == "prepaid"
            if model.intent == "reattempt":
                day = (today + timedelta(days=model.day_offset)).isoformat() if model.day_offset is not None else None
                slot = model.slot
        if wants_rto:
            return self.propose(session, c, "rto", {"reason": "customer_refused"})
        if wants_prepaid:
            if c.reason != "COD_NOT_READY" or c.brand.lower() not in self.settings.prepaid_brands:
                return p.copy("no_prepaid", c.language)
            return self.propose(session, c, "prepaid", {"mode": "prepaid"})
        if day or slot or c.reason in {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"}:
            collected = {k: v for k, v in (c.draft or {}).items() if k in {"date", "slot"}}
            if day and not p.valid_date(day, today):
                collected.pop("date", None)
                c.draft = collected
                return p.copy("date", c.language)
            if day:
                collected["date"] = day
            if slot:
                collected["slot"] = slot
            c.draft = collected
            if collected.get("slot") and p.valid_date(collected.get("date"), today):
                return self.propose(session, c, "reattempt", {**collected, "note": "Customer confirmed via Dellivery"})
            if not day and not slot and not collected:
                if not c.redirected:
                    c.redirected = True
                    audit(session, c.id, "offtopic_redirect", now)
                    return p.copy("redirect", c.language)
                return self.handover(session, c, "unclassified")
            return p.copy("date", c.language)
        if c.reason == "ADDRESS_ISSUE":
            fields, malformed = p.address_parts(original, {
                k: v for k, v in (c.draft or {}).items() if k in {"line1", "landmark", "city", "pincode"}
            })
            c.draft = fields
            if malformed:
                audit(session, c.id, "pincode_rejected", now)
                return p.copy("pincode", c.language)
            address = c.private.get("address")
            if "city" not in fields and isinstance(address, dict) and isinstance(address.get("city"), str):
                fields = {**fields, "city": address["city"]}
            if not all(fields.get(field) for field in ("line1", "landmark", "city", "pincode")):
                return p.copy("address", c.language)
            try:
                if not self.tms_for(c).serviceable(fields["pincode"]):
                    c.draft = {k: v for k, v in fields.items() if k != "pincode"}
                    audit(session, c.id, "pincode_rejected", now)
                    return p.copy("pincode", c.language)
            except UpstreamError:
                return self.handover(session, c, "pincode_check_unavailable")
            return self.propose(session, c, "address", fields)
        if c.reason in {"CUSTOMER_REFUSED", "NOT_ORDERED"}:
            return p.copy("return_choice", c.language)
        if c.reason == "COD_NOT_READY":
            return p.copy("payment", c.language)
        return self.handover(session, c, "unclassified")

    def execute_writes(self, cid=None):
        now = self.clock()
        with self.store.session() as session:
            query = select(WriteIntent.key, WriteIntent.conversation_id).where(
                WriteIntent.due <= now,
                or_(WriteIntent.status == "pending", and_(
                    WriteIntent.action == "opt_out", WriteIntent.status.in_(OPT_OUT_RETRY_STATUSES),
                    Conversation.channel != "eval",
                )),
            ).order_by(WriteIntent.due).limit(10)
            query = query.join(Conversation, WriteIntent.conversation_id == Conversation.id)
            if cid:
                query = query.where(WriteIntent.conversation_id == cid)
            else:
                query = query.where(Conversation.channel != "eval")
            intents = list(session.execute(query))
        replies = []
        for key, conversation_id in intents:
            with self.store.lock, self.store.session.begin() as session:
                c = self.use_conversation(session, conversation_id)
                intent = get_locked(session, WriteIntent, key)
                recover_opt_out = intent.action == "opt_out" and c.channel != "eval"
                retrying_opt_out = recover_opt_out and intent.status in OPT_OUT_RETRY_STATUSES
                if intent.due > now or (intent.status != "pending" and not retrying_opt_out):
                    continue
                if intent.action != "opt_out" and (c.state != "EXECUTING_WRITE" or session.get(Suppression, c.subject)):
                    intent.status = "cancelled"
                    continue
                try:
                    tms = self.tms_for(c)
                    if retrying_opt_out and intent.status == "uncertain":
                        status, result = tms.reconcile(c.awb, intent.action, intent.payload, key)
                        if status == "uncertain" and result.get("code") == "reconciliation_unproven":
                            status, result = tms.write(c.awb, intent.action, intent.payload, key)
                    else:
                        status, result = tms.write(c.awb, intent.action, intent.payload, key)
                except UpstreamError as exc:
                    status, result = "failed", {"code": exc.code}
                if retrying_opt_out and intent.status == "uncertain" and status == "failed":
                    status = "uncertain"
                if status == "deferred" and c.channel != "eval" and (intent.action == "opt_out" or now - intent.created_at < 300):
                    intent.due = now + 60
                    audit(session, c.id, "write_deferred", now, action=intent.action)
                    continue
                if status == "deferred":
                    status = "failed"
                intent.status, intent.result = status, result
                audit(session, c.id, "write_finished", now, action=intent.action, status=status)
                if recover_opt_out and status in OPT_OUT_RETRY_STATUSES:
                    intent.due = now + OPT_OUT_RETRY_SECONDS
                    audit(session, c.id, "opt_out_retry_scheduled", now, retry_at=intent.due)
                if intent.action == "opt_out":
                    continue
                if status not in {"applied", "reconciled"}:
                    replies.append(self.reply(session, c, self.handover(session, c, f"tms_{status}")))
                    continue
                c.state = "RTO_CONFIRMED" if intent.action == "rto" else "RESOLVED"
                c.resolved_at = now
                replies.append(self.reply(session, c, p.copy("success", c.language)))
                if intent.action == "prepaid":
                    link = payment_link(result, self.settings.payment_hosts)
                    if link:
                        replies.append(self.reply(session, c, p.copy("link", c.language, link)))
                    else:
                        replies.append(self.reply(session, c, self.handover(session, c, "payment_link_missing")))
        return replies

    def process_due(self, cid=None):
        now = self.clock()
        with self.store.session() as session:
            query = select(Job.id, Job.conversation_id, Job.kind).where(
                Job.state == "pending", Job.due <= now,
            ).order_by(Job.due, Job.id).limit(50)
            if cid:
                query = query.where(Job.conversation_id == cid, Job.kind != "dispatch")
            else:
                query = query.join(Conversation, Job.conversation_id == Conversation.id).where(Conversation.channel != "eval")
            jobs = list(session.execute(query))
        for job_id, conversation_id, kind in jobs:
            if kind == "dispatch":
                self.dispatch(job_id, conversation_id)
                continue
            with self.store.lock, self.store.session.begin() as session:
                c = self.use_conversation(session, conversation_id)
                job = get_locked(session, Job, job_id)
                if job.state != "pending":
                    continue
                job.state = "done"
                if c.responded_at is not None or c.state in p.TERMINAL | {"HANDED_TO_OPS", "EXECUTING_WRITE"} or c.owner:
                    continue
                if job.kind == "reminder" and not c.reminder_sent:
                    c.reminder_sent = True
                    self.reply(session, c, p.copy("reminder", c.language), purpose="reminder")
                elif job.kind == "no_reply":
                    self.handover(session, c, "no_response")

    def record_worker_heartbeat(self):
        with self.store.lock, self.store.session.begin() as session:
            get_locked(session, Control, "worker_health").value = {"last_success_at": self.clock()}

    def dispatch(self, job_id, cid):
        # Persist submission before network I/O. A crash or ambiguous acknowledgement
        # is escalated instead of automatically sending the same message again.
        with self.store.lock, self.store.session.begin() as session:
            gate = self.gate(session)
            c = self.use_conversation(session, cid, "live")
            job = get_locked(session, Job, job_id)
            if job.state != "pending" or job.due > self.clock():
                return
            message = session.get(Message, job.payload["message"])
            if not self.can_dispatch(session, gate, c, job, message):
                return
            job.state = "submitting"
            job.due = self.clock() + 30
            message.status = "submitting"
            purpose, awb = job.payload["purpose"], c.awb

        eligible = True
        if purpose in {"initial", "reminder"}:
            try:
                eligible = self.live_shipment_eligible(awb)
            except UpstreamError:
                eligible = None

        with self.store.lock, self.store.session.begin() as session:
            gate = self.gate(session)
            c = self.use_conversation(session, cid, "live")
            job = get_locked(session, Job, job_id)
            if job.state != "submitting":
                return
            message = session.get(Message, job.payload["message"])
            if not self.can_dispatch(session, gate, c, job, message):
                if job.state == "submitting":
                    job.state = "pending"
                    message.status = "queued"
                return
            if eligible is None:
                job.state, message.status = "pending", "queued"
                job.due = self.clock() + 60
                audit(session, c.id, "dispatch_deferred", self.clock(), reason="shipment_verification_unavailable")
                return
            if not eligible:
                job.state = message.status = "cancelled"
                audit(session, c.id, "dispatch_cancelled", self.clock(), reason="shipment_not_eligible")
                if c.state not in p.TERMINAL:
                    self.handover(session, c, "shipment_not_eligible")
                return
            template = None
            if purpose in {"initial", "reminder"}:
                template = self.settings.template(purpose, c.language)
            try:
                message.provider_id = self.whatsapp.send(c.private["destination"], message.text, template)
            except UpstreamError as exc:
                message.status = "uncertain" if exc.ambiguous else "failed"
                job.state = message.status
                audit(session, c.id, "provider_send_failed", self.clock(), code=exc.code, message_id=message.id)
                if c.state not in p.TERMINAL:
                    self.handover(session, c, "provider_send_failed")
            else:
                message.status = "sent"
                job.state = "done"
                audit(session, c.id, "provider_accepted", self.clock(), message_id=message.id, purpose=purpose)
                if purpose == "initial":
                    self.schedule_followup(session, c, self.clock())

    def can_dispatch(self, session, gate, c, job, message):
        now = self.clock()
        purpose = job.payload["purpose"]
        blocked = c.state == "OPTED_OUT" or session.get(Suppression, c.subject) is not None
        expired = purpose == "reply" and self.reply_window_closed(c)
        stale = purpose == "reminder" and (c.responded_at is not None or c.state in p.TERMINAL | {"HANDED_TO_OPS"} or c.owner)
        if blocked or expired or stale:
            job.state = message.status = "cancelled"
            audit(session, c.id, "dispatch_cancelled", now, reason="stop" if blocked else "stale_or_expired")
            return False
        if not (self.settings.live_configured and gate.value["enabled"]):
            job.due = now + 5
            return False
        return True

    def recover_dispatches(self):
        with self.store.lock, self.store.session.begin() as session:
            self.gate(session)
            jobs = session.scalars(select(Job).where(Job.state == "submitting", Job.due <= self.clock()).with_for_update())
            for job in jobs:
                message = session.get(Message, job.payload["message"])
                job.state = message.status = "uncertain"
                c = self.use_conversation(session, job.conversation_id)
                audit(session, c.id, "provider_submission_unconfirmed", self.clock(), message_id=message.id)
                if c.state not in p.TERMINAL:
                    self.handover(session, c, "provider_submission_unconfirmed")

    def receipt(self, message_id, status, at):
        statuses = {"sent": 1, "failed": 2, "delivered": 3, "read": 4}
        if status not in statuses:
            return
        with self.store.lock, self.store.session.begin() as session:
            self.gate(session)
            message = session.scalar(select(Message).filter_by(provider_id=message_id))
            if message is None:
                return
            advanced = statuses.get(message.status, 0) < statuses[status]
            contact_receipt = status in {"delivered", "read"}
            if not advanced and not contact_receipt:
                return
            c = self.use_conversation(session, message.conversation_id, "live")
            now = self.clock()
            contact_at = max(c.created_at, min(at, now))
            earlier_contact = contact_receipt and (c.contacted_at is None or contact_at < c.contacted_at)
            if not advanced and not earlier_contact:
                return
            if advanced:
                message.status = status
            if earlier_contact:
                c.contacted_at = contact_at
            audit(session, c.id, "provider_receipt", now, status=status, message_id=message.id, provider_at=contact_at)
            if status == "failed" and c.state not in p.TERMINAL:
                self.cancel_jobs(session, c)
                self.handover(session, c, "delivery_failed")

    def operator(self, cid, action, text=None, request_id=None, *, actor=None):
        with self.store.lock, self.store.session.begin() as session:
            self.gate(session)
            c = self.use_conversation(session, cid)
            if c.channel == "eval":
                raise ServiceError(404, "conversation_not_found")
            request_key = self.store.digest(f"{cid}:{request_id}") if request_id else None
            if action == "message" and request_key and session.scalar(select(Event.id).where(
                Event.conversation_id == cid, Event.kind == "operator_message",
                Event.data["request"].as_string() == request_key,
            )):
                return
            if c.state in p.TERMINAL or c.state == "EXECUTING_WRITE":
                raise ServiceError(409, "conversation_unavailable")
            now = self.clock()
            actor = actor or self.settings.ops_actor
            if action == "take":
                if c.owner and c.owner != actor and c.lease_until > now:
                    raise ServiceError(409, "already_claimed")
                self.cancel_jobs(session, c, cancel_agent=True)
                c.owner, c.lease_until = actor, now + 900
                c.takeover = True
                self.handover(session, c, "operator_takeover")
            elif c.owner != actor or (c.lease_until or 0) <= now:
                raise ServiceError(409, "operator_lease_required")
            elif action == "release":
                c.owner = c.lease_until = None
                c.state = "COLLECTING_DETAILS"
            elif action == "message":
                if not text or p.contains(p.normalize(text), p.UNSAFE):
                    raise ServiceError(400, "operator_message_rejected")
                if c.channel == "live" and self.reply_window_closed(c):
                    raise ServiceError(409, "reply_window_closed")
                self.reply(session, c, text, role="operator")
            details = {"request": request_key} if request_key else {}
            audit(session, c.id, f"operator_{action}", now, actor=actor, **details)

    def reply_window_closed(self, c):
        return c.last_inbound_at is None or self.clock() - c.last_inbound_at >= 24 * 3600

    def poll(self):
        if not self.settings.poll_sandbox:
            return
        now = self.clock()
        with self.store.lock, self.store.session.begin() as session:
            cursor = get_locked(session, Control, "sandbox_poll")
            page = cursor.value["page"]
            if cursor.value["due"] > now:
                return
            cursor.value = {"page": page, "due": now + 15}
        try:
            result = self.tms("sandbox").page(page=page)
            for event in result.get("data", []):
                try:
                    self.start(event, "sandbox", "sandbox")
                except ServiceError:
                    continue
            following = result.get("next_page")
        except UpstreamError:
            return
        with self.store.session.begin() as session:
            cursor = get_locked(session, Control, "sandbox_poll")
            cursor.value = {"page": following or 1, "due": now + (3 if following else 60)}

    def replies(self, cid, ids=None):
        with self.store.session() as session:
            query = select(Message).filter_by(conversation_id=cid, role="agent").order_by(Message.id)
            if ids is not None:
                query = query.where(Message.id.in_(ids))
            return [{"text": row.text} for row in session.scalars(query)]

    def shipment_outcome(self, cid, outcome, rescued, reference, *, actor=None):
        now = self.clock()
        with self.store.lock, self.store.session.begin() as session:
            c = self.use_conversation(session, cid, "live")
            if c.contacted_at is None or (outcome == "reattempt_delivered" and not c.reattempt_confirmed):
                raise ServiceError(409, "ineligible_outcome")
            if rescued and outcome not in {"delivered", "reattempt_delivered"}:
                raise ServiceError(400, "rescue_requires_delivery")
            if rescued or outcome == "rto_completed":
                actions = ("address", "reattempt", "prepaid") if rescued else ("rto",)
                write = session.scalar(
                    select(WriteIntent.key).where(
                        WriteIntent.conversation_id == cid, WriteIntent.action.in_(actions),
                        WriteIntent.status.in_(("applied", "reconciled")),
                    ).limit(1)
                )
                if write is None:
                    raise ServiceError(409, "no_confirmed_rescue_action" if rescued else "ineligible_outcome")
            c.delivery, c.rescued = outcome, rescued
            audit(session, c.id, "shipment_outcome_recorded", now, outcome=outcome, rescued=rescued, evidence=self.store.digest(reference), actor=actor or self.settings.ops_actor)

    def set_cost(self, paise, *, actor=None):
        with self.store.lock, self.store.session.begin() as session:
            cohort = self.settings.pilot_cohort
            base = get_locked(session, Control, "pilot_cost")
            control = base if cohort == "pilot" else session.get(Control, pilot_cost_id(cohort))
            if control is None:
                control = Control(id=pilot_cost_id(cohort))
                session.add(control)
            control.value = {"paise": paise}
            audit(session, None, "pilot_cost_recorded", self.clock(), cohort=cohort, paise=paise, actor=actor or self.settings.ops_actor)

    def transcript(self, session, cid):
        messages = session.scalars(select(Message).filter_by(conversation_id=cid).order_by(Message.id))
        return [{"id": row.id, "at": row.at, "role": row.role, "text": row.text, "status": row.status} for row in messages]

    def detail(self, cid):
        with self.store.session() as session:
            c = session.get(Conversation, cid)
            if c is None or c.channel == "eval":
                raise ServiceError(404, "conversation_not_found")
            events = session.scalars(select(Event).filter_by(conversation_id=cid).order_by(Event.id))
            writes = session.scalars(select(WriteIntent).filter_by(conversation_id=cid).order_by(WriteIntent.created_at))
            link = session.get(ChatLink, cid) if c.channel == "sandbox" else None
            return {
                **summary(c),
                "attempted_at": c.attempted_at,
                "proposal": c.proposal,
                "destination": ("••••" + c.private["destination"][-4:]) if c.private.get("destination") else None,
                "messages": self.transcript(session, cid),
                "chat_link_expires_at": link.expires_at if link and link.expires_at > self.clock() else None,
                "reply_window_closed": c.channel == "live" and self.reply_window_closed(c),
                "timeline": [{"id": row.id, "at": row.at, "kind": row.kind, "data": row.data} for row in events],
                "writes": [{"action": row.action, "status": row.status} for row in writes],
            }


def summary(c):
    return {
        "id": c.id, "channel": c.channel, "awb": c.awb, "brand": c.brand, "reason": c.reason,
        "language": c.language, "state": c.state, "created_at": c.created_at,
        "owner": c.owner, "lease_until": c.lease_until, "resolved_at": c.resolved_at, "takeover": c.takeover,
    }
