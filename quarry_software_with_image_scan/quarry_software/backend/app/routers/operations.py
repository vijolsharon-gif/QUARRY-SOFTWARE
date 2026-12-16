"""Phase 4: Equipment Maintenance, Spare Parts, Labour & Payroll, Expenses."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..deps import Ctx, require
from ..models import (AttendanceLog, Employee, EmployeeAdvance, Equipment, Expense,
                      ExpenseCategory, MaintenanceTicket, Payslip, ServiceSchedule,
                      SpareIssue, SparePart, utcnow)
from .weighbridge import local_today, master, names

router = APIRouter(tags=["phase4-operations"])


# ------------------------------------------------------------ Schemas (local)
class ScheduleIn(BaseModel):
    equipment_id: str
    service_name: str
    interval_hours: float = Field(gt=0)
    last_service_hours: float = Field(default=0, ge=0)
    last_service_date: Optional[date] = None


class TicketIn(BaseModel):
    equipment_id: str
    issue_date: Optional[date] = None
    issue_type: str = "breakdown"
    description: str
    downtime_hours: float = Field(default=0, ge=0)
    labour_cost: float = Field(default=0, ge=0)
    remarks: Optional[str] = None


class SpareIn(BaseModel):
    code: str
    name: str
    category: str = "other"
    unit: str = "nos"
    current_stock: float = Field(default=0, ge=0)
    min_stock: float = Field(default=2, ge=0)
    unit_cost: float = Field(default=0, ge=0)


class SpareIssueIn(BaseModel):
    spare_part_id: str
    equipment_id: Optional[str] = None
    maintenance_ticket_id: Optional[str] = None
    issue_date: Optional[date] = None
    qty: float = Field(gt=0)
    remarks: Optional[str] = None


class EmployeeIn(BaseModel):
    code: str
    name: str
    phone: Optional[str] = None
    role_title: str = "Worker"
    wage_type: str = "daily"
    wage_rate: float = Field(gt=0)


class AttendanceIn(BaseModel):
    employee_id: str
    att_date: Optional[date] = None
    status: str = "present"
    source: str = "manual"
    trips_count: int = 0
    overtime_hours: float = 0
    remarks: Optional[str] = None


class AdvanceIn(BaseModel):
    employee_id: str
    adv_date: Optional[date] = None
    amount: float = Field(gt=0)
    reason: Optional[str] = None


class PayslipGenIn(BaseModel):
    employee_id: str
    period_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    other_deduction: float = Field(default=0, ge=0)


class ExpenseIn(BaseModel):
    category_id: str
    exp_date: Optional[date] = None
    vendor_name: Optional[str] = None
    reference: Optional[str] = None
    amount: float = Field(gt=0)
    payment_mode: str = "cash"
    remarks: Optional[str] = None


# ============================================================ Maintenance
@router.get("/maintenance/schedules")
def list_schedules(ctx: Ctx = Depends(require("maintenance.read"))):
    rows = ctx.db.execute(select(ServiceSchedule).where(
        ServiceSchedule.tenant_id == ctx.tenant_id, ServiceSchedule.site_id == ctx.site_id
    )).scalars().all()
    eqs = {e.id: e for e in ctx.db.execute(select(Equipment).where(Equipment.tenant_id == ctx.tenant_id)).scalars()}
    return [
        audit.snapshot(r) | {
            "equipment_name": eqs[r.equipment_id].name if r.equipment_id in eqs else "",
            "current_hours": float(eqs[r.equipment_id].hour_meter) if r.equipment_id in eqs else 0,
            "is_due": (r.equipment_id in eqs and float(eqs[r.equipment_id].hour_meter) >= float(r.next_service_hours)),
        }
        for r in rows
    ]


@router.post("/maintenance/schedules", status_code=201)
def create_schedule(body: ScheduleIn, ctx: Ctx = Depends(require("maintenance.write"))):
    eq = master(ctx, Equipment, body.equipment_id, "Equipment")
    s = audit.create(
        ctx, ServiceSchedule, equipment_id=eq.id, service_name=body.service_name,
        interval_hours=body.interval_hours, last_service_hours=body.last_service_hours,
        next_service_hours=round(body.last_service_hours + body.interval_hours, 2),
        last_service_date=body.last_service_date,
    )
    ctx.db.commit()
    return audit.snapshot(s)


@router.get("/maintenance/tickets")
def list_tickets(status: Optional[str] = None, ctx: Ctx = Depends(require("maintenance.read"))):
    stmt = select(MaintenanceTicket).where(MaintenanceTicket.tenant_id == ctx.tenant_id,
                                           MaintenanceTicket.site_id == ctx.site_id)
    if status:
        stmt = stmt.where(MaintenanceTicket.status == status)
    rows = ctx.db.execute(stmt.order_by(MaintenanceTicket.issue_date.desc())).scalars().all()
    en = names(ctx.db, Equipment, [r.equipment_id for r in rows])
    return [audit.snapshot(r) | {"equipment_name": en.get(r.equipment_id, "")} for r in rows]


@router.post("/maintenance/tickets", status_code=201)
def create_ticket(body: TicketIn, ctx: Ctx = Depends(require("maintenance.write"))):
    eq = master(ctx, Equipment, body.equipment_id, "Equipment")
    t = audit.create(
        ctx, MaintenanceTicket, equipment_id=eq.id, issue_date=body.issue_date or local_today(ctx),
        issue_type=body.issue_type, description=body.description, downtime_hours=body.downtime_hours,
        labour_cost=body.labour_cost, parts_cost=0, total_cost=body.labour_cost,
        status="open", remarks=body.remarks,
    )
    ctx.db.commit()
    return audit.snapshot(t)


@router.post("/maintenance/tickets/{tid}/close")
def close_ticket(tid: str, ctx: Ctx = Depends(require("maintenance.write"))):
    t = ctx.db.get(MaintenanceTicket, tid)
    if not t or t.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Ticket not found")
    audit.update(ctx, t, {"status": "closed", "closed_at": utcnow()}, action="maintenance_closed")
    ctx.db.commit()
    return audit.snapshot(t)


@router.get("/spares")
def list_spares(ctx: Ctx = Depends(require("maintenance.read"))):
    rows = ctx.db.execute(select(SparePart).where(
        SparePart.tenant_id == ctx.tenant_id, SparePart.site_id == ctx.site_id
    ).order_by(SparePart.code)).scalars().all()
    return [audit.snapshot(r) | {"is_low": float(r.current_stock) <= float(r.min_stock)} for r in rows]


@router.post("/spares", status_code=201)
def create_spare(body: SpareIn, ctx: Ctx = Depends(require("maintenance.write"))):
    try:
        sp = audit.create(ctx, SparePart, **body.model_dump())
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Spare part code already exists")
    return audit.snapshot(sp)


@router.post("/spares/issues", status_code=201)
def issue_spare(body: SpareIssueIn, ctx: Ctx = Depends(require("maintenance.write"))):
    sp = master(ctx, SparePart, body.spare_part_id, "Spare Part")
    if float(sp.current_stock) < body.qty:
        raise HTTPException(422, f"Insufficient spare stock ({float(sp.current_stock)} {sp.unit} available)")
    if body.equipment_id:
        master(ctx, Equipment, body.equipment_id, "Equipment")
    cost = round(body.qty * float(sp.unit_cost), 2)
    iss = audit.create(
        ctx, SpareIssue, spare_part_id=sp.id, equipment_id=body.equipment_id,
        maintenance_ticket_id=body.maintenance_ticket_id,
        issue_date=body.issue_date or local_today(ctx), qty=body.qty,
        unit_cost=float(sp.unit_cost), total_cost=cost, issued_by=ctx.user.id, remarks=body.remarks,
    )
    audit.update(ctx, sp, {"current_stock": round(float(sp.current_stock) - body.qty, 2)}, action="spare_stock_out")
    if body.maintenance_ticket_id:
        mt = ctx.db.get(MaintenanceTicket, body.maintenance_ticket_id)
        if mt and mt.tenant_id == ctx.tenant_id:
            new_parts = round(float(mt.parts_cost) + cost, 2)
            audit.update(ctx, mt, {
                "parts_cost": new_parts, "total_cost": round(float(mt.labour_cost) + new_parts, 2),
            }, action="maintenance_parts_added")
    ctx.db.commit()
    return audit.snapshot(iss)


# ============================================================ Labour & Payroll
@router.get("/employees")
def list_employees(ctx: Ctx = Depends(require("payroll.read"))):
    return [audit.snapshot(r) for r in ctx.db.execute(select(Employee).where(
        Employee.tenant_id == ctx.tenant_id, Employee.site_id == ctx.site_id
    ).order_by(Employee.code)).scalars()]


@router.post("/employees", status_code=201)
def create_employee(body: EmployeeIn, ctx: Ctx = Depends(require("payroll.write"))):
    try:
        emp = audit.create(ctx, Employee, **body.model_dump())
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Employee code already exists")
    return audit.snapshot(emp)


@router.get("/attendance")
def list_attendance(att_date: Optional[date] = None, ctx: Ctx = Depends(require("payroll.read"))):
    stmt = select(AttendanceLog).where(AttendanceLog.tenant_id == ctx.tenant_id, AttendanceLog.site_id == ctx.site_id)
    if att_date:
        stmt = stmt.where(AttendanceLog.att_date == att_date)
    rows = ctx.db.execute(stmt.order_by(AttendanceLog.att_date.desc())).scalars().all()
    en = names(ctx.db, Employee, [r.employee_id for r in rows])
    return [audit.snapshot(r) | {"employee_name": en.get(r.employee_id, "")} for r in rows]


@router.post("/attendance", status_code=201)
def mark_attendance(body: AttendanceIn, ctx: Ctx = Depends(require("payroll.write"))):
    emp = master(ctx, Employee, body.employee_id, "Employee")
    d = body.att_date or local_today(ctx)
    existing = ctx.db.execute(select(AttendanceLog).where(
        AttendanceLog.tenant_id == ctx.tenant_id, AttendanceLog.employee_id == emp.id, AttendanceLog.att_date == d
    )).scalar_one_or_none()
    if existing:
        audit.update(ctx, existing, {
            "status": body.status, "source": body.source,
            "trips_count": body.trips_count, "overtime_hours": body.overtime_hours, "remarks": body.remarks,
        })
        ctx.db.commit()
        return audit.snapshot(existing)
    row = audit.create(
        ctx, AttendanceLog, employee_id=emp.id, att_date=d, status=body.status,
        source=body.source, trips_count=body.trips_count, overtime_hours=body.overtime_hours, remarks=body.remarks,
    )
    ctx.db.commit()
    return audit.snapshot(row)


@router.post("/advances", status_code=201)
def create_advance(body: AdvanceIn, ctx: Ctx = Depends(require("payroll.write"))):
    emp = master(ctx, Employee, body.employee_id, "Employee")
    adv = audit.create(
        ctx, EmployeeAdvance, employee_id=emp.id, adv_date=body.adv_date or local_today(ctx),
        amount=body.amount, reason=body.reason, status="posted",
    )
    ctx.db.commit()
    return audit.snapshot(adv)


@router.get("/payslips")
def list_payslips(period_month: Optional[str] = None, ctx: Ctx = Depends(require("payroll.read"))):
    stmt = select(Payslip).where(Payslip.tenant_id == ctx.tenant_id, Payslip.site_id == ctx.site_id)
    if period_month:
        stmt = stmt.where(Payslip.period_month == period_month)
    rows = ctx.db.execute(stmt.order_by(Payslip.period_month.desc())).scalars().all()
    en = names(ctx.db, Employee, [r.employee_id for r in rows])
    return [audit.snapshot(r) | {"employee_name": en.get(r.employee_id, "")} for r in rows]


@router.post("/payslips/generate", status_code=201)
def generate_payslip(body: PayslipGenIn, ctx: Ctx = Depends(require("payroll.write"))):
    emp = master(ctx, Employee, body.employee_id, "Employee")
    yr, mo = map(int, body.period_month.split("-"))
    d_start = date(yr, mo, 1)
    d_end = date(yr + 1, 1, 1) if mo == 12 else date(yr, mo + 1, 1)

    atts = ctx.db.execute(select(AttendanceLog).where(
        AttendanceLog.tenant_id == ctx.tenant_id, AttendanceLog.employee_id == emp.id,
        AttendanceLog.att_date >= d_start, AttendanceLog.att_date < d_end,
    )).scalars().all()
    days = sum(1.0 if a.status == "present" else 0.5 if a.status == "half_day" else 0.0 for a in atts)
    trips = sum(a.trips_count for a in atts)
    rate = float(emp.wage_rate)
    if emp.wage_type == "daily":
        gross = round(days * rate, 2)
    elif emp.wage_type == "per_trip":
        gross = round(trips * rate, 2)
    else:
        gross = round(rate, 2)

    advs = ctx.db.execute(select(EmployeeAdvance).where(
        EmployeeAdvance.tenant_id == ctx.tenant_id, EmployeeAdvance.employee_id == emp.id,
        EmployeeAdvance.status == "posted",
    )).scalars().all()
    adv_ded = round(sum(float(a.amount) for a in advs), 2)
    net = round(max(0.0, gross - adv_ded - body.other_deduction), 2)

    try:
        ps = audit.create(
            ctx, Payslip, employee_id=emp.id, period_month=body.period_month,
            days_worked=days, trips_count=trips, gross_wage=gross,
            advance_deduction=adv_ded, other_deduction=body.other_deduction,
            net_pay=net, status="draft",
        )
        for a in advs:
            audit.update(ctx, a, {"status": "recovered"}, action="advance_recovered")
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Payslip already generated for {emp.name} ({body.period_month})")
    return audit.snapshot(ps) | {"employee_name": emp.name}


# ============================================================ Expenses
@router.get("/expense-categories")
def list_expense_categories(ctx: Ctx = Depends(require("accounts.read"))):
    return [audit.snapshot(r) for r in ctx.db.execute(select(ExpenseCategory).where(
        ExpenseCategory.tenant_id == ctx.tenant_id, ExpenseCategory.site_id == ctx.site_id
    ).order_by(ExpenseCategory.code)).scalars()]


@router.get("/expenses")
def list_expenses(date_from: Optional[date] = None, date_to: Optional[date] = None,
                  ctx: Ctx = Depends(require("accounts.read"))):
    stmt = select(Expense).where(Expense.tenant_id == ctx.tenant_id, Expense.site_id == ctx.site_id)
    if date_from:
        stmt = stmt.where(Expense.exp_date >= date_from)
    if date_to:
        stmt = stmt.where(Expense.exp_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(Expense.exp_date.desc())).scalars().all()
    cn = names(ctx.db, ExpenseCategory, [r.category_id for r in rows])
    return [audit.snapshot(r) | {"category_name": cn.get(r.category_id, "")} for r in rows]


@router.post("/expenses", status_code=201)
def create_expense(body: ExpenseIn, ctx: Ctx = Depends(require("accounts.write"))):
    cat = master(ctx, ExpenseCategory, body.category_id, "Expense Category")
    exp = audit.create(
        ctx, Expense, category_id=cat.id, exp_date=body.exp_date or local_today(ctx),
        vendor_name=body.vendor_name, reference=body.reference, amount=body.amount,
        payment_mode=body.payment_mode, remarks=body.remarks, status="posted",
    )
    ctx.db.commit()
    return audit.snapshot(exp) | {"category_name": cat.name}
