# Deployment guide

Run the local smoke test first. Keep each learner run separate. Use the bundled mock for a complete practice attempt, or validate the checks in a pack you author.

## Run the bundled mock

The [bundled mock](packs/mock-01/README.md) is an exam pack for the real Azure deployment, separate from the local smoke test. Provision one x86 Azure host with nested virtualization and scratch storage. Five nested guests need about 20 GiB of guest memory in total, so leave room for the host and desktop. A four-vCPU, 32-GiB host with adequate scratch space was used for the rehearsal. Use an available supported SKU and verify your own quota and costs.

Follow the Terraform and lease steps below. Keep the public candidate and environment files on the operator machine, and give the learner only the restricted tunnel and browser. For a blind attempt, avoid opening either pack file before Start.

```sh
.venv/bin/python web/build.py
.venv/bin/python lab/azure.py --run-id "$run_id" \
  --pack packs/mock-01/candidate.json --lab packs/mock-01/environment.json
```

The engine starts the 120-minute clock when the learner clicks Start.

## Author your own pack

Store both files under the ignored `.private` directory.

| File | Format |
| --- | --- |
| Candidate pack | JSON object with `name` and `items`. Each item has an opaque `id`, a `title`, a plain-text `body` and an SSH `target` matching a route. Inline backticks indicate text the learner may copy. |
| Lab plan | JSON object with `schema: 1`, `desktop`, `machines`, `routes` and `items`. Map each candidate route to a machine, and each candidate item ID to its operator-only `setup` and `checks` arrays. |

For the built-in Azure deployment, use guest aliases `room1` through `room9` as needed. Guest `roomN` has `ip` equal to `10.42.0.1N`, `port` 22, `user` equal to `labworker`, and `key` equal to `access`. The launcher provisions the guest access key. The `desktop` field is a Docker container name unique to this run.

Each setup and check has `machine` and `script` fields, an optional `root` boolean and an optional `timeout` in seconds. Each check also has a learner-facing `label` and may supply `note_fail` and `note_unknown`. Use read-only outcome checks. Exit 0 means pass, 1 means a verified miss, and any other status means the outcome could not be verified. Setup and check scripts run on your lab guests with operator access, so author and inspect them yourself. See [schema validation](simulator/labplan.py) for the accepted fields.

```sh
.venv/bin/python lab/authoring_check.py --pack .private/pack.json --lab .private/lab.json --strict
```

## Plan, provision and start

1. Use your own authorized Azure resource group and scoped CLI login. Confirm regional quota, SKU support for nested virtualization and temporary storage, provider registration and costs. Install Terraform and read the [input reference](infra/README.md). Choose a fresh run ID and an expiry that leaves time for setup, the default 120-minute attempt, grading and six-hour review.
2. In `.private/infra/<run_id>/`, keep mode-0600 inputs and separate operator and candidate key pairs. Name their private files `operator` and `candidate`. In the input JSON supply the corresponding public keys and the approved individual IPv4 source addresses for SSH. The candidate key permits a local forward to the simulator. Keep the operator key for management.
3. Initialize the locked Terraform provider and save a plan with `bash infra/plan.sh "$run_id"`. Read it privately. Follow the [lease runbook](ops/lease.md) to create the approval record, arm cleanup and validate the exact reviewed plan before applying it. Use the same absolute state path throughout. Attest the new resources after apply.
4. Build the browser bundle with `.venv/bin/python web/build.py`. Use the bundled invocation above for Mock 01. For your own pack, run the deployment with your private pack paths and the same run ID.

```sh
.venv/bin/python lab/azure.py --run-id "$run_id" --pack .private/pack.json --lab .private/lab.json
```

Wait for readiness. The deployment writes connection instructions under `.private/cloud` for the restricted candidate key. Verify the SSH host key on the candidate's machine before connecting. Start the exam from the browser. A learner launch enforces the lease cutoff so the full review can fit.

## Export and clean up

After submission, export the owner-only report with `.venv/bin/python lab/export_report.py --run-id "$run_id"` from the operator machine before teardown. Repeat after interactive review to capture the latest comparison. Sanitized command activity is stored separately. Schedule `.venv/bin/python lab/export_report.py --prune-activity` on the operator machine to remove expired detailed files after seven days. Keep private inputs, reports, keys and state out of version control.

When finished, review and execute a destroy plan against the same state, verify Azure shows zero resources belonging to the run and retire its expiry timer. See the [cleanup runbook](ops/lease.md).
