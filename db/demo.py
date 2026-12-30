"""Saves the demo once it is prepared, and puts it back in seconds, without reading the invoices again.

    python -m db.demo save      keeps every company's invoices, entries and signatures as they are now
    python -m db.demo reset     erases what was done since, and brings back what was saved

For the invented demo firm only. People, passwords and open sessions are left alone, so nobody has to sign in again.
"""
import os
import sys
import time

import psycopg
from psycopg import sql

from db.seed_demo import FIRM

# Not touched. Every other table is saved and put back, so a new table is included without a change here.
KEPT = {"schema_migration", "firm", "app_user", "user_credential", "user_session", "login_attempt",
        "company", "company_access", "account", "tax_rule", "invoice_transition"}
VERSION = "SELECT string_agg(name, ' ' ORDER BY name) FROM public.schema_migration"


class NotPossible(Exception):
    """Nothing was changed."""


def save(c: psycopg.Connection, tables: list[str]) -> None:
    c.execute("DROP SCHEMA IF EXISTS demo_saved CASCADE")
    c.execute("CREATE SCHEMA demo_saved")               # no role of the application may look into it
    c.execute(f"CREATE TABLE demo_saved.about AS SELECT ({VERSION}) AS version")
    for t in map(sql.Identifier, tables):
        c.execute(sql.SQL("CREATE TABLE demo_saved.{0} AS TABLE public.{0}").format(t))


def reset(c: psycopg.Connection, tables: list[str]) -> None:
    if not c.execute("SELECT to_regclass('demo_saved.about')").fetchone()[0]:
        raise NotPossible("Nothing was saved yet. Prepare the demo, then save it.")
    if c.execute(f"SELECT version = ({VERSION}) FROM demo_saved.about").fetchone()[0] is not True:
        raise NotPossible("The application was updated since the demo was saved. Prepare and save it again.")
    # The rows come back exactly as they were, so the rules that watch each change must not see them as new.
    c.execute("SET LOCAL session_replication_role = replica")
    c.execute(sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(sql.Identifier("public", t) for t in tables)))
    for t in map(sql.Identifier, tables):
        c.execute(sql.SQL("INSERT INTO public.{0} OVERRIDING SYSTEM VALUE TABLE demo_saved.{0}").format(t))


def run(url: str, action, wait: float = 300) -> int:
    """Does it all or nothing, once no invoice is being read: a reader that ended later would write into the wrong demo.
    Returns the number of invoices."""
    end = time.monotonic() + wait
    while True:
        try:
            with psycopg.connect(url) as c:
                if [n for n, in c.execute("SELECT name FROM firm")] != [FIRM]:
                    raise NotPossible(f"This database must hold only the demo firm, {FIRM}.")
                tables = [t for t, in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1") if t not in KEPT]
                c.execute(sql.SQL("LOCK TABLE {}").format(sql.SQL(", ").join(sql.Identifier("public", t) for t in tables)))
                busy = c.execute("SELECT count(DISTINCT invoice_id) FROM workflow_job WHERE state IN ('waiting','running')").fetchone()[0]
                if not busy:
                    action(c, tables)
                    return c.execute("SELECT count(*) FROM invoice").fetchone()[0]
        except psycopg.errors.DeadlockDetected:
            busy = "Some"
        if time.monotonic() > end:
            raise NotPossible(f"{busy} invoice(s) are still being read. Try again when they are finished.")
        time.sleep(1)


if __name__ == "__main__":
    actions = {"save": save, "reset": reset}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit(__doc__)
    try:
        count = run(os.environ["ADMIN_DATABASE_URL"], actions[sys.argv[1]])
    except NotPossible as e:
        raise SystemExit(f"Nothing was changed. {e}")
    print(f"Demo {'saved' if sys.argv[1] == 'save' else 'back to what was saved'}: {count} invoices.")
