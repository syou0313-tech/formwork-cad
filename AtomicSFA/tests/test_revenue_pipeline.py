import pytest
from uuid import uuid4
from decimal import Decimal
from sqlalchemy import text
from src.adapters.outbound.persistence.db import async_engine as engine, AsyncSessionLocal
from src.adapters.outbound.persistence.models import Base, Employee, Customer, Project, Estimate, Invoice
from src.adapters.outbound.persistence.repositories import InvoiceRepository, EstimateRepository
from src.core.domains.invoice.service import InvoiceService
from src.core.entities.invoice import InvoiceCreate
from datetime import date

# --- Fixtures ---
@pytest.fixture(scope="function")
async def db_session():
    async with engine.begin() as conn:
        await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'))
        # Force Clean Schema for Rev 2 (since we changed table definition)
        # We need to drop invoices first to recreate it with new columns
        await conn.run_sync(Base.metadata.drop_all) 
        await conn.run_sync(Base.metadata.create_all)
    
    async with AsyncSessionLocal() as session:
        yield session
        await session.rollback()

@pytest.mark.asyncio
async def test_revenue_pipeline(db_session):
    """
    Test Phase 5 Rev 2:
    1. Hierarchy: Invoice must have project_id and customer_id populated.
    2. Tax: Floor rounding check.
    3. Status Flow: Draft -> Issued -> Paid.
    """
    inv_repo = InvoiceRepository(db_session)
    est_repo = EstimateRepository(db_session)
    service = InvoiceService(inv_repo, est_repo)

    # 1. Setup Data
    operator_id = uuid4()
    emp = Employee(
        id=operator_id, 
        operator_id="OP-BILL-001",
        name="Billing Clerk", 
        email="billing@atomic.com", 
        role="admin", 
        department="Accounting",
        password_hash="hashed_secret",
        status="active"
    )
    db_session.add(emp)
    await db_session.flush()

    cust = Customer(name="Rev Corp", created_by=operator_id, updated_by=operator_id)
    db_session.add(cust)
    await db_session.flush()

    project = Project(
        customer_id=cust.id, name="Rev Project", status="in_progress",
        created_by=operator_id, updated_by=operator_id
    )
    db_session.add(project)
    await db_session.flush()

    # Estimate: 1,000,000
    estimate = Estimate(
        project_id=project.id, estimate_number="EST-REV-001", 
        amount=Decimal("1000000.00"), status="won",
        created_by=operator_id, updated_by=operator_id
    )
    db_session.add(estimate)
    await db_session.flush()

    # 2. Create Invoice (Draft)
    # 100,005 Yen -> Tax (10%) = 10,000.5 -> Floor = 10,000
    # Total = 110,005
    amount_with_fraction = Decimal("100005.00") 
    
    inv_data = InvoiceCreate(
        estimate_id=estimate.id,
        invoice_number="INV-REV-001",
        amount=amount_with_fraction, 
        issue_date=date.today(),
        due_date=date.today()
        # Subject auto-generated
    )
    
    inv = await service.create_invoice(inv_data, employee_id=operator_id)
    
    # Verify Hierarchy
    assert inv.project_id == project.id
    assert inv.customer_id == cust.id
    assert inv.subject == "Invoice for EST-REV-001"
    
    # Verify Tax (Floor Rounding)
    # 100,005 * 0.10 = 10,000.5 -> Floor(10,000)
    expected_tax = Decimal("10000.00")
    assert inv.tax == expected_tax
    assert inv.total_amount == amount_with_fraction + expected_tax
    assert inv.status == "draft"

    # 3. Issue Invoice
    inv_issued = await service.issue_invoice(inv.id, employee_id=operator_id)
    assert inv_issued.status == "issued"
    
    # 4. Pay Invoice
    inv_paid = await service.mark_as_paid(inv.id, employee_id=operator_id)
    assert inv_paid.status == "paid"

    print("\n[SUCCESS] Revenue Pipeline verified: Hierarchy, Tax Floor, and Status Flow.")
