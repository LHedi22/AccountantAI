"""The only way the API reaches the database: one transaction, one role, one context."""
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, create_engine, text


def make_engine(url: str) -> Engine:
    # hide_parameters keeps emails and token fingerprints out of error logs.
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


@contextmanager
def as_auth(engine: Engine) -> Iterator[Connection]:
    """Sign-in and sessions only. This role cannot read any company, invoice or entry."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL ROLE app_auth"))
        yield c


@contextmanager
def as_person(engine: Engine, firm: UUID, user: UUID, company: UUID | None = None) -> Iterator[Connection]:
    """A signed-in person's request. The database filters every row on these three values."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL ROLE app_human"))
        c.execute(text("SELECT set_config('app.firm_id', :f, true), set_config('app.user_id', :u, true), "
                       "set_config('app.company_id', :c, true)"),
                  {"f": str(firm), "u": str(user), "c": str(company or "")})
        yield c


def each_company(c: Connection) -> Iterator[Row]:
    """Takes a person's request through their companies, one at a time. The database never shows two at once."""
    for company in c.execute(text("SELECT id, name, tax_id FROM company ORDER BY name")).all():
        c.execute(text("SELECT set_config('app.company_id', :c, true)"), {"c": str(company.id)})
        yield company
