"""Two independent browser contexts. Only simulated demo profiles are used."""

import os
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("CHROME_PATH"))
    host = browser.new_page()
    guest = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    for page in (host, guest):
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: errors.append(str(e)))
    host.goto(os.getenv("TWIGGY_URL", "http://127.0.0.1:8000"))
    host.locator("#invite").click()
    host.locator("#demo").click()
    link = host.locator("#groupContent input").input_value()
    host.locator("#dismissGroup").click()
    guest.goto(link)
    guest.locator("#demo").click()
    guest.locator(".guest-list button").first.click()
    guest.get_by_text("The host will review", exact=False).wait_for()
    host.locator(".cart-item").wait_for()
    host.locator("#checkout").click()
    host.get_by_text("Why this fits").wait_for()
    host.get_by_text("No thanks").click()
    host.get_by_text("No order placed", exact=False).wait_for()
    guest.goto(link)
    guest.reload()
    guest.get_by_text("This invite has expired", exact=False).wait_for()
    host.get_by_text("Compare meals", exact=True).click()
    host.locator(".choices button").first.click()
    host.get_by_text("Yes, place order").wait_for()
    assert not errors, errors
    print(
        "PASS group add, live host update, preview, decline, expired link, comparison"
    )
    browser.close()
