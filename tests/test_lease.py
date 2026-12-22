"""Temporary user directory, fictional cloud and controlled UTC clock only."""

import hashlib
import json
import shlex
import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ops import lease


@pytest.fixture
def lab(tmp_path, monkeypatch):
    clock = [datetime(2001, 12, 22, tzinfo=UTC)]
    monkeypatch.setattr(lease, "now", lambda: clock[0])
    monkeypatch.setattr(lease, "PRIVATE", tmp_path)
    monkeypatch.setattr(lease, "UNITS", tmp_path / "units")
    monkeypatch.setattr(lease.shutil, "which", lambda _: "/fake/az")
    cfg = dict(
        subscription_id="00000000-0000-0000-0000-000000000001",
        resource_group_name="demo",
        location="example",
        run_id="demo1234",
        owner="example",
        expires_at="2001-12-22T01:30:00Z",
        target_count=0,
    )
    key = cfg["run_id"]
    directory = tmp_path / "infra" / key
    directory.mkdir(parents=True, mode=0o700)
    plan = directory / "lab.tfplan"
    plan.write_bytes(b"reviewed")
    inputs = directory / "run.tfvars.json"
    inputs.write_text(json.dumps(cfg))
    approved = tmp_path / "cloud" / "approved.json"
    approved.parent.mkdir()
    approved.write_text(
        json.dumps(
            dict(
                cfg,
                cleanup_approved=True,
                plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
            )
        )
    )
    for path in [plan, approved, inputs]:
        path.chmod(0o600)
    expected = lease.assets(cfg)
    live = {}
    removed = []
    calls = []

    def command(*args):
        calls.append(args)
        if args[0] == "loginctl":
            return "yes"
        if args[0] == "systemctl":
            if args[2] == "start":
                lease.tick(tmp_path / "leases" / key)
            return ""
        assert args[0] == lease.shutil.which("az")
        if args[1:3] == ("vm", "extension"):
            return "[]"
        if args[1:3] == ("group", "show"):
            return json.dumps({"id": lease.group(cfg)})
        if args[1:3] == ("resource", "list"):
            return json.dumps(list(live.values()))
        rid = args[args.index("--ids") + 1]
        if args[1:3] == ("resource", "show"):
            return json.dumps(live[rid])
        assert args[1:3] == ("resource", "delete")
        assert rid in expected
        removed.append(rid)
        del live[rid]
        if expected[rid] == "vm":
            live[list(expected)[1]].pop("managedBy", None)
        return ""

    monkeypatch.setattr(lease, "command", command)

    def create():
        for rid in expected:
            live[rid] = {
                "id": rid,
                "tags": lease.tags(cfg),
                "location": "example",
                "properties": {},
            }
            if expected[rid] == "disk":
                live[rid]["managedBy"] = next(iter(expected))
                live[rid]["properties"]["uniqueId"] = "original"
            if expected[rid] == "vm":
                live[rid]["properties"] = {
                    "storageProfile": {"osDisk": {"managedDisk": {"id": list(expected)[1]}}},
                    "networkProfile": {"networkInterfaces": [{"id": list(expected)[2]}]},
                }

    def expire():
        clock[0] = datetime(2001, 12, 22, 1, 30, tzinfo=UTC)

    return SimpleNamespace(
        key=key,
        cfg=cfg,
        approved=approved,
        plan=plan,
        live=live,
        removed=removed,
        calls=calls,
        create=create,
        expire=expire,
        directory=tmp_path / "leases" / key,
        expected=expected,
    )


def test_independent_timer_and_partial_apply(lab):
    lease.arm(lab.key)
    lease.check(lab.key)
    timer = next(lease.UNITS.glob("*.timer")).read_text()
    assert "Persistent=true" in timer and "2001-12-22 01:30:00 UTC" in timer
    service = next(lease.UNITS.glob("*.service")).read_text()
    assert str(lab.directory / "lease.py") in service
    assert any(c[2:4] == ("enable", "--now") for c in lab.calls if c[0] == "systemctl")
    lab.create()
    del lab.live[next(iter(lab.expected))]
    lab.live[list(lab.expected)[1]].pop("managedBy")
    lease.tick(lab.directory)
    assert not lab.removed
    lab.expire()
    lab.plan.unlink()
    lab.approved.unlink()
    lease.tick(lab.directory)
    assert lab.removed == list(lab.expected)[1:]
    lease.tick(lab.directory)
    assert not lab.live
    lease.retire(lab.key)
    assert not list(lease.UNITS.glob("*.timer"))


@pytest.mark.parametrize("field", ["owner", "run_id", "managed_by", "expires_at"])
def test_rejects_wrong_owner_before_any_delete(lab, field):
    lease.arm(lab.key)
    lab.create()
    lab.expire()
    del lab.live[list(lab.expected)[-1]]["tags"][field]
    with pytest.raises(lease.Refused):
        lease.tick(lab.directory)
    assert not lab.removed


def test_collision_even_with_matching_tags(lab):
    lab.create()
    with pytest.raises(lease.Refused):
        lease.arm(lab.key)
    assert not lab.removed and not lab.directory.exists()


def test_expiry_and_approval(lab):
    with pytest.raises(lease.Refused):
        lease.validate(dict(lab.cfg, expires_at="2001-12-22T01:30:00+01:00"))
    lab.plan.write_bytes(b"changed")
    with pytest.raises(lease.Refused):
        lease.arm(lab.key)
    lab.expire()
    lab.plan.write_bytes(b"reviewed")
    with pytest.raises(lease.Refused):
        lease.arm(lab.key)
    assert not lab.calls


def test_interrupt_and_retry_preserves_unrelated(lab, monkeypatch):
    lease.arm(lab.key)
    lab.create()
    lab.expire()
    lab.live["unrelated"] = {"id": "unrelated"}
    old = lease.command

    def interrupted(*args):
        if args[1:3] == ("resource", "delete") and lab.removed:
            raise OSError
        return old(*args)

    monkeypatch.setattr(lease, "command", interrupted)
    with pytest.raises(OSError):
        lease.tick(lab.directory)
    with pytest.raises(lease.Refused):
        lease.retire(lab.key)
    monkeypatch.setattr(lease, "command", old)
    lease.tick(lab.directory)
    assert lab.removed == list(lab.expected)
    assert list(lab.live) == ["unrelated"]


@pytest.mark.parametrize("change", ["none", "conflict", "replaced", "absent", "wrong-parent"])
def test_disk_binding(lab, change):
    lease.arm(lab.key)
    lab.create()
    vm, disk = list(lab.expected)[:2]
    orphan = lab.live[disk]
    orphan.pop("tags")
    if change != "absent":
        lease.tick(lab.directory)
    if change == "wrong-parent":
        orphan["managedBy"] = "foreign"
    else:
        del lab.live[vm]
        del orphan["managedBy"]
    if change == "conflict":
        orphan["tags"] = {"Owner": "foreign"}
    if change == "replaced":
        orphan["properties"]["uniqueId"] = "replacement"
    lab.expire()
    if change == "none":
        lease.tick(lab.directory)
        assert not lab.live
    else:
        with pytest.raises(lease.Refused):
            lease.tick(lab.directory)
        assert not lab.removed


def test_failed_activation_never_removes_resources(lab, monkeypatch):
    old = lease.command

    def failed(*args):
        if args[0] == "systemctl" and args[2] == "is-enabled":
            raise OSError
        return old(*args)

    monkeypatch.setattr(lease, "command", failed)
    with pytest.raises(OSError):
        lease.arm(lab.key)
    lab.create()
    lab.expire()
    with pytest.raises(FileNotFoundError):
        lease.tick(lab.directory)
    assert not lab.removed


def test_standalone_scheduled_worker_without_repository(lab, tmp_path, monkeypatch):
    """Replay the unit's exact ExecStart in a separate process with a local fake executable."""
    fake = tmp_path / "fake-az"
    state = tmp_path / "state.json"
    fake.write_text("""#!/usr/bin/python3
import json,sys
from pathlib import Path
path = Path(__file__).parent / "state.json"
db = json.loads(path.read_text())
cmd = sys.argv[1:3]
if cmd == ["group","show"]:
    print(json.dumps({"id":db["group"]}))
elif cmd == ["resource","list"]:
    print(json.dumps(list(db["live"].values())))
elif cmd == ["resource","show"]:
    print(json.dumps(db["live"][sys.argv[4]]))
elif cmd == ["resource","delete"]:
    key = sys.argv[4]
    del db["live"][key]
    db["deleted"].append(key)
    path.write_text(json.dumps(db))
else:
    sys.exit(1)
""")
    fake.chmod(0o700)
    monkeypatch.setattr(lease.shutil, "which", lambda _: str(fake))
    lease.arm(lab.key)
    lab.create()
    only = list(lab.expected)[-1]
    state.write_text(
        json.dumps(dict(group=lease.group(lab.cfg), live={only: lab.live[only]}, deleted=[]))
    )
    service = next(lease.UNITS.glob("*.service")).read_text()
    cmd = next(
        line.removeprefix("ExecStart=")
        for line in service.splitlines()
        if line.startswith("ExecStart=")
    )
    lab.plan.unlink()
    lab.approved.unlink()
    subprocess.run(
        shlex.split(cmd), cwd=tmp_path, env={}, check=True, capture_output=True, timeout=10
    )
    assert json.loads(state.read_text())["deleted"] == [only]


def test_previous_untagged_orphan_blocks_arming(lab):
    previous = dict(lab.cfg, run_id="prior123")
    prior = lease.PRIVATE / "leases" / previous["run_id"]
    prior.mkdir(parents=True)
    lease.write_new(prior / "ledger.json", json.dumps(previous))
    disk = list(lease.assets(previous))[1]
    lab.live[disk] = {"id": disk}
    with pytest.raises(lease.Refused):
        lease.arm(lab.key)
    assert not lab.removed


@pytest.mark.parametrize("kind", ["child", "location", "extra", "data-disk", "wrong-nic"])
def test_ambiguous_inventory_fails_closed(lab, kind):
    lease.arm(lab.key)
    lab.create()
    vm = lab.live[next(iter(lab.expected))]
    if kind == "child":
        vm["resources"] = [{"name": "foreign"}]
    elif kind == "location":
        vm["location"] = "other"
    elif kind == "extra":
        lab.live["extra"] = {"id": "extra", "tags": lease.tags(lab.cfg)}
    elif kind == "data-disk":
        vm["properties"]["storageProfile"]["dataDisks"] = [{"id": "foreign"}]
    else:
        vm["properties"]["networkProfile"]["networkInterfaces"] = [{"id": "foreign"}]
    lab.expire()
    with pytest.raises(lease.Refused):
        lease.tick(lab.directory)
    assert not lab.removed


def test_attestation_requires_complete_verified_inventory(lab):
    lease.arm(lab.key)
    with pytest.raises(lease.Refused):
        lease.attest(lab.key)
    lab.create()
    net = lab.live[list(lab.expected)[-2]]
    net["tags"]["owner"] = "other"
    with pytest.raises(lease.Refused):
        lease.attest(lab.key)
    net["tags"] = lease.tags(lab.cfg)
    lease.attest(lab.key)
    assert '"attested"' in (lab.directory / "events.jsonl").read_text()
    lab.expire()
    with pytest.raises(lease.Refused):
        lease.attest(lab.key)
    assert not lab.removed
