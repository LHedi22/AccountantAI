"""Saving the prepared demo and putting it back."""
import pytest

from db import demo
from test_months import Month, approved
from test_review import TRADE, Desk


def everything(office):
    """Every row of every table, to compare before and after."""
    tables = [t for t, in office.sql("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1") if t not in ("user_session", "login_attempt")]
    return {t: sorted(r[0] for r in office.sql(f'SELECT x::text FROM "{t}" x')) for t in tables}


def test_the_demo_comes_back_exactly_and_works_again(office):
    approved(office, "comptoir/01.pdf", "comptoir/02.pdf")
    Desk(office, "comptoir/07.pdf")
    before = everything(office)
    assert demo.run(office.admin_url, demo.save) == 3

    for _ in range(3):                      # the same demo, three times
        four = Desk(office, "comptoir/04.jpg")
        assert four.approve().status_code == 204
        office.sql("UPDATE supplier SET usual_account='606' WHERE tax_id='0000103DAM000'")
        assert everything(office) != before
        assert demo.run(office.admin_url, demo.reset) == 3
        assert everything(office) == before
        assert office.owner.get("/v1/session").status_code == 200       # still signed in
    assert len(Month(office, TRADE).see()["invoices"]) == 2


def test_the_rules_watch_again_after_a_reset(office):
    approved(office, "comptoir/01.pdf")
    demo.run(office.admin_url, demo.save)
    demo.run(office.admin_url, demo.reset)
    with pytest.raises(Exception, match="append-only|change|not allowed|cannot"):
        office.sql("DELETE FROM journal_line")


def test_nothing_happens_while_an_invoice_is_read(office):
    demo.run(office.admin_url, demo.save)
    Desk(office, "comptoir/01.pdf", run=False)
    with pytest.raises(demo.NotPossible, match="still being read"):
        demo.run(office.admin_url, demo.reset, wait=0)
    assert office.sql("SELECT count(*) FROM invoice")[0][0] == 1


def test_only_the_demo_firm_and_the_same_version(office):
    office.sql("DROP SCHEMA IF EXISTS demo_saved CASCADE")
    with pytest.raises(demo.NotPossible, match="Nothing was saved"):
        demo.run(office.admin_url, demo.reset)
    demo.run(office.admin_url, demo.save)
    office.sql("UPDATE demo_saved.about SET version='older'")
    with pytest.raises(demo.NotPossible, match="updated"):
        demo.run(office.admin_url, demo.reset)
    office.sql("INSERT INTO firm (name) VALUES ('Un vrai cabinet')")
    try:
        with pytest.raises(demo.NotPossible, match="only the demo firm"):
            demo.run(office.admin_url, demo.save)
    finally:
        office.sql("DELETE FROM firm WHERE name='Un vrai cabinet'")
