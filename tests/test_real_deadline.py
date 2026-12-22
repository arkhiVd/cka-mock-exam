"""Exercise the deadline and closed-browser path on a fresh real lab.

Start the lab with a short duration, then run with REAL_DEADLINE set to the
local coordinator port. Never run this against a learner session.
"""

import json
import os
import time
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.skipif(
    not os.getenv("REAL_DEADLINE"),
    reason="requires a fresh disposable real lab with a short duration",
)
def test_real_deadline():
    port = int(os.environ["REAL_DEADLINE"])
    baseline = int(os.getenv("REAL_DEADLINE_BASELINE", "0"))
    expected_total = os.getenv("REAL_DEADLINE_TOTAL")
    base = f"http://127.0.0.1:{port}"

    def state():
        with urllib.request.urlopen(base + "/api/state", timeout=5) as response:
            return json.loads(response.read())

    with sync_playwright() as browser:
        chromium = browser.chromium.launch(args=["--disable-dev-shm-usage"])
        page = chromium.new_page(viewport={"width": 1500, "height": 940})
        page.set_default_timeout(30000)
        page.goto(base)
        view = state()
        if view["phase"] == "ready":
            page.locator("#startExamBtn").click()
        view = state()
        assert view["phase"] == "running"
        seconds = view["seconds"]
        assert 5 <= seconds <= 20
        page.close()

        time.sleep(seconds + 3)
        for _ in range(40):
            view = state()
            if view["phase"] == "review":
                break
            time.sleep(1)
        assert view["phase"] == "review"
        assert view["final"] is not None
        assert view["live"] is not None
        assert view["final"]["total"] >= 1
        if expected_total:
            assert view["final"]["total"] == int(expected_total)
        assert view["final"]["passed"] == baseline
        assert view["final"]["unknown"] == 0
        assert view["final"] == view["live"]

        page = chromium.new_page(viewport={"width": 1500, "height": 940})
        page.set_default_timeout(30000)
        page.goto(base)
        expect(page.locator("#reviewTab")).to_be_visible()
        frame = page.frame_locator("#vnc-frame")
        expect(frame.locator("html")).to_have_class("noVNC_connected", timeout=30000)
        page.wait_for_timeout(1500)
        assert state()["phase"] == "review"
        assert state()["final"]["passed"] == baseline
        chromium.close()
