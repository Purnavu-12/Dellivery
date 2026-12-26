import os
import json
import re
from dataclasses import dataclass, field


def enabled(name: str) -> bool:
    return os.getenv(name, "").lower() == "true"


def values(name: str) -> frozenset[str]:
    return frozenset(part.strip().lower() for part in os.getenv(name, "").split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///dellivery.db")
    redis_url: str = os.getenv("REDIS_URL", "")
    encryption_key: str = os.getenv("FIELD_ENCRYPTION_KEY", "")
    ops_token: str = os.getenv("OPS_TOKEN", "")
    ops_actor: str = os.getenv("OPS_ACTOR", "pilot-ops")
    ops_accounts: dict = field(default_factory=lambda: json.loads(os.getenv("OPS_ACCOUNTS") or "{}"))
    pilot_cohort: str = os.getenv("PILOT_COHORT", "pilot")
    pilot_brand: str = os.getenv("PILOT_BRAND", "").strip()
    eval_mode: bool = enabled("EVAL_MODE")
    eval_token: str = os.getenv("EVAL_TOKEN", "")
    sandbox_enabled: bool = enabled("SANDBOX_ENABLED")
    live_configured: bool = enabled("LIVE_CONFIGURED")
    sandbox_url: str = os.getenv("TMS_SANDBOX_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
    sandbox_key: str = os.getenv("TMS_SANDBOX_KEY", "")
    live_url: str = os.getenv("TMS_LIVE_URL", "")
    live_key: str = os.getenv("TMS_LIVE_KEY", "")
    tms_webhook_secret: str = os.getenv("TMS_WEBHOOK_SECRET", "")
    poll_sandbox: bool = enabled("POLL_SANDBOX")
    whatsapp_version: str = os.getenv("WHATSAPP_API_VERSION", "")
    whatsapp_phone_id: str = os.getenv("WHATSAPP_PHONE_ID", "")
    whatsapp_token: str = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    whatsapp_app_secret: str = os.getenv("WHATSAPP_APP_SECRET", "")
    whatsapp_verify_token: str = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
    initial_template: str = os.getenv("WHATSAPP_INITIAL_TEMPLATE", "")
    reminder_template: str = os.getenv("WHATSAPP_REMINDER_TEMPLATE", "")
    template_locale: str = os.getenv("WHATSAPP_TEMPLATE_LOCALE", "en")
    template_variants: dict = field(default_factory=lambda: json.loads(os.getenv("WHATSAPP_TEMPLATE_VARIANTS") or "{}"))
    model_url: str = os.getenv("MODEL_URL", "")
    model_name: str = os.getenv("MODEL_NAME", "")
    model_key: str = os.getenv("MODEL_KEY", "")
    prepaid_brands: frozenset[str] = values("PREPAID_BRANDS")
    payment_hosts: frozenset[str] = values("PAYMENT_LINK_HOSTS")
    reminder_minutes: int = int(os.getenv("REMINDER_MINUTES", "45"))
    handover_minutes: int = int(os.getenv("HANDOVER_MINUTES", "120"))

    def validate(self) -> None:
        if not self.encryption_key:
            raise ValueError("FIELD_ENCRYPTION_KEY is required")
        if not 0 < self.reminder_minutes < self.handover_minutes:
            raise ValueError("Reminder must precede handover")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,17}", self.pilot_cohort):
            raise ValueError("PILOT_COHORT must use 1–18 lowercase letters, numbers, underscores or hyphens")
        if not isinstance(self.ops_accounts, dict) or any(
            not isinstance(name, str) or not name.strip() or len(name) > 100 or not isinstance(account, dict)
            or account.get("role") not in ("operator", "lead")
            or not isinstance(account.get("token"), str) or len(account["token"]) < 24
            or not account["token"].isascii() or not account["token"].isprintable() or " " in account["token"]
            for name, account in self.ops_accounts.items()
        ):
            raise ValueError("OPS_ACCOUNTS requires named operators or leads with distinct strong tokens")
        if self.ops_accounts:
            tokens = {account["token"] for account in self.ops_accounts.values()}
            if len(tokens) != len(self.ops_accounts) or not any(account["role"] == "lead" for account in self.ops_accounts.values()):
                raise ValueError("OPS_ACCOUNTS requires unique tokens and at least one lead")
        if self.live_configured:
            required = (
                self.redis_url, self.ops_accounts or self.ops_token, self.live_key, self.whatsapp_version,
                self.whatsapp_phone_id, self.whatsapp_token, self.whatsapp_app_secret,
                self.whatsapp_verify_token, self.initial_template, self.reminder_template,
            )
            if not all(required) or not self.live_url.startswith("https://"):
                raise ValueError("Live operation requires explicit HTTPS TMS and WhatsApp configuration")
            if not self.database_url.startswith("postgresql"):
                raise ValueError("Live dispatch requires PostgreSQL")
            if self.live_url.rstrip("/") == self.sandbox_url.rstrip("/") or self.live_key == self.sandbox_key:
                raise ValueError("Use separate live and sandbox TMS settings")
            for language in ("hinglish", "hi", "ta"):
                variant = self.template_variants.get(language, {})
                if not all(isinstance(variant.get(key), str) and variant[key] for key in ("initial", "reminder", "locale")):
                    raise ValueError(f"WhatsApp templates are required for {language}")

    def template(self, purpose, language):
        variant = self.template_variants.get(language, {})
        default_name = self.initial_template if purpose == "initial" else self.reminder_template
        return variant.get(purpose, default_name), variant.get("locale", self.template_locale)
