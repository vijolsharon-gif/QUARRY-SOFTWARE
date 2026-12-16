"""phase3 stock, production, equipment, fuel

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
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
        'equipment',
        sa.Column('code', sa.String(length=30), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('hour_meter', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('normal_lph', sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        *_tenant_cols(),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'code'),
    )
    _common_indexes('equipment')

    op.create_table(
        'stock_ledger',
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('stockyard_id', sa.String(length=36), nullable=False),
        sa.Column('txn_type', sa.String(length=20), nullable=False),
        sa.Column('qty_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('ref_id', sa.String(length=36), nullable=True),
        sa.Column('txn_date', sa.Date(), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['stockyard_id'], ['stockyards.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('stock_ledger')
    with op.batch_alter_table('stock_ledger', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stock_ledger_material_id'), ['material_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_ledger_stockyard_id'), ['stockyard_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_ledger_txn_date'), ['txn_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_ledger_txn_type'), ['txn_type'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_ledger_ref_id'), ['ref_id'], unique=False)
        batch_op.create_index('ix_stock_ledger_site_date', ['site_id', 'txn_date'], unique=False)
        batch_op.create_index('ix_stock_ledger_mat_yard', ['material_id', 'stockyard_id'], unique=False)

    op.create_table(
        'production_entries',
        sa.Column('prod_date', sa.Date(), nullable=False),
        sa.Column('shift', sa.String(length=20), nullable=False),
        sa.Column('stockyard_id', sa.String(length=36), nullable=False),
        sa.Column('raw_material_fed_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('crusher_run_hours', sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column('total_output_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('yield_pct', sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['stockyard_id'], ['stockyards.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('production_entries')
    with op.batch_alter_table('production_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_production_entries_prod_date'), ['prod_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_production_entries_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_production_entries_stockyard_id'), ['stockyard_id'], unique=False)

    op.create_table(
        'production_outputs',
        sa.Column('production_entry_id', sa.String(length=36), nullable=False),
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('stockyard_id', sa.String(length=36), nullable=False),
        sa.Column('qty_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('yield_pct', sa.Numeric(precision=6, scale=2), nullable=False),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['production_entry_id'], ['production_entries.id']),
        sa.ForeignKeyConstraint(['stockyard_id'], ['stockyards.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('production_outputs')
    with op.batch_alter_table('production_outputs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_production_outputs_material_id'), ['material_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_production_outputs_production_entry_id'), ['production_entry_id'], unique=False)

    op.create_table(
        'downtime_logs',
        sa.Column('log_date', sa.Date(), nullable=False),
        sa.Column('equipment_id', sa.String(length=36), nullable=True),
        sa.Column('start_time', sa.DateTime(), nullable=False),
        sa.Column('end_time', sa.DateTime(), nullable=False),
        sa.Column('duration_minutes', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(length=20), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('downtime_logs')
    with op.batch_alter_table('downtime_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_downtime_logs_equipment_id'), ['equipment_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_downtime_logs_log_date'), ['log_date'], unique=False)

    op.create_table(
        'electricity_readings',
        sa.Column('reading_date', sa.Date(), nullable=False),
        sa.Column('meter_name', sa.String(length=60), nullable=False),
        sa.Column('meter_reading', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('previous_reading', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('units_consumed', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        *_tenant_cols(),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('electricity_readings')
    with op.batch_alter_table('electricity_readings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_electricity_readings_reading_date'), ['reading_date'], unique=False)

    op.create_table(
        'stock_adjustments',
        sa.Column('adj_date', sa.Date(), nullable=False),
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('stockyard_id', sa.String(length=36), nullable=False),
        sa.Column('qty_diff_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('reason', sa.String(length=300), nullable=False),
        sa.Column('requested_by', sa.String(length=36), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('approved_by', sa.String(length=36), nullable=True),
        sa.Column('decided_at', sa.DateTime(), nullable=True),
        sa.Column('decision_note', sa.String(length=300), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['stockyard_id'], ['stockyards.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('stock_adjustments')
    with op.batch_alter_table('stock_adjustments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stock_adjustments_adj_date'), ['adj_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_adjustments_material_id'), ['material_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_adjustments_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_adjustments_stockyard_id'), ['stockyard_id'], unique=False)

    op.create_table(
        'fuel_tanks',
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('fuel_type', sa.String(length=20), nullable=False),
        sa.Column('capacity_litres', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('current_stock_litres', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('low_level_litres', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        *_tenant_cols(),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('fuel_tanks')

    op.create_table(
        'fuel_purchases',
        sa.Column('tank_id', sa.String(length=36), nullable=False),
        sa.Column('purchase_date', sa.Date(), nullable=False),
        sa.Column('supplier_name', sa.String(length=150), nullable=True),
        sa.Column('invoice_no', sa.String(length=60), nullable=True),
        sa.Column('litres', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('rate_per_litre', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('total_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['tank_id'], ['fuel_tanks.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('fuel_purchases')
    with op.batch_alter_table('fuel_purchases', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_fuel_purchases_purchase_date'), ['purchase_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_purchases_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_purchases_tank_id'), ['tank_id'], unique=False)

    op.create_table(
        'fuel_issues',
        sa.Column('tank_id', sa.String(length=36), nullable=False),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('vehicle_id', sa.String(length=36), nullable=True),
        sa.Column('equipment_id', sa.String(length=36), nullable=True),
        sa.Column('litres', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('meter_reading', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('prev_meter_reading', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('efficiency_value', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('efficiency_unit', sa.String(length=10), nullable=True),
        sa.Column('is_abnormal', sa.Boolean(), nullable=False),
        sa.Column('abnormal_reason', sa.String(length=200), nullable=True),
        sa.Column('issued_by', sa.String(length=36), nullable=True),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id']),
        sa.ForeignKeyConstraint(['tank_id'], ['fuel_tanks.id']),
        sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('fuel_issues')
    with op.batch_alter_table('fuel_issues', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_fuel_issues_equipment_id'), ['equipment_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_issues_is_abnormal'), ['is_abnormal'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_issues_issue_date'), ['issue_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_issues_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_issues_tank_id'), ['tank_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_fuel_issues_vehicle_id'), ['vehicle_id'], unique=False)


def downgrade() -> None:
    op.drop_table('fuel_issues')
    op.drop_table('fuel_purchases')
    op.drop_table('fuel_tanks')
    op.drop_table('stock_adjustments')
    op.drop_table('electricity_readings')
    op.drop_table('downtime_logs')
    op.drop_table('production_outputs')
    op.drop_table('production_entries')
    op.drop_table('stock_ledger')
    op.drop_table('equipment')
