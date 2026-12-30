"""The rules enforced by the database itself. Runs on a fresh database built by db/migrations."""
import uuid, hashlib, datetime as dt
import psycopg, pytest
from psycopg.types.json import Json
URL = ""; P = dt.date(2026, 11, 1)

@pytest.fixture(scope="module")
def ids(db_url):
    global URL
    URL = db_url
    with psycopg.connect(URL, autocommit=True) as c:
        i = {}
        i["firm"] = c.execute("INSERT INTO firm(name) VALUES('Demo') RETURNING id").fetchone()[0]
        for n, role in (("owner", "owner"), ("junior", "assistant")):
            i[n] = c.execute("INSERT INTO app_user(firm_id,email,role) VALUES(%s,%s,%s) RETURNING id", (i["firm"], n, role)).fetchone()[0]
        for n, t in (("A", "1234567AAM000"), ("B", "2234567AAM000")):
            i[n] = c.execute("INSERT INTO company(firm_id,name,tax_id) VALUES(%s,%s,%s) RETURNING id", (i["firm"], n, t)).fetchone()[0]
            for a in ("607", "4366", "6654", "401"):
                c.execute("INSERT INTO account VALUES(%s,%s,%s,%s)", (i["firm"], i[n], a, a))
            c.execute("INSERT INTO company_access VALUES(%s,%s,%s)", (i["firm"], i[n], i["owner"]))
        c.execute("INSERT INTO company_access VALUES(%s,%s,%s)", (i["firm"], i["A"], i["junior"]))
        return i

class As:
    def __init__(s, ids, role, company="A", user="owner"): s.i, s.r, s.co, s.u = ids, role, company, user
    def __enter__(s):
        s.c = psycopg.connect(URL); s.c.execute(f"SET LOCAL ROLE {s.r}")
        for k, v in (("firm_id", s.i["firm"]), ("company_id", s.i[s.co]), ("user_id", s.i[s.u] if s.r == "app_human" else ""), ("worker_name", "reader-a")):
            s.c.execute("SELECT set_config(%s,%s,true)", ("app." + k, str(v)))
        return s.c
    def __exit__(s, t, *a):
        try: s.c.rollback() if t else s.c.commit()
        finally: s.c.close()

def fails(match): return pytest.raises(psycopg.Error, match=match)

def new_invoice(ids, number, state="ready", co="A", when=dt.date(2026, 11, 3)):
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    with As(ids, "app_worker", co) as c:
        d = c.execute("INSERT INTO document(firm_id,company_id,sha256,storage_key,media_type,page_count) VALUES(%s,%s,%s,'k','image/png',1) RETURNING id", (ids["firm"], ids[co], sha)).fetchone()[0]
        v = c.execute("INSERT INTO invoice(firm_id,company_id,document_id) VALUES(%s,%s,%s) RETURNING id", (ids["firm"], ids[co], d)).fetchone()[0]
        c.execute("UPDATE invoice SET state='reading' WHERE id=%s", (v,))
        c.execute("UPDATE invoice SET state=%s, held_reasons=%s, supplier_tax_id='7654321BAM000', invoice_number=%s, invoice_date=%s, net=2000000, vat=380000, stamp=1000, total=2381000 WHERE id=%s",
                  (state, ["vat_mismatch"] if state == "held" else [], number, when, v))
    return v

GOOD = [("607", 2000000, 0), ("4366", 380000, 0), ("6654", 1000, 0), ("401", 0, 2381000)]
def post(c, ids, v=None, lines=GOOD, co="A", by="owner", period=P, **k):
    e = uuid.uuid4()
    c.execute("INSERT INTO journal_entry(id,firm_id,company_id,period,entry_date,journal,label,invoice_id,approved_by,reverses,corrects) VALUES(%s,%s,%s,%s,%s,'ACH','x',%s,%s,%s,%s)",
              (e, ids["firm"], ids[co], period, period, v, ids[by], k.get("reverses"), k.get("corrects")))
    for a, d, r in lines: c.execute("INSERT INTO journal_line(firm_id,company_id,entry_id,account_code,debit,credit) VALUES(%s,%s,%s,%s,%s,%s)", (ids["firm"], ids[co], e, a, d, r))
    return e
def approve(ids, v, **k):
    with As(ids, "app_human") as c:
        c.execute("UPDATE invoice SET state='approved' WHERE id=%s", (v,)); return post(c, ids, v, **k)
def sign(c, ids, by="owner", snap=None, period=P, checked=True):
    snap = snap or c.execute("SELECT period_snapshot(%s,%s)", (ids["A"], period)).fetchone()[0]
    if checked:
        c.execute("INSERT INTO sample_check(firm_id,company_id,period,snapshot_sha256,invoice_id,checked_by) SELECT %s,%s,%s,%s,x,%s FROM period_sample(%s,%s) x ON CONFLICT DO NOTHING",
                  (ids["firm"], ids["A"], period, snap, ids[by], ids["A"], period))
    c.execute("INSERT INTO sign_off(firm_id,company_id,period,snapshot_sha256,signed_by) VALUES(%s,%s,%s,%s,%s)", (ids["firm"], ids["A"], period, snap, ids[by]))

def test_worker_cannot_approve(ids):
    v = new_invoice(ids, "W1")
    with fails("not allowed for worker|cannot touch"), As(ids, "app_worker") as c: c.execute("UPDATE invoice SET state='approved' WHERE id=%s", (v,))
    with fails("permission denied"), As(ids, "app_worker") as c: post(c, ids)
    with fails("permission denied"), As(ids, "app_worker") as c: sign(c, ids, snap="x")
    approve(ids, v)
def test_worker_cannot_release_held(ids):
    v = new_invoice(ids, "W2", "held")
    with fails("cannot touch|not allowed"), As(ids, "app_worker") as c: c.execute("UPDATE invoice SET state='ready' WHERE id=%s", (v,))
    with fails("not allowed for human"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='approved' WHERE id=%s", (v,))
    with As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='rejected' WHERE id=%s", (v,))
def test_unbalanced_refused(ids):
    with fails("not balanced"), As(ids, "app_human") as c: post(c, ids, lines=[("607", 100, 0), ("401", 0, 99)])
    with fails("not balanced"), As(ids, "app_human") as c: post(c, ids, lines=[])
def test_approve_needs_entry_and_entry_needs_approval(ids):
    v = new_invoice(ids, "N1")
    with fails("has no entry"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='approved' WHERE id=%s", (v,))
    with fails("not approved"), As(ids, "app_human") as c: post(c, ids, v)
    approve(ids, v)
def test_totals_must_add_up(ids):
    v = new_invoice(ids, "T1", "held")
    with fails("check constraint"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='ready', vat=330000 WHERE id=%s", (v,))
    with As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='rejected' WHERE id=%s", (v,))
def test_duplicates_refused(ids):
    new = new_invoice(ids, "D1"); approve(ids, new)
    with fails("one_live_invoice"): new_invoice(ids, "D1")
def test_approved_is_frozen(ids):
    v = new_invoice(ids, "F1"); e = approve(ids, v)
    with fails("cannot change"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET total=1, net=1, vat=0, stamp=0 WHERE id=%s", (v,))
    with fails("permission denied"), As(ids, "app_human") as c: c.execute("UPDATE journal_line SET debit=1 WHERE entry_id=%s", (e,))
    with fails("append-only"), psycopg.connect(URL) as c: c.execute("DELETE FROM journal_line WHERE entry_id=%s", (e,))
    with fails("existing entry"), As(ids, "app_human") as c:
        for a, d, r in (("607", 5, 0), ("401", 0, 5)): c.execute("INSERT INTO journal_line(firm_id,company_id,entry_id,account_code,debit,credit) VALUES(%s,%s,%s,%s,%s,%s)", (ids["firm"], ids["A"], e, a, d, r))
def test_reverse_then_correct(ids):
    v = new_invoice(ids, "R1"); e = approve(ids, v)
    mirror = [(a, r, d) for a, d, r in GOOD]
    with fails("reverse the entry"), As(ids, "app_human") as c: post(c, ids, v, corrects=e)
    with fails("mirror"), As(ids, "app_human") as c: post(c, ids, v, [("607", 0, 5), ("401", 5, 0)], reverses=e)
    with As(ids, "app_human") as c: post(c, ids, v, mirror, reverses=e); post(c, ids, v, corrects=e)
    with fails("unique"), As(ids, "app_human") as c: post(c, ids, v, mirror, reverses=e)
def test_a_reversal_leaves_no_way_around(ids):
    v = new_invoice(ids, "R2"); e = approve(ids, v); mirror = [(a, r, d) for a, d, r in GOOD]
    held = "UPDATE invoice SET state='held', held_reasons='{entry_reversed}' WHERE id=%s"
    with fails("is not approved"), As(ids, "app_human") as c: c.execute(held, (v,))                        # held, but still in the books
    with fails("has no entry"), As(ids, "app_human") as c: post(c, ids, v, mirror, reverses=e)              # out of the books, but still approved
    with fails("only an owner"), As(ids, "app_human", user="junior") as c: post(c, ids, v, mirror, by="junior", reverses=e)
    with fails("another invoice"), As(ids, "app_human") as c: post(c, ids, None, mirror, reverses=e)
    with fails("not exported"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='exported' WHERE id=%s", (v,))
    with As(ids, "app_human") as c: back = post(c, ids, v, mirror, reverses=e); c.execute(held, (v,))
    with fails("cannot itself"), As(ids, "app_human") as c: post(c, ids, v, reverses=back)
    with As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='ready', held_reasons='{}' WHERE id=%s", (v,))
    with fails("has no entry"), As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='approved' WHERE id=%s", (v,))    # the old entry no longer counts
    approve(ids, v, corrects=e)
def test_companies_are_isolated(ids):
    v = new_invoice(ids, "I1", "held", co="B")
    with As(ids, "app_human") as c:
        assert c.execute("SELECT count(*) FROM invoice WHERE company_id=%s", (ids["B"],)).fetchone()[0] == 0
        assert c.execute("UPDATE invoice SET state='rejected' WHERE id=%s", (v,)).rowcount == 0
    with fails("row-level security"), As(ids, "app_human") as c: post(c, ids, co="B")
    with As(ids, "app_human", "B", "junior") as c:   # names a company they have no access to
        assert c.execute("SELECT count(*) FROM invoice").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM company WHERE id=%s", (ids["B"],)).fetchone()[0] == 0
    with fails("row-level security"), As(ids, "app_human", "B", "junior") as c: post(c, ids, co="B", by="junior")
def test_no_context_sees_nothing(ids):
    with psycopg.connect(URL) as c:
        c.execute("SET ROLE app_human"); assert c.execute("SELECT count(*) FROM invoice").fetchone()[0] == 0
def test_cannot_approve_in_another_name(ids):
    with fails("row-level security"), As(ids, "app_human", user="junior") as c: post(c, ids, by="owner")
def test_sign_change_void_sign_file_close(ids):
    o = new_invoice(ids, "S1", "held")
    with fails("open items"), As(ids, "app_human") as c: sign(c, ids)
    with As(ids, "app_human") as c: c.execute("UPDATE invoice SET state='rejected' WHERE id=%s", (o,))
    with fails("figures changed"), As(ids, "app_human") as c: sign(c, ids, snap="0" * 64)
    with fails("only an owner"), As(ids, "app_human", user="junior") as c: sign(c, ids, by="junior")
    export = "INSERT INTO export_batch(firm_id,company_id,period,batch,sign_off_id,content,sha256,created_by) VALUES(%s,%s,%s,1,gen_random_uuid(),'x',encode(sha256('x'),'hex'),%s)"
    with fails("sample was not checked"), As(ids, "app_human") as c: sign(c, ids, checked=False)
    with fails("no valid signature"), As(ids, "app_human") as c: c.execute(export, (ids["firm"], ids["A"], P, ids["owner"]))
    with As(ids, "app_human") as c: sign(c, ids)
    for q in ("INSERT INTO sample_check DEFAULT VALUES", "INSERT INTO export_batch DEFAULT VALUES", "INSERT INTO export_entry DEFAULT VALUES", "SELECT * FROM export_batch"):
        with fails("permission denied"), As(ids, "app_worker") as c: c.execute(q)
    with fails("only an owner"), As(ids, "app_human", user="junior") as c: c.execute(export, (ids["firm"], ids["A"], P, ids["junior"]))
    with fails("row-level security"), As(ids, "app_human", user="junior") as c: c.execute(export, (ids["firm"], ids["A"], P, ids["owner"]))
    v = new_invoice(ids, "S2"); approve(ids, v)
    live = "SELECT count(*) FROM sign_off WHERE voided_at IS NULL"; fil = "INSERT INTO period_filed(firm_id,company_id,period,receipt_ref,filed_by) VALUES(%s,%s,%s,'r',%s)"; a = (ids["firm"], ids["A"], P, ids["owner"])
    with As(ids, "app_human") as c: assert c.execute(live).fetchone()[0] == 0
    with fails("no valid signature"), As(ids, "app_human") as c: c.execute(fil, a)
    with As(ids, "app_human") as c: sign(c, ids)
    with As(ids, "app_human") as c: c.execute(fil, a)
    with fails("filed and closed"), As(ids, "app_human") as c: post(c, ids)
    with As(ids, "app_human") as c: assert c.execute(live).fetchone()[0] == 1
def test_tax_rules_never_overlap(ids):
    q = "INSERT INTO tax_rule(code,date_basis,params,valid,source_ref,status,proposed_by,approved_by) VALUES('vat.lawyer','invoice_date',%s,%s,'LF2027 art 66',%s,%s,%s)"; o = ids["owner"]
    with psycopg.connect(URL) as c:
        c.execute(q, (Json({"bp": 1900}), "[2018-01-01,2027-01-01)", "active", o, o)); c.execute(q, (Json({"bp": 700}), "[2027-01-01,)", "active", o, o))
    with fails("exclusion"), psycopg.connect(URL) as c: c.execute(q, (Json({"bp": 900}), "[2027-06-01,)", "active", o, o))
    with fails("check constraint"), psycopg.connect(URL) as c: c.execute(q, (Json({"bp": 900}), "[2017-01-01,2018-01-01)", "active", o, None))
def test_audit_chain_detects_tampering(ids):
    with As(ids, "app_human") as c:
        assert c.execute("SELECT audit_first_break(%s)", (ids["A"],)).fetchone()[0] is None
        k = dict(c.execute("SELECT action, count(*) FROM audit_event GROUP BY 1").fetchall())
        assert k["entry.posted"] > 5 and k["period.signature_voided"] == 1
        assert c.execute("SELECT count(*) FROM audit_event WHERE actor_kind='worker' AND action IN ('entry.posted','period.signed','invoice.approved')").fetchone()[0] == 0
    with fails("permission denied"), As(ids, "app_human") as c: c.execute("DELETE FROM audit_event")
    with psycopg.connect(URL) as c:                  # a database administrator edits the trail
        c.execute("ALTER TABLE audit_event DISABLE TRIGGER ro"); c.execute("UPDATE audit_event SET actor='someone' WHERE company_id=%s AND seq=7", (ids["A"],))
        assert c.execute("SELECT audit_first_break(%s)", (ids["A"],)).fetchone()[0] == 7
        c.rollback()
def test_signing_waits_for_an_entry_being_posted(ids):
    import threading
    p = dt.date(2026, 10, 1); out = []
    with As(ids, "app_human") as c: snap = c.execute("SELECT period_snapshot(%s,%s)", (ids["A"], p)).fetchone()[0]
    def signer():
        try:
            with As(ids, "app_human") as c: sign(c, ids, snap=snap, period=p)
            out.append("signed")
        except psycopg.Error as e: out.append(str(e))
    with As(ids, "app_human") as c:
        post(c, ids, period=p)
        t = threading.Thread(target=signer); t.start(); t.join(1.0); assert t.is_alive()   # blocked, not signed
    t.join(10); assert "figures changed" in out[0]
