"""ASGI entry point for the hosted judge API."""

from dataclasses import replace
from os import getenv

from sqlalchemy.engine import make_url

from .api import create_app
from .config import Settings


def create_evaluator_app():
    settings = Settings()
    url = make_url(getenv("DATABASE_URL_UNPOOLED") or settings.database_url)
    if url.get_backend_name() not in {"postgresql", "postgres"}:
        raise ValueError("The hosted evaluator requires a dedicated PostgreSQL database")
    database_url = url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
    return create_app(replace(
        settings, database_url=database_url, eval_mode=True,
        sandbox_enabled=False, live_configured=False, poll_sandbox=False,
    ), evaluator_only=True)


app = create_evaluator_app()
