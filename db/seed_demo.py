"""Creates the invented demo firm, its two users and three companies. Run: python -m db.seed_demo

Safe to run again: it adds what is missing and resets both demo passwords to DEMO_PASSWORD.
"""
import os

import psycopg

from api.passwords import hash_password, matches

FIRM = "Cabinet Démo"
USERS = [("responsable@demo.example", "Responsable Démo", "owner"),
         ("assistant@demo.example", "Assistant Démo", "assistant")]
# Tax IDs starting with six zeros, so nobody mistakes them for real companies.
COMPANIES = [("Comptoir Démo Négoce", "0000001AAM000"),
             ("Démo Services Conseil", "0000002BAM000"),
             ("Café Démo", "0000003CAM000")]
ASSISTANT_SEES = {"0000001AAM000"}      # the second user must not see the other two


def seed(url: str, password: str) -> None:
    with psycopg.connect(url) as c:
        row = c.execute("SELECT id FROM firm WHERE name=%s", (FIRM,)).fetchone()
        firm = (row or c.execute("INSERT INTO firm (name) VALUES (%s) RETURNING id", (FIRM,)).fetchone())[0]
        users = {}
        for email, name, role in USERS:
            c.execute("INSERT INTO app_user (firm_id, email, full_name, role) VALUES (%s,%s,%s,%s) "
                      "ON CONFLICT (email) DO NOTHING", (firm, email, name, role))
            users[role] = c.execute("SELECT id FROM app_user WHERE email=%s", (email,)).fetchone()[0]
            old = c.execute("SELECT password_hash FROM user_credential WHERE user_id=%s", (users[role],)).fetchone()
            if old and matches(old[0], password):
                continue                # unchanged, so open sessions stay open
            c.execute("INSERT INTO user_credential (user_id, password_hash) VALUES (%s,%s) ON CONFLICT (user_id) "
                      "DO UPDATE SET password_hash=excluded.password_hash, changed_at=now()",
                      (users[role], hash_password(password)))
        for name, tax_id in COMPANIES:
            c.execute("INSERT INTO company (firm_id, name, tax_id) VALUES (%s,%s,%s) ON CONFLICT (firm_id, tax_id) DO NOTHING",
                      (firm, name, tax_id))
            company = c.execute("SELECT id FROM company WHERE firm_id=%s AND tax_id=%s", (firm, tax_id)).fetchone()[0]
            for role, user in users.items():
                if role == "owner" or tax_id in ASSISTANT_SEES:
                    c.execute("INSERT INTO company_access VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (firm, company, user))


if __name__ == "__main__":
    seed(os.environ["ADMIN_DATABASE_URL"], os.environ["DEMO_PASSWORD"])
    print("Demo users ready:", ", ".join(u[0] for u in USERS))
