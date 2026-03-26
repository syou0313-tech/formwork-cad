import asyncio
from uuid import uuid4
from decimal import Decimal
from datetime import date
from sqlalchemy import text

from src.adapters.outbound.persistence.db import engine, AsyncSessionLocal
from src.adapters.outbound.persistence.models import Base, Employee
from src.adapters.outbound.persistence.repositories import (
    CustomerRepository, ProjectRepository, EstimateRepository, 
    ContractRepository, JobCardRepository, AccountReceivableRepository,
    InvoiceRepository, ProductRepository, EstimateItemRepository
)
from src.core.domains.customer.service import CustomerService
from src.core.domains.project.service import ProjectService
from src.core.domains.sales.service import EstimateService
from src.core.domains.invoice.service import InvoiceService
from src.core.domains.finance.service import MasterService

from src.core.entities.customer import CustomerCreate
from src.core.entities.project import ProjectCreate
from src.core.entities.estimate import EstimateCreate, EstimateItemCreate
from src.core.entities.product import ProductCreate
from src.core.entities.invoice import InvoiceCreate

async def main():
    print("--- Starting Pipeline Verification (Step 1) ---")
    
    # Init DB
    async with engine.begin() as conn:
        await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        # 0. Setup Operator
        op_id = uuid4()
        emp = Employee(id=op_id, name="Verify Operator", email="verify@atomic.com", role="admin")
        session.add(emp)
        await session.flush()

        # 1. Initialize Services
        cust_repo = CustomerRepository(session)
        proj_repo = ProjectRepository(session)
        est_repo = EstimateRepository(session)
        cont_repo = ContractRepository(session)
        jc_repo = JobCardRepository(session)
        ar_repo = AccountReceivableRepository(session)
        inv_repo = InvoiceRepository(session)
        prod_repo = ProductRepository(session)
        item_repo = EstimateItemRepository(session)

        cust_svc = CustomerService(cust_repo)
        proj_svc = ProjectService(proj_repo, cust_repo)
        sales_svc = EstimateService(
            est_repo, proj_repo, cont_repo, jc_repo, ar_repo, prod_repo, item_repo
        )
        inv_svc = InvoiceService(inv_repo, est_repo)
        master_svc = MasterService(prod_repo)

        # 2. Master: Register Product
        print("Registering Product...")
        prod_data = ProductCreate(code="T-001", name="型枠", standard_price=Decimal("5000"), standard_cost=Decimal("3000"))
        product = await master_svc.create_product(prod_data, employee_id=op_id)
        
        # 3. Sales Flow
        print("Creating Customer and Project...")
        customer = await cust_svc.create_customer(CustomerCreate(name="Atomic建設"), employee_id=op_id)
        project = await proj_svc.create_project(ProjectCreate(customer_id=customer.id, name="本社改修"), employee_id=op_id)

        print("Creating Estimate with Master Item...")
        # Create Estimate Entry
        est_data = EstimateCreate(
            project_id=project.id,
            estimate_number="EST-VERIFY-001",
            amount=Decimal("50000"), # 5000 * 10
            items=[
                EstimateItemCreate(
                    product_id=product.id,
                    name=product.name,
                    unit_price=product.standard_price,
                    quantity=Decimal("10"),
                    unit_cost=product.standard_cost
                )
            ]
        )
        estimate = await sales_svc.create_estimate(est_data, employee_id=op_id)
        
        print("Marking Estimate as Won...")
        await sales_svc.mark_as_won(estimate.id, employee_id=op_id)

        # 4. Billing Flow
        print("Creating Invoice...")
        # invoice amount 20,000. total_amount = 20,000 + 2,000 (10%)
        # Note: InvoiceService calculates total_amount and tax internally
        inv_data = InvoiceCreate(
            estimate_id=estimate.id,
            invoice_number="INV-VERIFY-001",
            amount=Decimal("20000"),
            issue_date=date.today(),
            due_date=date.today()
        )
        invoice = await inv_svc.create_invoice(inv_data, employee_id=op_id)

        # 5. Validation
        print(f"Validating Invoice: total_amount={invoice.total_amount}")
        assert invoice.total_amount == Decimal("22000")
        assert invoice.tax == Decimal("2000")
        
        await session.commit()
        print("\nStep 1: Pipeline OK")

if __name__ == "__main__":
    import sys
    import os
    # Add current directory to path just in case
    sys.path.append(os.getcwd())
    try:
        asyncio.run(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
