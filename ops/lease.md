# Independent expiry

Use the lease for a single reviewed, create-only plan in the existing approved group.
The local user manager runs the cleanup worker even after logout. It needs a powered,
connected host, a correct clock, Python 3.11 or later at `/usr/bin/python3`, an
already lingering user manager and a working Azure CLI session for that user.
The installer checks lingering and starts a read-only probe through the manager.
It never enables lingering or signs in.

## Before allocation

1. Confirm scope, remaining verified credit, the projected cost including cleanup
   time, and authority for unattended deletion. Set your own spending ceiling.
   The lease enforces time and ownership. It cannot measure charges or enforce a
   dollar cap. Keep a separate cost record and stop early enough to reconcile it.
2. Use a fresh random run ID. Inspect the saved plan privately and confirm the exact
   subscription, group, location, owner, machine count and generated names. Require
   only creates from the reviewed module. Reject imports, group management and
   other changes. Choose a UTC expiry for this run and leave time for several
   cleanup attempts before your authorized window ends. The worker starts cleanup
   at the chosen expiry. Provider deletion can take additional time.
3. In `.private/cloud/approved.json`, store a single JSON object. Copy only
   `subscription_id`, `resource_group_name`, `location`, `owner`, `run_id`,
   `expires_at` and integer `target_count` from the reviewed inputs. Use UTC
   with seconds in `YYYY-MM-DDTHH:MM:SSZ` format. Add `cleanup_approved` set to
   boolean true and `plan_sha256` set to the lowercase hexadecimal SHA-256 digest
   of the reviewed `.private/infra/<run_id>/lab.tfplan`. Keep the approval,
   plan and `run.tfvars.json` files at mode 0600 and directories at 0700.
   The digest binds the reviewed binary. The worker does not inspect its contents.
4. With explicit permission to install the user timer, run the following from
   the repository root. The argument is the approved opaque ID.

   ```sh
   python3 ops/lease.py arm "$run_id"
   python3 ops/lease.py check "$run_id"
   ```

   Stop on any failure. Use the check immediately before the separately authorized
   apply of that exact saved plan. Neither operation starts an apply. Do not
   allocate until the automatic cleanup rehearsal has passed. An activation
   failure can leave a timer installed. Keep the private directory, verify the
   group is clear and inspect the two generated unit files before retiring it.

After provisioning, run the following while still supervising the deployment.
It reads every expected resource, verifies ownership and records disk bindings.
A failure requires investigation before leaving the host unattended.

```sh
python3 ops/lease.py attest "$run_id"
```

## How cleanup works

The timer and service live in `~/.config/systemd/user`. The worker snapshot,
ledger and aggregate event log live under `.private/leases/<run_id>/`.
Keep this directory in place until retirement. Changing the working tree or
replacing the approval file does not revoke an armed lease. Protect the account
and the directory from other writers.

The timer wakes at expiry and every five minutes. A persistent calendar timer
catches missed events on restart. The worker checks the group and records disk
bindings before expiry. It derives the exact resource IDs from the module naming
rules. It checks all discovered assets before deletion and rechecks each target
immediately before requesting deletion. It never deletes a group. An untagged
system disk needs a verified machine, reciprocal attachment and a saved unique
disk ID. A changed disk ID or conflicting tag blocks removal. Missing credentials,
unexpected dependencies or ambiguous ownership require operator attention.
The timer retries after interruption and keeps checking after an empty result
in case a delayed creation appears.

## Rehearsal and retirement

The local tests replay the generated service in a fresh process against a fake
CLI, including expiry, ownership conflicts and interrupted deletion. They do
not prove provider behavior or user-manager availability. Before unattended use,
verify the timer in the approved environment, check that the manager can read
the intended group and supervise the authorized disposable rehearsal. Confirm
the disk bindings, cleanup events and an independent empty inventory. Keep a
person available to resolve rejected requests or lost access.

For normal early teardown, review the Terraform destroy plan and follow the
approved cleanup process. If expiry already removed resources, reconcile local
state with the provider before any further Terraform operation. Never reapply
to reconcile a deletion. Stop all writers, wait for pending provider operations,
and independently confirm that no run assets remain. Then retire the timer.

```sh
python3 ops/lease.py retire "$run_id"
```

Retirement checks inventory under a local lock and removes the matching unit
files only. Preserve the private evidence and never reuse the run ID.
