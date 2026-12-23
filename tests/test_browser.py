"""Drive the live page and, once recorded, the static replay."""
import functools
import http.server
import threading
import time
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")
REPLAY = Path(__file__).resolve().parent.parent / "docs" / "demo"
READY = "body[data-state=ready]"
SLOW = 60_000
# For each step of the guide: a place on the page, and what must be there.
STEPS = [("#summary", "4 source columns supply its value"), ("#summary", "9 more only decide"), ("#verdict", "Right"),
         ("#verdict", "Blaming the nearest failing table would say order_totals, which is wrong"),
         ("#silent", "these reports are wrong all the same"), ("#refusal", "Refused at line 3, column 10"),
         ("#evidence", "100%")]


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = p.chromium.launch(**options)
                break
            except playwright.Error:
                continue
        else:
            pytest.skip("no browser installed")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def replay_link():
    if not (REPLAY / "replay.json").exists():
        pytest.skip("not recorded yet: make record")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=REPLAY.parent))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/demo/"
    server.shutdown()
    server.server_close()


@pytest.fixture(params=[(1366, 850), (390, 844)], ids=["desktop", "phone"])
def page(browser, request):
    width, height = request.param
    page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
    page.set_default_timeout(SLOW)
    page.problems = []
    page.on("pageerror", lambda error: page.problems.append(str(error)))
    yield page
    page.close()
    assert not page.problems


def open_ready(page, link):
    page.goto(link)
    page.wait_for_selector(READY)


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_opens_at_the_top_with_a_trace(page, link):
    open_ready(page, link)
    assert page.evaluate("scrollY") == 0 and fits(page)
    assert page.locator("#replay-notice").is_hidden()
    assert "4 source columns" in page.locator("#summary").inner_text()


def walk_the_guide(page, live):
    page.locator("#guide-start:enabled").click()
    for number, (place, expected) in enumerate(STEPS, start=1):
        page.get_by_text(f"Step {number} of {len(STEPS)}").wait_for()
        page.locator("#guide-next:enabled").wait_for()
        assert expected in page.locator(place).inner_text(), f"step {number}"
        assert fits(page)
        assert live or ("Recorded replay" in page.locator("#guide-count").inner_text()
                        and page.locator("#replay-notice").bounding_box()["y"] == pytest.approx(0, abs=1))
        page.locator("#guide-next").click()
    assert page.locator("#guide").is_hidden()


def test_guided_demo_live(page, link):
    open_ready(page, link)
    walk_the_guide(page, live=True)


def test_guided_demo_replay(page, replay_link):
    page.goto(replay_link)
    page.locator("#replay-notice").get_by_text("Recorded replay").wait_for()
    page.wait_for_selector(READY)
    assert page.evaluate("scrollY") == 0
    walk_the_guide(page, live=False)
    page.get_by_role("button", name="Test a query").click()
    page.locator("#answer").wait_for()
    for name in ("Not supported", "Ambiguous name", "A trap", "Supported"):  # every example must be in the recording
        page.get_by_role("button", name=name, exact=True).click()
        page.locator("#refusal" if name in ("Not supported", "Ambiguous name") else "#answer").wait_for()
    assert page.locator("#problem").is_hidden()
    assert page.locator("#sql").is_disabled() and page.get_by_role("button", name="Find the lineage").is_disabled()


def test_a_click_lights_the_path_and_draws_lines(browser, link):
    page = browser.new_page(viewport={"width": 1366, "height": 850})
    page.set_default_timeout(SLOW)
    open_ready(page, link)
    page.locator('[data-node="customer_value.first_order"]').click()
    page.wait_for_selector(READY)
    page.locator("h2", has_text="customer_value.first_order").wait_for()
    assert "value" in page.locator('[data-node="raw_refunds.amount"]').get_attribute("class")
    solid = page.locator("#lines path.value").count()
    assert solid > 3 and page.locator("#lines path.filter").count() == 0
    page.locator("#filters").check()
    page.locator("#lines path.filter").first.wait_for(state="attached")
    assert "filter" in page.locator('[data-node="raw_orders.status"]').get_attribute("class")
    assert page.locator("#lines path.value").count() == solid
    page.close()


def test_typed_sql_and_a_failure_chosen_by_hand(browser, link):
    page = browser.new_page()
    page.set_default_timeout(SLOW)
    open_ready(page, link)
    page.get_by_role("button", name="Test a query").click()
    page.locator("#answer").wait_for()
    page.locator("#sql").fill("SELECT nothing FROM order_totals")
    page.get_by_role("button", name="Find the lineage").click()
    page.locator("#refusal").get_by_text("unknown column nothing").wait_for()
    page.get_by_role("button", name="Break a source").click()
    page.wait_for_selector(READY)
    page.locator("#fault-table").select_option("raw_visits")
    page.locator("#fault-kind").select_option(label="visitors: values are 100 times too large")
    page.locator("#verdict").get_by_text("Right: we broke raw_visits").wait_for()
    page.close()


def test_a_slow_answer_never_replaces_a_newer_one(browser, link):
    page = browser.new_page()
    page.set_default_timeout(SLOW)
    open_ready(page, link)
    late = []
    page.route("**/api/trace?table=daily_sales&column=orders", lambda route: late.append(route))
    page.locator('[data-node="daily_sales.orders"]').click()
    page.locator('[data-node="country_sales.revenue"]').click()
    page.locator("h2", has_text="country_sales.revenue").wait_for()
    late[0].continue_()
    page.wait_for_timeout(500)
    assert page.locator("#panel h2").first.inner_text() == "country_sales.revenue"
    page.close()


def test_the_guide_works_on_a_slow_connection(browser, link):
    page = browser.new_page()
    page.set_default_timeout(SLOW)

    def slowly(route):
        time.sleep(0.3)
        route.continue_()
    page.route("**/api/**", slowly)
    page.goto(link)
    walk_the_guide(page, live=True)
    page.wait_for_selector(READY)
    page.close()


def test_a_failed_request_is_explained(browser, link):
    page = browser.new_page()
    page.set_default_timeout(SLOW)
    open_ready(page, link)
    page.route("**/api/trace**", lambda route: route.fulfill(status=400, json={"error": "Out of plants."}))
    page.locator('[data-node="daily_sales.orders"]').click()
    page.get_by_role("alert").get_by_text("Out of plants.").wait_for()
    page.close()
    page = browser.new_page()
    page.route("**/api/warehouse", lambda route: route.abort())
    page.goto(link)
    page.get_by_role("alert").get_by_text("could not be loaded").wait_for()
    page.close()


def test_keyboard_only(browser, link):
    page = browser.new_page()
    page.set_default_timeout(SLOW)
    open_ready(page, link)
    page.locator("#guide-start:enabled").focus()
    page.keyboard.press("Enter")
    page.get_by_text(f"Step 1 of {len(STEPS)}").wait_for()
    page.locator("#guide-next:enabled").focus()
    page.keyboard.press("Enter")
    page.get_by_text(f"Step 2 of {len(STEPS)}").wait_for()
    page.close()
