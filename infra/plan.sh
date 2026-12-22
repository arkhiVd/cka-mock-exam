#!/usr/bin/env bash
# Operator only. This reads Azure and writes a new private plan for review.
set -eu
umask 077
cd -- "$(dirname -- "$0")"
if [[ $# != 1 || ! $1 =~ ^[a-z0-9]{8,16}$ ]]; then
    echo "Pass one approved run ID." >&2
    exit 2
fi
run_dir="$PWD/../.private/infra/$1"
inputs="$run_dir/run.tfvars.json"
plan="$run_dir/lab.tfplan"
state="$run_dir/terraform.tfstate"
if compgen -G '*.tfvars*' >/dev/null || [[ -e "$plan" || -L "$plan" || -e "$state" || -L "$state" ]]; then
    echo "Use a fresh private run directory and keep inputs outside the module." >&2
    exit 2
fi
if ! python3 - "$inputs" "$1" 2>/dev/null <<'PY'
import json
import os
import pathlib
import sys

def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)

path = pathlib.Path(sys.argv[1])
for item in [path, path.parent, path.parent.parent, path.parent.parent.parent]:
    if item.is_symlink() or item.stat().st_uid != os.getuid():
        sys.exit(1)
if any(item.stat().st_mode & 0o077 for item in [path, path.parent]) or not path.is_file():
    sys.exit(1)
data = json.loads(path.read_text(), object_pairs_hook=unique)
required = {
    "subscription_id", "resource_group_name", "location", "owner",
    "run_id", "expires_at", "admin_cidr", "candidate_cidr",
    "admin_ssh_public_key", "image_version", "vm_size", "target_count",
}
if not required <= data.keys() <= required | {"target_vm_size", "accelerated_networking", "candidate_ssh_public_key"}:
    sys.exit(1)
if data["run_id"] != sys.argv[2] or type(data["target_count"]) is not int:
    sys.exit(1)
if data["target_count"] and not data.get("target_vm_size"):
    sys.exit(1)
PY
then
    echo "Check private input permissions, run ID and required fields." >&2
    exit 2
fi
# Reject implicit CLI flags, variables, workspaces and debug logging.
for key in "${!TF_@}"; do unset "$key"; done
export CHECKPOINT_DISABLE=1
if ! terraform plan -input=false -no-color -state="$state" -out="$plan" -var-file="$inputs" >/dev/null 2>&1; then
    echo "Planning failed. Check access, provider initialization, quota and inputs privately." >&2
    exit 1
fi
echo "Private plan saved for review. Confirm the plan, cost and cleanup before proceeding."
