"""Phase 1 schema. Ids are UUID strings; weights are integer kilograms.
Every business row carries tenant_id/site_id plus sync metadata."""
import uuid
import warnings
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer,
                        Numeric, String, Text, UniqueConstraint)
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .config import settings

warnings.filterwarnings("ignore", category=SAWarning, message=".*Decimal.*")


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def det_id(kind: str, code: str) -> str:
    """Deterministic ids so local and cloud agree on tenants/sites/roles/permissions."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"qms.{kind}.{code}"))


class Base(DeclarativeBase):
    pass


class SyncMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36))
    device_id: Mapped[str] = mapped_column(String(64), default=lambda: settings.device_id)
    sync_status: Mapped[str] = mapped_column(String(10), default="pending", index=True)


class TenantMixin(SyncMixin):
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    site_id: Mapped[Optional[str]] = mapped_column(ForeignKey("sites.id"), index=True)


# ---------------------------------------------------------------- core / system
class Tenant(SyncMixin, Base):
    __tablename__ = "tenants"
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(30), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="active")


class Site(SyncMixin, Base):
    __tablename__ = "sites"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(60), default="Tamil Nadu")
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Kolkata")
    address: Mapped[Optional[str]] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class User(TenantMixin, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(60))
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    pin_hash: Mapped[Optional[str]] = mapped_column(String(255))   # manager approval PIN
    language: Mapped[str] = mapped_column(String(5), default="en")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("tenant_id", "username"),)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(80))


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[Optional[str]] = mapped_column(String(200))


class RolePermission(Base):
    __tablename__ = "role_permissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"), index=True)
    permission_id: Mapped[str] = mapped_column(ForeignKey("permissions.id"))
    __table_args__ = (UniqueConstraint("role_id", "permission_id"),)


class UserRole(TenantMixin, Base):
    __tablename__ = "user_roles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"))
    __table_args__ = (UniqueConstraint("user_id", "role_id"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    site_id: Mapped[Optional[str]] = mapped_column(String(36))
    user_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    table_name: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[Optional[str]] = mapped_column(String(36))
    old_value: Mapped[Optional[dict]] = mapped_column(JSON)
    new_value: Mapped[Optional[dict]] = mapped_column(JSON)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    device_id: Mapped[Optional[str]] = mapped_column(String(64))
    ip: Mapped[Optional[str]] = mapped_column(String(64))
    sync_status: Mapped[str] = mapped_column(String(10), default="pending")
    __table_args__ = (Index("ix_audit_table_record", "table_name", "record_id"),)


class Setting(TenantMixin, Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[Optional[dict]] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "site_id", "key"),)


class NumberSeries(TenantMixin, Base):
    """Per site + financial year counters. Local to a device; not synced."""
    __tablename__ = "number_series"
    series: Mapped[str] = mapped_column(String(20))        # ticket | invoice | receipt
    fy: Mapped[str] = mapped_column(String(7))              # e.g. 2026-27
    prefix: Mapped[str] = mapped_column(String(20), default="")
    next_no: Mapped[int] = mapped_column(Integer, default=1)
    pad: Mapped[int] = mapped_column(Integer, default=6)
    __table_args__ = (UniqueConstraint("site_id", "series", "fy"),)


class SyncQueue(Base):
    __tablename__ = "sync_queue"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36))
    site_id: Mapped[Optional[str]] = mapped_column(String(36))
    table_name: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[str] = mapped_column(String(36))
    op: Mapped[str] = mapped_column(String(10), default="upsert")
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(10), default="pending")   # pending|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    device_id: Mapped[Optional[str]] = mapped_column(String(64))
    __table_args__ = (Index("ix_sync_queue_status", "status", "created_at"),)


class Device(TenantMixin, Base):
    __tablename__ = "devices"
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="weighbridge")
    last_seen: Mapped[Optional[datetime]] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Attachment(TenantMixin, Base):
    __tablename__ = "attachments"
    owner_table: Mapped[str] = mapped_column(String(60))
    owner_id: Mapped[str] = mapped_column(String(36))
    file_path: Mapped[str] = mapped_column(String(400))
    mime: Mapped[Optional[str]] = mapped_column(String(80))
    sha256: Mapped[Optional[str]] = mapped_column(String(64))


# ---------------------------------------------------------------------- masters
class Customer(TenantMixin, Base):
    __tablename__ = "customers"
    name: Mapped[str] = mapped_column(String(200), index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    gstin: Mapped[Optional[str]] = mapped_column(String(15))
    address: Mapped[Optional[str]] = mapped_column(Text)
    credit_limit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    credit_days: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String(8), default="cash")      # cash | credit
    status: Mapped[str] = mapped_column(String(10), default="active")


class Vehicle(TenantMixin, Base):
    __tablename__ = "vehicles"
    number: Mapped[str] = mapped_column(String(20), index=True)
    type: Mapped[Optional[str]] = mapped_column(String(40))
    owner_name: Mapped[Optional[str]] = mapped_column(String(120))
    default_tare_weight: Mapped[Optional[int]] = mapped_column(Integer)   # kg
    tare_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    capacity_kg: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)


class Driver(TenantMixin, Base):
    __tablename__ = "drivers"
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    licence_no: Mapped[Optional[str]] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="active")


class Material(TenantMixin, Base):
    __tablename__ = "materials"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))
    name_ta: Mapped[Optional[str]] = mapped_column(String(100))
    hsn_code: Mapped[Optional[str]] = mapped_column(String(10))
    unit: Mapped[str] = mapped_column(String(10), default="tonne")
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=5)
    status: Mapped[str] = mapped_column(String(10), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class RateCard(TenantMixin, Base):
    __tablename__ = "rate_cards"
    name: Mapped[str] = mapped_column(String(120))
    customer_id: Mapped[Optional[str]] = mapped_column(ForeignKey("customers.id"), index=True)  # null = default
    status: Mapped[str] = mapped_column(String(10), default="active")


class RateCardItem(TenantMixin, Base):
    __tablename__ = "rate_card_items"
    rate_card_id: Mapped[str] = mapped_column(ForeignKey("rate_cards.id"), index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"))
    rate: Mapped[float] = mapped_column(Numeric(12, 2))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[Optional[date]] = mapped_column(Date)


class Destination(TenantMixin, Base):
    __tablename__ = "destinations"
    name: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(10), default="active")


class Stockyard(TenantMixin, Base):
    __tablename__ = "stockyards"
    name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="active")


# ----------------------------------------------------------- weighbridge/dispatch
class Weighment(TenantMixin, Base):
    __tablename__ = "weighments"
    ticket_no: Mapped[str] = mapped_column(String(40))
    ticket_seq: Mapped[int] = mapped_column(Integer)
    vehicle_id: Mapped[str] = mapped_column(ForeignKey("vehicles.id"), index=True)
    vehicle_no: Mapped[str] = mapped_column(String(20))               # snapshot for printing
    driver_id: Mapped[Optional[str]] = mapped_column(ForeignKey("drivers.id"))
    customer_id: Mapped[Optional[str]] = mapped_column(ForeignKey("customers.id"), index=True)
    material_id: Mapped[Optional[str]] = mapped_column(ForeignKey("materials.id"), index=True)
    destination_id: Mapped[Optional[str]] = mapped_column(ForeignKey("destinations.id"))
    stockyard_id: Mapped[Optional[str]] = mapped_column(ForeignKey("stockyards.id"))
    first_stage: Mapped[str] = mapped_column(String(5), default="tare")   # which weight was taken first
    gross_weight: Mapped[Optional[int]] = mapped_column(Integer)
    tare_weight: Mapped[Optional[int]] = mapped_column(Integer)
    net_weight: Mapped[Optional[int]] = mapped_column(Integer)
    gross_time: Mapped[Optional[datetime]] = mapped_column(DateTime)
    tare_time: Mapped[Optional[datetime]] = mapped_column(DateTime)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, index=True)
    weight_source: Mapped[str] = mapped_column(String(6), default="auto")  # auto | manual
    manual_reason: Mapped[Optional[str]] = mapped_column(String(300))
    manual_approved_by: Mapped[Optional[str]] = mapped_column(String(36))
    tare_source: Mapped[str] = mapped_column(String(8), default="weighed")  # weighed | stored
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    operator_id: Mapped[Optional[str]] = mapped_column(String(36))
    permit_id: Mapped[Optional[str]] = mapped_column(String(36))        # FK arrives with Phase 5
    royalty_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    unit_rate: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))
    estimated_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    invoice_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)
    credit_override_by: Mapped[Optional[str]] = mapped_column(String(36))
    credit_override_reason: Mapped[Optional[str]] = mapped_column(String(300))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    flags: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (
        UniqueConstraint("site_id", "ticket_no"),
        Index("ix_weighments_site_completed", "site_id", "completed_at"),
        Index("ix_weighments_site_created", "site_id", "created_at"),
    )


class WeighmentPhoto(TenantMixin, Base):
    __tablename__ = "weighment_photos"
    weighment_id: Mapped[str] = mapped_column(ForeignKey("weighments.id"), index=True)
    stage: Mapped[str] = mapped_column(String(5))        # gross | tare
    camera: Mapped[str] = mapped_column(String(6))       # front | rear
    file_path: Mapped[str] = mapped_column(String(400))
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TicketCorrectionRequest(TenantMixin, Base):
    __tablename__ = "ticket_correction_requests"
    ticket_id: Mapped[str] = mapped_column(ForeignKey("weighments.id"), index=True)
    request_type: Mapped[str] = mapped_column(String(12))   # correction | cancel
    requested_by: Mapped[str] = mapped_column(String(36))
    reason: Mapped[str] = mapped_column(String(300))
    proposed_changes: Mapped[Optional[dict]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(36))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    decision_note: Mapped[Optional[str]] = mapped_column(String(300))


class TicketPrintLog(TenantMixin, Base):
    __tablename__ = "ticket_print_log"
    ticket_id: Mapped[str] = mapped_column(ForeignKey("weighments.id"), index=True)
    printed_by: Mapped[str] = mapped_column(String(36))
    printed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reprint_reason: Mapped[Optional[str]] = mapped_column(String(300))
    copy_no: Mapped[int] = mapped_column(Integer, default=1)


# -------------------------------------------------------------- sales & billing
class Quotation(TenantMixin, Base):
    __tablename__ = "quotations"
    quote_no: Mapped[str] = mapped_column(String(40))
    quote_seq: Mapped[int] = mapped_column(Integer)
    quote_date: Mapped[date] = mapped_column(Date, index=True)
    valid_until: Mapped[Optional[date]] = mapped_column(Date)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    supply_type: Mapped[str] = mapped_column(String(6), default="intra")   # intra | inter
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    grand_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)  # draft|sent|accepted|expired|cancelled
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("site_id", "quote_no"),)


class QuotationItem(TenantMixin, Base):
    __tablename__ = "quotation_items"
    quotation_id: Mapped[str] = mapped_column(ForeignKey("quotations.id"), index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"))
    material_name: Mapped[str] = mapped_column(String(100))
    hsn_code: Mapped[Optional[str]] = mapped_column(String(10))
    qty_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    rate: Mapped[float] = mapped_column(Numeric(12, 2))
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=5)
    taxable_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    line_total: Mapped[float] = mapped_column(Numeric(14, 2))


class DeliveryChallan(TenantMixin, Base):
    __tablename__ = "delivery_challans"
    challan_no: Mapped[str] = mapped_column(String(40))
    challan_seq: Mapped[int] = mapped_column(Integer)
    challan_date: Mapped[date] = mapped_column(Date, index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    weighment_id: Mapped[Optional[str]] = mapped_column(ForeignKey("weighments.id"), index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"))
    vehicle_no: Mapped[Optional[str]] = mapped_column(String(20))
    driver_name: Mapped[Optional[str]] = mapped_column(String(120))
    destination_name: Mapped[Optional[str]] = mapped_column(String(150))
    qty_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    rate: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    invoice_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(12), default="issued", index=True)  # issued|invoiced|cancelled
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("site_id", "challan_no"),)


class Invoice(TenantMixin, Base):
    __tablename__ = "invoices"
    invoice_no: Mapped[str] = mapped_column(String(40))
    invoice_seq: Mapped[int] = mapped_column(Integer)
    invoice_date: Mapped[date] = mapped_column(Date, index=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    customer_name: Mapped[str] = mapped_column(String(200))
    customer_gstin: Mapped[Optional[str]] = mapped_column(String(15))
    place_of_supply: Mapped[str] = mapped_column(String(60), default="33-Tamil Nadu")
    supply_type: Mapped[str] = mapped_column(String(6), default="intra")   # intra | inter
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cgst_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    sgst_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    igst_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    round_off: Mapped[float] = mapped_column(Numeric(8, 2), default=0)
    grand_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    balance_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(12), default="issued", index=True)  # issued|partial|paid|cancelled
    eway_bill_no: Mapped[Optional[str]] = mapped_column(String(30))
    eway_bill_valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime)
    irn: Mapped[Optional[str]] = mapped_column(String(80))
    ack_no: Mapped[Optional[str]] = mapped_column(String(40))
    ack_date: Mapped[Optional[datetime]] = mapped_column(DateTime)
    einvoice_qr: Mapped[Optional[str]] = mapped_column(Text)
    einvoice_status: Mapped[str] = mapped_column(String(12), default="none")
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    __table_args__ = (
        UniqueConstraint("site_id", "invoice_no"),
        Index("ix_invoices_site_date", "site_id", "invoice_date"),
        Index("ix_invoices_customer_status", "customer_id", "status"),
    )


class InvoiceItem(TenantMixin, Base):
    __tablename__ = "invoice_items"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    weighment_id: Mapped[Optional[str]] = mapped_column(ForeignKey("weighments.id"), index=True)
    challan_id: Mapped[Optional[str]] = mapped_column(ForeignKey("delivery_challans.id"), index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"))
    material_name: Mapped[str] = mapped_column(String(100))
    hsn_code: Mapped[Optional[str]] = mapped_column(String(10))
    qty_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    rate: Mapped[float] = mapped_column(Numeric(12, 2))
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=5)
    taxable_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    cgst_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    cgst_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    sgst_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    sgst_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    igst_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    igst_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2))


class Payment(TenantMixin, Base):
    __tablename__ = "payments"
    receipt_no: Mapped[str] = mapped_column(String(40))
    receipt_seq: Mapped[int] = mapped_column(Integer)
    payment_date: Mapped[date] = mapped_column(Date, index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    allocated_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    unallocated_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    mode: Mapped[str] = mapped_column(String(12), default="cash")   # cash | upi | cheque | bank
    reference: Mapped[Optional[str]] = mapped_column(String(100))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted", index=True)  # posted | cancelled
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    __table_args__ = (
        UniqueConstraint("site_id", "receipt_no"),
        Index("ix_payments_site_date", "site_id", "payment_date"),
    )


class PaymentAllocation(TenantMixin, Base):
    __tablename__ = "payment_allocations"
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(12), default="active")   # active | reversed


class NotificationLog(TenantMixin, Base):
    __tablename__ = "notification_logs"
    channel: Mapped[str] = mapped_column(String(12))                  # whatsapp | sms
    recipient: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str] = mapped_column(String(20))              # ticket | invoice | payment | reminder
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    message: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(30), default="simulator")
    status: Mapped[str] = mapped_column(String(12), default="sent")   # queued | sent | failed
    provider_ref: Mapped[Optional[str]] = mapped_column(String(100))
    error: Mapped[Optional[str]] = mapped_column(Text)


# ------------------------------------------------ Phase 3: Stock, Production, Fuel
class Equipment(TenantMixin, Base):
    __tablename__ = "equipment"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="crusher")  # crusher|screen|conveyor|excavator|loader|tipper|drill|dg_set|other
    hour_meter: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    normal_lph: Mapped[Optional[float]] = mapped_column(Numeric(8, 2))  # expected litres/hour
    status: Mapped[str] = mapped_column(String(10), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class StockLedger(TenantMixin, Base):
    __tablename__ = "stock_ledger"
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), index=True)
    stockyard_id: Mapped[str] = mapped_column(ForeignKey("stockyards.id"), index=True)
    txn_type: Mapped[str] = mapped_column(String(20), index=True)  # opening|production|dispatch|dispatch_cancel|adjustment|transfer
    qty_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))      # + in, - out
    ref_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    __table_args__ = (
        Index("ix_stock_ledger_site_date", "site_id", "txn_date"),
        Index("ix_stock_ledger_mat_yard", "material_id", "stockyard_id"),
    )


class ProductionEntry(TenantMixin, Base):
    __tablename__ = "production_entries"
    prod_date: Mapped[date] = mapped_column(Date, index=True)
    shift: Mapped[str] = mapped_column(String(20), default="day")    # day | night | shift1 | shift2 | shift3
    stockyard_id: Mapped[str] = mapped_column(ForeignKey("stockyards.id"), index=True)
    raw_material_fed_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    crusher_run_hours: Mapped[float] = mapped_column(Numeric(8, 2), default=0)
    total_output_tonnes: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    yield_pct: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted", index=True)  # posted | cancelled
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class ProductionOutput(TenantMixin, Base):
    __tablename__ = "production_outputs"
    production_entry_id: Mapped[str] = mapped_column(ForeignKey("production_entries.id"), index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), index=True)
    stockyard_id: Mapped[str] = mapped_column(ForeignKey("stockyards.id"))
    qty_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    yield_pct: Mapped[float] = mapped_column(Numeric(6, 2), default=0)


class DowntimeLog(TenantMixin, Base):
    __tablename__ = "downtime_logs"
    log_date: Mapped[date] = mapped_column(Date, index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(ForeignKey("equipment.id"), index=True)
    start_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime] = mapped_column(DateTime)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(20))                # breakdown|power|no_feed|maintenance
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class ElectricityReading(TenantMixin, Base):
    __tablename__ = "electricity_readings"
    reading_date: Mapped[date] = mapped_column(Date, index=True)
    meter_name: Mapped[str] = mapped_column(String(60), default="Main EB")
    meter_reading: Mapped[float] = mapped_column(Numeric(14, 2))
    previous_reading: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    units_consumed: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class StockAdjustment(TenantMixin, Base):
    __tablename__ = "stock_adjustments"
    adj_date: Mapped[date] = mapped_column(Date, index=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), index=True)
    stockyard_id: Mapped[str] = mapped_column(ForeignKey("stockyards.id"), index=True)
    qty_diff_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))  # + or -
    reason: Mapped[str] = mapped_column(String(300))
    requested_by: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|approved|rejected
    approved_by: Mapped[Optional[str]] = mapped_column(String(36))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    decision_note: Mapped[Optional[str]] = mapped_column(String(300))


class FuelTank(TenantMixin, Base):
    __tablename__ = "fuel_tanks"
    name: Mapped[str] = mapped_column(String(100))
    fuel_type: Mapped[str] = mapped_column(String(20), default="diesel")
    capacity_litres: Mapped[float] = mapped_column(Numeric(12, 2), default=10000)
    current_stock_litres: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    low_level_litres: Mapped[float] = mapped_column(Numeric(12, 2), default=1000)
    status: Mapped[str] = mapped_column(String(10), default="active")


class FuelPurchase(TenantMixin, Base):
    __tablename__ = "fuel_purchases"
    tank_id: Mapped[str] = mapped_column(ForeignKey("fuel_tanks.id"), index=True)
    purchase_date: Mapped[date] = mapped_column(Date, index=True)
    supplier_name: Mapped[Optional[str]] = mapped_column(String(150))
    invoice_no: Mapped[Optional[str]] = mapped_column(String(60))
    litres: Mapped[float] = mapped_column(Numeric(12, 2))
    rate_per_litre: Mapped[float] = mapped_column(Numeric(10, 2))
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted", index=True)  # posted|cancelled
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class FuelIssue(TenantMixin, Base):
    __tablename__ = "fuel_issues"
    tank_id: Mapped[str] = mapped_column(ForeignKey("fuel_tanks.id"), index=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    vehicle_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vehicles.id"), index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(ForeignKey("equipment.id"), index=True)
    litres: Mapped[float] = mapped_column(Numeric(10, 2))
    meter_reading: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))      # km or hour meter
    prev_meter_reading: Mapped[Optional[float]] = mapped_column(Numeric(12, 2))
    efficiency_value: Mapped[Optional[float]] = mapped_column(Numeric(10, 2))   # km/L (vehicle) or L/hr (equipment)
    efficiency_unit: Mapped[Optional[str]] = mapped_column(String(10))          # km/L | L/hr
    is_abnormal: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    abnormal_reason: Mapped[Optional[str]] = mapped_column(String(200))
    issued_by: Mapped[Optional[str]] = mapped_column(String(36))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted", index=True)  # posted|cancelled
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(300))
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(36))
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


# ----------------------------------------- Phase 4: Maintenance, Payroll, Accounts
class ServiceSchedule(TenantMixin, Base):
    __tablename__ = "service_schedules"
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipment.id"), index=True)
    service_name: Mapped[str] = mapped_column(String(120))
    interval_hours: Mapped[float] = mapped_column(Numeric(10, 2))
    last_service_hours: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    next_service_hours: Mapped[float] = mapped_column(Numeric(12, 2))
    last_service_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")


class MaintenanceTicket(TenantMixin, Base):
    __tablename__ = "maintenance_tickets"
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipment.id"), index=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    issue_type: Mapped[str] = mapped_column(String(20), default="breakdown")   # breakdown|scheduled|preventive
    description: Mapped[str] = mapped_column(String(300))
    downtime_hours: Mapped[float] = mapped_column(Numeric(8, 2), default=0)
    labour_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    parts_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    total_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(15), default="open", index=True)  # open|in_progress|closed
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class SparePart(TenantMixin, Base):
    __tablename__ = "spare_parts"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(30), default="other")  # liner|jaw_plate|screen|belt|bearing|filter|other
    unit: Mapped[str] = mapped_column(String(15), default="nos")
    current_stock: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    min_stock: Mapped[float] = mapped_column(Numeric(12, 2), default=2)
    unit_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(10), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class SpareIssue(TenantMixin, Base):
    __tablename__ = "spare_issues"
    spare_part_id: Mapped[str] = mapped_column(ForeignKey("spare_parts.id"), index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(ForeignKey("equipment.id"), index=True)
    maintenance_ticket_id: Mapped[Optional[str]] = mapped_column(ForeignKey("maintenance_tickets.id"), index=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    qty: Mapped[float] = mapped_column(Numeric(10, 2))
    unit_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    total_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    issued_by: Mapped[Optional[str]] = mapped_column(String(36))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted")


class Employee(TenantMixin, Base):
    __tablename__ = "employees"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    role_title: Mapped[str] = mapped_column(String(60), default="Worker")
    wage_type: Mapped[str] = mapped_column(String(15), default="daily")  # daily|monthly|per_trip
    wage_rate: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(10), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class AttendanceLog(TenantMixin, Base):
    __tablename__ = "attendance_logs"
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    att_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(12), default="present")    # present|absent|half_day|leave
    source: Mapped[str] = mapped_column(String(15), default="manual")     # manual|biometric
    trips_count: Mapped[int] = mapped_column(Integer, default=0)
    overtime_hours: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    remarks: Mapped[Optional[str]] = mapped_column(String(200))
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "att_date"),)


class EmployeeAdvance(TenantMixin, Base):
    __tablename__ = "employee_advances"
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    adv_date: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    reason: Mapped[Optional[str]] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), default="posted")     # posted|recovered|cancelled


class Payslip(TenantMixin, Base):
    __tablename__ = "payslips"
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    period_month: Mapped[str] = mapped_column(String(7), index=True)      # YYYY-MM
    days_worked: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    trips_count: Mapped[int] = mapped_column(Integer, default=0)
    gross_wage: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    advance_deduction: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    other_deduction: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    net_pay: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(12), default="draft")      # draft|paid|cancelled
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    payment_mode: Mapped[Optional[str]] = mapped_column(String(15))
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "period_month"),)


class ExpenseCategory(TenantMixin, Base):
    __tablename__ = "expense_categories"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(80))
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Expense(TenantMixin, Base):
    __tablename__ = "expenses"
    category_id: Mapped[str] = mapped_column(ForeignKey("expense_categories.id"), index=True)
    exp_date: Mapped[date] = mapped_column(Date, index=True)
    vendor_name: Mapped[Optional[str]] = mapped_column(String(150))
    reference: Mapped[Optional[str]] = mapped_column(String(80))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    payment_mode: Mapped[str] = mapped_column(String(15), default="cash")
    remarks: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="posted")


# ----------------------------------------- Phase 5: Mining, Blasting, Compliance
class BlastLog(TenantMixin, Base):
    __tablename__ = "blast_logs"
    blast_date: Mapped[date] = mapped_column(Date, index=True)
    holes_count: Mapped[int] = mapped_column(Integer)
    depth_m: Mapped[float] = mapped_column(Numeric(8, 2))
    explosive_type: Mapped[str] = mapped_column(String(60))
    qty_kg: Mapped[float] = mapped_column(Numeric(10, 2))
    blaster_name: Mapped[str] = mapped_column(String(120))
    licence_no: Mapped[str] = mapped_column(String(60))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class ExplosiveStock(TenantMixin, Base):
    __tablename__ = "explosive_stock"
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    explosive_type: Mapped[str] = mapped_column(String(60))
    txn_type: Mapped[str] = mapped_column(String(15))                     # received|issued|used|returned
    qty_kg: Mapped[float] = mapped_column(Numeric(10, 2))
    reference: Mapped[Optional[str]] = mapped_column(String(80))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class ExcavationLog(TenantMixin, Base):
    __tablename__ = "excavation_logs"
    log_date: Mapped[date] = mapped_column(Date, index=True)
    overburden_m3: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    mineral_tonnes: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    bench_location: Mapped[Optional[str]] = mapped_column(String(80))
    remarks: Mapped[Optional[str]] = mapped_column(String(300))


class Permit(TenantMixin, Base):
    __tablename__ = "permits"
    permit_no: Mapped[str] = mapped_column(String(60))
    permit_type: Mapped[str] = mapped_column(String(20), default="dispatch")  # mining|dispatch|transit
    material_id: Mapped[Optional[str]] = mapped_column(ForeignKey("materials.id"))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date, index=True)
    quantity_allowed_tonnes: Mapped[float] = mapped_column(Numeric(12, 3))
    quantity_used_tonnes: Mapped[float] = mapped_column(Numeric(12, 3), default=0)
    status: Mapped[str] = mapped_column(String(12), default="active")         # active|exhausted|expired|cancelled
    __table_args__ = (UniqueConstraint("tenant_id", "permit_no"),)


class RoyaltyRate(TenantMixin, Base):
    __tablename__ = "royalty_rates"
    material_id: Mapped[str] = mapped_column(ForeignKey("materials.id"), index=True)
    rate_per_tonne: Mapped[float] = mapped_column(Numeric(10, 2))
    effective_from: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")


class LeaseLicence(TenantMixin, Base):
    __tablename__ = "leases_licences"
    licence_type: Mapped[str] = mapped_column(String(40))  # quarry_lease|crusher_consent|explosive_licence|weighbridge_stamping|pcb
    licence_no: Mapped[str] = mapped_column(String(60))
    issuing_authority: Mapped[Optional[str]] = mapped_column(String(120))
    valid_from: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date, index=True)
    reminder_days: Mapped[int] = mapped_column(Integer, default=30)
    status: Mapped[str] = mapped_column(String(12), default="active")


SYNCED_TABLES = {
    "users", "user_roles", "settings", "customers", "vehicles", "drivers", "materials",
    "rate_cards", "rate_card_items", "destinations", "stockyards", "weighments",
    "weighment_photos", "ticket_correction_requests", "ticket_print_log", "audit_logs",
    "quotations", "quotation_items", "delivery_challans", "invoices", "invoice_items",
    "payments", "payment_allocations", "notification_logs",
    "equipment", "stock_ledger", "production_entries", "production_outputs",
    "downtime_logs", "electricity_readings", "stock_adjustments",
    "fuel_tanks", "fuel_purchases", "fuel_issues",
    "service_schedules", "maintenance_tickets", "spare_parts", "spare_issues",
    "employees", "attendance_logs", "employee_advances", "payslips",
    "expense_categories", "expenses",
    "blast_logs", "explosive_stock", "excavation_logs", "permits", "royalty_rates", "leases_licences",
}
