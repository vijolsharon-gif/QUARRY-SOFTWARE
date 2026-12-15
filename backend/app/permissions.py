PERMISSIONS = {
    "master.read": "View masters",
    "master.write": "Create/edit masters and rates",
    "master.quick_add": "Quick-add vehicles and drivers at the weighbridge",
    "weighment.read": "View tickets",
    "weighment.create": "Create tickets and capture weights",
    "weighment.print": "Print / reprint tickets",
    "weighment.request_correction": "Request ticket correction or cancellation",
    "weighment.approve": "Approve/reject corrections, cancel tickets",
    "weighment.manual": "Authorise manual weights (PIN)",
    "billing.read": "View quotations, challans, invoices, payments, ledger",
    "billing.write": "Create quotations, challans, invoices, record payments",
    "billing.approve": "Cancel invoices/payments and override credit limits",
    "excel.manage": "Sync, download, and import Excel workbooks",
    "notify.send": "Send WhatsApp/SMS notifications",
    "stock.read": "View stock, production, downtime, electricity",
    "stock.write": "Enter production, downtime, electricity, stock transfers/adjustments",
    "stock.approve": "Approve stock adjustments and cancel production entries",
    "fuel.read": "View fuel tanks, purchases, issues, and efficiency",
    "fuel.write": "Record fuel purchases, issues, and equipment/tanks",
    "fuel.approve": "Cancel fuel purchases or issues",
    "maintenance.read": "View service schedules, breakdowns, and spares",
    "maintenance.write": "Create maintenance tickets, spare parts, and issues",
    "payroll.read": "View employees, attendance, and payslips",
    "payroll.write": "Record attendance, advances, and generate payslips",
    "accounts.read": "View expenses and profit-per-tonne reports",
    "accounts.write": "Record expenses and manage categories",
    "compliance.read": "View permits, royalty, blasting, and licences",
    "compliance.write": "Manage permits, blasting, excavation, and Tally export",
    "report.view": "View and export reports",
    "audit.view": "View audit log",
    "user.manage": "Manage users",
    "settings.manage": "Manage settings",
    "sync.manage": "Run and monitor sync",
}

_ALL = list(PERMISSIONS)
ROLES = {
    "owner": ("Owner/Admin", _ALL),
    "manager": ("Manager", [p for p in _ALL if p not in ("user.manage", "settings.manage")]),
    "operator": ("Weighbridge Operator", [
        "master.read", "master.quick_add", "weighment.read", "weighment.create",
        "weighment.print", "weighment.request_correction"]),
    "accountant": ("Accountant", [
        "master.read", "master.write", "weighment.read", "billing.read", "billing.write",
        "stock.read", "fuel.read", "accounts.read", "accounts.write", "payroll.read", "payroll.write",
        "compliance.read", "excel.manage", "notify.send", "report.view"]),
    "store": ("Store/Fuel In-charge", [
        "master.read", "stock.read", "fuel.read", "fuel.write", "maintenance.read", "maintenance.write"]),
    "supervisor": ("Supervisor", [
        "master.read", "weighment.read", "stock.read", "stock.write",
        "payroll.read", "payroll.write", "compliance.read", "compliance.write", "report.view"]),
}
