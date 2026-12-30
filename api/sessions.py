"""Sign-in with email and password, and the sessions it opens."""
import hashlib
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy import Connection, Engine, text

from api.database import as_auth, as_person
from api.passwords import DECOY, matches

MAX_FAILURES, WINDOW_MINUTES = 5, 15
SESSION_HOURS, IDLE_MINUTES = 12, 60
log = logging.getLogger("accountantai")


class WrongCredentials(Exception):
    pass


class TooManyAttempts(Exception):
    pass


@dataclass(frozen=True)
class Person:
    id: UUID
    firm_id: UUID
    email: str
    full_name: str
    role: str


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _attempt(c: Connection, email: str, password: str) -> UUID | None:
    """The person with this email and password, or None. Every attempt is recorded, and only five in a row may fail."""
    key = _sha256(email)
    # One attempt at a time per email, so parallel guesses cannot pass the limit.
    c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 3))"), {"k": key})
    failures = c.scalar(text("""
        SELECT count(*) FROM login_attempt WHERE email_sha256 = :k AND NOT succeeded
          AND at > now() - make_interval(mins => :w)
          AND at > coalesce((SELECT max(at) FROM login_attempt WHERE email_sha256 = :k AND succeeded), '-infinity')
        """), {"k": key, "w": WINDOW_MINUTES})
    if failures >= MAX_FAILURES:
        raise TooManyAttempts
    user = c.execute(text("""
        SELECT u.id, u.disabled_at, p.password_hash FROM app_user u JOIN user_credential p ON p.user_id = u.id
        WHERE u.email = :e"""), {"e": email}).one_or_none()
    ok = matches(user.password_hash if user else DECOY, password) and user is not None and user.disabled_at is None
    c.execute(text("INSERT INTO login_attempt (email_sha256, user_id, succeeded) VALUES (:k, :u, :ok)"),
              {"k": key, "u": user.id if user else None, "ok": ok})
    return user.id if ok else None


def sign_in(engine: Engine, email: str, password: str) -> str:
    """Returns a new session token. The same error covers a wrong email, a wrong password and a disabled account."""
    token = None
    with as_auth(engine) as c:
        if user := _attempt(c, email.strip().lower(), password):
            token = secrets.token_urlsafe(32)
            c.execute(text("INSERT INTO user_session (token_sha256, user_id, expires_at) "
                           "VALUES (:t, :u, now() + make_interval(hours => :h))"),
                      {"t": _sha256(token), "u": user, "h": SESSION_HOURS})
    if token is None:               # raised after the commit, so the failure is counted
        raise WrongCredentials
    return token


def confirm(engine: Engine, person: Person, password: str) -> None:
    """The password again, before a signature. Wrong ones count with those of the sign-in page."""
    with as_auth(engine) as c:
        found = _attempt(c, person.email, password)
    if found != person.id:
        raise WrongCredentials


def find_person(engine: Engine, token: str) -> Person | None:
    """The person behind a live session, or None. Each use restarts the idle timer."""
    with as_auth(engine) as c:
        row = c.execute(text("""
            UPDATE user_session s SET last_seen_at = now() FROM app_user u
            WHERE s.token_sha256 = :t AND u.id = s.user_id AND s.revoked_at IS NULL AND u.disabled_at IS NULL
              AND s.expires_at > now() AND s.last_seen_at > now() - make_interval(mins => :idle)
            RETURNING u.id, u.firm_id, u.email, u.full_name, u.role"""),
            {"t": _sha256(token), "idle": IDLE_MINUTES}).one_or_none()
    return Person(**row._mapping) if row else None


def sign_out(engine: Engine, token: str) -> None:
    with as_auth(engine) as c:
        c.execute(text("UPDATE user_session SET revoked_at = now() WHERE token_sha256 = :t AND revoked_at IS NULL"),
                  {"t": _sha256(token)})


def company_guard(engine: Engine, signed_in: Callable[..., Person]) -> Callable[..., Person]:
    """The signed-in person, only if they may open the company named in the address."""
    def allowed(company: UUID, person: Annotated[Person, Depends(signed_in)]) -> Person:
        with as_person(engine, person.firm_id, person.id, company) as c:
            if c.scalar(text("SELECT count(*) FROM company WHERE id = :c"), {"c": company}) != 1:
                log.warning("user %s refused for company %s", person.id, company)
                raise HTTPException(403, "company_not_allowed")
        return person
    return allowed
