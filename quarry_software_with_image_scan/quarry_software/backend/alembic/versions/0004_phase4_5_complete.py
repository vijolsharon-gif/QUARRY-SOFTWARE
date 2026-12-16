"""phase4 and phase5 complete schema

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def _tenant_cols():
    return [
        sa.Column('tenant_id', sa.String(length=36), nullable=False),
        sa.Column('site_id', sa.String(length=36), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(length=36), nullable=True),
        sa.Column('device_id', sa.String(length=64), nullable=False),
        sa.Column('sync_status', sa.String(length=10), nullable=False),
    ]


def _tenant_fks():
    return [
        sa.ForeignKeyConstraint(['site_id'], ['sites.id']),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id']),
    ]


def _common_indexes(table: str):
    with op.batch_alter_table(table, schema=None) as batch_op:
        batch_op.create_index(batch_op.f(f'ix_{table}_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f(f'ix_{table}_sync_status'), ['sync_status'], unique=False)
        batch_op.create_index(batch_op.f(f'ix_{table}_tenant_id'), ['tenant_id'], unique=False)
        batch_op.create_index(batch_op.f(f'ix_{table}_updated_at'), ['updated_at'], unique=False)


def upgrade() -> None:
    op.create_table(
        'service_schedules',
        sa.Column('equipment_id', sa.String(length=36), nullable=False),
        sa.Column('service_name', sa.String(length=120), nullable=False),
        sa.Column('interval_hours', sa.Numeric(10, 2), nullable=False),
        sa.Column('last_service_hours', sa.Numeric(12, 2), nullable=False),
        sa.Column('next_service_hours', sa.Numeric(12, 2), nullable=False),
        sa.Column('last_service_date', sa.Date(), nullable=True),
        sa.Column('status', sa.String(10), nullable=False),
        *_tenant_cols(), sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('service_schedules')

    op.create_table(
        'maintenance_tickets',
        sa.Column('equipment_id', sa.String(length=36), nullable=False),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('issue_type', sa.String(20), nullable=False),
        sa.Column('description', sa.String(300), nullable=False),
        sa.Column('downtime_hours', sa.Numeric(8, 2), nullable=False),
        sa.Column('labour_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('parts_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('total_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(15), nullable=False),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('remarks', sa.String(300), nullable=True),
        *_tenant_cols(), sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('maintenance_tickets')

    op.create_table(
        'spare_parts',
        sa.Column('code', sa.String(30), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('category', sa.String(30), nullable=False),
        sa.Column('unit', sa.String(15), nullable=False),
        sa.Column('current_stock', sa.Numeric(12, 2), nullable=False),
        sa.Column('min_stock', sa.Numeric(12, 2), nullable=False),
        sa.Column('unit_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(10), nullable=False),
        *_tenant_cols(), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'code'),
    )
    _common_indexes('spare_parts')

    op.create_table(
        'spare_issues',
        sa.Column('spare_part_id', sa.String(length=36), nullable=False),
        sa.Column('equipment_id', sa.String(length=36), nullable=True),
        sa.Column('maintenance_ticket_id', sa.String(length=36), nullable=True),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('qty', sa.Numeric(10, 2), nullable=False),
        sa.Column('unit_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('total_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('issued_by', sa.String(36), nullable=True),
        sa.Column('remarks', sa.String(300), nullable=True),
        sa.Column('status', sa.String(12), nullable=False),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['spare_part_id'], ['spare_parts.id']),
        sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id']),
        sa.ForeignKeyConstraint(['maintenance_ticket_id'], ['maintenance_tickets.id']),
        *_tenant_fks(), sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('spare_issues')

    op.create_table(
        'employees',
        sa.Column('code', sa.String(30), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('phone', sa.String(20), nullable=True),
        sa.Column('role_title', sa.String(60), nullable=False),
        sa.Column('wage_type', sa.String(15), nullable=False),
        sa.Column('wage_rate', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(10), nullable=False),
        *_tenant_cols(), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'code'),
    )
    _common_indexes('employees')

    op.create_table(
        'attendance_logs',
        sa.Column('employee_id', sa.String(length=36), nullable=False),
        sa.Column('att_date', sa.Date(), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('source', sa.String(15), nullable=False),
        sa.Column('trips_count', sa.Integer(), nullable=False),
        sa.Column('overtime_hours', sa.Numeric(6, 2), nullable=False),
        sa.Column('remarks', sa.String(200), nullable=True),
        *_tenant_cols(), sa.ForeignKeyConstraint(['employee_id'], ['employees.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'employee_id', 'att_date'),
    )
    _common_indexes('attendance_logs')

    op.create_table(
        'employee_advances',
        sa.Column('employee_id', sa.String(length=36), nullable=False),
        sa.Column('adv_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('reason', sa.String(200), nullable=True),
        sa.Column('status', sa.String(12), nullable=False),
        *_tenant_cols(), sa.ForeignKeyConstraint(['employee_id'], ['employees.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('employee_advances')

    op.create_table(
        'payslips',
        sa.Column('employee_id', sa.String(length=36), nullable=False),
        sa.Column('period_month', sa.String(7), nullable=False),
        sa.Column('days_worked', sa.Numeric(6, 2), nullable=False),
        sa.Column('trips_count', sa.Integer(), nullable=False),
        sa.Column('gross_wage', sa.Numeric(12, 2), nullable=False),
        sa.Column('advance_deduction', sa.Numeric(12, 2), nullable=False),
        sa.Column('other_deduction', sa.Numeric(12, 2), nullable=False),
        sa.Column('net_pay', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('paid_at', sa.DateTime(), nullable=True),
        sa.Column('payment_mode', sa.String(15), nullable=True),
        *_tenant_cols(), sa.ForeignKeyConstraint(['employee_id'], ['employees.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'employee_id', 'period_month'),
    )
    _common_indexes('payslips')

    op.create_table(
        'expense_categories',
        sa.Column('code', sa.String(30), nullable=False),
        sa.Column('name', sa.String(80), nullable=False),
        *_tenant_cols(), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'code'),
    )
    _common_indexes('expense_categories')

    op.create_table(
        'expenses',
        sa.Column('category_id', sa.String(length=36), nullable=False),
        sa.Column('exp_date', sa.Date(), nullable=False),
        sa.Column('vendor_name', sa.String(150), nullable=True),
        sa.Column('reference', sa.String(80), nullable=True),
        sa.Column('amount', sa.Numeric(14, 2), nullable=False),
        sa.Column('payment_mode', sa.String(15), nullable=False),
        sa.Column('remarks', sa.String(300), nullable=True),
        sa.Column('status', sa.String(12), nullable=False),
        *_tenant_cols(), sa.ForeignKeyConstraint(['category_id'], ['expense_categories.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('expenses')

    op.create_table(
        'blast_logs',
        sa.Column('blast_date', sa.Date(), nullable=False),
        sa.Column('holes_count', sa.Integer(), nullable=False),
        sa.Column('depth_m', sa.Numeric(8, 2), nullable=False),
        sa.Column('explosive_type', sa.String(60), nullable=False),
        sa.Column('qty_kg', sa.Numeric(10, 2), nullable=False),
        sa.Column('blaster_name', sa.String(120), nullable=False),
        sa.Column('licence_no', sa.String(60), nullable=False),
        sa.Column('remarks', sa.String(300), nullable=True),
        *_tenant_cols(), *_tenant_fks(), sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('blast_logs')

    op.create_table(
        'explosive_stock',
        sa.Column('txn_date', sa.Date(), nullable=False),
        sa.Column('explosive_type', sa.String(60), nullable=False),
        sa.Column('txn_type', sa.String(15), nullable=False),
        sa.Column('qty_kg', sa.Numeric(10, 2), nullable=False),
        sa.Column('reference', sa.String(80), nullable=True),
        sa.Column('remarks', sa.String(300), nullable=True),
        *_tenant_cols(), *_tenant_fks(), sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('explosive_stock')

    op.create_table(
        'excavation_logs',
        sa.Column('log_date', sa.Date(), nullable=False),
        sa.Column('overburden_m3', sa.Numeric(12, 2), nullable=False),
        sa.Column('mineral_tonnes', sa.Numeric(12, 3), nullable=False),
        sa.Column('bench_location', sa.String(80), nullable=True),
        sa.Column('remarks', sa.String(300), nullable=True),
        *_tenant_cols(), *_tenant_fks(), sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('excavation_logs')

    op.create_table(
        'permits',
        sa.Column('permit_no', sa.String(60), nullable=False),
        sa.Column('permit_type', sa.String(20), nullable=False),
        sa.Column('material_id', sa.String(length=36), nullable=True),
        sa.Column('valid_from', sa.Date(), nullable=False),
        sa.Column('valid_to', sa.Date(), nullable=False),
        sa.Column('quantity_allowed_tonnes', sa.Numeric(12, 3), nullable=False),
        sa.Column('quantity_used_tonnes', sa.Numeric(12, 3), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        *_tenant_cols(), sa.ForeignKeyConstraint(['material_id'], ['materials.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('tenant_id', 'permit_no'),
    )
    _common_indexes('permits')

    op.create_table(
        'royalty_rates',
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('rate_per_tonne', sa.Numeric(10, 2), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('status', sa.String(10), nullable=False),
        *_tenant_cols(), sa.ForeignKeyConstraint(['material_id'], ['materials.id']), *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('royalty_rates')

    op.create_table(
        'leases_licences',
        sa.Column('licence_type', sa.String(40), nullable=False),
        sa.Column('licence_no', sa.String(60), nullable=False),
        sa.Column('issuing_authority', sa.String(120), nullable=True),
        sa.Column('valid_from', sa.Date(), nullable=False),
        sa.Column('expiry_date', sa.Date(), nullable=False),
        sa.Column('reminder_days', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        *_tenant_cols(), *_tenant_fks(), sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('leases_licences')


def downgrade() -> None:
    for t in (
        'leases_licences', 'royalty_rates', 'permits', 'excavation_logs', 'explosive_stock', 'blast_logs',
        'expenses', 'expense_categories', 'payslips', 'employee_advances', 'attendance_logs', 'employees',
        'spare_issues', 'spare_parts', 'maintenance_tickets', 'service_schedules',
    ):
        op.drop_table(t)
