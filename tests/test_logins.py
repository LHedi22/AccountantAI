"""What the API's and the worker's own database logins can and cannot do."""
import psycopg
import pytest

from db.migrate import MigrationError, migrate, provision_login
from db.seed_demo import seed

PASSWORD = "a long demo password"


@pytest.fixture(scope="module")
def demo(db_url):
    seed(db_url, PASSWORD)
    with psycopg.connect(db_url) as c:
        firm, company = c.execute("SELECT firm_id, id FROM company ORDER BY tax_id").fetchone()
        # A second firm, to prove that firms cannot see each other.
        other = c.execute("INSERT INTO firm (name) VALUES ('Autre') RETURNING id").fetchone()[0]
        user = c.execute("INSERT INTO app_user (firm_id, email, role) VALUES (%s,'x@autre.example','owner') RETURNING id", (other,)).fetchone()[0]
        theirs = c.execute("INSERT INTO company (firm_id, name, tax_id) VALUES (%s,'Autre','0000009AAM000') RETURNING id", (other,)).fetchone()[0]
        c.execute("INSERT INTO company_access VALUES (%s,%s,%s)", (other, theirs, user))
    return {"firm": firm, "company": company, "other_firm": other, "other_user": user}


def refused(match="permission denied"):
    return pytest.raises(psycopg.Error, match=match)


def context(c, role, firm, company="", user=""):
    c.execute(f"SET LOCAL ROLE {role}")
    for k, v in (("firm_id", firm), ("company_id", company), ("user_id", user)):
        c.execute("SELECT set_config(%s, %s, true)", (f"app.{k}", str(v)))


@pytest.mark.parametrize("kind", ["api", "worker"])
@pytest.mark.parametrize("table", ["company", "invoice", "app_user", "user_credential", "journal_entry"])
def test_a_login_without_a_role_can_do_nothing(logins, kind, table):
    with refused(), psycopg.connect(logins[kind]) as c:
        c.execute(f"SELECT 1 FROM {table}")


@pytest.mark.parametrize("role", ["app_human", "app_auth"])
def test_worker_cannot_become_a_person(logins, role):
    with refused("permission denied to set role"), psycopg.connect(logins["worker"]) as c:
        c.execute(f"SET ROLE {role}")


@pytest.mark.parametrize("role", ["app_human", "app_worker"])
@pytest.mark.parametrize("table", ["user_credential", "user_session", "login_attempt"])
def test_only_sign_in_reads_passwords_and_sessions(logins, role, table):
    with refused(), psycopg.connect(logins["api" if role == "app_human" else "worker"]) as c:
        c.execute(f"SET ROLE {role}")
        c.execute(f"SELECT 1 FROM {table}")


@pytest.mark.parametrize("table", ["company", "invoice", "journal_entry", "sign_off", "audit_event"])
def test_sign_in_role_cannot_read_client_data(logins, table):
    with refused(), psycopg.connect(logins["api"]) as c:
        c.execute("SET ROLE app_auth")
        c.execute(f"SELECT 1 FROM {table}")


def test_worker_reads_only_the_company_it_was_given(logins, demo):
    with psycopg.connect(logins["worker"]) as c:
        context(c, "app_worker", demo["firm"], demo["company"])
        assert [r[0] for r in c.execute("SELECT id FROM company").fetchall()] == [demo["company"]]


def test_firms_cannot_see_each_others_people(logins, demo):
    with psycopg.connect(logins["api"]) as c:
        context(c, "app_human", demo["other_firm"], user=demo["other_user"])
        assert c.execute("SELECT count(*) FROM app_user").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM company_access").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM company").fetchone()[0] == 1


def test_an_unknown_role_is_never_treated_as_a_person(db_url):
    with psycopg.connect(db_url) as c:
        assert c.execute("SELECT current_actor()").fetchone()[0] == "worker"
        c.execute("SET ROLE app_human")
        assert c.execute("SELECT current_actor()").fetchone()[0] == "human"


@pytest.mark.parametrize("kind,role", [("api", "app_human"), ("worker", "app_worker")])
def test_real_tables_cannot_be_shadowed(logins, kind, role):
    with refused(), psycopg.connect(logins[kind]) as c:
        c.execute(f"SET ROLE {role}")
        c.execute("CREATE TEMP TABLE journal_entry (id uuid)")


def test_owner_functions_look_in_temporary_tables_last(db_url):
    with psycopg.connect(db_url) as c:
        rows = c.execute("SELECT proname, proconfig FROM pg_proc WHERE prosecdef AND pronamespace='public'::regnamespace").fetchall()
    assert len(rows) >= 10
    assert [n for n, conf in rows if conf != ["search_path=public, pg_temp"]] == []


def test_every_client_table_filters_its_rows(db_url):
    with psycopg.connect(db_url) as c:
        open_tables = c.execute("""
            SELECT DISTINCT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
            WHERE c.relnamespace='public'::regnamespace AND c.relkind='r' AND NOT c.relrowsecurity
              AND a.attname IN ('firm_id','company_id')""").fetchall()
    assert open_tables == []


def test_migrations_run_once_and_refuse_edits(db_url, tmp_path):
    assert migrate(db_url) == []
    from db.migrate import FOLDER
    for f in FOLDER.glob("*.sql"):
        (tmp_path / f.name).write_text(f.read_text() + ("-- edited" if f.name.startswith("0001") else ""))
    with pytest.raises(MigrationError, match="changed after it was applied"):
        migrate(db_url, tmp_path)


def test_a_login_needs_a_password(db_url):
    with pytest.raises(MigrationError):
        provision_login(db_url, "api", "never_created", "")


def test_seed_can_run_again(db_url, demo):
    seed(db_url, PASSWORD)
    with psycopg.connect(db_url) as c:
        assert c.execute("SELECT count(*) FROM company WHERE firm_id=%s", (demo["firm"],)).fetchone()[0] == 3
