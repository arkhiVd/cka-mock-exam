"""Validate a private pack and lab plan without printing their content.

The summary reports counts, opaque IDs and generic warning categories. It is
meant to run in the private authoring workspace before a disposable dry run.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulator.engine import load_pack  # noqa: E402
from simulator.labplan import load_plan  # noqa: E402

EARLY_EXIT = re.compile(r"(^|[;&|]\s*)exit(?:\s|$)")
MUTATING = re.compile(
    r"(?m)(?:^|[;&|]\s*)(?:sudo\s+)?(?:"
    r"rm|mv|cp|touch|install|tee|mkdir|chmod|chown|truncate|dd|"
    r"apt|apt-get|systemctl|docker|curl|wget|git|"
    r"kubectl\s+(?:apply|delete|patch|create|replace|edit|scale|rollout)|"
    r"sed\s+-i|perl\s+-i|python3?\s+-c"
    r")\b"
)


def inspect(pack, plan):
    checks = []
    setups = []
    for item in pack["items"]:
        block = plan["items"][item["id"]]
        setups.extend((item["id"], n, step) for n, step in enumerate(block["setup"]))
        checks.extend((item["id"], n, step) for n, step in enumerate(block["checks"]))
    bash_failures = []
    for kind, steps in (("setup", setups), ("check", checks)):
        for item_id, index, step in steps:
            done = subprocess.run(
                ["bash", "-n", "-s"],
                input=step["script"].encode(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if done.returncode != 0:
                bash_failures.append(f"{kind}:{item_id}:{index}")
    early_exits = [item_id for item_id, _, step in checks if EARLY_EXIT.search(step["script"])]
    mutating = [item_id for item_id, _, step in checks if MUTATING.search(step["script"])]
    elapsed = sum(step.get("timeout", 30) for _, _, step in checks)
    labels = [step["label"] for _, _, step in checks]
    return {
        "items": len(pack["items"]),
        "routes": len(plan["routes"]),
        "machines": len(plan["machines"]),
        "setup_steps": len(setups),
        "checks": len(checks),
        "items_without_setup": sum(not block["setup"] for block in plan["items"].values()),
        "max_check_timeout_seconds": max(
            (step.get("timeout", 30) for _, _, step in checks), default=0
        ),
        "summed_check_timeout_seconds": elapsed,
        "duplicate_labels": len(labels) - len(set(labels)),
        "bash_failures": bash_failures,
        "early_exit_items": sorted(set(early_exits)),
        "mutating_check_items": sorted(set(mutating)),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", required=True)
    parser.add_argument("--lab", required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        pack = load_pack(args.pack)
        plan = load_plan(args.lab, pack["items"])
    except (OSError, ValueError):
        print("Inputs did not pass validation.")
        raise SystemExit(1) from None
    report = inspect(pack, plan)
    print(json.dumps(report, sort_keys=True))
    warnings = (
        report["items_without_setup"]
        or report["max_check_timeout_seconds"] > 30
        or report["duplicate_labels"]
        or report["early_exit_items"]
        or report["mutating_check_items"]
    )
    if report["bash_failures"] or (args.strict and warnings):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
