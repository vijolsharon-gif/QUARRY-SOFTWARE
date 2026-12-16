"""Seed roles/permissions and an optional demo tenant.  python -m app.seed [--demo]"""
import argparse

from sqlalchemy import select

from .db import SessionLocal
from .models import (Customer, Destination, Device, Driver, Employee, Equipment, ExpenseCategory, FuelTank,
                     LeaseLicence, Material, Permission, Permit, RateCard, RateCardItem, Role, RolePermission,
                     RoyaltyRate, Setting, Site, SparePart, StockLedger, Stockyard, Tenant, User, UserRole,
                     Vehicle, det_id, utcnow)
from .config import settings
from .permissions import PERMISSIONS, ROLES
from .security import hash_secret
from datetime import date, timedelta

MATERIALS = [("40MM", "40mm Metal", "40 மிமீ ஜல்லி", "2517"), ("20MM", "20mm Metal", "20 மிமீ ஜல்லி", "2517"),
             ("12MM", "12mm Metal", "12 மிமீ ஜல்லி", "2517"), ("6MM", "6mm Chips", "6 மிமீ சிப்ஸ்", "2517"),
             ("DUST", "Crusher Dust", "கிரஷர் தூசி", "2517"), ("MSAND", "M-Sand", "எம்-சாண்ட்", "2505"),
             ("GSB", "GSB", "ஜி.எஸ்.பி", "2517"), ("WMM", "Wet Mix", "வெட் மிக்ஸ்", "2517"),
             ("BLDR", "Boulders", "பாறைகள்", "2516")]


def seed_core(db):
    for code, desc in PERMISSIONS.items():
        if not db.get(Permission, det_id("perm", code)):
            db.add(Permission(id=det_id("perm", code), code=code, description=desc))
    for rcode, (name, perms) in ROLES.items():
        if not db.get(Role, det_id("role", rcode)):
            db.add(Role(id=det_id("role", rcode), code=rcode, name=name))
        db.flush()
        for p in perms:
            rid, pid = det_id("role", rcode), det_id("perm", p)
            if not db.execute(select(RolePermission.id).where(RolePermission.role_id == rid,
                                                              RolePermission.permission_id == pid)).first():
                db.add(RolePermission(role_id=rid, permission_id=pid))
    db.commit()


def seed_tenant(db, code="DEMO", name="Demo Blue Metals", site_code="QRY1", site_name="Main Quarry & Crusher",
                demo_data=True, passwords=None):
    seed_core(db)
    tid, sid = det_id("tenant", code), det_id("site", f"{code}.{site_code}")
    if db.get(Tenant, tid):
        return tid, sid
    db.add(Tenant(id=tid, name=name, code=code)); db.flush()
    db.add(Site(id=sid, tenant_id=tid, name=site_name, code=site_code)); db.flush()
    pw = passwords or {"owner": "Owner@123", "manager": "Manager@123", "operator": "Operator@123",
                       "accountant": "Account@123", "store": "Store@1234", "supervisor": "Super@1234"}
    pins = {"owner": "9999", "manager": "1234"}
    for role, pwd in pw.items():
        uid_ = det_id("user", f"{code}.{role}")
        db.add(User(id=uid_, tenant_id=tid, site_id=None if role == "owner" else sid, username=role,
                    full_name=role.title(), password_hash=hash_secret(pwd),
                    pin_hash=hash_secret(pins[role]) if role in pins else None))
        db.flush()
        db.add(UserRole(id=det_id("ur", f"{code}.{role}"), tenant_id=tid, user_id=uid_, role_id=det_id("role", role)))
    db.add(Device(id=det_id("device", f"{code}.{settings.device_id}"), tenant_id=tid, site_id=sid, code=settings.device_id,
                  name="Weighbridge PC 1"))
    for k, v in {"ticket.template": "thermal80", "tare.expiry_days": 30,
                 "ticket.header": [name, site_name, "WEIGHMENT TICKET"],
                 "alert.max_trips_per_vehicle_day": 6,
                 "billing.company_gstin": "33AAACD1234E1Z5",
                 "billing.company_state_code": "33",
                 "billing.company_address": "Tirunelveli, Tamil Nadu",
                 "billing.round_off": True}.items():
        db.add(Setting(id=det_id("setting", f"{code}.{k}"), tenant_id=tid, site_id=None, key=k, value={"v": v}))
    if demo_data:
        mats = {}
        for c, n, ta, hsn in MATERIALS:
            m = Material(id=det_id("mat", f"{code}.{c}"), tenant_id=tid, site_id=sid, code=c, name=n, name_ta=ta,
                         hsn_code=hsn, tax_rate=5)
            db.add(m); mats[c] = m
        db.flush()
        cust = [Customer(id=det_id("cust", f"{code}.{i}"), tenant_id=tid, site_id=sid, name=n, phone=ph, type=t,
                         credit_limit=cl, credit_days=15 if t == "credit" else 0)
                for i, (n, ph, t, cl) in enumerate([("Cash Customer", None, "cash", 0),
                                                    ("Sri Murugan Constructions", "9840000001", "credit", 500000),
                                                    ("Kumar Ready Mix", "9840000002", "credit", 1000000)])]
        db.add_all(cust)
        db.add_all([Vehicle(id=det_id("veh", f"{code}.{n}"), tenant_id=tid, site_id=sid, number=n, type="Tipper",
                            capacity_kg=cap) for n, cap in (("TN72AB1234", 20000), ("TN72CD5678", 25000), ("TN76XY9012", 16000))])
        db.add_all([Driver(id=det_id("drv", f"{code}.{n}"), tenant_id=tid, site_id=sid, name=n)
                    for n in ("Murugan", "Selvam", "Ramesh")])
        db.add_all([Destination(id=det_id("dst", f"{code}.{n}"), tenant_id=tid, site_id=sid, name=n)
                    for n in ("Tirunelveli", "Nagercoil", "Tenkasi")])
        yard = Stockyard(id=det_id("yard", f"{code}.A"), tenant_id=tid, site_id=sid, name="Yard A")
        db.add(yard); db.flush()
        db.add_all([
            Equipment(id=det_id("eq", f"{code}.CR1"), tenant_id=tid, site_id=sid, code="CR-01",
                      name="Primary Jaw Crusher", kind="crusher", hour_meter=1200, normal_lph=18),
            Equipment(id=det_id("eq", f"{code}.SC1"), tenant_id=tid, site_id=sid, code="SC-01",
                      name="3-Deck Vibrating Screen", kind="screen", hour_meter=1200, normal_lph=8),
            Equipment(id=det_id("eq", f"{code}.EX1"), tenant_id=tid, site_id=sid, code="EX-01",
                      name="Hitachi EX200 Excavator", kind="excavator", hour_meter=2500, normal_lph=16),
            Equipment(id=det_id("eq", f"{code}.LD1"), tenant_id=tid, site_id=sid, code="LD-01",
                      name="Wheel Loader", kind="loader", hour_meter=1800, normal_lph=12),
        ])
        db.add(FuelTank(id=det_id("tank", f"{code}.MAIN"), tenant_id=tid, site_id=sid,
                        name="Main Diesel Tank", fuel_type="diesel", capacity_litres=10000,
                        current_stock_litres=5000, low_level_litres=1000))
        for c in ("40MM", "20MM", "12MM", "6MM", "DUST", "MSAND"):
            db.add(StockLedger(id=det_id("openstk", f"{code}.{c}"), tenant_id=tid, site_id=sid,
                               material_id=mats[c].id, stockyard_id=yard.id, txn_type="opening",
                               qty_tonnes=500, txn_date=date.today() - timedelta(days=1),
                               remarks="Demo opening stock"))
        db.add_all([
            SparePart(id=det_id("sp", f"{code}.JAW"), tenant_id=tid, site_id=sid, code="SP-JAW-01",
                      name="Primary Jaw Plate Set", category="jaw_plate", unit="set", current_stock=4, min_stock=2, unit_cost=35000),
            SparePart(id=det_id("sp", f"{code}.BELT"), tenant_id=tid, site_id=sid, code="SP-BELT-01",
                      name="Conveyor Belt 800mm", category="belt", unit="mtr", current_stock=50, min_stock=20, unit_cost=1200),
        ])
        db.add_all([
            Employee(id=det_id("emp", f"{code}.1"), tenant_id=tid, site_id=sid, code="EMP-01",
                     name="Karthik", phone="9840010001", role_title="Crusher Operator", wage_type="daily", wage_rate=900),
            Employee(id=det_id("emp", f"{code}.2"), tenant_id=tid, site_id=sid, code="EMP-02",
                     name="Senthil", phone="9840010002", role_title="Tipper Driver", wage_type="per_trip", wage_rate=250),
        ])
        for ec, en in (("ROYALTY", "Royalty"), ("TRANSPORT", "Transport"), ("ELECTRICITY", "Electricity"),
                       ("SPARES", "Spares"), ("LABOUR", "Labour"), ("FUEL", "Fuel"),
                       ("EXPLOSIVES", "Explosives"), ("ADMIN", "Admin")):
            db.add(ExpenseCategory(id=det_id("expcat", f"{code}.{ec}"), tenant_id=tid, site_id=sid, code=ec, name=en))
        db.add(Permit(id=det_id("perm", f"{code}.1"), tenant_id=tid, site_id=sid, permit_no=f"TN-{site_code}-2026-001",
                      permit_type="dispatch", valid_from=date.today() - timedelta(days=30),
                      valid_to=date.today() + timedelta(days=180), quantity_allowed_tonnes=10000))
        for c in ("40MM", "20MM", "12MM", "6MM", "DUST", "MSAND"):
            db.add(RoyaltyRate(id=det_id("roy", f"{code}.{c}"), tenant_id=tid, site_id=sid,
                               material_id=mats[c].id, rate_per_tonne=60, effective_from=date.today() - timedelta(days=30)))
        db.add(LeaseLicence(id=det_id("lic", f"{code}.QL"), tenant_id=tid, site_id=sid,
                            licence_type="quarry_lease", licence_no="QL-TVL-2024-09",
                            issuing_authority="Dept of Geology & Mining, TN",
                            valid_from=date.today() - timedelta(days=365),
                            expiry_date=date.today() + timedelta(days=20), reminder_days=30))
        card = RateCard(id=det_id("rc", code), tenant_id=tid, site_id=sid, name="Standard Rates")
        db.add(card); db.flush()
        for c, rate in (("40MM", 750), ("20MM", 800), ("12MM", 850), ("6MM", 900), ("DUST", 550), ("MSAND", 1100),
                        ("GSB", 600), ("WMM", 650), ("BLDR", 500)):
            db.add(RateCardItem(id=det_id("rci", f"{code}.{c}"), tenant_id=tid, site_id=sid, rate_card_id=card.id,
                                material_id=mats[c].id, rate=rate, effective_from=date.today() - timedelta(days=1)))
    db.commit()
    return tid, sid


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="DEMO"); ap.add_argument("--name", default="Demo Blue Metals")
    ap.add_argument("--site-code", default="QRY1"); ap.add_argument("--site-name", default="Main Quarry & Crusher")
    ap.add_argument("--no-demo-data", action="store_true")
    a = ap.parse_args()
    with SessionLocal() as s:
        seed_tenant(s, a.code, a.name, a.site_code, a.site_name, demo_data=not a.no_demo_data)
    print(f"Seeded tenant {a.code}. DEMO LOGINS ONLY: owner/Owner@123, manager/Manager@123 (PIN 1234), "
          f"operator/Operator@123 - change passwords before production.")
