"""Creates the invented demo firm, its two users and three companies, with the dated tax rates. Run: python -m db.seed_demo

Safe to run again: it adds what is missing and resets both demo passwords to DEMO_PASSWORD.
DEMO_REFERENCE names the file with each company's accounts, known suppliers and past purchases.
"""
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from api.passwords import hash_password, matches
from core.money_rules import AMOUNTS, RULES

FIRM = "Cabinet Démo"
USERS = [("responsable@demo.example", "Responsable Démo", "owner"),
         ("assistant@demo.example", "Assistant Démo", "assistant")]
# Tax IDs starting with six zeros, so nobody mistakes them for real companies.
COMPANIES = [("Comptoir Démo Négoce", "0000001AAM000"),
             ("Démo Services Conseil", "0000002BAM000"),
             ("Café Démo", "0000003CAM000")]
ASSISTANT_SEES = {"0000001AAM000"}      # the second user must not see the other two


def seed(url: str, password: str, reference: Path | None = None) -> None:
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
        _rules(c, users["owner"])
        if reference:
            _known(c, firm, json.loads(reference.read_text(encoding="utf-8")))


def _rules(c: psycopg.Connection, user) -> None:
    """Demo rates, marked as approved so that the demo can run. No professional has confirmed them yet."""
    for r in RULES:
        c.execute("""INSERT INTO tax_rule (code, date_basis, params, valid, source_ref, status, proposed_by, approved_by)
            SELECT %(code)s, %(basis)s, %(params)s, daterange(%(start)s, %(end)s), %(source)s, 'active', %(user)s, %(user)s
            WHERE NOT EXISTS (SELECT 1 FROM tax_rule WHERE code=%(code)s AND lower(valid)=%(start)s)""",
            {"code": r.code, "basis": "payment_date" if r.code.startswith("wht.") else "invoice_date", "start": r.start, "end": r.end,
             "params": Jsonb({"millimes" if r.code in AMOUNTS else "bp": r.value}), "source": r.source, "user": user})


def _known(c: psycopg.Connection, firm, known: dict) -> None:
    for entry in known["companies"]:
        company = c.execute("SELECT id FROM company WHERE firm_id=%s AND tax_id=%s", (firm, entry["tax_id"])).fetchone()[0]
        for code, label in known["accounts"].items():
            c.execute("INSERT INTO account VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", (firm, company, code, label))
        for s in entry["suppliers"]:
            c.execute("INSERT INTO supplier (firm_id, company_id, tax_id, name, withholding_kind, vat_rule) VALUES (%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT DO NOTHING", (firm, company, s["tax_id"], s["name"], s["withholding_kind"], s["vat_rule"]))
            for n, past in enumerate(s["past_entries"], 1):
                c.execute("INSERT INTO past_purchase (firm_id, company_id, supplier_tax_id, ref, account_code, net) VALUES (%s,%s,%s,%s,%s,%s) "
                          "ON CONFLICT DO NOTHING", (firm, company, s["tax_id"], f"demo-{n}", past["account"], past["net"]))


if __name__ == "__main__":
    seed(os.environ["ADMIN_DATABASE_URL"], os.environ["DEMO_PASSWORD"],
         Path(os.environ["DEMO_REFERENCE"]) if os.environ.get("DEMO_REFERENCE") else None)
    print("Demo users ready:", ", ".join(u[0] for u in USERS))
