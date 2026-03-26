import re
from playwright.sync_api import Page, expect

def test_create_project_and_open_canvas(page: Page):
    """
    E2E Test: Project Creation -> Canvas Loading
    """
    # Debug Console
    page.on("console", lambda msg: print(f"BROWSER: {msg.text}", flush=True))

    # 1. Access the application
    page.goto("http://127.0.0.1:8000")
    
    # Wait for dashboard to load
    expect(page.get_by_text("Implementation Status")).to_be_visible()

    # 2. Go to Project List
    page.click("a[data-route='projects']")
    
    # 3. Open New Project Modal
    page.click("#btn-new-project")
    
    # 4. Fill Form
    page.fill("input[name='title']", "E2E Test Project")
    page.fill("textarea[name='description']", "Created by automated test")
    
    # 5. Create Project
    page.click("button[type='submit']")
    
    # 6. Wait for success message
    page.wait_for_selector("text=Project created successfully", timeout=10000)

    # 7. Wait for table to reload
    row_selector = "tr:has-text('E2E Test Project')"
    try:
        page.wait_for_selector(row_selector, timeout=10000)
    except Exception as e:
        page.screenshot(path="e2e_error_row.png")
        with open("e2e_error_row.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        print(f"FAILED to find row. Page content len: {len(page.content())}")
        raise e
    
    # Find the row object
    row = page.locator(row_selector).first
    expect(row).to_be_visible()
    
    # 7. Navigate to Canvas
    print("Clicking row...")
    row.click()
    
    # 8. Verify Navigation to Canvas
    try:
        page.wait_for_selector("#canvas-wrapper", timeout=10000)
    except Exception as e:
        page.screenshot(path="e2e_error_canvas_nav.png")
        with open("e2e_error_canvas_nav.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        raise e
        
    expect(page.locator(".tool-btn[data-tool='select']")).to_be_visible()

    print("\n✅ Project Creation & Canvas Load Test Passed!")

def test_materials_master_page(page: Page):
    """
    E2E Test: Master Data Page Access
    """
    page.goto("http://127.0.0.1:8000/#master-materials")
    
    # Check header
    expect(page.get_by_role("heading", name="材料マスタ管理")).to_be_visible()
    
    # Check table existence
    expect(page.locator("table")).to_be_visible()
    
    print("\n✅ Master Data Page Test Passed!")
