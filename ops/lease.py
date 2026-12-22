"""Independent, single-use expiry for a reviewed, create-only lab plan."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[1] / ".private"
UNITS = Path.home() / ".config/systemd/user"
KEY = r"[a-z0-9]{8,16}"


class Refused(Exception):
    pass


def require(condition):
    if not condition:
        raise Refused


def now():
    return datetime.now(UTC)


def command(*args):
    return subprocess.run(
        args,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        text=True,
        timeout=300,
    ).stdout.strip()


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def protected(path):
    stat = path.lstat()
    require(not path.is_symlink() and stat.st_uid == os.getuid() and not stat.st_mode & 0o077)


def read(path):
    protected(path)
    return json.loads(path.read_text(), object_pairs_hook=unique)


def write_new(path, data):
    with path.open("x") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def validate(cfg):
    patterns = {
        "subscription_id": r"(?i)[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        "resource_group_name": r"[a-zA-Z0-9_.()\-]{1,90}(?<!\.)",
        "run_id": KEY,
        "owner": r"[a-zA-Z0-9_-]{1,48}",
        "location": r"[a-z0-9]+",
        "expires_at": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",
    }
    for name, pattern in patterns.items():
        require(re.fullmatch(pattern, cfg[name]))
    count = cfg["target_count"]
    require(type(count) is int and 0 <= count <= 6)
    return datetime.fromisoformat(cfg["expires_at"])


def approved(key):
    require(re.fullmatch(KEY, key))
    directory = PRIVATE / "infra" / key
    protected(directory)
    cfg = read(PRIVATE / "cloud" / "approved.json")
    inputs = read(directory / "run.tfvars.json")
    plan = directory / "lab.tfplan"
    protected(plan)
    require(cfg["cleanup_approved"] is True and cfg["run_id"] == key)
    require(cfg["plan_sha256"] == hashlib.sha256(plan.read_bytes()).hexdigest())
    require(now() < validate(cfg))
    fields = {
        "subscription_id",
        "resource_group_name",
        "run_id",
        "owner",
        "location",
        "expires_at",
        "target_count",
    }
    require(cfg.keys() == fields | {"cleanup_approved", "plan_sha256"})
    require(all(inputs[k] == cfg[k] for k in fields))
    return cfg


def group(cfg):
    return f"/subscriptions/{cfg['subscription_id']}/resourceGroups/{cfg['resource_group_name']}"


def tags(cfg):
    return dict(managed_by="terraform", **{k: cfg[k] for k in ("owner", "expires_at", "run_id")})


def assets(cfg):
    """Never accept a resource ID, command or wildcard from a ledger."""
    base = f"{group(cfg)}/providers/Microsoft."
    prefix = f"lab-{cfg['run_id']}"
    machines = [f"{prefix}-node{i + 1}" for i in range(cfg["target_count"])] + [prefix + "-host"]
    return {
        **{base + "Compute/virtualMachines/" + n: "vm" for n in machines},
        **{base + "Compute/disks/" + n + "-os": "disk" for n in machines},
        **{base + "Network/networkInterfaces/" + n + "-nic": "nic" for n in machines},
        base + "Network/publicIPAddresses/" + prefix + "-ip": "ip",
        base + "Network/virtualNetworks/" + prefix + "-net": "net",
        base + "Network/networkSecurityGroups/" + prefix + "-filter": "filter",
    }


def azure(cfg, *args):
    return command(
        cfg["az"],
        *args,
        "--subscription",
        cfg["subscription_id"],
        "--only-show-errors",
        "--output",
        "json",
    )


def previous_runs(cfg):
    runs = set()
    for path in (PRIVATE / "leases").glob("*/ledger.json"):
        prior = read(path)
        if group(prior).lower() == group(cfg).lower() and prior["run_id"] != cfg["run_id"]:
            validate(prior)
            runs.add(prior["run_id"])
    return runs


def inventory(cfg, *, preflight=False):
    actual = json.loads(azure(cfg, "group", "show", "--name", cfg["resource_group_name"]))
    require(actual["id"].lower() == group(cfg).lower())
    items = json.loads(
        azure(cfg, "resource", "list", "--resource-group", cfg["resource_group_name"])
    )
    require(isinstance(items, list))
    prior = previous_runs(cfg) if preflight else set()
    known = {rid.lower(): rid for rid in assets(cfg)}
    found = set()
    for item in items:
        if preflight:
            labels = item.get("tags") or {}
            other = labels.get("run_id")
            parts = item["id"].lower().split("/")
            require(other not in prior)
            require(not any(p.startswith(f"lab-{run}-") for p in parts for run in prior))
            if (
                other
                and labels.get("owner") == cfg["owner"]
                and labels.get("managed_by") == "terraform"
            ):
                require(not any(p.startswith(f"lab-{other}-") for p in parts))
        rid = known.get(item["id"].lower())
        if rid:
            require(rid not in found)
            found.add(rid)
        else:
            require((item.get("tags") or {}).get("run_id") != cfg["run_id"])
            prefix = f"lab-{cfg['run_id']}-"
            require(not any(part.startswith(prefix) for part in item["id"].lower().split("/")))
    return found


def show(cfg, rid):
    item = json.loads(azure(cfg, "resource", "show", "--ids", rid))
    require(item["id"].lower() == rid.lower())
    require(item["location"].lower() == cfg["location"])
    return item


def verify_disk(directory, cfg, item, vm=None):
    # Some providers omit inherited tags. Bind while both sides prove the attachment.
    labels = item.get("tags") or {}
    for label, value in labels.items():
        if label.lower() in tags(cfg):
            require(tags(cfg)[label.lower()] == value)
    rid = item["id"].lower()
    manager = (item.get("managedBy") or "").lower()
    require(not item.get("managedByExtended") and not item["properties"].get("managedByExtended"))
    path = directory / (rid.rsplit("/", 1)[-1] + ".json")
    if not vm and not path.exists():
        require(not manager and tags(cfg).items() <= labels.items())
        return
    uid = item["properties"]["uniqueId"]
    require(isinstance(uid, str) and uid.strip())
    binding = dict(id=rid, uid=uid, manager=manager)
    if vm:
        require(manager == vm.lower())
        if not path.exists():
            write_new(path, json.dumps(binding))
    stored = read(path)
    require(stored["id"] == rid and stored["uid"] == uid)
    require(not manager or stored["manager"] == manager)


def verify(directory, cfg, rid, found):
    item = show(cfg, rid)
    props = item["properties"]
    kind = assets(cfg)[rid]
    if kind == "disk":
        verify_disk(directory, cfg, item)
        return
    require(tags(cfg).items() <= (item.get("tags") or {}).items())
    # Reject unapproved children and cascading deletions, even on tagged parents.
    require(not item.get("resources") and not props.get("resources"))
    if kind == "vm":
        storage = props["storageProfile"]
        require(not storage.get("dataDisks"))
        name = rid.rsplit("/", 1)[1]
        disk = storage["osDisk"]["managedDisk"]["id"].lower()
        nics = props["networkProfile"]["networkInterfaces"]
        require(len(nics) == 1)
        nic = nics[0]["id"].lower()
        require({disk, nic} <= {x.lower() for x in found})
        require(
            disk.endswith("/disks/" + name + "-os")
            and nic.endswith("/networkinterfaces/" + name + "-nic")
        )
        attached = {x.lower(): x for x in found}
        verify_disk(directory, cfg, show(cfg, attached[disk]), rid)
        require(tags(cfg).items() <= (show(cfg, attached[nic]).get("tags") or {}).items())
        extensions = json.loads(
            azure(
                cfg,
                "vm",
                "extension",
                "list",
                "--resource-group",
                cfg["resource_group_name"],
                "--vm-name",
                name,
            )
        )
        require(extensions == [])
    elif kind == "net":
        require(not props.get("virtualNetworkPeerings"))
        for subnet in props.get("subnets", []):
            require(subnet["name"] == f"lab-{cfg['run_id']}-subnet")
            require(not subnet["properties"].get("delegations"))
    elif kind == "filter":
        for rule in props.get("securityRules", []):
            require(rule["name"] in {"tunnel", "private", "deny-other"})
    elif kind == "nic":
        for ip in props.get("ipConfigurations", []):
            require(ip["name"] == "primary")


def record(directory, event, count=0):
    with (directory / "events.jsonl").open("a") as file:
        file.write(json.dumps(dict(utc=now().isoformat(), event=event, count=count)) + "\n")


def digest(directory):
    return hashlib.sha256((directory / "ledger.json").read_bytes()).hexdigest()


def tick(directory):
    protected(directory)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if (directory / "retired").exists():
                return
            cfg = read(directory / "ledger.json")
            require(cfg["run_id"] == directory.name and cfg["cleanup_approved"] is True)
            require(cfg["resources"] == list(assets(cfg)))
            expiry = validate(cfg)
            if now() < expiry and not (directory / "ready").exists():
                require(not inventory(cfg))
                write_new(directory / "ready", "ready")
                record(directory, "ready")
                return
            require((directory / "active").read_text() == digest(directory))
            found = inventory(cfg)
            expected = assets(cfg)
            if now() < expiry:
                for rid, kind in expected.items():
                    if rid in found and kind == "vm":
                        binding = directory / (rid.rsplit("/", 1)[1] + "-os.json")
                        if not binding.exists():
                            verify(directory, cfg, rid, found)
                if now() < expiry:
                    return
            record(directory, "discovered", len(found))
            for rid in expected:
                if rid in found:
                    verify(directory, cfg, rid, found)
            for rid in expected:
                if rid in found:
                    verify(directory, cfg, rid, found)
                    azure(cfg, "resource", "delete", "--ids", rid)
                    record(directory, "delete-requested", 1)
            require(not inventory(cfg))
            record(directory, "empty")
        except Exception:
            record(directory, "blocked")
            raise


def unit_name(key):
    require(re.fullmatch(KEY, key))
    return "lab-expiry-" + key


def units(directory, cfg):
    script = directory / "lease.py"
    require(re.fullmatch(r"[a-zA-Z0-9_./-]+", str(script)))
    date = validate(cfg).strftime("%Y-%m-%d %H:%M:%S UTC")
    base = unit_name(directory.name)
    return {
        UNITS / (base + ".service"): f"""[Unit]
Description=Check disposable lab expiry
[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=30min
ExecStart=/usr/bin/python3 -I {script} _tick
StandardOutput=null
StandardError=null
""",
        UNITS / (base + ".timer"): f"""[Unit]
Description=Enforce disposable lab expiry
[Timer]
OnCalendar={date}
OnCalendar=*-*-* *:00/5:00 UTC
AccuracySec=1s
Persistent=true
[Install]
WantedBy=timers.target
""",
    }


def manager(*args):
    command("systemctl", "--user", *args)


def linger():
    require(command("loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value") == "yes")


def arm(key):
    cfg = approved(key)
    linger()
    cfg["az"] = shutil.which("az")
    require(cfg["az"] and Path(cfg["az"]).is_absolute())
    cfg["resources"] = list(assets(cfg))
    directory = PRIVATE / "leases" / key
    files = units(directory, cfg)
    require(all(not file.exists() for file in files))
    require(not inventory(cfg, preflight=True))
    directory.mkdir(parents=True, mode=0o700)
    write_new(directory / "ledger.json", json.dumps(cfg))
    write_new(directory / "lease.py", Path(__file__).read_text())
    UNITS.mkdir(parents=True, exist_ok=True)
    for file, text in files.items():
        write_new(file, text)
    manager("daemon-reload")
    base = unit_name(key)
    manager("enable", "--now", base + ".timer")
    manager("start", base + ".service")
    check(key, activating=True)
    write_new(directory / "active", digest(directory))
    record(directory, "armed")


def check(key, *, activating=False):
    cfg = approved(key)
    linger()
    directory = PRIVATE / "leases" / key
    protected(directory)
    ledger = read(directory / "ledger.json")
    require(ledger == dict(cfg, az=shutil.which("az"), resources=list(assets(cfg))))
    require((directory / "lease.py").read_bytes() == Path(__file__).read_bytes())
    require((directory / "ready").is_file())
    if not activating:
        require((directory / "active").read_text() == digest(directory))
    for file, text in units(directory, cfg).items():
        require(file.read_text() == text)
    timer = unit_name(key) + ".timer"
    manager("is-enabled", "--quiet", timer)
    manager("is-active", "--quiet", timer)
    require(not inventory(ledger, preflight=True))
    require(now() < validate(cfg))


def attest(key):
    """Validate the complete live inventory and bind disks before leaving a run."""
    base = unit_name(key)
    directory = PRIVATE / "leases" / key
    protected(directory)
    linger()
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = read(directory / "ledger.json")
        require(cfg["run_id"] == key and cfg["cleanup_approved"] is True)
        require(cfg["resources"] == list(assets(cfg)))
        require((directory / "active").read_text() == digest(directory))
        require(not (directory / "retired").exists())
        require(now() < validate(cfg))
        require((directory / "lease.py").read_bytes() == Path(__file__).read_bytes())
        for file, text in units(directory, cfg).items():
            require(file.read_text() == text)
        manager("is-enabled", "--quiet", base + ".timer")
        manager("is-active", "--quiet", base + ".timer")
        found = inventory(cfg)
        require(found == set(assets(cfg)))
        for rid in assets(cfg):
            verify(directory, cfg, rid, found)
        require(now() < validate(cfg))
        record(directory, "attested", len(found))


def retire(key):
    timer = unit_name(key) + ".timer"
    directory = PRIVATE / "leases" / key
    protected(directory)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = read(directory / "ledger.json")
        require(cfg["run_id"] == key and cfg["resources"] == list(assets(cfg)))
        files = units(directory, cfg)
        for file, text in files.items():
            require(not file.is_symlink() and file.read_text() == text)
        require(not inventory(cfg))
        manager("disable", "--now", timer)
        write_new(directory / "retired", "retired")
        for file in files:
            file.unlink()
        manager("daemon-reload")
        record(directory, "retired")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["_tick"]:
            tick(Path(__file__).resolve().parent)
        else:
            action, run = sys.argv[1:]
            {"arm": arm, "check": check, "attest": attest, "retire": retire}[action](run)
        print("Lease operation completed.")
    except Exception:
        sys.exit("Lease operation blocked. Check private evidence before proceeding.")
