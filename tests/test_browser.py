"""What the prospect sees, checked in real Chrome at 1920 x 1080."""

import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from .conftest import BASE, act

SHOTS = Path(__file__).resolve().parent.parent / "test-shots"

CENTERED = """() => {
  const f = document.querySelector('#frames iframe.shown'); const d = f && f.contentDocument;
  const pane = d && d.querySelector('.react-flow__pane'); if (!pane) return null;
  const p = pane.getBoundingClientRect(), cx = p.x + p.width / 2, cy = p.y + p.height / 2;
  let best = null, bd = 1e9;
  for (const n of d.querySelectorAll('.react-flow__node')) {
    const r = n.getBoundingClientRect(), dd = Math.hypot(r.x + r.width / 2 - cx, r.y + r.height / 2 - cy);
    if (dd < bd) { bd = dd; best = n.dataset.id; }
  }
  return best;
}"""


@pytest.fixture
def page():
    SHOTS.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        pg = browser.new_page(viewport={"width": 1920, "height": 1080})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        yield pg
        browser.close()


def page_errors(pg) -> list[str]:
    return [
        e for e in pg.errors if "react.dev/errors/418" not in e
    ]  # 418: a hydration warning inside the dashboard


def wait_centered(pg, fragment: str, timeout: float = 15) -> str:
    end = time.time() + timeout
    while time.time() < end:
        node = pg.evaluate(CENTERED)
        if node and fragment in node:
            return node
        time.sleep(0.5)
    raise AssertionError(
        f"LittleHorse view never centered on {fragment}; last: {pg.evaluate(CENTERED)}"
    )


def test_the_whole_good_day_on_screen(page):
    page.goto(BASE)
    page.wait_for_selector(".step")
    page.click("#say button")
    page.click("text=Looks good, submit")
    page.wait_for_selector("#act .app")
    wait_centered(page, "cascade-approval")
    page.click("#act button[data-v=approve-with-deposit]")
    wait_centered(page, "contract-signed")
    page.screenshot(path=SHOTS / "signature.png")
    page.click("#act button[data-v=sign]")
    page.wait_for_selector(".m.result.good", timeout=20000)
    assert page_errors(page) == []


def test_business_column_fits_one_screen_at_its_busiest(page):
    act("fail")
    page.goto(BASE)
    page.click("#say button")
    page.click("text=Looks good, submit")
    page.click("#act button[data-v=approve-with-deposit]")
    page.click("#act button[data-v=sign]")
    page.wait_for_selector(
        "#act button[data-v=confirm]", timeout=20000
    )  # Luis's card plus the undo steps
    page.screenshot(path=SHOTS / "busiest.png")
    scroll, height = page.evaluate(
        "() => { const b = document.getElementById('biz'); return [b.scrollHeight, b.clientHeight]; }"
    )
    assert scroll <= height


def test_the_exception_is_visible_in_littlehorse(page):
    act("fail")
    page.goto(BASE)
    page.click("#say button")
    page.click("text=Looks good, submit")
    page.click("#act button[data-v=approve-with-deposit]")
    page.click("#act button[data-v=sign]")
    page.wait_for_selector("#act button[data-v=confirm]", timeout=20000)
    order = page.evaluate(
        "() => document.getElementById('ordername').textContent.split(' ')[0]"
    )
    lh = page  # open the order in LittleHorse directly
    lh.goto(f"{BASE}/default/wfRun/{order}")
    lh.wait_for_selector(".react-flow__node")
    for _ in range(8):  # drag until the deposit step is drawn
        if lh.query_selector('.react-flow__node[data-id*="collect-deposit"]'):
            break
        lh.mouse.move(700, 500)
        lh.mouse.down()
        lh.mouse.move(300, 500, steps=5)
        lh.mouse.up()
    lh.click('.react-flow__node[data-id*="collect-deposit"]')
    lh.wait_for_selector("text=Exception")
    lh.click("text=Failures")
    lh.wait_for_selector("text=deposit-returned")


def test_queue_view_shows_workers(page):
    page.goto(BASE)
    page.wait_for_selector(".step")
    page.click("#ctl .views button[data-t=workers]")
    page.wait_for_selector("#frames iframe.shown[src*=taskDef]", timeout=15000)
    frame = page.frame_locator("#frames iframe.shown")
    frame.get_by_text("Connected workers").wait_for()
    frame.get_by_text(
        re.compile(r"Server \d+\.\d+")
    ).wait_for()  # the pass-through works for the dashboard's own data calls


def test_before_page_steps_through_to_the_demo(page):
    page.goto(f"{BASE}/before")
    for _ in range(7):
        page.keyboard.press("ArrowRight")
    assert page.text_content("#t-days") == "9"
    assert page.text_content("#t-typed") == "2"
    assert page.is_visible("text=Nobody had this view.")
    page.screenshot(path=SHOTS / "before.png")
    page.click("text=Same order, with LittleHorse")
    page.wait_for_url(f"{BASE}/")
    assert page_errors(page) == []


def test_steps_are_not_rebuilt_while_nothing_changes(page):
    page.goto(BASE)
    page.wait_for_selector(".step")
    page.evaluate("() => { document.querySelector('.step').marked = true; }")
    time.sleep(
        2.5
    )  # two polls: a rebuilt button would lose the mark, and any click in progress
    assert page.evaluate("() => document.querySelector('.step').marked === true")
    page.click(".step >> nth=1")
    page.wait_for_selector("#spec:has-text('assign_user_task')")


@pytest.mark.parametrize("width, height", [(1920, 1080), (1440, 900)])
def test_how_page_fits_after_the_rule_change(page, width, height):
    """Nine rules instead of eight, and all of them on screen."""
    from cascade import config

    original = config.RULE_BOOK.read_text()
    config.RULE_BOOK.write_text(
        original + "    def director_signs_off(t): ...  # director_signs_off)\n"
    )
    try:
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{BASE}/how")
        page.wait_for_selector(".rule.new")
        assert page.locator(".rule").count() == 9
        bottom = page.evaluate(
            "() => document.querySelector('.rule:last-child').getBoundingClientRect().bottom"
        )
        assert bottom <= page.evaluate(
            "() => document.querySelector('footer').getBoundingClientRect().top"
        )
    finally:
        config.RULE_BOOK.write_text(original)


def test_how_page_shows_the_real_rule_book(page):
    from cascade import config

    page.goto(f"{BASE}/how")
    page.wait_for_selector(".rule")
    # business view: the rules in plain words, no code anywhere
    assert "Finance approves" in page.text_content("#rules")
    assert page.locator(".src:visible, code:visible").count() == 0
    page.screenshot(path=SHOTS / "how-business.png")
    # developer view: every line of order_process, with the file's own line numbers
    page.click("#v-dev")
    lines = config.RULE_BOOK.read_text().splitlines()
    n = (
        next(i for i, line in enumerate(lines) if line.startswith("def order_process"))
        + 1
    )
    assert page.text_content("#body .ln") == str(n)
    assert "def order_process" in page.text_content("#body")
    assert "user task" in page.text_content("#body").lower()  # developer notes
    page.screenshot(path=SHOTS / "how-developer.png")
    page.click("#b-app .chip:has-text('RunWf')")
    assert "stub.RunWf(" in page.text_content("#body")  # the real call, from engine.py
    page.click("#b-workers")
    assert "LHTaskWorker(" in page.text_content("#body")
    assert page_errors(page) == []
