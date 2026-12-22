/* Private adaptation of CK-X exam.js and components/clipboard-service.js.
 * Copyright (c) 2026 Sailor.sh. See LICENSE. */
const byId = id => document.getElementById(id);
const frame = byId("vnc-frame");
const dropdown = byId("questionDropdown");
const flag = byId("flagQuestionBtn");
const confirmModal = byId("confirmModal");
let state;
let deadline;
let toastTimer;
let polling = false;
let action = "";
let version = 0;
let showingReview = false;

function element(tag, text, className = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
}

function notify(message) {
    clearTimeout(toastTimer);
    byId("toastContainer").textContent = message;
    toastTimer = setTimeout(() => byId("toastContainer").replaceChildren(), 3000);
}

async function request(endpoint, payload) {
    const options = {mode: "same-origin", credentials: "same-origin", cache: "no-store",
                     signal: AbortSignal.timeout(endpoint === "recheck" || endpoint === "submit" ? 60000 : 8000)};
    if (payload) {
        options.method = "POST";
        options.headers = {"Content-Type": "application/json"};
        options.body = JSON.stringify(payload);
    }
    const response = await fetch("/api/" + endpoint, options);
    if (!response.ok) throw new Error("Request failed");
    if (endpoint !== "copy" && endpoint !== "focus") return response.json();
}

async function poll() {
    if (polling || action) return;
    polling = true;
    const before = version;
    try {
        const next = await request("state");
        if (before === version) render(next);
    } catch {
        if (before === version) byId("connectionStatus").hidden = false;
    } finally {
        polling = false;
    }
}

async function change(endpoint, payload = {}) {
    if (action) return;
    action = endpoint;
    version++; // Discard a read that raced this write.
    controls();
    if (endpoint === "submit") {
        confirmModal.close();
        lock("Submitting…", "Waiting for the server to confirm submission.");
    }
    try {
        render(await request(endpoint, payload));
    } catch {
        byId("connectionStatus").hidden = false;
        notify("Could not confirm the change. Checking the session…");
        if (state?.current) dropdown.value = state.current;
    } finally {
        action = "";
        controls();
        if (!byId("connectionStatus").hidden) poll();
    }
}

function lock(title, message) {
    confirmModal.close();
    byId("controls").hidden = byId("mainContainer").hidden = true;
    byId("lobby").hidden = false;
    byId("lobbyTitle").textContent = title;
    byId("lobbyText").textContent = message;
    byId("startExamBtn").hidden = true;
    frame.removeAttribute("src");
    dropdown.replaceChildren();
    byId("questionContent").replaceChildren();
    byId("reviewContent").replaceChildren();
    showingReview = false;
}

function clock() {
    if (byId("mainContainer").hidden) return;
    const remaining = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
    byId("examTimer").textContent = formatTime(remaining);
    byId("examTimer").classList.toggle("urgent", remaining <= 600);
    // Stop displaying the workspace if offline. Only the server may end or score an attempt.
    if (!remaining) {
        lock("Time is up", "Checking the session…");
        poll();
    }
}

function render(next) {
    const previous = state;
    state = next;
    byId("connectionStatus").hidden = true;
    const review = next.phase === "review";
    if (next.phase !== "running" && !review) {
        const screens = {
            preparing: ["Preparing the desktop", "The timer starts when you choose Start exam."],
            ready: [next.name, `You have ${next.duration / 60} minutes. The clock keeps running if you leave. You can return to this page to reconnect.`],
            grading: ["Scoring your attempt", "The desktop is locked. Review opens when scoring finishes."],
            expired: ["Review has ended", "The desktop is closed."],
            error: ["Session unavailable", "We could not load this session. Retrying…"]
        };
        lock(...(screens[next.phase] || screens.error));
        byId("startExamBtn").hidden = next.phase !== "ready";
        return;
    }
    const fresh = previous?.phase !== next.phase || byId("mainContainer").hidden;
    if (fresh) {
        confirmModal.close();
        frame.removeAttribute("src");
        showingReview = review;
        byId("lobby").hidden = true;
        byId("controls").hidden = byId("mainContainer").hidden = false;
        byId("clockLabel").textContent = review ? "Review left" : "Time left";
        byId("endExamBtnDropdown").hidden = flag.hidden = review;
        byId("reviewTabs").hidden = !review;
        dropdown.replaceChildren(...next.items.map((item, index) =>
            new Option(`Question ${index + 1} of ${next.items.length}`, item.id)));
        if (!review) focusChanged();
    }
    deadline = performance.now() + next.seconds * 1000;
    clock();
    if (byId("mainContainer").hidden) return;
    if (!next.desktop) frame.removeAttribute("src");
    else if (!frame.hasAttribute("src")) frame.src = "/desktop/";
    frame.hidden = byId("reconnectVncBtn").disabled = !next.desktop;
    byId("desktopMessage").hidden = next.desktop;
    const switched = fresh || previous.current !== next.current;
    if (switched) question(next.items.find(item => item.id === next.current));
    if (review && (switched || JSON.stringify([next.final, next.live]) !== JSON.stringify([previous.final, previous.live]))) {
        results(next);
    } else if (!review) {
        byId("reviewContent").replaceChildren();
    }
    controls();
}

function controls() {
    const busy = !!action;
    byId("startExamBtn").disabled = byId("endExamBtnDropdown").disabled = busy;
    byId("recheckBtn").disabled = busy;
    byId("recheckBtn").textContent = action === "recheck" ? "Checking…" : "Check again";
    if (byId("mainContainer").hidden) return;
    const {items, current, flags} = state;
    const index = items.findIndex(item => item.id === current);
    byId("prevBtn").disabled = busy || index <= 0;
    byId("nextBtn").disabled = busy || index >= items.length - 1;
    dropdown.disabled = flag.disabled = busy;
    dropdown.value = current;
    for (const [i, option] of Array.from(dropdown.options).entries()) {
        const label = `Question ${i + 1} of ${items.length}${flags.includes(option.value) ? " ⚑" : ""}`;
        if (option.text !== label) option.text = label;
    }
    flag.setAttribute("aria-pressed", flags.includes(current));
    flag.textContent = flags.includes(current) ? "Unflag" : "Flag";
    byId("questionContent").hidden = showingReview;
    byId("reviewPane").hidden = !showingReview;
    byId("reviewTab").setAttribute("aria-pressed", showingReview);
    byId("questionTab").setAttribute("aria-pressed", !showingReview);
}

function copyButton(text) {
    const button = element("button", text, "inline-code");
    button.title = "Copy to the remote desktop";
    return button;
}

function question(item) {
    const panel = byId("questionContent");
    panel.replaceChildren(element("h2", item.title));
    if (item.target) {
        panel.append(element("div", "Destination", "eyebrow"));
        const destination = copyButton("ssh " + item.target);
        destination.classList.add("target");
        panel.append(destination);
    }
    const body = element("div", "", "question-body");
    // Treat all pack text as plain text, including HTML and unmatched delimiters.
    item.body.split(/`([^`\r\n]+)`/g).forEach((part, index) =>
        body.append(index % 2 ? copyButton(part) : part));
    panel.append(body, element("p", "Click highlighted text to copy it. Paste in the desktop when ready.", "help"));
    panel.scrollTop = 0;
}

// CK-X delegated inline copy. Wait for the remote clipboard, never send keystrokes.
byId("questionContent").addEventListener("click", async event => {
    if (!event.target.matches(".inline-code")) return;
    try {
        await request("copy", {text: event.target.textContent});
        notify("Copied to the desktop clipboard.");
    } catch {
        notify("Could not confirm the copy. Try again before pasting.");
    }
});

function results({current, items, final, live}) {
    const panel = byId("reviewContent");
    panel.replaceChildren(element("h2", items.find(item => item.id === current).title));
    for (const [title, score, id] of [["Timed result", final, "finalScore"], ["Live result", live, "liveScore"]]) {
        const section = element("section", "", "score");
        section.id = id;
        const heading = element("h3", title);
        heading.append(element("strong", score?.percent == null ? "Pending" : `${score.percent}%`));
        section.append(heading);
        if (score) {
            section.append(element("p", `Checks passed · ${score.passed}/${score.total}`));
            section.append(element("p", `Questions complete · ${score.complete}/${items.length}`));
            if (score.unknown) section.append(element("p", `Missing evidence · ${score.unknown}`));
            const item = score.items.find(row => row.id === current);
            if (item) {
                const subtotal = item.checks.some(check => check.status === "unknown")
                    ? "Pending" : `${item.passed}/${item.total}`;
                section.append(element("p", `This question · ${subtotal}`));
                for (const check of item.checks) {
                    const mark = {pass:"✓ Passed", fail:"✗ Missed", unknown:"? Unverified"}[check.status];
                    section.append(element("div", mark + " · " + check.label, check.status));
                    if (check.note) section.append(element("p", check.note));
                }
            }
        }
        panel.append(section);
    }
    byId("reviewPane").scrollTop = 0;
}

function visit(offset) {
    const item = state.items[dropdown.selectedIndex + offset];
    if (item) change("visit", {id: item.id});
}

function focusChanged() {
    if (state?.phase !== "running") return;
    // Clicking inside the remote desktop can blur the outer window.
    const active = !document.hidden && document.hasFocus();
    request("focus", {active}).catch(() => {});
}

byId("startExamBtn").onclick = () => change("start");
byId("endExamBtnDropdown").onclick = () => confirmModal.showModal();
byId("confirmEndBtn").onclick = () => change("submit");
byId("prevBtn").onclick = () => visit(-1);
byId("nextBtn").onclick = () => visit(1);
dropdown.onchange = () => visit(0);
flag.onclick = () => change("flag", {id: state.current});
byId("reconnectVncBtn").onclick = () => { frame.src = "/desktop/"; };
byId("fullscreenVncBtn").onclick = async () => {
    try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
    } catch {
        notify("Full screen is unavailable in this browser.");
    }
};
byId("reviewTab").onclick = () => { showingReview = true; controls(); };
byId("questionTab").onclick = () => { showingReview = false; controls(); };
byId("recheckBtn").onclick = () => change("recheck");
byId("panelDivider").onkeydown = event => {
    const resizer = window.panelResizer;
    if (event.key === "Enter") return resizer.resetPanels();
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const width = resizer.leftPanel.offsetWidth + (event.key === "ArrowLeft" ? -24 : 24);
    resizer.leftPanel.style.width = Math.max(320, Math.min(width, resizer.container.offsetWidth - 310)) + "px";
    localStorage.setItem(resizer.storageKey, resizer.leftPanel.style.width);
};

document.addEventListener("visibilitychange", () => {
    focusChanged();
    if (!document.hidden) poll();
});
window.addEventListener("focus", focusChanged);
window.addEventListener("blur", () => setTimeout(focusChanged, 0));
setInterval(poll, 1000);
setInterval(clock, 250);
poll();
