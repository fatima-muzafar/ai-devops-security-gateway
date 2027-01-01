"""
Phase 16 evaluation database (decisions.md #160, #170). Run from backend/:

    python -m ml.evaluation.phase16_db setup    (create, migrate, seed)
    python -m ml.evaluation.phase16_db reset    (clear history between trials)

No `app` import at module level: DATABASE_URL must point at the evaluation database
BEFORE app.database.base builds its engine. The app never imports this module (#163).
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
EVAL_SUFFIX = "_eval"
EVAL_DB_NAME = "devops_gateway_eval"


class NotEvalDatabaseError(RuntimeError):
    """The target is not an evaluation database. Nothing was changed."""


def require_eval_name(name: str | None) -> None:
    if not name or not name.endswith(EVAL_SUFFIX):
        raise NotEvalDatabaseError(
            f"Refusing database {name!r}: the name must end in {EVAL_SUFFIX!r}."
        )


def eval_url_from(base_url: str) -> str:
    """Same server and login as `base_url`, but the evaluation database."""
    return make_url(base_url).set(database=EVAL_DB_NAME).render_as_string(hide_password=False)


def activate_eval_database() -> str:
    """Point DATABASE_URL (this process only) at the evaluation database."""
    base = os.environ.get("DATABASE_URL") or dotenv_values(BACKEND_DIR / ".env").get("DATABASE_URL")
    if not base:
        raise RuntimeError("DATABASE_URL not set. Check backend/.env.")
    url = eval_url_from(base)
    loaded = sys.modules.get("app.database.base")
    if loaded is not None:  # too late to redirect an engine that already exists
        require_eval_name(loaded.engine.url.database)
    os.environ["DATABASE_URL"] = url
    return url


def create_database_if_missing(url: str) -> bool:
    target = make_url(url)
    require_eval_name(target.database)
    server = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with server.connect() as conn:
            found = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": target.database}
            ).first()
            if found:
                return False
            quoted = server.dialect.identifier_preparer.quote(target.database)
            conn.execute(text(f"CREATE DATABASE {quoted}"))
            return True
    finally:
        server.dispose()


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")


def seed(db) -> None:
    """Tools first, then users, services, agent and policies (#50). Idempotent."""
    require_eval_name(db.get_bind().url.database)
    from app.database.seed import (
        SEED_PASSWORD_ENV, seed_agents, seed_policies, seed_services, seed_users,
    )
    from app.mcp.registry import seed_tools

    seed_tools(db)
    db.commit()
    users = seed_users(db, os.getenv(SEED_PASSWORD_ENV) or None)
    db.commit()
    seed_services(db, users)
    seed_agents(db)
    db.commit()
    seed_policies(db)
    db.commit()


def reset_trial(db) -> None:
    """Delete all history and restore services, tools, agents and policies to the seed."""
    require_eval_name(db.get_bind().url.database)  # checked on the session actually used
    from app.database.models import (
        Agent, ApprovalRequest, BehaviorEvent, Incident, RiskAssessment, SecurityRequest,
        Service, ServiceStateHistory, Tool, User,
    )
    from app.database.seed import SEED_SERVICES, seed_policies

    # Children of security_requests first.
    for model in (ApprovalRequest, BehaviorEvent, RiskAssessment, Incident, SecurityRequest,
                  ServiceStateHistory):
        db.query(model).delete(synchronize_session=False)
    users = {u.username: u for u in db.query(User).all()}
    for service_name, environment, owner in SEED_SERVICES:
        row = db.query(Service).filter_by(service_name=service_name, environment=environment).one()
        row.current_version = 1
        row.known_good_version = 1
        row.status = "healthy"
        row.owner_id = users[owner].id
    db.query(Tool).update({Tool.enabled: True})
    db.query(Agent).update({Agent.status: "active"})
    seed_policies(db)
    db.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 16 evaluation database")
    parser.add_argument("command", choices=("setup", "reset"))
    args = parser.parse_args(argv)

    url = activate_eval_database()
    if args.command == "setup":
        created = create_database_if_missing(url)
        print(f"Database {EVAL_DB_NAME}: {'created' if created else 'already exists'}")
        migrate()

    from app.database.base import SessionLocal
    from app.database.models import Policy, SecurityRequest, Service, Tool, User

    db = SessionLocal()
    try:
        if args.command == "setup":
            seed(db)
        else:
            reset_trial(db)
        counts = ", ".join(
            f"{label}={db.query(model).count()}"
            for label, model in (
                ("users", User), ("services", Service), ("tools", Tool),
                ("policies", Policy), ("security_requests", SecurityRequest),
            )
        )
        print(f"{args.command} done on {db.get_bind().url.database}: {counts}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
