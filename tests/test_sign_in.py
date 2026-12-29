"""Sign-in through the real API, using the API's own database login."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from api.main import COOKIE, create_app
from api.passwords import hash_password
from api.settings import Settings
from db.seed_demo import seed

PASSWORD, OWNER, ASSISTANT = "a long demo password", "responsable@demo.example", "assistant@demo.example"
WEB = "http://localhost:3000"


@pytest.fixture(scope="module")
def app(db_url, logins):
    seed(db_url, PASSWORD)
    app = create_app(Settings(logins["api"].replace("postgresql://", "postgresql+psycopg://"), (WEB,), secure_cookie=True))
    yield app
    app.state.engine.dispose()


@pytest.fixture
def sql(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        yield c


@pytest.fixture
def client(app, sql):
    sql.execute("TRUNCATE login_attempt")
    return TestClient(app, base_url="https://testserver")


def sign_in(client, email=OWNER, password=PASSWORD, **k):
    return client.post("/v1/session", json={"email": email, "password": password}, **k)


def test_sign_in_and_out(client):
    assert client.get("/v1/session").status_code == 401
    r = sign_in(client, "  Responsable@Demo.example ")
    assert r.status_code == 204
    cookie = r.headers["set-cookie"]
    assert all(x in cookie for x in ("HttpOnly", "Secure", "SameSite=strict"))
    assert client.get("/v1/session").json() == {"full_name": "Responsable Démo", "email": OWNER, "role": "owner"}
    token = client.cookies[COOKIE]
    assert client.delete("/v1/session").status_code == 204
    # A copy of the cookie made before signing out no longer works.
    assert client.get("/v1/session", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_wrong_email_and_wrong_password_look_the_same(client):
    a, b = sign_in(client, password="wrong"), sign_in(client, "nobody@demo.example")
    assert a.status_code == b.status_code == 401 and a.json() == b.json() == {"error": "wrong_credentials"}
    assert COOKIE not in client.cookies


def test_five_failures_block_even_the_right_password(client, sql):
    for _ in range(5):
        assert sign_in(client, password="wrong").status_code == 401
    r = sign_in(client)
    assert r.status_code == 429 and r.headers["retry-after"] == "900"
    assert sign_in(client, ASSISTANT).status_code == 204        # other people are not affected
    sql.execute("ALTER TABLE login_attempt DISABLE TRIGGER ro")
    sql.execute("UPDATE login_attempt SET at = at - interval '16 minutes'")
    sql.execute("ALTER TABLE login_attempt ENABLE TRIGGER ro")
    assert sign_in(client).status_code == 204


def test_parallel_guesses_cannot_pass_the_limit(app, client):
    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(lambda _: sign_in(TestClient(app), password="wrong").status_code, range(10)))
    assert sorted(codes) == [401] * 5 + [429] * 5


@pytest.mark.parametrize("change", ["expires_at = now()", "last_seen_at = now() - interval '61 minutes'", "revoked_at = now()"])
def test_old_sessions_stop_working(client, sql, change):
    sign_in(client)
    assert client.get("/v1/session").status_code == 200
    sql.execute(f"UPDATE user_session SET {change}")
    assert client.get("/v1/session").status_code == 401


def test_disabling_a_person_ends_their_access(client, sql):
    sign_in(client, ASSISTANT)
    sql.execute("UPDATE app_user SET disabled_at = now() WHERE email = %s", (ASSISTANT,))
    try:
        assert client.get("/v1/companies").status_code == 401
        assert sign_in(client, ASSISTANT).status_code == 401
    finally:
        sql.execute("UPDATE app_user SET disabled_at = NULL WHERE email = %s", (ASSISTANT,))


def test_a_new_password_ends_open_sessions(client, sql):
    sign_in(client, ASSISTANT)
    sql.execute("UPDATE user_credential SET password_hash = %s WHERE user_id = (SELECT id FROM app_user WHERE email = %s)",
                (hash_password(PASSWORD), ASSISTANT))
    assert client.get("/v1/session").status_code == 401


def test_nothing_secret_is_stored(client, sql):
    sign_in(client)
    token = client.cookies[COOKIE]
    stored = str(sql.execute("SELECT s::text FROM user_session s UNION ALL SELECT p::text FROM user_credential p "
                             "UNION ALL SELECT l::text FROM login_attempt l").fetchall())
    assert token not in stored and PASSWORD not in stored and OWNER not in stored


def test_each_person_sees_only_their_companies(client):
    sign_in(client)
    mine = {c["name"]: c["id"] for c in client.get("/v1/companies").json()}
    assert set(mine) == {"Comptoir Démo Négoce", "Démo Services Conseil", "Café Démo"}
    sign_in(client, ASSISTANT)
    assert [c["name"] for c in client.get("/v1/companies").json()] == ["Comptoir Démo Négoce"]
    assert client.get(f"/v1/companies/{mine['Comptoir Démo Négoce']}").status_code == 200
    hidden, unknown = client.get(f"/v1/companies/{mine['Café Démo']}"), client.get(f"/v1/companies/{uuid4()}")
    assert hidden.status_code == unknown.status_code == 403 and hidden.json() == unknown.json()


def test_companies_need_a_session(client):
    assert client.get("/v1/companies").status_code == 401
    assert client.get("/v1/companies", headers={"Cookie": f"{COOKIE}=invented"}).status_code == 401


def test_another_website_cannot_send_requests(client):
    assert sign_in(client, headers={"Origin": "https://evil.example"}).status_code == 403
    assert sign_in(client, headers={"Origin": WEB}).status_code == 204


def test_a_rejected_request_never_repeats_the_password(client):
    r = client.post("/v1/session", json={"email": "x", "password": "my-secret-password"})
    assert r.status_code == 422 and "my-secret-password" not in r.text


@pytest.mark.parametrize("password", ["short", "x" * 201])
def test_password_length(password):
    with pytest.raises(ValueError):
        hash_password(password)
