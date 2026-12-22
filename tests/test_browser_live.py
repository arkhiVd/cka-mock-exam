"""Run only against a new disposable two-postcard demo, never a learner session."""

import os

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.skipif(
    not os.getenv("DEMO_BROWSER"), reason="requires a fresh disposable synthetic server"
)
def test_browser():
    with sync_playwright() as browser:
        b = browser.chromium.launch(args=["--disable-dev-shm-usage"])
        p = b.new_page(viewport={"width": 1500, "height": 940})
        p.set_default_timeout(20000)
        p.goto("http://127.0.0.1:" + str(int(os.environ["DEMO_BROWSER"])))

        def state():
            return p.request.get(p.url + "api/state").json()

        assert state()["name"] == "Desktop rehearsal"
        if state()["phase"] == "ready":
            p.locator("#startExamBtn").click()
        frame = p.frame_locator("#vnc-frame")

        def ready():
            expect(frame.locator("html")).to_have_class("noVNC_connected", timeout=20000)
            p.wait_for_timeout(1400)

        def write(city):
            with p.expect_response("**/api/copy") as res:
                p.locator(".target").click()
            assert res.value.ok
            frame.locator("canvas").first.click(position={"x": 240, "y": 200})
            p.keyboard.press("Control+Shift+v")
            p.wait_for_timeout(300)
            p.keyboard.press("Enter")
            p.wait_for_timeout(1800)
            p.keyboard.type("echo " + city + " > postcard.txt", delay=50)
            p.keyboard.press("Enter")
            p.wait_for_timeout(400)
            for char in "exit":
                p.keyboard.press(char)
            p.keyboard.press("Enter")
            p.wait_for_timeout(600)

        ready()
        write("Kyoto")
        p.locator("#flagQuestionBtn").click()
        expect(p.locator("#flagQuestionBtn")).to_have_attribute("aria-pressed", "true")
        p.locator("#nextBtn").click()
        expect(p.locator("#nextBtn")).to_be_disabled()
        p.reload()
        ready()
        expect(p.locator("#nextBtn")).to_be_disabled()
        assert state()["flags"] == ["X01"]
        p.locator("#prevBtn").click()
        expect(p.locator("#prevBtn")).to_be_disabled()
        p.locator("#endExamBtnDropdown").click()
        p.locator("#confirmEndBtn").click()
        expect(p.locator("#reviewTab")).to_be_visible()
        v = state()
        assert v["phase"] == "review"
        assert v["final"]["passed"] == 1
        p.locator("#questionTab").click()
        p.locator("#nextBtn").click()
        expect(p.locator("#nextBtn")).to_be_disabled()
        ready()
        write("Lisbon")
        p.wait_for_timeout(2400)
        assert p.request.post(p.url + "api/recheck", data={}).ok
        v = state()
        assert v["live"]["passed"] == 2 and v["final"]["passed"] == 1
        b.close()
