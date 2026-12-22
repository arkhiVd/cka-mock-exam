# Disposable host

This module creates one on-demand Linux host in an existing resource group.
It never manages the group or assigns roles. [AzureRM 5.16.0](https://github.com/hashicorp/terraform-provider-azurerm/blob/v5.16.0/website/docs/index.html.markdown)
uses the specified subscription with provider registration disabled.
Verify that Compute and Network are registered and that the scoped identity
can provision resources in the approved group. No account changes belong here.

## Local checks

Use Terraform 1.15.8. For a fresh checkout, install the locked provider with
`terraform -chdir=infra init -backend=false -lockfile=readonly`. Put Python 3,
TFLint 0.66.0 and Trivy 0.77.0 on PATH. The check also looks in the ignored
`infra/.terraform/tools` directory. Run `make infra-check` from the project
root. It uses a mock provider and Trivy's bundled policies. Review logs under
`.private/logs/infra-*`. Keep the lock file in Git.

Trivy reports two medium findings. AZU-0068 checks for a filter on the interface.
The subnet filter attaches before any interface and stays through deletion.
AZU-0076 flags the host's public IP. The filter permits only SSH from the two
specified IPv4 sources and denies other inbound traffic, including default
virtual network traffic. Review both findings in the actual plan.

## Operator inputs

Use a fresh `.private/infra/<run_id>/` directory with mode 0700 and a
`run.tfvars.json` file with mode 0600. Supply the following JSON fields.

| Fields | Meaning |
| --- | --- |
| `subscription_id`, `resource_group_name`, `location` | Approved subscription UUID, existing group and short region code |
| `run_id`, `owner`, `expires_at` | Unique 8 to 16 lowercase alphanumeric ID, opaque owner tag and UTC deadline ending in Z |
| `admin_cidr`, `candidate_cidr` | Two public IPv4 /32 strings. They can match. |
| `admin_ssh_public_key`, `candidate_ssh_public_key` | Separate OpenSSH public keys for the operator and restricted candidate tunnel |
| `image_version` | Exact regional numeric build of [Canonical Ubuntu 24.04 LTS Server, Gen2 AMD64](https://documentation.ubuntu.com/azure/azure-how-to/instances/find-ubuntu-images/) |
| `vm_size`, `accelerated_networking` | Approved SKU and optional acceleration flag, true by default for every interface |
| `target_count`, `target_vm_size` | Explicitly set count to 0 for a single host. Any private VMs require a separate size and quota check. |

Verify temporary storage on the chosen SKU and mount it during bootstrap.
Scratch data can disappear. Keep evidence off the VMs. Check guest support
on the actual host. Extra private VMs only accept SSH from the host, have no
explicit internet egress and need staged software or a tunnel. The subnet
uses 10.42.0.0/24. Avoid overlaps in guest networking.

## Private review and cleanup

Keep credentials in the protected operator environment. With separate approval
for a live read, `infra/plan.sh <run_id>` writes `lab.tfplan` beside the inputs.
Review the full plan privately. Stop on any unexpected resource, change,
replacement or deletion. Confirm identity, cost, quota and remaining time.
A tag alone cannot remove resources. Arm and verify independent cleanup against
the exact reviewed plan before allocation. Recheck the deadline at execution.

Use the same run's absolute `terraform.tfstate` path for all local backend
operations. State and plan data include addresses and the public key. Protect
both like the inputs. The sensitive outputs `host_public_ip` and `private_ips`
support bootstrap. Provision the restricted candidate tunnel separately.
Never give the learner the setup account or its private key.

After preserving evidence, reconcile the run ledger and review a teardown plan
against that same state. Remove only recorded assets under explicit authority.
Check for orphaned OS disks and reserved IPs after deletion, including after a
partial failure. Keep expiry active until inventory confirms zero remaining
assets. Leave the group and other runs untouched.
