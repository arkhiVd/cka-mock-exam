"""Exercise the real browser UI on a fresh disposable 17-item lab.

This test is skipped during normal runs. It expects a coordinator reachable on
the tunnel port named by REAL_UI_PORT and never prints private item content.
It verifies VNC clipboard paste for every SSH destination, flags, navigation,
reload, running-state shape and early submission with a locked baseline score.
The host-side runner verifies the per-destination marker files afterwards.
"""

import os

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.skipif(
    not os.getenv("REAL_UI_PORT"),
    reason="requires a fresh disposable 17-item real lab and a local tunnel",
)
def test_real_ui_gate():
    port = int(os.environ["REAL_UI_PORT"])
    expected_items = int(os.getenv("REAL_UI_ITEMS", "17"))
    expected_targets = int(os.getenv("REAL_UI_TARGETS", "5"))
    expected_checks = int(os.environ["REAL_UI_CHECKS"])
    expected_passed = int(os.environ["REAL_UI_BASELINE"])
    base = f"http://127.0.0.1:{port}"

    with sync_playwright() as browser:
        chromium = browser.chromium.launch(args=["--disable-dev-shm-usage"])
        page = chromium.new_page(viewport={"width": 1500, "height": 940})
        page.set_default_timeout(30000)
        page.goto(base)

        def state():
            return page.request.get(base + "/api/state").json()

        def ready():
            frame = page.frame_locator("#vnc-frame")
            expect(frame.locator("html")).to_have_class("noVNC_connected", timeout=30000)
            page.wait_for_timeout(1800)
            return frame

        view = state()
        assert view["phase"] == "ready"
        page.locator("#startExamBtn").click()
        frame = ready()
        view = state()
        assert view["phase"] == "running"
        assert len(view["items"]) == expected_items
        ids = [item["id"] for item in view["items"]]
        first_by_target = {}
        for item in view["items"]:
            first_by_target.setdefault(item["target"], item["id"])
        assert len(first_by_target) == expected_targets

        for marker, item_id in enumerate(first_by_target.values(), 1):
            page.locator("#questionDropdown").select_option(item_id)
            page.wait_for_timeout(250)
            assert state()["current"] == item_id
            with page.expect_response("**/api/copy") as response:
                page.locator(".target").click()
            assert response.value.ok
            frame.locator("canvas").first.click(position={"x": 240, "y": 200})
            page.wait_for_timeout(200)
            page.keyboard.press("Control+Shift+v")
            page.wait_for_timeout(350)
            page.keyboard.press("Enter")
            page.wait_for_timeout(2500)
            page.keyboard.type(f"touch /tmp/g2_route_{marker}", delay=25)
            page.keyboard.press("Enter")
            page.wait_for_timeout(500)
            if marker == 1 and os.getenv("REAL_UI_COMMAND_OBSERVER") == "1":
                page.keyboard.type("sleep 0.25; false", delay=25)
                page.keyboard.press("Enter")
                page.wait_for_timeout(750)
            for char in "exit":
                page.keyboard.press(char)
            page.keyboard.press("Enter")
            page.wait_for_timeout(800)

        page.locator("#questionDropdown").select_option(ids[0])
        page.wait_for_timeout(250)
        page.locator("#flagQuestionBtn").click()
        expect(page.locator("#flagQuestionBtn")).to_have_attribute("aria-pressed", "true")
        page.locator("#nextBtn").click()
        page.wait_for_timeout(300)
        assert state()["current"] == ids[1]
        page.locator("#prevBtn").click()
        page.wait_for_timeout(300)
        assert state()["current"] == ids[0]
        page.reload()
        ready()
        view = state()
        assert view["phase"] == "running"
        assert view["current"] == ids[0]
        assert view["flags"] == [ids[0]]
        assert view["final"] is None and view["live"] is None
        assert len(view["items"]) == expected_items
        assert sorted(view["items"][0]) == ["body", "id", "target", "title"]

        page.locator("#endExamBtnDropdown").click()
        page.locator("#confirmEndBtn").click()
        expect(page.locator("#reviewTab")).to_be_visible(timeout=125000)
        review = state()
        assert review["phase"] == "review"
        assert review["final"]["total"] == expected_checks
        assert review["final"]["passed"] == expected_passed
        assert review["final"]["unknown"] == 0
        assert review["live"] == review["final"]
        page.locator("#reviewTab").click()
        expect(page.locator("#finalScore")).to_contain_text(
            f"Checks passed · {expected_passed}/{expected_checks}"
        )
        expect(page.locator("#liveScore")).to_contain_text(
            f"Checks passed · {expected_passed}/{expected_checks}"
        )
        # Private labels and notes appear only after submission; scripts never do.
        first = next(row for row in review["final"]["items"] if row["id"] == ids[0])
        label = first["checks"][0]["label"]
        expect(page.locator("#reviewContent")).to_contain_text(label)
        text = page.locator("#reviewContent").inner_text()
        assert "__LAB_RC__" not in text
        chromium.close()
