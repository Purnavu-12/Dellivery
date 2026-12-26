import hashlib
import json
import math
import random
import re
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from redis import Redis
from redis.exceptions import RedisError


class UpstreamError(Exception):
    def __init__(self, code: str, ambiguous: bool = False):
        super().__init__(code)
        self.code = code
        self.ambiguous = ambiguous


LIMIT_SCRIPT = """
local clock = redis.call('TIME')
local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
if redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - 60000)
local limit = tonumber(ARGV[1])
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then return 0 end
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('EXPIRE', KEYS[1], 61)
return 1
"""


class Budget:
    def __init__(self, redis_url="", monotonic=time.monotonic):
        self.redis = Redis.from_url(redis_url, socket_timeout=1) if redis_url else None
        self.monotonic = monotonic
        self.history = defaultdict(deque)
        self.failures = {}
        self.cooldown = {}
        self.lock = Lock()

    def acquire(self, scope, priority):
        limit = 30 if priority else 24
        try:
            if self.redis:
                return bool(self.redis.eval(
                    LIMIT_SCRIPT, 2, f"dellivery:budget:{scope}", f"dellivery:cooldown:{scope}", limit, uuid4().hex,
                ))
            with self.lock:
                now = self.monotonic()
                if self.cooldown.get(scope, 0) > now:
                    return False
                events = self.history[scope]
                while events and events[0] <= now - 60:
                    events.popleft()
                if len(events) >= limit:
                    return False
                events.append(now)
                return True
        except RedisError:
            raise UpstreamError("budget_unavailable") from None

    def block_for(self, scope, seconds):
        try:
            if self.redis:
                self.redis.psetex(f"dellivery:cooldown:{scope}", max(1, math.ceil(seconds * 1000)), "1")
            else:
                with self.lock:
                    self.cooldown[scope] = max(self.cooldown.get(scope, 0), self.monotonic() + seconds)
        except RedisError:
            raise UpstreamError("budget_unavailable") from None

    def check(self, scope):
        with self.lock:
            count, until = self.failures.get(scope, (0, 0))
            if count >= 5 and self.monotonic() < until:
                raise UpstreamError("circuit_open")
            if count >= 5:
                self.failures.pop(scope, None)

    def record(self, scope, failed):
        with self.lock:
            if failed:
                count, _ = self.failures.get(scope, (0, 0))
                self.failures[scope] = (count + 1, self.monotonic() + 30)
            else:
                self.failures.pop(scope, None)


def retry_after(value):
    try:
        seconds = float(value)
        return max(0, seconds) if math.isfinite(seconds) else None
    except (TypeError, ValueError):
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def operation_key(tenant, ndr, awb, action, payload):
    canonical = json.dumps([tenant, ndr, awb, action, payload], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


TMS_PATHS = {"prepaid": "payment-mode", "opt_out": "opt-out"}
REQUIRED = {
    "reattempt": ("date", "slot"),
    "address": ("line1", "landmark", "city", "pincode"),
    "prepaid": ("mode",),
    "rto": ("reason",),
    "opt_out": (),
}


class TMS:
    def __init__(self, url, key, budget, client, sleep=time.sleep):
        if not url or not key:
            raise UpstreamError("tms_unconfigured")
        self.url = url.rstrip("/")
        self.key = key
        self.scope = hashlib.sha256(key.encode()).hexdigest()
        self.budget = budget
        self.client = client
        self.sleep = sleep

    def request(self, method, path, *, params=None, payload=None, key=None, priority=False):
        headers = {"Authorization": f"Bearer {self.key}"}
        if key:
            headers["Idempotency-Key"] = key
        ambiguous = False
        for attempt in range(3):
            try:
                self.budget.check(self.scope)
                if not self.budget.acquire(self.scope, priority):
                    raise UpstreamError("rate_budget")
            except UpstreamError as exc:
                raise UpstreamError(exc.code, ambiguous) from None
            delay = None
            try:
                response = self.client.request(
                    method, self.url + path, params=params, json=payload, headers=headers,
                    timeout=3, follow_redirects=False,
                )
            except httpx.TransportError:
                ambiguous |= method == "POST"
                self.budget.record(self.scope, True)
            else:
                status = response.status_code
                if 200 <= status < 300:
                    self.budget.record(self.scope, False)
                    try:
                        result = response.json()
                        if isinstance(result, dict):
                            return result
                    except ValueError:
                        pass
                    raise UpstreamError("invalid_tms_response", method == "POST")
                if status == 429:
                    delay = retry_after(response.headers.get("Retry-After"))
                    if delay is not None and delay > 3:
                        self.budget.block_for(self.scope, delay)
                        raise UpstreamError("upstream_rate_limit", ambiguous)
                elif status >= 500:
                    ambiguous |= method == "POST"
                    self.budget.record(self.scope, True)
                else:
                    raise UpstreamError(f"tms_http_{status}", ambiguous)
            if attempt < 2:
                self.sleep(delay if delay is not None else random.uniform(0, 0.3 * 2 ** attempt))
        raise UpstreamError("tms_retry_exhausted", ambiguous)

    def page(self, page=1, awb=None, status="open"):
        params = {"status": status, "page": page, "per_page": 50}
        if awb:
            params["awb"] = awb
        return self.request("GET", "/v1/ndr", params=params)

    def find_ndr(self, awb):
        for status in ("open", "closed"):
            for event in self.page(awb=awb, status=status).get("data", []):
                if event.get("awb") == awb:
                    return event
        raise UpstreamError("ndr_not_found")

    def shipment(self, awb):
        return self.request("GET", f"/v1/shipments/{quote(awb, safe='')}", priority=True)

    def serviceable(self, pincode):
        response = self.request("GET", f"/v1/pincodes/{pincode}", priority=True)
        if not isinstance(response.get("serviceable"), bool):
            raise UpstreamError("unknown_serviceability")
        return response["serviceable"]

    def write(self, awb, action, payload, key):
        path = TMS_PATHS.get(action, action)
        try:
            result = self.request(
                "POST", f"/v1/shipments/{quote(awb, safe='')}/{path}",
                payload=payload, key=key, priority=True,
            )
            return "applied", result
        except UpstreamError as exc:
            if not exc.ambiguous:
                if exc.code in {"rate_budget", "upstream_rate_limit", "circuit_open", "budget_unavailable"}:
                    return "deferred", {}
                return "failed", {"code": exc.code}
        return self.reconcile(awb, action, payload, key)

    def reconcile(self, awb, action, payload, key):
        try:
            after = self.shipment(awb)
        except UpstreamError:
            return "uncertain", {"code": "reconciliation_read_failed"}
        if matches(after, action, payload, key):
            return "reconciled", after
        return "uncertain", {"code": "reconciliation_unproven"}


def matches(after, action, payload, key):
    shipment = after.get("shipment", after)
    if not isinstance(shipment, dict):
        return False
    timeline = after.get("timeline", shipment.get("timeline", []))
    aliases = {
        "reattempt": {"reattempt", "reattempt_scheduled", "rescheduled"},
        "address": {"address", "address_updated"},
        "prepaid": {"payment-mode", "payment_mode", "payment_mode_changed"},
        "rto": {"rto", "rto_confirmed", "rto_marked"},
        "opt_out": {"opt-out", "opt_out", "opted_out"},
    }[action]
    for item in reversed(timeline) if isinstance(timeline, list) else ():
        if not isinstance(item, dict):
            continue
        kind = next((item.get(field) for field in ("type", "event", "action", "event_type") if item.get(field)), "")
        details = item.get("payload", item.get("data", item.get("details", item.get("detail", item))))
        if not isinstance(details, dict):
            continue
        if item.get("idempotency_key") == key or details.get("idempotency_key") == key:
            return True
        if str(kind).lower() in aliases and action in {"reattempt", "address"}:
            return all(details.get(field) == payload[field] for field in REQUIRED[action])
    if action == "address":
        address = shipment.get("address")
        return isinstance(address, dict) and all(address.get(field) == payload[field] for field in REQUIRED[action])
    if action == "reattempt":
        attempt = shipment.get("next_attempt")
        return isinstance(attempt, dict) and all(attempt.get(field) == payload[field] for field in REQUIRED[action])
    if action == "prepaid":
        return shipment.get("payment_mode") == "prepaid"
    if action == "rto":
        return str(shipment.get("status", "")).lower() in {"rto", "rto_confirmed"}
    if action == "opt_out":
        return shipment.get("opted_out") is True
    return False


class WhatsApp:
    def __init__(self, settings, client):
        self.settings = settings
        self.client = client

    def send(self, destination, message, template=None):
        config = self.settings
        if not re.fullmatch(r"v\d+\.\d+", config.whatsapp_version) or not config.whatsapp_phone_id.isdigit():
            raise UpstreamError("invalid_sender_configuration")
        if template:
            name, locale = template
            body = {"type": "template", "template": {"name": name, "language": {"code": locale}}}
        else:
            body = {"type": "text", "text": {"body": message, "preview_url": False}}
        body.update(messaging_product="whatsapp", to=destination)
        try:
            response = self.client.post(
                f"https://graph.facebook.com/{config.whatsapp_version}/{config.whatsapp_phone_id}/messages",
                headers={"Authorization": f"Bearer {config.whatsapp_token}"},
                json=body, timeout=4, follow_redirects=False,
            )
        except httpx.TransportError:
            raise UpstreamError("messaging_delivery_uncertain", True) from None
        if response.status_code >= 500:
            raise UpstreamError("messaging_delivery_uncertain", True)
        if not response.is_success:
            raise UpstreamError(f"messaging_http_{response.status_code}")
        try:
            provider_id = response.json()["messages"][0]["id"]
            if isinstance(provider_id, str) and 0 < len(provider_id) <= 255:
                return provider_id
        except (ValueError, TypeError, KeyError, IndexError):
            pass
        raise UpstreamError("messaging_delivery_uncertain", True)


def payment_link(result, approved_hosts):
    if not approved_hosts:
        return None
    for field in ("payment_link", "payment_url"):
        value = result.get(field)
        if isinstance(value, str):
            try:
                parsed = urlsplit(value)
            except ValueError:
                continue
            if parsed.scheme == "https" and parsed.hostname in approved_hosts and not parsed.username:
                return value
    return None
