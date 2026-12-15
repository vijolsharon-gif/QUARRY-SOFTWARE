import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


def norm_vehicle(n: str) -> str:
    return re.sub(r"[\s\-]", "", n).upper()


class LoginIn(BaseModel):
    tenant_code: str
    username: str
    password: str


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    full_name: str
    password: str = Field(min_length=8)
    pin: Optional[str] = Field(default=None, pattern=r"^\d{4,8}$")
    role: Literal["owner", "manager", "operator", "accountant", "store", "supervisor"]
    site_id: Optional[str] = None
    language: Literal["en", "ta"] = "en"


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8)
    pin: Optional[str] = Field(default=None, pattern=r"^\d{4,8}$")
    is_active: Optional[bool] = None
    language: Optional[Literal["en", "ta"]] = None
    role: Optional[Literal["owner", "manager", "operator", "accountant", "store", "supervisor"]] = None


class CustomerIn(BaseModel):
    name: str
    phone: Optional[str] = None
    gstin: Optional[str] = Field(default=None, pattern=r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
    address: Optional[str] = None
    credit_limit: float = 0
    credit_days: int = 0
    type: Literal["cash", "credit"] = "cash"
    status: Literal["active", "inactive"] = "active"


class CustomerUpd(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    gstin: Optional[str] = Field(default=None, pattern=r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
    address: Optional[str] = None
    credit_limit: Optional[float] = None
    credit_days: Optional[int] = None
    type: Optional[Literal["cash", "credit"]] = None
    status: Optional[Literal["active", "inactive"]] = None


class VehicleIn(BaseModel):
    number: str
    type: Optional[str] = None
    owner_name: Optional[str] = None
    default_tare_weight: Optional[int] = Field(default=None, ge=0)
    capacity_kg: Optional[int] = Field(default=None, ge=0)
    status: Literal["active", "inactive"] = "active"

    @field_validator("number")
    @classmethod
    def _n(cls, v):
        v = norm_vehicle(v)
        if len(v) < 6:
            raise ValueError("vehicle number too short")
        return v


class VehicleUpd(BaseModel):
    type: Optional[str] = None
    owner_name: Optional[str] = None
    default_tare_weight: Optional[int] = Field(default=None, ge=0)
    capacity_kg: Optional[int] = Field(default=None, ge=0)
    status: Optional[Literal["active", "inactive"]] = None


class DriverIn(BaseModel):
    name: str
    phone: Optional[str] = None
    licence_no: Optional[str] = None
    status: Literal["active", "inactive"] = "active"


class DriverUpd(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    licence_no: Optional[str] = None
    status: Optional[Literal["active", "inactive"]] = None


class MaterialIn(BaseModel):
    code: str
    name: str
    name_ta: Optional[str] = None
    hsn_code: Optional[str] = None
    unit: str = "tonne"
    tax_rate: float = 5
    status: Literal["active", "inactive"] = "active"


class MaterialUpd(BaseModel):
    name: Optional[str] = None
    name_ta: Optional[str] = None
    hsn_code: Optional[str] = None
    tax_rate: Optional[float] = None
    status: Optional[Literal["active", "inactive"]] = None


class NameIn(BaseModel):
    name: str
    status: Literal["active", "inactive"] = "active"


class NameUpd(BaseModel):
    name: Optional[str] = None
    status: Optional[Literal["active", "inactive"]] = None


class RateItemIn(BaseModel):
    material_id: str
    rate: float = Field(gt=0)
    effective_from: date
    effective_to: Optional[date] = None


class RateCardIn(BaseModel):
    name: str
    customer_id: Optional[str] = None
    items: list[RateItemIn] = []


class ManualWeight(BaseModel):
    weight: int = Field(gt=0, le=200000)
    reason: str = Field(min_length=3)
    approver_username: str
    manager_pin: str


class CreditOverride(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    approver_username: Optional[str] = None
    manager_pin: Optional[str] = None


class WeighmentCreate(BaseModel):
    vehicle_id: Optional[str] = None
    vehicle_number: Optional[str] = None
    driver_id: Optional[str] = None
    customer_id: Optional[str] = None
    material_id: Optional[str] = None
    destination_id: Optional[str] = None
    stockyard_id: Optional[str] = None
    permit_id: Optional[str] = None
    remarks: Optional[str] = Field(default=None, max_length=300)
    first_stage: Literal["gross", "tare"] = "tare"
    use_stored_tare: bool = False
    manual: Optional[ManualWeight] = None
    credit_override: Optional[CreditOverride] = None


class SecondWeight(BaseModel):
    manual: Optional[ManualWeight] = None
    credit_override: Optional[CreditOverride] = None


class CorrectionIn(BaseModel):
    request_type: Literal["correction", "cancel"] = "correction"
    reason: str = Field(min_length=5, max_length=300)
    proposed_changes: Optional[dict] = None


class DecisionIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=300)


class CancelIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class PrintIn(BaseModel):
    reprint_reason: Optional[str] = Field(default=None, max_length=300)
    format: Optional[Literal["html", "text"]] = None   # default: tenant ticket.template setting


# ------------------------------------------------------------ Phase 2: Billing
class QuotationItemIn(BaseModel):
    material_id: str
    qty_tonnes: float = Field(gt=0)
    rate: Optional[float] = Field(default=None, gt=0)


class QuotationCreate(BaseModel):
    customer_id: str
    quote_date: Optional[date] = None
    valid_until: Optional[date] = None
    supply_type: Optional[Literal["intra", "inter"]] = None
    remarks: Optional[str] = Field(default=None, max_length=300)
    items: list[QuotationItemIn] = Field(min_length=1)


class QuotationStatusIn(BaseModel):
    status: Literal["sent", "accepted", "expired", "cancelled"]
    reason: Optional[str] = Field(default=None, max_length=300)


class ChallanCreate(BaseModel):
    customer_id: str
    weighment_id: Optional[str] = None
    material_id: Optional[str] = None
    qty_tonnes: Optional[float] = Field(default=None, gt=0)
    rate: Optional[float] = Field(default=None, ge=0)
    challan_date: Optional[date] = None
    vehicle_no: Optional[str] = None
    driver_name: Optional[str] = None
    destination_name: Optional[str] = None
    remarks: Optional[str] = Field(default=None, max_length=300)


class InvoiceManualItemIn(BaseModel):
    material_id: str
    qty_tonnes: float = Field(gt=0)
    rate: Optional[float] = Field(default=None, gt=0)
    tax_rate: Optional[float] = Field(default=None, ge=0)


class InvoiceCreate(BaseModel):
    customer_id: str
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    place_of_supply: Optional[str] = None
    supply_type: Optional[Literal["intra", "inter"]] = None
    weighment_ids: list[str] = []
    challan_ids: list[str] = []
    items: list[InvoiceManualItemIn] = []
    rate_overrides: dict[str, float] = {}          # material_id or weighment_id -> rate
    remarks: Optional[str] = Field(default=None, max_length=300)


class EwayBillIn(BaseModel):
    eway_bill_no: str = Field(min_length=6, max_length=30)
    valid_hours: int = Field(default=24, ge=1, le=720)


class PaymentAllocationIn(BaseModel):
    invoice_id: str
    amount: float = Field(gt=0)


class PaymentCreate(BaseModel):
    customer_id: str
    amount: float = Field(gt=0)
    payment_date: Optional[date] = None
    mode: Literal["cash", "upi", "cheque", "bank"] = "cash"
    reference: Optional[str] = Field(default=None, max_length=100)
    remarks: Optional[str] = Field(default=None, max_length=300)
    auto_allocate: bool = True
    allocations: list[PaymentAllocationIn] = []


class NotifyIn(BaseModel):
    channel: Literal["whatsapp", "sms"] = "whatsapp"
    entity_type: Literal["ticket", "invoice", "payment", "reminder"]
    entity_id: str
    recipient: Optional[str] = None
    custom_message: Optional[str] = Field(default=None, max_length=1000)


# ---------------------------------------------- Phase 3: Stock, Production, Fuel
class EquipmentIn(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["crusher", "screen", "conveyor", "excavator", "loader", "tipper", "drill", "dg_set", "other"] = "crusher"
    hour_meter: float = Field(default=0, ge=0)
    normal_lph: Optional[float] = Field(default=None, gt=0)
    status: Literal["active", "inactive"] = "active"


class EquipmentUpd(BaseModel):
    name: Optional[str] = None
    kind: Optional[Literal["crusher", "screen", "conveyor", "excavator", "loader", "tipper", "drill", "dg_set", "other"]] = None
    hour_meter: Optional[float] = Field(default=None, ge=0)
    normal_lph: Optional[float] = Field(default=None, gt=0)
    status: Optional[Literal["active", "inactive"]] = None


class StockOpeningIn(BaseModel):
    material_id: str
    stockyard_id: str
    qty_tonnes: float = Field(ge=0)
    txn_date: Optional[date] = None
    remarks: Optional[str] = Field(default=None, max_length=300)


class StockTransferIn(BaseModel):
    material_id: str
    from_stockyard_id: str
    to_stockyard_id: str
    qty_tonnes: float = Field(gt=0)
    txn_date: Optional[date] = None
    remarks: Optional[str] = Field(default=None, max_length=300)


class StockAdjustmentIn(BaseModel):
    material_id: str
    stockyard_id: str
    qty_diff_tonnes: float = Field(ne=0)
    reason: str = Field(min_length=5, max_length=300)
    adj_date: Optional[date] = None


class ProductionOutputIn(BaseModel):
    material_id: str
    qty_tonnes: float = Field(gt=0)
    stockyard_id: Optional[str] = None


class ProductionCreate(BaseModel):
    prod_date: Optional[date] = None
    shift: str = Field(default="day", max_length=20)
    stockyard_id: str
    raw_material_fed_tonnes: float = Field(gt=0)
    crusher_run_hours: float = Field(default=0, ge=0, le=24)
    remarks: Optional[str] = Field(default=None, max_length=300)
    outputs: list[ProductionOutputIn] = Field(min_length=1)


class DowntimeCreate(BaseModel):
    log_date: Optional[date] = None
    equipment_id: Optional[str] = None
    start_time: str   # ISO datetime
    end_time: str     # ISO datetime
    reason: Literal["breakdown", "power", "no_feed", "maintenance"]
    remarks: Optional[str] = Field(default=None, max_length=300)


class ElectricityCreate(BaseModel):
    reading_date: Optional[date] = None
    meter_name: str = Field(default="Main EB", max_length=60)
    meter_reading: float = Field(ge=0)
    remarks: Optional[str] = Field(default=None, max_length=300)


class FuelTankIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    fuel_type: str = Field(default="diesel", max_length=20)
    capacity_litres: float = Field(gt=0)
    current_stock_litres: float = Field(default=0, ge=0)
    low_level_litres: float = Field(default=500, ge=0)


class FuelPurchaseCreate(BaseModel):
    tank_id: str
    purchase_date: Optional[date] = None
    supplier_name: Optional[str] = Field(default=None, max_length=150)
    invoice_no: Optional[str] = Field(default=None, max_length=60)
    litres: float = Field(gt=0)
    rate_per_litre: float = Field(gt=0)
    remarks: Optional[str] = Field(default=None, max_length=300)


class FuelIssueCreate(BaseModel):
    tank_id: str
    issue_date: Optional[date] = None
    vehicle_id: Optional[str] = None
    equipment_id: Optional[str] = None
    litres: float = Field(gt=0)
    meter_reading: Optional[float] = Field(default=None, ge=0)
    remarks: Optional[str] = Field(default=None, max_length=300)
