#!/usr/bin/env bash
# Offline only. Install the locked provider and validation tools separately.
set -eu
umask 077
cd -- "$(dirname -- "$0")"
mkdir -p ../.private/logs
logs=../.private/logs/infra
export CHECKPOINT_DISABLE=1
export PATH="$PATH:$PWD/.terraform/tools"
for tool in terraform tflint trivy; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing offline checker. See the infrastructure README." >&2
        exit 1
    fi
done
if compgen -G '*.tfvars*' >/dev/null; then
    echo "Move local inputs outside the module before testing." >&2
    exit 1
fi
run_check() {
    local name=$1
    shift
    if ! env -i PATH="$PATH" HOME="$HOME" CHECKPOINT_DISABLE=1 "$@" > "$logs-$name.log" 2>&1; then
        echo "Offline check failed ($name). Review the private log." >&2
        exit 1
    fi
}
run_check wrapper python3 -B tests/plan_test.py
run_check format terraform fmt -recursive -check
run_check validate terraform validate -no-color
run_check test terraform test -filter=tests/lab.tftest.hcl -no-color
run_check lint tflint --no-color
run_check security trivy config --skip-check-update --disable-telemetry \
    --skip-dirs .terraform --cache-dir .terraform/trivy-cache --tf-exclude-downloaded-modules \
    --format json --output "$logs-security.json" .
python3 - "$logs-security.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as report:
    results = json.load(report)["Results"]
passed = sum(r.get("MisconfSummary", {}).get("Successes", 0) for r in results)
findings = [m for r in results for m in r.get("Misconfigurations", [])]
print(f"Security checks passed {passed}, findings {len(findings)}")
# Two medium findings are documented in README.md. Reject new or repeated findings.
known = {"AZU-0068", "AZU-0076"}
for finding in findings:
    if finding["ID"] not in known or finding["Severity"] != "MEDIUM":
        sys.exit("Unexpected security finding. Review the private report.")
    known.remove(finding["ID"])
if not passed:
    sys.exit("The scanner did not complete any successful checks.")
PY
grep -E '^Success! [0-9]+ passed, 0 failed\.' "$logs-test.log"
