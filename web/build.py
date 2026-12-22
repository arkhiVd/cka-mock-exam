"""Build the private CK-X adaptation offline from an explicit list of inputs."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHECKOUT = Path(os.environ.get("CKX_SOURCE", ROOT.parent / ".private/research/CK-X"))
REVISION = "fef44a7f4421c144ad33db7635e18f7196b8f5b0"


def upstream(path: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(CHECKOUT), "cat-file", "blob", f"{REVISION}:{path}"],
        encoding="utf-8",
    )


def fragment(source: str, start: str, end: str) -> str:
    """Extract audited sections. Missing anchors must fail the build."""
    first = source.index(start)
    return source[first : source.index(end, first)].rstrip() + "\n"


def main():
    license_text = upstream("LICENSE")
    if license_text != (ROOT / "LICENSE").read_text():
        raise ValueError("License differs from the pinned revision")
    public = "app/public/"
    css = upstream(public + "css/exam.css")
    resizer = upstream(public + "js/panel-resizer.js").replace("debug: true", "debug: false")
    timer = upstream(public + "js/components/ui-utils.js")
    # No browser-owned clock, facilitator client, renderer, tracker or grading code.
    base = (
        fragment(css, "body {", ".btn-custom {")
        + fragment(css, ".main-container {", ".info-box {")
        + fragment(css, ".terminal-container {", ".terminal-controls {")
        + fragment(css, ".panel-divider {", "/* Divider hint")
        + fragment(css, ".no-select {", "/* Add a class")
    )
    notice = f"/* CK-X Simulator, modified from {REVISION}. Copyright (c) 2026 Sailor.sh. See LICENSE.txt */\n"
    assets = {
        "LICENSE.txt": license_text,
        "app.css": notice + base + (ROOT / "app.css").read_text(),
        "app.js": notice
        + resizer
        + "\n"
        + fragment(timer, "function formatTime(", "// Show connection")
        + (ROOT / "app.js").read_text(),
        "index.html": (ROOT / "index.html").read_text(),
    }
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    if out.is_symlink() or any(
        entry.name not in assets or entry.is_symlink() for entry in out.iterdir()
    ):
        raise ValueError("Unexpected web output. Use a clean build directory.")
    for name, text in assets.items():
        (out / name).write_text(text)


if __name__ == "__main__":
    main()
