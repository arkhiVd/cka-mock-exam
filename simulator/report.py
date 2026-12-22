"""Compact, local-only comparison. Active items cannot prove terminal activity."""

import json
from pathlib import Path

from simulator.engine import save


def coach(summary):
    rows = []
    for key, v in summary["items"].items():
        initial = v["final"]
        live = v["live"]
        initial_unknown = initial.get("unknown")
        rows.append(
            {
                "id": key,
                "first": v["first"],
                "return": v["return"],
                "visits": v["visits"],
                "flag": key in summary["flags"],
                "passed": initial["passed"],
                "total": initial["total"],
                "unknown": initial_unknown,
                "remaining": None
                if (summary["final"]["unknown"] if initial_unknown is None else initial_unknown)
                else initial["total"] - initial["passed"],
                "corrected": None
                if summary["live"]["unknown"] or summary["final"]["unknown"]
                else live["passed"] - initial["passed"],
            }
        )
    return {
        "rows": rows,
        "background": summary["background"],
        "disconnected": summary["disconnected"],
        "first_pass_remaining": summary["first_pass_remaining"],
        "unvisited": summary["unvisited"],
        "elapsed": summary["elapsed"],
        "started": summary.get("started"),
        "deadline": summary.get("deadline"),
        "submitted": summary.get("submitted"),
        "scores": {
            phase: {
                k: summary[phase][k]
                for k in ("passed", "total", "unknown", "complete", "percent")
                if k in summary[phase]
            }
            for phase in ("final", "live")
            if phase in summary
        },
        "command_observations": summary.get("command_observations"),
        "limitations": "The open item and browser focus describe the browser. Poll gaps imply missing browser contact. When available, timed Bash categories and machine aliases are in the separate activity export. Points recovered during revisits are unavailable. Corrections compare the timed and review scores.",
    }


def prune(folder, now):
    folder = Path(folder)
    if folder.is_symlink() or not (folder / "summary.json").is_file():
        return False
    summary = json.loads((folder / "summary.json").read_text())
    if now < summary["submitted"] + 7 * 86400:
        return False
    if "activity" in summary or "commands" in summary:
        summary.pop("activity", None)
        summary.pop("commands", None)
        save(folder / "summary.json", summary)
    for name in ("state.json", "activity.jsonl"):
        path = folder / name
        if path.is_file() and not path.is_symlink():
            path.unlink()
    return True


if __name__ == "__main__":
    import argparse
    import time

    parser = argparse.ArgumentParser()
    parser.add_argument("--expire", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / ".private" / "runs"
    for folder in root.glob("pr-????????????"):
        if not (folder / "summary.json").exists():
            continue
        if args.expire:
            prune(folder, time.time())
        else:
            save(folder / "review.json", coach(json.loads((folder / "summary.json").read_text())))
