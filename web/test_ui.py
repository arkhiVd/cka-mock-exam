"""Browser checks for the built client. All requests stay in Playwright's router."""

import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).parent
DIST = ROOT / "dist"
ORIGIN = "https://practice.invalid"
FILES = {"index.html", "app.js", "app.css", "LICENSE.txt"}
ITEMS = [
    {
        "id": "X",
        "title": "Moon garden",
        "target": "lunar.invalid",
        "body": "Pick `lilac`.\n<img src=/extra>",
    },
    {
        "id": "Y",
        "title": "Sun garden",
        "target": "solar.invalid",
        "body": "Plant `marigold`.",
    },
]


def score(status):
    passed = int(status == "pass")
    return {
        "passed": 1 + passed,
        "total": 2,
        "unknown": int(status == "unknown"),
        "percent": None if status == "unknown" else 50 * (1 + passed),
        "complete": 1 + passed,
        "items": [
            {
                "id": "X",
                "passed": passed,
                "total": 1,
                "checks": [
                    {
                        "label": "Flowers",
                        "status": status,
                        "note": "No bloom" if status == "fail" else "",
                    }
                ],
            },
            {
                "id": "Y",
                "passed": 1,
                "total": 1,
                "checks": [{"label": "Seeds", "status": "pass", "note": ""}],
            },
        ],
    }


def test_build():
    assert {p.name for p in DIST.iterdir()} == FILES
    assert (DIST / "LICENSE.txt").read_bytes() == (ROOT / "LICENSE").read_bytes()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as api:
        path = Path(os.environ.get("CHROMIUM_EXECUTABLE", api.chromium.executable_path))
        if "CHROMIUM_EXECUTABLE" not in os.environ and not path.is_file():
            cached = sorted(path.parents[2].glob("chromium-*/chrome-linux64/chrome"))
            if cached:
                path = cached[-1]
        client = api.chromium.launch(executable_path=path)
        yield client
        client.close()


@pytest.fixture
def ui(browser):
    page = browser.new_page(service_workers="block")
    errors = []
    page.on("pageerror", lambda error: errors.append(type(error).__name__))
    page.set_default_timeout(4000)
    data = SimpleNamespace(
        page=page,
        posts=[],
        frames=0,
        offline=False,
        state={
            "phase": "ready",
            "name": "Garden",
            "duration": 7200,
            "seconds": 7200,
            "items": [],
            "flags": [],
            "current": None,
            "final": None,
            "live": None,
            "desktop": False,
        },
    )
    state = data.state

    def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if not request.url.startswith(ORIGIN + "/"):
            errors.append("off origin")
            return route.abort()
        if path == "/" or path[1:] in FILES:
            return route.fulfill(path=DIST / (path[1:] or "index.html"))
        if path == "/desktop/":
            data.frames += 1
            return route.fulfill(content_type="text/html", body="<button>Work</button>")
        if path == "/api/state":
            assert request.method == "GET"
            return route.abort() if data.offline else route.fulfill(json=state)
        if path not in {
            "/api/" + name
            for name in ("start", "flag", "visit", "copy", "focus", "submit", "recheck")
        }:
            errors.append("unexpected request")
            return route.abort()
        assert request.method == "POST"
        assert request.headers["content-type"] == "application/json"
        payload = request.post_data_json
        data.posts.append((path, payload))
        if path == "/api/start":
            state.update(phase="running", items=ITEMS, current="X", desktop=True)
        elif path == "/api/flag":
            state["flags"] = [] if state["flags"] else [payload["id"]]
        elif path == "/api/visit":
            state["current"] = payload["id"]
        elif path == "/api/submit":
            state.update(phase="grading", items=[], desktop=False)
        elif path == "/api/recheck":
            state.update(live=score("pass"))
        else:
            return route.fulfill(json={})
        route.fulfill(json=state)

    page.route("**/*", respond)
    page.goto(ORIGIN)
    expect(page.locator("#startExamBtn")).to_be_visible()
    assert data.frames == 0
    yield data
    page.close()
    assert errors == []


def test_split_view(ui):
    page = ui.page
    page.locator("#startExamBtn").click()
    expect(page.locator("#examTimer")).to_have_text("120:00")
    expect(page.locator("#reviewContent")).to_be_empty()
    expect(page.locator("#reviewTab")).to_be_hidden()
    expect(page.locator("#questionContent img")).to_have_count(0)
    expect(page.locator("#prevBtn")).to_be_disabled()
    frame = page.frame_locator("#vnc-frame").get_by_role("button")
    frame.click()
    page.get_by_role("button", name="lilac").click()
    expect(page.get_by_role("status")).to_contain_text("Copied")
    assert ("/api/copy", {"text": "lilac"}) in ui.posts
    with page.expect_response(ORIGIN + "/api/copy"):
        page.locator(".target").click()
    assert ("/api/copy", {"text": "ssh " + ITEMS[0]["target"]}) in ui.posts
    assert ("/api/focus", {"active": False}) not in ui.posts
    page.locator("#flagQuestionBtn").click()
    expect(page.locator("#flagQuestionBtn")).to_have_attribute("aria-pressed", "true")
    page.locator("#nextBtn").click()
    expect(page.locator("#nextBtn")).to_be_disabled()
    assert ("/api/visit", {"id": "Y"}) in ui.posts
    page.locator("#questionDropdown").select_option("X")
    expect(page.locator("#prevBtn")).to_be_disabled()
    assert ui.frames == 1
    page.locator("#reconnectVncBtn").click()
    expect(frame).to_be_visible()
    assert ui.frames == 2
    divider = page.locator("#panelDivider")
    width = page.locator("#questionPanel").bounding_box()["width"]
    divider.hover()
    page.mouse.down()
    page.mouse.move(width + 100, 200)
    page.mouse.up()
    expect(page.locator("#questionPanel")).to_have_css("width", f"{int(width) + 95}px")
    ui.state["seconds"] = 42
    page.reload()
    expect(page.locator("#examTimer")).to_have_text("0:42")
    expect(page.locator("#flagQuestionBtn")).to_have_attribute("aria-pressed", "true")
    for size in (320, 720, 1024):
        page.set_viewport_size({"width": size, "height": 680})
        assert page.evaluate("document.body.scrollWidth <= innerWidth")
        expect(page.locator("#vnc-frame")).to_be_in_viewport()


def test_submit_and_live_review(ui):
    page = ui.page
    page.locator("#startExamBtn").click()
    page.locator("#endExamBtnDropdown").click()
    page.keyboard.press("Escape")
    assert ui.state["phase"] == "running"
    page.locator("#endExamBtnDropdown").click()
    page.locator("#confirmEndBtn").click()
    expect(page.locator("#vnc-frame[src]")).to_have_count(0)
    expect(page.locator("#questionContent")).to_be_empty()
    ui.state.update(
        phase="review",
        desktop=True,
        items=ITEMS,
        seconds=21600,
        final=score("fail"),
        live=score("unknown"),
    )
    expect(page.locator("#examTimer")).to_have_text("360:00")
    page.locator("#reviewTab").click()
    expect(page.locator("#finalScore")).to_contain_text("50%")
    expect(page.locator("#liveScore")).to_contain_text("Pending")
    expect(page.locator("#liveScore")).not_to_contain_text("0/1")
    expect(page.locator("#liveScore")).to_contain_text("Unverified")
    expect(page.locator("#reviewContent")).to_contain_text("No bloom")
    page.locator("#recheckBtn").click()
    expect(page.locator("#liveScore")).to_contain_text("100%")
    expect(page.locator("#finalScore")).to_contain_text("50%")
    ui.state.update(phase="expired", items=[], desktop=False, final=None, live=None)
    expect(page.locator("#vnc-frame[src]")).to_have_count(0)
    expect(page.locator("#reviewContent")).to_be_empty()


def test_server_deadline(ui):
    page = ui.page
    page.locator("#startExamBtn").click()
    expect(page.locator("#mainContainer")).to_be_visible()
    ui.offline = True
    expect(page.locator("#connectionStatus")).to_be_visible()
    ui.offline = False
    ui.state.update(phase="grading", desktop=False, items=[])
    expect(page.locator("#mainContainer")).to_be_hidden()
    expect(page.locator("#vnc-frame[src]")).to_have_count(0)
    assert all(name != "/api/submit" for name, _ in ui.posts)


def test_offline_deadline(ui):
    page = ui.page
    ui.state["seconds"] = 2
    page.locator("#startExamBtn").click()
    expect(page.locator("#mainContainer")).to_be_visible()
    ui.offline = True
    expect(page.locator("#mainContainer")).to_be_hidden()
    expect(page.locator("#questionContent")).to_be_empty()
    expect(page.locator("#vnc-frame[src]")).to_have_count(0)
    assert all(name != "/api/submit" for name, _ in ui.posts)
