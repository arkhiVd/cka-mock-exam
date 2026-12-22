"""Export a completed lab's compact coaching report to the operator machine."""

import argparse
import ipaddress
import json
import math
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulator.engine import save  # noqa: E402
from simulator.observations import CATEGORY, MACHINE  # noqa: E402
from simulator.report import coach  # noqa: E402

REMOTE_SUMMARY = "/mnt/practice/run/summary.json"
ACTIVITY_TTL = 7 * 86400


def activity_report(summary):
    submitted = summary["submitted"]
    if not math.isfinite(submitted) or submitted > time.time() + 60:
        raise ValueError("Invalid submission time.")
    if "activity" not in summary or time.time() >= submitted + ACTIVITY_TTL:
        return None
    events = []
    previous = -1
    for offset, item_id, activity in summary["activity"]:
        if (
            type(offset) not in (int, float)
            or not math.isfinite(offset)
            or not 0 <= offset <= summary["elapsed"] + 0.001
            or offset < previous
            or item_id not in summary["items"]
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", item_id)
        ):
            raise ValueError("Invalid activity record.")
        if activity is True:
            kind = "foreground"
        elif activity is False:
            kind = "poll_gap"
        elif activity == "background":
            kind = "background"
        else:
            raise ValueError("Invalid activity classification.")
        events.append({"seconds": offset, "item": item_id, "state": kind})
        previous = offset
    detail = {"expires": submitted + ACTIVITY_TTL, "events": events}
    if "commands" in summary:
        observed = summary["commands"]
        read, expected = observed["sources_read"], observed["sources_expected"]
        if type(read) is not int or type(expected) is not int or not 0 <= read <= expected <= 10:
            raise ValueError("Invalid command observation coverage.")
        rows = []
        for row in observed["rows"]:
            offset, duration, status = row["seconds"], row["duration_ms"], row["exit"]
            machine, category, opened = row["machine"], row["category"], row["open_item"]
            if (
                type(offset) not in (float, int)
                or not math.isfinite(offset)
                or not 0 <= offset <= summary["elapsed"] + 0.001
                or type(duration) is not int
                or not 0 <= duration <= (summary["elapsed"] - offset) * 1000 + 3
                or type(status) is not int
                or not 0 <= status <= 255
                or not MACHINE.fullmatch(machine)
                or not CATEGORY.fullmatch(category)
                or (opened is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", opened))
                or (opened is not None and opened not in summary["items"])
            ):
                raise ValueError("Invalid command observation.")
            rows.append(
                dict(
                    seconds=offset,
                    duration_ms=duration,
                    exit=status,
                    machine=machine,
                    category=category,
                    open_item=opened,
                )
            )
        detail["commands"] = {
            "rows": rows,
            "sources_read": read,
            "sources_expected": expected,
            "limits": "Completed foreground Bash lines only. The clock includes interactive waiting. "
            "The open item is context, and command durations can overlap.",
        }
    return detail


def prune_activity(root, now):
    reports = root / ".private" / "reports"
    if reports.is_symlink() or not reports.is_dir():
        return
    for path in reports.glob("*.activity.json"):
        if path.is_symlink() or not re.fullmatch(r"[a-z0-9]{8,16}\.activity\.json", path.name):
            continue
        if json.loads(path.read_text())["expires"] <= now:
            path.unlink(missing_ok=True)


def export_report(root, run_id):
    if not re.fullmatch(r"[a-z0-9]{8,16}", run_id):
        raise ValueError("Invalid run ID.")
    private = root / ".private"
    run = private / "infra" / run_id
    state_file = run / "terraform.tfstate"
    key = run / "operator"
    known = run / "known_hosts"
    for path in (state_file, key, known):
        if path.resolve() != path or not path.is_file():
            raise ValueError("Missing private operator configuration.")
    state = json.loads(state_file.read_text())
    host = str(ipaddress.IPv4Address(state["outputs"]["host_public_ip"]["value"]))
    command = [
        "ssh",
        "-T",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UserKnownHostsFile=" + str(known),
        "-i",
        str(key),
        "labadmin@" + host,
        f"test -f {REMOTE_SUMMARY} && test ! -L {REMOTE_SUMMARY} && cat {REMOTE_SUMMARY}",
    ]
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )
    # The coordinator writes the summary atomically after its first grading pass.
    summary = json.loads(result.stdout)
    if type(summary["submitted"]) not in (int, float):
        raise ValueError("Summary is incomplete.")
    report = coach(summary)
    activity = activity_report(summary)
    reports = private / "reports"
    reports.mkdir(mode=0o700, exist_ok=True)
    info = reports.lstat()
    if (
        reports.resolve() != reports
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("Report directory must be owner-only.")
    save(reports / (run_id + ".json"), report)
    sidecar = reports / (run_id + ".activity.json")
    if activity is not None:
        save(sidecar, activity)
    else:
        sidecar.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--run-id")
    action.add_argument("--prune-activity", action="store_true")
    args = parser.parse_args()
    try:
        if args.prune_activity:
            prune_activity(ROOT, time.time())
            return 0
        export_report(ROOT, args.run_id)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        print(
            "Report export failed. Check operator access and grading completion.", file=sys.stderr
        )
        return 1
    print("Private report exported.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
