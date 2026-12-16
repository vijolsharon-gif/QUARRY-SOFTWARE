"""Sequential, never-reused numbers per site / series / financial year (Apr-Mar)."""
from datetime import date

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .models import NumberSeries, uid


def financial_year(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def next_number(db, tenant_id: str, site_id: str, series: str, prefix: str,
                on: date, pad: int = 6) -> tuple[str, int]:
    fy = financial_year(on)
    q = select(NumberSeries.id).where(NumberSeries.site_id == site_id,
                                      NumberSeries.series == series, NumberSeries.fy == fy)
    row_id = db.execute(q).scalar_one_or_none()
    if row_id is None:
        try:
            with db.begin_nested():
                db.add(NumberSeries(id=uid(), tenant_id=tenant_id, site_id=site_id, series=series,
                                    fy=fy, prefix=prefix, next_no=1, pad=pad))
        except IntegrityError:
            pass
        row_id = db.execute(q).scalar_one()
    # Atomic increment: takes the write lock, so two requests can never get the same number.
    new_next = db.execute(update(NumberSeries).where(NumberSeries.id == row_id)
                          .values(next_no=NumberSeries.next_no + 1)
                          .returning(NumberSeries.next_no)).scalar_one()
    n = new_next - 1
    row = db.execute(select(NumberSeries.prefix, NumberSeries.pad).where(NumberSeries.id == row_id)).one()
    return f"{row.prefix}{fy}/{n:0{row.pad}d}", n
