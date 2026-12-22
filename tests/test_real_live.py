"""Run only against a fresh disposable two-destination real lab, never a learner session."""

import os

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.skipif(
    not os.getenv("REAL_BROWSER"), reason="requires a fresh disposable synthetic real lab"
)
def test_real_browser():
    port = int(os.environ["REAL_BROWSER"])
    with sync_playwright() as browser:
        session = browser.chromium.launch(args=["--disable-dev-shm-usage"])
        page = session.new_page(viewport={"width": 1500, "height": 940})
        page.set_default_timeout(30000)
        page.goto(f"http://127.0.0.1:{port}")

        def state():
            return page.request.get(f"http://127.0.0.1:{port}/api/state").json()

        assert state()["name"] == "Synthetic real lab"
        if state()["phase"] == "ready":
            page.locator("#startExamBtn").click()
        frame = page.frame_locator("#vnc-frame")

        def ready():
            expect(frame.locator("html")).to_have_class("noVNC_connected", timeout=30000)
            page.wait_for_timeout(1800)

        def enter(target, word):
            with page.expect_response("**/api/copy") as response:
                page.locator(".target").click()
            assert response.value.ok
            frame.locator("canvas").first.click(position={"x": 240, "y": 200})
            page.wait_for_timeout(200)
            page.keyboard.press("Control+Shift+v")
            page.wait_for_timeout(300)
            page.keyboard.press("Enter")
            page.wait_for_timeout(1800)
            page.keyboard.type(f"echo {word} > task", delay=50)
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            for char in "exit":
                page.keyboard.press(char)
            page.keyboard.press("Enter")
            page.wait_for_timeout(600)

        ready()
        enter("host1", "alpha")
        page.locator("#flagQuestionBtn").click()
        expect(page.locator("#flagQuestionBtn")).to_have_attribute("aria-pressed", "true")
        page.locator("#nextBtn").click()
        page.wait_for_timeout(300)
        assert state()["current"] == "S02"
        page.locator("#prevBtn").click()
        page.wait_for_timeout(300)
        assert state()["current"] == "S01"
        page.reload()
        ready()
        assert state()["phase"] == "running"
        assert state()["current"] == "S01"
        assert state()["flags"] == ["S01"]
        page.locator("#nextBtn").click()
        page.wait_for_timeout(300)
        page.locator("#endExamBtnDropdown").click()
        page.locator("#confirmEndBtn").click()
        expect(page.locator("#reviewTab")).to_be_visible()
        view = state()
        assert view["phase"] == "review"
        assert view["final"]["passed"] == 1
        assert view["final"]["total"] == 2
        assert view["live"]["passed"] == 1
        page.locator("#reviewTab").click()
        expect(page.locator("#reviewContent")).to_contain_text("Missed")
        page.locator("#questionTab").click()
        ready()
        enter("host2", "beta")
        page.wait_for_timeout(1500)
        assert page.request.post(f"http://127.0.0.1:{port}/api/recheck", data={}).ok
        view = state()
        assert view["final"]["passed"] == 1
        assert view["live"]["passed"] == 2
        assert view["final"]["percent"] == 50
        assert view["live"]["percent"] == 100
        session.close()
