"""Validate and align foreground Bash observations without retaining command text."""

import bisect
import re

# Keep this in sync with the redaction rules in lab/command-observer.sh.
CATEGORY = re.compile(
    r"(?:kubectl/(?:get|describe|logs|apply|create|edit|delete|patch|exec|rollout|"
    r"scale|explain|config|wait|run|label|annotate|auth|top|set|drain|cordon|"
    r"uncordon|taint|replace|diff|cp|port-forward|other)|"
    r"ssh/connect|edit/file|cluster/setup|privilege/sudo|shell/other|"
    r"helm/(?:list|install|upgrade|template|status|other)|"
    r"system/(?:inspect|service)|file/(?:inspect|modify)|text/search)"
)
MACHINE = re.compile(r"W(?:0[0-9]|[1-9][0-9])")
ROW = re.compile(r"([0-9]{10}(?:\.[0-9]{1,6})?)\t([0-9]{1,8})\t([0-9]{1,3})\t([^\t]+)")


def parse_observations(raw, machine, start, end):
    if not MACHINE.fullmatch(machine):
        return []
    output = []
    for line in raw[-262144:].splitlines():
        match = ROW.fullmatch(line)
        if not match:
            continue
        timestamp, ms, exit_code, category = match.groups()
        when, duration, status = float(timestamp), int(ms), int(exit_code)
        if (
            start <= when <= end
            and when + duration / 1000 <= end + 0.002
            and status <= 255
            and CATEGORY.fullmatch(category)
        ):
            output.append(
                {
                    "seconds": round(when - start, 3),
                    "duration_ms": duration,
                    "exit": status,
                    "machine": machine,
                    "category": category,
                }
            )
    return output[-4000:]


def align_commands(rows, events, started):
    timestamps = [round(event[0] - started, 3) for event in events]
    result = []
    for row in sorted(rows, key=lambda entry: entry["seconds"])[-6000:]:
        index = bisect.bisect_right(timestamps, row["seconds"]) - 1
        item = events[index][1] if index >= 0 and events[index][2] is True else None
        result.append({**row, "open_item": item})
    return result
