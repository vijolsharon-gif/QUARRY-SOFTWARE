"""phase2 billing, credit control, notifications

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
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
    with op.batch_alter_table('weighments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('unit_rate', sa.Numeric(precision=12, scale=2), nullable=True))
        batch_op.add_column(sa.Column('estimated_amount', sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column('invoice_id', sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column('credit_override_by', sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column('credit_override_reason', sa.String(length=300), nullable=True))
        batch_op.create_index(batch_op.f('ix_weighments_invoice_id'), ['invoice_id'], unique=False)

    op.create_table(
        'quotations',
        sa.Column('quote_no', sa.String(length=40), nullable=False),
        sa.Column('quote_seq', sa.Integer(), nullable=False),
        sa.Column('quote_date', sa.Date(), nullable=False),
        sa.Column('valid_until', sa.Date(), nullable=True),
        sa.Column('customer_id', sa.String(length=36), nullable=False),
        sa.Column('supply_type', sa.String(length=6), nullable=False),
        sa.Column('subtotal', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('tax_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('grand_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'quote_no'),
    )
    _common_indexes('quotations')
    with op.batch_alter_table('quotations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_quotations_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_quotations_quote_date'), ['quote_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_quotations_status'), ['status'], unique=False)

    op.create_table(
        'quotation_items',
        sa.Column('quotation_id', sa.String(length=36), nullable=False),
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('material_name', sa.String(length=100), nullable=False),
        sa.Column('hsn_code', sa.String(length=10), nullable=True),
        sa.Column('qty_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('rate', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('tax_rate', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('taxable_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('tax_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('line_total', sa.Numeric(precision=14, scale=2), nullable=False),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['quotation_id'], ['quotations.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('quotation_items')
    with op.batch_alter_table('quotation_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_quotation_items_quotation_id'), ['quotation_id'], unique=False)

    op.create_table(
        'delivery_challans',
        sa.Column('challan_no', sa.String(length=40), nullable=False),
        sa.Column('challan_seq', sa.Integer(), nullable=False),
        sa.Column('challan_date', sa.Date(), nullable=False),
        sa.Column('customer_id', sa.String(length=36), nullable=False),
        sa.Column('weighment_id', sa.String(length=36), nullable=True),
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('vehicle_no', sa.String(length=20), nullable=True),
        sa.Column('driver_name', sa.String(length=120), nullable=True),
        sa.Column('destination_name', sa.String(length=150), nullable=True),
        sa.Column('qty_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('rate', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('invoice_id', sa.String(length=36), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['weighment_id'], ['weighments.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'challan_no'),
    )
    _common_indexes('delivery_challans')
    with op.batch_alter_table('delivery_challans', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_delivery_challans_challan_date'), ['challan_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_delivery_challans_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_delivery_challans_invoice_id'), ['invoice_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_delivery_challans_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_delivery_challans_weighment_id'), ['weighment_id'], unique=False)

    op.create_table(
        'invoices',
        sa.Column('invoice_no', sa.String(length=40), nullable=False),
        sa.Column('invoice_seq', sa.Integer(), nullable=False),
        sa.Column('invoice_date', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('customer_id', sa.String(length=36), nullable=False),
        sa.Column('customer_name', sa.String(length=200), nullable=False),
        sa.Column('customer_gstin', sa.String(length=15), nullable=True),
        sa.Column('place_of_supply', sa.String(length=60), nullable=False),
        sa.Column('supply_type', sa.String(length=6), nullable=False),
        sa.Column('subtotal', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('cgst_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('sgst_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('igst_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('round_off', sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column('grand_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('paid_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('balance_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('eway_bill_no', sa.String(length=30), nullable=True),
        sa.Column('eway_bill_valid_until', sa.DateTime(), nullable=True),
        sa.Column('irn', sa.String(length=80), nullable=True),
        sa.Column('ack_no', sa.String(length=40), nullable=True),
        sa.Column('ack_date', sa.DateTime(), nullable=True),
        sa.Column('einvoice_qr', sa.Text(), nullable=True),
        sa.Column('einvoice_status', sa.String(length=12), nullable=False),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'invoice_no'),
    )
    _common_indexes('invoices')
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_invoices_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index('ix_invoices_customer_status', ['customer_id', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoices_due_date'), ['due_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoices_invoice_date'), ['invoice_date'], unique=False)
        batch_op.create_index('ix_invoices_site_date', ['site_id', 'invoice_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoices_status'), ['status'], unique=False)

    op.create_table(
        'invoice_items',
        sa.Column('invoice_id', sa.String(length=36), nullable=False),
        sa.Column('weighment_id', sa.String(length=36), nullable=True),
        sa.Column('challan_id', sa.String(length=36), nullable=True),
        sa.Column('material_id', sa.String(length=36), nullable=False),
        sa.Column('material_name', sa.String(length=100), nullable=False),
        sa.Column('hsn_code', sa.String(length=10), nullable=True),
        sa.Column('qty_tonnes', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('rate', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('tax_rate', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('taxable_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('cgst_rate', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('cgst_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('sgst_rate', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('sgst_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('igst_rate', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('igst_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('line_total', sa.Numeric(precision=14, scale=2), nullable=False),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['challan_id'], ['delivery_challans.id']),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id']),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['weighment_id'], ['weighments.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('invoice_items')
    with op.batch_alter_table('invoice_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_invoice_items_challan_id'), ['challan_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoice_items_invoice_id'), ['invoice_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoice_items_weighment_id'), ['weighment_id'], unique=False)

    op.create_table(
        'payments',
        sa.Column('receipt_no', sa.String(length=40), nullable=False),
        sa.Column('receipt_seq', sa.Integer(), nullable=False),
        sa.Column('payment_date', sa.Date(), nullable=False),
        sa.Column('customer_id', sa.String(length=36), nullable=False),
        sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('allocated_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('unallocated_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('mode', sa.String(length=12), nullable=False),
        sa.Column('reference', sa.String(length=100), nullable=True),
        sa.Column('remarks', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.Column('cancelled_by', sa.String(length=36), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'receipt_no'),
    )
    _common_indexes('payments')
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payments_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_payments_payment_date'), ['payment_date'], unique=False)
        batch_op.create_index('ix_payments_site_date', ['site_id', 'payment_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_payments_status'), ['status'], unique=False)

    op.create_table(
        'payment_allocations',
        sa.Column('payment_id', sa.String(length=36), nullable=False),
        sa.Column('invoice_id', sa.String(length=36), nullable=False),
        sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        *_tenant_cols(),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id']),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id']),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('payment_allocations')
    with op.batch_alter_table('payment_allocations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payment_allocations_invoice_id'), ['invoice_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_payment_allocations_payment_id'), ['payment_id'], unique=False)

    op.create_table(
        'notification_logs',
        sa.Column('channel', sa.String(length=12), nullable=False),
        sa.Column('recipient', sa.String(length=40), nullable=False),
        sa.Column('entity_type', sa.String(length=20), nullable=False),
        sa.Column('entity_id', sa.String(length=36), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('provider', sa.String(length=30), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('provider_ref', sa.String(length=100), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        *_tenant_cols(),
        *_tenant_fks(),
        sa.PrimaryKeyConstraint('id'),
    )
    _common_indexes('notification_logs')
    with op.batch_alter_table('notification_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_notification_logs_entity_id'), ['entity_id'], unique=False)


def downgrade() -> None:
    op.drop_table('notification_logs')
    op.drop_table('payment_allocations')
    op.drop_table('payments')
    op.drop_table('invoice_items')
    op.drop_table('invoices')
    op.drop_table('delivery_challans')
    op.drop_table('quotation_items')
    op.drop_table('quotations')
    with op.batch_alter_table('weighments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_weighments_invoice_id'))
        batch_op.drop_column('credit_override_reason')
        batch_op.drop_column('credit_override_by')
        batch_op.drop_column('invoice_id')
        batch_op.drop_column('estimated_amount')
        batch_op.drop_column('unit_rate')
