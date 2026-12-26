import hashlib
import hmac
import json
from contextlib import nullcontext
from datetime import UTC, datetime
from threading import RLock
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import JSON, Boolean, Integer, LargeBinary, String, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator


def uid() -> str:
    return uuid4().hex


def timestamp() -> int:
    return int(datetime.now(UTC).timestamp())


class Base(DeclarativeBase):
    pass


class Encrypted(TypeDecorator):
    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            return dialect.dellivery_cipher.encrypt(json.dumps(value, ensure_ascii=False).encode())

    def process_result_value(self, value, dialect):
        if value is not None:
            return json.loads(dialect.dellivery_cipher.decrypt(value))


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("channel", "tenant", "ndr_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    channel: Mapped[str] = mapped_column(String(12), index=True)
    tenant: Mapped[str] = mapped_column(String(100))
    ndr_id: Mapped[str] = mapped_column(String(100))
    awb: Mapped[str] = mapped_column(String(100), index=True)
    brand: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(String(50))
    language: Mapped[str] = mapped_column(String(12), default="en")
    state: Mapped[str] = mapped_column(String(30), default="STARTED", index=True)
    subject: Mapped[str] = mapped_column(String(64), index=True, default="")
    private: Mapped[dict] = mapped_column(Encrypted)
    proposal: Mapped[dict | None] = mapped_column(Encrypted, nullable=True)
    draft: Mapped[dict | None] = mapped_column(Encrypted, nullable=True)
    owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_until: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    attempted_at: Mapped[int] = mapped_column(Integer)
    contacted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    responded_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_inbound_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    redirected: Mapped[bool] = mapped_column(Boolean, default=False)
    takeover: Mapped[bool] = mapped_column(Boolean, default=False)
    reattempt_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    delivery: Mapped[str | None] = mapped_column(String(20), nullable=True)
    rescued: Mapped[bool] = mapped_column(Boolean, default=False)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    at: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(50))
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    at: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Encrypted)
    provider_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="recorded")


class ChatLink(Base):
    __tablename__ = "chat_links"
    conversation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[int] = mapped_column(Integer)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    due: Mapped[int] = mapped_column(Integer, index=True)
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class WriteIntent(Base):
    __tablename__ = "write_intents"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(30))
    payload: Mapped[dict] = mapped_column(Encrypted)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[int] = mapped_column(Integer)
    due: Mapped[int] = mapped_column(Integer, index=True)
    result: Mapped[dict | None] = mapped_column(Encrypted, nullable=True)


class Control(Base):
    __tablename__ = "control"
    id: Mapped[str] = mapped_column(String(30), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class Suppression(Base):
    __tablename__ = "suppression"
    subject: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[int] = mapped_column(Integer)


def audit(session, cid, kind, at, **data):
    session.add(Event(conversation_id=cid, kind=kind, at=at, data=data))


class Store:
    def __init__(self, url: str, key: str):
        options = {}
        if url.startswith("sqlite"):
            options["connect_args"] = {"check_same_thread": False}
            if ":memory:" in url:
                options["poolclass"] = StaticPool
        engine = create_engine(url, pool_pre_ping=True, **options)
        engine.dialect.dellivery_cipher = Fernet(key.encode())
        self._key = key.encode()
        self.engine = engine
        self.session = sessionmaker(engine, expire_on_commit=False)
        self.lock = RLock() if url.startswith("sqlite") else nullcontext()

    def initialize(self):
        with self.engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(64203810)")
            Base.metadata.create_all(conn)
            for key, value in (
                ("live_messaging", {"enabled": False}),
                ("ingest", {}),
                ("pilot_cost", {"paise": None}),
                ("worker_health", {"last_success_at": None}),
                ("sandbox_poll", {"page": 1, "due": 0}),
            ):
                if conn.execute(Control.__table__.select().where(Control.id == key)).first() is None:
                    conn.execute(Control.__table__.insert().values(id=key, value=value))

    def digest(self, value: str) -> str:
        return hmac.new(self._key, value.encode(), hashlib.sha256).hexdigest()
