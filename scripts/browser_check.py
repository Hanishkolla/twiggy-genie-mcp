from playwright.sync_api import sync_playwright
import os

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.getenv("CHROME_PATH"), headless=True)
    for w, h in [(1366, 850), (390, 844)]:
        page = b.new_page(viewport={"width": w, "height": h})
        page.set_default_timeout(60000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(os.getenv("TWIGGY_URL", "http://127.0.0.1:8000"))
        page.get_by_text("Spicy & quick").click()
        page.get_by_text("Try demo profile").click()
        page.get_by_text("Say yes to confirm", exact=False).wait_for()
        page.locator("#send:enabled").wait_for()
        page.get_by_text("Yes, place order").click()
        page.get_by_text("Order placed!", exact=False).wait_for()
        page.get_by_text("Order update: ACCEPTED", exact=False).wait_for()
        assert not errors, errors
        print(w, "browser passed")
    b.close()
