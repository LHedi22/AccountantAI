"""Applies db/migrations in order, then sets up the two database logins. Run: python -m db.migrate"""
import hashlib
import os
import pathlib

import psycopg
from psycopg import sql

FOLDER = pathlib.Path(__file__).parent / "migrations"
# Each login may switch to these roles. It has no rights of its own until it does.
LOGIN_ROLES = {"api": ("app_human", "app_auth"), "worker": ("app_worker",)}


class MigrationError(Exception):
    pass


def migrate(url: str, folder: pathlib.Path = FOLDER) -> list[str]:
    """Each file runs once, in its own transaction. A file that changed after it ran is refused."""
    applied = []
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(727001)")
        c.execute("""CREATE TABLE IF NOT EXISTS schema_migration (
            name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())""")
        done = dict(c.execute("SELECT name, sha256 FROM schema_migration").fetchall())
        files = sorted(folder.glob("*.sql"))
        if missing := set(done) - {f.name for f in files}:
            raise MigrationError(f"already applied but missing from the code: {sorted(missing)}")
        for f in files:
            text = f.read_text(encoding="utf-8").replace("\r\n", "\n")
            sha = hashlib.sha256(text.encode()).hexdigest()
            if f.name in done:
                if done[f.name] != sha:
                    raise MigrationError(f"{f.name} changed after it was applied; add a new file instead")
                continue
            with c.transaction():
                c.execute(text)
                c.execute("INSERT INTO schema_migration (name, sha256) VALUES (%s, %s)", (f.name, sha))
            applied.append(f.name)
    return applied


def provision_login(url: str, kind: str, name: str, password: str) -> None:
    """Create or update a login. NOINHERIT: a request that forgets to choose its role can do nothing."""
    if not password:
        raise MigrationError(f"no password given for database login {name}")
    login = sql.Identifier(name)
    with psycopg.connect(url) as c:
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,)).fetchone():
            c.execute(sql.SQL("CREATE ROLE {}").format(login))
        c.execute(sql.SQL("ALTER ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}")
                  .format(login, sql.Literal(password)))
        for role in LOGIN_ROLES[kind]:
            c.execute(sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE").format(sql.Identifier(role), login))
        c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(c.info.dbname), login))


if __name__ == "__main__":
    admin = os.environ["ADMIN_DATABASE_URL"]
    print("Applied:", ", ".join(migrate(admin)) or "nothing new")
    provision_login(admin, "api", "accountantai_api", os.environ["API_DB_PASSWORD"])
    provision_login(admin, "worker", "accountantai_worker", os.environ["WORKER_DB_PASSWORD"])
