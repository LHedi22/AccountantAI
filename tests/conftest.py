"""Every test module gets its own new database, which is deleted afterwards. No existing data is touched."""
import os
import secrets

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from db.migrate import migrate, provision_login
from office import Office


def url_for(parts: dict, **changes) -> str:
    p = parts | changes
    return f"postgresql://{p['user']}:{p['password']}@{p['host']}:{p['port']}/{p['dbname']}"


@pytest.fixture(scope="module")
def db_url():
    admin = os.environ["TEST_ADMIN_URL"]     # a superuser on any PostgreSQL 18 server
    name = "test_" + secrets.token_hex(6)
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = url_for(conninfo_to_dict(admin), dbname=name)
    try:
        migrate(url)
        yield url
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="module")
def logins(db_url):
    """Connections as the API and the worker really make them, with throwaway login names."""
    out = {}
    for kind in ("api", "worker"):
        name, password = f"test_{kind}_{secrets.token_hex(6)}", secrets.token_hex(12)
        provision_login(db_url, kind, name, password)
        out[kind] = url_for(conninfo_to_dict(db_url), user=name, password=password)
    yield out
    with psycopg.connect(db_url) as c:
        for url in out.values():
            name = sql.Identifier(conninfo_to_dict(url)["user"])
            c.execute(sql.SQL("DROP OWNED BY {}").format(name))
            c.execute(sql.SQL("DROP ROLE {}").format(name))


@pytest.fixture(scope="module")
def shared(db_url, logins, tmp_path_factory):
    o = Office(db_url, logins, tmp_path_factory.mktemp("files"))
    yield o
    o.app.state.engine.dispose()


@pytest.fixture
def office(shared):
    shared.clean()
    return shared
