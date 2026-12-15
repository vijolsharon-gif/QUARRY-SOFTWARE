from datetime import date

from app.db import SessionLocal
from app.models import Site
from app.numbering import financial_year, next_number
from conftest import weigh


def test_financial_year_boundaries():
    assert financial_year(date(2027, 3, 31)) == "2026-27"
    assert financial_year(date(2027, 4, 1)) == "2027-28"


def test_counter_resets_per_financial_year_and_is_sequential():
    with SessionLocal() as db:
        site = db.query(Site).filter(Site.code == "QRY1").one()
        a = next_number(db, site.tenant_id, site.id, "receipt", "R-", date(2030, 3, 31))
        b = next_number(db, site.tenant_id, site.id, "receipt", "R-", date(2030, 3, 31))
        c = next_number(db, site.tenant_id, site.id, "receipt", "R-", date(2030, 4, 1))
        assert (a[1], b[1], c[1]) == (1, 2, 1)
        assert a[0] == "R-2029-30/000001" and c[0] == "R-2030-31/000001"
        db.rollback()


def test_ticket_numbers_unique_sequential_and_never_reused_after_cancel(client, H, sim, ids):
    t1 = weigh(client, H, sim, ids, "TN72CD5678", 8000, 20000)
    t2 = weigh(client, H, sim, ids, "TN72CD5678", 8000, 22000)
    assert t2["ticket_seq"] == t1["ticket_seq"] + 1
    assert client.post(f"/api/weighments/{t2['id']}/cancel", headers=H["manager"], json={"reason": "wrong material loaded"}).status_code == 200
    t3 = weigh(client, H, sim, ids, "TN72CD5678", 8000, 23000)
    assert t3["ticket_seq"] == t2["ticket_seq"] + 1          # cancelled number is burned, not reused
    assert t3["ticket_no"] not in (t1["ticket_no"], t2["ticket_no"])
